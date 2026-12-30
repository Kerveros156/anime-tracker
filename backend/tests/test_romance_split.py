"""Tests for the optional Romance split: two independent rankings.

With the setting on, entries are ranked in two separate lists:
``ROMANCE`` (romance anime + romance manga) and ``NON_ROMANCE`` (everything
else). Ranks restart at 1 in each list and are never compared across lists.
Turning the setting off restores a single global ranking.
"""

from __future__ import annotations

import asyncio
import sqlite3

from app import db, tools


def add_manual(client, title, media_type="ANIME", genres=None, **extra):
    payload = {"title": title, "media_type": media_type, **extra}
    if genres is not None:
        payload["genres"] = genres
    response = client.post("/api/entries", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def set_split(client, enabled: bool):
    response = client.put("/api/settings", json={"romance_category": enabled})
    assert response.status_code == 200, response.text
    assert response.json()["romance_category"] is enabled


def entries_by_title(client, path="/api/entries"):
    response = client.get(path)
    assert response.status_code == 200, response.text
    return {item["title"]: item for item in response.json()}


def test_existing_database_migrates_category_rank_column(tmp_path, monkeypatch):
    path = tmp_path / "old-tracker.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE media_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            anilist_id INTEGER UNIQUE,
            title TEXT NOT NULL,
            media_type TEXT NOT NULL CHECK (media_type IN ('ANIME', 'MANGA')),
            cover_image TEXT,
            status TEXT NOT NULL DEFAULT 'FINISHED',
            total_units INTEGER,
            latest_aired_unit INTEGER,
            next_airing_at INTEGER,
            next_airing_episode INTEGER,
            progress INTEGER NOT NULL DEFAULT 0,
            user_completed INTEGER NOT NULL DEFAULT 0,
            rank_position INTEGER,
            liked_notes TEXT,
            disliked_notes TEXT,
            genres TEXT NOT NULL DEFAULT '[]',
            last_synced_at TEXT
        );
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE chat_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            tool_calls TEXT,
            model_used TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE recommendations_cache (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            anilist_id INTEGER NOT NULL UNIQUE,
            title TEXT NOT NULL,
            cover_image TEXT,
            reason TEXT NOT NULL,
            media_type TEXT NOT NULL,
            genres TEXT NOT NULL DEFAULT '[]',
            status TEXT,
            total_units INTEGER,
            created_at TEXT NOT NULL
        );
        CREATE TABLE anilist_cache (
            cache_key TEXT PRIMARY KEY,
            payload TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at REAL NOT NULL
        );
        INSERT INTO media_entries (title, media_type, rank_position)
        VALUES ('Old Entry', 'ANIME', 1);
        """
    )
    conn.commit()
    conn.close()

    monkeypatch.setenv("TRACKER_DB_PATH", str(path))
    db.init_db()

    conn = sqlite3.connect(path)
    try:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(media_entries)")}
        assert {"category_rank", "season_ids", "seasons", "next_release", "media_rank", "romance_override"} <= columns
        indexes = {row[1] for row in conn.execute("PRAGMA index_list(media_entries)")}
        assert "idx_media_entries_category_rank" in indexes
        row = conn.execute(
            "SELECT title, category_rank, rank_position, media_rank FROM media_entries"
        ).fetchone()
        assert row == ("Old Entry", None, 1, None)
        romance_setting = conn.execute(
            "SELECT value FROM settings WHERE key = 'romance_category'"
        ).fetchone()
        assert romance_setting == ("0",)
    finally:
        conn.close()


def test_optional_media_rankings_keep_three_independent_numbered_lists(client):
    add_manual(client, "Anime A")
    add_manual(client, "Manga A", media_type="MANGA")
    anime_b = add_manual(client, "Anime B")
    add_manual(client, "Manga B", media_type="MANGA")
    add_manual(client, "Romance Anime", genres=["Romance"])
    add_manual(client, "Romance Manga", media_type="MANGA", genres=["Romance"])
    set_split(client, True)
    assert entries_by_title(client)["Anime B"]["rank_position"] == 3

    client.put("/api/settings", json={"separate_media_rankings": True}).raise_for_status()
    listed = client.get("/api/entries").json()
    assert [(entry["ranking_category"], entry["rank_position"]) for entry in listed] == [
        ("ANIME", 1), ("ANIME", 2), ("MANGA", 1), ("MANGA", 2), ("ROMANCE", 1), ("ROMANCE", 2)
    ]

    moved = client.patch(f"/api/entries/{anime_b['id']}", json={"rank_position": 1})
    assert moved.status_code == 200
    assert moved.json()["rank_position"] == 1
    listed = entries_by_title(client)
    assert listed["Anime A"]["rank_position"] == 2
    assert listed["Manga B"]["rank_position"] == 2
    assert listed["Romance Manga"]["rank_position"] == 2

    client.put("/api/settings", json={"separate_media_rankings": False}).raise_for_status()
    listed = entries_by_title(client)
    assert [(entry["title"], entry["rank_position"]) for entry in listed.values()] == [
        ("Anime B", 1), ("Manga A", 2), ("Anime A", 3), ("Manga B", 4),
        ("Romance Anime", 1), ("Romance Manga", 2),
    ]


def test_placement_override_moves_titles_and_can_return_to_automatic(client):
    general = add_manual(client, "Action Anime", genres=["Action"])
    romance = add_manual(client, "Romance Manga", media_type="MANGA", genres=["Romance"])
    set_split(client, True)

    general_url = f"/api/entries/{general['id']}"
    romance_url = f"/api/entries/{romance['id']}"
    moved = client.patch(general_url, json={"romance_override": "ROMANCE"}).json()
    assert (moved["category"], moved["rank_position"], moved["genres"]) == ("ROMANCE", 2, ["Action"])
    moved = client.patch(romance_url, json={"romance_override": "NON_ROMANCE"}).json()
    assert (moved["category"], moved["rank_position"], moved["genres"]) == ("NON_ROMANCE", 1, ["Romance"])

    client.put("/api/settings", json={"separate_media_rankings": True}).raise_for_status()
    assert entries_by_title(client)["Romance Manga"]["ranking_category"] == "MANGA"
    assert client.patch(general_url, json={"genres": ["Drama"]}).json()["category"] == "ROMANCE"
    automatic = client.patch(general_url, json={"romance_override": None}).json()
    assert (automatic["ranking_category"], automatic["rank_position"]) == ("ANIME", 1)


def test_split_default_off_uses_single_global_ranking(client):
    add_manual(client, "Anime A")
    add_manual(client, "Romance Anime", genres=["Romance", "Comedy"])
    add_manual(client, "Manga B", media_type="MANGA")
    add_manual(client, "Romance Manga", media_type="MANGA", genres=["Romance"])

    listing = client.get("/api/entries").json()
    assert [(item["title"], item["rank_position"]) for item in listing] == [
        ("Anime A", 1),
        ("Romance Anime", 2),
        ("Manga B", 3),
        ("Romance Manga", 4),
    ]
    # Categories are still reported, but with the split off ranks are global.
    assert [item["category"] for item in listing] == [
        "NON_ROMANCE",
        "ROMANCE",
        "NON_ROMANCE",
        "ROMANCE",
    ]
    anime = client.get("/api/entries?media_type=ANIME").json()
    assert [(item["title"], item["rank_position"]) for item in anime] == [
        ("Anime A", 1),
        ("Romance Anime", 2),
    ]


def test_split_separates_romance_and_non_romance_rankings(client):
    add_manual(client, "Anime A", status="RELEASING")
    add_manual(client, "Manga B", media_type="MANGA")
    add_manual(
        client,
        "Romance Anime",
        genres=["Comedy", "Romance"],
        status="RELEASING",
    )
    add_manual(client, "Romance Manga", media_type="MANGA", genres=["Romance"])
    add_manual(client, "Anime C")

    set_split(client, True)

    listing = client.get("/api/entries").json()
    assert [(item["title"], item["rank_position"], item["category"]) for item in listing] == [
        ("Anime A", 1, "NON_ROMANCE"),
        ("Manga B", 2, "NON_ROMANCE"),
        ("Anime C", 3, "NON_ROMANCE"),
        ("Romance Anime", 1, "ROMANCE"),
        ("Romance Manga", 2, "ROMANCE"),
    ]

    romance = client.get("/api/entries?media_type=ROMANCE").json()
    assert [(item["title"], item["rank_position"]) for item in romance] == [
        ("Romance Anime", 1),
        ("Romance Manga", 2),
    ]
    non_romance = client.get("/api/entries?media_type=NON_ROMANCE").json()
    assert [(item["title"], item["rank_position"]) for item in non_romance] == [
        ("Anime A", 1),
        ("Manga B", 2),
        ("Anime C", 3),
    ]

    status_romance = client.get("/api/status?media_type=ROMANCE").json()
    assert [item["title"] for item in status_romance] == ["Romance Anime"]
    status_all = client.get("/api/status").json()
    assert [item["title"] for item in status_all] == ["Anime A", "Romance Anime"]

    stats = client.get("/api/stats").json()
    assert stats["categories"] == {"NON_ROMANCE": 3, "ROMANCE": 2}
    assert stats["anime"] == 3  # media types are unchanged
    assert stats["manga"] == 2


def test_split_moves_only_shift_their_own_list(client):
    add_manual(client, "Anime A")
    add_manual(client, "Manga B", media_type="MANGA")
    add_manual(client, "Anime C")
    add_manual(client, "Romance Anime", genres=["Romance"])
    add_manual(client, "Romance Manga", media_type="MANGA", genres=["Romance"])
    set_split(client, True)

    by_title = entries_by_title(client)
    moved = client.patch(
        f"/api/entries/{by_title['Anime C']['id']}", json={"rank_position": 1}
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["rank_position"] == 1
    assert moved.json()["category"] == "NON_ROMANCE"

    listing = client.get("/api/entries").json()
    assert [(item["title"], item["rank_position"]) for item in listing] == [
        ("Anime C", 1),
        ("Anime A", 2),
        ("Manga B", 3),
        ("Romance Anime", 1),
        ("Romance Manga", 2),
    ]

    # Moving a romance title cannot change the non-romance ranking.
    by_title = entries_by_title(client)
    client.patch(
        f"/api/entries/{by_title['Romance Manga']['id']}", json={"rank_position": 99}
    )
    romance = client.get("/api/entries?media_type=ROMANCE").json()
    assert [(item["title"], item["rank_position"]) for item in romance] == [
        ("Romance Anime", 1),
        ("Romance Manga", 2),
    ]


def test_split_new_entries_genre_changes_and_deletes_renumber(client):
    add_manual(client, "Anime A")
    add_manual(client, "Manga B", media_type="MANGA", genres=["Action"])
    add_manual(client, "Romance Anime", genres=["Romance"])
    set_split(client, True)

    created_romance = add_manual(
        client, "New Romance", media_type="MANGA", genres=["Romance", "Drama"]
    )
    assert created_romance["category"] == "ROMANCE"
    assert created_romance["rank_position"] == 2

    created_plain = add_manual(client, "New Action", genres=["Action"])
    assert created_plain["category"] == "NON_ROMANCE"
    assert created_plain["rank_position"] == 3

    # Changing genres moves an entry to the other list and renumbers both.
    moved_to_romance = client.patch(
        f"/api/entries/{created_plain['id']}", json={"genres": ["Romance"]}
    )
    assert moved_to_romance.status_code == 200, moved_to_romance.text
    assert moved_to_romance.json()["category"] == "ROMANCE"
    assert moved_to_romance.json()["rank_position"] == 3

    plain = client.get("/api/entries?media_type=NON_ROMANCE").json()
    assert [(item["title"], item["rank_position"]) for item in plain] == [
        ("Anime A", 1),
        ("Manga B", 2),
    ]
    romance = client.get("/api/entries?media_type=ROMANCE").json()
    assert [(item["title"], item["rank_position"]) for item in romance] == [
        ("Romance Anime", 1),
        ("New Romance", 2),
        ("New Action", 3),
    ]

    by_title = entries_by_title(client)
    deleted = client.delete(f"/api/entries/{by_title['Romance Anime']['id']}")
    assert deleted.status_code == 200
    romance = client.get("/api/entries?media_type=ROMANCE").json()
    assert [(item["title"], item["rank_position"]) for item in romance] == [
        ("New Romance", 1),
        ("New Action", 2),
    ]
    plain = client.get("/api/entries?media_type=NON_ROMANCE").json()
    assert [(item["title"], item["rank_position"]) for item in plain] == [
        ("Anime A", 1),
        ("Manga B", 2),
    ]


def test_turning_split_off_restores_one_global_ranking(client):
    add_manual(client, "Anime A")
    add_manual(client, "Romance Anime", genres=["Romance"])
    add_manual(client, "Manga B", media_type="MANGA")
    add_manual(client, "Romance Manga", media_type="MANGA", genres=["Romance"])

    set_split(client, True)
    by_title = entries_by_title(client)
    client.patch(
        f"/api/entries/{by_title['Manga B']['id']}", json={"rank_position": 1}
    )
    split_list = client.get("/api/entries").json()
    assert [(item["title"], item["rank_position"]) for item in split_list] == [
        ("Manga B", 1),
        ("Anime A", 2),
        ("Romance Anime", 1),
        ("Romance Manga", 2),
    ]

    set_split(client, False)
    restored = client.get("/api/entries").json()
    assert [(item["title"], item["rank_position"]) for item in restored] == [
        ("Anime A", 1),
        ("Romance Anime", 2),
        ("Manga B", 3),
        ("Romance Manga", 4),
    ]
    # With the split off, filters use media type again.
    anime = client.get("/api/entries?media_type=ANIME").json()
    assert [item["title"] for item in anime] == ["Anime A", "Romance Anime"]


def test_tools_respect_split_rankings(client):
    add_manual(client, "Anime A")
    add_manual(client, "Romance Anime", genres=["Romance"])
    add_manual(client, "Manga B", media_type="MANGA")
    add_manual(client, "Romance Manga", media_type="MANGA", genres=["Romance"])
    set_split(client, True)

    rankings = asyncio.run(tools.execute_tool("get_my_rankings", {"media_type": "ROMANCE"}))
    assert rankings["total_ranked"] == 2
    assert rankings["romance_split"] is True
    assert [(item["title"], item["rank_position"], item["category"]) for item in rankings["entries"]] == [
        ("Romance Anime", 1, "ROMANCE"),
        ("Romance Manga", 2, "ROMANCE"),
    ]
    assert "two independent lists" in rankings["note"]

    ranked = asyncio.run(
        tools.execute_tool("set_rank", {"title": "Romance Manga", "rank_position": 1})
    )
    assert ranked["new_rank"] == 1
    assert "General" in ranked["note"]
    romance = client.get("/api/entries?media_type=ROMANCE").json()
    assert [(item["title"], item["rank_position"]) for item in romance] == [
        ("Romance Manga", 1),
        ("Romance Anime", 2),
    ]
    non_romance = client.get("/api/entries?media_type=NON_ROMANCE").json()
    assert [(item["title"], item["rank_position"]) for item in non_romance] == [
        ("Anime A", 1),
        ("Manga B", 2),
    ]
