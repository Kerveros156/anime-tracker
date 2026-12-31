"""Free AniList GraphQL client with a local SQLite response cache.

No API key is required for AniList's public GraphQL endpoint. Every response is
cached in the local ``anilist_cache`` table (with a TTL) so repeated searches
are instant and outward API traffic stays small. If AniList is temporarily
unreachable, still-valid cached entries are returned silently and stale ones
are used as a fallback.
"""

from __future__ import annotations

import asyncio
import html
import json
import re
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from . import config, manga_releases
from .db import read_session, utc_now_iso
from .errors import AniListError, ValidationError

MEDIA_TTL_SECONDS = 6 * 60 * 60
SEARCH_TTL_SECONDS = 6 * 60 * 60
CANDIDATE_TTL_SECONDS = 6 * 60 * 60


def _media_cache_key(media_id: int) -> str:
    return f"media:v2:{int(media_id)}"

ANILIST_GENRES: list[str] = [
    "Action",
    "Adventure",
    "Comedy",
    "Drama",
    "Ecchi",
    "Fantasy",
    "Horror",
    "Mahou Shoujo",
    "Mecha",
    "Music",
    "Mystery",
    "Psychological",
    "Romance",
    "Sci-Fi",
    "Slice of Life",
    "Sports",
    "Supernatural",
    "Thriller",
]

MEDIA_FIELDS = """
fragment MediaFields on Media {
  id
  idMal
  title { romaji english native userPreferred }
  synonyms
  coverImage { extraLarge large medium color }
  type
  format
  status
  episodes
  chapters
  externalLinks { url }
  volumes
  genres
  averageScore
  popularity
  seasonYear
  startDate { year month day }
  description(asHtml: false)
  nextAiringEpisode { airingAt timeUntilAiring episode }
}
"""

SEARCH_QUERY = (
    """
query ($search: String, $type: MediaType, $page: Int, $perPage: Int, $genre_in: [String], $genre_not_in: [String]) {
  Page(page: $page, perPage: $perPage) {
    pageInfo { total currentPage lastPage hasNextPage perPage }
    media(search: $search, type: $type, genre_in: $genre_in, genre_not_in: $genre_not_in, isAdult: false) {
      ...MediaFields
      relations { edges { relationType node { id type format } } }
    }
  }
}
"""
    + MEDIA_FIELDS
)

SEASON_MEDIA_QUERY = (
    """
query ($ids: [Int], $page: Int, $perPage: Int) {
  Page(page: $page, perPage: $perPage) {
    media(id_in: $ids, type: ANIME) {
      ...MediaFields
      relations { edges { relationType node { id type format } } }
    }
  }
}
"""
    + MEDIA_FIELDS
)

SEASON_RELATIONS = {"PREQUEL", "SEQUEL"}

CANDIDATE_QUERY = (
    """
query ($search: String, $type: MediaType, $page: Int, $perPage: Int, $genre_in: [String], $sort: [MediaSort]) {
  Page(page: $page, perPage: $perPage) {
    pageInfo { total currentPage lastPage hasNextPage perPage }
    media(search: $search, type: $type, genre_in: $genre_in, sort: $sort, isAdult: false) {
      ...MediaFields
    }
  }
}
"""
    + MEDIA_FIELDS
)

MEDIA_RELATIONS_FIELD = "relations { edges { relationType node { id type format } } }"

MEDIA_BY_ID_QUERY = (
    """
query ($id: Int) {
  Media(id: $id) {
    ...MediaFields
    """
    + MEDIA_RELATIONS_FIELD
    + """
  }
}
"""
    + MEDIA_FIELDS
)

MEDIA_BY_IDS_QUERY = (
    """
query ($ids: [Int], $page: Int, $perPage: Int) {
  Page(page: $page, perPage: $perPage) {
    pageInfo { total currentPage lastPage hasNextPage perPage }
    media(id_in: $ids) {
      ...MediaFields
      """
    + MEDIA_RELATIONS_FIELD
    + """
    }
  }
}
"""
    + MEDIA_FIELDS
)


# ---------------------------------------------------------------------------
# Cache helpers
# ---------------------------------------------------------------------------


def _cache_get(key: str) -> tuple[Any | None, bool]:
    """Return ``(payload, is_fresh)``; payload is None when absent/corrupt."""

    try:
        with read_session() as conn:
            row = conn.execute(
                "SELECT payload, expires_at FROM anilist_cache WHERE cache_key = ?", (key,)
            ).fetchone()
    except Exception:
        return None, False
    if not row:
        return None, False
    try:
        payload = json.loads(row["payload"])
    except (TypeError, ValueError):
        return None, False
    return payload, float(row["expires_at"]) > time.time()


def _cache_set(key: str, payload: Any, ttl_seconds: int) -> None:
    try:
        with read_session() as conn:
            conn.execute(
                "INSERT INTO anilist_cache (cache_key, payload, created_at, expires_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(cache_key) DO UPDATE SET payload = excluded.payload, "
                "created_at = excluded.created_at, expires_at = excluded.expires_at",
                (
                    key,
                    json.dumps(payload, ensure_ascii=False),
                    utc_now_iso(),
                    time.time() + ttl_seconds,
                ),
            )
            conn.commit()
    except Exception:
        # A cache write failure must never break a live request.
        pass


def _cache_set_many(items: list[tuple[str, Any, int]]) -> None:
    """Write several cache entries in one transaction (used by search)."""

    if not items:
        return
    try:
        now = utc_now_iso()
        with read_session() as conn:
            conn.executemany(
                "INSERT INTO anilist_cache (cache_key, payload, created_at, expires_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(cache_key) DO UPDATE SET payload = excluded.payload, "
                "created_at = excluded.created_at, expires_at = excluded.expires_at",
                [
                    (
                        key,
                        json.dumps(payload, ensure_ascii=False),
                        now,
                        time.time() + ttl,
                    )
                    for key, payload, ttl in items
                ],
            )
            conn.commit()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Normalisation helpers
# ---------------------------------------------------------------------------


def _positive_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _clean_description(raw: Any) -> str:
    if not raw:
        return ""
    text = html.unescape(str(raw))
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 360:
        text = text[:357].rstrip() + "…"
    return text


def display_title(title_block: dict | None, media_type: str) -> str:
    block = title_block or {}
    keys = (
        ("english", "userPreferred", "romaji", "native")
        if media_type == "ANIME"
        else ("userPreferred", "english", "romaji", "native")
    )
    for key in keys:
        value = block.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "Untitled"


def _clean_start_date(value: Any) -> dict[str, int | None]:
    block = value if isinstance(value, dict) else {}
    year = _positive_int(block.get("year"))
    month = _positive_int(block.get("month"))
    day = _positive_int(block.get("day"))
    if not year:
        return {"year": None, "month": None, "day": None}
    if month is None or month > 12:
        return {"year": year, "month": None, "day": None}
    if day is None or day > 31:
        day = None
    return {"year": year, "month": month, "day": day}


