"""Offline tests for the optional managed-browser watch/read tracking."""

from __future__ import annotations

import json

import pytest

from app import adblock, entries, tracking


class FakeProcess:
    def __init__(self, cmd, **kwargs):
        self.cmd = cmd
        self.kwargs = kwargs
        self.terminated = False
        self.killed = False

    def poll(self):
        return 0 if (self.terminated or self.killed) else None

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.killed = True


@pytest.fixture()
def tracking_env(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    monkeypatch.setenv("ANIME_TRACKER_DATA_DIR", str(data_dir))
    monkeypatch.setattr(tracking, "browser_available", lambda: True)
    spawned: list[FakeProcess] = []

    def fake_spawn(session_id, api_base):
        proc = FakeProcess([session_id, api_base])
        spawned.append(proc)
        return proc

    monkeypatch.setattr(tracking, "_spawn_browser", fake_spawn)
    tracking.reset_runtime_for_tests()
    yield {"data_dir": data_dir, "spawned": spawned}
    tracking.reset_runtime_for_tests()


def add_entry(client, title, media_type="MANGA", **extra):
    response = client.post(
        "/api/entries", json={"title": title, "media_type": media_type, **extra}
    )
    assert response.status_code == 201, response.text
    return response.json()


def enable(client):
    response = client.post("/api/tracking/feature", json={"action": "enable"})
    assert response.status_code == 200, response.text
    return response.json()


def open_tracking(client, entry_id):
    response = client.post("/api/tracking/open", json={"entry_id": entry_id})
    assert response.status_code == 200, response.text
    return response.json()


def observe(client, session_id, snapshots=None, **extra):
    payload = {"session_id": session_id, "snapshots": snapshots or [], **extra}
    response = client.post("/api/tracking/browser/observe", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


WEEB_SERIES_KEY = "01J76XY7E9FNDZ1DBBM6PBJPFK"
WEEB_SERIES_URL = f"https://weebcentral.com/series/{WEEB_SERIES_KEY}"


def top_snapshot(url, facts, *, title="", visibility="visible", videos=None):
    return [
        {
            "frameId": "top",
            "top": True,
            "href": url,
            "title": title,
            "visibility": visibility,
            "videos": videos or [],
            "facts": facts,
        }
    ]


# ---------------------------------------------------------------------------
# Feature lifecycle
# ---------------------------------------------------------------------------


def test_feature_defaults_and_lifecycle(client, tracking_env):
    status = client.get("/api/tracking/status").json()
    assert status["state"] == "unset"
    assert status["enabled"] is False
    assert status["installed"] is False
    assert status["browser_available"] is True
    assert {item["id"] for item in status["sources"]} == {"animepahe", "weebcentral"}
    assert status["active_session"] is None

    declined = client.post("/api/tracking/feature", json={"action": "decline"}).json()
    assert declined["state"] == "not_installed"
    assert declined["enabled"] is False

    # A declined feature can still be enabled later from Settings.
    enabled = enable(client)
    assert enabled["state"] == "enabled"
    assert enabled["enabled"] is True
    assert enabled["installed"] is True

    disabled = client.post("/api/tracking/feature", json={"action": "disable"}).json()
    assert disabled["state"] == "disabled"
    assert disabled["enabled"] is False
    assert disabled["installed"] is True

    removed = client.post("/api/tracking/feature", json={"action": "uninstall"}).json()
    assert removed["state"] == "not_installed"
    assert removed["installed"] is False

    bad = client.post("/api/tracking/feature", json={"action": "explode"})
    assert bad.status_code == 422


def test_open_requires_feature_enabled(client, tracking_env):
    entry = add_entry(client, "One Piece")
    response = client.post("/api/tracking/open", json={"entry_id": entry["id"]})
    assert response.status_code == 409
    assert response.json()["code"] == "tracking_disabled"


def test_uninstall_removes_profile_filters_links_and_events(client, tracking_env):
    enable(client)
    entry = add_entry(client, "One Piece")
    client.post(
        "/api/tracking/link",
        json={"entry_id": entry["id"], "series_url": WEEB_SERIES_URL, "series_title": "One Piece"},
    )
    data_dir = tracking_env["data_dir"]
    (data_dir / "tracking" / "profile").mkdir(parents=True, exist_ok=True)
    (data_dir / "tracking" / "profile" / "cookie.bin").write_bytes(b"x" * 64)
    (data_dir / "tracking" / "adblock").mkdir(parents=True, exist_ok=True)
    (data_dir / "tracking" / "adblock" / "easylist.txt").write_text("||ads.test^\n", encoding="utf-8")

    status = client.get("/api/tracking/status").json()
    assert status["storage_bytes"] > 0
    assert len(status["links"]) == 1

    removed = client.post("/api/tracking/feature", json={"action": "uninstall"}).json()
    assert removed["storage_bytes"] == 0
    assert removed["links"] == []
    assert removed["events"] == []
    assert not (data_dir / "tracking" / "profile").exists()
    assert not (data_dir / "tracking" / "adblock").exists()
    # The list entry and its progress survive removing the feature.
    assert client.get("/api/entries").json()[0]["title"] == "One Piece"


# ---------------------------------------------------------------------------
# Links
# ---------------------------------------------------------------------------


def test_link_crud_and_validation(client, tracking_env):
    enable(client)
    manga = add_entry(client, "One Piece", "MANGA", progress=12, total_units=1200)
    anime = add_entry(client, "One Piece", "ANIME")

    # Wrong media type for the source.
    response = client.post(
        "/api/tracking/link",
        json={"entry_id": anime["id"], "series_url": WEEB_SERIES_URL},
    )
    assert response.status_code == 422

    linked = client.post(
        "/api/tracking/link",
        json={"entry_id": manga["id"], "series_url": WEEB_SERIES_URL + "/One-Piece", "series_title": "One Piece"},
    )
    assert linked.status_code == 200, linked.text
    link = linked.json()["link"]
    assert link["source"] == "weebcentral"
    assert link["series_key"] == WEEB_SERIES_KEY
    assert link["series_url"] == WEEB_SERIES_URL
    assert linked.json()["links"][0]["entry_title"] == "One Piece"

    # Unsupported URL.
    bad = client.post(
        "/api/tracking/link",
        json={"entry_id": manga["id"], "series_url": "https://example.com/series/abc"},
    )
    assert bad.status_code == 422

    unlinked = client.delete(f"/api/tracking/link/{manga['id']}")
    assert unlinked.status_code == 200
    assert unlinked.json()["links"] == []
    assert client.delete(f"/api/tracking/link/{manga['id']}").status_code == 404


# ---------------------------------------------------------------------------
# Managed browser: search -> link -> chapter progress -> undo
# ---------------------------------------------------------------------------


def test_manga_search_link_read_and_undo(client, tracking_env, monkeypatch):
    monkeypatch.setattr(tracking, "MANGA_LOOSE_DWELL_SECONDS", 0.0)
    enable(client)
    entry = add_entry(client, "One Piece", "MANGA", progress=0, total_units=1200)

    opened = open_tracking(client, entry["id"])
    session = opened["active_session"]
    assert session["entry_id"] == entry["id"]
    assert session["phase"] == "starting"
    session_id = session["id"]
    assert tracking_env["spawned"][0].cmd[0] == session_id

    # Initial check-in asks the window to open the site search page.
    first = observe(client, session_id)
    assert first["ok"] is True
    assert first["navigate"]["url"].startswith("https://weebcentral.com/search?text=One")
    assert first["overlay"] is None

    search_url = "https://weebcentral.com/search?query=One+Piece"
    candidates = [
        {
            "url": WEEB_SERIES_URL,
            "title": "One Piece",
            "context": "One Piece Year: 1997 Status: Ongoing Type: Manga",
        },
        {
            "url": "https://weebcentral.com/series/01J76XY7E9FNDZ1DBBM6PBJXXX",
            "title": "One Piece Party",
            "context": "One Piece Party Year: 2015 Status: Ongoing Type: Manga",
        },
    ]
    result = observe(
        client,
        session_id,
        top_snapshot(search_url, {"searchDone": True, "searchCandidates": candidates}),
    )
    # The confident match is opened first; confirmation is asked on the opened page.
    assert result["overlay"] is None
    assert result["session"]["phase"] == "resolving"
    assert result["session"]["linked"] is False
    assert result["navigate"]["url"] == WEEB_SERIES_URL
    assert client.get("/api/tracking/status").json()["links"] == []

    units = [
        {"url": "https://weebcentral.com/chapters/CH0001", "number": 1, "label": "Chapter 1"},
        {"url": "https://weebcentral.com/chapters/CH0002", "number": 2, "label": "Chapter 2"},
        {"url": "https://weebcentral.com/chapters/CH0003", "number": 3, "label": "Chapter 3"},
    ]
    series_facts = {
        "series": {"key": WEEB_SERIES_KEY, "url": WEEB_SERIES_URL, "title": "One Piece"},
        "unitsBusy": False,
        "units": units,
    }
    series_snapshot = top_snapshot("https://weebcentral.com/series/" + WEEB_SERIES_KEY + "/One-Piece", series_facts)
    result = observe(client, session_id, series_snapshot)
    assert result["overlay"]["title"] == "Is this the right series?"
    assert result["overlay"]["actions"][0]["id"] == "confirm_candidate"
    assert result["session"]["linked"] is False
    assert result["navigate"]["url"] == units[0]["url"]
    assert client.get("/api/tracking/status").json()["links"] == []

    result = observe(
        client,
        session_id,
        series_snapshot,
        action={"action": "confirm_candidate", "value": 0},
    )
    assert result["session"]["linked"] is True
    assert result["session"]["link"]["series_key"] == WEEB_SERIES_KEY
    assert result["overlay"]["tone"] == "success"
    assert len(client.get("/api/tracking/status").json()["links"]) == 1
    assert result["navigate"]["url"] == units[0]["url"]

    chapter1 = top_snapshot(
        units[0]["url"],
        {
            "pageUnit": {
                "number": 1,
                "label": "Chapter 1",
                "seriesKey": WEEB_SERIES_KEY,
                "seriesUrl": WEEB_SERIES_URL,
                "seriesTitle": "One Piece",
            }
        },
        title="Chapter 1 | One Piece | Weeb Central",
    )
    observe(client, session_id, chapter1)
    status = observe(client, session_id, chapter1)
    assert status["session"]["phase"] == "reading"
    assert status["session"]["progress"] == 1
    assert status["session"]["current_label"] == "Chapter 1"
    assert status["overlay"]["title"] == "Chapter 1 marked as read"

    entry_now = client.get("/api/entries").json()[0]
    assert entry_now["progress"] == 1

    # Chapter 2 is picked up the same way (next navigation in the reader).
    chapter2 = top_snapshot(
        units[1]["url"],
        {
            "pageUnit": {
                "number": 2,
                "label": "Chapter 2",
                "seriesKey": WEEB_SERIES_KEY,
                "seriesUrl": WEEB_SERIES_URL,
                "seriesTitle": "One Piece",
            }
        },
    )
    observe(client, session_id, chapter2)
    observe(client, session_id, chapter2)
    assert client.get("/api/entries").json()[0]["progress"] == 2

    # Every automatic update is logged and the latest can be undone.
    status = client.get("/api/tracking/status").json()
    progress_events = [event for event in status["events"] if event["action"] == "progress"]
    assert [event["new_progress"] for event in progress_events] == [2, 1]
    assert progress_events[0]["undoable"] is True
    assert progress_events[1]["undoable"] is False

    undone = client.post(f"/api/tracking/events/{progress_events[0]['id']}/undo")
    assert undone.status_code == 200
    assert client.get("/api/entries").json()[0]["progress"] == 1
    status = undone.json()
    assert [event for event in status["events"] if event["action"] == "progress"][0]["undone"] is True
    # Undoing again is rejected.
    again = client.post(f"/api/tracking/events/{progress_events[0]['id']}/undo")
    assert again.status_code == 422

    # Closing the managed window clears the active session.
    closed = client.post("/api/tracking/close").json()
    assert closed["active_session"] is None
    assert tracking_env["spawned"][-1].terminated is True


def test_confirm_candidate_action_links_and_navigates(client, tracking_env):
    enable(client)
    entry = add_entry(client, "Berserk", "MANGA", progress=4, total_units=400)
    opened = open_tracking(client, entry["id"])
    session_id = opened["active_session"]["id"]

    search_url = "https://weebcentral.com/search?query=Berserk"
    series_key = "01BERSERKKEY0000000000000"
    series_url = f"https://weebcentral.com/series/{series_key}"
    candidates = [
        {
            "url": series_url,
            "title": "Berserk",
            "context": "Berserk Year: 1989 Status: Ongoing Type: Manga",
        }
    ]
    result = observe(
        client,
        session_id,
        top_snapshot(search_url, {"searchDone": True, "searchCandidates": candidates}),
    )
    assert result["overlay"] is None
    assert result["session"]["linked"] is False
    assert result["navigate"]["url"] == series_url
    assert client.get("/api/tracking/status").json()["links"] == []

    units = [
        {
            "url": f"https://weebcentral.com/chapters/BERSERK{i:04d}",
            "number": i,
            "label": f"Chapter {i}",
        }
        for i in range(1, 7)
    ]
    series_facts = {
        "series": {"key": series_key, "url": series_url, "title": "Berserk"},
        "unitsBusy": False,
        "units": units,
    }
    series_snapshot = top_snapshot(series_url, series_facts)
    result = observe(client, session_id, series_snapshot)
    assert result["overlay"]["title"] == "Is this the right series?"
    assert result["overlay"]["actions"][0]["id"] == "confirm_candidate"
    assert result["session"]["linked"] is False
    assert result["navigate"]["url"] == units[4]["url"]
    assert client.get("/api/tracking/status").json()["links"] == []

    result = observe(
        client,
        session_id,
        series_snapshot,
        action={"action": "confirm_candidate", "value": 0},
    )
    assert result["session"]["linked"] is True
    assert result["session"]["link"]["series_key"] == series_key
    assert result["navigate"]["url"] == units[4]["url"]
    assert result["session"]["target_unit"] == 5
    assert result["overlay"]["tone"] == "success"

    links = client.get("/api/tracking/status").json()["links"]
    assert len(links) == 1
    assert links[0]["series_title"] == "Berserk"


def test_rejecting_auto_opened_candidate_returns_to_search(client, tracking_env):
    enable(client)
    entry = add_entry(client, "Berserk", "MANGA", progress=4, total_units=400)
    session_id = open_tracking(client, entry["id"])["active_session"]["id"]

    search_url = "https://weebcentral.com/search?query=Berserk"
    wrong_key = "01WRONGKEY0000000000000000"
    wrong_url = f"https://weebcentral.com/series/{wrong_key}"
    right_key = "01RIGHTKEY0000000000000000"
    right_url = f"https://weebcentral.com/series/{right_key}"
    candidates = [
        {"url": wrong_url, "title": "Berserk", "context": "Berserk Year: 1989 Status: Ongoing Type: Manga"}
    ]
    result = observe(
        client,
        session_id,
        top_snapshot(search_url, {"searchDone": True, "searchCandidates": candidates}),
    )
    assert result["navigate"]["url"] == wrong_url
    assert result["overlay"] is None

    series_facts = {
        "series": {"key": wrong_key, "url": wrong_url, "title": "Berserk"},
        "unitsBusy": False,
        "units": [
            {"url": f"https://weebcentral.com/chapters/WRONG{i:04d}", "number": i, "label": f"Chapter {i}"}
            for i in range(1, 7)
        ],
    }
    result = observe(client, session_id, top_snapshot(wrong_url, series_facts))
    assert result["overlay"]["actions"][1]["id"] == "reject_candidate"
    assert result["session"]["linked"] is False

    result = observe(
        client,
        session_id,
        top_snapshot(wrong_url, series_facts),
        action={"action": "reject_candidate"},
    )
    assert result["overlay"] is None
    assert result["session"]["linked"] is False
    assert result["navigate"]["url"].startswith("https://weebcentral.com/search?text=Berserk")
    assert client.get("/api/tracking/status").json()["links"] == []

    # The rejected series is not auto-opened again; the user picks from the matches.
    result = observe(
        client,
        session_id,
        top_snapshot(
            search_url,
            {
                "searchDone": True,
                "searchCandidates": [
                    {"url": wrong_url, "title": "Berserk", "context": "Berserk Year: 1989 Status: Ongoing Type: Manga"},
                    {"url": right_url, "title": "Berserk", "context": "Berserk Year: 1989 Status: Ongoing Type: Manga"},
                ],
            },
        ),
    )
    assert result["overlay"]["actions"][0]["id"] == "choose_candidate"
    assert "That wasn't the right series" in result["overlay"]["body"]
    assert result["session"]["linked"] is False


def test_manual_series_page_prompts_before_linking(client, tracking_env):
    enable(client)
    entry = add_entry(client, "Vinland Saga", "MANGA")
    session_id = open_tracking(client, entry["id"])["active_session"]["id"]
    observe(client, session_id)

    page_url = "https://weebcentral.com/series/01VINLANDKEY00000000000000/Vinland-Saga"
    facts = {
        "series": {"key": "01VINLANDKEY00000000000000", "url": page_url, "title": "Vinland Saga"},
        "unitsBusy": False,
        "units": [
            {"url": "https://weebcentral.com/chapters/VIN0001", "number": 1, "label": "Chapter 1"}
        ],
    }
    result = observe(client, session_id, top_snapshot(page_url, facts))
    assert result["overlay"]["title"] == "Link “Vinland Saga” to your list?"
    assert result["session"]["linked"] is False
    assert client.get("/api/tracking/status").json()["links"] == []

    result = observe(
        client,
        session_id,
        top_snapshot(page_url, facts),
        action={"action": "link_current_series"},
    )
    assert result["session"]["linked"] is True
    assert result["session"]["link"]["series_key"] == "01VINLANDKEY00000000000000"
    # Units were already visible on the page, so the next chapter opens next.
    assert result["navigate"]["url"] == "https://weebcentral.com/chapters/VIN0001"


def test_unlinked_series_page_without_page_unit_does_not_crash(client, tracking_env):
    enable(client)
    entry = add_entry(client, "Vinland Saga", "ANIME", progress=0, total_units=24)
    session_id = open_tracking(client, entry["id"])["active_session"]["id"]
    observe(client, session_id)

    page_url = "https://animepahe.pw/anime/01a2b3c4-d5e6-7890-abcd-ef1234567890"
    result = observe(
        client,
        session_id,
        top_snapshot(page_url, {"series": {"key": "01a2b3c4-d5e6-7890-abcd-ef1234567890", "url": page_url, "title": "Vinland Saga"}}),
    )
    assert result["overlay"]["title"] == "Link “Vinland Saga” to your list?"
    assert result["session"]["linked"] is False


def test_anime_watch_progress_and_next_episode(client, tracking_env):
    enable(client)
    entry = add_entry(
        client,
        "Frieren",
        "ANIME",
        progress=0,
        total_units=12,
        status="FINISHED",
        latest_aired_unit=12,
    )
    anime_key = "0a1b2c3d-0000-1111-2222-333344445555"
    series_url = f"https://animepahe.pw/anime/{anime_key}"
    response = client.post(
        "/api/tracking/link",
        json={
            "entry_id": entry["id"],
            "series_url": series_url,
            "series_title": "Sousou no Frieren",
        },
    )
    assert response.status_code == 200, response.text

    session_id = open_tracking(client, entry["id"])["active_session"]["id"]
    observe(client, session_id)
    episode_urls = [
        f"https://animepahe.pw/play/{anime_key}/epppp001",
        f"https://animepahe.pw/play/{anime_key}/epppp002",
    ]
    series_facts = {
        "series": {"key": anime_key, "url": series_url, "title": "Sousou no Frieren"},
        "unitsBusy": False,
        "units": [
            {"url": episode_urls[0], "number": 1, "label": "Episode 1"},
            {"url": episode_urls[1], "number": 2, "label": "Episode 2"},
        ],
    }
    result = observe(client, session_id, top_snapshot(series_url, series_facts))
    assert result["navigate"]["url"] == episode_urls[0]

    ep1_facts = {
        "pageUnit": {
            "number": 1,
            "label": "Episode 1",
            "seriesKey": anime_key,
            "seriesUrl": series_url,
            "seriesTitle": "Sousou no Frieren",
        }
    }
    # Partial playback does not advance progress.
    observe(
        client,
        session_id,
        top_snapshot(
            episode_urls[0],
            ep1_facts,
            videos=[{"duration": 1400.0, "currentTime": 300.0, "ended": False}],
        ),
    )
    assert client.get("/api/entries").json()[0]["progress"] == 0

    # Rewatching episode 1 at >= 90% confirms it, but forward-only progress
    # means the next episode is now suggested.
    result = observe(
        client,
        session_id,
        [
            {
                "frameId": "top",
                "top": True,
                "href": episode_urls[0],
                "title": "Episode 1",
                "visibility": "visible",
                "videos": [],
                "facts": ep1_facts,
            },
            {
                "frameId": "player",
                "top": False,
                "href": "https://kwik.si/e/abc",
                "title": "Kwik",
                "visibility": "visible",
                "videos": [{"duration": 1400.0, "currentTime": 1350.0, "ended": False}],
                "facts": {},
            },
        ],
    )
    assert client.get("/api/entries").json()[0]["progress"] == 1
    assert result["session"]["progress"] == 1
    assert result["overlay"]["title"] == "Episode 1 watched"
    assert result["overlay"]["actions"][0]["id"] == "next_unit"
    assert result["overlay"]["actions"][0]["value"] == 2

    # The overlay button advances to episode 2.
    result = observe(
        client,
        session_id,
        top_snapshot(episode_urls[0], ep1_facts),
        action={"action": "next_unit", "value": 2},
    )
    assert result["navigate"]["url"] == episode_urls[1]

    # A different series' episode is never counted.
    other_facts = {
        "pageUnit": {
            "number": 2,
            "label": "Episode 2",
            "seriesKey": "ffffffff-ffff-ffff-ffff-ffffffffffff",
            "seriesUrl": "https://animepahe.pw/anime/ffffffff-ffff-ffff-ffff-ffffffffffff",
            "seriesTitle": "Other Show",
        }
    }
    result = observe(client, session_id, top_snapshot(episode_urls[1], other_facts))
    assert result["session"]["progress"] == 1
    assert result["overlay"]["title"] == "Not tracking this page"

    # Deleting a linked list entry removes its tracking link too.
    client.delete(f"/api/entries/{entry['id']}")
    assert client.get("/api/tracking/status").json()["links"] == []


def test_anime_completion_marks_entry_completed(client, tracking_env):
    enable(client)
    entry = add_entry(client, "Short Show", "ANIME", progress=0, total_units=1, status="FINISHED")
    anime_key = "abc12345-0000-1111-2222-333344445555"
    series_url = f"https://animepahe.pw/anime/{anime_key}"
    client.post(
        "/api/tracking/link",
        json={"entry_id": entry["id"], "series_url": series_url, "series_title": "Short Show"},
    )
    session_id = open_tracking(client, entry["id"])["active_session"]["id"]
    observe(client, session_id)
    episode_url = f"https://animepahe.pw/play/{anime_key}/eps001"
    facts = {
        "pageUnit": {
            "number": 1,
            "label": "Episode 1",
            "seriesKey": anime_key,
            "seriesUrl": series_url,
            "seriesTitle": "Short Show",
        }
    }
    result = observe(
        client,
        session_id,
        top_snapshot(
            episode_url,
            facts,
            videos=[{"duration": 100.0, "currentTime": 100.0, "ended": True}],
        ),
    )
    assert result["session"]["progress"] == 1
    assert result["overlay"]["title"] == "Episode 1 watched"
    data = client.get("/api/entries").json()[0]
    assert data["progress"] == 1
    assert data["user_completed"] is True


def set_entry_seasons(entry_id, seasons):
    import os
    import sqlite3

    with sqlite3.connect(os.environ["TRACKER_DB_PATH"]) as conn:
        conn.execute(
            "UPDATE media_entries SET seasons = ? WHERE id = ?",
            (json.dumps(seasons), int(entry_id)),
        )


def make_season(anilist_id, title, episodes, progress, *, format="TV", year=2020):
    return {
        "anilist_id": anilist_id,
        "title": title,
        "format": format,
        "episodes": episodes,
        "latest_aired_unit": episodes,
        "season_year": year,
        "status": "FINISHED",
        "progress": progress,
        "completed": progress >= episodes,
    }


def test_grouped_seasons_map_to_season_local_episode(client, tracking_env):
    enable(client)
    seasons = [
        make_season(9001, "Rascal Does Not Dream of Bunny Girl Senpai", 13, 13, year=2018),
        make_season(9002, "Rascal Does Not Dream of a Dreaming Girl", 1, 1, format="MOVIE", year=2019),
        make_season(9003, "Rascal Does Not Dream of a Sister Venturing Out", 1, 1, format="MOVIE", year=2023),
        make_season(9004, "Rascal Does Not Dream of a Knapsack Kid", 1, 1, format="MOVIE", year=2023),
        make_season(9005, "Rascal Does Not Dream of Santa Claus", 13, 12, year=2025),
        make_season(9006, "Rascal Does Not Dream of a Dear Friend", 1, 0, format="MOVIE", year=2026),
    ]
    entry = add_entry(
        client,
        "Rascal Does Not Dream of Bunny Girl Senpai",
        "ANIME",
        progress=28,
        total_units=30,
        status="FINISHED",
    )
    set_entry_seasons(entry["id"], seasons)

    opened = open_tracking(client, entry["id"])
    session = opened["active_session"]
    assert session["caught_up"] is False
    assert session["season_title"] == "Rascal Does Not Dream of Santa Claus"
    assert session["target_unit"] == 13
    first = observe(client, session["id"])
    assert "at_query=Rascal%20Does%20Not%20Dream%20of%20Santa%20Claus" in first["navigate"]["url"]
    assert "at_fallback=Rascal%20Does%20Not%20Dream%20of%20Bunny%20Girl%20Senpai" in first["navigate"]["url"]

    series_key = "c072fcf2-fee5-5028-083e-bc725e396ee9"
    series_url = f"https://animepahe.pw/anime/{series_key}"
    search_url = "https://animepahe.pw/?at_query=Rascal+Does+Not+Dream+of+Santa+Claus"
    candidates = [
        {
            "url": "https://animepahe.pw/anime/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
            "title": "Rascal Does Not Dream of Bunny Girl Senpai",
            "context": "Year: 2018 TV FINISHED",
            "year": 2018,
        },
        {
            "url": series_url,
            "title": "Rascal Does Not Dream of Santa Claus",
            "context": "Year: 2025 TV FINISHED",
            "year": 2025,
        },
    ]
    result = observe(
        client,
        session["id"],
        top_snapshot(search_url, {"searchDone": True, "searchCandidates": candidates}),
    )
    assert result["overlay"] is None
    assert result["session"]["linked"] is False
    assert result["navigate"]["url"] == f"{series_url}#at-target=13"

    episode_urls = [
        f"https://animepahe.pw/play/{series_key}/eps{i:03d}" for i in range(1, 14)
    ]
    series_facts = {
        "series": {
            "key": series_key,
            "url": series_url,
            "title": "Rascal Does Not Dream of Santa Claus",
        },
        "unitsBusy": False,
        "units": [
            {"url": episode_urls[i - 1], "number": i, "label": f"Episode {i}"}
            for i in range(1, 14)
        ],
    }
    series_snapshot = top_snapshot(series_url, series_facts)
    result = observe(client, session["id"], series_snapshot)
    assert result["overlay"]["actions"][0]["id"] == "confirm_candidate"
    assert "Santa Claus" in result["overlay"]["body"]
    assert "season" in result["overlay"]["body"].lower()
    assert result["session"]["linked"] is False
    assert result["navigate"]["url"] == episode_urls[12]
    assert client.get("/api/tracking/status").json()["links"] == []

    result = observe(
        client,
        session["id"],
        series_snapshot,
        action={"action": "confirm_candidate", "value": 0},
    )
    assert result["session"]["linked"] is True
    assert result["session"]["link"]["series_key"] == series_key
    assert result["navigate"]["url"] == episode_urls[12]
    assert result["session"]["target_unit"] == 13

    episode_facts = {
        "pageUnit": {
            "number": 13,
            "label": "Episode 13",
            "seriesKey": series_key,
            "seriesUrl": series_url,
            "seriesTitle": "Rascal Does Not Dream of Santa Claus",
        }
    }
    result = observe(
        client,
        session["id"],
        top_snapshot(
            episode_urls[12],
            episode_facts,
            videos=[{"duration": 1400.0, "currentTime": 1400.0, "ended": True}],
        ),
    )
    assert result["session"]["progress"] == 29
    assert result["session"]["current_label"] == "Episode 13 · Rascal Does Not Dream of Santa Claus"
    assert result["overlay"]["title"] == "Episode 13 · Rascal Does Not Dream of Santa Claus watched"
    assert result["overlay"]["actions"][0]["id"] == "next_season"
    assert "Dear Friend" in result["overlay"]["actions"][0]["label"]
    data = client.get("/api/entries").json()[0]
    assert data["progress"] == 29
    season_progress = {item["title"]: item["progress"] for item in data["seasons"]}
    assert season_progress["Rascal Does Not Dream of Santa Claus"] == 13
    assert season_progress["Rascal Does Not Dream of a Dear Friend"] == 0


def test_continuing_episode_numbers_map_to_season_local_target(client, tracking_env):
    enable(client)
    seasons = [
        make_season(9201, "Blue Box", 25, 25, year=2024),
        make_season(9202, "Blue Box Season 2", 12, 10, year=2026),
    ]
    entry = add_entry(
        client,
        "Blue Box",
        "ANIME",
        progress=35,
        total_units=37,
        status="RELEASING",
        latest_aired_unit=37,
    )
    set_entry_seasons(entry["id"], seasons)
    series_key = "85e7a7c3-fa13-ef2f-38ad-68d1ab612bac"
    series_url = f"https://animepahe.pw/anime/{series_key}"
    linked = client.post(
        "/api/tracking/link",
        json={"entry_id": entry["id"], "series_url": series_url, "series_title": "Blue Box Season 2"},
    )
    assert linked.status_code == 200

    opened = open_tracking(client, entry["id"])
    session = opened["active_session"]
    assert session["season_title"] == "Blue Box Season 2"
    assert session["target_unit"] == 11
    first = observe(client, session["id"])
    assert first["navigate"]["url"] == f"{series_url}#at-target=11"

    unit_urls = {
        num: f"https://animepahe.pw/play/{series_key}/abs{num}"
        for num in range(26, 38)
    }
    series_facts = {
        "series": {"key": series_key, "url": series_url, "title": "Blue Box Season 2"},
        "unitsBusy": False,
        "units": [
            {"url": unit_urls[num], "number": num, "label": f"Episode {num}"}
            for num in range(26, 38)
        ],
    }
    result = observe(client, session["id"], top_snapshot(series_url, series_facts))
    # Local episode 11 of season 2 is site episode 36.
    assert result["navigate"]["url"] == unit_urls[36]

    episode_facts = {
        "pageUnit": {
            "number": 36,
            "label": "Episode 36",
            "seriesKey": series_key,
            "seriesUrl": series_url,
            "seriesTitle": "Blue Box Season 2",
        }
    }
    result = observe(
        client,
        session["id"],
        top_snapshot(
            unit_urls[36],
            episode_facts,
            videos=[{"duration": 1400.0, "currentTime": 1400.0, "ended": True}],
        ),
    )
    assert result["session"]["progress"] == 36
    assert result["session"]["current_label"] == "Episode 11 · Blue Box Season 2"
    assert result["overlay"]["title"] == "Episode 11 · Blue Box Season 2 watched"
    assert result["overlay"]["actions"][0]["label"] == "Watch next: Episode 12 · Blue Box Season 2"
    assert result["overlay"]["actions"][0]["value"] == 37
    data = client.get("/api/entries").json()[0]
    assert data["progress"] == 36
    assert {s["title"]: s["progress"] for s in data["seasons"]}["Blue Box Season 2"] == 11

    result = observe(
        client,
        session["id"],
        top_snapshot(
            unit_urls[36],
            episode_facts,
            videos=[{"duration": 1400.0, "currentTime": 1400.0, "ended": True}],
        ),
        action={"action": "next_unit", "value": 37},
    )
    assert result["navigate"]["url"] == unit_urls[37]

    result = observe(
        client,
        session["id"],
        top_snapshot(
            unit_urls[37],
            {
                "pageUnit": {
                    "number": 37,
                    "label": "Episode 37",
                    "seriesKey": series_key,
                    "seriesUrl": series_url,
                    "seriesTitle": "Blue Box Season 2",
                }
            },
            videos=[{"duration": 1400.0, "currentTime": 1400.0, "ended": True}],
        ),
    )
    assert result["session"]["progress"] == 37
    assert result["session"]["current_label"] == "Episode 12 · Blue Box Season 2"
    data = client.get("/api/entries").json()[0]
    assert data["progress"] == 37
    assert {s["title"]: s["progress"] for s in data["seasons"]}["Blue Box Season 2"] == 12


def test_completed_grouped_entry_opens_caught_up_without_invalid_target(client, tracking_env):
    enable(client)
    seasons = [
        make_season(9101, "Kimetsu no Yaiba", 26, 26, year=2019),
        make_season(9102, "Kimetsu no Yaiba: Mugen Ressha-hen (TV)", 7, 7, year=2021),
        make_season(9103, "Kimetsu no Yaiba: Yuukaku-hen", 11, 11, year=2022),
        make_season(9104, "Kimetsu no Yaiba: Katanakaji no Sato-hen", 11, 11, year=2023),
        make_season(9105, "Kimetsu no Yaiba: Hashira Geiko-hen", 8, 8, year=2024),
        make_season(9106, "Kimetsu no Yaiba Movie", 1, 1, format="MOVIE", year=2025),
    ]
    entry = add_entry(
        client,
        "Demon Slayer: Kimetsu no Yaiba",
        "ANIME",
        progress=64,
        total_units=64,
        status="RELEASING",
        latest_aired_unit=64,
        user_completed=True,
    )
    set_entry_seasons(entry["id"], seasons)

    opened = open_tracking(client, entry["id"])
    session = opened["active_session"]
    assert session["caught_up"] is True
    first = observe(client, session["id"])
    assert "at_query=Demon%20Slayer" in first["navigate"]["url"]
    assert "Movie" not in first["navigate"]["url"]

    series_key = "11111111-2222-3333-4444-555555555555"
    series_url = f"https://animepahe.pw/anime/{series_key}"
    search_url = "https://animepahe.pw/?at_query=Demon+Slayer"
    candidates = [
        {
            "url": series_url,
            "title": "Demon Slayer: Kimetsu no Yaiba",
            "context": "Year: 2019 TV FINISHED",
            "year": 2019,
        }
    ]
    result = observe(
        client,
        session["id"],
        top_snapshot(search_url, {"searchDone": True, "searchCandidates": candidates}),
    )
    assert result["overlay"] is None
    assert result["session"]["linked"] is False
    assert result["navigate"]["url"] == f"{series_url}#at-target=26"

    series_facts = {
        "series": {
            "key": series_key,
            "url": series_url,
            "title": "Demon Slayer: Kimetsu no Yaiba",
        },
        "unitsBusy": False,
        "units": [
            {"url": f"https://animepahe.pw/play/{series_key}/eps{i:03d}", "number": i, "label": f"Episode {i}"}
            for i in range(1, 27)
        ],
    }
    series_snapshot = top_snapshot(series_url, series_facts)
    result = observe(client, session["id"], series_snapshot)
    assert result["overlay"]["title"] == "Is this the right series?"
    assert "all caught up" in result["overlay"]["body"]
    assert result["overlay"]["actions"][0]["id"] == "confirm_candidate"
    assert result["session"]["linked"] is False
    # No episode navigation was queued for an already-complete entry.
    assert result["navigate"]["url"] == f"{series_url}#at-target=26"
    assert client.get("/api/tracking/status").json()["links"] == []

    result = observe(
        client,
        session["id"],
        series_snapshot,
        action={"action": "confirm_candidate", "value": 0},
    )
    assert result["session"]["linked"] is True
    assert result["session"]["caught_up"] is True
    assert result["overlay"]["title"] == "You're all caught up"
    assert result["overlay"]["actions"][0]["id"] == "dismiss"
    assert result["navigate"]["url"] == f"{series_url}#at-target=26"
    assert result["session"]["phase"] == "linked"
    assert client.get("/api/entries").json()[0]["progress"] == 64


def test_challenge_page_shows_help_overlay(client, tracking_env):
    enable(client)
    entry = add_entry(client, "One Piece", "ANIME", total_units=100)
    session_id = open_tracking(client, entry["id"])["active_session"]["id"]
    result = observe(
        client,
        session_id,
        top_snapshot(
            "https://animepahe.pw/",
            {"challenge": True},
            title="Just a moment...",
        ),
    )
    assert result["session"]["phase"] == "challenge"
    assert result["overlay"]["title"] == "Finish the site check in this window"


def test_browser_fatal_error_is_reported(client, tracking_env):
    enable(client)
    entry = add_entry(client, "One Piece", "MANGA")
    session_id = open_tracking(client, entry["id"])["active_session"]["id"]
    result = observe(client, session_id, fatal="WebView2 did not start")
    assert result["stop"] is True
    status = client.get("/api/tracking/status").json()
    assert status["active_session"] is None
    assert status["browser_error"] == "WebView2 did not start"


# ---------------------------------------------------------------------------
# Ad blocking filter helpers
# ---------------------------------------------------------------------------


def test_adblock_parse_and_matching():
    text = "\n".join(
        [
            "! comment",
            "[Adblock Plus 2.0]",
            "||doubleclick.net^",
            "||ads.example.com^$third-party",
            "||scoped.example.net^$domain=foo.com",
            "||badfilter.example.org^$badfilter",
            "||tracker.test/ads.js",
            "||cdn.jsdelivr.net/npm/@adshield/",
            "||googleapis.com^*/gen_204?",
            "||csp.example.com^$csp=default-src 'self'",
            "example.com##.ad-banner",
            "@@||allowed.example.com^",
            "||nope",
            "0.0.0.0 singlelabel",
            "||plain.test$script",
        ]
    )
    domains = adblock.parse_domain_rules(text)
    assert "doubleclick.net" in domains
    assert "ads.example.com" in domains
    assert "plain.test" in domains
    # Path-scoped rules must never turn a shared CDN/API host into a block.
    assert "tracker.test" not in domains
    assert "cdn.jsdelivr.net" not in domains
    assert "googleapis.com" not in domains
    assert "csp.example.com" not in domains
    assert "scoped.example.net" not in domains
    assert "badfilter.example.org" not in domains
    assert "allowed.example.com" not in domains
    assert "singlelabel" not in domains

    filters = adblock.FilterSet(domains=set(adblock.SEED_DOMAINS) | domains)
    assert filters.is_blocked("https://sub.doubleclick.net/pagead/js/adsbygoogle.js")
    assert filters.is_blocked("http://ads.example.com/banner.png")
    assert not filters.is_blocked("https://weebcentral.com/series/abc")
    assert not filters.is_blocked("not a url")
    assert filters.is_blocked("") is False


def test_adblock_cache_roundtrip(tmp_path):
    cache_dir = tmp_path / "adblock"
    cache_dir.mkdir()
    for name, _url in adblock.FILTER_URLS:
        (cache_dir / name).write_text("! cached\n||ads.test^\n", encoding="utf-8")
    import time

    (cache_dir / "meta.json").write_text(
        json.dumps({"updated_at": time.time(), "parser_version": adblock.PARSER_VERSION}),
        encoding="utf-8",
    )

    filters = adblock.load_filters(cache_dir, download=False)
    assert filters.downloaded is True
    assert filters.is_blocked("https://ads.test/x.js")
    assert filters.is_blocked("http://googlesyndication.com/ads.js")  # seed

    # The derived JSON cache is preferred on the next start.
    (cache_dir / "domains.json").write_text(json.dumps(["cached-ads.test"]), encoding="utf-8")
    cached = adblock.load_filters(cache_dir, download=False)
    assert cached.is_blocked("https://cached-ads.test/x.js")


def test_managed_browser_host_policy_and_agent_guards():
    import tracking_browser

    # Genuine site/player/asset hosts stay reachable.
    assert tracking_browser._allowed_host("animepahe.pw")
    assert tracking_browser._allowed_host("kwik.cx")
    assert tracking_browser._allowed_host("challenges.cloudflare.com")
    assert tracking_browser._asset_host("cdn.jsdelivr.net")
    # Rotating ad domains are not allowlisted, and lookalike suffixes fail.
    assert not tracking_browser._allowed_host("ou.forgrowshaslik.cyou")
    assert not tracking_browser._asset_host("cdn.jsdelivr.net.evil.test")
    assert not tracking_browser._asset_host("evilcdn.jsdelivr.net")

    agent = tracking_browser.build_agent_js()
    assert "Object.defineProperty(window, 'open'" in agent
    assert "FakeNotification" in agent
    assert "cleanAdOverlays" in agent
    assert "AD_OVERLAY_RE" in agent
    # Overlay host must never be attached to the Document node itself (a push
    # racing with navigation would turn it into documentElement / blank page).
    assert "document).appendChild(" not in agent
    assert "const parent = document.body || document.documentElement;" in agent
    assert "overlayRetryTimer" in agent
    assert "docId" in agent
    # AnimePahe episode-list loading keeps retrying / falls back to the DOM.
    assert "X-Requested-With" in agent
    assert "res.status === 403" in agent
    assert "latePoll" in agent


def test_push_overlay_retries_until_page_agent_confirms(tmp_path):
    import logging

    import tracking_browser

    browser = tracking_browser.ManagedBrowser(
        api_base="http://127.0.0.1:9",
        session_id="s1",
        data_dir=tmp_path,
        logger_=logging.getLogger("test.tracking_browser"),
    )
    browser._top_href = "https://animepahe.pw/play/x/y"
    browser._top_doc_id = "doc1"
    calls = []
    results = [False, False, True]

    def fake_evaluate(script):
        calls.append(script)
        return results.pop(0) if results else True

    browser._evaluate = fake_evaluate
    overlay = {"id": "o1", "title": "Hi", "body": "Body", "actions": []}

    browser._push_overlay(overlay)
    assert len(calls) == 1
    # Not confirmed by the page agent yet -> must be retried next tick.
    browser._push_overlay(overlay)
    assert len(calls) == 2
    browser._push_overlay(overlay)
    assert len(calls) == 3
    # Confirmed on this document -> no redundant pushes.
    browser._push_overlay(overlay)
    assert len(calls) == 3
    # A new document (navigation/reload) re-pushes the same overlay.
    browser._top_doc_id = "doc2"
    browser._push_overlay(overlay)
    assert len(calls) == 4
    assert "__atSetOverlay" in calls[-1]
