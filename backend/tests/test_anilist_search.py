"""Offline tests for AniList search season grouping, type filtering and caching.

No network calls are made: GraphQL transports are replaced with fakes.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone

import httpx

from app import anilist, entries, manga_releases
from app.db import db_session


def raw_media(
    media_id,
    title,
    *,
    media_type="ANIME",
    fmt="TV",
    year=2013,
    related=(),
    episodes=None,
    english=None,
    synonyms=(),
    popularity=1000,
    status="FINISHED",
    start_date=None,
    next_airing=None,
):
    relations = []
    for relation_type, node_id, node_type, node_format in related:
        relations.append(
            {
                "relationType": relation_type,
                "node": {"id": node_id, "type": node_type, "format": node_format},
            }
        )
    if episodes is None:
        episodes = 25 if media_type == "ANIME" else None
    media = {
        "id": media_id,
        "title": {
            "romaji": title,
            "english": english if english is not None else title,
            "userPreferred": title,
        },
        "synonyms": list(synonyms),
        "coverImage": {
            "extraLarge": f"https://s4.anilist.co/file/anilistcdn/media/anime/cover/large/bx{media_id}.jpg",
            "large": f"https://s4.anilist.co/file/anilistcdn/media/anime/cover/large/bx{media_id}.jpg",
            "medium": f"https://s4.anilist.co/file/anilistcdn/media/anime/cover/medium/bx{media_id}.jpg",
        },
        "type": media_type,
        "format": fmt,
        "status": status,
        "episodes": episodes,
        "chapters": None if media_type == "ANIME" else 100,
        "volumes": None,
        "genres": ["Action"],
        "averageScore": 80,
        "popularity": popularity,
        "seasonYear": year,
        "startDate": start_date or {"year": None, "month": None, "day": None},
        "description": "desc",
        "relations": {"edges": relations},
    }
    if next_airing is not None:
        media["nextAiringEpisode"] = next_airing
    return media


def raw_page(media):
    return {
        "Page": {
            "pageInfo": {
                "total": len(media),
                "currentPage": 1,
                "lastPage": 1,
                "hasNextPage": False,
                "perPage": max(len(media), 1),
            },
            "media": media,
        }
    }


def test_search_collapses_linked_tv_seasons(client, monkeypatch):
    season1 = raw_media(
        1,
        "Show",
        related=[("SEQUEL", 2, "ANIME", "TV"), ("ADAPTATION", 9, "MANGA", "MANGA")],
    )
    season2 = raw_media(2, "Show Season 2", year=2014, related=[("PREQUEL", 1, "ANIME", "TV")])
    manga = raw_media(9, "Show Manga", media_type="MANGA", fmt="MANGA")
    movie = raw_media(5, "Show Movie", fmt="MOVIE")
    calls = []

    async def fake_graphql(query, variables, **kwargs):
        calls.append((query, variables))
        return raw_page([season2, season1, manga, movie])

    monkeypatch.setattr(anilist, "_graphql", fake_graphql)
    page = asyncio.run(anilist.search_anilist("show", None, per_page=8))

    titles = [item["title"] for item in page["results"]]
    # Season 2 folds into the root Season 1 at the position it first appeared.
    assert titles == ["Show", "Show Manga", "Show Movie"]
    grouped = page["results"][0]
    assert grouped["anilist_id"] == 1
    assert grouped["season_count"] == 2
    assert grouped["season_ids"] == [1, 2]
    assert "season_count" not in page["results"][1]
    assert page["page_info"]["per_page"] == 8
    assert len(calls) == 1
    assert calls[0][1]["perPage"] == 50


def test_search_expands_missing_prequel_and_groups(client, monkeypatch):
    season1 = raw_media(1, "Show", related=[("SEQUEL", 2, "ANIME", "TV")])
    season2 = raw_media(
        2, "Show Season 2", year=2014, related=[("PREQUEL", 1, "ANIME", "TV")]
    )
    calls = []

    async def fake_graphql(query, variables, **kwargs):
        calls.append((query, variables))
        if "id_in" in query:
            return raw_page([season1])
        return raw_page([season2])

    monkeypatch.setattr(anilist, "_graphql", fake_graphql)
    page = asyncio.run(anilist.search_anilist("show season 2", None, per_page=8))

    assert len(page["results"]) == 1
    result = page["results"][0]
    assert result["anilist_id"] == 1
    assert result["title"] == "Show"
    assert result["season_count"] == 2
    assert result["season_ids"] == [1, 2]
    assert len(calls) == 2
    assert calls[1][1]["ids"] == [1]


def test_streaming_and_tv_seasons_group_with_story_movies_but_not_ovas(client, monkeypatch):
    medias = {
        1: raw_media(
            1, "Show", fmt="ONA", episodes=25,
            related=[("SEQUEL", 2, "ANIME", "TV"), ("PREQUEL", 4, "ANIME", "OVA")],
        ),
        2: raw_media(
            2, "Show Season 2", year=2014, episodes=12,
            related=[("PREQUEL", 1, "ANIME", "ONA"), ("SEQUEL", 3, "ANIME", "MOVIE")],
        ),
        3: raw_media(
            3, "Show Movie", fmt="MOVIE", year=2015, episodes=1,
            related=[("PREQUEL", 2, "ANIME", "TV")],
        ),
        4: raw_media(
            4, "Show OVA", fmt="OVA", episodes=1, related=[("SEQUEL", 1, "ANIME", "ONA")],
        ),
    }
    transport = _fake_anilist_transport(medias)

    async def fake_graphql(query, variables, **kwargs):
        if "search" in variables:
            return raw_page([medias[2], medias[4]])
        return await transport(query, variables, **kwargs)

    monkeypatch.setattr(anilist, "_graphql", fake_graphql)
    page = asyncio.run(anilist.search_anilist("show season 2", "ANIME", per_page=8))
    assert {item["anilist_id"] for item in page["results"]} == {1, 4}
    grouped = next(item for item in page["results"] if item["anilist_id"] == 1)
    assert grouped["season_ids"] == [1, 2, 3]
    assert grouped["total_units"] == 38
    assert [part["format"] for part in grouped["seasons"]] == ["TV", "TV", "MOVIE"]

    response = client.post("/api/entries", json={"anilist_id": 2})
    assert response.status_code == 201
    assert response.json()["season_ids"] == [1, 2, 3]
    assert client.post("/api/entries", json={"anilist_id": 1}).status_code == 409
    standalone = client.post("/api/entries", json={"anilist_id": 4})
    assert standalone.status_code == 201
    assert standalone.json()["season_ids"] == [4]


def test_search_type_filter_and_cache(client, monkeypatch):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        requests.append(payload)
        variables = payload["variables"]
        if variables.get("type") == "MANGA":
            media = [raw_media(9, "Show Manga", media_type="MANGA", fmt="MANGA")]
        else:
            media = [raw_media(1, "Show")]
        return httpx.Response(
            200,
            json={"data": raw_page(media)},
            request=request,
        )

    transport = httpx.MockTransport(handler)
    fake_client = httpx.AsyncClient(transport=transport)

    async def run():
        for media_type in (None, "ALL", None):
            await anilist.search_anilist("show", media_type, per_page=8)
        await anilist.search_anilist("show", "MANGA", per_page=8)
        await anilist.search_anilist("show", "manga", per_page=8)

    monkeypatch.setattr(anilist, "_http_client", lambda: fake_client)
    asyncio.run(run())

    # Three logical cache keys: ALL, MANGA (case-insensitive) and nothing else.
    assert len(requests) == 2
    assert "type" not in requests[0]["variables"]
    assert requests[1]["variables"]["type"] == "MANGA"


def test_search_endpoint_passes_media_type(client, monkeypatch):
    captured = {}

    async def fake_search(query, media_type, *, page=1, per_page=12):
        captured.update(
            {"query": query, "media_type": media_type, "page": page, "per_page": per_page}
        )
        return {"results": [], "page_info": {"total": 0, "current_page": page, "per_page": per_page}}

    monkeypatch.setattr(anilist, "search_anilist", fake_search)
    response = client.get("/api/anilist/search?query=show&media_type=ANIME&per_page=8")
    assert response.status_code == 200
    assert captured == {"query": "show", "media_type": "ANIME", "page": 1, "per_page": 8}


def test_search_endpoint_passes_genre_filters(client, monkeypatch):
    captured = {}

    async def fake_search(query, media_type, *, page=1, per_page=12, **extra):
        captured.update(
            {
                "query": query,
                "media_type": media_type,
                "page": page,
                "per_page": per_page,
                **extra,
            }
        )
        return {"results": [], "page_info": {"total": 0, "current_page": page, "per_page": per_page}}

    monkeypatch.setattr(anilist, "search_anilist", fake_search)
    response = client.get(
        "/api/anilist/search?query=love&media_type=ANIME&genre=Romance&exclude_genre=Comedy&per_page=8"
    )
    assert response.status_code == 200
    assert captured == {
        "query": "love",
        "media_type": "ANIME",
        "page": 1,
        "per_page": 8,
        "genre": "Romance",
        "exclude_genre": "Comedy",
    }


def test_search_genre_and_exclude_genre_are_sent_to_anilist(client, monkeypatch):
    calls = []

    async def fake_graphql(query, variables, **kwargs):
        calls.append(variables)
        return raw_page([raw_media(9, "Love Story", media_type="MANGA", fmt="MANGA")])

    monkeypatch.setattr(anilist, "_graphql", fake_graphql)
    asyncio.run(anilist.search_anilist("love", "MANGA", genre="Romance", per_page=8))
    asyncio.run(anilist.search_anilist("love", "MANGA", exclude_genre="Romance", per_page=8))

    assert calls[0]["genre_in"] == ["Romance"]
    assert "genre_not_in" not in calls[0]
    assert calls[1]["genre_not_in"] == ["Romance"]
    assert "genre_in" not in calls[1]

    response = client.get("/api/anilist/search?query=love&genre=NotAGenre")
    assert response.status_code == 422
    response = client.get("/api/anilist/search?query=love&exclude_genre=NotAGenre")
    assert response.status_code == 422


def _season_chain(count=6):
    medias = {}
    episodes = [25, 12, 12, 10, 16, 12][:count]
    for index in range(count):
        media_id = index + 1
        related = []
        if index > 0:
            related.append(("PREQUEL", media_id - 1, "ANIME", "TV"))
        if index < count - 1:
            related.append(("SEQUEL", media_id + 1, "ANIME", "TV"))
        medias[media_id] = raw_media(
            media_id,
            f"Show Season {media_id}" if index else "Show",
            year=2013 + index,
            related=related,
            episodes=episodes[index],
        )
    return medias


def _fake_anilist_transport(medias, calls=None):
    async def fake_graphql(query, variables, **kwargs):
        if calls is not None:
            calls.append((query, variables))
        result = None
        if "id_in" in query:
            ids = variables.get("ids") or []
            result = raw_page([medias[i] for i in ids if i in medias])
        elif "ids" in variables:
            ids = variables.get("ids") or []
            result = raw_page([medias[i] for i in ids if i in medias])
        elif "id" in variables:
            result = {"Media": medias[variables["id"]]}
        if kwargs.get("cache_key"):
            anilist._cache_set(kwargs["cache_key"], result, anilist.MEDIA_TTL_SECONDS)
        return result

    return fake_graphql


def test_fetch_media_for_entry_aggregates_full_tv_chain(client, monkeypatch):
    medias = _season_chain(6)
    calls = []
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport(medias, calls))

    response = client.post("/api/entries", json={"anilist_id": 1})
    assert response.status_code == 201, response.text
    entry = response.json()
    assert entry["title"] == "Show"
    assert entry["total_units"] == 87
    assert entry["latest_aired_unit"] == 87
    assert entry["season_ids"] == [1, 2, 3, 4, 5, 6]
    assert [season["episodes"] for season in entry["seasons"]] == [25, 12, 12, 10, 16, 12]
    assert all(season["progress"] == 0 for season in entry["seasons"])
    assert all(not season["completed"] for season in entry["seasons"])
    # The chain needs one hop per sequel, not just the first few rounds.
    assert len(calls) == 6

    listed = client.get("/api/entries").json()
    assert listed[0]["total_units"] == 87
    assert len(listed[0]["seasons"]) == 6


def test_incomplete_franchise_cannot_be_saved_and_refresh_repairs_old_rows(client, monkeypatch):
    medias = _season_chain(6)
    available = {mid: medias[mid] for mid in (1, 2, 3)}

    async def transport(query, variables, **kwargs):
        if "search" in variables:
            return raw_page([medias[1]])
        return await _fake_anilist_transport(available)(query, variables, **kwargs)

    monkeypatch.setattr(anilist, "_graphql", transport)
    partial = asyncio.run(anilist.search_anilist("Show", "ANIME"))["results"][0]
    assert partial["season_count"] == 3 and partial["group_incomplete"]
    assert client.post("/api/entries", json={"anilist_id": 1}).status_code == 503

    old, _ = entries.add_entry_from_anilist(partial, progress=29, liked_notes="Keep this")
    available.update(medias)
    assert client.post("/api/sync/anilist").json()["updated"] == 1
    repaired = entries.get_entry(old["id"])
    assert len(repaired["seasons"]) == 6
    assert repaired["season_ids"] == list(medias)
    assert (repaired["progress"], repaired["liked_notes"], repaired["rank_position"]) == (29, "Keep this", 1)


def test_ongoing_manga_enriches_chapters_and_preserves_a_manual_next_date(client, monkeypatch):
    tomorrow = datetime.now(timezone.utc) + timedelta(days=1)
    published = raw_media(24, "Manga", media_type="MANGA", fmt="MANGA", status="RELEASING")
    published["chapters"] = None
    published["externalLinks"] = [
        {"url": "https://www.webtoons.com/en/romance/manga/list?title_no=42"}
    ]
    japanese = raw_media(25, "Japanese Manga", media_type="MANGA", fmt="MANGA", status="RELEASING")
    japanese["chapters"] = None
    japanese["externalLinks"] = [{"url": "https://ganma.jp/japanese-manga"}]
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport({24: published, 25: japanese}))

    class PublisherClient:
        async def get(self, url, **kwargs):
            if url.startswith("https://ganma.jp/"):
                page = "全<!-- -->120<!-- -->話をアプリで見る"
            else:
                page = (
                    '<li data-episode-no="93"><span class="subj"><span>Episode 92</span></span><span class="date">'
                    + tomorrow.strftime("%b %d, %Y")
                    + '</span></li><li data-episode-no="92"><span class="subj">Season 1 Afterword</span></li>'
                    + '<li data-episode-no="91"><span class="subj"><span>Episode 91 (Season 1 Finale)</span></span></li>'
                )
            return httpx.Response(200, text=page, request=httpx.Request("GET", url))

    monkeypatch.setattr(anilist, "_http_client", PublisherClient)
    first = client.post("/api/entries", json={"anilist_id": 24}).json()
    assert first["latest_aired_unit"] == 91 and first["total_units"] is None
    assert first["next_release"]["date"] == tomorrow.date().isoformat()
    assert first["next_release"]["provider"] == "WEBTOON (English)"
    second = client.post("/api/entries", json={"anilist_id": 25}).json()
    assert second["latest_aired_unit"] is None and second["next_release"]["date"] is None
    assert second["next_release"]["listed_releases"] == 120

    previous_release = {"kind": "chapter", "provider": "WEBTOON (English)"}
    with db_session() as conn:
        conn.execute(
            "UPDATE media_entries SET latest_aired_unit = 92, progress = 42, next_release = ? WHERE id = ?",
            (json.dumps(previous_release), first["id"]),
        )
    assert entries.get_entry(first["id"])["latest_aired_unit"] is None

    override = (tomorrow + timedelta(days=7)).date().isoformat()
    client.patch(f"/api/entries/{first['id']}", json={"next_chapter_date": override}).raise_for_status()
    assert client.post("/api/sync/anilist").json()["updated"] == 2
    refreshed = entries.get_entry(first["id"])
    assert refreshed["next_release"]["date"] == override
    assert (refreshed["latest_aired_unit"], refreshed["progress"]) == (91, 42)


def test_manga_catalog_fallback_requires_a_verified_edition_and_numbered_release(client, monkeypatch):
    manga = raw_media(24, "Catalog Series", media_type="MANGA", fmt="MANGA", status="RELEASING")
    manga.update(chapters=None, idMal=124, externalLinks=[])
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport({24: manga}))
    canonical = "299f205c-aa9f-45ed-ba0f-d1b39f8e6d3e"
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()

    class CatalogClient:
        async def get(self, url, **kwargs):
            if url.endswith("/manga"):
                result = [
                    {"id": "09a1c2a8-acde-432d-808b-eadf6afbf604", "attributes": {
                        "title": {"en": "Catalog Series"}, "links": {"al": "25"},
                    }},
                    {"id": "3f7f7125-0628-4f34-9917-c90bc2518ec6", "attributes": {
                        "title": {"en": "Catalog Series (Fan Colored)"},
                        "altTitles": [{"en": "Catalog Series"}], "links": {"al": "24"},
                    }},
                    {"id": canonical, "attributes": {
                        "title": {"en": "Catalog Series"}, "links": {"mal": "124"},
                    }},
                ]
            else:
                assert url.endswith(f"/manga/{canonical}/feed")
                result = [
                    {"attributes": {"chapter": "95", "title": "Afterword"}},
                    {"attributes": {"chapter": "94", "readableAt": future}},
                    {"attributes": {"chapter": "93.5"}},
                    {"attributes": {"chapter": "93"}},
                ]
            return httpx.Response(200, json={"data": result}, request=httpx.Request("GET", url))

    monkeypatch.setattr(anilist, "_http_client", CatalogClient)
    result = client.post("/api/entries", json={"anilist_id": 24})
    assert result.status_code == 201
    manga = result.json()
    assert manga["latest_aired_unit"] == 93
    assert manga["total_units"] is None
    assert manga["next_release"]["provider"] == "MangaDex catalog"
    assert manga["next_release"].get("date") is None


def test_legacy_entry_auto_enriches_on_first_list(client, monkeypatch):
    medias = _season_chain(2)
    medias[1]["episodes"] = 25
    medias[2]["episodes"] = 12
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO media_entries (
                anilist_id, title, media_type, status, total_units,
                latest_aired_unit, progress, rank_position
            ) VALUES (1, 'Show', 'ANIME', 'FINISHED', 25, 25, 25, 1)
            """
        )
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport(medias))

    rows = client.get("/api/entries").json()
    assert rows[0]["total_units"] == 37
    assert rows[0]["season_ids"] == [1, 2]
    # Existing 25-episode progress maps onto season 1 and unlocks season 2.
    assert [season["progress"] for season in rows[0]["seasons"]] == [25, 0]
    assert [season["completed"] for season in rows[0]["seasons"]] == [True, False]
    assert rows[0]["progress"] == 25
    assert rows[0]["user_completed"] is False


