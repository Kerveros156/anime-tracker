"""Offline tests for AniList search season grouping, type filtering and caching.

No network calls are made: GraphQL transports are replaced with fakes.
"""

from __future__ import annotations

import asyncio
import json

import httpx

from app import anilist


def raw_media(media_id, title, *, media_type="ANIME", fmt="TV", year=2013, related=()):
    relations = []
    for relation_type, node_id, node_type, node_format in related:
        relations.append(
            {
                "relationType": relation_type,
                "node": {"id": node_id, "type": node_type, "format": node_format},
            }
        )
    return {
        "id": media_id,
        "title": {"romaji": title, "english": title, "userPreferred": title},
        "coverImage": {
            "extraLarge": f"https://s4.anilist.co/file/anilistcdn/media/anime/cover/large/bx{media_id}.jpg",
            "large": f"https://s4.anilist.co/file/anilistcdn/media/anime/cover/large/bx{media_id}.jpg",
            "medium": f"https://s4.anilist.co/file/anilistcdn/media/anime/cover/medium/bx{media_id}.jpg",
        },
        "type": media_type,
        "format": fmt,
        "status": "FINISHED",
        "episodes": 25 if media_type == "ANIME" else None,
        "chapters": None if media_type == "ANIME" else 100,
        "volumes": None,
        "genres": ["Action"],
        "averageScore": 80,
        "popularity": 1000,
        "seasonYear": year,
        "description": "desc",
        "relations": {"edges": relations},
    }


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
