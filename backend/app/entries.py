"""Tracker domain logic: ranked entries, progress, notes, status and sync."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from typing import Any

from . import anilist
from .db import db_path, db_session, read_session, utc_now_iso
from .errors import DuplicateEntryError, EntryError, NotFoundError, ValidationError
from .settings import get_setting

MEDIA_TYPES = ("ANIME", "MANGA")
LIST_FILTER_TYPES = ("ANIME", "MANGA", "ROMANCE", "NON_ROMANCE")
CATEGORY_ORDER = ("NON_ROMANCE", "ROMANCE")
MEDIA_RANKING_ORDER = ("ANIME", "MANGA", "ROMANCE")
STATUSES = ("RELEASING", "FINISHED", "NOT_YET_RELEASED", "HIATUS", "CANCELLED")

# Columns a client (or a chat tool) may change after an entry exists.
_UPDATABLE_FIELDS = {
    "title",
    "cover_image",
    "status",
    "total_units",
    "latest_aired_unit",
    "next_airing_at",
    "next_airing_episode",
    "next_release",
    "next_chapter_date",
    "progress",
    "user_completed",
    "liked_notes",
    "disliked_notes",
    "genres",
    "romance_override",
    "seasons",
}


# ---------------------------------------------------------------------------
# Serialization / lookup helpers
# ---------------------------------------------------------------------------


def is_romance_genres(genres: Any) -> bool:
    if not isinstance(genres, list):
        if isinstance(genres, str):
            try:
                genres = json.loads(genres)
            except (TypeError, ValueError):
                genres = [part.strip() for part in genres.split(",") if part.strip()]
        else:
            genres = []
    return any(str(genre).strip().casefold() == "romance" for genre in genres or [])


def entry_category(genres: Any, romance_override: str | None = None) -> str:
    """Return the ranking bucket for an entry.

    When the Romance split is enabled, entries are ranked in two lists:
    ``ROMANCE`` (romance anime and manga combined) and ``NON_ROMANCE``
    (everything else). Media type is irrelevant to the bucket.
    """

    if romance_override in CATEGORY_ORDER:
        return romance_override
    return "ROMANCE" if is_romance_genres(genres) else "NON_ROMANCE"


def romance_category_enabled(conn: sqlite3.Connection) -> bool:
    value = get_setting(conn, "romance_category", "0")
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def ranking_options(conn: sqlite3.Connection) -> dict[str, bool]:
    romance_mode = romance_category_enabled(conn)
    split_media = romance_mode and get_setting(conn, "separate_media_rankings") == "1"
    return {"romance_mode": romance_mode, "split_media": split_media}


def row_to_entry(
    row: sqlite3.Row, *, romance_mode: bool = False, split_media: bool = False
) -> dict[str, Any]:
    data = dict(row)
    data["user_completed"] = bool(data.get("user_completed"))
    data["progress"] = int(data.get("progress") or 0)
    raw_genres = data.get("genres")
    if isinstance(raw_genres, str):
        try:
            parsed = json.loads(raw_genres)
            data["genres"] = parsed if isinstance(parsed, list) else []
        except (TypeError, ValueError):
            data["genres"] = []
    elif not isinstance(raw_genres, list):
        data["genres"] = []
    data["category"] = entry_category(data["genres"], data.get("romance_override"))
    data["overall_rank_position"] = data.get("rank_position")
    data["ranking_category"] = data["category"] if romance_mode else None
    if romance_mode and data.get("category_rank") is not None:
        data["rank_position"] = data["category_rank"]
    if split_media and data["category"] == "NON_ROMANCE":
        data["ranking_category"] = data["media_type"]
        data["rank_position"] = data.get("media_rank")
    raw_seasons = data.get("season_ids")
    if isinstance(raw_seasons, str):
        try:
            parsed_seasons = json.loads(raw_seasons)
            data["season_ids"] = (
                [int(value) for value in parsed_seasons] if isinstance(parsed_seasons, list) else []
            )
        except (TypeError, ValueError):
            data["season_ids"] = []
    elif isinstance(raw_seasons, list):
        data["season_ids"] = [int(value) for value in raw_seasons]
    else:
        data["season_ids"] = []
    data["seasons"] = _clean_seasons(data.get("seasons"))
    raw_release = data.get("next_release")
    if isinstance(raw_release, str) and raw_release.strip():
        try:
            parsed_release = json.loads(raw_release)
        except (TypeError, ValueError):
            parsed_release = None
        data["next_release"] = parsed_release if isinstance(parsed_release, dict) else None
    elif isinstance(raw_release, dict):
        data["next_release"] = raw_release
    else:
        data["next_release"] = None
    release = data["next_release"]
    if (
        data["media_type"] == "MANGA"
        and release
        and release.get("provider") in ("WEBTOON (English)", "GANMA! (Japanese)")
        and "latest_numbered_chapter" not in release
    ):
        # Older builds saved the publisher's listing index as the chapter number.
        if release["provider"] == "GANMA! (Japanese)":
            release["listed_releases"] = data.get("latest_aired_unit")
        data["latest_aired_unit"] = data.get("total_units")
        release["date"] = None
        release["date_precision"] = None
    if data["media_type"] == "MANGA" and data.get("next_chapter_date"):
        data["next_release"] = {
            **(data["next_release"] or {}),
            "kind": "chapter", "label": "Next chapter",
            "date": data["next_chapter_date"], "date_precision": "day",
        }
    return data


def _clean_season_ids(values: Any) -> list[int]:
    result: list[int] = []
    for value in values or []:
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if number > 0 and number not in result:
            result.append(number)
    return sorted(result)


def _maybe_int(value: Any) -> int | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number


def _clean_seasons(values: Any) -> list[dict[str, Any]]:
    """Normalize stored season checklists (metadata + per-season progress)."""

    if isinstance(values, str):
        try:
            values = json.loads(values)
        except (TypeError, ValueError):
            return []
    if not isinstance(values, list):
        return []
    result: list[dict[str, Any]] = []
    seen: set[int] = set()
    for index, raw in enumerate(values):
        if not isinstance(raw, dict):
            continue
        season_id = _maybe_int(raw.get("anilist_id"))
        if season_id is None or season_id <= 0 or season_id in seen:
            continue
        seen.add(season_id)
        episodes = _maybe_int(raw.get("episodes", raw.get("total_units")))
        if episodes is not None and episodes <= 0:
            episodes = None
        latest = _maybe_int(raw.get("latest_aired_unit"))
        if latest is not None and latest < 0:
            latest = 0
        status = str(raw.get("status") or "FINISHED").upper()
        if status not in STATUSES:
            status = "FINISHED"
        progress = max(0, _maybe_int(raw.get("progress")) or 0)
        if episodes is not None:
            progress = min(progress, episodes)
        completed = bool(raw.get("completed"))
        if episodes is not None and episodes > 0 and progress >= episodes:
            completed = True
        title = str(raw.get("title") or "").strip() or f"Season {index + 1}"
        raw_format = str(raw.get("format") or "").upper()
        season_format = raw_format if raw_format in ("MOVIE", "SPECIAL") else "TV"
        result.append(
            {
                "anilist_id": season_id,
                "title": title,
                "format": season_format,
                "episodes": episodes,
                "latest_aired_unit": latest,
                "season_year": _maybe_int(raw.get("season_year")),
                "status": status,
                "progress": progress,
                "completed": completed,
            }
        )
    return result


def _season_total(seasons: list[dict[str, Any]]) -> int | None:
    totals = [season.get("episodes") for season in seasons]
    if totals and all(isinstance(total, int) for total in totals):
        return sum(totals)
    return None


def _mark_all_seasons(seasons: list[dict[str, Any]]) -> list[dict[str, Any]]:
    marked: list[dict[str, Any]] = []
    for raw in seasons:
        season = dict(raw)
        episodes = season.get("episodes")
        if isinstance(episodes, int) and episodes > 0:
            season["progress"] = episodes
        elif not season.get("progress") and isinstance(season.get("latest_aired_unit"), int):
            season["progress"] = season["latest_aired_unit"]
        season["completed"] = True
        marked.append(season)
    return marked


def _distribute_season_progress(
    seasons: list[dict[str, Any]], total_progress: int
) -> list[dict[str, Any]]:
    """Spread a whole-franchise episode count across seasons in order."""

    remaining = max(0, int(total_progress))
    result: list[dict[str, Any]] = []
    for raw in seasons:
        season = dict(raw)
        episodes = season.get("episodes")
        if isinstance(episodes, int) and episodes > 0:
            taken = min(remaining, episodes)
            season["progress"] = taken
            season["completed"] = taken >= episodes
            remaining -= taken
        else:
            season["progress"] = remaining
            season["completed"] = False
            remaining = 0
        result.append(season)
    return result


def _initialize_season_progress(
    seasons: list[dict[str, Any]], progress: int, user_completed: bool
) -> list[dict[str, Any]]:
    if len(seasons) < 2:
        return []
    base = [{**season, "progress": 0, "completed": False} for season in seasons]
    if user_completed:
        return _mark_all_seasons(base)
    if progress > 0:
        return _distribute_season_progress(base, progress)
    return base


def _merge_season_progress(
    existing_seasons: list[dict[str, Any]], incoming: Any
) -> list[dict[str, Any]]:
    """Apply client season progress, enforcing sequential unlock order.

    A season cannot be started until the previous one is completed; progress
    on a locked season is discarded. Reducing a season below its total also
    clears every later season so aggregates stay consistent.
    """

    incoming_by_id: dict[int, dict[str, Any]] = {}
    if isinstance(incoming, list):
        for raw in incoming:
            if not isinstance(raw, dict):
                continue
            season_id = _maybe_int(raw.get("anilist_id"))
            if season_id is not None and season_id > 0:
                incoming_by_id[season_id] = raw

    result: list[dict[str, Any]] = []
    previous_completed = True
    for raw in existing_seasons:
        season = dict(raw)
        season_id = int(season["anilist_id"])
        episodes = season.get("episodes")
        if not previous_completed:
            season["progress"] = 0
            season["completed"] = False
            result.append(season)
            continue

        change = incoming_by_id.get(season_id)
        if change is not None:
            progress = max(0, _maybe_int(change.get("progress")) or 0)
            completed = bool(change.get("completed"))
        else:
            progress = max(0, _maybe_int(season.get("progress")) or 0)
            completed = bool(season.get("completed"))
        if isinstance(episodes, int) and episodes > 0:
            progress = min(progress, episodes)
            if completed:
                progress = episodes
            elif progress >= episodes:
                completed = True
        season["progress"] = progress
        season["completed"] = completed
        result.append(season)
        previous_completed = completed
    return result


def _clean_media_type(media_type: str | None, *, required: bool = True) -> str | None:
    if media_type is None:
        if required:
            raise ValidationError("media_type must be ANIME or MANGA.")
        return None
    value = str(media_type).strip().upper()
    if not value or value == "ALL":
        if required:
            raise ValidationError("media_type must be ANIME or MANGA.")
        return None
    if value not in MEDIA_TYPES:
        raise ValidationError("media_type must be ANIME or MANGA.")
    return value


def _clean_list_filter(media_type: str | None) -> str | None:
    if media_type is None:
        return None
    value = str(media_type).strip().upper()
    if not value or value == "ALL":
        return None
    if value not in LIST_FILTER_TYPES:
        raise ValidationError("media_type must be ANIME, MANGA, ROMANCE, or NON_ROMANCE.")
    return value


def _valid_status(status: str | None, *, default: str = "FINISHED") -> str:
    if status is None:
        return default
    value = str(status).strip().upper()
    if value not in STATUSES:
        raise ValidationError("status must be one of " + ", ".join(STATUSES) + ".")
    return value


def _to_int(value: Any, *, field: str) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValidationError(f"{field} must be a number.")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{field} must be a number.") from None
    if not number.is_integer():
        raise ValidationError(f"{field} must be a whole number.")
    return int(number)


def _non_negative_int(value: Any, *, field: str, default: int = 0) -> int:
    number = _to_int(value, field=field)
    if number is None:
        return default
    if number < 0:
        raise ValidationError(f"{field} cannot be negative.")
    return number


def _positive_or_none(value: Any, *, field: str) -> int | None:
    number = _to_int(value, field=field)
    if number is not None and number <= 0:
        raise ValidationError(f"{field} must be a positive whole number.")
    return number


def _normalize_notes(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).replace("\r\n", "\n").strip()
    return text or None


def _clamp_progress(progress: int, total_units: int | None) -> tuple[int, int | None]:
    if total_units is not None and total_units > 0:
        progress = max(0, min(progress, total_units))
    else:
        progress = max(0, progress)
    return progress, total_units


def _title_key(title: str) -> str:
    return " ".join(str(title or "").casefold().split())


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------


def list_entries(media_type: str | None = None) -> list[dict[str, Any]]:
    type_filter = _clean_list_filter(media_type)
    with read_session() as conn:
        options = ranking_options(conn)
        rows = conn.execute(
            "SELECT * FROM media_entries "
            "ORDER BY (rank_position IS NULL), rank_position ASC, id ASC"
        ).fetchall()
        entries = [row_to_entry(row, **options) for row in rows]
    if type_filter:
        if type_filter in ("ROMANCE", "NON_ROMANCE"):
            entries = [entry for entry in entries if entry["category"] == type_filter]
        else:
            entries = [entry for entry in entries if entry["media_type"] == type_filter]
    if options["romance_mode"]:
        order = MEDIA_RANKING_ORDER if options["split_media"] else CATEGORY_ORDER
        category_index = {category: index for index, category in enumerate(order)}
        entries.sort(
            key=lambda entry: (
                category_index[entry["ranking_category"]],
                entry["rank_position"] if entry["rank_position"] is not None else 10**9,
                entry["id"],
            )
        )
    return entries


def get_entry(entry_id: int, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    if conn is None:
        with read_session() as own_conn:
            return get_entry(entry_id, own_conn)
    row = conn.execute("SELECT * FROM media_entries WHERE id = ?", (int(entry_id),)).fetchone()
    if not row:
        raise NotFoundError(f"Entry #{entry_id} was not found.")
    options = ranking_options(conn)
    return row_to_entry(row, **options)


def is_active_entry(entry: dict[str, Any]) -> bool:
    """Unfinished entries: shown on the Status tab.

    Hidden when the series is FINISHED and the user marked it completed.
    Otherwise active when behind total units, behind the latest aired unit, or
    when the series itself is not finished.
    """

    if entry.get("status") == "FINISHED" and bool(entry.get("user_completed")):
        return False
    progress = int(entry.get("progress") or 0)
    total = entry.get("total_units")
    latest = entry.get("latest_aired_unit")
    if total is not None and progress < int(total):
        return True
    if latest is not None and progress < int(latest):
        return True
    return entry.get("status") != "FINISHED"


def list_active_entries(media_type: str | None = None) -> list[dict[str, Any]]:
    return [entry for entry in list_entries(media_type) if is_active_entry(entry)]


def update_cached_anime_titles(conn: sqlite3.Connection) -> None:
    """Apply English titles to existing AniList entries using saved metadata."""

    rows = conn.execute(
        "SELECT entry.id, entry.title, cache.payload FROM media_entries AS entry "
        "JOIN anilist_cache AS cache ON cache.cache_key = 'media:v2:' || entry.anilist_id "
        "WHERE entry.media_type = 'ANIME'"
    ).fetchall()
    for row in rows:
        try:
            titles = json.loads(row["payload"])["Media"]["title"]
        except (ValueError, KeyError, TypeError):
            continue
        if not isinstance(titles, dict):
            continue
        english = titles.get("english")
        # Leave manually edited titles alone and keep the original when English is missing.
        original_names = [
            title.strip()
            for key in ("userPreferred", "romaji", "native")
            if isinstance(title := titles.get(key), str)
        ]
        if isinstance(english, str) and english.strip() and row["title"] in original_names:
            normalized = english.strip()
            if row["title"] != normalized:
                conn.execute("UPDATE media_entries SET title = ? WHERE id = ?", (normalized, row["id"]))


def find_entry_by_title(conn: sqlite3.Connection, title: str) -> dict[str, Any] | None:
    """Find an entry by exact title, then by unique/ranked substring match."""

    target = _title_key(title)
    if not target:
        return None
    rows = conn.execute(
        "SELECT * FROM media_entries ORDER BY (rank_position IS NULL), rank_position ASC, id ASC"
    ).fetchall()
    options = ranking_options(conn)
    entries = [row_to_entry(row, **options) for row in rows]

    for entry in entries:
        if _title_key(entry["title"]) == target:
            return entry

    matches = [e for e in entries if target in _title_key(e["title"]) or _title_key(e["title"]) in target]
    if matches:
        return matches[0]
    return None


# ---------------------------------------------------------------------------
# Ranking
# ---------------------------------------------------------------------------


def _row_category(row: sqlite3.Row) -> str:
    return entry_category(row["genres"], row["romance_override"])


def _normalize_global_ranks(conn: sqlite3.Connection) -> list[int]:
    """Make the global ``rank_position`` column strictly contiguous (1..N)."""

    rows = conn.execute(
        "SELECT id, rank_position FROM media_entries "
        "ORDER BY (rank_position IS NULL), rank_position ASC, id ASC"
    ).fetchall()
    ordered_ids = [row["id"] for row in rows]
    for position, entry_id in enumerate(ordered_ids, start=1):
        if rows[position - 1]["rank_position"] != position:
            conn.execute(
                "UPDATE media_entries SET rank_position = ? WHERE id = ?", (position, entry_id)
            )
    return ordered_ids


def _normalize_category_ranks(conn: sqlite3.Connection) -> dict[str, list[int]]:
    """Keep both split layouts contiguous, using the General order for media ranks."""

    rows = conn.execute(
        "SELECT id, category_rank, media_rank, media_type, genres, romance_override FROM media_entries "
        "ORDER BY (category_rank IS NULL), category_rank ASC, id ASC"
    ).fetchall()
    per_category: dict[str, list[int]] = {category: [] for category in CATEGORY_ORDER}
    media_counts = {"ANIME": 0, "MANGA": 0}
    for row in rows:
        category = _row_category(row)
        per_category[category].append(row["id"])
        position = len(per_category[category])
        media_rank = None
        if category == "NON_ROMANCE":
            media_type = row["media_type"]
            media_counts[media_type] += 1
            media_rank = media_counts[media_type]
        if row["category_rank"] != position or row["media_rank"] != media_rank:
            conn.execute(
                "UPDATE media_entries SET category_rank = ?, media_rank = ? WHERE id = ?",
                (position, media_rank, row["id"]),
            )
    return per_category


def _reset_category_ranks_from_global(conn: sqlite3.Connection) -> dict[str, int]:
    """Assign each category's ranks from the current global order, preserving it."""

    rows = conn.execute(
        "SELECT id, genres, romance_override FROM media_entries "
        "ORDER BY (rank_position IS NULL), rank_position ASC, id ASC"
    ).fetchall()
    counts = {category: 0 for category in CATEGORY_ORDER}
    for row in rows:
        category = _row_category(row)
        counts[category] += 1
        conn.execute(
            "UPDATE media_entries SET category_rank = ? WHERE id = ?",
            (counts[category], row["id"]),
        )
    return counts