def test_single_entry_stores_own_id_as_checked(client, monkeypatch):
    medias = {1: raw_media(1, "Solo Movie", fmt="MOVIE", episodes=2)}
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport(medias))

    entry = client.post("/api/entries", json={"anilist_id": 1}).json()
    assert entry["total_units"] == 2
    assert entry["season_ids"] == [1]
    assert entry["seasons"] == []


def test_season_checklist_unlocks_and_aggregates(client, monkeypatch):
    medias = _season_chain(3)
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport(medias))
    created = client.post("/api/entries", json={"anilist_id": 1}).json()
    entry_id = created["id"]
    assert created["total_units"] == 49
    assert [s["title"] for s in created["seasons"]] == [
        "Show",
        "Show Season 2",
        "Show Season 3",
    ]

    # Locked seasons ignore progress/completion until the previous one is done.
    locked = client.patch(
        f"/api/entries/{entry_id}",
        json={
            "seasons": [
                {"anilist_id": 1, "progress": 0, "completed": False},
                {"anilist_id": 2, "progress": 0, "completed": False},
                {"anilist_id": 3, "progress": 12, "completed": True},
            ]
        },
    ).json()
    assert locked["progress"] == 0
    assert [s["progress"] for s in locked["seasons"]] == [0, 0, 0]
    assert not any(s["completed"] for s in locked["seasons"])

    # Completing season 1 and watching part of season 2 keeps season 3 locked.
    partial = client.patch(
        f"/api/entries/{entry_id}",
        json={
            "seasons": [
                {"anilist_id": 1, "progress": 25, "completed": True},
                {"anilist_id": 2, "progress": 5, "completed": False},
                {"anilist_id": 3, "progress": 12, "completed": True},
            ]
        },
    ).json()
    assert partial["progress"] == 30
    assert partial["user_completed"] is False
    assert [s["completed"] for s in partial["seasons"]] == [True, False, False]
    assert [s["progress"] for s in partial["seasons"]] == [25, 5, 0]

    # The whole-anime checkbox completes every season.
    completed = client.patch(
        f"/api/entries/{entry_id}", json={"user_completed": True}
    ).json()
    assert completed["user_completed"] is True
    assert completed["progress"] == 49
    assert all(s["completed"] and s["progress"] == s["episodes"] for s in completed["seasons"])

    # Unchecking an earlier season clears later seasons.
    rewound = client.patch(
        f"/api/entries/{entry_id}",
        json={
            "seasons": [
                {"anilist_id": 1, "progress": 25, "completed": True},
                {"anilist_id": 2, "progress": 11, "completed": False},
                {"anilist_id": 3, "progress": 12, "completed": True},
            ]
        },
    ).json()
    assert rewound["progress"] == 36
    assert rewound["user_completed"] is False
    assert [s["progress"] for s in rewound["seasons"]] == [25, 11, 0]
    assert [s["completed"] for s in rewound["seasons"]] == [True, False, False]

    # Re-complete season 2 then toggle the whole-anime box off via API only:
    # the final season is left incomplete instead of contradicting the aggregate.
    client.patch(
        f"/api/entries/{entry_id}",
        json={"seasons": [{"anilist_id": 2, "progress": 12, "completed": True}]},
    )
    client.patch(
        f"/api/entries/{entry_id}",
        json={"seasons": [{"anilist_id": 3, "progress": 12, "completed": True}]},
    )
    whole = client.patch(f"/api/entries/{entry_id}", json={"user_completed": True}).json()
    assert whole["progress"] == 49
    unchecked = client.patch(f"/api/entries/{entry_id}", json={"user_completed": False}).json()
    assert unchecked["user_completed"] is False
    assert unchecked["progress"] == 48
    assert [s["completed"] for s in unchecked["seasons"]] == [True, True, False]
    assert unchecked["seasons"][-1]["progress"] == 11

    # An aggregate progress PATCH (e.g. from Status view) distributes by season.
    distributed = client.patch(f"/api/entries/{entry_id}", json={"progress": 30}).json()
    assert distributed["progress"] == 30
    assert [s["progress"] for s in distributed["seasons"]] == [25, 5, 0]
    assert [s["completed"] for s in distributed["seasons"]] == [True, False, False]

    # Refreshing metadata from AniList keeps per-season progress intact.
    client.patch(
        f"/api/entries/{entry_id}",
        json={
            "seasons": [
                {"anilist_id": 1, "progress": 25, "completed": True},
                {"anilist_id": 2, "progress": 4, "completed": False},
            ]
        },
    )
    refreshed = asyncio.run(entries.refresh_entries_from_anilist())
    assert refreshed["updated"] == 1
    listed = client.get("/api/entries").json()[0]
    assert listed["progress"] == 29
    assert [s["progress"] for s in listed["seasons"]] == [25, 4, 0]
    assert [s["completed"] for s in listed["seasons"]] == [True, False, False]