def _date_text_from_start(start_date: dict[str, int | None]) -> tuple[str | None, str | None]:
    year = start_date.get("year")
    month = start_date.get("month")
    day = start_date.get("day")
    if year and month and day:
        return f"{year:04d}-{month:02d}-{day:02d}", "day"
    if year and month:
        return f"{year:04d}-{month:02d}", "month"
    if year:
        return f"{year:04d}", "year"
    return None, None


def _date_sort_epoch(date_text: str | None) -> float | None:
    """Approximate a release date as a UTC timestamp for ordering only."""

    if not date_text:
        return None
    parts = str(date_text).split("-")
    try:
        year = int(parts[0])
        month = int(parts[1]) if len(parts) > 1 else 1
        day = int(parts[2]) if len(parts) > 2 else 1
        return datetime(year, month, day, tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def _standalone_part_label(format_value: Any) -> str:
    fmt = str(format_value or "").upper()
    if fmt == "MOVIE":
        return "Movie"
    if fmt == "SPECIAL":
        return "Special"
    if fmt in ("TV", "TV_SHORT", ""):
        return "Season 1"
    return fmt.replace("_", " ").title()


def normalize_media(raw: dict) -> dict[str, Any]:
    """Convert raw AniList media JSON into the shape stored in SQLite."""

    media_type = raw.get("type") if raw.get("type") in ("ANIME", "MANGA") else "ANIME"
    status = raw.get("status")
    if status not in ("RELEASING", "FINISHED", "NOT_YET_RELEASED", "HIATUS", "CANCELLED"):
        status = "FINISHED"

    episodes = _positive_int(raw.get("episodes"))
    chapters = _positive_int(raw.get("chapters"))
    next_airing = raw.get("nextAiringEpisode") or None
    next_at: int | None = None
    next_episode: int | None = None
    if media_type == "ANIME" and next_airing:
        try:
            if next_airing.get("airingAt") is not None:
                next_at = int(next_airing["airingAt"])
            if next_airing.get("episode") is not None:
                next_episode = int(next_airing["episode"])
        except (TypeError, ValueError):
            next_at = next_episode = None

    if media_type == "ANIME":
        total_units = episodes
        if status == "FINISHED":
            latest_aired = episodes
        elif next_episode is not None:
            latest_aired = max(next_episode - 1, 0)
        elif status == "NOT_YET_RELEASED":
            latest_aired = 0
        elif status in ("RELEASING", "CANCELLED"):
            latest_aired = episodes
        else:
            latest_aired = None
    else:
        # A publishing manga may have a latest chapter but no final total.
        total_units = chapters if status in ("FINISHED", "CANCELLED") else None
        latest_aired = chapters if status != "NOT_YET_RELEASED" else 0

    cover = raw.get("coverImage") or {}
    cover_url = cover.get("extraLarge") or cover.get("large") or cover.get("medium") or ""
    genres = [str(g) for g in (raw.get("genres") or []) if g]
    title = display_title(raw.get("title"), media_type)
    format_value = raw.get("format") or ""
    start_date = _clean_start_date(raw.get("startDate"))

    next_release: dict[str, Any] | None = None
    if media_type == "ANIME":
        if next_at is not None or next_episode is not None:
            next_release = {
                "kind": "episode",
                "part_id": int(raw["id"]),
                "format": format_value,
                "label": _standalone_part_label(format_value),
                "episode": next_episode,
                "at": next_at,
                "date": None,
                "date_precision": None,
                "title": title,
            }
        elif status == "NOT_YET_RELEASED":
            date_text, precision = _date_text_from_start(start_date)
            next_release = {
                "kind": "premiere",
                "part_id": int(raw["id"]),
                "format": format_value,
                "label": _standalone_part_label(format_value),
                "episode": None,
                "at": None,
                "date": date_text,
                "date_precision": precision,
                "title": title,
            }

    return {
        "anilist_id": int(raw["id"]),
        "title": title,
        "media_type": media_type,
        "cover_image": cover_url,
        "status": status,
        "format": format_value,
        "total_units": total_units,
        "latest_aired_unit": latest_aired,
        "next_airing_at": next_at if media_type == "ANIME" else None,
        "next_airing_episode": next_episode if media_type == "ANIME" else None,
        "next_release": next_release if media_type == "ANIME" else None,
        "start_date": start_date,
        "genres": genres,
        "average_score": raw.get("averageScore"),
        "popularity": raw.get("popularity"),
        "season_year": _positive_int(raw.get("seasonYear")) or start_date.get("year"),
        "description": _clean_description(raw.get("description")),
    }


def _normalize_page(page: dict) -> dict[str, Any]:
    """Normalize an AniList ``Page`` object (the value of ``data.Page``)."""

    page = page or {}
    media = page.get("media") or []
    info = page.get("pageInfo") or {}
    results = [normalize_media(item) for item in media if item and item.get("id") is not None]
    return {
        "results": results,
        "page_info": {
            "total": info.get("total", len(results)),
            "current_page": info.get("currentPage", 1),
            "last_page": info.get("lastPage", 1),
            "has_next_page": bool(info.get("hasNextPage", False)),
            "per_page": info.get("perPage", len(results)),
        },
    }


# ---------------------------------------------------------------------------
# Franchise grouping
# ---------------------------------------------------------------------------


# TV, short-TV and streaming seasons, continuation films and main-story
# specials can share a franchise through PREQUEL/SEQUEL links. OVAs stay
# separate even when AniList links them as prequels or sequels.
GROUPABLE_FORMATS = {"TV", "TV_SHORT", "ONA", "MOVIE", "SPECIAL"}


def _is_groupable_anime(raw: dict[str, Any]) -> bool:
    """Whether a media node can be part of a grouped anime franchise."""

    return raw.get("type") == "ANIME" and (raw.get("format") or "") in GROUPABLE_FORMATS


def _franchise_graph(
    raw_media: dict[int, dict[str, Any]],
) -> tuple[dict[int, set[int]], dict[int, set[int]], dict[int, set[int]]]:
    """Return undirected neighbours, directed prequels and alternative links.

    PREQUEL/SEQUEL relations connect TV seasons and story-continuation movies.
    ALTERNATIVE relations mark two versions of the same story (for example a
    film and its expanded TV arc) so the group only counts one of them.
    """

    groupable = {mid for mid, raw in raw_media.items() if _is_groupable_anime(raw)}
    neighbours: dict[int, set[int]] = {mid: set() for mid in groupable}
    prequels: dict[int, set[int]] = {mid: set() for mid in groupable}
    alternatives: dict[int, set[int]] = {mid: set() for mid in groupable}
    for mid in groupable:
        edges = ((raw_media.get(mid) or {}).get("relations") or {}).get("edges") or []
        for edge in edges:
            if not isinstance(edge, dict):
                continue
            relation = str(edge.get("relationType") or "").upper()
            node = edge.get("node") or {}
            try:
                nid = int(node.get("id"))
            except (TypeError, ValueError):
                continue
            if nid == mid or nid not in groupable:
                continue
            if relation in SEASON_RELATIONS:
                neighbours[mid].add(nid)
                neighbours[nid].add(mid)
                if relation == "SEQUEL":
                    prequels[nid].add(mid)
                else:  # PREQUEL: nid comes before mid
                    prequels[mid].add(nid)
            elif relation == "ALTERNATIVE":
                alternatives[mid].add(nid)
                alternatives[nid].add(mid)
    return neighbours, prequels, alternatives


def _missing_tv_neighbours(
    raw_media: dict[int, dict[str, Any]], members: set[int] | None = None,
) -> list[int]:
    missing: set[int] = set()
    for mid, raw in raw_media.items():
        if (members is not None and mid not in members) or not _is_groupable_anime(raw):
            continue
        edges = (raw.get("relations") or {}).get("edges") or []
        for edge in edges:
            if not isinstance(edge, dict):
                continue
            if str(edge.get("relationType") or "").upper() not in SEASON_RELATIONS:
                continue
            node = edge.get("node") or {}
            if not _is_groupable_anime(node):
                continue
            try:
                nid = int(node.get("id"))
            except (TypeError, ValueError):
                continue
            if nid > 0 and nid != mid and nid not in raw_media:
                missing.add(nid)
    return sorted(missing)


async def _expand_tv_season_graph(
    raw_media: dict[int, dict[str, Any]],
    *,
    max_extra: int = 50,
    force_refresh: bool = False,
    focus_id: int | None = None,
) -> None:
    """Fill in linked TV seasons / movies missing from the search page.

    A search for a specific season (e.g. "Season 3") may not return season 1.
    Following PREQUEL/SEQUEL links one batched request at a time lets us find
    the true root title and count all linked parts accurately. Failures are
    ignored so a search never breaks because of this enrichment.
    """

    if not any(_is_groupable_anime(raw) for raw in raw_media.values()):
        return
    initial_count = len(raw_media)
    attempted: set[int] = set()
    # Each round follows one PREQUEL/SEQUEL hop; the cap above bounds the work.
    while True:
        missing = [mid for mid in _missing_tv_neighbours(raw_media) if mid not in attempted]
        if not missing or len(raw_media) - initial_count >= max_extra:
            break
        if focus_id is not None:
            component = _franchise_component(raw_media, focus_id)
            if component:
                preferred = set(_missing_tv_neighbours(raw_media, set(component[2])))
                missing = [mid for mid in missing if mid in preferred] or missing
        to_fetch: list[int] = []
        stale: dict[int, dict[str, Any]] = {}
        for nid in missing:
            if len(raw_media) - initial_count + len(to_fetch) >= max_extra or len(to_fetch) >= 25:
                break
            cached, fresh = _cache_get(_media_cache_key(nid))
            cached_media = cached.get("Media") if isinstance(cached, dict) else None
            if isinstance(cached_media, dict) and "relations" in cached_media:
                if fresh and not force_refresh:
                    raw_media[nid] = cached_media
                    continue
                stale[nid] = cached_media
            to_fetch.append(nid)
        if not to_fetch:
            continue
        attempted.update(to_fetch)
        try:
            raw = await _graphql(
                SEASON_MEDIA_QUERY,
                {"ids": to_fetch, "page": 1, "perPage": len(to_fetch)},
                stale_on_error=True,
            )
        except AniListError:
            raw = {}
        cache_items: list[tuple[str, Any, int]] = []
        for item in (raw.get("Page") or {}).get("media") or []:
            if not isinstance(item, dict):
                continue
            try:
                nid = int(item["id"])
            except (KeyError, TypeError, ValueError):
                continue
            raw_media[nid] = item
            cache_items.append((_media_cache_key(nid), {"Media": item}, MEDIA_TTL_SECONDS))
        for nid, item in stale.items():
            raw_media.setdefault(nid, item)
        _cache_set_many(cache_items)


def _season_year(raw_media: dict[int, dict[str, Any]], mid: int) -> int:
    raw = raw_media.get(mid) or {}
    year = _positive_int(raw.get("seasonYear"))
    if year is None:
        year = _clean_start_date(raw.get("startDate")).get("year")
    return year if year else 9999


def _preferred_version(raw_media: dict[int, dict[str, Any]], member_ids: set[int]) -> int:
    """Pick one canonical version among ALTERNATIVE-linked entries.

    Season versions win over films because they usually expand the same story;
    longer versions win next, then earlier releases, then the lower id.
    """

    def key(mid: int) -> tuple[int, int, int, int, int]:
        raw_media_entry = raw_media.get(mid) or {}
        fmt = str(raw_media_entry.get("format") or "").upper()
        format_rank = {"TV": 0, "ONA": 0, "SPECIAL": 1, "MOVIE": 2}.get(fmt, 3)
        unreleased = (
            1 if str(raw_media_entry.get("status") or "").upper() == "NOT_YET_RELEASED" else 0
        )
        episodes = _positive_int(raw_media_entry.get("episodes")) or 0
        return (
            format_rank,
            unreleased,
            -episodes,
            _season_year(raw_media, mid),
            mid,
        )

    return min(member_ids, key=key)


def _order_franchise(
    raw_media: dict[int, dict[str, Any]],
    members: set[int],
    prequels: dict[int, set[int]],
) -> list[int]:
    """Topologically order franchise parts, breaking ties by start date then id."""

    def sort_key(mid: int) -> tuple[int, int, int, int]:
        start = _clean_start_date((raw_media.get(mid) or {}).get("startDate"))
        return (
            _season_year(raw_media, mid),
            start.get("month") or 12,
            start.get("day") or 31,
            mid,
        )

    previous = {
        mid: {prev for prev in prequels.get(mid, ()) if prev in members and prev != mid}
        for mid in members
    }
    ordered: list[int] = []
    remaining = set(members)
    while remaining:
        ready = [mid for mid in remaining if not (previous[mid] & remaining)]
        if not ready:
            ready = list(remaining)
        choice = min(ready, key=sort_key)
        ordered.append(choice)
        remaining.remove(choice)
    return ordered


def _franchise_component(
    raw_media: dict[int, dict[str, Any]],
    start_id: int,
    neighbours: dict[int, set[int]] | None = None,
    prequels: dict[int, set[int]] | None = None,
    alternatives: dict[int, set[int]] | None = None,
) -> tuple[int, list[int], list[int]] | None:
    """Return ``(root_id, ordered_canonical_ids, all_linked_ids)``.

    Connected TV seasons and sequel/pre-sequel films form one component.
    ALTERNATIVE-linked versions inside it are collapsed to one canonical part,
    while ``all_linked_ids`` still contains every member for duplicate checks.
    """

    if neighbours is None or prequels is None or alternatives is None:
        neighbours, prequels, alternatives = _franchise_graph(raw_media)
    if start_id not in neighbours:
        return None
    members: set[int] = set()
    stack = [start_id]
    while stack:
        node = stack.pop()
        if node in members:
            continue
        members.add(node)
        stack.extend(neighbours.get(node, ()))
    if not members:
        return None

    class_of: dict[int, int] = {}
    for mid in sorted(members):
        if mid in class_of:
            continue
        version_class: set[int] = set()
        stack = [mid]
        while stack:
            node = stack.pop()
            if node in version_class:
                continue
            version_class.add(node)
            for alt in alternatives.get(node, ()):
                if alt in members and alt not in version_class:
                    stack.append(alt)
        representative = _preferred_version(raw_media, version_class)
        for node in version_class:
            class_of[node] = representative

    effective_prequels: dict[int, set[int]] = {}
    for mid in members:
        rep = class_of[mid]
        effective_prequels.setdefault(rep, set())
        for prev in prequels.get(mid, ()):
            if prev in class_of and class_of[prev] != rep:
                effective_prequels[rep].add(class_of[prev])
    canonical = set(effective_prequels)
    # Announced-but-unreleased sequels stay linked for duplicate detection and
    # keep the franchise status accurate, but they are not required watch list
    # items (you cannot watch them yet, so they must not block completion).
    released = {
        rep
        for rep in canonical
        if str((raw_media.get(rep) or {}).get("status") or "").upper()
        != "NOT_YET_RELEASED"
    }
    if released:
        canonical = released
    ordered = _order_franchise(raw_media, canonical, effective_prequels)
    root = ordered[0]
    return root, ordered, sorted(members)


def _merged_franchise_status(
    raw_media: dict[int, dict[str, Any]],
    normalized: list[dict[str, Any]],
    linked_ids: list[int],
) -> str:
    """Derive one airing status across canonical parts and linked future ones."""

    statuses = {m.get("status") for m in normalized}
    for mid in linked_ids:
        raw = raw_media.get(mid)
        if not isinstance(raw, dict):
            continue
        value = str(raw.get("status") or "").upper()
        if value in {"RELEASING", "FINISHED", "NOT_YET_RELEASED", "HIATUS", "CANCELLED"}:
            statuses.add(value)
    if "RELEASING" in statuses:
        return "RELEASING"
    if "HIATUS" in statuses:
        return "HIATUS"
    if "NOT_YET_RELEASED" in statuses:
        # Earlier parts aired and more are still coming.
        return (
            "RELEASING"
            if statuses - {"NOT_YET_RELEASED", "CANCELLED"}
            else "NOT_YET_RELEASED"
        )
    if "CANCELLED" in statuses:
        return "CANCELLED"
    return "FINISHED"


def _franchise_part_layout(
    raw_media: dict[int, dict[str, Any]],
    member_ids: list[int],
    linked_ids: list[int],
) -> tuple[dict[int, str], list[int], list[int]]:
    """Return display labels, announced future parts and full part order.

    ``member_ids`` are the canonical released parts in watch order. Linked
    past/alternative nodes are folded into their canonical version; linked
    announced parts that are not watchable yet stay out of the checklist but
    keep a stable label (for example "Season 2" or "Movie 2") so the Status
    view can name the next release.
    """

    linked = {
        int(mid)
        for mid in list(member_ids) + list(linked_ids or [])
        if mid in raw_media
    }
    member_set = {int(mid) for mid in member_ids}
    if not linked:
        return {}, [], list(member_ids)

    _neighbours, prequels, alternatives = _franchise_graph(raw_media)
    class_of: dict[int, int] = {}
    for mid in sorted(linked):
        if mid in class_of:
            continue
        version_class: set[int] = set()
        stack = [mid]
        while stack:
            node = stack.pop()
            if node in version_class:
                continue
            version_class.add(node)
            for alt in alternatives.get(node, ()):
                if alt in linked and alt not in version_class:
                    stack.append(alt)
        representative = _preferred_version(raw_media, version_class)
        for node in version_class:
            class_of[node] = representative

    all_reps: set[int] = set(member_set)
    for mid in linked:
        rep = class_of.get(mid, mid)
        if rep not in member_set:
            all_reps.add(rep)

    effective_prequels: dict[int, set[int]] = {rep: set() for rep in all_reps}
    for mid in linked:
        rep = class_of.get(mid, mid)
        if rep not in all_reps:
            continue
        for prev in prequels.get(mid, ()):
            if prev not in linked:
                continue
            prev_rep = class_of.get(prev, prev)
            if prev_rep in all_reps and prev_rep != rep:
                effective_prequels[rep].add(prev_rep)

    ordered_all = _order_franchise(raw_media, all_reps, effective_prequels)
    format_totals = {"TV": 0, "MOVIE": 0, "SPECIAL": 0}
    for mid in ordered_all:
        raw = raw_media.get(mid) or {}
        fmt = str(raw.get("format") or "").upper()
        key = fmt if fmt in ("MOVIE", "SPECIAL") else "TV"
        format_totals[key] += 1

    counters = {"TV": 0, "MOVIE": 0, "SPECIAL": 0}
    labels: dict[int, str] = {}
    for mid in ordered_all:
        raw = raw_media.get(mid) or {}
        fmt = str(raw.get("format") or "").upper()
        key = fmt if fmt in ("MOVIE", "SPECIAL") else "TV"
        counters[key] += 1
        number = counters[key]
        if key == "MOVIE":
            labels[mid] = f"Movie {number}" if format_totals["MOVIE"] > 1 else "Movie"
        elif key == "SPECIAL":
            labels[mid] = f"Special {number}" if format_totals["SPECIAL"] > 1 else "Special"
        else:
            labels[mid] = f"Season {number}"
    future_ids = [mid for mid in ordered_all if mid not in member_set]
    return labels, future_ids, ordered_all


def _aggregate_tv_group(
    raw_media: dict[int, dict[str, Any]],
    member_ids: list[int],
    root_id: int,
    linked_ids: list[int] | None = None,
) -> dict[str, Any] | None:
    """Build one franchise metadata dict from linked TV seasons and films.

    The root part supplies title, cover, year and genres; episode totals,
    latest aired count, status and next-release info are merged across every
    canonical part so progress and completion work for the whole franchise.
    """

    normalized: list[dict[str, Any]] = []
    for mid in member_ids:
        raw = raw_media.get(mid)
        if not isinstance(raw, dict):
            continue
        try:
            normalized.append(normalize_media(raw))
        except Exception:
            continue
    if not normalized:
        return None

    root_media = next((m for m in normalized if m["anilist_id"] == root_id), normalized[0])
    rep = dict(root_media)
    linked = sorted({int(mid) for mid in (linked_ids or [])} | {m["anilist_id"] for m in normalized})
    status = _merged_franchise_status(raw_media, normalized, linked)
    labels, future_ids, ordered_all = _franchise_part_layout(raw_media, member_ids, linked)
    order_index = {mid: index for index, mid in enumerate(ordered_all)}

    # Cumulative episode numbers stay meaningful across the whole franchise.
    next_airing_at: int | None = None
    next_airing_episode: int | None = None
    offset: int | None = 0
    release_candidates: list[tuple[tuple[int, float, int], dict[str, Any]]] = []
    now = time.time()
    for media in normalized:
        airing_at = media.get("next_airing_at")
        episode = media.get("next_airing_episode")
        cumulative_episode: int | None = None
        if isinstance(episode, int):
            cumulative_episode = offset + episode if offset is not None else episode
        if airing_at is not None and (next_airing_at is None or airing_at < next_airing_at):
            next_airing_episode = cumulative_episode
            next_airing_at = airing_at
        if airing_at is not None or episode is not None:
            # A just-aired episode is no longer the "next" release.
            if airing_at is None or airing_at >= now - 2 * 3600:
                part_id = media["anilist_id"]
                release = {
                    "kind": "episode",
                    "part_id": part_id,
                    "format": media.get("format") or "",
                    "label": labels.get(part_id, _standalone_part_label(media.get("format"))),
                    "episode": cumulative_episode,
                    "at": airing_at,
                    "date": None,
                    "date_precision": None,
                    "title": media["title"],
                }
                idx = order_index.get(part_id, 10**6)
                sort_key = (
                    (0, float(airing_at), idx)
                    if airing_at is not None
                    else (1, 0.0, idx)
                )
                release_candidates.append((sort_key, release))
        if offset is not None:
            units = media.get("total_units")
            offset = offset + units if isinstance(units, int) else None

    for fid in future_ids:
        raw = raw_media.get(fid)
        if not isinstance(raw, dict):
            continue
        if str(raw.get("status") or "").upper() != "NOT_YET_RELEASED":
            continue
        start_date = _clean_start_date(raw.get("startDate"))
        date_text, precision = _date_text_from_start(start_date)
        raw_format = raw.get("format") or ""
        release = {
            "kind": "premiere",
            "part_id": fid,
            "format": raw_format,
            "label": labels.get(fid, _standalone_part_label(raw_format)),
            "episode": None,
            "at": None,
            "date": date_text,
            "date_precision": precision,
            "title": display_title(raw.get("title"), "ANIME"),
        }
        idx = order_index.get(fid, 10**6)
        epoch = _date_sort_epoch(date_text)
        sort_key = (0, epoch, idx) if epoch is not None else (1, 0.0, idx)
        release_candidates.append((sort_key, release))

    next_release = (
        min(release_candidates, key=lambda item: item[0])[1] if release_candidates else None
    )

    if len(normalized) < 2:
        rep["status"] = status
        rep["next_release"] = next_release
        return rep

    totals = [m.get("total_units") for m in normalized]
    total_units = sum(totals) if all(isinstance(t, int) for t in totals) else None

    latest_values = [m.get("latest_aired_unit") for m in normalized]
    known_latest = [v for v in latest_values if isinstance(v, int)]
    latest_aired_unit = sum(known_latest) if known_latest else None

    seasons = [
        {
            "anilist_id": media["anilist_id"],
            "title": media["title"],
            "format": (
                "MOVIE"
                if (media.get("format") or "").upper() == "MOVIE"
                else "SPECIAL"
                if (media.get("format") or "").upper() == "SPECIAL"
                else "TV"
            ),
            "episodes": media.get("total_units"),
            "latest_aired_unit": media.get("latest_aired_unit"),
            "season_year": media.get("season_year"),
            "status": media.get("status"),
        }
        for media in normalized
    ]

    rep.update(
        {
            "status": status,
            "total_units": total_units,
            "latest_aired_unit": latest_aired_unit,
            "next_airing_at": next_airing_at,
            "next_airing_episode": next_airing_episode,
            "next_release": next_release,
            "season_count": len(normalized),
            "season_ids": linked,
            "seasons": seasons,
        }
    )
    return rep


def _collapse_tv_seasons(
    results: list[dict[str, Any]],
    raw_media: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Collapse connected TV seasons and sequel films into their root part.

    The surviving entry carries aggregated episode totals plus ``season_count``
    and ``season_ids`` so the UI can mark the whole franchise as already listed
    and explain the grouping.
    """

    if not results:
        return results
    neighbours, prequels, alternatives = _franchise_graph(raw_media)
    if not neighbours:
        return results

    reps: dict[int, dict[str, Any]] = {}
    rep_for_member: dict[int, int] = {}
    for mid in sorted(neighbours):
        if mid in rep_for_member:
            continue
        component = _franchise_component(raw_media, mid, neighbours, prequels, alternatives)
        if not component:
            continue
        root, ordered, linked = component
        if len(linked) < 2:
            if _missing_tv_neighbours(raw_media, {mid}):
                reps[mid] = {**normalize_media(raw_media[mid]), "group_incomplete": True}
                rep_for_member[mid] = mid
            continue
        rep = _aggregate_tv_group(raw_media, ordered, root, linked)
        if rep is None:
            continue
        if _missing_tv_neighbours(raw_media, set(linked)):
            rep["group_incomplete"] = True
        reps[root] = rep
        for member in linked:
            rep_for_member[member] = root

    collapsed: list[dict[str, Any]] = []
    emitted: set[int] = set()
    for item in results:
        mid = int(item["anilist_id"])
        root = rep_for_member.get(mid)
        if root is None:
            collapsed.append(item)
            continue
        if root in emitted:
            continue
        emitted.add(root)
        collapsed.append(reps[root])
    return collapsed


def _normalize_search_text(value: Any) -> str:
    text = str(value or "").casefold()
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def _title_match_score(candidate: str, query: str, query_tokens: list[str]) -> int:
    if not candidate or not query:
        return 0
    if candidate == query:
        return 100
    if candidate.startswith(query):
        return 90
    if query in candidate:
        return 75
    candidate_tokens = candidate.split()
    if query_tokens and all(token in candidate_tokens for token in query_tokens):
        return 60
    if query_tokens:
        hits = sum(
            1
            for token in query_tokens
            if any(word.startswith(token) for word in candidate_tokens)
        )
        if hits:
            return int(40 * hits / len(query_tokens))
    return 0


def _media_match_score(raw: dict[str, Any], query: str, query_tokens: list[str]) -> int:
    title_block = raw.get("title") or {}
    best = 0
    for key in ("romaji", "english", "native", "userPreferred"):
        candidate = _normalize_search_text(title_block.get(key))
        best = max(best, _title_match_score(candidate, query, query_tokens))
    # Synonyms identify the show in another language but should rank below a
    # match on the actual title (e.g. a one-off short that happens to share a
    # synonym with a popular series).
    synonym_tiers = {100: 70, 90: 60, 75: 50, 60: 40}
    for synonym in raw.get("synonyms") or []:
        candidate = _normalize_search_text(synonym)
        score = _title_match_score(candidate, query, query_tokens)
        if score:
            mapped = synonym_tiers.get(score, max(10, score - 20))
            best = max(best, mapped)
    return best


def _rank_search_results(
    results: list[dict[str, Any]],
    raw_media: dict[int, dict[str, Any]],
    query: str,
) -> list[dict[str, Any]]:
    """Re-rank AniList's fuzzy results by title match then popularity."""

    normalized_query = _normalize_search_text(query)
    if not normalized_query:
        return results
    query_tokens = normalized_query.split()

    scored: list[tuple[int, int, int, dict[str, Any]]] = []
    for index, item in enumerate(results):
        member_ids = item.get("season_ids") or [item.get("anilist_id")]
        match_score = 0
        popularity = 0
        for raw_id in member_ids:
            try:
                raw = raw_media.get(int(raw_id))
            except (TypeError, ValueError):
                continue
            if not isinstance(raw, dict):
                continue
            match_score = max(match_score, _media_match_score(raw, normalized_query, query_tokens))
            popularity = max(popularity, _positive_int(raw.get("popularity")) or 0)
        if not popularity:
            popularity = _positive_int(item.get("popularity")) or 0
        scored.append((match_score, popularity, index, item))

    scored.sort(key=lambda entry: (-entry[0], -entry[1], entry[2]))
    return [entry[3] for entry in scored]


# ---------------------------------------------------------------------------
# GraphQL transport
# ---------------------------------------------------------------------------


def _friendly_http_error(status: int, body: Any) -> AniListError:
    message = ""
    if isinstance(body, dict):
        errors = body.get("errors") or []
        if errors and isinstance(errors[0], dict):
            message = str(errors[0].get("message") or "")
    error_lower = message.lower()
    if status == 404 or "not found" in error_lower:
        return AniListError("AniList could not find that title.", code="anilist_not_found", status_code=404)
    if status == 429:
        return AniListError(
            "AniList is rate-limiting requests right now. Wait a moment and try again.",
            code="anilist_rate_limited",
            status_code=429,
        )
    if status >= 500:
        return AniListError(
            "AniList is having server trouble right now. Try again shortly.",
            code="anilist_unavailable",
            status_code=502,
        )
    return AniListError(
        f"AniList rejected the request ({status}){': ' + message if message else '.'}",
        code="anilist_error",
        status_code=502,
    )


_client: httpx.AsyncClient | None = None
_client_loop_id: int | None = None


def _http_client() -> httpx.AsyncClient:
    """Reuse one HTTP client so searches skip repeated DNS/TLS handshakes."""

    global _client, _client_loop_id
    loop_id = id(asyncio.get_running_loop())
    if _client is None or _client.is_closed or _client_loop_id != loop_id:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(22.0, connect=8.0),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": config.ANILIST_USER_AGENT,
            },
            follow_redirects=True,
        )
        _client_loop_id = loop_id
    return _client