def apply_romance_mode(conn: sqlite3.Connection, enabled: bool) -> None:
    """Re-partition rankings when the Romance split setting changes."""

    _normalize_global_ranks(conn)
    if enabled:
        _reset_category_ranks_from_global(conn)
    _normalize_category_ranks(conn)


def normalize_ranks(conn: sqlite3.Connection) -> list[int]:
    """Make active rankings strictly contiguous, ordered by rank then id.

    In standard mode this renumbers the single global ranking. With the
    Romance split enabled, the two lists (Non-Romance and Romance) each keep
    their own contiguous 1..N ranking in ``category_rank``.
    """

    options = ranking_options(conn)
    if options["romance_mode"]:
        _normalize_global_ranks(conn)
        per_category = _normalize_category_ranks(conn)
        return [entry_id for category in CATEGORY_ORDER for entry_id in per_category[category]]
    return _normalize_global_ranks(conn)


def move_entry_to_rank(conn: sqlite3.Connection, entry_id: int, target_rank: int) -> int:
    """Move an entry within its active ranking and return its final numbered position."""

    try:
        target = int(target_rank)
    except (TypeError, ValueError):
        raise ValidationError("rank_position must be a whole number.") from None
    options = ranking_options(conn)
    if options["romance_mode"]:
        row = conn.execute(
            "SELECT id, media_type, genres, romance_override FROM media_entries WHERE id = ?", (int(entry_id),)
        ).fetchone()
        if not row:
            raise NotFoundError(f"Entry #{entry_id} was not found.")
        if target < 1:
            raise ValidationError("rank_position must be 1 or greater.")
        category = _row_category(row)
        per_category = _normalize_category_ranks(conn)
        ordered_ids = per_category.get(category, [])
        if entry_id not in ordered_ids:
            raise NotFoundError(f"Entry #{entry_id} was not found.")
        if options["split_media"] and category == "NON_ROMANCE":
            # Keep the other media type in its existing slots in the General ranking.
            media_ids = {
                item["id"] for item in conn.execute(
                    "SELECT id FROM media_entries WHERE media_type = ?", (row["media_type"],)
                )
            }
            slots = [index for index, current_id in enumerate(ordered_ids) if current_id in media_ids]
            scoped_ids = [ordered_ids[index] for index in slots]
        else:
            slots = range(len(ordered_ids))
            scoped_ids = ordered_ids.copy()
        target = min(target, len(scoped_ids))
        scoped_ids.remove(entry_id)
        scoped_ids.insert(target - 1, entry_id)
        for index, current_id in zip(slots, scoped_ids):
            conn.execute(
                "UPDATE media_entries SET category_rank = ? WHERE id = ?",
                (index + 1, current_id),
            )
        _normalize_category_ranks(conn)
        return target
    ordered_ids = _normalize_global_ranks(conn)
    if entry_id not in ordered_ids:
        raise NotFoundError(f"Entry #{entry_id} was not found.")
    if target < 1:
        raise ValidationError("rank_position must be 1 or greater.")
    target = min(target, len(ordered_ids))
    ordered_ids.remove(entry_id)
    ordered_ids.insert(target - 1, entry_id)
    for position, current_id in enumerate(ordered_ids, start=1):
        conn.execute(
            "UPDATE media_entries SET rank_position = ? WHERE id = ?", (position, current_id)
        )
    return target