def test_search_ranks_title_matches_above_synonym_only_short(client, monkeypatch):
    main = raw_media(
        1,
        "Kimetsu no Yaiba",
        english="Demon Slayer: Kimetsu no Yaiba",
        popularity=1_000_000,
        related=[("SEQUEL", 2, "ANIME", "MOVIE")],
    )
    movie = raw_media(
        2,
        "Kimetsu no Yaiba Movie",
        english="Demon Slayer: The Movie",
        fmt="MOVIE",
        episodes=1,
        year=2020,
        popularity=500_000,
        related=[("PREQUEL", 1, "ANIME", "TV")],
    )
    short = raw_media(
        9,
        "Onigiri",
        fmt="TV_SHORT",
        year=2016,
        synonyms=["Demon Cutter", "Demon Slayer"],
        popularity=9_000,
    )

    async def fake_graphql(query, variables, **kwargs):
        return raw_page([short, movie, main])

    monkeypatch.setattr(anilist, "_graphql", fake_graphql)
    page = asyncio.run(anilist.search_anilist("demon slayer", per_page=8))

    assert [item["anilist_id"] for item in page["results"]] == [1, 9]
    grouped = page["results"][0]
    assert grouped["title"] == "Demon Slayer: Kimetsu no Yaiba"
    assert [part["title"] for part in grouped["seasons"]] == [
        "Demon Slayer: Kimetsu no Yaiba", "Demon Slayer: The Movie"
    ]
    assert grouped["season_ids"] == [1, 2]
    assert grouped["total_units"] == 26
    assert [part["format"] for part in grouped["seasons"]] == ["TV", "MOVIE"]