async def close_client() -> None:
    """Close the shared AniList client (called on app shutdown)."""

    global _client, _client_loop_id
    client = _client
    _client = None
    _client_loop_id = None
    if client is not None and not client.is_closed:
        try:
            await client.aclose()
        except Exception:
            pass


async def _graphql(
    query: str,
    variables: dict[str, Any],
    *,
    cache_key: str | None = None,
    ttl_seconds: int = MEDIA_TTL_SECONDS,
    force_refresh: bool = False,
    stale_on_error: bool = True,
) -> dict[str, Any]:
    """POST a GraphQL query, using the SQLite cache when appropriate."""

    stale_payload: Any | None = None
    if cache_key and not force_refresh:
        cached, is_fresh = _cache_get(cache_key)
        if cached is not None and is_fresh:
            return cached
        if cached is not None:
            stale_payload = cached

    payload = {"query": query, "variables": variables}
    client = _http_client()

    try:
        for attempt in range(2):
            response = await client.post(config.ANILIST_URL, json=payload)
            if response.status_code == 429 and attempt == 0:
                retry_after = response.headers.get("Retry-After", "2")
                try:
                    delay = min(max(float(retry_after), 1.0), 3.0)
                except ValueError:
                    delay = 2.0
                await asyncio.sleep(delay)
                continue
            break
    except (httpx.TimeoutException, httpx.RequestError):
        if stale_payload is not None and stale_on_error:
            return stale_payload
        raise AniListError(
            "Couldn't reach AniList. Check your internet connection and try again.",
            code="anilist_unreachable",
            status_code=503,
        ) from None

    if response.status_code >= 400:
        try:
            body = response.json()
        except ValueError:
            body = None
        error = _friendly_http_error(response.status_code, body)
        if stale_payload is not None and stale_on_error and error.code != "anilist_not_found":
            return stale_payload
        raise error

    try:
        data = response.json()
    except ValueError:
        if stale_payload is not None and stale_on_error:
            return stale_payload
        raise AniListError("AniList returned an unreadable response.", code="anilist_bad_response") from None

    if isinstance(data, dict) and data.get("errors") and not data.get("data"):
        errors = data.get("errors") or []
        first = errors[0] if errors and isinstance(errors[0], dict) else {}
        status = int(first.get("status") or 502)
        if status == 404 or "not found" in str(first.get("message", "")).lower():
            raise AniListError("AniList could not find that title.", code="anilist_not_found", status_code=404)
        error = _friendly_http_error(status, data)
        if stale_payload is not None and stale_on_error:
            return stale_payload
        raise error

    result = data.get("data") if isinstance(data, dict) else None
    if not isinstance(result, dict):
        if stale_payload is not None and stale_on_error:
            return stale_payload
        raise AniListError("AniList returned an unexpected response.", code="anilist_bad_response")

    if cache_key:
        _cache_set(cache_key, result, ttl_seconds)
    return result


