"""Tracker domain logic: ranked entries, progress, notes, status and sync."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from . import anilist
from .db import db_session, read_session, utc_now_iso
from .errors import DuplicateEntryError, EntryError, NotFoundError, ValidationError

MEDIA_TYPES = ("ANIME", "MANGA")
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
    "progress",
    "user_completed",
    "liked_notes",
    "disliked_notes",
    "genres",
}


# ---------------------------------------------------------------------------
# Serialization / lookup helpers
# ---------------------------------------------------------------------------


def row_to_entry(row: sqlite3.Row) -> dict[str, Any]:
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
    return data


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
    type_filter = _clean_media_type(media_type, required=False)
    with read_session() as conn:
        if type_filter:
            rows = conn.execute(
                "SELECT * FROM media_entries WHERE media_type = ? "
                "ORDER BY (rank_position IS NULL), rank_position ASC, id ASC",
                (type_filter,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM media_entries "
                "ORDER BY (rank_position IS NULL), rank_position ASC, id ASC"
            ).fetchall()
        return [row_to_entry(row) for row in rows]


def get_entry(entry_id: int) -> dict[str, Any]:
    with read_session() as conn:
        row = conn.execute("SELECT * FROM media_entries WHERE id = ?", (int(entry_id),)).fetchone()
    if not row:
        raise NotFoundError(f"Entry #{entry_id} was not found.")
    return row_to_entry(row)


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


def find_entry_by_title(conn: sqlite3.Connection, title: str) -> dict[str, Any] | None:
    """Find an entry by exact title, then by unique/ranked substring match."""

    target = _title_key(title)
    if not target:
        return None
    rows = conn.execute(
        "SELECT * FROM media_entries ORDER BY (rank_position IS NULL), rank_position ASC, id ASC"
    ).fetchall()
    entries = [row_to_entry(row) for row in rows]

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


def normalize_ranks(conn: sqlite3.Connection) -> list[int]:
    """Make ``rank_position`` strictly contiguous (1..N), ordered by rank then id."""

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


def move_entry_to_rank(conn: sqlite3.Connection, entry_id: int, target_rank: int) -> int:
    """Remove the entry and reinsert it at ``target_rank`` (1-based, clamped).

    Every other entry shifts and all ranks are renumbered 1..N. Returns the
    final rank the entry landed at.
    """

    try:
        target = int(target_rank)
    except (TypeError, ValueError):
        raise ValidationError("rank_position must be a whole number.") from None
    ordered_ids = normalize_ranks(conn)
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
    ordered_ids = normalize_ranks(conn)
    next_rank = len(ordered_ids) + 1
    cursor = conn.execute(
        """
        INSERT INTO media_entries (
            anilist_id, title, media_type, cover_image, status, total_units,
            latest_aired_unit, next_airing_at, next_airing_episode, progress,
            user_completed, rank_position, liked_notes, disliked_notes, genres,
            last_synced_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
        ),
    )
    row = conn.execute("SELECT * FROM media_entries WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return row_to_entry(row)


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
    return {
        "anilist_id": int(media["anilist_id"]),
        "title": media["title"],
        "media_type": media["media_type"],
        "cover_image": media.get("cover_image") or "",
        "status": media.get("status") or "FINISHED",
        "total_units": total,
        "latest_aired_unit": media.get("latest_aired_unit"),
        "next_airing_at": media.get("next_airing_at"),
        "next_airing_episode": media.get("next_airing_episode"),
        "progress": progress,
        "user_completed": bool(user_completed),
        "liked_notes": _normalize_notes(liked_notes),
        "disliked_notes": _normalize_notes(disliked_notes),
        "genres": media.get("genres") or [],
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
    with db_session() as conn:
        existing_row = conn.execute(
            "SELECT * FROM media_entries WHERE anilist_id = ?", (anilist_id,)
        ).fetchone()
        if existing_row:
            existing = row_to_entry(existing_row)
            if not update_existing:
                raise DuplicateEntryError(
                    f"“{existing['title']}” is already in your list.", entry_id=existing["id"]
                )
            fields: dict[str, Any] = {
                "title": media["title"],
                "cover_image": media.get("cover_image") or "",
                "status": media.get("status") or existing["status"],
                "total_units": media.get("total_units"),
                "latest_aired_unit": media.get("latest_aired_unit"),
                "next_airing_at": media.get("next_airing_at"),
                "next_airing_episode": media.get("next_airing_episode"),
                "genres": media.get("genres") or [],
                "last_synced_at": utc_now_iso(),
            }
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
        "progress": progress,
        "user_completed": bool(payload.get("user_completed")),
        "liked_notes": _normalize_notes(payload.get("liked_notes")),
        "disliked_notes": _normalize_notes(payload.get("disliked_notes")),
        "genres": [str(g) for g in genres][:20],
        "last_synced_at": None,
    }
    with db_session() as conn:
        return _insert_entry_row(conn, values)


def _apply_update(
    conn: sqlite3.Connection, existing: dict[str, Any], fields: dict[str, Any]
) -> dict[str, Any]:
    updates: dict[str, Any] = {}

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

    if "user_completed" in fields:
        updates["user_completed"] = int(bool(fields["user_completed"]))

    if "liked_notes" in fields:
        updates["liked_notes"] = _normalize_notes(fields["liked_notes"])

    if "disliked_notes" in fields:
        updates["disliked_notes"] = _normalize_notes(fields["disliked_notes"])

    if "genres" in fields:
        genres = fields["genres"] or []
        if isinstance(genres, str):
            try:
                parsed = json.loads(genres)
                genres = parsed if isinstance(parsed, list) else [genres]
            except ValueError:
                genres = [g.strip() for g in genres.split(",") if g.strip()]
        updates["genres"] = json.dumps([str(g) for g in genres][:20], ensure_ascii=False)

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
    row = conn.execute("SELECT * FROM media_entries WHERE id = ?", (existing["id"],)).fetchone()
    return row_to_entry(row)


def update_entry(entry_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    """Apply a partial update (PATCH). A rank_position triggers a clean reorder."""

    with db_session() as conn:
        row = conn.execute("SELECT * FROM media_entries WHERE id = ?", (int(entry_id),)).fetchone()
        if not row:
            raise NotFoundError(f"Entry #{entry_id} was not found.")
        existing = row_to_entry(row)
        updates = {key: value for key, value in payload.items() if key in _UPDATABLE_FIELDS}
        updated = _apply_update(conn, existing, updates) if updates else existing
        if "rank_position" in payload and payload["rank_position"] is not None:
            final_rank = move_entry_to_rank(conn, existing["id"], payload["rank_position"])
            updated["rank_position"] = final_rank
        return updated


def delete_entry(entry_id: int) -> None:
    with db_session() as conn:
        cursor = conn.execute("DELETE FROM media_entries WHERE id = ?", (int(entry_id),))
        if cursor.rowcount == 0:
            raise NotFoundError(f"Entry #{entry_id} was not found.")
        normalize_ranks(conn)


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
            conn.execute(
                """
                UPDATE media_entries SET
                    title = ?, cover_image = ?, status = ?, total_units = ?,
                    latest_aired_unit = ?, next_airing_at = ?, next_airing_episode = ?,
                    genres = ?, last_synced_at = ?
                WHERE id = ?
                """,
                (
                    media["title"],
                    media.get("cover_image") or "",
                    media.get("status") or "FINISHED",
                    media.get("total_units"),
                    media.get("latest_aired_unit"),
                    media.get("next_airing_at"),
                    media.get("next_airing_episode"),
                    json.dumps(media.get("genres") or [], ensure_ascii=False),
                    now,
                    entry_id,
                ),
            )
            updated += 1
    return {
        "updated": updated,
        "failed": failed,
        "total": len(linked),
        "synced_at": now,
        "message": f"Refreshed {updated} of {len(linked)} AniList-linked entries."
        + (f" {failed} could not be found." if failed else ""),
    }