def test_english_anime_titles_apply_to_existing_entries_with_cached_metadata(client, monkeypatch):
    anime = raw_media(170942, "Ao no Hako", english="Blue Box")
    manga = raw_media(132182, "Ao no Hako", english="Blue Box", media_type="MANGA")
    untranslated = raw_media(222, "Romaji Title")
    untranslated["title"]["english"] = None
    assert anilist.normalize_media(untranslated)["title"] == "Romaji Title"
    assert anilist.normalize_media(manga)["title"] == "Ao no Hako"

    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport({170942: anime, 132182: manga}))
    saved = client.post("/api/entries", json={"anilist_id": 170942}).json()
    assert saved["title"] == "Blue Box"
    manga_response = client.post("/api/entries", json={"anilist_id": 132182})
    manga_response.raise_for_status()
    assert manga_response.json()["title"] == "Ao no Hako"

    path = f"/api/entries/{saved['id']}"
    client.patch(path, json={"title": "Ao no Hako", "progress": 2}).raise_for_status()
    with db_session() as conn:
        entries.update_cached_anime_titles(conn)
    restored = entries.get_entry(saved["id"])
    assert (restored["title"], restored["progress"], restored["rank_position"]) == ("Blue Box", 2, 1)

    client.patch(path, json={"title": "My Custom Title"}).raise_for_status()
    with db_session() as conn:
        entries.update_cached_anime_titles(conn)
    assert entries.get_entry(saved["id"])["title"] == "My Custom Title"