# ---------------------------------------------------------------------------
# Public API used by routes, tools and recommendations
# ---------------------------------------------------------------------------


def normalize_media_type(media_type: str | None) -> str | None:
    if media_type is None:
        return None
    value = str(media_type).strip().upper()
    if value in ("", "ALL", "BOTH"):
        return None
    if value not in ("ANIME", "MANGA"):
        raise ValidationError("media_type must be ANIME or MANGA.")
    return value


async def _enrich_manga_release(media: dict, raw: dict, *, force_refresh: bool) -> None:
    if media["media_type"] != "MANGA" or (
        media["status"] in ("FINISHED", "CANCELLED") and media["total_units"]
    ):
        return
    publisher_has_latest = False
    publisher = manga_releases.publisher_page(raw)
    if publisher is not None:
        provider, url = publisher
        cache_key = f"manga-chapters:v2:{media['anilist_id']}:{url}"
        cached, fresh = _cache_get(cache_key)
        if force_refresh or not fresh:
            try:
                response = await _http_client().get(
                    url, timeout=5.0, follow_redirects=False, headers={"Accept": "text/html"},
                )
                response.raise_for_status()
                latest, date_text, listed_releases = manga_releases.parse_chapter_listing(provider, response.text)
                if latest is not None or date_text is not None or listed_releases is not None:
                    cached = {"latest": latest, "date": date_text, "listed_releases": listed_releases}
                    _cache_set(cache_key, cached, MEDIA_TTL_SECONDS)
            except httpx.HTTPError:
                pass
        if isinstance(cached, dict):
            if cached.get("latest") is not None:
                media["latest_aired_unit"] = cached["latest"]
                publisher_has_latest = True
            media["next_release"] = {
                "kind": "chapter", "label": "Next chapter",
                "date": cached.get("date"), "date_precision": "day" if cached.get("date") else None,
                "provider": provider, "provider_url": url,
                "latest_numbered_chapter": cached.get("latest"),
                "listed_releases": cached.get("listed_releases"),
            }

    if (
        publisher_has_latest
        or (media.get("next_release") or {}).get("date")
        or (media["latest_aired_unit"] is not None and not force_refresh)
    ):
        return
    cache_key = f"manga-catalog:v1:{media['anilist_id']}"
    catalog, fresh = _cache_get(cache_key)
    if force_refresh or not fresh:
        try:
            match = await manga_releases.fetch_catalog_chapters(_http_client(), raw)
            catalog = {"latest": match[0], "url": match[1]} if match else {}
            _cache_set(cache_key, catalog, MEDIA_TTL_SECONDS)
        except (httpx.HTTPError, ValueError):
            pass
    if isinstance(catalog, dict) and catalog:
        current = media.get("latest_aired_unit")
        if not isinstance(current, int) or catalog["latest"] > current:
            media["latest_aired_unit"] = catalog["latest"]
        media["next_release"] = {
            "kind": "chapter", "label": "Next chapter",
            "provider": "MangaDex catalog", "provider_url": catalog["url"],
            "latest_numbered_chapter": catalog["latest"],
        }


