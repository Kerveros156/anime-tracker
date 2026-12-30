"""Offline tests for the core backend: settings, entries, ranking, Status rules,
backup export, tool functions (local ones) and Ollama offline handling.

No network calls are made: AniList and Ollama are either avoided or pointed at
an unreachable local port.
"""

from __future__ import annotations

import asyncio
import json
from datetime import date, timedelta

import pytest

from app import config, entries, tools


def add_manual(client, title, media_type="ANIME", **extra):
    payload = {"title": title, "media_type": media_type, **extra}
    response = client.post("/api/entries", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def titles(client, path="/api/entries"):
    response = client.get(path)
    assert response.status_code == 200, response.text
    return [(item["title"], item["rank_position"]) for item in response.json()]


# ---------------------------------------------------------------------------
# Health, settings, export
# ---------------------------------------------------------------------------


def test_health_and_default_settings(client):
    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["version"] == config.APP_VERSION
    assert health["packaged"] is False
    assert "database_path" in health

    settings = client.get("/api/settings").json()
    assert settings == {
        "default_model": "gemma4:12b",
        "num_ctx": 32768,
        "keep_alive": "5m",
        "ui_theme": "editorial",
        "romance_category": False,
        "separate_media_rankings": False,
    }

    assert client.get("/api/stats").json() == {
        "entries": 0,
        "active": 0,
        "anime": 0,
        "manga": 0,
        "ranked": 0,
        "categories": {"NON_ROMANCE": 0, "ROMANCE": 0},
    }


def test_settings_update_and_validation(client):
    response = client.put(
        "/api/settings",
        json={"default_model": "qwen3.5:9b", "num_ctx": 65536, "keep_alive": "1h", "ui_theme": "classic"},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "default_model": "qwen3.5:9b",
        "num_ctx": 65536,
        "keep_alive": "1h",
        "ui_theme": "classic",
        "romance_category": False,
        "separate_media_rankings": False,
    }
    assert client.get("/api/settings").json()["num_ctx"] == 65536

    # Partial updates keep the other values.
    partial = client.put("/api/settings", json={"keep_alive": "30m"})
    assert partial.status_code == 200
    assert partial.json()["num_ctx"] == 65536
    assert partial.json()["keep_alive"] == "30m"
    assert partial.json()["ui_theme"] == "classic"

    # Theme updates are validated, normalized and persisted.
    assert client.put("/api/settings", json={"ui_theme": " Phosphor "}).status_code == 200
    assert client.get("/api/settings").json()["ui_theme"] == "phosphor"

    # The Romance split toggle is a boolean setting.
    toggled = client.put("/api/settings", json={"romance_category": True})
    assert toggled.status_code == 200
    assert toggled.json()["romance_category"] is True
    assert client.get("/api/settings").json()["romance_category"] is True
    assert client.put("/api/settings", json={"romance_category": False}).json()["romance_category"] is False
    assert client.put("/api/settings", json={"romance_category": "maybe"}).status_code == 422

    for bad in (
        {"num_ctx": 70000},
        {"num_ctx": 1024},
        {"keep_alive": "soon"},
        {"keep_alive": ""},
        {"default_model": "   "},
        {"ui_theme": "Not A Theme!"},
        {"ui_theme": ""},
        {"unexpected": True},
    ):
        rejected = client.put("/api/settings", json=bad)
        assert rejected.status_code == 422, (bad, rejected.text)

    # Limits are inclusive.
    assert client.put("/api/settings", json={"num_ctx": 2048}).status_code == 200
    assert client.put("/api/settings", json={"num_ctx": 65536}).status_code == 200
    assert client.put("/api/settings", json={"keep_alive": "-1"}).status_code == 200
    assert client.put("/api/settings", json={"keep_alive": "0"}).status_code == 200
    assert client.put("/api/settings", json={"ui_theme": "editorial"}).status_code == 200


def test_export_backup_contains_all_sections(client):
    add_manual(client, "Export Me", total_units=12, progress=3)
    response = client.get("/api/export")
    assert response.status_code == 200
    assert response.headers["content-disposition"].startswith(
        'attachment; filename="anime-tracker-backup-'
    )
    body = response.json()
    assert body["app"] == "Anime Tracker"
    assert body["settings"]["default_model"] == "gemma4:12b"
    assert [entry["title"] for entry in body["media_entries"]] == ["Export Me"]
    assert body["chat_messages"] == []
    assert body["recommendations_cache"] == []
    assert body["counts"]["media_entries"] == 1


# ---------------------------------------------------------------------------
# Entries, strict ranking and Status rules
# ---------------------------------------------------------------------------


def test_manual_entry_ranking_and_editing(client):
    first = add_manual(client, "Alpha Show", total_units=12, progress=2)
    second = add_manual(client, "Beta Manga", media_type="MANGA", status="RELEASING")
    third = add_manual(client, "Gamma Show", media_type="ANIME", status="RELEASING", total_units=24, latest_aired_unit=10)

    assert [first["rank_position"], second["rank_position"], third["rank_position"]] == [1, 2, 3]
    assert first["latest_aired_unit"] == 12  # defaults to total_units for finished shows
    assert titles(client) == [("Alpha Show", 1), ("Beta Manga", 2), ("Gamma Show", 3)]

    # Moving an entry to rank 1 shifts the others down, keeping ranks contiguous.
    moved = client.patch(f"/api/entries/{second['id']}", json={"rank_position": 1})
    assert moved.status_code == 200, moved.text
    assert moved.json()["rank_position"] == 1
    assert titles(client) == [("Beta Manga", 1), ("Alpha Show", 2), ("Gamma Show", 3)]

    # Out-of-range ranks clamp to the ends.
    clamped = client.patch(f"/api/entries/{third['id']}", json={"rank_position": 99})
    assert clamped.status_code == 200
    assert clamped.json()["rank_position"] == 3
    top = client.patch(f"/api/entries/{third['id']}", json={"rank_position": 1})
    assert top.json()["rank_position"] == 1
    assert titles(client) == [("Gamma Show", 1), ("Beta Manga", 2), ("Alpha Show", 3)]

    # Filters keep the global order.
    assert titles(client, "/api/entries?media_type=MANGA") == [("Beta Manga", 2)]
    assert titles(client, "/api/entries?media_type=ANIME") == [
        ("Gamma Show", 1),
        ("Alpha Show", 3),
    ]

    # Notes, progress and completion persist; progress clamps to total units.
    edited = client.patch(
        f"/api/entries/{first['id']}",
        json={
            "progress": 99,
            "liked_notes": "  Great world building  ",
            "disliked_notes": "Slow start",
            "user_completed": True,
        },
    )
    assert edited.status_code == 200, edited.text
    body = edited.json()
    assert body["progress"] == 12
    assert body["liked_notes"] == "Great world building"
    assert body["disliked_notes"] == "Slow start"
    assert body["user_completed"] is True

    # Deleting renumbers the remaining entries 1..N.
    deleted = client.delete(f"/api/entries/{second['id']}")
    assert deleted.status_code == 200
    assert titles(client) == [("Gamma Show", 1), ("Alpha Show", 2)]

    stats = client.get("/api/stats").json()
    assert stats == {
        "entries": 2,
        "active": 1,
        "anime": 2,
        "manga": 0,
        "ranked": 2,
        "categories": {"NON_ROMANCE": 2, "ROMANCE": 0},
    }


def test_manual_entry_validation_and_not_found(client):
    missing_type = client.post("/api/entries", json={"title": "No Type"})
    assert missing_type.status_code == 422
    assert missing_type.json()["code"] == "validation_error"

    missing_title = client.post("/api/entries", json={"title": "   ", "media_type": "ANIME"})
    assert missing_title.status_code == 422

    bad_type = client.post("/api/entries", json={"title": "X", "media_type": "BOOK"})
    assert bad_type.status_code == 422

    bad_status = client.post(
        "/api/entries", json={"title": "X", "media_type": "ANIME", "status": "DROPPED"}
    )
    assert bad_status.status_code == 422

    assert client.patch("/api/entries/9999", json={"progress": 1}).status_code == 404
    assert client.delete("/api/entries/9999").status_code == 404
    assert client.get("/api/entries?media_type=BOOK").status_code == 422


def test_status_shows_only_active_unfinished_entries(client):
    finished_watched = add_manual(
        client, "Finished Watched", status="FINISHED", total_units=12, progress=12
    )
    finished_partial = add_manual(
        client, "Finished Partial", status="FINISHED", total_units=12, progress=5
    )
    airing = add_manual(
        client, "Airing Show", status="RELEASING", total_units=24, latest_aired_unit=10, progress=10
    )
    airing_caught_up = add_manual(
        client, "Airing Ahead", status="RELEASING", total_units=24, latest_aired_unit=10, progress=12
    )
    not_yet = add_manual(client, "Not Yet", status="NOT_YET_RELEASED")
    completed_airing = add_manual(
        client, "Completed Airing", status="RELEASING", user_completed=True, progress=3
    )
    hiatus = add_manual(client, "Hiatus Manga", media_type="MANGA", status="HIATUS")
    cancelled = add_manual(client, "Cancelled Show", status="CANCELLED")

    active_names = [entry["title"] for entry in client.get("/api/status").json()]
    assert "Finished Watched" not in active_names
    assert "Finished Partial" in active_names
    assert "Airing Show" in active_names
    assert "Airing Ahead" in active_names  # still releasing
    assert "Not Yet" in active_names
    assert "Completed Airing" in active_names  # still releasing stays visible
    assert "Hiatus Manga" in active_names
    assert "Cancelled Show" in active_names

    # Marking the finished, partially watched show as completed hides it from Status.
    marked = client.patch(
        f"/api/entries/{finished_partial['id']}",
        json={"user_completed": True, "progress": 12},
    )
    assert marked.status_code == 200
    active_names = [entry["title"] for entry in client.get("/api/status").json()]
    assert "Finished Partial" not in active_names

    status_anime = [entry["title"] for entry in client.get("/api/status?media_type=ANIME").json()]
    assert "Hiatus Manga" not in status_anime

    stats = client.get("/api/stats").json()
    assert stats["entries"] == 8
    assert stats["anime"] == 7
    assert stats["manga"] == 1
    assert stats["active"] == len(active_names)


# ---------------------------------------------------------------------------
# Tool functions (local paths only)
# ---------------------------------------------------------------------------


def test_local_tool_functions(client):
    first = add_manual(client, "Tool Alpha", total_units=12, progress=2, liked_notes="Charming")
    add_manual(client, "Tool Beta", media_type="MANGA", status="RELEASING")
    add_manual(client, "Tool Gamma", total_units=24, progress=24, user_completed=True)

    rankings = asyncio.run(tools.execute_tool("get_my_rankings", {"limit": 2}))
    assert rankings["total_ranked"] == 3
    assert rankings["returned"] == 2
    assert [item["title"] for item in rankings["entries"]] == ["Tool Alpha", "Tool Beta"]
    assert rankings["entries"][0]["liked_notes"] == "Charming"

    anime_only = asyncio.run(tools.execute_tool("get_my_rankings", {"media_type": "anime", "limit": "1"}))
    assert anime_only["total_ranked"] == 2
    assert [item["title"] for item in anime_only["entries"]] == ["Tool Alpha"]

    watching = asyncio.run(tools.execute_tool("get_my_watching_list", {}))
    assert [item["title"] for item in watching["entries"]] == ["Tool Alpha", "Tool Beta"]

    updated = asyncio.run(
        tools.execute_tool(
            "add_or_update_entry",
            {
                "title": "tool alpha",
                "progress": "5",
                "liked_notes": "Even better on rewatch",
            },
        )
    )
    assert updated["action"] == "updated"
    assert updated["entry"]["progress"] == 5
    assert updated["entry"]["liked_notes"] == "Even better on rewatch"
    assert any("progress" in change for change in updated["changed"])

    ranked = asyncio.run(tools.execute_tool("set_rank", {"title": "Tool Gamma", "rank_position": 1}))
    assert ranked["new_rank"] == 1
    assert titles(client) == [("Tool Gamma", 1), ("Tool Alpha", 2), ("Tool Beta", 3)]

    upcoming = asyncio.run(tools.execute_tool("get_upcoming_releases", {"days": "7"}))
    assert upcoming["days_ahead"] == 7
    assert upcoming["count"] == 0

    with pytest.raises(Exception) as excinfo:
        asyncio.run(tools.execute_tool("get_my_rankings", {"media_type": "BOOKS"}))
    assert "ANIME or MANGA" in str(excinfo.value)

    with pytest.raises(Exception) as excinfo:
        asyncio.run(tools.execute_tool("not_a_real_tool", {}))
    assert "Unknown tool" in str(excinfo.value)


def test_due_premiere_and_chapter_appear_in_release_answers(client):
    anime = add_manual(client, "Season premiere", status="RELEASING")
    manga = add_manual(client, "Manga release", media_type="MANGA", status="RELEASING")
    target = (date.today() + timedelta(days=11)).isoformat()
    entries.update_entry(anime["id"], {"next_release": {
        "kind": "premiere", "label": "Season 3", "date": target, "date_precision": "day",
    }})
    response = client.patch(f"/api/entries/{manga['id']}", json={
        "latest_aired_unit": 18, "next_chapter_date": target,
    })
    assert response.status_code == 200
    assert response.json()["next_release"]["date"] == target
    result = tools.get_upcoming_releases(30)
    assert [item["kind"] for item in result["releases"]] == ["premiere", "chapter"]
    assert result["releases"][0]["airing_at"] is None
    assert tools.get_upcoming_releases(7)["count"] == 0

    answer = client.post("/api/chat/stream", json={"message": "Are there any anime releasing in the next 30 days?"})
    events = [json.loads(line) for line in answer.text.splitlines()]
    assert events[-1]["type"] == "done"
    content = events[-1]["message"]["content"]
    assert "Season premiere" in content and "Season 3" in content and target in content
    assert "Manga release" not in content


def test_tool_result_summaries():
    assert (
        tools.summarize_tool_result("get_my_rankings", {}, {"total_ranked": 3}, None)
        == "3 ranked entries"
    )
    assert (
        tools.summarize_tool_result("get_my_watching_list", {}, {"count": 1}, None)
        == "1 active entry"
    )
    assert (
        tools.summarize_tool_result("search_anilist", {}, {"count": 0}, None)
        == "No matches"
    )
    assert (
        tools.summarize_tool_result("set_rank", {}, {"title": "Berserk", "new_rank": 1}, None)
        == "Moved “Berserk” to #1"
    )
    assert (
        tools.summarize_tool_result("add_or_update_entry", {}, None, "No AniList title found.")
        == "No AniList title found."
    )


# ---------------------------------------------------------------------------
# Ollama offline handling
# ---------------------------------------------------------------------------


def test_ollama_offline_is_reported_friendly(client, monkeypatch):
    monkeypatch.setattr("app.config.OLLAMA_URL", "http://127.0.0.1:9")

    tags = client.get("/api/ollama/tags")
    assert tags.status_code == 200
    assert tags.json()["online"] is False
    assert tags.json()["models"] == []
    assert "ollama serve" in tags.json()["error"]

    ps = client.get("/api/ollama/ps")
    assert ps.status_code == 200
    assert ps.json()["online"] is False

    unload = client.post("/api/ollama/unload", json={})
    assert unload.status_code == 503
    assert unload.json()["code"] == "ollama_offline"
    assert "ollama serve" in unload.json()["error"]

    switch = client.post("/api/ollama/switch", json={"model": "gemma4:12b"})
    assert switch.status_code == 503
    assert switch.json()["code"] == "ollama_offline"