# ---------------------------------------------------------------------------
# Writes
# ---------------------------------------------------------------------------


def _insert_entry_row(conn: sqlite3.Connection, values: dict[str, Any]) -> dict[str, Any]:
    options = ranking_options(conn)
    ordered_ids = _normalize_global_ranks(conn)
    next_rank = len(ordered_ids) + 1
    cursor = conn.execute(
        """
        INSERT INTO media_entries (
            anilist_id, title, media_type, cover_image, status, total_units,
            latest_aired_unit, next_airing_at, next_airing_episode, progress,
            user_completed, rank_position, liked_notes, disliked_notes, genres,
            last_synced_at, season_ids, seasons, next_release
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            values.get("anilist_id"),
            values["title"],
            values["media_type"],
            values.get("cover_image"),
            values["status"],
            values.get("total_units"),
            values.get("latest_aired_unit"),
            values.get("next_airing_at"),
            values.get("next_airing_episode"),
            values["progress"],
            int(bool(values.get("user_completed"))),
            next_rank,
            values.get("liked_notes"),
            values.get("disliked_notes"),
            json.dumps(values.get("genres") or [], ensure_ascii=False),
            values.get("last_synced_at"),
            json.dumps(_clean_season_ids(values.get("season_ids"))),
            json.dumps(_clean_seasons(values.get("seasons")), ensure_ascii=False),
            json.dumps(values.get("next_release"), ensure_ascii=False),
        ),
    )
    if options["romance_mode"]:
        _normalize_category_ranks(conn)
    row = conn.execute("SELECT * FROM media_entries WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return row_to_entry(row, **options)


def _media_values(
    media: dict[str, Any],
    *,
    progress: int = 0,
    user_completed: bool = False,
    liked_notes: str | None = None,
    disliked_notes: str | None = None,
) -> dict[str, Any]:
    total = media.get("total_units")
    progress, total = _clamp_progress(_non_negative_int(progress, field="progress"), total)
    anilist_id = int(media["anilist_id"])
    season_ids = _clean_season_ids(media.get("season_ids"))
    if len(season_ids) < 2:
        # Mark single-season/non-TV entries as checked so legacy rows can be
        # recognised as not yet enriched instead of being refreshed forever.
        season_ids = [anilist_id]
    seasons = _initialize_season_progress(
        _clean_seasons(media.get("seasons")), progress, bool(user_completed)
    )
    if seasons:
        progress = sum(int(season["progress"]) for season in seasons)
        user_completed = bool(user_completed) or all(
            bool(season["completed"]) for season in seasons
        )
    return {
        "anilist_id": anilist_id,
        "title": media["title"],
        "media_type": media["media_type"],
        "cover_image": media.get("cover_image") or "",
        "status": media.get("status") or "FINISHED",
        "total_units": total,
        "latest_aired_unit": media.get("latest_aired_unit"),
        "next_airing_at": media.get("next_airing_at"),
        "next_airing_episode": media.get("next_airing_episode"),
        "next_release": media.get("next_release"),
        "progress": progress,
        "user_completed": bool(user_completed),
        "liked_notes": _normalize_notes(liked_notes),
        "disliked_notes": _normalize_notes(disliked_notes),
        "genres": media.get("genres") or [],
        "season_ids": season_ids,
        "seasons": seasons,
        "last_synced_at": utc_now_iso(),
    }


def add_entry_from_anilist(
    media: dict[str, Any],
    *,
    progress: int | None = 0,
    user_completed: bool | None = False,
    liked_notes: str | None = None,
    disliked_notes: str | None = None,
    update_existing: bool = False,
) -> tuple[dict[str, Any], bool]:
    """Insert an AniList title at the bottom of the ranking.

    Returns ``(entry, created)``. With ``update_existing=False`` a duplicate
    raises :class:`DuplicateEntryError`.
    """

    anilist_id = int(media["anilist_id"])
    season_ids = _clean_season_ids(media.get("season_ids"))
    with db_session() as conn:
        options = ranking_options(conn)
        existing_row = conn.execute(
            "SELECT * FROM media_entries WHERE anilist_id = ?", (anilist_id,)
        ).fetchone()
        if not existing_row and len(season_ids) > 1:
            # A different season of the same TV franchise may already be listed.
            wanted = set(season_ids)
            rows = conn.execute(
                "SELECT * FROM media_entries WHERE anilist_id IS NOT NULL"
            ).fetchall()
            for candidate in rows:
                candidate_entry = row_to_entry(candidate, **options)
                candidate_seasons = set(candidate_entry["season_ids"]) or {int(candidate_entry["anilist_id"])}
                if wanted & candidate_seasons:
                    existing_row = candidate
                    break
        if existing_row:
            existing = row_to_entry(existing_row, **options)
            if not update_existing:
                raise DuplicateEntryError(
                    f"“{existing['title']}” is already in your list.", entry_id=existing["id"]
                )
            if len(season_ids) <= 1:
                season_ids = [anilist_id]
            fields: dict[str, Any] = {
                "title": media["title"],
                "cover_image": media.get("cover_image") or "",
                "status": media.get("status") or existing["status"],
                "total_units": media.get("total_units"),
                "latest_aired_unit": media.get("latest_aired_unit"),
                "next_airing_at": media.get("next_airing_at"),
                "next_airing_episode": media.get("next_airing_episode"),
                "next_release": media.get("next_release"),
                "genres": media.get("genres") or [],
                "season_ids": season_ids,
                "last_synced_at": utc_now_iso(),
            }
            if not existing.get("seasons"):
                fields["seasons"] = media.get("seasons") or []
            if progress is not None:
                fields["progress"] = progress
            if user_completed is not None:
                fields["user_completed"] = bool(user_completed)
            if liked_notes is not None:
                fields["liked_notes"] = liked_notes
            if disliked_notes is not None:
                fields["disliked_notes"] = disliked_notes
            updated = _apply_update(conn, existing, fields)
            return updated, False

        values = _media_values(
            media,
            progress=progress if progress is not None else 0,
            user_completed=bool(user_completed),
            liked_notes=liked_notes,
            disliked_notes=disliked_notes,
        )
        return _insert_entry_row(conn, values), True


def add_manual_entry(payload: dict[str, Any]) -> dict[str, Any]:
    title = str(payload.get("title") or "").strip()
    if not title:
        raise ValidationError("Title is required.")
    if len(title) > 250:
        raise ValidationError("Title is too long.")
    media_type = _clean_media_type(payload.get("media_type"), required=True)
    status = _valid_status(payload.get("status"), default="FINISHED")
    total_units = _positive_or_none(payload.get("total_units"), field="total_units")
    latest = _positive_or_none(payload.get("latest_aired_unit"), field="latest_aired_unit")
    if latest is None and total_units is not None and status in ("FINISHED", "RELEASING"):
        latest = total_units
    progress, total_units = _clamp_progress(
        _non_negative_int(payload.get("progress"), field="progress"), total_units
    )
    next_airing_at = _to_int(payload.get("next_airing_at"), field="next_airing_at")
    next_airing_episode = _positive_or_none(payload.get("next_airing_episode"), field="next_airing_episode")
    genres = payload.get("genres") or []
    if isinstance(genres, str):
        genres = [g.strip() for g in genres.split(",") if g.strip()]
    cover_image = str(payload.get("cover_image") or "").strip() or ""

    values = {
        "anilist_id": None,
        "title": " ".join(title.split()),
        "media_type": media_type,
        "cover_image": cover_image,
        "status": status,
        "total_units": total_units,
        "latest_aired_unit": latest,
        "next_airing_at": next_airing_at,
        "next_airing_episode": next_airing_episode,
        "next_release": None,
        "progress": progress,
        "user_completed": bool(payload.get("user_completed")),
        "liked_notes": _normalize_notes(payload.get("liked_notes")),
        "disliked_notes": _normalize_notes(payload.get("disliked_notes")),
        "genres": [str(g) for g in genres][:20],
        "season_ids": [],
        "seasons": [],
        "last_synced_at": None,
    }
    with db_session() as conn:
        return _insert_entry_row(conn, values)


def apply_anilist_metadata(
    entry_id: int,
    media: dict[str, Any],
    *,
    include_seasons: bool = True,
) -> dict[str, Any]:
    """Attach confident AniList metadata to an existing manual/list entry.

    Phone-added entries start as manual rows with site metadata but no AniList
    id or genres, so they land in the wrong list whenever Romance splitting is
    on.  Fill in the missing metadata while preserving the site cover/counts,
    progress, placement override and any user-edited status.
    """

    anilist_id = _maybe_int(media.get("anilist_id"))
    if anilist_id is not None and anilist_id <= 0:
        anilist_id = None
    with db_session() as conn:
        options = ranking_options(conn)
        row = conn.execute(
            "SELECT * FROM media_entries WHERE id = ?", (int(entry_id),)
        ).fetchone()
        if not row:
            raise NotFoundError(f"Entry #{entry_id} was not found.")
        existing = row_to_entry(row, **options)
        if (
            anilist_id is None
            or existing.get("anilist_id") not in (None, anilist_id)
            or str(existing.get("media_type") or "") != str(media.get("media_type") or "")
        ):
            return existing
        fields: dict[str, Any] = {}
        existing_genres = [
            str(genre).strip()
            for genre in (existing.get("genres") or [])
            if str(genre).strip()
        ]
        genres = media.get("genres")
        if not existing_genres and isinstance(genres, list):
            cleaned_genres = [str(genre).strip() for genre in genres if str(genre).strip()]
            if cleaned_genres:
                fields["genres"] = cleaned_genres[:20]
        if not str(existing.get("cover_image") or "").strip():
            cover = str(media.get("cover_image") or "").strip()
            if cover:
                fields["cover_image"] = cover
        media_total = _maybe_int(media.get("total_units"))
        if existing.get("total_units") is None and media_total and media_total > 0:
            fields["total_units"] = media_total
        media_latest = _maybe_int(media.get("latest_aired_unit"))
        existing_latest = _maybe_int(existing.get("latest_aired_unit")) or 0
        if media_latest and media_latest > existing_latest:
            fields["latest_aired_unit"] = media_latest
        media_status = str(media.get("status") or "").upper()
        if (
            not existing.get("last_synced_at")
            and existing.get("status") == "FINISHED"
            and media_status in ("RELEASING", "HIATUS", "NOT_YET_RELEASED")
        ):
            fields["status"] = media_status
        for field in ("next_airing_at", "next_airing_episode"):
            if existing.get(field) is None and media.get(field) is not None:
                fields[field] = media.get(field)
        if existing.get("next_release") is None and isinstance(media.get("next_release"), dict):
            fields["next_release"] = media["next_release"]
        season_ids = _clean_season_ids(media.get("season_ids"))
        if len(season_ids) < 2:
            season_ids = [anilist_id]
        fields["season_ids"] = season_ids
        if include_seasons:
            new_seasons = _clean_seasons(media.get("seasons"))
            if len(new_seasons) >= 2 and len(existing.get("seasons") or []) < 2:
                initialized = _initialize_season_progress(
                    new_seasons,
                    int(existing.get("progress") or 0),
                    bool(existing.get("user_completed")),
                )
                fields["seasons"] = initialized
                fields["progress"] = sum(int(season["progress"]) for season in initialized)
                fields["user_completed"] = bool(initialized) and all(
                    bool(season["completed"]) for season in initialized
                )
        updated = _apply_update(conn, existing, fields) if fields else existing
        conflict = conn.execute(
            "SELECT id FROM media_entries WHERE anilist_id = ? AND id != ?",
            (anilist_id, int(entry_id)),
        ).fetchone()
        if existing.get("anilist_id") is None and not conflict:
            conn.execute(
                "UPDATE media_entries SET anilist_id = ?, last_synced_at = ? WHERE id = ?",
                (anilist_id, utc_now_iso(), int(entry_id)),
            )
            row = conn.execute(
                "SELECT * FROM media_entries WHERE id = ?", (int(entry_id),)
            ).fetchone()
            updated = row_to_entry(row, **options)
        return updated


def _apply_update(
    conn: sqlite3.Connection, existing: dict[str, Any], fields: dict[str, Any]
) -> dict[str, Any]:
    updates: dict[str, Any] = {}
    options = ranking_options(conn)
    romance_mode = options["romance_mode"]
    genres = existing.get("genres")
    romance_override = fields.get("romance_override", existing.get("romance_override"))
    if "romance_override" in fields:
        updates["romance_override"] = romance_override

    if "title" in fields and fields["title"] is not None:
        title = " ".join(str(fields["title"]).split())
        if not title:
            raise ValidationError("Title cannot be empty.")
        if len(title) > 250:
            raise ValidationError("Title is too long.")
        updates["title"] = title

    if "cover_image" in fields and fields["cover_image"] is not None:
        updates["cover_image"] = str(fields["cover_image"])

    if "status" in fields and fields["status"] is not None:
        updates["status"] = _valid_status(fields["status"])

    if "total_units" in fields:
        updates["total_units"] = _positive_or_none(fields["total_units"], field="total_units")

    if "latest_aired_unit" in fields:
        latest_value = fields["latest_aired_unit"]
        if latest_value is None or latest_value == "":
            updates["latest_aired_unit"] = None
        else:
            latest_number = _non_negative_int(latest_value, field="latest_aired_unit")
            updates["latest_aired_unit"] = latest_number

    if "next_airing_at" in fields:
        updates["next_airing_at"] = _to_int(fields["next_airing_at"], field="next_airing_at")

    if "next_airing_episode" in fields:
        updates["next_airing_episode"] = _positive_or_none(
            fields["next_airing_episode"], field="next_airing_episode"
        )

    if "next_release" in fields:
        release = fields["next_release"]
        updates["next_release"] = json.dumps(
            release if isinstance(release, dict) else None, ensure_ascii=False
        )

    if "next_chapter_date" in fields:
        if existing["media_type"] != "MANGA":
            raise ValidationError("A chapter release date can only be set for manga.")
        chapter_date = fields["next_chapter_date"]
        updates["next_chapter_date"] = chapter_date.isoformat() if chapter_date else None

    if "liked_notes" in fields:
        updates["liked_notes"] = _normalize_notes(fields["liked_notes"])

    if "disliked_notes" in fields:
        updates["disliked_notes"] = _normalize_notes(fields["disliked_notes"])

    if "season_ids" in fields:
        updates["season_ids"] = json.dumps(_clean_season_ids(fields["season_ids"]))

    if "genres" in fields:
        genres = fields["genres"] or []
        if isinstance(genres, str):
            try:
                parsed = json.loads(genres)
                genres = parsed if isinstance(parsed, list) else [genres]
            except ValueError:
                genres = [g.strip() for g in genres.split(",") if g.strip()]
        genres = [str(g) for g in genres][:20]
        updates["genres"] = json.dumps(genres, ensure_ascii=False)

    if romance_mode and entry_category(genres, romance_override) != existing["category"]:
        updates["category_rank"] = None

    existing_seasons = existing.get("seasons") or []
    grouped = len(existing_seasons) > 1
    explicit_completed = fields.get("user_completed") if "user_completed" in fields else None
    if grouped:
        seasons = [dict(season) for season in existing_seasons]
        seasons_touched = any(key in fields for key in ("seasons", "progress", "user_completed"))
        if "seasons" in fields and fields["seasons"] is not None:
            seasons = _merge_season_progress(seasons, fields["seasons"])
        if "progress" in fields and fields["progress"] is not None and "seasons" not in fields:
            progress_value = _non_negative_int(fields["progress"], field="progress")
            effective_total = updates.get("total_units", existing.get("total_units"))
            progress_value, _ = _clamp_progress(progress_value, effective_total)
            seasons = _distribute_season_progress(seasons, progress_value)
        if explicit_completed is True:
            seasons = _mark_all_seasons(seasons)
        elif explicit_completed is False and seasons and all(
            bool(season["completed"]) for season in seasons
        ):
            # Unchecking the whole-anime box must leave at least one season
            # incomplete so the aggregate stays consistent.
            last = seasons[-1]
            last["completed"] = False
            episodes = last.get("episodes")
            if isinstance(episodes, int) and episodes > 0:
                last["progress"] = max(0, min(int(last["progress"]), episodes - 1))
        if seasons_touched:
            season_progress = sum(int(season["progress"]) for season in seasons)
            all_completed = bool(seasons) and all(bool(season["completed"]) for season in seasons)
            updates["seasons"] = json.dumps(seasons, ensure_ascii=False)
            updates["progress"] = season_progress
            if explicit_completed is False:
                updates["user_completed"] = 0
            else:
                updates["user_completed"] = int(all_completed)
    else:
        if "seasons" in fields:
            cleaned_seasons = _clean_seasons(fields["seasons"])
            if len(cleaned_seasons) > 1:
                updates["seasons"] = json.dumps(cleaned_seasons, ensure_ascii=False)
        if "user_completed" in fields:
            updates["user_completed"] = int(bool(fields["user_completed"]))
        if "progress" in fields and fields["progress"] is not None:
            progress = _non_negative_int(fields["progress"], field="progress")
            effective_total = updates.get("total_units", existing.get("total_units"))
            progress, _ = _clamp_progress(progress, effective_total)
            updates["progress"] = progress

    if updates:
        assignments = ", ".join(f"{column} = ?" for column in updates)
        conn.execute(
            f"UPDATE media_entries SET {assignments} WHERE id = ?",
            (*updates.values(), existing["id"]),
        )
        if romance_mode:
            _normalize_category_ranks(conn)
    row = conn.execute("SELECT * FROM media_entries WHERE id = ?", (existing["id"],)).fetchone()
    return row_to_entry(row, **options)


def update_entry(entry_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    """Apply a partial update (PATCH). A rank_position triggers a clean reorder."""

    with db_session() as conn:
        options = ranking_options(conn)
        row = conn.execute("SELECT * FROM media_entries WHERE id = ?", (int(entry_id),)).fetchone()
        if not row:
            raise NotFoundError(f"Entry #{entry_id} was not found.")
        existing = row_to_entry(row, **options)
        updates = {key: value for key, value in payload.items() if key in _UPDATABLE_FIELDS}
        updated = _apply_update(conn, existing, updates) if updates else existing
        if "rank_position" in payload and payload["rank_position"] is not None:
            move_entry_to_rank(conn, existing["id"], payload["rank_position"])
            row = conn.execute("SELECT * FROM media_entries WHERE id = ?", (entry_id,)).fetchone()
            updated = row_to_entry(row, **options)
        return updated


def delete_entry(entry_id: int) -> None:
    with db_session() as conn:
        romance_mode = romance_category_enabled(conn)
        cursor = conn.execute("DELETE FROM media_entries WHERE id = ?", (int(entry_id),))
        if cursor.rowcount == 0:
            raise NotFoundError(f"Entry #{entry_id} was not found.")
        _normalize_global_ranks(conn)
        if romance_mode:
            _normalize_category_ranks(conn)


# ---------------------------------------------------------------------------
# AniList refresh
# ---------------------------------------------------------------------------


async def refresh_entries_from_anilist() -> dict[str, Any]:
    """Re-fetch metadata for every AniList-linked entry (rank/progress untouched)."""

    with read_session() as conn:
        rows = conn.execute(
            "SELECT id, anilist_id, title FROM media_entries WHERE anilist_id IS NOT NULL"
        ).fetchall()
    linked = [(int(row["id"]), int(row["anilist_id"]), row["title"]) for row in rows]
    if not linked:
        return {"updated": 0, "failed": 0, "total": 0, "synced_at": utc_now_iso(), "message": "No AniList-linked entries to refresh."}

    found = await anilist.fetch_media_by_ids([anilist_id for _, anilist_id, _ in linked], force_refresh=True)
    updated = 0
    failed = 0
    now = utc_now_iso()
    with db_session() as conn:
        for entry_id, anilist_id, _title in linked:
            media = found.get(anilist_id)
            if not media:
                failed += 1
                continue
            _write_refreshed_media(conn, entry_id, anilist_id, media, now)
            updated += 1
    return {
        "updated": updated,
        "failed": failed,
        "total": len(linked),
        "synced_at": now,
        "message": f"Refreshed {updated} of {len(linked)} AniList-linked entries."
        + (f" {failed} could not be found." if failed else ""),
    }


def _write_refreshed_media(
    conn: sqlite3.Connection,
    entry_id: int,
    anilist_id: int,
    media: dict[str, Any],
    synced_at: str,
) -> None:
    season_ids = _clean_season_ids(media.get("season_ids"))
    if len(season_ids) < 2:
        season_ids = [int(anilist_id)]
    romance_mode = romance_category_enabled(conn)
    row = conn.execute("SELECT * FROM media_entries WHERE id = ?", (int(entry_id),)).fetchone()
    existing = row_to_entry(row, romance_mode=romance_mode) if row else {}
    old_seasons = existing.get("seasons") or []
    progress = int(existing.get("progress") or 0)
    user_completed = bool(existing.get("user_completed"))

    new_seasons = _clean_seasons(media.get("seasons"))
    seasons_payload: list[dict[str, Any]] = []
    if len(new_seasons) >= 2:
        base = [{**season, "progress": 0, "completed": False} for season in new_seasons]
        old_by_id = {season["anilist_id"]: season for season in old_seasons}
        overlap = any(season["anilist_id"] in old_by_id for season in base)
        if overlap:
            carried: list[dict[str, Any]] = []
            for season in base:
                old = old_by_id.get(season["anilist_id"])
                episodes = season.get("episodes")
                if old is not None:
                    season_progress = max(0, _maybe_int(old.get("progress")) or 0)
                    if isinstance(episodes, int) and episodes > 0:
                        season_progress = min(season_progress, episodes)
                    done = bool(old.get("completed"))
                    if isinstance(episodes, int) and episodes > 0 and season_progress >= episodes:
                        done = True
                    season["progress"] = season_progress
                    season["completed"] = done
                carried.append(season)
            seasons_payload = carried
        else:
            # A legacy single-season row marked complete only means that first
            # part was seen, not every newly discovered sequel/movie. Map its
            # progress onto the checklist and at most complete the root part.
            seasons_payload = _initialize_season_progress(base, progress, False)
            if (
                user_completed
                and seasons_payload
                and int(anilist_id) == int(seasons_payload[0]["anilist_id"])
            ):
                first = seasons_payload[0]
                if not first["completed"]:
                    first["progress"] = (
                        first.get("episodes")
                        or first.get("latest_aired_unit")
                        or first["progress"]
                    )
                    first["completed"] = True
        progress = sum(int(season["progress"]) for season in seasons_payload)
        user_completed = bool(seasons_payload) and all(
            bool(season["completed"]) for season in seasons_payload
        )

    leaked_genres = media.get("genres") or []
    new_category = entry_category(leaked_genres, existing.get("romance_override"))
    category_rank = existing.get("category_rank")
    if romance_mode and new_category != existing.get("category"):
        category_rank = None
    latest_aired_unit = media.get("latest_aired_unit")
    release_json = json.dumps(media.get("next_release"), ensure_ascii=False)
    if existing.get("media_type") == "MANGA" and media.get("status") != "FINISHED":
        if media.get("next_release") is None:
            release_json = row["next_release"]
            if latest_aired_unit is None:
                latest_aired_unit = row["latest_aired_unit"]
    conn.execute(
        """
        UPDATE media_entries SET
            title = ?, cover_image = ?, status = ?, total_units = ?,
            latest_aired_unit = ?, next_airing_at = ?, next_airing_episode = ?,
            next_release = ?, genres = ?, season_ids = ?, seasons = ?, progress = ?,
            user_completed = ?, last_synced_at = ?, category_rank = ?
        WHERE id = ?
        """,
        (
            media["title"],
            media.get("cover_image") or "",
            media.get("status") or "FINISHED",
            media.get("total_units"),
            latest_aired_unit,
            media.get("next_airing_at"),
            media.get("next_airing_episode"),
            release_json,
            json.dumps(leaked_genres, ensure_ascii=False),
            json.dumps(season_ids),
            json.dumps(seasons_payload, ensure_ascii=False),
            progress,
            int(user_completed),
            synced_at,
            category_rank,
            entry_id,
        ),
    )
    if romance_mode:
        _normalize_category_ranks(conn)


# Entries that failed a best-effort legacy refresh in this process; avoids
# stalling every list request while AniList is unreachable.
_legacy_refresh_failed: set[tuple[str, int]] = set()
_manga_metadata_checked: set[tuple[str, int]] = set()


def _refresh_fail_key(entry_id: int) -> tuple[str, int]:
    return str(db_path()), int(entry_id)


async def list_entries_with_legacy_sync(media_type: str | None = None) -> list[dict[str, Any]]:
    """List entries, enriching pre-season-grouping rows once, best-effort.

    Databases created before TV seasons were grouped store only the root
    season's episode count and have an empty ``season_ids`` array. Such rows
    are refreshed in one batch the first time they are listed, so an existing
    franchise entry picks up its full episode total without manual sync.
    """

    items = list_entries(media_type)
    with read_session() as conn:
        missing_release_ids = {
            row["id"]
            for row in conn.execute(
                "SELECT id FROM media_entries WHERE anilist_id IS NOT NULL AND next_release IS NULL"
            )
        }
    pending = [
        entry
        for entry in items
        if entry.get("anilist_id") is not None
        and (
            not entry.get("season_ids")
            or (len(entry.get("season_ids") or []) > 1 and not entry.get("seasons"))
            or entry["id"] in missing_release_ids
            or (
                entry["media_type"] == "MANGA"
                and entry["status"] in ("RELEASING", "HIATUS")
                and entry.get("latest_aired_unit") is None
                and _refresh_fail_key(entry["id"]) not in _manga_metadata_checked
            )
        )
        and _refresh_fail_key(entry["id"]) not in _legacy_refresh_failed
    ]
    if not pending:
        return items

    ids = [int(entry["anilist_id"]) for entry in pending]
    try:
        found = await asyncio.wait_for(
            anilist.fetch_media_by_ids(ids, force_refresh=False), timeout=6.0
        )
    except Exception:
        _legacy_refresh_failed.update(_refresh_fail_key(entry["id"]) for entry in pending)
        return items
    if not found:
        _legacy_refresh_failed.update(_refresh_fail_key(entry["id"]) for entry in pending)
        return items

    now = utc_now_iso()
    changed = False
    with db_session() as conn:
        for entry in pending:
            anilist_id = int(entry["anilist_id"])
            media = found.get(anilist_id)
            if not media:
                _legacy_refresh_failed.add(_refresh_fail_key(entry["id"]))
                continue
            _write_refreshed_media(conn, entry["id"], anilist_id, media, now)
            changed = True
    _manga_metadata_checked.update(
        _refresh_fail_key(entry["id"]) for entry in pending if entry["media_type"] == "MANGA"
    )
    return list_entries(media_type) if changed else items
