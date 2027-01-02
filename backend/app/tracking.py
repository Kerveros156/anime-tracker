"""Optional managed-browser watch/read tracking.

A small WebView2 (pywebview) window is launched as a subprocess.  The page
engine reports lightweight page facts (URL, series links, unit lists, video
state) back to this module, which decides when to confirm a site match, where
to navigate, and when to advance an entry's progress.

The module is intentionally self-contained: disabling or removing the feature
from Settings closes the managed window and deletes its profile, filter cache,
saved links and tracking history.  Progress already written to entries stays.
"""

from __future__ import annotations

import difflib
import importlib.util
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

from . import adblock, config, entries
from .db import db_session, read_session, utc_now_iso
from .errors import AppError, NotFoundError, ValidationError
from .settings import get_setting, set_setting

logger = logging.getLogger("anime_tracker.tracking")

ANIME_SOURCE = "animepahe"
MANGA_SOURCE = "weebcentral"

SOURCES: dict[str, dict[str, Any]] = {
    ANIME_SOURCE: {
        "id": ANIME_SOURCE,
        "label": "AnimePahe",
        "short_label": "AnimePahe",
        "media_type": "ANIME",
        "base_url": "https://animepahe.pw",
        "unit_one": "episode",
        "unit_many": "episodes",
        "unit_word": "Episode",
    },
    MANGA_SOURCE: {
        "id": MANGA_SOURCE,
        "label": "Weeb Central",
        "short_label": "WeebCentral",
        "media_type": "MANGA",
        "base_url": "https://weebcentral.com",
        "unit_one": "chapter",
        "unit_many": "chapters",
        "unit_word": "Chapter",
    },
}

PROGRESS_THRESHOLD = 0.9
MANGA_LOOSE_DWELL_SECONDS = 1.6
CONFIRM_SCORE = 0.86
CONFIRM_GAP = 0.08
MAX_CHOICES = 5

_LOCK = threading.RLock()
_SESSION: dict[str, Any] | None = None
_PROCESS: subprocess.Popen | None = None
_LAST_BROWSER_ERROR: str | None = None

_WEEBCENTRAL_SERIES_RE = re.compile(
    r"^https?://(?:www\.)?weebcentral\.com/series/([A-Za-z0-9]+)(?:/|$)", re.I
)
_WEEBCENTRAL_CHAPTER_RE = re.compile(
    r"^https?://(?:www\.)?weebcentral\.com/chapters/([A-Za-z0-9]+)(?:/|$)", re.I
)
_ANIMEPAHE_SERIES_RE = re.compile(
    r"^https?://(?:www\.)?animepahe\.[a-z]+/anime/([0-9a-fA-F-]+)(?:/|$)", re.I
)
_ANIMEPAHE_PLAY_RE = re.compile(
    r"^https?://(?:www\.)?animepahe\.[a-z]+/play/([0-9a-fA-F-]+)/([A-Za-z0-9]+)(?:/|$)",
    re.I,
)
_UNIT_NUMBER_RE = re.compile(r"(?:chapter|ch\.?|episode|ep\.?|#)\s*([0-9]{1,5}(?:\.[0-9]+)?)", re.I)
_YEAR_RE = re.compile(r"year\s*:?\s*((?:19|20)\d{2})", re.I)


# ---------------------------------------------------------------------------
# Paths, feature state and storage
# ---------------------------------------------------------------------------


def tracking_root() -> Path:
    return config.data_dir() / "tracking"


def profile_dir() -> Path:
    return tracking_root() / "profile"


def adblock_dir() -> Path:
    return tracking_root() / "adblock"


def _remove_tree(path: Path) -> None:
    """Delete a directory tree, waiting briefly for browser files to unlock."""

    for _ in range(16):
        if not path.exists():
            return
        try:
            shutil.rmtree(path)
        except OSError:
            time.sleep(0.25)
            continue
        if not path.exists():
            return
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
        if path.exists():
            logger.warning("Could not remove %s completely", path)


def _dir_size(path: Path) -> int:
    total = 0
    try:
        if not path.exists():
            return 0
        for item in path.rglob("*"):
            if item.is_file():
                try:
                    total += item.stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


_STORAGE_CACHE_TTL_SECONDS = 30.0
_STORAGE_CACHE: dict[str, Any] = {"at": 0.0, "bytes": 0, "root": ""}


def storage_bytes(*, force: bool = False) -> int:
    now = time.monotonic()
    root = str(tracking_root())
    if (
        not force
        and int(_STORAGE_CACHE.get("bytes") or 0) > 0
        and _STORAGE_CACHE.get("root") == root
        and now - float(_STORAGE_CACHE.get("at") or 0) < _STORAGE_CACHE_TTL_SECONDS
    ):
        return int(_STORAGE_CACHE.get("bytes") or 0)
    total = _dir_size(profile_dir()) + _dir_size(adblock_dir())
    _STORAGE_CACHE["at"] = now
    _STORAGE_CACHE["bytes"] = total
    _STORAGE_CACHE["root"] = root
    return total


def browser_available() -> bool:
    return sys.platform == "win32" and importlib.util.find_spec("webview") is not None


def _feature_state(choice: str, installed: bool) -> str:
    if installed and choice == "enabled":
        return "enabled"
    if installed:
        return "disabled"
    if choice == "unset":
        return "unset"
    return "not_installed"


def _read_feature(conn: Any | None = None) -> dict[str, Any]:
    if conn is None:
        with read_session() as own_conn:
            return _read_feature(own_conn)
    choice = str(get_setting(conn, "tracking_choice", "unset") or "unset")
    installed = str(get_setting(conn, "tracking_installed", "0") or "0") == "1"
    state = _feature_state(choice, installed)
    storage = storage_bytes()
    return {
        "choice": choice,
        "installed": installed,
        "enabled": state == "enabled",
        "state": state,
        "browser_available": browser_available(),
        "storage_bytes": storage,
        "storage_mb": round(storage / (1024 * 1024), 2),
        "browser_label": "Microsoft Edge WebView2",
        "sources": [
            {
                "id": info["id"],
                "label": info["label"],
                "media_type": info["media_type"],
                "base_url": info["base_url"],
            }
            for info in SOURCES.values()
        ],
    }


def _require_enabled() -> None:
    feature = _read_feature()
    if not feature["enabled"]:
        raise AppError(
            "Auto-tracking is off. Turn on Watch/Read tracking in Settings first.",
            code="tracking_disabled",
            status_code=409,
        )


def set_feature(action: str) -> dict[str, Any]:
    """Handle install / enable / disable / decline / uninstall actions."""

    action = str(action or "").strip().lower()
    if action not in {"enable", "disable", "decline", "uninstall"}:
        raise ValidationError("Unknown tracking action.")
    if action == "enable" and not browser_available():
        raise AppError(
            "The managed browser needs Microsoft Edge WebView2 and the optional pywebview "
            "component. Run Anime Tracker on Windows from the desktop build or install "
            "pywebview into the backend environment, then try again.",
            code="tracking_unavailable",
            status_code=503,
        )

    if action in {"disable", "decline", "uninstall"}:
        close_active(clear_error=True)

    with db_session() as conn:
        choice = str(get_setting(conn, "tracking_choice", "unset") or "unset")
        installed = str(get_setting(conn, "tracking_installed", "0") or "0") == "1"
        if action == "enable":
            set_setting(conn, "tracking_installed", "1")
            set_setting(conn, "tracking_choice", "enabled")
        elif action == "disable":
            if installed:
                set_setting(conn, "tracking_choice", "disabled")
            else:
                set_setting(conn, "tracking_choice", "declined")
                set_setting(conn, "tracking_installed", "0")
        elif action == "decline":
            set_setting(conn, "tracking_choice", "declined")
            set_setting(conn, "tracking_installed", "0")
        elif action == "uninstall":
            conn.execute("DELETE FROM tracking_season_links")
            conn.execute("DELETE FROM tracking_links")
            conn.execute("DELETE FROM tracking_events")
            # Phone pairing/device data belongs to this optional feature too.
            conn.execute("DELETE FROM mobile_pairing_codes")
            conn.execute("DELETE FROM mobile_devices")
            conn.execute("DELETE FROM mobile_events")
            conn.execute("DELETE FROM tracking_progress_epochs")
            set_setting(conn, "tracking_mobile_enabled", "0")
            set_setting(conn, "tracking_choice", "declined")
            set_setting(conn, "tracking_installed", "0")

    if action == "uninstall":
        # Remove the browser profile (cookies/cache) and downloaded filter lists.
        # WebView2 helper processes can keep files locked for a moment after the
        # window closes, so retry briefly instead of silently leaving data behind.
        for folder in (profile_dir(), adblock_dir()):
            _remove_tree(folder)
        _STORAGE_CACHE["at"] = 0.0
        _STORAGE_CACHE["bytes"] = 0
        _STORAGE_CACHE["root"] = ""
        try:
            from . import mobile

            mobile.on_tracking_uninstalled()
        except Exception:
            logger.exception("Could not stop the phone tracking listener")
    elif action in {"enable", "disable", "decline"}:
        try:
            from . import mobile

            mobile.sync_listener()
        except Exception:
            logger.exception("Could not sync the phone tracking listener")
    return status_payload()


# ---------------------------------------------------------------------------
# Links and events
# ---------------------------------------------------------------------------


def _source_info(source: str) -> dict[str, Any]:
    info = SOURCES.get(source)
    if info is None:
        raise ValidationError("Unsupported tracking source.")
    return info


def _source_for_media(media_type: str) -> str:
    return ANIME_SOURCE if str(media_type).upper() == "ANIME" else MANGA_SOURCE


def _row_to_link(row: Any) -> dict[str, Any]:
    data = dict(row)
    info = SOURCES.get(data.get("source"), {})
    data["source_label"] = info.get("label", data.get("source"))
    data["base_url"] = info.get("base_url")
    return data


def get_link(entry_id: int) -> dict[str, Any] | None:
    with read_session() as conn:
        row = conn.execute(
            "SELECT * FROM tracking_links WHERE entry_id = ?", (int(entry_id),)
        ).fetchone()
    return _row_to_link(row) if row else None


def get_season_link(entry_id: int, source: str, season_index: int) -> dict[str, Any] | None:
    with read_session() as conn:
        row = conn.execute(
            "SELECT * FROM tracking_season_links "
            "WHERE entry_id = ? AND source = ? AND season_index = ?",
            (int(entry_id), source, int(season_index)),
        ).fetchone()
    return _row_to_link(row) if row else None


def remember_season_link(
    entry_id: int,
    source: str,
    season_index: int,
    season_title: str | None,
    link: dict[str, Any],
) -> None:
    """Preserve a link from an older database under its matching season row."""

    if not link.get("series_key") or not link.get("series_url"):
        return
    now = utc_now_iso()
    with db_session() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO tracking_season_links "
            "(entry_id, source, season_index, season_title, series_key, series_url, "
            "series_title, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(entry_id),
                source,
                int(season_index),
                str(season_title or "").strip() or None,
                link["series_key"],
                link["series_url"],
                link.get("series_title"),
                now,
                now,
            ),
        )


def list_links(conn: Any | None = None) -> list[dict[str, Any]]:
    if conn is None:
        with read_session() as own_conn:
            return list_links(own_conn)
    rows = conn.execute(
        "SELECT link.*, entry.title AS entry_title, entry.media_type AS media_type, "
        "entry.progress AS progress, entry.total_units AS total_units, "
        "(SELECT sl.season_index FROM tracking_season_links AS sl "
        " WHERE sl.entry_id = link.entry_id AND sl.source = link.source "
        " AND sl.series_key = link.series_key ORDER BY sl.season_index LIMIT 1) AS season_index, "
        "(SELECT sl.season_title FROM tracking_season_links AS sl "
        " WHERE sl.entry_id = link.entry_id AND sl.source = link.source "
        " AND sl.series_key = link.series_key ORDER BY sl.season_index LIMIT 1) AS season_title "
        "FROM tracking_links AS link JOIN media_entries AS entry ON entry.id = link.entry_id "
        "ORDER BY link.updated_at DESC, link.id DESC"
    ).fetchall()
    result = []
    for row in rows:
        data = _row_to_link(row)
        data["entry_title"] = row["entry_title"]
        data["media_type"] = row["media_type"]
        data["progress"] = int(row["progress"] or 0)
        data["total_units"] = row["total_units"]
        result.append(data)
    return result


def _log_event(
    *,
    entry_id: int,
    source: str | None,
    action: str,
    unit_number: int | None = None,
    unit_label: str | None = None,
    previous_progress: int | None = None,
    new_progress: int | None = None,
    detail: str | None = None,
) -> int:
    with db_session() as conn:
        cursor = conn.execute(
            "INSERT INTO tracking_events "
            "(entry_id, source, action, unit_number, unit_label, previous_progress, new_progress, detail, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(entry_id),
                source,
                action,
                unit_number,
                unit_label,
                previous_progress,
                new_progress,
                detail,
                utc_now_iso(),
            ),
        )
        return int(cursor.lastrowid)


def _canonical_series_url(source: str, url: str) -> tuple[str, str] | None:
    """Return ``(series_key, canonical_series_url)`` for a supported site URL."""

    url = str(url or "").strip()
    if source == MANGA_SOURCE:
        match = _WEEBCENTRAL_SERIES_RE.match(url)
        if match:
            key = match.group(1)
            return key, f"https://weebcentral.com/series/{key}"
    elif source == ANIME_SOURCE:
        match = _ANIMEPAHE_SERIES_RE.match(url)
        if match:
            key = match.group(1)
            return key, f"https://animepahe.pw/anime/{key}"
    return None