def test_movie_continuation_joins_franchise_and_status(client, monkeypatch):
    medias = {
        1: raw_media(
            1,
            "Show",
            episodes=12,
            related=[("SEQUEL", 2, "ANIME", "MOVIE")],
        ),
        2: raw_media(
            2,
            "Show Movie",
            fmt="MOVIE",
            episodes=1,
            year=2014,
            related=[("PREQUEL", 1, "ANIME", "TV"), ("SEQUEL", 3, "ANIME", "TV")],
        ),
        3: raw_media(
            3,
            "Show Season 2",
            episodes=10,
            year=2015,
            status="NOT_YET_RELEASED",
            related=[("PREQUEL", 2, "ANIME", "MOVIE")],
        ),
    }
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport(medias))

    created = client.post("/api/entries", json={"anilist_id": 1}).json()
    entry_id = created["id"]
    # The announced season keeps the franchise status accurate and stays
    # linked for duplicate checks, but is not a required checklist item yet.
    assert created["total_units"] == 13
    assert created["latest_aired_unit"] == 13
    assert created["status"] == "RELEASING"
    assert created["season_ids"] == [1, 2, 3]
    assert [part["format"] for part in created["seasons"]] == ["TV", "MOVIE"]
    assert [part["episodes"] for part in created["seasons"]] == [12, 1]
    assert len(created["seasons"]) == 2

    # The film stays locked until the first season is done.
    locked = client.patch(
        f"/api/entries/{entry_id}",
        json={"seasons": [{"anilist_id": 2, "progress": 1, "completed": True}]},
    ).json()
    assert locked["progress"] == 0
    assert [part["completed"] for part in locked["seasons"]] == [False, False]

    first_done = client.patch(
        f"/api/entries/{entry_id}",
        json={"seasons": [{"anilist_id": 1, "progress": 12, "completed": True}]},
    ).json()
    assert first_done["progress"] == 12
    unlocked = client.patch(
        f"/api/entries/{entry_id}",
        json={"seasons": [{"anilist_id": 2, "progress": 1, "completed": True}]},
    ).json()
    assert unlocked["progress"] == 13
    assert unlocked["user_completed"] is True
    assert [part["completed"] for part in unlocked["seasons"]] == [True, True]


def test_alternative_movie_and_tv_arc_count_once(client, monkeypatch):
    medias = {
        1: raw_media(
            1,
            "Show",
            episodes=26,
            year=2019,
            related=[
                ("SEQUEL", 2, "ANIME", "MOVIE"),
                ("SEQUEL", 3, "ANIME", "TV"),
            ],
        ),
        2: raw_media(
            2,
            "Show Movie",
            fmt="MOVIE",
            episodes=1,
            year=2020,
            related=[
                ("PREQUEL", 1, "ANIME", "TV"),
                ("SEQUEL", 4, "ANIME", "TV"),
                ("ALTERNATIVE", 3, "ANIME", "TV"),
            ],
        ),
        3: raw_media(
            3,
            "Show Arc (TV)",
            episodes=7,
            year=2021,
            related=[
                ("PREQUEL", 1, "ANIME", "TV"),
                ("SEQUEL", 4, "ANIME", "TV"),
                ("ALTERNATIVE", 2, "ANIME", "MOVIE"),
            ],
        ),
        4: raw_media(
            4,
            "Show Season 2",
            episodes=11,
            year=2022,
            related=[
                ("PREQUEL", 2, "ANIME", "MOVIE"),
                ("PREQUEL", 3, "ANIME", "TV"),
            ],
        ),
    }
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport(medias))

    entry = client.post("/api/entries", json={"anilist_id": 1}).json()
    # The alternative film is still linked for duplicate detection, but only
    # the expanded TV arc is counted in the checklist.
    assert entry["season_ids"] == [1, 2, 3, 4]
    assert [part["anilist_id"] for part in entry["seasons"]] == [1, 3, 4]
    assert [part["format"] for part in entry["seasons"]] == ["TV", "TV", "TV"]
    assert entry["total_units"] == 44
    assert len(entry["seasons"]) == 3


