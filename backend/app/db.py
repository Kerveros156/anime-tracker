"""SQLite storage for Anime Tracker.

A single local ``tracker.db`` file lives at the project root (override with the
``TRACKER_DB_PATH`` environment variable). All helpers are tiny synchronous
functions; FastAPI endpoints are async and only touch SQLite for short bursts.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from . import config


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp, e.g. ``2026-12-29T21:30:00+00:00``."""

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def db_path() -> Path:
    raw = os.getenv("TRACKER_DB_PATH")
    if raw:
        return Path(raw).expanduser().resolve()
    return (config.data_dir() / "tracker.db").resolve()


def get_conn() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 8000")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    """Yield a connection inside a transaction; commit on success."""

    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS media_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    anilist_id INTEGER UNIQUE,
    title TEXT NOT NULL,
    media_type TEXT NOT NULL CHECK (media_type IN ('ANIME', 'MANGA')),
    cover_image TEXT,
    status TEXT NOT NULL DEFAULT 'FINISHED'
        CHECK (status IN ('RELEASING', 'FINISHED', 'NOT_YET_RELEASED', 'HIATUS', 'CANCELLED')),
    total_units INTEGER,
    latest_aired_unit INTEGER,
    next_airing_at INTEGER,
    next_airing_episode INTEGER,
    progress INTEGER NOT NULL DEFAULT 0,
    user_completed INTEGER NOT NULL DEFAULT 0,
    rank_position INTEGER,
    category_rank INTEGER,
    media_rank INTEGER,
    romance_override TEXT,
    next_chapter_date TEXT,
    liked_notes TEXT,
    disliked_notes TEXT,
    genres TEXT NOT NULL DEFAULT '[]',
    last_synced_at TEXT,
    season_ids TEXT NOT NULL DEFAULT '[]',
    seasons TEXT NOT NULL DEFAULT '[]',
    next_release TEXT
);

CREATE INDEX IF NOT EXISTS idx_media_entries_rank ON media_entries (rank_position);
CREATE INDEX IF NOT EXISTS idx_media_entries_anilist ON media_entries (anilist_id);

CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    tool_calls TEXT,
    model_used TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recommendations_cache (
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

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Query/response cache for the free AniList GraphQL API.
CREATE TABLE IF NOT EXISTS anilist_cache (
    cache_key TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chat_messages_created ON chat_messages (created_at);
"""

DEFAULT_SETTINGS: dict[str, str] = {
    "default_model": config.DEFAULT_MODEL,
    "num_ctx": str(config.DEFAULT_NUM_CTX),
    "keep_alive": config.DEFAULT_KEEP_ALIVE,
    "romance_category": "0",
    "separate_media_rankings": "0",
}


def init_db() -> None:
    """Create all tables and seed default settings if missing."""

    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = get_conn()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.executescript(SCHEMA)
        # Older databases predate grouped TV-season entries.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(media_entries)")}
        if "season_ids" not in columns:
            conn.execute("ALTER TABLE media_entries ADD COLUMN season_ids TEXT NOT NULL DEFAULT '[]'")
        if "seasons" not in columns:
            conn.execute("ALTER TABLE media_entries ADD COLUMN seasons TEXT NOT NULL DEFAULT '[]'")
        if "next_release" not in columns:
            conn.execute("ALTER TABLE media_entries ADD COLUMN next_release TEXT")
        if "category_rank" not in columns:
            conn.execute("ALTER TABLE media_entries ADD COLUMN category_rank INTEGER")
        if "media_rank" not in columns:
            conn.execute("ALTER TABLE media_entries ADD COLUMN media_rank INTEGER")
        if "romance_override" not in columns:
            conn.execute("ALTER TABLE media_entries ADD COLUMN romance_override TEXT")
        if "next_chapter_date" not in columns:
            conn.execute("ALTER TABLE media_entries ADD COLUMN next_chapter_date TEXT")
        # Index is created after the migration above so pre-category databases
        # do not fail on a missing column during SCHEMA execution.
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_media_entries_category_rank "
            "ON media_entries (category_rank)"
        )
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )
        conn.commit()
    finally:
        conn.close()


@contextmanager
def read_session() -> Iterator[sqlite3.Connection]:
    conn = get_conn()
    try:
        yield conn
    finally:
        conn.close()