def _allowed_navigation_url(source: str, url: str) -> bool:
    """Only navigate the managed window to known content pages on the source."""

    url = str(url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    path = parsed.path or "/"
    if source == MANGA_SOURCE:
        if host not in ("weebcentral.com", "www.weebcentral.com"):
            return False
        return bool(
            _WEEBCENTRAL_SERIES_RE.match(url)
            or _WEEBCENTRAL_CHAPTER_RE.match(url)
            or path.startswith("/search")
            or path == "/"
        )
    if source == ANIME_SOURCE:
        if not host.startswith("animepahe.") and host != "www.animepahe.pw":
            # Accept animepahe.pw and common current mirrors.
            if not re.fullmatch(r"(?:www\.)?animepahe\.[a-z]+", host):
                return False
        return bool(
            _ANIMEPAHE_SERIES_RE.match(url)
            or _ANIMEPAHE_PLAY_RE.match(url)
            or path == "/"
            or path.startswith("/anime/")
            or path.startswith("/play/")
        )
    return False


def upsert_link(
    entry_id: int,
    source: str,
    series_url: str,
    series_title: str | None = None,
    *,
    season_index: int | None = None,
    season_title: str | None = None,
) -> dict[str, Any]:
    info = _source_info(source)
    entry = entries.get_entry(entry_id)
    if entry["media_type"] != info["media_type"]:
        raise ValidationError(
            f"{info['label']} tracks {info['media_type'].lower()} titles, not {entry['media_type'].lower()}."
        )
    parsed = _canonical_series_url(source, series_url)
    if not parsed:
        raise ValidationError("That does not look like a supported series page URL.")
    key, canonical = parsed
    rows = _season_rows(entry) if entry["media_type"] == "ANIME" else []
    if season_index is None:
        if rows:
            matched = _match_season_row(rows, series_title)
            if matched is not None:
                season_index = int(matched["index"])
                if not season_title:
                    season_title = str(matched.get("title") or "") or None
        else:
            season_index = 0
    else:
        season_index = int(season_index)
        if not season_title and rows and 0 <= season_index < len(rows):
            season_title = str(rows[season_index].get("title") or "") or None
    season_title = str(season_title or "").strip() or None
    existing = get_link(entry_id)
    existing_season = (
        get_season_link(entry_id, source, season_index) if season_index is not None else None
    )
    now = utc_now_iso()
    with db_session() as conn:
        conn.execute(
            "INSERT INTO tracking_links "
            "(entry_id, source, series_key, series_url, series_title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(entry_id) DO UPDATE SET source = excluded.source, "
            "series_key = excluded.series_key, series_url = excluded.series_url, "
            "series_title = excluded.series_title, updated_at = excluded.updated_at",
            (
                int(entry_id),
                source,
                key,
                canonical,
                (str(series_title or "").strip() or None),
                now,
                now,
            ),
        )
        if season_index is not None:
            conn.execute(
                "INSERT INTO tracking_season_links "
                "(entry_id, source, season_index, season_title, series_key, series_url, "
                "series_title, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(entry_id, source, season_index) DO UPDATE SET "
                "season_title = excluded.season_title, series_key = excluded.series_key, "
                "series_url = excluded.series_url, series_title = excluded.series_title, "
                "updated_at = excluded.updated_at",
                (
                    int(entry_id),
                    source,
                    int(season_index),
                    season_title,
                    key,
                    canonical,
                    (str(series_title or "").strip() or None),
                    now,
                    now,
                ),
            )
    link = get_link(entry_id)
    if link is None:
        raise NotFoundError("Could not save that link.")
    if season_index is not None:
        link["season_index"] = int(season_index)
        link["season_title"] = season_title
    changed = (
        existing is None
        or existing.get("series_key") != key
        or existing.get("source") != source
    )
    if not changed and season_index is not None:
        changed = (
            existing_season is None
            or existing_season.get("series_key") != key
            or existing_season.get("source") != source
        )
    if changed:
        title = link.get("series_title") or canonical
        if season_title and rows and len(rows) > 1:
            title = f"{title} ({season_title})"
        _log_event(
            entry_id=entry_id,
            source=source,
            action="link",
            detail=f"Linked to {info['label']}: {title}",
        )
    return link


def unlink_entry(entry_id: int) -> dict[str, Any]:
    entry = entries.get_entry(entry_id)
    existing = get_link(entry_id)
    if existing is None:
        raise NotFoundError("That title is not linked to a site yet.")
    with db_session() as conn:
        conn.execute("DELETE FROM tracking_season_links WHERE entry_id = ?", (int(entry_id),))
        conn.execute("DELETE FROM tracking_links WHERE entry_id = ?", (int(entry_id),))
    _log_event(
        entry_id=entry_id,
        source=existing.get("source"),
        action="unlink",
        detail=f"Unlinked from {_source_info(existing['source'])['label']}",
    )
    with _LOCK:
        if _SESSION is not None and int(_SESSION.get("entry_id") or 0) == int(entry_id):
            _SESSION["link"] = None
            _SESSION["phase"] = "searching"
            _SESSION["phase_text"] = "Site link removed. Searching again…"
            _queue_navigate(_SESSION, _search_url(_SESSION))
    return {"unlinked": True, "entry_id": entry["id"]}


# ---------------------------------------------------------------------------
# Entry metadata helpers
# ---------------------------------------------------------------------------


def _normalize_title(value: Any) -> str:
    text = str(value or "").strip().lower()
    text = text.replace("&", " and ")
    text = re.sub(r"^\s*(?:official|read first|read last|premium)\s+", "", text)
    # Normalize ordinal season spellings so "2nd Season" and "Season 2"
    # compare identically across AniList titles and site titles.
    text = re.sub(r"\b(\d+)(?:st|nd|rd|th)\s+season\b", r"season \1", text)
    text = re.sub(r"\bfirst\s+season\b", "season 1", text)
    text = re.sub(r"\bsecond\s+season\b", "season 2", text)
    text = re.sub(r"\bthird\s+season\b", "season 3", text)
    text = re.sub(r"\bfourth\s+season\b", "season 4", text)
    text = re.sub(r"\bfifth\s+season\b", "season 5", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _cached_media(entry: dict[str, Any]) -> dict[str, Any]:
    anilist_id = entry.get("anilist_id")
    if not anilist_id:
        return {}
    try:
        with read_session() as conn:
            row = conn.execute(
                "SELECT payload FROM anilist_cache WHERE cache_key = ?",
                (f"media:v2:{int(anilist_id)}",),
            ).fetchone()
        if not row:
            return {}
        payload = json.loads(row["payload"])
        media = payload.get("Media") if isinstance(payload, dict) else None
        return media if isinstance(media, dict) else {}
    except Exception:
        return {}


def _collect_aliases(values: list[Any], media: dict[str, Any]) -> list[str]:
    raw = [str(value or "") for value in values]
    title_obj = media.get("title") if isinstance(media.get("title"), dict) else {}
    for key in ("romaji", "english", "native", "userPreferred"):
        value = title_obj.get(key)
        if value:
            raw.append(str(value))
    synonyms = media.get("synonyms")
    if isinstance(synonyms, list):
        raw.extend(str(item) for item in synonyms if item)
    result: list[str] = []
    seen: set[str] = set()
    for value in raw:
        normalized = _normalize_title(value)
        if normalized and normalized not in seen:
            seen.add(normalized)
            result.append(normalized)
    return result


def _entry_aliases(entry: dict[str, Any]) -> list[str]:
    values: list[str] = [str(entry.get("title") or "")]
    for season in entry.get("seasons") or []:
        title = str(season.get("title") or "").strip()
        if title and not re.fullmatch(r"season\s+\d+", title, re.I):
            values.append(title)
    return _collect_aliases(values, _cached_media(entry))


def _season_aliases(season: dict[str, Any]) -> list[str]:
    media = _cached_media({"anilist_id": season.get("anilist_id")})
    return _collect_aliases([season.get("title")], media)


def _season_rows(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Ordered season checklist rows with cumulative unit offsets.

    Grouped entries store progress as a cumulative count across seasons (and
    movies).  A site series page represents one season, so searches and
    episode numbers must be translated between the cumulative entry scale and
    the season-local scale.
    """

    seasons = entry.get("seasons") or []
    if len(seasons) < 2:
        return []
    rows: list[dict[str, Any]] = []
    offset = 0
    for index, season in enumerate(seasons):
        episodes = season.get("episodes")
        if not isinstance(episodes, int) or episodes <= 0:
            latest = season.get("latest_aired_unit")
            if isinstance(latest, int) and latest > 0:
                episodes = latest
            else:
                return []
        title = str(season.get("title") or "").strip() or f"Season {index + 1}"
        rows.append(
            {
                "index": index,
                "offset": offset,
                "episodes": int(episodes),
                "title": title,
                "year": season.get("season_year") if isinstance(season.get("season_year"), int) else None,
                "format": season.get("format"),
                "progress": int(season.get("progress") or 0),
                "aliases": _season_aliases(season),
            }
        )
        offset += int(episodes)
    return rows


def _season_row_for_target(rows: list[dict[str, Any]], target: int) -> dict[str, Any] | None:
    if not rows:
        return None
    for row in rows:
        if row["offset"] < target <= row["offset"] + row["episodes"]:
            return row
    return rows[-1] if target > rows[-1]["offset"] + rows[-1]["episodes"] else rows[0]


def _match_season_row(rows: list[dict[str, Any]], title: Any) -> dict[str, Any] | None:
    normalized = _normalize_title(title)
    if not normalized or not rows:
        return None
    best: dict[str, Any] | None = None
    best_score = 0.0
    for row in rows:
        score = 0.0
        for alias in row.get("aliases") or []:
            if not alias:
                continue
            if normalized == alias:
                score = 1.0
                break
            if len(alias) >= 4 and (alias in normalized or normalized in alias):
                coverage = min(len(alias), len(normalized)) / max(len(alias), len(normalized), 1)
                score = max(score, 0.86 + 0.08 * coverage)
            else:
                score = max(
                    score,
                    difflib.SequenceMatcher(None, alias, normalized).ratio() * 0.9,
                )
        if score > best_score:
            best_score = score
            best = row
    return best if best_score >= 0.88 else None


def _final_season_row(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Last season/movie row of a grouped entry (the final watched unit lives here)."""

    if not rows:
        return None
    populated = [row for row in rows if int(row.get("progress") or 0) > 0]
    if populated:
        return populated[-1]
    return rows[-1]


def _entry_format(entry: dict[str, Any]) -> str | None:
    media = _cached_media(entry)
    fmt = str(media.get("format") or "").strip().upper()
    return fmt or None


def _apply_target_season(session: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    if not rows or session.get("source") != ANIME_SOURCE:
        session["season_rows"] = []
        session["focus_season"] = None
        session["season"] = None
        session["season_offset"] = 0
        session["target_unit"] = max(1, int(session.get("global_target") or session.get("target_unit") or 1))
        return
    target = int(session.get("global_target") or session.get("target_unit") or 1)
    row = _season_row_for_target(rows, target)
    session["season_rows"] = rows
    session["focus_season"] = row
    session["season"] = row
    session["season_offset"] = int(row["offset"]) if row else 0
    if row is not None:
        session["target_unit"] = max(1, min(int(row["episodes"]), target - int(row["offset"])))
        session["search_query"] = row["title"]
        session["focus_aliases"] = list(row.get("aliases") or [_normalize_title(row["title"])])
        session["focus_title"] = row["title"]
        session["focus_year"] = row.get("year")
        session["focus_units"] = int(row["episodes"])
        session["focus_format"] = row.get("format")
    else:
        session["search_query"] = session["entry_title"]
        session["focus_format"] = session.get("entry_format")


def _configure_caught_up(session: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    """Entry has no next unit (all seasons complete).

    Keep all season rows available so a rewatch maps back to the cumulative
    episode number, but anchor search/link resolution on the final season (or
    movie) so the page opened belongs to the unit that was actually finished.
    Never auto-open a "next" episode in caught-up mode.
    """

    session["caught_up"] = True
    session["season_rows"] = rows
    total = session.get("total_units")
    if rows:
        row = _final_season_row(rows)
        session["focus_season"] = row
        session["season"] = row
        session["season_offset"] = int(row["offset"]) if row else 0
        if row is not None:
            session["search_query"] = row["title"]
            session["focus_aliases"] = list(row.get("aliases") or [_normalize_title(row["title"])])
            session["focus_title"] = row["title"]
            session["focus_year"] = row.get("year")
            session["focus_units"] = int(row["episodes"])
            session["focus_format"] = row.get("format")
            local = int(row.get("progress") or 0)
            if local <= 0:
                local = int(session.get("progress") or total or row["episodes"]) - int(row["offset"])
            session["target_unit"] = max(1, min(int(row["episodes"]), local))
            return
    session["focus_season"] = None
    session["season"] = None
    session["season_offset"] = 0
    session["search_query"] = session["entry_title"]
    session["focus_aliases"] = list(session.get("aliases") or [_normalize_title(session["entry_title"])])
    session["focus_title"] = session["entry_title"]
    session["focus_year"] = session.get("entry_year")
    session["focus_units"] = total
    session["focus_format"] = session.get("entry_format")
    session["target_unit"] = max(1, int(total)) if isinstance(total, int) and total > 0 else 1


def _bind_season_to_link(session: dict[str, Any], link: dict[str, Any] | None) -> None:
    """Bind the active season to the entry's target/final season row.

    A link can never pull the session back to a different season: the target
    row decides the season offset and local unit number, while the link only
    identifies the site page for that row.
    """

    rows = session.get("season_rows") or []
    if not rows or session.get("source") != ANIME_SOURCE:
        session["season"] = None
        session["season_offset"] = 0
        if not session.get("caught_up"):
            session["target_unit"] = max(
                1, int(session.get("global_target") or session.get("target_unit") or 1)
            )
        return
    target = int(session.get("global_target") or session.get("target_unit") or 1)
    active = session.get("focus_season")
    if not isinstance(active, dict):
        active = _final_season_row(rows) if session.get("caught_up") else _season_row_for_target(rows, target)
    if not isinstance(active, dict) and link and link.get("series_title"):
        active = _match_season_row(rows, link.get("series_title"))
    if not isinstance(active, dict):
        session["season"] = None
        session["season_offset"] = 0
        return
    session["season"] = active
    session["season_offset"] = int(active["offset"])
    if session.get("caught_up"):
        local = int(active.get("progress") or 0)
        if local <= 0:
            local = int(session.get("progress") or target) - int(active["offset"])
        if local <= 0:
            local = int(active.get("episodes") or 1)
    else:
        local = target - int(active["offset"])
        if local <= 0:
            local = 1
    session["target_unit"] = max(1, min(int(active["episodes"]), local))


def _session_link_scope(session: dict[str, Any]) -> tuple[int | None, str | None]:
    """Season key under which a confirmed link for this session is stored."""

    if session.get("source") != ANIME_SOURCE:
        return 0, None
    rows = session.get("season_rows") or []
    if not rows:
        return 0, None
    row = session.get("season")
    if not isinstance(row, dict):
        row = session.get("focus_season")
    if not isinstance(row, dict):
        target = int(session.get("global_target") or session.get("target_unit") or 1)
        row = _final_season_row(rows) if session.get("caught_up") else _season_row_for_target(rows, target)
    if not isinstance(row, dict):
        return None, None
    return int(row["index"]), str(row.get("title") or "") or None


def _resolve_entry_link(
    entry_id: int, source: str, session: dict[str, Any], rows: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """Pick the remembered site link that belongs to this session's season."""

    legacy = get_link(entry_id)
    if legacy is not None and legacy.get("source") != source:
        legacy = None
    if source == ANIME_SOURCE and rows:
        target_row = session.get("focus_season")
        if not isinstance(target_row, dict):
            target = int(session.get("global_target") or session.get("target_unit") or 1)
            target_row = _final_season_row(rows) if session.get("caught_up") else _season_row_for_target(rows, target)
        if not isinstance(target_row, dict):
            return None
        season_link = get_season_link(entry_id, source, int(target_row["index"]))
        if season_link is not None:
            return season_link
        # Databases from older builds stored only one link per entry.  Match it
        # to its season row and preserve it so other seasons keep their page.
        if legacy is not None and legacy.get("series_title"):
            matched = _match_season_row(rows, legacy.get("series_title"))
            if matched is not None:
                remember_season_link(
                    entry_id,
                    source,
                    int(matched["index"]),
                    str(matched.get("title") or "") or None,
                    legacy,
                )
                if int(matched["index"]) == int(target_row["index"]):
                    return legacy
        return None
    if legacy is not None:
        return legacy
    if source == ANIME_SOURCE:
        return get_season_link(entry_id, source, 0)
    return None


def _next_season_row(session: dict[str, Any]) -> dict[str, Any] | None:
    rows = session.get("season_rows") or []
    season = session.get("season")
    if not rows or not isinstance(season, dict):
        return None
    for row in rows:
        if int(row["index"]) == int(season["index"]) + 1:
            return row
    return None


def _entry_year(entry: dict[str, Any]) -> int | None:
    media = _cached_media(entry)
    start = media.get("startDate") if isinstance(media.get("startDate"), dict) else {}
    year = start.get("year")
    if isinstance(year, int) and year > 1900:
        return year
    for season in entry.get("seasons") or []:
        season_year = season.get("season_year")
        if isinstance(season_year, int) and season_year > 1900:
            return season_year
    return None


def _parse_year_from_context(context: str) -> int | None:
    match = _YEAR_RE.search(context or "")
    return int(match.group(1)) if match else None


# ---------------------------------------------------------------------------
# Managed browser session
# ---------------------------------------------------------------------------


def _search_url_for(
    source: str,
    title: str,
    fallback_title: str | None = None,
    alt_queries: list[str] | None = None,
) -> str:
    if source == MANGA_SOURCE:
        url = f"https://weebcentral.com/search?text={quote(title)}"
    else:
        url = f"https://animepahe.pw/?at_query={quote(title)}"
    clean_title = str(title or "").strip()
    fallback = str(fallback_title or "").strip()
    if fallback and fallback.lower() != clean_title.lower():
        url += f"&at_fallback={quote(fallback)}"
    seen = {clean_title.lower(), fallback.lower()}
    for alt in alt_queries or []:
        value = str(alt or "").strip()
        if not value or value.lower() in seen:
            continue
        seen.add(value.lower())
        url += f"&at_alt={quote(value)}"
        if len(seen) >= 6:
            break
    return url


def _search_url(session: dict[str, Any]) -> str:
    alt_queries: list[str] = []
    alt_queries.extend(str(item) for item in (session.get("focus_aliases") or []))
    alt_queries.extend(str(item) for item in (session.get("aliases") or []))
    return _search_url_for(
        session["source"],
        session.get("search_query") or session["entry_title"],
        session.get("entry_title"),
        alt_queries,
    )


def _target_fragment(session: dict[str, Any]) -> str:
    target = max(1, int(session.get("target_unit") or 1))
    fragment = f"#at-target={target}"
    if session.get("source") == ANIME_SOURCE and session.get("season_rows"):
        row = session.get("season") or session.get("focus_season")
        season_offset = int(session.get("season_offset") or 0)
        episodes = int(row.get("episodes") or 0) if isinstance(row, dict) else 0
        if season_offset > 0 and episodes > 0:
            fragment += f"&at-season-offset={season_offset}&at-season-len={episodes}"
    return fragment


def _series_navigate_url(session: dict[str, Any], link: dict[str, Any]) -> str:
    """Series page URL to open in the managed browser.

    AnimePahe's SPA loads episodes through a paginated API (30/page).  The
    hash hint is ignored by the site but tells our page agent which page of
    releases to request for the entry's current target episode (and, for
    grouped entries, the season's cumulative offset and length so continued
    numbering can be aligned).
    """

    url = str(link["series_url"])
    if session.get("source") == ANIME_SOURCE:
        return f"{url}{_target_fragment(session)}"
    return url


def _queue_navigate(session: dict[str, Any], url: str | None) -> None:
    if not url:
        return
    if not _allowed_navigation_url(session["source"], url):
        logger.warning("Refused to navigate managed browser to %s", url)
        return
    session["nav_seq"] = int(session.get("nav_seq") or 0) + 1
    if session.get("mobile"):
        # Phone browsers must never be redirected away from what the user
        # opened; only an explicit action (for example "Watch next") may
        # navigate, and the mobile response returns that URL as a directive.
        session["suggested_navigate"] = url
        return
    session["pending_navigate"] = {"seq": session["nav_seq"], "url": url}


def _set_overlay(session: dict[str, Any], overlay: dict[str, Any] | None) -> None:
    if overlay is None:
        session["overlay"] = None
        session.pop("overlay_set_at", None)
        return
    overlay = dict(overlay)
    overlay.setdefault("id", f"at-{uuid.uuid4().hex[:8]}")
    current = session.get("overlay")
    if current and current.get("id") == overlay.get("id"):
        return
    session["overlay"] = overlay
    session["overlay_set_at"] = time.monotonic()


def _prune_overlay(session: dict[str, Any]) -> None:
    overlay = session.get("overlay")
    if not overlay:
        return
    auto_hide = overlay.get("autoHideMs")
    if auto_hide:
        set_at = float(session.get("overlay_set_at") or 0.0)
        if set_at and time.monotonic() - set_at >= float(auto_hide) / 1000.0:
            session["overlay"] = None
            session.pop("overlay_set_at", None)


def _show_toast(session: dict[str, Any], title: str, body: str = "", auto_hide_ms: int = 4200) -> None:
    _set_overlay(
        session,
        {
            "id": f"toast:{uuid.uuid4().hex[:8]}",
            "tone": "success",
            "title": title,
            "body": body,
            "actions": [],
            "autoHideMs": auto_hide_ms,
        },
    )


def _session_summary(session: dict[str, Any] | None) -> dict[str, Any] | None:
    if not session:
        return None
    _prune_overlay(session)
    info = _source_info(session["source"])
    current = session.get("current_unit")
    overlay = session.get("overlay")
    return {
        "id": session["id"],
        "entry_id": session["entry_id"],
        "entry_title": session["entry_title"],
        "media_type": session["media_type"],
        "source": session["source"],
        "source_label": info["label"],
        "phase": session.get("phase"),
        "phase_text": session.get("phase_text"),
        "target_unit": session.get("target_unit"),
        "caught_up": bool(session.get("caught_up")),
        "season_title": (
            session["season"].get("title")
            if isinstance(session.get("season"), dict)
            else None
        ),
        "current_unit": current.get("number") if current else None,
        "current_label": current.get("label") if current else None,
        "progress": session.get("progress"),
        "total_units": session.get("total_units"),
        "linked": session.get("link") is not None and not bool((session.get("link") or {}).get("pending")),
        "link_pending": bool((session.get("link") or {}).get("pending")),
        "link": (
            None
            if (session.get("link") or {}).get("pending")
            else session.get("link")
        ),
        "page_url": (session.get("page") or {}).get("url"),
        "page_title": (session.get("page") or {}).get("title"),
        "blocked_count": int(session.get("blocked_count") or 0),
        "adblock_active": True,
        "overlay": overlay,
        "started_at": session.get("started_at"),
        "last_seen_at": session.get("last_seen_at"),
    }


def _recent_events(limit: int = 20, conn: Any | None = None) -> list[dict[str, Any]]:
    if conn is None:
        with read_session() as own_conn:
            return _recent_events(limit, own_conn)
    rows = conn.execute(
        "SELECT event.*, entry.title AS entry_title, entry.media_type AS media_type, "
        "entry.progress AS entry_progress, entry.user_completed AS entry_completed "
        "FROM tracking_events AS event "
        "LEFT JOIN media_entries AS entry ON entry.id = event.entry_id "
        "ORDER BY event.id DESC LIMIT ?",
        (int(limit),),
    ).fetchall()
    events: list[dict[str, Any]] = []
    latest_progress_by_entry: dict[int, int] = {}
    for row in rows:
        data = dict(row)
        entry_id = int(data["entry_id"])
        entry = {
            "entry_id": entry_id,
            "entry_title": data.pop("entry_title", None),
            "media_type": data.pop("media_type", None),
            "entry_progress": data.pop("entry_progress", None),
            "entry_completed": bool(data.pop("entry_completed", 0)),
        }
        data["undone"] = bool(data.get("undone"))
        undoable = False
        if data.get("action") == "progress" and not data["undone"]:
            if latest_progress_by_entry.get(entry_id) is None:
                latest_progress_by_entry[entry_id] = int(data["id"])
                undoable = (
                    entry["entry_progress"] is not None
                    and int(entry["entry_progress"]) == int(data.get("new_progress") or 0)
                )
        data["undoable"] = undoable
        data["entry"] = entry
        data["source_label"] = SOURCES.get(data.get("source") or "", {}).get("label")
        events.append(data)
    return events


def _revision(conn: Any | None = None) -> int:
    if conn is None:
        with read_session() as own_conn:
            return _revision(own_conn)
    event_max = conn.execute("SELECT COALESCE(MAX(id), 0) AS m FROM tracking_events").fetchone()["m"]
    link_max = conn.execute("SELECT COALESCE(MAX(id), 0) AS m FROM tracking_links").fetchone()["m"]
    return int(event_max) * 1000 + int(link_max)


def status_payload() -> dict[str, Any]:
    global _SESSION, _PROCESS
    # Polling clients call this frequently; one read connection covers the
    # feature flags, links, activity log and revision instead of four.
    with read_session() as conn:
        feature = _read_feature(conn)
        links = list_links(conn)
        events = _recent_events(conn=conn)
        revision = _revision(conn)
    process_alive = _PROCESS is not None and _PROCESS.poll() is None
    with _LOCK:
        if _SESSION is not None and not process_alive:
            # The user closed the managed window (or it exited unexpectedly).
            _SESSION = None
            _PROCESS = None
        summary = _session_summary(_SESSION)
        browser_error = _LAST_BROWSER_ERROR
    return {
        **feature,
        "active_session": summary,
        "links": links,
        "events": events,
        "revision": revision,
        "browser_error": browser_error,
        "adblock": {
            "enabled": True,
            "description": "EasyList + EasyPrivacy domain filters, downloaded only when the feature is on.",
        },
    }


def _browser_script_path() -> Path:
    return Path(__file__).resolve().parents[1] / "tracking_browser.py"


def _spawn_browser(session_id: str, api_base: str) -> subprocess.Popen:
    script = _browser_script_path()
    if config.is_frozen():
        # PyInstaller builds re-enter the frozen executable with a dedicated flag.
        cmd = [sys.executable, "--tracking-browser"]
    else:
        if not script.is_file():
            raise AppError(
                "The managed browser component is missing from this build.",
                code="tracking_unavailable",
                status_code=503,
            )
        cmd = [sys.executable, "-u", str(script)]
    api_base = str(api_base or "").rstrip("/")
    if not re.match(r"^http://127\.0\.0\.1:\d+$", api_base):
        api_base = "http://127.0.0.1:8000"
    cmd.extend(
        [
            "--api",
            api_base,
            "--session",
            session_id,
            "--data-dir",
            str(config.data_dir()),
        ]
    )
    env = os.environ.copy()
    env.setdefault("PYTHONUTF8", "1")
    creationflags = 0
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    logger.info("Launching managed tracking browser: session=%s api=%s", session_id, api_base)
    return subprocess.Popen(
        cmd,
        cwd=str(script.parent.parent),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )


def _terminate_process_tree(process: subprocess.Popen) -> None:
    """Close the managed browser and its WebView2 child processes."""

    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=5,
            )
            return
        except Exception:
            pass
    try:
        process.terminate()
    except Exception:
        pass


def close_active(*, clear_error: bool = False) -> None:
    with _LOCK:
        process = _PROCESS
        globals()["_SESSION"] = None
        globals()["_PROCESS"] = None
        if clear_error:
            globals()["_LAST_BROWSER_ERROR"] = None
    if process is not None and process.poll() is None:
        _terminate_process_tree(process)
        try:
            process.wait(timeout=3)
        except Exception:
            try:
                process.kill()
            except Exception:
                pass


def _entry_year_for_session(entry: dict[str, Any]) -> int | None:
    return _entry_year(entry)


def build_entry_session(
    entry: dict[str, Any], *, session_id: str | None = None, queue_initial: bool = True
) -> dict[str, Any]:
    """Create the shared tracking state for an entry without UI side effects.

    Desktop managed-browser sessions and phone observations both use this state
    machine.  The phone adapter passes ``queue_initial=False`` because a tab is
    already on a page the user opened and must not be redirected to a search.
    """

    source = _source_for_media(entry["media_type"])
    progress = int(entry.get("progress") or 0)
    total = entry.get("total_units")
    caught_up = bool(isinstance(total, int) and total > 0 and progress >= total)
    target = progress if caught_up else progress + 1
    target = max(1, target)
    entry_format = _entry_format(entry)
    rows = _season_rows(entry) if source == ANIME_SOURCE else []
    entry_aliases = _entry_aliases(entry)

    session: dict[str, Any] = {
        "id": session_id or uuid.uuid4().hex,
        "entry_id": int(entry["id"]),
        "entry_title": entry["title"],
        "media_type": entry["media_type"],
        "source": source,
        "aliases": entry_aliases,
        "entry_year": _entry_year_for_session(entry),
        "entry_format": entry_format,
        "progress": progress,
        "total_units": total,
        "entry_status": entry.get("status"),
        "target_unit": target,
        "global_target": target,
        "link": None,
        "phase": "starting",
        "phase_text": "Preparing tracking…",
        "started_at": utc_now_iso(),
        "last_seen_at": utc_now_iso(),
        "last_seen_monotonic": time.monotonic(),
        "pending_navigate": None,
        "nav_seq": 0,
        "overlay": None,
        "candidates": [],
        "search_signature": None,
        "search_dismissed_signature": None,
        "page_series": None,
        "page_unit": None,
        "page": None,
        "units": [],
        "unit_resolved_for": None,
        "current_unit": None,
        "blocked_count": 0,
        "challenge_notified": False,
        "links_prompted": None,
        "revision": 0,
        "season_rows": [],
        "focus_season": None,
        "focus_aliases": list(entry_aliases),
        "focus_title": entry["title"],
        "focus_year": _entry_year_for_session(entry),
        "focus_units": total,
        "focus_format": entry_format,
        "search_query": entry["title"],
        "season": None,
        "season_offset": 0,
        "site_number_offset": 0,
        "pending_candidate": None,
        "rejected_candidates": [],
        "search_rejected": False,
        "caught_up": caught_up,
        "caught_up_prompted": None,
    }
    if caught_up:
        _configure_caught_up(session, rows)
    else:
        _apply_target_season(session, rows)
    link = _resolve_entry_link(int(entry["id"]), source, session, rows)
    session["link"] = link
    _bind_season_to_link(session, link)
    if queue_initial:
        initial_url = _series_navigate_url(session, link) if link else _search_url(session)
        _queue_navigate(session, initial_url)
    return session


def open_entry(entry_id: int, *, api_base: str) -> dict[str, Any]:
    """Open (or reuse) the managed browser for an entry's next unit."""

    _require_enabled()
    if not browser_available():
        raise AppError(
            "The managed browser is not available in this environment.",
            code="tracking_unavailable",
            status_code=503,
        )
    entry = entries.get_entry(entry_id)
    close_active(clear_error=True)

    session = build_entry_session(entry)
    session_id = session["id"]
    with _LOCK:
        globals()["_SESSION"] = session
        globals()["_LAST_BROWSER_ERROR"] = None
        try:
            process = _spawn_browser(session_id, api_base)
        except Exception as exc:
            globals()["_SESSION"] = None
            raise AppError(
                f"Could not launch the managed browser: {exc}",
                code="tracking_launch_failed",
                status_code=500,
            ) from exc
        globals()["_PROCESS"] = process
    return status_payload()


def _announce_progress_in_session(session: dict[str, Any], updated: dict[str, Any]) -> None:
    session["progress"] = int(updated.get("progress") or 0)
    session["total_units"] = updated.get("total_units")
    session["revision"] = int(session.get("revision") or 0) + 1


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------


_SITE_TITLE_SUFFIX_PATTERNS = (
    # "Foo Episode 12 Online", "Foo - Ep. 3", "Foo Chapter 24"
    re.compile(
        r"(?:\s*[|\u2022\u00b7\u2013\u2014-]\s*|\s+)"
        r"(?:episode|ep|chapter|ch\.?)\s*#?\s*\d+(?:\.\d+)?"
        r"(?:\s*(?:online|full|hd|sub|dub|english))?\s*$",
        re.I,
    ),
    # "Foo - 1 Online", "Foo | 12 Sub"
    re.compile(
        r"\s*[|\u2022\u00b7\u2013\u2014-]\s*\d+(?:\.\d+)?"
        r"\s*(?:online|full|hd|sub|dub|english)\s*$",
        re.I,
    ),
    # "Foo Watch Online", "Foo - Read Online"
    re.compile(
        r"(?:\s*[|\u2022\u00b7\u2013\u2014-]\s*|\s+)(?:watch|read)\s+online\s*$",
        re.I,
    ),
    # "Foo - AnimePahe", "Foo | Weeb Central"
    re.compile(
        r"\s*[|\u2022\u00b7\u2013\u2014-]\s*(?:animepahe|weeb\s*central)(?:\.[a-z]+)?\s*$",
        re.I,
    ),
    # "AnimePahe - Foo", "WeebCentral | Foo"
    re.compile(
        r"^\s*(?:animepahe|weeb\s*central)(?:\.[a-z]+)?\s*[|\u2022\u00b7\u2013\u2014-]\s*",
        re.I,
    ),
)


def _clean_site_title(value: Any, source: str | None = None) -> str:
    """Normalize a site/list title and drop page-title noise.

    Search results, links, and page ``<title>`` values on the supported sites
    sometimes include action words ("Watch ..."), unit numbers and page
    suffixes ("- 1 Online", "Episode 12 - AnimePahe").  Those are not part of
    the series title and break matching and AniList lookup.  Prefix action
    words are only removed when the value looks like a page title, so a real
    title such as "Read or Die" is left intact.
    """

    text = re.sub(r"\s+", " ", str(value or "")).strip()
    text = re.sub(r"^(?:official|read first|read last|premium)\s+", "", text, flags=re.I)
    had_page_noise = False
    for _ in range(4):
        before = text
        for pattern in _SITE_TITLE_SUFFIX_PATTERNS:
            text = pattern.sub("", text).strip()
        text = re.sub(r"[\s|\u2022\u00b7\u2013\u2014-]+$", "", text).strip()
        if text == before:
            break
        had_page_noise = True
    if had_page_noise and source == ANIME_SOURCE:
        # AnimePahe page titles are often "Watch <series> - <episode> Online".
        # Manga page titles are not prefixed with "Read " often enough to risk
        # stripping real titles such as "Read or Die".
        text = re.sub(r"^watch\s+", "", text, flags=re.I).strip()
    return text


def repair_dirty_entry_titles() -> int:
    """Repair list titles saved from raw site page titles (startup safety net)."""

    changed = 0
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, title, media_type FROM media_entries"
        ).fetchall()
        for row in rows:
            raw_title = str(row["title"] or "")
            if not raw_title:
                continue
            source = ANIME_SOURCE if str(row["media_type"]).upper() == "ANIME" else MANGA_SOURCE
            cleaned = _clean_site_title(raw_title, source)
            if cleaned and cleaned != raw_title:
                conn.execute(
                    "UPDATE media_entries SET title = ? WHERE id = ?",
                    (cleaned, int(row["id"])),
                )
                changed += 1
    return changed


def _candidate_units(candidate: dict[str, Any]) -> int | None:
    for key in ("units", "episodes", "chapters"):
        value = candidate.get(key)
        if isinstance(value, (int, float)) and value > 0:
            return int(value)
        if isinstance(value, str) and value.strip().isdigit():
            return int(value.strip())
    return None


def _candidate_format(raw: dict[str, Any], context: str) -> str | None:
    fmt = str(raw.get("format") or "").strip().upper()
    if fmt:
        return fmt
    match = re.search(r"\bType\s*:\s*([A-Za-z]+)", context, re.I)
    if match:
        return match.group(1).upper()
    matches = re.findall(r"\b(TV|MOVIE|OVA|ONA|SPECIAL)\b", context, re.I)
    return matches[-1].upper() if matches else None


def _annotate_candidate(source: str, raw: dict[str, Any]) -> dict[str, Any] | None:
    url = str(raw.get("url") or "").strip()
    parsed = _canonical_series_url(source, url)
    if not parsed:
        if source == ANIME_SOURCE and re.match(r"^/[0-9a-fA-F-]+$", url):
            parsed = _canonical_series_url(source, f"https://animepahe.pw/anime/{url.lstrip('/')}")
        if not parsed:
            return None
    key, canonical = parsed
    title = _clean_site_title(raw.get("title"), source)
    if not title:
        return None
    context = re.sub(r"\s+", " ", str(raw.get("context") or "")).strip()[:500]
    return {
        "url": canonical,
        "series_url": canonical,
        "series_key": key,
        "title": title,
        "context": context,
        "year": _parse_year_from_context(context) or raw.get("year"),
        "format": _candidate_format(raw, context),
        "units": _candidate_units(raw),
        "score": None,
        "match_note": None,
    }


def _title_similarity(alias: str, candidate: str) -> tuple[float, str]:
    """Score normalized titles without letting a longer spin-off tie an exact match."""

    if not alias or not candidate:
        return 0.0, "similar title"
    if alias == candidate:
        return 1.0, "exact title"
    alias_tokens = alias.split()
    cand_tokens = candidate.split()
    best = difflib.SequenceMatcher(None, alias, candidate).ratio()
    kind = "similar title"
    alias_len = len(alias)
    cand_len = len(candidate)
    if len(cand_tokens) > len(alias_tokens) and cand_tokens[: len(alias_tokens)] == alias_tokens:
        coverage = ((len(alias_tokens) / len(cand_tokens)) + (alias_len / cand_len)) / 2
        score = 0.78 + 0.14 * coverage
        if score > best:
            best = score
            kind = "title starts with match"
    elif len(alias_tokens) > len(cand_tokens) and alias_tokens[: len(cand_tokens)] == cand_tokens:
        coverage = ((len(cand_tokens) / len(alias_tokens)) + (cand_len / alias_len)) / 2
        score = 0.68 + 0.18 * coverage
        if score > best:
            best = score
            kind = "partial title match"
    elif alias in candidate or candidate in alias:
        coverage = min(alias_len, cand_len) / max(alias_len, cand_len)
        score = 0.72 + 0.16 * coverage
        if score > best:
            best = score
            kind = "title contains match"
    return best, kind


def _format_group(value: Any) -> str | None:
    fmt = str(value or "").strip().upper()
    if fmt in ("OVA", "ONA", "SPECIAL"):
        return "SPECIAL"
    if fmt in ("TV", "MOVIE"):
        return fmt
    return None


def _score_candidate(session: dict[str, Any], candidate: dict[str, Any]) -> tuple[float, str]:
    aliases = (
        session.get("focus_aliases")
        or session.get("aliases")
        or [_normalize_title(session.get("entry_title"))]
    )
    cand_norm = _normalize_title(candidate.get("title"))
    if not cand_norm:
        candidate["score"] = 0.0
        candidate["match_note"] = "empty title"
        return 0.0, "empty title"
    best = 0.0
    best_kind = "similar title"
    for alias in aliases:
        if not alias:
            continue
        score, kind = _title_similarity(alias, cand_norm)
        if score > best:
            best = score
            best_kind = kind
        if best >= 1.0:
            break
    notes: list[str] = [best_kind]
    score = best

    cand_year = candidate.get("year")
    focus_year = session.get("focus_year")
    if focus_year is None:
        focus_year = session.get("entry_year")
    if isinstance(cand_year, str) and cand_year.isdigit():
        cand_year = int(cand_year)
    if isinstance(cand_year, int) and cand_year > 1900 and isinstance(focus_year, int):
        if cand_year == focus_year:
            score += 0.05
            notes.append("year matches")
        elif abs(cand_year - focus_year) > 1:
            score -= 0.1
            notes.append(f"year differs ({cand_year} vs {focus_year})")
    elif isinstance(focus_year, int) and isinstance(cand_year, int) and cand_year <= 1900:
        score -= 0.08
        notes.append("year unknown")

    cand_format = _format_group(candidate.get("format"))
    focus_format = _format_group(
        session.get("focus_format") if session.get("focus_format") is not None else session.get("entry_format")
    )
    if cand_format and focus_format:
        if cand_format == focus_format:
            score += 0.03
            notes.append("format matches")
        else:
            score -= 0.12
            notes.append(f"format differs ({cand_format.lower()} vs {focus_format.lower()})")

    cand_units = candidate.get("units")
    total = session.get("focus_units")
    if total is None:
        total = session.get("total_units")
    if isinstance(cand_units, int) and isinstance(total, int) and total > 0:
        if cand_units == total:
            score += 0.04
            notes.append(f"{cand_units} {SOURCES[session['source']]['unit_many']} match")
        else:
            score -= 0.02
    score = round(max(0.0, score), 3)
    candidate["score"] = score
    candidate["match_note"] = " · ".join(notes)
    return score, candidate["match_note"]


def _rank_candidates(session: dict[str, Any], raw_candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    source = session["source"]
    seen: set[str] = set()
    ranked: list[dict[str, Any]] = []
    for raw in raw_candidates or []:
        candidate = _annotate_candidate(source, raw)
        if candidate is None or candidate["url"] in seen:
            continue
        seen.add(candidate["url"])
        _score_candidate(session, candidate)
        ranked.append(candidate)
    ranked.sort(key=lambda item: (-float(item.get("score") or 0), item["title"]))
    return ranked


def _is_confident(ranked: list[dict[str, Any]]) -> bool:
    if not ranked:
        return False
    top = float(ranked[0].get("score") or 0)
    if top < CONFIRM_SCORE:
        return False
    if len(ranked) == 1:
        return True
    second = float(ranked[1].get("score") or 0)
    return top - second >= CONFIRM_GAP


def _season_row_for_absolute(rows: list[dict[str, Any]], number: int) -> dict[str, Any] | None:
    for row in rows or []:
        if int(row["offset"]) < int(number) <= int(row["offset"]) + int(row["episodes"]):
            return row
    return None


def _map_site_unit(
    session: dict[str, Any], site_number: int | float | None
) -> tuple[int, int, dict[str, Any] | None]:
    """Translate a site episode number to (local, cumulative, season row).

    When a site lists episodes with the entry's cumulative (absolute) numbering
    the site number *is* the global episode number, even if one page covers
    several season rows (for example two single-episode specials listed as 88
    and 89).  Otherwise the site number is local to the active season row and
    the row's cumulative offset is added.
    """

    if site_number is None:
        return 0, 0, None
    number = int(float(site_number))
    rows = session.get("season_rows") or []
    season_offset = int(session.get("season_offset") or 0)
    if session.get("source") != ANIME_SOURCE:
        global_number = number + season_offset if rows else number
        return number, global_number, session.get("season")
    offset = int(session.get("site_number_offset") or 0)
    if rows and offset > 0 and offset == season_offset:
        global_number = number
        row = _season_row_for_absolute(rows, number) or session.get("season")
        base = int(row["offset"]) if isinstance(row, dict) else season_offset
        local_number = number - base
        if local_number <= 0:
            local_number = number - season_offset
        if local_number <= 0:
            local_number = number
        return local_number, global_number, row
    local_number = number - offset if offset > 0 and number - offset > 0 else number
    return local_number, local_number + season_offset, session.get("season")


def _local_unit_number(session: dict[str, Any], site_number: int | float | None) -> int:
    """Translate a site episode number to the season-local episode number."""

    return _map_site_unit(session, site_number)[0]


def _candidate_navigate_url(session: dict[str, Any], candidate: dict[str, Any]) -> str:
    url = str(candidate.get("series_url") or candidate.get("url") or "")
    if session.get("source") == ANIME_SOURCE:
        return f"{url}{_target_fragment(session)}"
    return url


def _candidate_overlay(
    session: dict[str, Any], ranked: list[dict[str, Any]], *, force_choice: bool = False
) -> dict[str, Any]:
    source = session["source"]
    info = _source_info(source)
    top = ranked[0]
    focus_title = str(session.get("focus_title") or session.get("entry_title") or "")
    title_differs = bool(focus_title and focus_title != session.get("entry_title"))
    meta_bits = []
    if top.get("year"):
        meta_bits.append(str(top["year"]))
    if top.get("units"):
        meta_bits.append(f"{top['units']} {info['unit_many']}")
    if top.get("match_note"):
        meta_bits.append(top["match_note"])
    meta = " · ".join(meta_bits)
    if _is_confident(ranked) and not force_choice:
        body = f"Found on {info['label']}: {top['title']}"
        if meta:
            body += f" ({meta})"
        if session.get("caught_up"):
            body += (
                f". “{session['entry_title']}” is at {session.get('progress')}/{session.get('total_units') or '?'} "
                f"(all caught up). Link it to open the series page and browse {info['unit_many']}?"
            )
        else:
            if title_differs:
                body += f". This is season “{focus_title}” for “{session['entry_title']}”"
            body += f". Link it and open your next {info['unit_one']}?"
        return {
            "id": f"confirm:{top['url']}:{session['entry_id']}",
            "tone": "brand",
            "title": "Is this the right series?",
            "body": body,
            "actions": [
                {"id": "confirm_candidate", "value": 0, "label": "Yes, that's it", "primary": True},
                {"id": "browse_site", "label": "Let me choose", "primary": False},
            ],
        }

    actions: list[dict[str, Any]] = []
    for index, candidate in enumerate(ranked[:MAX_CHOICES]):
        label = candidate["title"]
        extras = []
        if candidate.get("year"):
            extras.append(str(candidate["year"]))
        if candidate.get("units"):
            extras.append(f"{candidate['units']} {info['unit_many']}")
        if extras:
            label += f" ({' · '.join(extras)})"
        actions.append(
            {"id": "choose_candidate", "value": index, "label": label, "primary": index == 0}
        )
    actions.append({"id": "browse_site", "label": "None of these — let me browse", "primary": False})
    if session.get("caught_up"):
        title = f"Which one is “{session['entry_title']}”?"
        body = (
            f"“{session['entry_title']}” is at {session.get('progress')}/{session.get('total_units') or '?'} (all caught up). "
            f"Pick the matching {info['label']} series once to browse or rewatch — it will be remembered."
        )
    elif title_differs:
        title = f"Which one is “{focus_title}”?"
        body = (
            f"Next for “{session['entry_title']}” is season “{focus_title}”. "
            f"Pick the matching {info['label']} series once — it will be remembered."
        )
    else:
        title = f"Which one is “{session['entry_title']}”?"
        body = f"These matches came from {info['label']}. Pick the right series once — it will be remembered."
    if force_choice and session.get("search_rejected"):
        body = "That wasn't the right series. " + body
    return {
        "id": f"choose:{session['search_signature']}:{session['entry_id']}",
        "tone": "brand",
        "title": title,
        "body": body,
        "actions": actions,
    }


def _pending_link_overlay(
    session: dict[str, Any],
    link: dict[str, Any],
    *,
    started: bool = False,
    note: str | None = None,
) -> dict[str, Any]:
    """Ask for confirmation after the candidate series has already been opened."""

    info = _source_info(session["source"])
    site_title = str(link.get("series_title") or session.get("entry_title") or "")
    entry_title = str(session.get("entry_title") or "")
    focus_title = str(session.get("focus_title") or entry_title)
    parts = [f"Opened “{site_title}” on {info['label']}."]
    if session.get("caught_up"):
        parts.append(
            f"“{entry_title}” is at {session.get('progress')}/{session.get('total_units') or '?'} "
            f"(all caught up). Is this the right series to browse or rewatch?"
        )
    else:
        if focus_title and focus_title != entry_title:
            parts.append(f"This should be season “{focus_title}” for “{entry_title}”.")
        if started:
            target = int(session.get("target_unit") or 1)
            parts.append(f"Opening {info['unit_word']} {target} automatically.")
        parts.append("Is this the right series?")
    if note:
        parts.append(str(note))
    return {
        "id": f"confirm:{link.get('series_url')}:{session['entry_id']}",
        "tone": "brand",
        "title": "Is this the right series?",
        "body": " ".join(parts),
        "actions": [
            {"id": "confirm_candidate", "value": 0, "label": "Yes, that's it", "primary": True},
            {"id": "reject_candidate", "label": "No, choose another", "primary": False},
        ],
    }


def _caught_up_overlay(session: dict[str, Any], series_title: str) -> dict[str, Any]:
    info = _source_info(session["source"])
    season = session.get("season")
    season_title = str(season.get("title") or "") if isinstance(season, dict) else ""
    where = f" on “{series_title}”" if series_title else ""
    season_note = f" This page is for “{season_title}”." if season_title and season_title != series_title else ""
    return {
        "id": f"caught-up:{session['entry_id']}:{session.get('link', {}).get('series_key') if isinstance(session.get('link'), dict) else ''}",
        "tone": "success",
        "title": "You're all caught up",
        "body": (
            f"“{session['entry_title']}” is at {session.get('progress')}/{session.get('total_units') or '?'}."
            f"{season_note} Browse {info['unit_many']}{where} to rewatch or read; "
            "your progress is already complete."
        ),
        "actions": [{"id": "dismiss", "label": "Browse episodes", "primary": True}],
    }


# ---------------------------------------------------------------------------
# Progress updates
# ---------------------------------------------------------------------------


def _unit_label(
    session: dict[str, Any],
    number: int | float | None,
    fallback: str | None = None,
    *,
    season_row: dict[str, Any] | None = None,
) -> str:
    info = _source_info(session["source"])
    base = ""
    if fallback and str(fallback).strip():
        label = str(fallback).strip()
        if re.search(r"(chapter|episode|ch\.?|ep\.?|#)\s*\d", label, re.I):
            base = label
    if not base and number is not None:
        base = (
            f"{info['unit_word']} {number:g}"
            if isinstance(number, float) and not number.is_integer()
            else f"{info['unit_word']} {int(number)}"
        )
    if not base:
        base = info["unit_word"]
    season = season_row if season_row is not None else session.get("season")
    if isinstance(season, dict) and session.get("season_rows"):
        title = str(season.get("title") or "").strip()
        if title:
            return f"{base} · {title}"
    return base


def progress_epoch(entry_id: int, conn: Any | None = None) -> int:
    """Per-entry epoch bumped when an automatic progress update is undone.

    Mobile clients attach the epoch they last saw to queued observations.  A
    completion captured before an undo is then discarded instead of silently
    reapplying the undone progress when the phone reconnects.
    """

    if conn is None:
        with read_session() as own_conn:
            return progress_epoch(entry_id, own_conn)
    row = conn.execute(
        "SELECT epoch FROM tracking_progress_epochs WHERE entry_id = ?",
        (int(entry_id),),
    ).fetchone()
    return int(row["epoch"] or 0) if row else 0


def _bump_progress_epoch(entry_id: int) -> int:
    with db_session() as conn:
        conn.execute(
            "INSERT INTO tracking_progress_epochs (entry_id, epoch) VALUES (?, 1) "
            "ON CONFLICT(entry_id) DO UPDATE SET epoch = epoch + 1",
            (int(entry_id),),
        )
        row = conn.execute(
            "SELECT epoch FROM tracking_progress_epochs WHERE entry_id = ?",
            (int(entry_id),),
        ).fetchone()
    return int(row["epoch"] or 0) if row else 0


def _apply_progress(
    session: dict[str, Any],
    unit_number: int,
    unit_label: str,
    *,
    reason: str,
) -> dict[str, Any] | None:
    """Forward-only progress update for the currently tracked entry."""

    if session.get("suppress_progress"):
        return None
    if unit_number is None or int(unit_number) <= 0:
        return None
    try:
        entry = entries.get_entry(session["entry_id"])
    except NotFoundError:
        session["phase"] = "error"
        session["phase_text"] = "The linked title was removed from your list."
        return None
    old_progress = int(entry.get("progress") or 0)
    total = entry.get("total_units")
    value = int(unit_number)
    target = max(old_progress, value)
    if isinstance(total, int) and total > 0:
        target = min(target, total)
    was_completed = bool(entry.get("user_completed"))
    now_completed = was_completed or (
        isinstance(total, int) and total > 0 and target >= total
    )
    if target <= old_progress and now_completed == was_completed:
        session["progress"] = old_progress
        session["total_units"] = total
        session["entry_status"] = entry.get("status")
        return None
    payload: dict[str, Any] = {"progress": target}
    if now_completed and not was_completed:
        payload["user_completed"] = True
    updated = entries.update_entry(session["entry_id"], payload)
    info = _source_info(session["source"])
    detail = (
        f"Watched {unit_label} ({reason})"
        if session["media_type"] == "ANIME"
        else f"Read {unit_label} ({reason})"
    )
    if bool(updated.get("user_completed")) and not was_completed:
        detail += " — marked completed"
    event_id = _log_event(
        entry_id=session["entry_id"],
        source=session["source"],
        action="progress",
        unit_number=value,
        unit_label=unit_label,
        previous_progress=old_progress,
        new_progress=int(updated.get("progress") or target),
        detail=detail,
    )
    _announce_progress_in_session(session, updated)
    session["unit_event"] = {"id": event_id, "entry_id": session["entry_id"], "detail": detail, "new_progress": target}
    logger.info(
        "Tracking progress: entry=%s %s -> %s (%s %s)", session["entry_id"], old_progress,
        updated.get("progress"), info["unit_one"], unit_label,
    )
    return updated


def undo_event(event_id: int) -> dict[str, Any]:
    """Undo the latest automatic progress update for an entry."""

    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM tracking_events WHERE id = ?", (int(event_id),)
        ).fetchone()
        if not row:
            raise NotFoundError("That tracking activity was not found.")
        if row["undone"]:
            raise ValidationError("That update was already undone.")
        if row["action"] != "progress":
            raise ValidationError("Only automatic progress updates can be undone.")
        newer = conn.execute(
            "SELECT id FROM tracking_events WHERE entry_id = ? AND action = 'progress' "
            "AND undone = 0 AND id > ? ORDER BY id DESC LIMIT 1",
            (int(row["entry_id"]), int(row["id"])),
        ).fetchone()
        if newer:
            raise ValidationError("Undo the newer automatic update for this title first.")
    entry = entries.get_entry(int(row["entry_id"]))
    current = int(entry.get("progress") or 0)
    new_value = int(row["new_progress"] or 0)
    if current != new_value:
        raise ValidationError(
            "Progress changed after this automatic update, so it can no longer be undone automatically."
        )
    # Undo steps progress back by one unit.  A coalesced offline catch-up
    # (for example 3 -> 24) should undo to 23 instead of jumping back to the
    # start of the batch, so the jump is not lost in one click.
    previous = max(0, new_value - 1)
    with db_session() as conn:
        conn.execute(
            "UPDATE tracking_events SET undone = 1 WHERE id = ?", (int(row["id"]),)
        )
    _bump_progress_epoch(int(row["entry_id"]))
    updated = entries.update_entry(
        int(row["entry_id"]), {"progress": previous, "user_completed": False}
    )
    with _LOCK:
        if _SESSION is not None and int(_SESSION.get("entry_id") or 0) == int(row["entry_id"]):
            _SESSION["progress"] = int(updated.get("progress") or 0)
            _SESSION["revision"] = int(_SESSION.get("revision") or 0) + 1
    return status_payload()


# ---------------------------------------------------------------------------
# Snapshot processing
# ---------------------------------------------------------------------------


def _detect_source(url: str) -> str | None:
    try:
        parsed = urlparse(str(url or ""))
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if host in ("weebcentral.com", "www.weebcentral.com"):
        return MANGA_SOURCE
    if host.startswith("animepahe.") or host == "www.animepahe.pw":
        return ANIME_SOURCE
    return None


def _snapshot_is_visible(top: dict[str, Any]) -> bool:
    value = top.get("visibility")
    return value != "hidden"


def _unit_number_from(*values: Any) -> int | None:
    for value in values:
        if isinstance(value, (int, float)) and math.isfinite(float(value)):
            number = int(float(value))
            if number >= 0:
                return number
        text = str(value or "")
        if text:
            match = _UNIT_NUMBER_RE.search(text)
            if match:
                try:
                    return int(float(match.group(1)))
                except ValueError:
                    continue
    return None


def _normalize_units(source: str, raw_units: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    units: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in raw_units or []:
        if not isinstance(raw, dict):
            continue
        url = str(raw.get("url") or "").strip()
        if not url or url in seen or not _allowed_navigation_url(source, url):
            continue
        if source == MANGA_SOURCE and not _WEEBCENTRAL_CHAPTER_RE.match(url):
            continue
        if source == ANIME_SOURCE and not _ANIMEPAHE_PLAY_RE.match(url):
            continue
        seen.add(url)
        number = _unit_number_from(raw.get("number"), raw.get("label"), raw.get("title"))
        label = str(raw.get("label") or "").strip()
        if not label:
            word = _source_info(source)["unit_word"]
            label = f"{word} {number}" if number is not None else "Next"
        units.append({"url": url, "number": number, "label": label})
    # Prefer numeric order; keep source order for unnumbered entries.
    if units and all(unit["number"] is not None for unit in units):
        units.sort(key=lambda unit: int(unit["number"]))
        deduped: list[dict[str, Any]] = []
        seen_numbers: set[int] = set()
        for unit in units:
            number = int(unit["number"])
            if number in seen_numbers:
                continue
            seen_numbers.add(number)
            deduped.append(unit)
        units = deduped
    return units


def _site_number_offset(
    source: str,
    units: list[dict[str, Any]],
    *,
    current: int = 0,
    season_offset: int = 0,
    season_episodes: int = 0,
    target: int = 0,
) -> int:
    """How much a site's episode numbers are shifted from season-local numbers.

    Some AnimePahe seasons continue numbering from the previous season (for
    example season 2 listed as Episodes 26-37).  Usually the first page starts
    above 1 and treating the first episode as local episode 1 works.  But when
    a page uses the entry's cumulative numbering and covers more than one
    season row (for example two single-episode specials listed as 88 and 89),
    the season row's cumulative offset is the correct shift instead of
    ``min(site) - 1``.
    """

    if source != ANIME_SOURCE:
        return 0
    numbers: list[int] = []
    for unit in units or []:
        value = unit.get("number")
        if isinstance(value, (int, float)) and math.isfinite(float(value)) and int(value) >= 0:
            numbers.append(int(value))
    if not numbers:
        return max(0, int(current or 0))
    minimum = min(numbers)
    maximum = max(numbers)
    season_offset = max(0, int(season_offset or 0))
    if season_offset > 0 and minimum > 1:
        # Cumulative alignment: the site's numbering spans the entry's absolute
        # episode range.  Check that the row's absolute target is really listed
        # (or at least that the page's range reaches into the row's range).
        global_target = season_offset + max(1, int(target or 1))
        row_end = season_offset + max(1, int(season_episodes or 0)) if season_episodes else maximum
        if minimum >= season_offset and minimum <= row_end and (
            global_target in numbers
            or (minimum <= global_target <= maximum)
            or (season_episodes and maximum >= season_offset + 1 and minimum <= row_end)
        ):
            return season_offset
    return minimum - 1 if minimum > 1 else 0


def _pick_target_unit(
    units: list[dict[str, Any]], target: int, offset: int = 0
) -> dict[str, Any] | None:
    if not units:
        return None
    by_number = {int(unit["number"]): unit for unit in units if unit["number"] is not None}
    wanted = int(target) + max(0, int(offset or 0))
    if wanted in by_number:
        return by_number[wanted]
    if target in by_number:
        return by_number[target]
    if target <= 1:
        ordered = [unit for unit in units if unit["number"] is not None]
        if ordered:
            return min(ordered, key=lambda unit: int(unit["number"]))
        return units[0]
    return None


def _pick_unit_by_number(units: list[dict[str, Any]], wanted: int) -> dict[str, Any] | None:
    for unit in units or []:
        if unit.get("number") is not None and int(unit["number"]) == int(wanted):
            return unit
    return None


def _is_challenge(top: dict[str, Any]) -> bool:
    facts = top.get("facts") or {}
    if facts.get("challenge"):
        return True
    title = str(top.get("title") or "").lower()
    text = str(top.get("text") or "").lower()[:1200]
    if title in ("just a moment...", "just a moment", "attention required! | cloudflare"):
        return True
    return "performing security verification" in text or "verify you are human" in text or "checking your browser" in text


def _handle_action(session: dict[str, Any], action: str, value: Any) -> None:
    action = str(action or "")
    if not action:
        return
    if action == "dismiss":
        _set_overlay(session, None)
        return
    if action in {"browse_site", "close_overlay"}:
        if action == "browse_site":
            session["search_dismissed_signature"] = session.get("search_signature") or session.get("dismissed_id")
            if session.get("link") is None:
                session["phase"] = "searching"
                session["phase_text"] = "Pick the right series on the site page."
        _set_overlay(session, None)
        return
    if action == "confirm_candidate":
        link = session.get("link")
        if isinstance(link, dict) and link.get("pending"):
            _persist_pending_link(session)
            return
        candidates = session.get("candidates") or []
        try:
            candidate = candidates[int(value or 0)]
        except (IndexError, ValueError):
            return
        _link_from_candidate(session, candidate)
        return
    if action == "choose_candidate":
        candidates = session.get("candidates") or []
        try:
            candidate = candidates[int(value or 0)]
        except (IndexError, ValueError):
            return
        _link_from_candidate(session, candidate)
        return
    if action == "reject_candidate":
        _reject_pending_candidate(session)
        return
    if action == "link_current_series":
        page_series = session.get("page_series")
        if page_series:
            _link_series(session, page_series["url"], page_series.get("title"), navigate_series=True)
        return
    if action == "relink_current":
        page_series = session.get("page_series")
        if page_series:
            _link_series(session, page_series["url"], page_series.get("title"), navigate_series=True)
        return
    if action == "next_unit":
        _go_to_next_unit(session, value)
        return
    if action == "next_season":
        _start_next_season(session)
        return


def _start_next_season(session: dict[str, Any]) -> None:
    rows = session.get("season_rows") or []
    target = int(session.get("progress") or 0) + 1
    row = _season_row_for_target(rows, target)
    if row is None:
        return
    session["global_target"] = target
    session["focus_season"] = row
    session["focus_aliases"] = list(row.get("aliases") or [_normalize_title(row["title"])])
    session["focus_title"] = row["title"]
    session["focus_year"] = row.get("year")
    session["focus_units"] = int(row["episodes"])
    session["focus_format"] = row.get("format")
    session["search_query"] = row["title"]
    session["target_unit"] = max(1, min(int(row["episodes"]), target - int(row["offset"])))
    session["season"] = row
    session["season_offset"] = int(row["offset"])
    session["site_number_offset"] = 0
    remembered = get_season_link(session["entry_id"], session["source"], int(row["index"]))
    session["link"] = remembered
    session["pending_candidate"] = None
    session["rejected_candidates"] = []
    session["search_rejected"] = False
    session["page_series"] = None
    session["page_unit"] = None
    session["units"] = []
    session["unit_resolved_for"] = None
    session["current_unit"] = None
    session["candidates"] = []
    session["search_signature"] = None
    session["search_dismissed_signature"] = None
    session["links_prompted"] = None
    session["revision"] = int(session.get("revision") or 0) + 1
    if remembered is not None:
        _bind_season_to_link(session, remembered)
        session["phase"] = "resolving"
        session["phase_text"] = (
            f"Opening remembered {row['title']} page on {_source_info(session['source'])['label']}…"
        )
        _set_overlay(session, None)
        _queue_navigate(session, _series_navigate_url(session, remembered))
        return
    session["phase"] = "searching"
    session["phase_text"] = f"Searching {_source_info(session['source'])['label']} for “{row['title']}”…"
    _set_overlay(session, None)
    _queue_navigate(session, _search_url(session))


def _link_from_candidate(session: dict[str, Any], candidate: dict[str, Any]) -> None:
    _link_series(
        session,
        candidate["series_url"],
        candidate.get("title"),
        navigate_series=True,
    )


def _link_series(
    session: dict[str, Any],
    series_url: str,
    series_title: str | None,
    *,
    navigate_series: bool,
) -> None:
    try:
        season_index, season_title = _session_link_scope(session)
        link = upsert_link(
            session["entry_id"],
            session["source"],
            series_url,
            series_title,
            season_index=season_index,
            season_title=season_title,
        )
    except Exception as exc:
        _set_overlay(
            session,
            {
                "id": f"link-error:{uuid.uuid4().hex[:8]}",
                "tone": "warn",
                "title": "Could not link that series",
                "body": str(getattr(exc, "message", exc)),
                "actions": [{"id": "dismiss", "label": "OK", "primary": True}],
            },
        )
        return
    session["link"] = link
    session["pending_candidate"] = None
    session["rejected_candidates"] = []
    session["search_rejected"] = False
    session["site_number_offset"] = 0
    session["unit_resolved_for"] = None
    session["units"] = []
    session["page_series"] = None
    session["search_signature"] = None
    session["search_dismissed_signature"] = None
    _bind_season_to_link(session, link)
    session["revision"] = int(session.get("revision") or 0) + 1
    session["phase"] = "resolving"
    if session.get("caught_up"):
        session["phase_text"] = f"Linked to {link.get('series_title') or link['series_url']}. Opening the series page…"
        _show_toast(
            session,
            f"Linked to “{link.get('series_title') or session['entry_title']}”",
            f"Saved for “{session['entry_title']}”. Opening the series page to browse or rewatch.",
            2600,
        )
    else:
        session["phase_text"] = f"Linked to {link.get('series_title') or link['series_url']}. Finding your next unit…"
        _show_toast(
            session,
            f"Linked to “{link.get('series_title') or session['entry_title']}”",
            f"Saved for “{session['entry_title']}”. Resuming your next {_source_info(session['source'])['unit_one']}.",
            2600,
        )
    if navigate_series:
        _queue_navigate(session, _series_navigate_url(session, link))


def _persist_pending_link(session: dict[str, Any], *, quiet: bool = False) -> None:
    """Save a provisionally-opened candidate once the user confirms it."""

    link = session.get("link")
    if not isinstance(link, dict) or not link.get("pending"):
        return
    try:
        season_index, season_title = _session_link_scope(session)
        saved = upsert_link(
            session["entry_id"],
            session["source"],
            link["series_url"],
            link.get("series_title"),
            season_index=season_index,
            season_title=season_title,
        )
    except Exception as exc:
        _set_overlay(
            session,
            {
                "id": f"link-error:{uuid.uuid4().hex[:8]}",
                "tone": "warn",
                "title": "Could not link that series",
                "body": str(getattr(exc, "message", exc)),
                "actions": [{"id": "dismiss", "label": "OK", "primary": True}],
            },
        )
        return
    session["link"] = saved
    session["rejected_candidates"] = []
    session["search_rejected"] = False
    session["revision"] = int(session.get("revision") or 0) + 1
    _bind_season_to_link(session, saved)
    if quiet:
        return
    key = saved["series_key"]
    if session.get("caught_up"):
        session["phase"] = "linked"
        session["phase_text"] = "All caught up — browse episodes or rewatch."
        session["caught_up_prompted"] = key
        _set_overlay(session, _caught_up_overlay(session, str(saved.get("series_title") or "")))
        return
    info = _source_info(session["source"])
    current = session.get("current_unit")
    if isinstance(current, dict) and current.get("label"):
        detail = f"Saved for “{session['entry_title']}”. Now tracking {current['label']}."
    else:
        target = int(session.get("target_unit") or 1)
        detail = f"Saved for “{session['entry_title']}”. Looking for {info['unit_word']} {target}."
    _show_toast(
        session,
        f"Linked to “{saved.get('series_title') or session['entry_title']}”",
        detail,
        2600,
    )


def _reject_pending_candidate(session: dict[str, Any]) -> None:
    """The auto-opened candidate was wrong: go back and let the user choose."""

    link = session.get("link")
    if not isinstance(link, dict) or not link.get("pending"):
        return
    rejected = session.setdefault("rejected_candidates", [])
    if link.get("series_url") and link["series_url"] not in rejected:
        rejected.append(link["series_url"])
    info = _source_info(session["source"])
    session["link"] = None
    session["pending_candidate"] = None
    session["search_rejected"] = True
    session["candidates"] = []
    session["search_signature"] = None
    session["search_dismissed_signature"] = None
    session["links_prompted"] = None
    session["units"] = []
    session["unit_resolved_for"] = None
    session["page_series"] = None
    session["page_unit"] = None
    session["current_unit"] = None
    focus_season = session.get("focus_season")
    session["season"] = focus_season if isinstance(focus_season, dict) else None
    session["season_offset"] = int(focus_season.get("offset") or 0) if isinstance(focus_season, dict) else 0
    session["site_number_offset"] = 0
    session["phase"] = "searching"
    session["phase_text"] = (
        f"Searching {info['label']} for “{session.get('focus_title') or session['entry_title']}”…"
    )
    session["revision"] = int(session.get("revision") or 0) + 1
    _set_overlay(session, None)
    _queue_navigate(session, _search_url(session))


def _go_to_next_unit(session: dict[str, Any], value: Any) -> None:
    units = session.get("units") or []
    current = session.get("current_unit") or {}
    try:
        wanted = int(value)
    except (TypeError, ValueError):
        wanted = int(current.get("number") or 0) + 1
    unit = _pick_unit_by_number(units, wanted)
    if unit is None:
        unit = _pick_target_unit(units, wanted, 0)
    if unit:
        if session.get("source") == ANIME_SOURCE:
            local, _global, row = _map_site_unit(session, unit.get("number"))
            label = _unit_label(session, local or wanted, None, season_row=row)
        else:
            local = wanted
            label = _unit_label(session, local, None)
        session["target_unit"] = max(1, local)
        session["unit_resolved_for"] = None
        session["phase"] = "resolving"
        session["phase_text"] = f"Opening {label}" + "\u2026"
        _set_overlay(session, None)
        _queue_navigate(session, unit["url"])


def _process_unlinked(session: dict[str, Any], href: str, facts: dict[str, Any], top: dict[str, Any]) -> None:
    source = session["source"]
    info = _source_info(source)

    # A page the user reached by browsing the site (series or unit page).
    series_fact = facts.get("series") if isinstance(facts.get("series"), dict) else None
    page_unit = facts.get("pageUnit") if isinstance(facts.get("pageUnit"), dict) else None
    page_series: dict[str, Any] | None = None
    if series_fact and series_fact.get("key") and series_fact.get("url"):
        parsed = _canonical_series_url(source, series_fact["url"])
        if parsed:
            page_series = {
                "url": parsed[1],
                "key": parsed[0],
                "title": _clean_site_title(
                    series_fact.get("title") or (page_unit or {}).get("seriesTitle") or "",
                    source,
                ),
            }
    elif page_unit and page_unit.get("seriesUrl"):
        parsed = _canonical_series_url(source, page_unit["seriesUrl"])
        if parsed:
            page_series = {
                "url": parsed[1],
                "key": parsed[0],
                "title": _clean_site_title(page_unit.get("seriesTitle") or "", source),
            }
    if page_series:
        pending = session.get("pending_candidate")
        if pending and (
            pending.get("series_key") == page_series["key"]
            or pending.get("series_url") == page_series["url"]
        ):
            # The confident match was opened first; ask for confirmation on the
            # opened series page instead of before navigating to it.
            provisional = {
                "id": None,
                "entry_id": session["entry_id"],
                "source": source,
                "series_key": page_series["key"],
                "series_url": page_series["url"],
                "series_title": page_series["title"] or pending.get("title") or "",
                "pending": True,
            }
            session["pending_candidate"] = None
            session["page_series"] = page_series
            session["page_unit"] = None
            session["units"] = []
            session["unit_resolved_for"] = None
            session["site_number_offset"] = 0
            session["link"] = provisional
            _bind_season_to_link(session, provisional)
            session["revision"] = int(session.get("revision") or 0) + 1
            session["phase"] = "resolving"
            session["phase_text"] = (
                f"Opening “{provisional['series_title'] or page_series['title']}” on {info['label']}…"
            )
            return
        if pending:
            session["pending_candidate"] = None
        session["page_series"] = page_series
        if session.get("search_rejected") and page_series["url"] in (session.get("rejected_candidates") or []):
            # The browser is still on the rejected candidate for a moment while
            # navigating back to search; don't flash a "link this series?" prompt.
            _set_overlay(session, None)
            session["phase"] = "searching"
            session["phase_text"] = f"Searching {info['label']} for “{session.get('focus_title') or session['entry_title']}”…"
            return
        overlay_id = f"link-page:{page_series['url']}"
        if session.get("links_prompted") != overlay_id and (session.get("overlay") or {}).get("id") != overlay_id:
            title = page_series["title"] or "this series"
            _set_overlay(
                session,
                {
                    "id": overlay_id,
                    "tone": "brand",
                    "title": f"Link “{title}” to your list?",
                    "body": (
                        f"This will be remembered as the {info['label']} page for “{session['entry_title']}”. "
                        f"Next time, Watch/Read opens your next {info['unit_one']} directly."
                    ),
                    "actions": [
                        {"id": "link_current_series", "label": f"Link & start {info['unit_one']}", "primary": True},
                        {"id": "dismiss", "label": "Not now", "primary": False},
                    ],
                },
            )
            session["links_prompted"] = overlay_id
        session["phase"] = "confirming"
        session["phase_text"] = "Confirm this series to link it."
        return

    # Search results from the site adapter.
    if facts.get("searchDone"):
        raw_candidates = facts.get("searchCandidates") if isinstance(facts.get("searchCandidates"), list) else []
        signature = f"{href}|{len(raw_candidates)}|" + "|".join(
            str(item.get("url") or "") for item in raw_candidates[:12] if isinstance(item, dict)
        )
        if signature != session.get("search_signature"):
            session["search_signature"] = signature
            ranked_all = _rank_candidates(session, raw_candidates)
            rejected = set(session.get("rejected_candidates") or [])
            ranked = [candidate for candidate in ranked_all if candidate["url"] not in rejected]
            session["candidates"] = ranked
            session["search_dismissed_signature"] = None
            if session.get("links_prompted") not in (None, f"link-page:{session.get('page_series', {}).get('url') if session.get('page_series') else ''}"):
                session["links_prompted"] = None
            if ranked:
                if (
                    _is_confident(ranked)
                    and not session.get("search_rejected")
                    and session.get("pending_candidate") is None
                ):
                    candidate = ranked[0]
                    session["pending_candidate"] = candidate
                    session["phase"] = "resolving"
                    session["phase_text"] = f"Opening “{candidate['title']}” on {info['label']}…"
                    _set_overlay(session, None)
                    _queue_navigate(session, _candidate_navigate_url(session, candidate))
                    return
                overlay = _candidate_overlay(session, ranked, force_choice=bool(session.get("search_rejected")))
                _set_overlay(session, overlay)
                session["phase"] = "confirming"
                session["phase_text"] = "Pick the right series from the matches."
            else:
                error = bool(facts.get("searchError"))
                query_label = str(session.get("focus_title") or session.get("entry_title") or "")
                title_text = "No matches found automatically" if not error else "Search needs one more step"
                body_text = (
                    f"Couldn't find “{query_label}” through the {info['label']} search. "
                    f"Use the search box in this window (it is filled in for you) and open the right series page. "
                    "Anime Tracker will ask before linking it."
                )
                if session.get("search_rejected") and not error:
                    title_text = "That wasn't the right one"
                    body_text = (
                        f"We couldn't find another match for “{query_label}”. "
                        f"Use the search box in this window (it is filled in for you) and open the right series page. "
                        "Anime Tracker will ask before linking it."
                    )
                _set_overlay(
                    session,
                    {
                        "id": f"no-results:{signature}",
                        "tone": "warn",
                        "title": title_text,
                        "body": body_text,
                        "actions": [{"id": "dismiss", "label": "Got it", "primary": True}],
                    },
                )
                session["phase"] = "searching"
                session["phase_text"] = "Search manually on the site and open the right series."
        return

    # Still waiting for the adapter (page loading, challenge passed, fetch in flight).
    session["phase"] = "searching"
    session["phase_text"] = (
        f"Searching {info['label']} for “{session.get('focus_title') or session['entry_title']}”…"
    )


def _process_linked(
    session: dict[str, Any],
    href: str,
    facts: dict[str, Any],
    top: dict[str, Any],
    snapshots: list[dict[str, Any]],
) -> None:
    source = session["source"]
    info = _source_info(source)
    link = session["link"]
    link_key = link["series_key"]
    pending = bool(link.get("pending"))
    series_fact = facts.get("series") if isinstance(facts.get("series"), dict) else None
    page_unit = facts.get("pageUnit") if isinstance(facts.get("pageUnit"), dict) else None

    if series_fact and series_fact.get("key"):
        parsed = _canonical_series_url(source, series_fact.get("url") or href)
        fact_key = parsed[0] if parsed else str(series_fact.get("key"))
        fact_url = parsed[1] if parsed else link["series_url"]
        if fact_key != link_key:
            if pending:
                session["link"] = None
                session["page_series"] = None
                session["units"] = []
                session["unit_resolved_for"] = None
                session["site_number_offset"] = 0
                _process_unlinked(session, href, facts, top)
                return
            page_series = {"url": fact_url, "key": fact_key, "title": _clean_site_title(series_fact.get("title") or "", source)}
            session["page_series"] = page_series
            _set_overlay(
                session,
                {
                    "id": f"different-series:{fact_key}:{link_key}",
                    "tone": "warn",
                    "title": "This is a different series",
                    "body": (
                        f"“{session['entry_title']}” is linked to {link.get('series_title') or link['series_url']}. "
                        "Link this page instead, or go back to the linked series."
                    ),
                    "actions": [
                        {"id": "relink_current", "label": "Link this series instead", "primary": False},
                        {"id": "dismiss", "label": "Keep current link", "primary": True},
                    ],
                },
            )
            session["phase"] = "linked"
            session["phase_text"] = "Opened a different series than the linked one."
            return

        session["phase"] = "resolving"
        if facts.get("unitsBusy"):
            session["phase_text"] = f"Loading the {info['unit_many']} list…"
            return
        units = _normalize_units(source, facts.get("units") if isinstance(facts.get("units"), list) else [])
        session["units"] = units
        session["page_unit"] = None
        active_season = session.get("season") or session.get("focus_season")
        session["site_number_offset"] = _site_number_offset(
            source,
            units,
            current=int(session.get("site_number_offset") or 0),
            season_offset=int(session.get("season_offset") or 0),
            season_episodes=(
                int(active_season.get("episodes") or 0) if isinstance(active_season, dict) else 0
            ),
            target=int(session.get("target_unit") or 1),
        )
        series_title = _clean_site_title(series_fact.get("title") or link.get("series_title") or "", source)
        if not units:
            if pending:
                session["phase"] = "confirming"
                session["phase_text"] = f"Opened “{series_title or session['entry_title']}” — confirm if it's right."
                _set_overlay(
                    session,
                    _pending_link_overlay(
                        session,
                        link,
                        note=(
                            f"Couldn't list {info['unit_many']} automatically — pick the {info['unit_one']} "
                            "on the page if it's right."
                        ),
                    ),
                )
                return
            _set_overlay(
                session,
                {
                    "id": f"no-units:{link_key}",
                    "tone": "warn",
                    "title": f"No {info['unit_many']} found on this series page",
                    "body": "The site layout may have changed. Open the series page or pick an episode/chapter manually.",
                    "actions": [{"id": "dismiss", "label": "OK", "primary": True}],
                },
            )
            session["phase"] = "linked"
            session["phase_text"] = f"Opened the series page for “{session['entry_title']}”."
            return
        if session.get("caught_up"):
            if pending:
                session["phase"] = "confirming"
                session["phase_text"] = f"Opened “{series_title or session['entry_title']}” — confirm if it's right."
                _set_overlay(session, _pending_link_overlay(session, link, started=False))
                return
            if session.get("caught_up_prompted") != link_key:
                session["caught_up_prompted"] = link_key
                _set_overlay(session, _caught_up_overlay(session, series_title))
            session["phase"] = "linked"
            session["phase_text"] = "All caught up — browse episodes or rewatch."
            return
        target = int(session.get("target_unit") or 1)
        offset = int(session.get("site_number_offset") or 0) if source == ANIME_SOURCE else 0
        unit = _pick_target_unit(units, target, offset)
        if not unit:
            if pending:
                session["phase"] = "confirming"
                session["phase_text"] = f"Opened “{series_title or session['entry_title']}” — confirm if it's right."
                _set_overlay(
                    session,
                    _pending_link_overlay(
                        session,
                        link,
                        note=(
                            f"Couldn't find {info['unit_word']} {target} automatically — pick it on the page."
                        ),
                    ),
                )
                return
            season = session.get("season")
            season_note = f" ({season['title']})" if isinstance(season, dict) else ""
            _set_overlay(
                session,
                {
                    "id": f"unit-missing:{link_key}:{target}:{len(units)}:{units[0]['url']}",
                    "tone": "warn",
                    "title": f"Couldn't find {info['unit_word']} {target} automatically{season_note}",
                    "body": (
                        f"Opened the series page for “{session['entry_title']}”. Pick the {info['unit_one']} "
                        "there; tracking still updates from the page you open."
                    ),
                    "actions": [{"id": "dismiss", "label": "OK", "primary": True}],
                },
            )
            session["phase"] = "linked"
            session["phase_text"] = f"Opened the series page — pick your next {info['unit_one']}."
            return
        resolved_signature = f"{link_key}:{target}:{offset}:{len(units)}:{unit['url']}"
        if session.get("unit_resolved_for") != resolved_signature:
            session["unit_resolved_for"] = resolved_signature
            if not pending:
                session["phase_text"] = f"Opening {_unit_label(session, target, None)}…"
                _set_overlay(session, None)
            _queue_navigate(session, unit["url"])
        if pending:
            session["phase"] = "confirming"
            session["phase_text"] = f"Opened “{series_title or session['entry_title']}” — confirm if it's right."
            _set_overlay(session, _pending_link_overlay(session, link, started=True))
        return

    if page_unit:
        unit_series_url = page_unit.get("seriesUrl") or ""
        parsed = _canonical_series_url(source, unit_series_url) if unit_series_url else None
        unit_key = parsed[0] if parsed else str(page_unit.get("seriesKey") or "")
        if not unit_key:
            # Fall back to the URL pattern for the page itself.
            if source == MANGA_SOURCE:
                match = _WEEBCENTRAL_CHAPTER_RE.match(href)
                unit_key = link_key if match and not unit_series_url else ""
            elif source == ANIME_SOURCE:
                match = _ANIMEPAHE_PLAY_RE.match(href)
                unit_key = match.group(1) if match else ""
        if unit_key and unit_key != link_key:
            if pending:
                session["link"] = None
                session["page_series"] = None
                session["units"] = []
                session["unit_resolved_for"] = None
                session["site_number_offset"] = 0
                _process_unlinked(session, href, facts, top)
                return
            session["phase"] = "linked"
            session["phase_text"] = "This page belongs to a different series — not updating your list."
            _set_overlay(
                session,
                {
                    "id": f"other-unit:{unit_key}:{link_key}",
                    "tone": "warn",
                    "title": "Not tracking this page",
                    "body": f"It belongs to a different series than the one linked to “{session['entry_title']}”.",
                    "actions": [{"id": "dismiss", "label": "OK", "primary": True}],
                },
            )
            return
        _process_unit_page(session, href, page_unit, top, snapshots)
        return

    # Home/search page while a link exists: wait quietly.
    if pending:
        return
    session["phase"] = "linked"
    session["phase_text"] = f"Linked to “{link.get('series_title') or link['series_url']}”. Waiting for a {info['unit_one']} page."
    if (session.get("overlay") or {}).get("tone") not in ("success",):
        _set_overlay(session, None)


def _process_unit_page(
    session: dict[str, Any],
    href: str,
    page_unit: dict[str, Any],
    top: dict[str, Any],
    snapshots: list[dict[str, Any]],
) -> None:
    source = session["source"]
    info = _source_info(source)
    number = _unit_number_from(page_unit.get("number"), page_unit.get("label"), page_unit.get("title"))
    if number is None or number <= 0:
        session["phase"] = "linked"
        session["phase_text"] = f"On a {info['unit_one']} page, but the {info['unit_one']} number wasn't detected."
        return
    site_number = number
    local_number, global_number, label_row = _map_site_unit(session, site_number)
    if local_number <= 0:
        local_number = site_number
        global_number = local_number + int(session.get("season_offset") or 0)
    fallback_label = page_unit.get("label") if local_number == site_number else None
    label = _unit_label(session, local_number, fallback_label, season_row=label_row)
    now = time.monotonic()
    current = session.get("current_unit")
    visible = _snapshot_is_visible(top)

    if not current or current.get("url") != href or int(current.get("number") or 0) != site_number:
        # Leaving an episode via the site's next-episode button (or Next action)
        # confirms the previous episode, but skipping far ahead does not.
        if (
            current is not None
            and session["media_type"] == "ANIME"
            and int(current.get("number") or 0) == site_number - 1
            and not current.get("completed")
        ):
            if not session.get("suppress_progress"):
                _apply_progress(
                    session,
                    int(current.get("global_number") or current["number"]),
                    current["label"],
                    reason="moved to next episode",
                )
                current["completed"] = True
                if isinstance(session.get("link"), dict) and session["link"].get("pending"):
                    _persist_pending_link(session, quiet=True)
        session["current_unit"] = {
            "number": site_number,
            "global_number": global_number,
            "label": label,
            "url": href,
            "first_seen": now,
            "completed": False,
            "visibility_seen": visible,
        }
    current = session["current_unit"]
    if visible:
        current["visibility_seen"] = True
    session["page_unit"] = page_unit
    reader = top.get("reader") if isinstance(top.get("reader"), dict) else None
    reader_available = bool(reader and reader.get("available"))
    reader_ready = bool(reader_available and reader.get("ready"))
    reader_mode = str(reader.get("mode") or "") if reader else ""
    session["phase"] = "watching" if session["media_type"] == "ANIME" else "reading"
    if session["media_type"] == "ANIME":
        session["phase_text"] = f"Watching {label} — auto-saves when you finish or press next."
    elif reader_available and not reader_ready:
        session["phase_text"] = f"Reading {label} — loading pages."
    elif reader_available and reader_mode == "paged":
        session["phase_text"] = f"Reading {label} — saves when you reach the final page."
    elif reader_available:
        session["phase_text"] = f"Reading {label} — saves when you reach the end."
    else:
        session["phase_text"] = f"Reading {label} — saves shortly after it opens."

    if session["media_type"] == "MANGA":
        dwell_done = now - float(current.get("first_seen") or now) >= MANGA_LOOSE_DWELL_SECONDS
        if reader_available:
            # Scroll-to-end detection: only mark the chapter read once the
            # reader reports the end of the chapter (with loaded pages).  A
            # chapter that fits on one screen still needs a short dwell so
            # opening it doesn't count instantly.
            at_end = bool(reader.get("ready") and reader.get("atEnd"))
            scrolled = bool(reader.get("scrolled"))
            dwelled = bool(reader.get("dwelled"))
            if "dwelled" in reader:
                # Current extension reports at-end dwell explicitly.  Do not
                # fall back to a loose time-since-open dwell here: a short
                # chapter must stay at the end before it counts as read.
                can_mark = at_end and (scrolled or dwelled)
            else:
                # Compatibility with older extension builds that only
                # reported scroll position.
                can_mark = at_end and (scrolled or dwell_done)
            reason = "finished chapter"
        else:
            # Unknown reader layout: fall back to the old loose-mode dwell.
            can_mark = dwell_done
            reason = "opened"
        if (
            not current.get("completed")
            and current.get("visibility_seen")
            and visible
            and can_mark
            and not session.get("suppress_progress")
        ):
            _apply_progress(session, global_number, label, reason=reason)
            current["completed"] = True
            if isinstance(session.get("link"), dict) and session["link"].get("pending"):
                _persist_pending_link(session, quiet=True)
            next_unit = _pick_target_unit(session.get("units") or [], site_number + 1, 0)
            if next_unit is not None:
                _set_overlay(
                    session,
                    {
                        "id": f"next:{session['entry_id']}:{site_number}:{next_unit['url']}",
                        "tone": "success",
                        "title": f"{label} marked as read",
                        "body": f"“{session['entry_title']}” is now at {session.get('progress')}/{session.get('total_units') or '?'}. Continue when you're ready.",
                        "actions": [
                            {
                                "id": "next_unit",
                                "value": int(next_unit["number"]) if next_unit.get("number") is not None else number + 1,
                                "label": f"Read next: {next_unit['label']}",
                                "primary": True,
                            },
                            {"id": "dismiss", "label": "Stay here", "primary": False},
                        ],
                    },
                )
            else:
                _show_toast(session, f"{label} marked as read", f"“{session['entry_title']}” is now at {session.get('progress')}.")
        return

    # Anime: look at the video state reported from every accessible frame.
    if current.get("completed"):
        return
    videos: list[dict[str, Any]] = []
    for snapshot in snapshots:
        for video in snapshot.get("videos") or []:
            if isinstance(video, dict):
                videos.append(video)
    if not videos:
        return
    completed = False
    reason = ""
    for video in videos:
        try:
            duration = float(video.get("duration") or 0)
            position = float(video.get("currentTime") or 0)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(duration) or duration <= 0:
            continue
        ended = bool(video.get("ended"))
        if ended or position >= max(0.0, duration * PROGRESS_THRESHOLD):
            if ended or position >= 5.0:
                completed = True
                reason = "finished" if ended else f"{int(round((position / duration) * 100))}% watched"
                break
    if completed and not session.get("suppress_progress"):
        _apply_progress(session, global_number, label, reason=reason)
        current["completed"] = True
        if isinstance(session.get("link"), dict) and session["link"].get("pending"):
            _persist_pending_link(session, quiet=True)
        offset = int(session.get("site_number_offset") or 0) if source == ANIME_SOURCE else 0
        next_local = local_number + 1
        next_unit = _pick_target_unit(session.get("units") or [], next_local, offset)
        next_season = (
            _next_season_row(session)
            if next_unit is None and not session.get("caught_up")
            else None
        )
        if next_unit is not None:
            if source == ANIME_SOURCE:
                next_map_local, _next_global, next_row = _map_site_unit(
                    session, next_unit.get("number")
                )
                next_label = _unit_label(
                    session, next_map_local or next_local, None, season_row=next_row
                )
            else:
                next_label = str(next_unit.get("label") or "")
            _set_overlay(
                session,
                {
                    "id": f"next:{session['entry_id']}:{site_number}:{next_unit['url']}",
                    "tone": "success",
                    "title": f"{label} watched",
                    "body": f"Saved “{session['entry_title']}” at {session.get('progress')}/{session.get('total_units') or '?'}. Continue when you're ready.",
                    "actions": [
                        {"id": "next_unit", "value": int(next_unit["number"]) if next_unit.get("number") is not None else site_number + 1, "label": f"Watch next: {next_label}", "primary": True},
                        {"id": "dismiss", "label": "Stay here", "primary": False},
                    ],
                },
            )
        elif next_season is not None:
            _set_overlay(
                session,
                {
                    "id": f"next-season:{session['entry_id']}:{site_number}:{next_season['index']}",
                    "tone": "success",
                    "title": f"{label} watched",
                    "body": (
                        f"Saved “{session['entry_title']}” at {session.get('progress')}/{session.get('total_units') or '?'}. "
                        f"Next season: “{next_season['title']}”."
                    ),
                    "actions": [
                        {"id": "next_season", "label": f"Continue: {next_season['title']}", "primary": True},
                        {"id": "dismiss", "label": "Stay here", "primary": False},
                    ],
                },
            )
        else:
            _show_toast(session, f"{label} watched", f"Saved “{session['entry_title']}” at {session.get('progress')}.", 5000)


def _process_snapshot(session: dict[str, Any], top: dict[str, Any], snapshots: list[dict[str, Any]]) -> None:
    href = str(top.get("href") or "").strip()
    session["page"] = {"url": href, "title": top.get("title")}
    facts = top.get("facts") if isinstance(top.get("facts"), dict) else {}
    site = _detect_source(href)
    source = session["source"]
    info = _source_info(source)

    if _is_challenge(top):
        _set_overlay(
            session,
            {
                "id": "challenge",
                "tone": "warn",
                "title": "Finish the site check in this window",
                "body": (
                    "The site is verifying the browser. Complete the check normally — Anime Tracker "
                    "will pick up automatically once the page loads."
                ),
                "actions": [{"id": "dismiss", "label": "Hide", "primary": False}],
            },
        )
        session["phase"] = "challenge"
        session["phase_text"] = "Waiting for the site security check to finish in the managed window…"
        return

    if site != source:
        _set_overlay(session, None)
        session["phase"] = "waiting"
        session["phase_text"] = (
            f"Open a {info['label']} page in the managed window to keep tracking." if site is None else
            f"This session tracks {info['media_type'].lower()} on {info['label']}. Use the app to open your other title."
        )
        return

    if session.get("link") is None:
        _process_unlinked(session, href, facts, top)
        if session.get("link") is None:
            return
    _process_linked(session, href, facts, top, snapshots)


def browser_observe(session_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Endpoint used by the managed browser subprocess."""

    global _LAST_BROWSER_ERROR
    with _LOCK:
        session = _SESSION
        if session is None or session.get("id") != session_id:
            return {"ok": False, "stop": True, "message": "Tracking session ended."}
        if payload.get("fatal") or payload.get("error"):
            message = str(payload.get("fatal") or payload.get("error") or "Managed browser failed.")
            _LAST_BROWSER_ERROR = message
            globals()["_SESSION"] = None
            globals()["_PROCESS"] = None
            return {"ok": False, "stop": True, "message": message}
        session["last_seen_at"] = utc_now_iso()
        session["last_seen_monotonic"] = time.monotonic()
        session["blocked_count"] = max(
            int(session.get("blocked_count") or 0), int(payload.get("blockedCount") or 0)
        )
        action = payload.get("action")
        if isinstance(action, dict) and action.get("action"):
            _handle_action(session, action.get("action"), action.get("value"))
        snapshots = payload.get("snapshots") if isinstance(payload.get("snapshots"), list) else []
        snapshots = [item for item in snapshots if isinstance(item, dict)][:12]
        top = next((item for item in snapshots if item.get("top")), None)
        if top is not None:
            _process_snapshot(session, top, snapshots)
        navigate = session.get("pending_navigate")
        return {
            "ok": True,
            "session": _session_summary(session),
            "navigate": navigate,
            "overlay": session.get("overlay"),
        }


def browser_poll(session_id: str) -> dict[str, Any]:
    """Lightweight control check (used by tests and as a fallback)."""

    with _LOCK:
        session = _SESSION
        if session is None or session.get("id") != session_id:
            return {"ok": False, "stop": True}
        return {
            "ok": True,
            "session": _session_summary(session),
            "navigate": session.get("pending_navigate"),
            "overlay": session.get("overlay"),
        }


def reset_runtime_for_tests() -> None:
    """Clear in-memory session state without touching the database."""

    global _SESSION, _PROCESS, _LAST_BROWSER_ERROR
    with _LOCK:
        _SESSION = None
        _PROCESS = None
        _LAST_BROWSER_ERROR = None