def test_legacy_completed_entry_only_completes_root_part(client, monkeypatch):
    medias = _season_chain(2)
    medias[1]["episodes"] = 25
    medias[2]["episodes"] = 12
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO media_entries (
                anilist_id, title, media_type, status, total_units,
                latest_aired_unit, progress, user_completed, rank_position
            ) VALUES (1, 'Show', 'ANIME', 'FINISHED', 25, 25, 25, 1, 1)
            """
        )
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport(medias))

    rows = client.get("/api/entries").json()
    assert [season["progress"] for season in rows[0]["seasons"]] == [25, 0]
    assert [season["completed"] for season in rows[0]["seasons"]] == [True, False]
    assert rows[0]["progress"] == 25
    assert rows[0]["user_completed"] is False


def test_adding_continuation_movie_groups_into_its_franchise(client, monkeypatch):
    medias = {
        1: raw_media(
            1,
            "Show",
            episodes=12,
            related=[("SEQUEL", 2, "ANIME", "MOVIE")],
        ),
        2: raw_media(
            2,
            "Show Movie",
            fmt="MOVIE",
            episodes=1,
            year=2014,
            related=[("PREQUEL", 1, "ANIME", "TV")],
        ),
    }
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport(medias))

    created = client.post("/api/entries", json={"anilist_id": 2})
    assert created.status_code == 201, created.text
    entry = created.json()
    assert entry["anilist_id"] == 1
    assert entry["total_units"] == 13
    assert entry["season_ids"] == [1, 2]
    assert [part["format"] for part in entry["seasons"]] == ["TV", "MOVIE"]

    duplicate = client.post("/api/entries", json={"anilist_id": 1})
    assert duplicate.status_code == 409


def test_special_continuation_joins_franchise_but_side_story_specials_stay_separate(
    client, monkeypatch
):
    medias = {
        1: raw_media(
            1,
            "Show",
            episodes=12,
            related=[
                ("SEQUEL", 2, "ANIME", "SPECIAL"),
                ("SIDE_STORY", 7, "ANIME", "OVA"),
                ("SIDE_STORY", 8, "ANIME", "SPECIAL"),
                ("SUMMARY", 9, "ANIME", "MOVIE"),
            ],
        ),
        2: raw_media(
            2,
            "Show Finale Part 1",
            fmt="SPECIAL",
            episodes=1,
            year=2014,
            related=[("PREQUEL", 1, "ANIME", "TV"), ("SEQUEL", 3, "ANIME", "SPECIAL")],
        ),
        3: raw_media(
            3,
            "Show Finale Part 2",
            fmt="SPECIAL",
            episodes=1,
            year=2014,
            related=[("PREQUEL", 2, "ANIME", "SPECIAL")],
        ),
        7: raw_media(
            7, "Show OVA", fmt="OVA", episodes=2, year=2015,
            related=[("SIDE_STORY", 1, "ANIME", "TV")],
        ),
        8: raw_media(
            8, "Show Bonus Special", fmt="SPECIAL", episodes=1, year=2015,
            related=[("SIDE_STORY", 1, "ANIME", "TV")],
        ),
        9: raw_media(
            9, "Show Recap Movie", fmt="MOVIE", episodes=1, year=2015,
            related=[("SUMMARY", 1, "ANIME", "TV")],
        ),
    }
    medias[3]["genres"] = ["Action", "Romance"]

    async def fake_graphql(query, variables, **kwargs):
        if "id_in" in query:
            ids = variables.get("ids") or []
            result = raw_page([medias[i] for i in ids if i in medias])
        elif variables.get("genre_in") == ["Romance"]:
            result = raw_page([medias[3]])
        else:
            result = raw_page([medias[1], medias[8], medias[7], medias[9]])
        if kwargs.get("cache_key"):
            anilist._cache_set(kwargs["cache_key"], result, anilist.MEDIA_TTL_SECONDS)
        return result

    monkeypatch.setattr(anilist, "_graphql", fake_graphql)

    page = asyncio.run(anilist.search_anilist("show", "ANIME", per_page=8))
    results = page["results"]
    grouped = next(item for item in results if item["anilist_id"] == 1)
    assert grouped["genres"] == ["Action"]
    assert grouped["season_ids"] == [1, 2, 3]
    assert grouped["total_units"] == 14
    assert [part["anilist_id"] for part in grouped["seasons"]] == [1, 2, 3]
    assert [part["format"] for part in grouped["seasons"]] == ["TV", "SPECIAL", "SPECIAL"]
    # The OVA, the side-story special and the recap film remain separate.
    assert {item["anilist_id"] for item in results} == {1, 7, 8, 9}
    assert asyncio.run(anilist.search_anilist("show", "ANIME", genre="Romance"))["results"] == []

    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport(medias))
    response = client.post("/api/entries", json={"anilist_id": 3})
    assert response.status_code == 201, response.text
    entry = response.json()
    assert entry["anilist_id"] == 1
    assert entry["category"] == "NON_ROMANCE"
    assert entry["total_units"] == 14
    assert [part["format"] for part in entry["seasons"]] == ["TV", "SPECIAL", "SPECIAL"]

    entry_id = entry["id"]
    first_done = client.patch(
        f"/api/entries/{entry_id}",
        json={"seasons": [{"anilist_id": 1, "progress": 12, "completed": True}]},
    ).json()
    assert first_done["progress"] == 12
    assert [part["completed"] for part in first_done["seasons"]] == [True, False, False]

    locked = client.patch(
        f"/api/entries/{entry_id}",
        json={"seasons": [{"anilist_id": 3, "progress": 1, "completed": True}]},
    ).json()
    assert locked["progress"] == 12
    assert [part["completed"] for part in locked["seasons"]] == [True, False, False]

    finished = client.patch(
        f"/api/entries/{entry_id}",
        json={
            "seasons": [
                {"anilist_id": 2, "progress": 1, "completed": True},
                {"anilist_id": 3, "progress": 1, "completed": True},
            ]
        },
    ).json()
    assert finished["progress"] == 14
    assert finished["user_completed"] is True
    assert [part["format"] for part in finished["seasons"]] == ["TV", "SPECIAL", "SPECIAL"]

    client.patch(f"/api/entries/{entry_id}", json={"romance_override": "ROMANCE"}).raise_for_status()
    assert client.post("/api/sync/anilist").json()["updated"] == 1
    refreshed = client.get("/api/entries").json()[0]
    assert refreshed["category"] == "ROMANCE"
    assert refreshed["genres"] == ["Action"]
    assert refreshed["progress"] == 14


def test_adding_after_search_reuses_cached_franchise_without_new_requests(client, monkeypatch):
    medias = _season_chain(6)
    calls = []

    async def fake_graphql(query, variables, **kwargs):
        cache_key = kwargs.get("cache_key")
        if cache_key:
            cached, fresh = anilist._cache_get(cache_key)
            if cached is not None and fresh:
                return cached
        calls.append(variables)
        if "id_in" in query:
            ids = variables.get("ids") or []
            result = raw_page([medias[i] for i in ids if i in medias])
        elif "id" in variables:
            result = {"Media": medias[variables["id"]]}
        else:
            result = raw_page(list(medias.values()))
        if cache_key:
            anilist._cache_set(cache_key, result, anilist.MEDIA_TTL_SECONDS)
        return result

    monkeypatch.setattr(anilist, "_graphql", fake_graphql)

    page = asyncio.run(anilist.search_anilist("show", "ANIME", per_page=8))
    assert page["results"][0]["season_ids"] == [1, 2, 3, 4, 5, 6]
    calls.clear()

    response = client.post("/api/entries", json={"anilist_id": 1})
    assert response.status_code == 201, response.text
    entry = response.json()
    assert [part["anilist_id"] for part in entry["seasons"]] == [1, 2, 3, 4, 5, 6]
    assert calls == []


def test_next_release_for_announced_future_season(client, monkeypatch):
    medias = {
        1: raw_media(
            1,
            "Show",
            episodes=12,
            year=2020,
            related=[("SEQUEL", 2, "ANIME", "TV")],
        ),
        2: raw_media(
            2,
            "Show Season 2",
            episodes=12,
            year=2027,
            status="NOT_YET_RELEASED",
            start_date={"year": 2027, "month": 12, "day": 21},
            related=[("PREQUEL", 1, "ANIME", "TV")],
        ),
    }
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport(medias))

    created = client.post("/api/entries", json={"anilist_id": 1}).json()
    assert created["status"] == "RELEASING"
    # One released part needs no multi-part checklist, but the announced
    # sequel is still reported as the next release.
    assert created["seasons"] == []
    assert created["next_release"] == {
        "kind": "premiere",
        "part_id": 2,
        "format": "TV",
        "label": "Season 2",
        "episode": None,
        "at": None,
        "date": "2027-12-21",
        "date_precision": "day",
        "title": "Show Season 2",
    }
    # Editing progress keeps the announced release metadata intact.
    patched = client.patch(
        f"/api/entries/{created['id']}", json={"progress": 4}
    ).json()
    assert patched["next_release"]["label"] == "Season 2"


def test_next_release_for_announced_sequel_movie(client, monkeypatch):
    medias = {
        1: raw_media(
            1,
            "Show",
            episodes=12,
            year=2020,
            related=[("SEQUEL", 2, "ANIME", "MOVIE")],
        ),
        2: raw_media(
            2,
            "Show Movie",
            fmt="MOVIE",
            episodes=1,
            year=2021,
            related=[
                ("PREQUEL", 1, "ANIME", "TV"),
                ("SEQUEL", 3, "ANIME", "MOVIE"),
            ],
        ),
        3: raw_media(
            3,
            "Show Movie 2",
            fmt="MOVIE",
            episodes=1,
            status="NOT_YET_RELEASED",
            start_date={"year": 2027, "month": 12},
            related=[("PREQUEL", 2, "ANIME", "MOVIE")],
        ),
    }
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport(medias))

    entry = client.post("/api/entries", json={"anilist_id": 1}).json()
    assert [part["anilist_id"] for part in entry["seasons"]] == [1, 2]
    release = entry["next_release"]
    assert release["kind"] == "premiere"
    assert release["part_id"] == 3
    assert release["format"] == "MOVIE"
    assert release["label"] == "Movie 2"
    assert release["date"] == "2027-12"
    assert release["date_precision"] == "month"


def test_next_release_uses_cumulative_next_episode_number(client, monkeypatch):
    airing_at = int(time.time()) + 3 * 86400
    medias = {
        1: raw_media(
            1,
            "Show",
            episodes=12,
            year=2020,
            related=[("SEQUEL", 2, "ANIME", "TV")],
        ),
        2: raw_media(
            2,
            "Show Season 2",
            episodes=12,
            year=2022,
            status="RELEASING",
            related=[("PREQUEL", 1, "ANIME", "TV")],
            next_airing={"airingAt": airing_at, "episode": 5},
        ),
    }
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport(medias))

    entry = client.post("/api/entries", json={"anilist_id": 1}).json()
    assert entry["next_airing_at"] == airing_at
    assert entry["next_airing_episode"] == 17
    assert entry["next_release"] == {
        "kind": "episode",
        "part_id": 2,
        "format": "TV",
        "label": "Season 2",
        "episode": 17,
        "at": airing_at,
        "date": None,
        "date_precision": None,
        "title": "Show Season 2",
    }


def test_next_release_for_standalone_unreleased_anime(client, monkeypatch):
    medias = {
        7: raw_media(
            7,
            "Upcoming Show",
            year=2027,
            status="NOT_YET_RELEASED",
            start_date={"year": 2027, "month": 12, "day": 21},
        )
    }
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport(medias))

    response = client.post("/api/entries", json={"anilist_id": 7})
    assert response.status_code == 201, response.text
    entry = response.json()
    assert entry["status"] == "NOT_YET_RELEASED"
    assert entry["next_release"]["kind"] == "premiere"
    assert entry["next_release"]["label"] == "Season 1"
    assert entry["next_release"]["date"] == "2027-12-21"
    status_ids = [item["anilist_id"] for item in client.get("/api/status").json()]
    assert 7 in status_ids


def test_legacy_entry_picks_up_next_release_on_first_list(client, monkeypatch):
    medias = {
        1: raw_media(
            1,
            "Show",
            episodes=12,
            year=2020,
            related=[("SEQUEL", 2, "ANIME", "TV")],
        ),
        2: raw_media(
            2,
            "Show Season 2",
            episodes=12,
            status="NOT_YET_RELEASED",
            start_date={"year": 2027, "month": 12, "day": 21},
            related=[("PREQUEL", 1, "ANIME", "TV")],
        ),
    }
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO media_entries (
                anilist_id, title, media_type, status, total_units,
                latest_aired_unit, progress, user_completed, rank_position,
                season_ids, seasons
            ) VALUES (1, 'Show', 'ANIME', 'FINISHED', 12, 12, 12, 1, 1, '[1]', '[]')
            """
        )
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport(medias))

    rows = client.get("/api/entries").json()
    entry = rows[0]
    assert entry["next_release"]["part_id"] == 2
    assert entry["next_release"]["label"] == "Season 2"
    assert entry["next_release"]["date"] == "2027-12-21"


