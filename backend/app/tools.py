"""Tool-calling functions exposed to the local Ollama model.

The six function names match the public contract:

* get_my_watching_list(media_type=None)
* get_my_rankings(media_type=None, limit=50)
* get_upcoming_releases(days=30)
* search_anilist(query, media_type=None)
* add_or_update_entry(title, media_type=None, progress=None, user_completed=None,
  liked_notes=None, disliked_notes=None)
* set_rank(title, rank_position)
"""

from __future__ import annotations

import json
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any

from . import anilist
from . import entries as entries_service
from .db import db_session, read_session
from .errors import AniListError, AppError, EntryError, ValidationError

TOOL_LABELS: dict[str, str] = {
    "get_my_watching_list": "Checked active list",
    "get_my_rankings": "Checked your rankings",
    "get_upcoming_releases": "Checked upcoming releases",
    "search_anilist": "Searched AniList",
    "add_or_update_entry": "Updated your list",
    "set_rank": "Updated rank",
}

_UNIT_SHORT = {"ANIME": "Ep", "MANGA": "Ch"}
_UNIT_PLURAL = {"ANIME": "eps", "MANGA": "chs"}


def _fmt_unix(ts: int | None) -> str | None:
    if ts is None:
        return None
    try:
        dt = datetime.fromtimestamp(int(ts), tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return dt.strftime("%a, %b %d, %Y at %H:%M UTC")


def _clean_media_type(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().upper()
    if text in ("", "ALL", "BOTH", "ANY", "NONE", "NULL"):
        return None
    if text not in ("ANIME", "MANGA"):
        raise ValidationError("media_type must be ANIME or MANGA.")
    return text


def _clean_filter_type(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().upper()
    if text in ("", "ALL", "BOTH", "ANY", "NONE", "NULL"):
        return None
    if text in ("ANIME", "MANGA", "ROMANCE", "NON_ROMANCE"):
        return text
    raise ValidationError(
        "media_type must be ANIME or MANGA (or ROMANCE / NON_ROMANCE when the Romance split is on)."
    )


def _int_or_none(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip()
        if text.lower() in ("", "none", "null"):
            return None
        try:
            number = float(text)
        except ValueError:
            raise ValidationError(f"Expected a whole number, got '{value}'.") from None
    elif isinstance(value, (int, float)):
        number = float(value)
    else:
        raise ValidationError("Expected a whole number.")
    if not number.is_integer():
        raise ValidationError("Expected a whole number.")
    return int(number)


def _bool_or_none(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "yes", "1", "y"):
            return True
        if lowered in ("false", "no", "0", "n"):
            return False
    raise ValidationError("Expected true or false.")


def _str_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text.lower() in ("", "null", "none"):
        return None
    return text


def _progress_text(entry: dict[str, Any]) -> str:
    short = _UNIT_SHORT.get(entry.get("media_type"), "Ep")
    total = entry.get("total_units")
    if total is not None:
        return f"{short} {entry.get('progress', 0)} / {total}"
    return f"{short} {entry.get('progress', 0)}"


def _entry_view(entry: dict[str, Any], *, include_notes: bool = True) -> dict[str, Any]:
    view: dict[str, Any] = {
        "id": entry.get("id"),
        "anilist_id": entry.get("anilist_id"),
        "title": entry.get("title"),
        "media_type": entry.get("media_type"),
        "status": entry.get("status"),
        "progress": entry.get("progress"),
        "total_units": entry.get("total_units"),
        "latest_aired_unit": entry.get("latest_aired_unit"),
        "progress_label": _progress_text(entry),
        "user_completed": bool(entry.get("user_completed")),
        "rank_position": entry.get("rank_position"),
        "category": entry.get("category"),
        "next_airing_at": entry.get("next_airing_at"),
        "next_airing_at_readable": _fmt_unix(entry.get("next_airing_at")),
        "next_airing_episode": entry.get("next_airing_episode"),
        "next_release": entry.get("next_release"),
        "genres": entry.get("genres") or [],
    }
    latest = entry.get("latest_aired_unit")
    progress = int(entry.get("progress") or 0)
    if latest is not None and int(latest) > progress:
        view["behind_by"] = int(latest) - progress
        view["behind_label"] = f"Behind by {view['behind_by']} {_UNIT_PLURAL.get(entry.get('media_type'), 'eps')}"
    else:
        view["behind_by"] = 0
    if include_notes:
        view["liked_notes"] = entry.get("liked_notes")
        view["disliked_notes"] = entry.get("disliked_notes")
    return view


# ---------------------------------------------------------------------------
# The six tool functions
# ---------------------------------------------------------------------------


def get_my_watching_list(media_type: str | None = None) -> dict[str, Any]:
    """Return active/unfinished entries with progress and status."""

    type_filter = _clean_filter_type(media_type)
    active = entries_service.list_active_entries(type_filter)
    return {
        "count": len(active),
        "media_type_filter": type_filter or "ALL",
        "entries": [_entry_view(entry) for entry in active],
        "note": "Active/unfinished only. Completed finished titles are hidden from this list.",
    }


def get_my_rankings(media_type: str | None = None, limit: int = 50) -> dict[str, Any]:
    """Return the ranked list with positions, liked notes and disliked notes."""

    type_filter = _clean_filter_type(media_type)
    parsed_limit = _int_or_none(limit)
    if parsed_limit is None:
        parsed_limit = 50
    parsed_limit = max(1, min(parsed_limit, 200))
    with read_session() as conn:
        options = entries_service.ranking_options(conn)
    ranked = entries_service.list_entries(type_filter)
    sliced = ranked[:parsed_limit]
    items = [
        {
            "rank_position": entry["rank_position"],
            "category": entry.get("category"),
            "ranking_category": entry.get("ranking_category"),
            "title": entry["title"],
            "media_type": entry["media_type"],
            "status": entry["status"],
            "progress": entry["progress"],
            "total_units": entry["total_units"],
            "user_completed": entry["user_completed"],
            "genres": entry["genres"],
            "liked_notes": entry["liked_notes"],
            "disliked_notes": entry["disliked_notes"],
        }
        for entry in sliced
    ]
    if options["split_media"]:
        rank_note = "Each of the Anime, Manga, and Romance rankings starts at #1. Use ranking_category to identify the list."
    elif options["romance_mode"]:
        rank_note = (
            "rank_position 1 is the user's favorite. The Romance split is on: entries are ranked "
            "in two independent lists: Romance (category ROMANCE) and General (category NON_ROMANCE). "
            "Use the list names Romance and General when talking to the user."
        )
    else:
        rank_note = (
            "rank_position 1 is the user's favorite. Ranks are a single strict global order "
            "across anime and manga."
        )
    return {
        "total_ranked": len(ranked),
        "returned": len(items),
        "media_type_filter": type_filter or "ALL",
        "romance_split": options["romance_mode"],
        "entries": items,
        "note": rank_note,
    }


def get_upcoming_releases(days: int = 30) -> dict[str, Any]:
    """Known episodes, premieres, and chapters for saved titles."""

    parsed_days = _int_or_none(days)
    if parsed_days is None:
        parsed_days = 30
    parsed_days = max(1, min(parsed_days, 365))
    now = int(time.time())
    cutoff = now + parsed_days * 86400

    today = datetime.fromtimestamp(now).date()
    last_day = today + timedelta(days=parsed_days)
    entries = entries_service.list_entries()
    scheduled: list[tuple[float, dict[str, Any]]] = []
    undated = []
    for entry in entries:
        release = entry.get("next_release") or {}
        kind = release.get("kind") or "episode"
        airing_at = _int_or_none(release.get("at"))
        if airing_at is None and kind == "episode":
            airing_at = _int_or_none(entry.get("next_airing_at"))
        raw_date = release.get("date")
        release_date = None
        if release.get("date_precision") == "day" and isinstance(raw_date, str):
            try:
                release_date = date.fromisoformat(raw_date)
            except ValueError:
                pass
        if airing_at is not None:
            if not now <= airing_at <= cutoff:
                continue
        elif release_date is None:
            if release or entry["status"] in ("RELEASING", "NOT_YET_RELEASED"):
                undated.append({
                    "title": entry["title"], "media_type": entry["media_type"],
                    "label": release.get("label"), "announced_date": raw_date,
                })
            continue
        elif not today <= release_date <= last_day:
            continue
        sort_at = airing_at if airing_at is not None else datetime.combine(release_date, datetime.min.time()).timestamp()
        scheduled.append(
            (sort_at, {
                "title": entry["title"],
                "media_type": entry["media_type"],
                "kind": kind,
                "label": release.get("label"),
                "part_title": release.get("title"),
                "episode": (release.get("episode") or entry.get("next_airing_episode")) if kind == "episode" else None,
                "airing_at": airing_at,
                "airing_at_readable": _fmt_unix(airing_at) if airing_at is not None else raw_date,
                "date_precision": "time" if airing_at is not None else "day",
                "hours_until": round((airing_at - now) / 3600, 1) if airing_at is not None else None,
                "progress": entry["progress"],
                "total_units": entry["total_units"],
            })
        )
    releases = [item for _, item in sorted(scheduled, key=lambda event: event[0])]
    return {
        "days_ahead": parsed_days,
        "now_readable": _fmt_unix(now),
        "count": len(releases),
        "releases": releases,
        "undated": undated,
        "note": "Scheduled releases are for saved titles. A day without a time is a calendar date. Undated titles may have an upcoming release, but their next date is unconfirmed.",
    }


async def search_anilist(query: str, media_type: str | None = None) -> dict[str, Any]:
    """Search AniList GraphQL for real metadata, counts and airing schedule."""

    query_text = str(query or "").strip()
    if not query_text:
        raise ValidationError("A search query is required.")
    type_filter = _clean_media_type(media_type)
    page = await anilist.search_anilist(query_text, type_filter, per_page=6)
    results = []
    for item in page["results"][:6]:
        results.append(
            {
                "anilist_id": item["anilist_id"],
                "title": item["title"],
                "media_type": item["media_type"],
                "format": item.get("format"),
                "status": item["status"],
                "total_units": item["total_units"],
                "latest_aired_unit": item["latest_aired_unit"],
                "next_airing_at": item["next_airing_at"],
                "next_airing_at_readable": _fmt_unix(item.get("next_airing_at")),
                "next_airing_episode": item.get("next_airing_episode"),
                "next_release": item.get("next_release"),
                "genres": item.get("genres") or [],
                "average_score": item.get("average_score"),
                "description": (item.get("description") or "")[:280],
            }
        )
    return {
        "query": query_text,
        "media_type_filter": type_filter or "ALL",
        "count": len(results),
        "results": results,
        "note": "Live data from AniList (cached locally). Unit totals mean episodes for anime and chapters for manga."
        if results
        else "No AniList titles matched. Try a shorter title or omit media_type.",
    }


async def add_or_update_entry(
    title: str,
    media_type: str | None = None,
    progress: int | None = None,
    user_completed: bool | None = None,
    liked_notes: str | None = None,
    disliked_notes: str | None = None,
) -> dict[str, Any]:
    """Add a title (via AniList if needed) or update an existing entry in SQLite."""

    title_text = str(title or "").strip()
    if not title_text:
        raise ValidationError("A title is required.")
    type_filter = _clean_media_type(media_type)
    progress_value = _int_or_none(progress)
    if progress_value is not None and progress_value < 0:
        raise ValidationError("progress cannot be negative.")
    completed_value = _bool_or_none(user_completed)
    liked_value = _str_or_none(liked_notes)
    disliked_value = _str_or_none(disliked_notes)
    # Preserve an explicitly cleared note (empty string -> None) only when the
    # caller actually supplied a non-None value.
    liked_supplied = liked_notes is not None
    disliked_supplied = disliked_notes is not None

    with read_session() as conn:
        existing = entries_service.find_entry_by_title(conn, title_text)

    if existing and (type_filter is None or existing["media_type"] == type_filter):
        fields: dict[str, Any] = {}
        changes: list[str] = []
        if progress_value is not None:
            fields["progress"] = progress_value
            changes.append(f"progress → {progress_value}")
        if completed_value is not None:
            fields["user_completed"] = completed_value
            changes.append(f"completed → {completed_value}")
            if completed_value and progress_value is None and existing.get("total_units"):
                fields["progress"] = existing["total_units"]
                changes.append(f"progress → {existing['total_units']}")
        if liked_supplied:
            fields["liked_notes"] = liked_value
            changes.append("liked notes updated")
        if disliked_supplied:
            fields["disliked_notes"] = disliked_value
            changes.append("disliked notes updated")

        if fields:
            updated = entries_service.update_entry(existing["id"], fields)
        else:
            updated = existing
        view = _entry_view(updated)
        view["note"] = (
            f"Updated existing entry '{updated['title']}' (matched from '{title_text}')."
            if fields
            else f"Found existing entry '{updated['title']}' (matched from '{title_text}'); nothing to change."
        )
        return {"action": "updated", "changed": changes, "entry": view}

    # Not in the DB (or the user asked for the other media type): find it on AniList.
    page = await anilist.search_anilist(title_text, type_filter, per_page=6)
    results = page.get("results") or []
    if not results:
        raise EntryError(f"No AniList title found for '{title_text}'" + (f" ({type_filter})." if type_filter else "."))
    media = results[0]
    new_progress = progress_value if progress_value is not None else 0
    new_completed = bool(completed_value) if completed_value is not None else False
    if new_completed and progress_value is None and media.get("total_units"):
        new_progress = int(media["total_units"])

    entry, created = entries_service.add_entry_from_anilist(
        media,
        progress=new_progress,
        user_completed=new_completed if completed_value is not None else False,
        liked_notes=liked_value if liked_supplied else None,
        disliked_notes=disliked_value if disliked_supplied else None,
        update_existing=False,
    )
    view = _entry_view(entry)
    view["note"] = (
        f"Added '{entry['title']}' from AniList at rank #{entry['rank_position']}."
        if created
        else f"AniList title '{entry['title']}' was already in the list."
    )
    return {"action": "added" if created else "unchanged", "changed": ["added to list"], "entry": view}


def set_rank(title: str, rank_position: int) -> dict[str, Any]:
    """Move an existing entry to an exact numbered rank, shifting other entries cleanly."""

    title_text = str(title or "").strip()
    if not title_text:
        raise ValidationError("A title is required.")
    target = _int_or_none(rank_position)
    if target is None:
        raise ValidationError("rank_position must be a whole number.")
    if target < 1:
        raise ValidationError("rank_position must be 1 or greater.")

    with db_session() as conn:
        existing = entries_service.find_entry_by_title(conn, title_text)
        if not existing:
            raise EntryError(f"'{title_text}' is not in the user's list, so it cannot be ranked. Add it first.")
        previous_rank = existing.get("rank_position")
        final_rank = entries_service.move_entry_to_rank(conn, existing["id"], target)
        options = entries_service.ranking_options(conn)
        rows = conn.execute("SELECT * FROM media_entries").fetchall()
        items = [
            entries_service.row_to_entry(row, **options) for row in rows
        ]
        if options["romance_mode"]:
            categories = entries_service.MEDIA_RANKING_ORDER if options["split_media"] else entries_service.CATEGORY_ORDER
            order = {name: index for index, name in enumerate(categories)}
            items.sort(
                key=lambda item: (
                    order[item["ranking_category"]],
                    item.get("rank_position") if item.get("rank_position") is not None else 10**9,
                    item.get("id") or 0,
                )
            )
        else:
            items.sort(
                key=lambda item: (
                    item.get("rank_position") is None,
                    item.get("rank_position") or 10**9,
                    item.get("id") or 0,
                )
            )
        rankings = [
            {
                "rank_position": item["rank_position"],
                "title": item["title"],
                "media_type": item["media_type"],
                "category": item.get("category"),
                "ranking_category": item.get("ranking_category"),
            }
            for item in items
        ]
    note = f"Moved '{existing['title']}' from rank #{previous_rank} to #{final_rank}."
    if target > final_rank:
        note += f" Requested rank #{target} was beyond the list, so it was placed last (#{final_rank})."
    if options["split_media"]:
        note += " Ranks are tracked separately for Anime, Manga, and Romance."
    elif options["romance_mode"]:
        note += " Ranks are tracked separately for the Romance and General lists."
    return {
        "title": existing["title"],
        "previous_rank": previous_rank,
        "new_rank": final_rank,
        "total_entries": len(rankings),
        "rankings": rankings,
        "note": note,
    }


# ---------------------------------------------------------------------------
# JSON schemas for Ollama /api/chat
# ---------------------------------------------------------------------------


def _fn_schema(name: str, description: str, properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required or [],
            },
        },
    }


TOOL_SCHEMAS: list[dict[str, Any]] = [
    _fn_schema(
        "get_my_watching_list",
        "Get the user's active/unfinished anime and manga with current progress, total units, latest aired unit, behind-by count, completion flag and next airing info. Call this before answering anything about what they are watching or behind on.",
        {
            "media_type": {
                "type": "string",
                "enum": ["ANIME", "MANGA", "ROMANCE", "NON_ROMANCE"],
                "description": "Optional filter. Omit for both anime and manga. ROMANCE / NON_ROMANCE filter the two lists when the Romance split is on.",
            }
        },
    ),
    _fn_schema(
        "get_my_rankings",
        "Get the user's numbered ranking (rank_position 1 = favorite) with liked_notes and disliked_notes. Use ranking_category to identify independent rankings when the Romance split is on. NON_ROMANCE is shown as General in the app. Call this for favorites, top/bottom lists, ranking questions, or to understand their taste.",
        {
            "media_type": {
                "type": "string",
                "enum": ["ANIME", "MANGA", "ROMANCE", "NON_ROMANCE"],
                "description": "Optional filter. Omit for all entries. ROMANCE / NON_ROMANCE select one of the two split rankings.",
            },
            "limit": {
                "type": "integer",
                "description": "Maximum entries to return from the top (default 50).",
                "minimum": 1,
                "maximum": 200,
            },
        },
    ),
    _fn_schema(
        "get_upcoming_releases",
        "Get dated season and movie premieres, episodes, and chapters for the user's saved titles within the next N days. Undated titles are listed separately. Always call this before stating upcoming release dates.",
        {
            "days": {
                "type": "integer",
                "description": "Look-ahead window in days (default 30).",
                "minimum": 1,
                "maximum": 365,
            }
        },
    ),
    _fn_schema(
        "search_anilist",
        "Search the free AniList GraphQL API for real, current anime/manga metadata: status, episode or chapter counts, airing schedule, genres and description. Use before stating any title's episode count, chapters, status or release date.",
        {
            "query": {"type": "string", "description": "Title or keywords to search for."},
            "media_type": {
                "type": "string",
                "enum": ["ANIME", "MANGA"],
                "description": "Optional filter. Omit to search both.",
            },
        },
        required=["query"],
    ),
    _fn_schema(
        "add_or_update_entry",
        "Add a title to the user's list (fetching real metadata from AniList if it is not already tracked) or update an existing entry's progress, completion flag, liked notes or disliked notes. Titles are matched by exact or partial title. Returns the confirmed resulting entry.",
        {
            "title": {"type": "string", "description": "Title of the anime or manga."},
            "media_type": {
                "type": "string",
                "enum": ["ANIME", "MANGA"],
                "description": "Optional; useful when adding a new title to pick anime vs manga.",
            },
            "progress": {
                "type": "integer",
                "description": "New episodes watched or chapters read. Omit to leave unchanged.",
                "minimum": 0,
            },
            "user_completed": {
                "type": "boolean",
                "description": "true marks it completed, false unmarks it. Omit to leave unchanged.",
            },
            "liked_notes": {
                "type": "string",
                "description": "What the user liked. Omit to leave unchanged; pass an empty string to clear.",
            },
            "disliked_notes": {
                "type": "string",
                "description": "What the user disliked. Omit to leave unchanged; pass an empty string to clear.",
            },
        },
        required=["title"],
    ),
    _fn_schema(
        "set_rank",
        "Move an existing entry to an exact numbered rank (1-based) in the user's ranking. Other entries in the same list shift automatically so ranks stay contiguous. Requires the title to already be in the list.",
        {
            "title": {"type": "string", "description": "Exact or partial title of an existing entry."},
            "rank_position": {
                "type": "integer",
                "description": "Target numbered rank, starting at 1 for favorite.",
                "minimum": 1,
            },
        },
        required=["title", "rank_position"],
    ),
]

_SCHEMA_BY_NAME = {schema["function"]["name"]: schema["function"] for schema in TOOL_SCHEMAS}


async def execute_tool(name: str, raw_arguments: Any) -> dict[str, Any]:
    """Run one tool by name, validating and filtering arguments first.

    Raises :class:`AppError` with a user-safe message on failure.
    """

    if name not in _SCHEMA_BY_NAME:
        raise EntryError(f"Unknown tool '{name}'.")

    args = raw_arguments
    if isinstance(args, str):
        try:
            args = json.loads(args) if args.strip() else {}
        except ValueError:
            args = {}
    if not isinstance(args, dict):
        args = {}

    allowed = set(_SCHEMA_BY_NAME[name]["parameters"]["properties"].keys())
    clean = {key: value for key, value in args.items() if key in allowed}
    # Treat literal "null" from small models as a missing optional value.
    for key, value in list(clean.items()):
        if key not in ("liked_notes", "disliked_notes", "query", "title") and isinstance(value, str) and value.strip().lower() in ("null", "none"):
            clean[key] = None

    try:
        if name == "get_my_watching_list":
            return get_my_watching_list(media_type=clean.get("media_type"))
        if name == "get_my_rankings":
            return get_my_rankings(media_type=clean.get("media_type"), limit=clean.get("limit", 50))
        if name == "get_upcoming_releases":
            return get_upcoming_releases(days=clean.get("days", 30))
        if name == "search_anilist":
            return await search_anilist(query=clean.get("query", ""), media_type=clean.get("media_type"))
        if name == "add_or_update_entry":
            return await add_or_update_entry(
                title=clean.get("title", ""),
                media_type=clean.get("media_type"),
                progress=clean.get("progress"),
                user_completed=clean.get("user_completed"),
                liked_notes=clean.get("liked_notes"),
                disliked_notes=clean.get("disliked_notes"),
            )
        if name == "set_rank":
            return set_rank(title=clean.get("title", ""), rank_position=clean.get("rank_position"))
    except AppError:
        raise
    except sqlite3.Error as exc:
        raise EntryError(f"Local database error: {exc}") from exc
    raise EntryError(f"Tool '{name}' is not implemented.")


def summarize_tool_result(name: str, args: dict[str, Any], result: dict[str, Any] | None, error: str | None = None) -> str:
    """Short human-readable badge summary for the chat UI."""

    if error:
        text = error.strip().splitlines()[0]
        return (text[:80] + "…") if len(text) > 80 else text
    data = result or {}
    if name == "get_my_watching_list":
        count = data.get("count", 0)
        return f"{count} active {'entry' if count == 1 else 'entries'}" if count else "Nothing active"
    if name == "get_my_rankings":
        total = data.get("total_ranked", 0)
        return f"{total} ranked {'entry' if total == 1 else 'entries'}" if total else "No rankings yet"
    if name == "get_upcoming_releases":
        count = data.get("count", 0)
        return f"{count} release{'s' if count != 1 else ''} in the next {data.get('days_ahead', 30)} days"
    if name == "search_anilist":
        count = data.get("count", 0)
        return f"Found {count} title{'s' if count != 1 else ''}" if count else "No matches"
    if name == "add_or_update_entry":
        entry = data.get("entry") or {}
        action = data.get("action")
        if action == "added":
            return f"Added “{entry.get('title', '')}”"
        return f"Updated “{entry.get('title', '')}”" if data.get("changed") else f"Found “{entry.get('title', '')}”"
    if name == "set_rank":
        return f"Moved “{data.get('title', '')}” to #{data.get('new_rank', '?')}"
    return "Done"