async def search_anilist(
    query: str,
    media_type: str | None = None,
    *,
    genre: str | None = None,
    exclude_genre: str | None = None,
    page: int = 1,
    per_page: int = 20,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Search AniList (cached for 6 hours). Returns normalized results + page info."""

    query_text = (query or "").strip()
    media_type_value = normalize_media_type(media_type)

    def _clean_genre(value: str | None, *, label: str) -> str | None:
        if value is None:
            return None
        raw_genre = str(value).strip()
        if not raw_genre:
            return None
        canonical = next(
            (item for item in ANILIST_GENRES if item.casefold() == raw_genre.casefold()),
            None,
        )
        if canonical is None:
            raise ValidationError(f"{label} must be an AniList genre such as Romance.")
        return canonical

    genre_value = _clean_genre(genre, label="genre")
    exclude_value = _clean_genre(exclude_genre, label="exclude_genre")
    try:
        page_number = max(1, int(page))
        page_size = max(1, min(int(per_page), 24))
    except (TypeError, ValueError):
        raise ValidationError("page and per_page must be numbers.") from None

    if not query_text and not media_type_value and not genre_value:
        raise ValidationError("Enter a search term or choose Anime / Manga.")
    if len(query_text) > 120:
        raise ValidationError("Search term is too long.")

    cache_key = (
        f"search:v7:{media_type_value or 'ALL'}:{genre_value or 'ANY'}:"
        f"{exclude_value or 'NONE'}:{query_text.casefold()}:{page_number}:{page_size}"
    )
    # Page 1 pulls a wider candidate pool (and franchise relations) so seasons
    # and films of the same show can be collapsed into one result before we
    # trim back to the requested page size.
    raw_per_page = 50 if page_number == 1 else page_size
    variables: dict[str, Any] = {"page": page_number, "perPage": raw_per_page}
    if query_text:
        variables["search"] = query_text
    if media_type_value:
        variables["type"] = media_type_value
    if genre_value:
        variables["genre_in"] = [genre_value]
    if exclude_value:
        variables["genre_not_in"] = [exclude_value]

    raw = await _graphql(
        SEARCH_QUERY,
        variables,
        cache_key=cache_key,
        ttl_seconds=SEARCH_TTL_SECONDS,
        force_refresh=force_refresh,
    )
    raw_page = raw.get("Page") or {}
    page = _normalize_page(raw_page)
    # Search results already carry relations/startDate. Caching each raw title
    # lets a subsequent Add reuse the franchise data without re-fetching it.
    search_cache_items: list[tuple[str, Any, int]] = []
    raw_media: dict[int, dict[str, Any]] = {}
    for item in raw_page.get("media") or []:
        if not isinstance(item, dict) or item.get("id") is None:
            continue
        try:
            mid = int(item["id"])
        except (TypeError, ValueError):
            continue
        raw_media[mid] = item
        search_cache_items.append((_media_cache_key(mid), {"Media": item}, MEDIA_TTL_SECONDS))
    if search_cache_items:
        _cache_set_many(search_cache_items)
    if page_number == 1:
        ranked = _rank_search_results(page["results"], raw_media, query_text)
        focus_id = ranked[0]["anilist_id"] if ranked else None
        await _expand_tv_season_graph(raw_media, focus_id=focus_id)
        collapsed = _collapse_tv_seasons(page["results"], raw_media)
        if genre_value:
            collapsed = [item for item in collapsed if genre_value in item["genres"]]
        if exclude_value:
            collapsed = [item for item in collapsed if exclude_value not in item["genres"]]
        if query_text:
            collapsed = _rank_search_results(collapsed, raw_media, query_text)
        page["results"] = collapsed[:page_size]
        page["page_info"]["per_page"] = page_size
    return page


async def search_candidates(
    search: str | None = None,
    genres: list[str] | None = None,
    media_type: str = "ANIME",
    *,
    limit: int = 12,
    sort: list[str] | None = None,
    page: int = 1,
    force_refresh: bool = False,
) -> list[dict[str, Any]]:
    """Fetch real, popular/well-rated AniList titles for recommendation candidates."""

    type_value = normalize_media_type(media_type) or "ANIME"
    search_text = (search or "").strip()
    clean_genres = [g for g in (genres or []) if g in ANILIST_GENRES][:3]
    sort_values = sort or ["POPULARITY_DESC", "SCORE_DESC"]
    page_number = max(1, int(page or 1))
    page_size = max(1, min(int(limit or 12), 24))

    cache_key = (
        "cand:v1:"
        + json.dumps(
            [type_value, search_text.casefold(), clean_genres, sort_values, page_number, page_size],
            separators=(",", ":"),
        )
    )
    variables: dict[str, Any] = {
        "type": type_value,
        "page": page_number,
        "perPage": page_size,
        "sort": sort_values,
    }
    if search_text:
        variables["search"] = search_text
    if clean_genres:
        variables["genre_in"] = clean_genres

    raw = await _graphql(
        CANDIDATE_QUERY,
        variables,
        cache_key=cache_key,
        ttl_seconds=CANDIDATE_TTL_SECONDS,
        force_refresh=force_refresh,
    )
    return _normalize_page(raw.get("Page") or {})["results"]


async def fetch_media_by_id(anilist_id: int, *, force_refresh: bool = False) -> dict[str, Any] | None:
    """Fetch one title's metadata by AniList ID. Returns None when not found."""

    try:
        media_id = int(anilist_id)
    except (TypeError, ValueError):
        raise ValidationError("anilist_id must be an integer.") from None
    if media_id <= 0:
        raise ValidationError("anilist_id must be positive.")

    cache_key = _media_cache_key(media_id)
    try:
        raw = await _graphql(
            MEDIA_BY_ID_QUERY,
            {"id": media_id},
            cache_key=cache_key,
            ttl_seconds=MEDIA_TTL_SECONDS,
            force_refresh=force_refresh,
        )
    except AniListError as exc:
        if exc.code == "anilist_not_found":
            return None
        raise

    media_raw = raw.get("Media")
    if not media_raw:
        return None
    media = normalize_media(media_raw)
    if force_refresh or cache_key:
        # Keep an independently addressable copy so later cache reads can find it.
        if not force_refresh:
            _cache_set(cache_key, {"Media": media_raw}, MEDIA_TTL_SECONDS)
    return media


async def fetch_media_for_entry(anilist_id: int, *, force_refresh: bool = False) -> dict[str, Any] | None:
    """Fetch one title for the list, grouping linked TV anime seasons.

    A TV anime with PREQUEL/SEQUEL seasons becomes one franchise entry whose
    episode total and airing state cover every season. Other titles behave
    like :func:`fetch_media_by_id`.
    """

    try:
        media_id = int(anilist_id)
    except (TypeError, ValueError):
        raise ValidationError("anilist_id must be an integer.") from None
    if media_id <= 0:
        raise ValidationError("anilist_id must be positive.")

    # Older cache entries predate the relations field needed to find seasons.
    cached, _fresh = _cache_get(_media_cache_key(media_id))
    cached_raw = cached.get("Media") if isinstance(cached, dict) else None
    needs_metadata = not isinstance(cached_raw, dict) or "relations" not in cached_raw or (
        cached_raw.get("type") == "MANGA" and "externalLinks" not in cached_raw
    )
    base = await fetch_media_by_id(media_id, force_refresh=force_refresh or needs_metadata)
    if base and base.get("media_type") == "MANGA":
        cached, _fresh = _cache_get(_media_cache_key(media_id))
        raw = cached.get("Media") if isinstance(cached, dict) else None
        if isinstance(raw, dict):
            await _enrich_manga_release(base, raw, force_refresh=force_refresh)
        return base
    if (
        not base
        or base.get("media_type") != "ANIME"
        or base.get("format") not in GROUPABLE_FORMATS
    ):
        return base

    cached, _fresh = _cache_get(_media_cache_key(media_id))
    raw = cached.get("Media") if isinstance(cached, dict) else None
    if not isinstance(raw, dict):
        return base
    raw_media: dict[int, dict[str, Any]] = {media_id: raw}
    await _expand_tv_season_graph(raw_media, force_refresh=force_refresh)
    component = _franchise_component(raw_media, media_id)
    if not component:
        return base
    root, ordered, linked = component
    if _missing_tv_neighbours(raw_media, set(linked)):
        raise AniListError("AniList hasn't returned every linked season yet. Try adding this title again.",
                           code="anilist_incomplete_franchise", status_code=503)
    if len(linked) < 2:
        return base
    aggregated = _aggregate_tv_group(raw_media, ordered, root, linked)
    return aggregated or base


async def fetch_media_by_ids(ids: list[int], *, force_refresh: bool = True) -> dict[int, dict[str, Any]]:
    """Batch-fetch AniList metadata (used by "Refresh AniList Data").

    TV anime titles are returned as aggregated franchise entries, matching the
    grouped search results.
    """

    clean_ids: list[int] = []
    seen: set[int] = set()
    for raw_id in ids:
        try:
            value = int(raw_id)
        except (TypeError, ValueError):
            continue
        if value > 0 and value not in seen:
            seen.add(value)
            clean_ids.append(value)

    raw_media: dict[int, dict[str, Any]] = {}
    batch_size = 25
    for start in range(0, len(clean_ids), batch_size):
        batch = clean_ids[start : start + batch_size]
        raw = await _graphql(
            MEDIA_BY_IDS_QUERY,
            {"ids": batch, "page": 1, "perPage": len(batch)},
            force_refresh=force_refresh,
            stale_on_error=False,
        )
        page = raw.get("Page") or {}
        for item in page.get("media") or []:
            if not item or item.get("id") is None:
                continue
            try:
                mid = int(item["id"])
            except (TypeError, ValueError):
                continue
            raw_media[mid] = item
            _cache_set(_media_cache_key(mid), {"Media": item}, MEDIA_TTL_SECONDS)

    await _expand_tv_season_graph(raw_media, force_refresh=force_refresh)
    neighbours, prequels, alternatives = _franchise_graph(raw_media)
    found: dict[int, dict[str, Any]] = {}
    for mid in clean_ids:
        raw = raw_media.get(mid)
        if not isinstance(raw, dict):
            continue
        try:
            base = normalize_media(raw)
        except Exception:
            continue
        if _is_groupable_anime(raw):
            component = _franchise_component(
                raw_media, mid, neighbours, prequels, alternatives
            )
            if component:
                root, ordered, linked = component
                if _missing_tv_neighbours(raw_media, set(linked)):
                    continue
                if len(linked) >= 2:
                    aggregated = _aggregate_tv_group(raw_media, ordered, root, linked)
                    if aggregated is not None:
                        found[mid] = aggregated
                        continue
        found[mid] = base
    chapter_slots = asyncio.Semaphore(3)

    async def enrich(mid: int, media: dict) -> None:
        async with chapter_slots:
            await _enrich_manga_release(media, raw_media[mid], force_refresh=force_refresh)

    await asyncio.gather(*(enrich(mid, media) for mid, media in found.items() if media["media_type"] == "MANGA"))
    return found