def test_short_tv_seasons_group_and_missing_season_year_uses_start_date(client, monkeypatch):
    medias = {
        1: raw_media(
            1,
            "Short Show",
            fmt="TV_SHORT",
            episodes=12,
            year=2023,
            related=[("SEQUEL", 2, "ANIME", "TV_SHORT")],
        ),
        2: raw_media(
            2,
            "Short Show 2",
            fmt="TV_SHORT",
            episodes=12,
            year=2024,
            start_date={"year": 2024, "month": 4, "day": 2},
            related=[("PREQUEL", 1, "ANIME", "TV_SHORT")],
        ),
    }
    medias[2]["seasonYear"] = None
    transport = _fake_anilist_transport(medias)

    async def fake_graphql(query, variables, **kwargs):
        if "search" in variables:
            return raw_page([medias[1], medias[2]])
        return await transport(query, variables, **kwargs)

    monkeypatch.setattr(anilist, "_graphql", fake_graphql)

    page = asyncio.run(anilist.search_anilist("short show", "ANIME", per_page=8))
    assert len(page["results"]) == 1
    grouped = page["results"][0]
    assert grouped["season_ids"] == [1, 2]
    assert grouped["total_units"] == 24
    assert [(part["format"], part["season_year"]) for part in grouped["seasons"]] == [
        ("TV", 2023),
        ("TV", 2024),
    ]

    created = client.post("/api/entries", json={"anilist_id": 2})
    assert created.status_code == 201
    entry = created.json()
    assert entry["season_ids"] == [1, 2]
    assert entry["total_units"] == 24


def test_franchise_parts_in_same_year_order_by_start_date(client, monkeypatch):
    medias = {
        1: raw_media(
            1,
            "Show",
            episodes=12,
            year=2020,
            related=[
                ("SEQUEL", 20, "ANIME", "MOVIE"),
                ("SEQUEL", 11, "ANIME", "MOVIE"),
            ],
        ),
        20: raw_media(
            20,
            "Show Later Movie",
            fmt="MOVIE",
            episodes=1,
            year=2021,
            start_date={"year": 2021, "month": 10, "day": 1},
            related=[("PREQUEL", 1, "ANIME", "TV")],
        ),
        11: raw_media(
            11,
            "Show Early Movie",
            fmt="MOVIE",
            episodes=1,
            year=2021,
            start_date={"year": 2021, "month": 1, "day": 1},
            related=[("PREQUEL", 1, "ANIME", "TV")],
        ),
    }
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport(medias))

    entry = client.post("/api/entries", json={"anilist_id": 1}).json()
    assert [part["anilist_id"] for part in entry["seasons"]] == [1, 11, 20]


def test_manga_catalog_checks_ongoing_chapters_on_forced_refresh(client, monkeypatch):
    manga = raw_media(30, "Ongoing Series", media_type="MANGA", fmt="MANGA", status="RELEASING")
    manga.update(chapters=50, idMal=300, externalLinks=[])
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport({30: manga}))
    canonical = "299f205c-aa9f-45ed-ba0f-d1b39f8e6d3e"
    calls = []

    class CatalogClient:
        async def get(self, url, **kwargs):
            calls.append(url)
            if url.endswith("/manga"):
                payload = [
                    {
                        "id": canonical,
                        "attributes": {"title": {"en": "Ongoing Series"}, "links": {"mal": "300"}},
                    }
                ]
            else:
                assert url.endswith(f"/manga/{canonical}/feed")
                payload = [{"attributes": {"chapter": "55"}}]
            return httpx.Response(200, json={"data": payload}, request=httpx.Request("GET", url))

    monkeypatch.setattr(anilist, "_http_client", CatalogClient)
    created = client.post("/api/entries", json={"anilist_id": 30}).json()
    assert created["latest_aired_unit"] == 50
    assert calls == []

    refreshed = client.post("/api/sync/anilist")
    assert refreshed.status_code == 200
    assert entries.get_entry(created["id"])["latest_aired_unit"] == 55
    assert any(url.endswith("/manga") for url in calls)


def test_manga_catalog_uses_native_title_fallback(client, monkeypatch):
    manga = raw_media(
        31,
        "Romaji Name",
        media_type="MANGA",
        fmt="MANGA",
        status="RELEASING",
        english="English Name",
    )
    manga["title"]["native"] = "Native Name"
    manga.update(chapters=None, idMal=310, externalLinks=[])
    monkeypatch.setattr(anilist, "_graphql", _fake_anilist_transport({31: manga}))
    canonical = "09a1c2a8-acde-432d-808b-eadf6afbf604"
    search_titles = []

    class CatalogClient:
        async def get(self, url, **kwargs):
            if url.endswith("/manga"):
                title = kwargs["params"]["title"]
                search_titles.append(title)
                payload = (
                    [
                        {
                            "id": canonical,
                            "attributes": {"title": {"en": "Native Name"}, "links": {"mal": "310"}},
                        }
                    ]
                    if title == "Native Name"
                    else []
                )
            else:
                payload = [{"attributes": {"chapter": "12"}}]
            return httpx.Response(200, json={"data": payload}, request=httpx.Request("GET", url))

    monkeypatch.setattr(anilist, "_http_client", CatalogClient)
    created = client.post("/api/entries", json={"anilist_id": 31}).json()
    assert created["latest_aired_unit"] == 12
    assert search_titles == ["Romaji Name", "English Name", "Native Name"]


def test_webtoon_mobile_viewer_links_and_season_subjects():
    assert manga_releases.publisher_page(
        {"externalLinks": [{"url": "https://m.webtoons.com/en/fantasy/title/viewer?title_no=77&episode_no=1"}]}
    ) == ("WEBTOON (English)", "https://www.webtoons.com/en/fantasy/title/list?title_no=77")
    markup = (
        '<li data-episode-no="13"><span class="subj"><span>Season 2 Episode 12</span></span>'
        '<span class="date">Jan 1, 2020</span></li>'
        '<li data-episode-no="11"><span class="subj"><span>＃１１</span></span>'
        '<span class="date">Jan 1, 2020</span></li>'
    )
    assert manga_releases.parse_chapter_listing("WEBTOON (English)", markup) == (12, None, None)
