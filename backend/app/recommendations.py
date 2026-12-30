"""Two-stage, grounded recommendation pipeline powered by the active Ollama model.

1. The model reads the user's top/bottom rankings, liked/disliked notes and mood
   and proposes AniList search plans (keywords + genres + media type).
2. The backend fetches real, unseen candidates from AniList GraphQL (filtering
   out everything already in ``media_entries``).
3. The model ranks those exact candidates and writes 1-2 personalized sentences
   ("Why you'll like this") referencing real ranks and notes.

Results are cached in ``recommendations_cache``; nothing is saved unless the
whole pipeline succeeds.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, AsyncIterator, Callable

import httpx

from . import anilist, entries as entries_service, ollama_client
from .db import db_session, read_session, utc_now_iso
from .errors import AniListError, AppError, OllamaError, ValidationError
from .settings import read_settings

logger = logging.getLogger("anime_tracker.recommendations")

MAX_CANDIDATES = 16
MAX_PICKS = 4
MAX_PICKS_BOTH = 5
MAX_REASON_CHARS = 460


def _ndjson(event: dict[str, Any]) -> str:
    return json.dumps(event, ensure_ascii=False, default=str) + "\n"


# ---------------------------------------------------------------------------
# Cached recommendations
# ---------------------------------------------------------------------------


def list_recommendations() -> dict[str, Any]:
    with read_session() as conn:
        rows = conn.execute(
            "SELECT * FROM recommendations_cache ORDER BY id ASC"
        ).fetchall()
        existing_ids = {
            int(row["anilist_id"])
            for row in conn.execute(
                "SELECT anilist_id FROM media_entries WHERE anilist_id IS NOT NULL"
            ).fetchall()
        }
    recommendations: list[dict[str, Any]] = []
    for row in rows:
        try:
            genres = json.loads(row["genres"] or "[]")
        except (TypeError, ValueError):
            genres = []
        recommendations.append(
            {
                "anilist_id": row["anilist_id"],
                "title": row["title"],
                "cover_image": row["cover_image"] or "",
                "reason": row["reason"],
                "media_type": row["media_type"],
                "genres": genres if isinstance(genres, list) else [],
                "status": row["status"],
                "total_units": row["total_units"],
                "created_at": row["created_at"],
                "added": int(row["anilist_id"]) in existing_ids,
            }
        )
    return {
        "recommendations": recommendations,
        "generated_at": rows[0]["created_at"] if rows else None,
    }


def _save_recommendations(picks: list[tuple[dict[str, Any], str]], created_at: str) -> None:
    with db_session() as conn:
        conn.execute("DELETE FROM recommendations_cache")
        for media, reason in picks:
            conn.execute(
                """
                INSERT INTO recommendations_cache
                    (anilist_id, title, cover_image, reason, media_type, genres, status, total_units, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(media["anilist_id"]),
                    media["title"],
                    media.get("cover_image") or "",
                    reason,
                    media["media_type"],
                    json.dumps(media.get("genres") or [], ensure_ascii=False),
                    media.get("status"),
                    media.get("total_units"),
                    created_at,
                ),
            )


# ---------------------------------------------------------------------------
# Taste profile
# ---------------------------------------------------------------------------


def _title_key(title: str) -> str:
    return " ".join(str(title or "").casefold().split())


def _short(text: Any, limit: int) -> str:
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(value) > limit:
        value = value[: limit - 1].rstrip() + "…"
    return value


def _entry_line(entry: dict[str, Any], show_category: bool = False) -> str:
    units = "chapters" if entry["media_type"] == "MANGA" else "episodes"
    total = entry.get("total_units")
    progress_text = f"{entry['progress']}/{total}" if total is not None else str(entry["progress"])
    genres = ", ".join(entry.get("genres") or []) or "none listed"
    category = entry.get("category")
    prefix = f"[{category}] " if show_category and category else ""
    line = (
        f"{prefix}#{entry['rank_position']} {entry['title']} — {entry['media_type']}, {entry['status']}, "
        f"progress {progress_text} {units}, genres: {genres}"
    )
    if entry.get("liked_notes"):
        line += f"\n   Liked: {_short(entry['liked_notes'], 320)}"
    if entry.get("disliked_notes"):
        line += f"\n   Disliked: {_short(entry['disliked_notes'], 320)}"
    return line


def build_profile(entries: list[dict[str, Any]], romance_mode: bool = False) -> dict[str, Any]:
    existing_ids = {int(entry["anilist_id"]) for entry in entries if entry.get("anilist_id") is not None}
    existing_titles = {_title_key(entry["title"]) for entry in entries}

    top: list[dict[str, Any]] = []
    bottom: list[dict[str, Any]] = []
    lines: list[str] = []
    if not entries:
        lines.append("The user has no ranked entries yet. Do not invent favorites, ranks or notes.")
    elif not romance_mode:
        top = entries[:5]
        top_ids = {entry["id"] for entry in top}
        bottom = [entry for entry in entries[-5:] if entry["id"] not in top_ids]
        lines.append(f"TOP-RANKED ENTRIES ({len(entries)} total; #1 is their favorite):")
        lines.extend(_entry_line(entry) for entry in top)
        if bottom:
            lines.append("")
            lines.append("BOTTOM-RANKED ENTRIES (lowest in their ranking):")
            lines.extend(_entry_line(entry) for entry in bottom)
        lines.append("")
        lines.append("ALL TITLES ALREADY IN THEIR LIST (never recommend these):")
        lines.append(", ".join(entry["title"] for entry in entries[:120]))
    else:
        # Two independent rankings: Romance and Non-Romance. Never compare
        # ranks across them; present each list separately.
        buckets = (
            ("NON_ROMANCE", "NON-ROMANCE RANKING", [e for e in entries if e.get("category") != "ROMANCE"]),
            ("ROMANCE", "ROMANCE RANKING", [e for e in entries if e.get("category") == "ROMANCE"]),
        )
        for _, heading, group in buckets:
            if not group:
                continue
            group_top = group[:3]
            group_top_ids = {entry["id"] for entry in group_top}
            group_bottom = [entry for entry in group[-3:] if entry["id"] not in group_top_ids]
            top.extend(group_top)
            bottom.extend(group_bottom)
            lines.append(f"{heading} ({len(group)} total; #1 is their favorite in this list):")
            lines.extend(_entry_line(entry, show_category=True) for entry in group_top)
            if group_bottom:
                lines.append("LOWEST IN THIS LIST:")
                lines.extend(_entry_line(entry, show_category=True) for entry in group_bottom)
            lines.append("")
        lines.append(
            "Note: ranks are per list. Romance and Non-Romance titles are never compared against each other."
        )
        lines.append("")
        lines.append("ALL TITLES ALREADY IN THEIR LIST (never recommend these):")
        lines.append(", ".join(entry["title"] for entry in entries[:120]))

    return {
        "entries": entries,
        "top": top,
        "bottom": bottom,
        "existing_ids": existing_ids,
        "existing_titles": existing_titles,
        "text": "\n".join(lines),
        "has_entries": bool(entries),
    }


# ---------------------------------------------------------------------------
# JSON schemas and prompt helpers
# ---------------------------------------------------------------------------


PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "queries": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "search": {
                        "type": "string",
                        "description": "Optional AniList keyword search such as a theme ('time loop', 'cooking'). Use an empty string to browse only by genres.",
                    },
                    "genres": {
                        "type": "array",
                        "items": {"type": "string", "enum": anilist.ANILIST_GENRES},
                        "description": "One to three AniList genres. May be empty if search is set.",
                    },
                    "media_type": {"type": "string", "enum": ["ANIME", "MANGA"]},
                },
                "required": ["search", "genres", "media_type"],
            },
        }
    },
    "required": ["queries"],
}

RANK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "recommendations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "anilist_id": {"type": "integer"},
                    "reason": {
                        "type": "string",
                        "description": "1-2 sentences titled 'Why you'll like this', referencing the user's real ranks and notes, or their mood if they have no entries.",
                    },
                },
                "required": ["anilist_id", "reason"],
            },
        }
    },
    "required": ["recommendations"],
}

_GENRE_LOOKUP = {genre.casefold(): genre for genre in anilist.ANILIST_GENRES}


def _mood_clause(mood: str) -> str:
    if mood:
        return f'The user\'s extra mood/request: "{mood}".'
    return "The user did not add an extra mood; aim for variety that gently stretches their taste."


def _filter_label(media_filter: str) -> str:
    return {"ANIME": "Anime only", "MANGA": "Manga only", "BOTH": "Both anime and manga"}[media_filter]


def _allowed_types(media_filter: str) -> list[str]:
    if media_filter == "ANIME":
        return ["ANIME"]
    if media_filter == "MANGA":
        return ["MANGA"]
    return ["ANIME", "MANGA"]


def _fallback_plans(media_filter: str, mood: str) -> list[dict[str, Any]]:
    seeds = [
        ("", ["Drama", "Fantasy"]),
        ("", ["Action", "Adventure"]),
        ("psychological thriller", []),
        ("", ["Mystery", "Supernatural"]),
        ("", ["Comedy", "Slice of Life"]),
        ("", ["Sci-Fi", "Psychological"]),
    ]
    if mood and not re.search(r"[^\w\s]", mood):
        seeds.insert(2, (mood[:48], []))
    types = _allowed_types(media_filter)
    plans: list[dict[str, Any]] = []
    for index, (search, genres) in enumerate(seeds):
        media_type = types[index % len(types)]
        if media_filter == "BOTH":
            # Alternate cleanly starting with anime, and add both at the front.
            media_type = "ANIME" if index % 2 == 0 else "MANGA"
        plans.append({"search": search, "genres": list(genres), "media_type": media_type})
    return plans


def _extract_plans(parsed: Any, media_filter: str, mood: str) -> list[dict[str, Any]]:
    raw_queries = parsed.get("queries") if isinstance(parsed, dict) else parsed
    if not isinstance(raw_queries, list) or not raw_queries:
        raise ValueError("expected a non-empty 'queries' array")

    allowed = set(_allowed_types(media_filter))
    plans: list[dict[str, Any]] = []
    seen: set[tuple[str, tuple[str, ...], str]] = set()

    for item in raw_queries:
        if not isinstance(item, dict):
            continue
        raw_search = item.get("search")
        search = _short(raw_search, 64) if isinstance(raw_search, str) else ""
        if search.lower() in ("none", "null"):
            search = ""

        raw_genres = item.get("genres") if isinstance(item.get("genres"), list) else []
        genres: list[str] = []
        for genre in raw_genres:
            canonical = _GENRE_LOOKUP.get(str(genre).strip().casefold())
            if canonical and canonical not in genres:
                genres.append(canonical)
        genres = genres[:3]

        media_type = str(item.get("media_type") or "").strip().upper()
        if media_type not in allowed:
            media_type = _allowed_types(media_filter)[len(plans) % len(allowed)]
        if not search and not genres:
            continue

        key = (search.casefold(), tuple(sorted(genres)), media_type)
        if key in seen:
            continue
        seen.add(key)
        plans.append({"search": search, "genres": genres, "media_type": media_type})

    if not plans:
        raise ValueError("no usable search plans (each needs a search term or AniList genre)")

    # Keep a diverse set and make sure "Both" covers both media types.
    if media_filter == "BOTH":
        present = {plan["media_type"] for plan in plans}
        for missing in ("ANIME", "MANGA"):
            if missing not in present:
                plans.append({"search": "", "genres": ["Drama", "Fantasy"], "media_type": missing})

    for fallback in _fallback_plans(media_filter, mood):
        if len(plans) >= 4:
            break
        key = (fallback["search"].casefold(), tuple(sorted(fallback["genres"])), fallback["media_type"])
        if key not in seen:
            seen.add(key)
            plans.append(fallback)

    return plans[:6]


async def _ask_json_model(
    client: httpx.AsyncClient,
    *,
    model: str,
    messages: list[dict[str, str]],
    schema: dict[str, Any],
    settings: dict[str, Any],
    validator: Callable[[Any], Any],
    temperature: float,
) -> Any:
    """Call Ollama with a JSON schema, retrying once if parsing/validation fails."""

    current_messages = list(messages)
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            parsed = await ollama_client.json_chat(
                client,
                model=model,
                messages=current_messages,
                format_schema=schema,
                settings=settings,
                temperature=temperature,
            )
            return validator(parsed)
        except ValueError as exc:
            last_error = exc
            current_messages = [
                *messages,
                {
                    "role": "user",
                    "content": (
                        f"Your previous reply could not be used ({exc}). "
                        "Reply again with ONLY valid JSON that follows the required schema."
                    ),
                },
            ]
    raise ValueError(str(last_error or "invalid JSON"))


# ---------------------------------------------------------------------------
# Candidate gathering
# ---------------------------------------------------------------------------


def _candidate_allowed(media: dict[str, Any], media_filter: str, profile: dict[str, Any]) -> bool:
    if media.get("media_type") not in _allowed_types(media_filter):
        return False
    if int(media["anilist_id"]) in profile["existing_ids"]:
        return False
    if _title_key(media["title"]) in profile["existing_titles"]:
        return False
    if str(media.get("format") or "").upper() == "MUSIC":
        return False
    return True


async def _lookup_plan(plan: dict[str, Any]) -> list[dict[str, Any]]:
    search = plan.get("search") or None
    genres = plan.get("genres") or []
    media_type = plan["media_type"]
    results = await anilist.search_candidates(search, genres, media_type, limit=8)
    if len(results) < 3 and search and genres:
        # A too-specific keyword search fell through; widen to genre browsing.
        wider = await anilist.search_candidates(None, genres, media_type, limit=8)
        merged: dict[int, dict[str, Any]] = {int(item["anilist_id"]): item for item in results}
        for item in wider:
            merged.setdefault(int(item["anilist_id"]), item)
        results = list(merged.values())
    if not results and (search or genres):
        wider = await anilist.search_candidates(None, [], media_type, limit=8, sort=["SCORE_DESC", "POPULARITY_DESC"])
        results = wider
    return results


async def _gather_candidates(
    plans: list[dict[str, Any]],
    media_filter: str,
    profile: dict[str, Any],
) -> list[dict[str, Any]]:
    """Fetch candidates for each plan, filter seen titles, and diversify."""

    plan_results: list[list[dict[str, Any]]] = []
    last_error: AniListError | None = None
    for plan in plans:
        try:
            raw_items = await _lookup_plan(plan)
        except AniListError as exc:
            last_error = exc
            continue
        allowed_items = [item for item in raw_items if _candidate_allowed(item, media_filter, profile)]
        if allowed_items:
            plan_results.append(allowed_items)

    # Fallback: still-unseen, highly rated popular titles for each allowed type.
    allowed_types = _allowed_types(media_filter)
    existing_count = sum(len(items) for items in plan_results)
    if existing_count < 8:
        for media_type in allowed_types:
            try:
                raw_items = await anilist.search_candidates(
                    None, [], media_type, limit=10, sort=["SCORE_DESC", "POPULARITY_DESC"]
                )
            except AniListError as exc:
                last_error = exc
                continue
            allowed_items = [item for item in raw_items if _candidate_allowed(item, media_filter, profile)]
            if allowed_items:
                plan_results.append(allowed_items)

    if not plan_results:
        if last_error:
            raise last_error
        return []

    # Round-robin merge so every search plan contributes to the shortlist.
    candidates: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    cursors = [0] * len(plan_results)
    while len(candidates) < MAX_CANDIDATES:
        progressed = False
        for index, items in enumerate(plan_results):
            while cursors[index] < len(items) and int(items[cursors[index]]["anilist_id"]) in seen_ids:
                cursors[index] += 1
            if cursors[index] < len(items):
                item = items[cursors[index]]
                cursors[index] += 1
                seen_ids.add(int(item["anilist_id"]))
                candidates.append(item)
                progressed = True
                if len(candidates) >= MAX_CANDIDATES:
                    break
        if not progressed:
            break
    return candidates


# ---------------------------------------------------------------------------
# Ranking + reasons
# ---------------------------------------------------------------------------


def _units_text(media: dict[str, Any]) -> str:
    total = media.get("total_units")
    if media["media_type"] == "ANIME":
        return f"{total} episodes" if total else "episode count not yet announced"
    return f"{total} chapters" if total else "chapter count not listed"


def _candidate_block(candidate: dict[str, Any], index: int) -> str:
    genres = ", ".join(candidate.get("genres") or []) or "none listed"
    score = candidate.get("average_score")
    score_text = f"{score}%" if score else "not yet scored"
    year = candidate.get("season_year")
    description = candidate.get("description") or "No synopsis available."
    lines = [
        f"CANDIDATE {index}",
        f"AniList ID: {candidate['anilist_id']}",
        f"Title: {candidate['title']}",
        f"Type: {candidate['media_type']} | Format: {candidate.get('format') or 'unknown'} | Status: {candidate.get('status')}"
        + (f" | Year: {year}" if year else ""),
        f"Length: {_units_text(candidate)} | Community score: {score_text}",
        f"Genres: {genres}",
        f"Synopsis: {description}",
    ]
    return "\n".join(lines)


def _clean_reason(reason: Any) -> str:
    text = re.sub(r"\s+", " ", str(reason or "")).strip()
    text = re.sub(r"^[-*•]\s*", "", text)
    text = text.strip().strip('"').strip()
    if len(text) > MAX_REASON_CHARS:
        cut = text[:MAX_REASON_CHARS]
        sentence_end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        if sentence_end > 160:
            cut = cut[: sentence_end + 1]
        else:
            space = cut.rfind(" ")
            cut = (cut[:space] if space > 160 else cut).rstrip(" ,;:") + "…"
        text = cut
    return text


def _extract_picks(parsed: Any, candidate_by_id: dict[int, dict[str, Any]], max_picks: int) -> list[tuple[int, str]]:
    raw = parsed.get("recommendations") if isinstance(parsed, dict) else parsed
    if not isinstance(raw, list):
        raise ValueError("expected a 'recommendations' array")
    picks: list[tuple[int, str]] = []
    seen: set[int] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            anilist_id = int(item.get("anilist_id"))
        except (TypeError, ValueError):
            continue
        if anilist_id not in candidate_by_id or anilist_id in seen:
            continue
        reason = _clean_reason(item.get("reason"))
        if len(reason) < 15:
            continue
        seen.add(anilist_id)
        picks.append((anilist_id, reason))
    minimum = min(3, len(candidate_by_id))
    if len(picks) < minimum:
        raise ValueError(f"only {len(picks)} valid candidate picks; at least {minimum} required")
    return picks[:max_picks]


def _fallback_reason(media: dict[str, Any], profile: dict[str, Any], mood: str) -> str:
    """Deterministic, grounded reason used only when the model returns unusable JSON."""

    mood_text = _short(mood, 90) if mood else "your taste"
    media_genres = media.get("genres") or []
    top_entries = profile.get("top") or []
    shared_entry: dict[str, Any] | None = None
    shared_genre: str | None = None
    for entry in top_entries:
        overlap = [g for g in media_genres if g in (entry.get("genres") or [])]
        if overlap:
            shared_entry = entry
            shared_genre = overlap[0]
            break

    score = media.get("average_score")
    score_sentence = f" It holds a {score}% AniList community score." if score else ""
    units = _units_text(media)
    if shared_entry:
        liked = _short(shared_entry.get("liked_notes"), 110).rstrip(" .")
        if liked:
            first = (
                f"You ranked {shared_entry['title']} at #{shared_entry['rank_position']} and noted you liked "
                f"“{liked}”, so this {media['media_type'].lower()} should hit a similar note."
            )
        else:
            first = (
                f"This {media['media_type'].lower()} shares the {shared_genre} appeal of your "
                f"#{shared_entry['rank_position']} favorite, {shared_entry['title']}."
            )
        second = f" It has {units}, a {shared_genre} core and fits your ask for {mood_text}.{score_sentence}"
    elif top_entries:
        favorite = top_entries[0]
        genre_text = ", ".join(media_genres[:2]) or "its premise"
        first = (
            f"Since {favorite['title']} sits at your #{favorite['rank_position']}, this well-regarded pick "
            f"is a chance to stretch that taste through {genre_text}."
        )
        second = f" It runs {units} and matches your ask for {mood_text}.{score_sentence}"
    else:
        genre_text = ", ".join(media_genres[:2]) or "its premise"
        first = f"A well-regarded {media['media_type'].lower()} built around {genre_text}."
        second = f" It runs {units} and lines up with your request for {mood_text}.{score_sentence}"
    return _clean_reason(first + second)


def _score_key(media: dict[str, Any]) -> tuple[float, float]:
    return (float(media.get("average_score") or 0), float(media.get("popularity") or 0))


def _finalize_picks(
    raw_picks: list[tuple[int, str]],
    candidates: list[dict[str, Any]],
    candidate_by_id: dict[int, dict[str, Any]],
    *,
    profile: dict[str, Any],
    mood: str,
    media_filter: str,
) -> list[tuple[int, str]]:
    max_picks = MAX_PICKS_BOTH if media_filter == "BOTH" else MAX_PICKS
    target = min(max_picks, len(candidates))
    desired_min = min(4, target)

    picks: list[tuple[int, str]] = []
    seen: set[int] = set()
    for anilist_id, reason in raw_picks:
        if anilist_id in candidate_by_id and anilist_id not in seen and len(picks) < max_picks:
            seen.add(anilist_id)
            picks.append((anilist_id, reason))

    ranked_candidates = sorted(candidates, key=_score_key, reverse=True)

    def add_candidate(media: dict[str, Any]) -> None:
        anilist_id = int(media["anilist_id"])
        if anilist_id in seen:
            return
        seen.add(anilist_id)
        picks.append((anilist_id, _fallback_reason(media, profile, mood)))

    # Make sure "Both" includes at least one anime and one manga when possible.
    if media_filter == "BOTH":
        for missing in ("ANIME", "MANGA"):
            if any(candidate_by_id[aid]["media_type"] == missing for aid, _ in picks):
                continue
            replacement = next(
                (
                    media
                    for media in ranked_candidates
                    if media["media_type"] == missing and int(media["anilist_id"]) not in seen
                ),
                None,
            )
            if not replacement:
                continue
            if len(picks) >= max_picks:
                # Drop the lowest-typed duplicate if we already have too many.
                for index in range(len(picks) - 1, -1, -1):
                    if candidate_by_id[picks[index][0]]["media_type"] != missing:
                        seen.discard(picks[index][0])
                        picks.pop(index)
                        break
            add_candidate(replacement)

    # If the model gave too few valid picks, fill deterministically from real candidates.
    for media in ranked_candidates:
        if len(picks) >= desired_min:
            break
        add_candidate(media)

    return picks[:max_picks]


# ---------------------------------------------------------------------------
# Generation pipeline
# ---------------------------------------------------------------------------


def _normalize_media_filter(value: Any) -> str:
    text = str(value or "BOTH").strip().upper()
    if text in ("ANIME", "ANIME_ONLY"):
        return "ANIME"
    if text in ("MANGA", "MANGA_ONLY"):
        return "MANGA"
    if text in ("BOTH", "ALL", "ANY", ""):
        return "BOTH"
    raise ValidationError("media_type filter must be ANIME, MANGA, or BOTH.")


async def generate_recommendations_stream(
    media_filter: Any = "BOTH",
    mood_prompt: str | None = None,
    requested_model: str | None = None,
) -> AsyncIterator[str]:
    """Yield progress events and finally the saved recommendations (NDJSON)."""

    try:
        filter_value = _normalize_media_filter(media_filter)
    except ValidationError as exc:
        yield _ndjson({"type": "error", "code": exc.code, "message": exc.message})
        return

    mood = _short(mood_prompt, 500)
    try:
        with read_session() as conn:
            settings = read_settings(conn)
            romance_mode = entries_service.romance_category_enabled(conn)
    except Exception as exc:
        yield _ndjson({"type": "error", "code": "db_error", "message": f"Could not read local settings: {exc}"})
        return

    model = str(requested_model or settings["default_model"]).strip() or settings["default_model"]

    try:
        yield _ndjson({"type": "progress", "stage": "profile", "message": "Reading your rankings and notes…"})
        entries = await asyncio.to_thread(entries_service.list_entries)
        profile = build_profile(entries, romance_mode=romance_mode)

        plan_messages = [
            {
                "role": "system",
                "content": (
                    "You are an expert anime and manga recommendation planner. "
                    "You design diverse AniList search plans that help discover titles the user has NOT seen. "
                    "Return JSON only, matching the schema: search queries/themes, AniList genres and media types. "
                    "Never put a specific existing title from the user's list into a search plan."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Recommendation request\n"
                    f"Media filter: {_filter_label(filter_value)}\n"
                    f"{_mood_clause(mood)}\n\n"
                    f"USER TASTE PROFILE\n{profile['text']}\n\n"
                    f"Allowed AniList genres: {', '.join(anilist.ANILIST_GENRES)}\n\n"
                    "TASK\n"
                    "Create 4 or 5 diverse search plans to discover unseen titles for this user.\n"
                    "- Each plan needs 'search' (an optional theme/keyword; use \"\" for genre browsing), "
                    "'genres' (0-3 from the allowed list), and 'media_type' (ANIME or MANGA).\n"
                    "- Most plans should be genre-led with an empty search, because anime titles rarely contain mood words.\n"
                    "- Use 1-2 short thematic keyword searches when the mood suggests a theme (e.g. 'time loop', 'cooking', 'survival game').\n"
                    "- Respect the media filter and the mood, and aim for variety across genres and tones.\n"
                    + (
                        "- Since both anime and manga are allowed, include plans for BOTH media types.\n"
                        if filter_value == "BOTH"
                        else f"- Every plan must have media_type {filter_value}.\n"
                    )
                    + "- Do not name specific existing titles or recommend sequels of titles already in the list."
                ),
            },
        ]

        async with httpx.AsyncClient(timeout=ollama_client.DEFAULT_TIMEOUT) as client:
            yield _ndjson(
                {
                    "type": "progress",
                    "stage": "planning",
                    "message": f"Asking {model} for search angles…",
                }
            )
            try:
                plans = await _ask_json_model(
                    client,
                    model=model,
                    messages=plan_messages,
                    schema=PLAN_SCHEMA,
                    settings=settings,
                    validator=lambda parsed: _extract_plans(parsed, filter_value, mood),
                    temperature=0.6,
                )
            except ValueError as exc:
                logger.warning("Plan JSON was unusable (%s); using fallback plans", exc)
                plans = _fallback_plans(filter_value, mood)[:5]

            yield _ndjson(
                {
                    "type": "progress",
                    "stage": "searching",
                    "message": f"Finding unseen titles on AniList ({len(plans)} search angles)…",
                }
            )
            candidates = await _gather_candidates(plans, filter_value, profile)
            if not candidates:
                yield _ndjson(
                    {
                        "type": "error",
                        "code": "no_candidates",
                        "message": (
                            "AniList didn't return any unseen candidates for those search angles. "
                            "Try a broader mood or regenerate."
                        ),
                    }
                )
                return

            candidate_by_id = {int(item["anilist_id"]): item for item in candidates}
            yield _ndjson(
                {
                    "type": "progress",
                    "stage": "shortlisting",
                    "message": f"Shortlisted {len(candidates)} unseen candidates. Ranking them with {model}…",
                }
            )

            max_picks = MAX_PICKS_BOTH if filter_value == "BOTH" else MAX_PICKS
            candidate_blocks = "\n\n".join(
                _candidate_block(item, index) for index, item in enumerate(candidates, start=1)
            )
            count_instruction = (
                f"Pick the {max_picks} best candidates (at most {max_picks}), including at least one anime and one manga."
                if filter_value == "BOTH"
                else f"Pick the {max_picks} best candidates (at most {max_picks})."
            )
            rank_messages = [
                {
                    "role": "system",
                    "content": (
                        "You are a discerning, personal anime and manga curator. "
                        "You ground every recommendation in the user's real tracker data and in the candidate list. "
                        "You never invent titles, AniList IDs, ranks, notes or facts. Return JSON only, matching the schema."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Recommendation request\n"
                        f"Media filter: {_filter_label(filter_value)}\n"
                        f"{_mood_clause(mood)}\n\n"
                        f"USER TASTE PROFILE\n{profile['text']}\n\n"
                        f"CANDIDATES (the ONLY titles you may choose from)\n{candidate_blocks}\n\n"
                        f"TASK\n"
                        f"{count_instruction}\n"
                        "For each chosen candidate, write a 1-2 sentence 'Why you'll like this' reason.\n"
                        "Rules for every reason:\n"
                        "- Use only anilist_id values listed under CANDIDATES. Never invent an ID or a title.\n"
                        "- Make it specific to this user: reference real ranked entries by rank and title "
                        "(for example '#2 Frieren') and/or what they actually wrote in liked_notes or disliked_notes. "
                        "Quote or paraphrase their notes accurately and never invent them.\n"
                        "- If the user has no ranked entries yet, do NOT pretend they do; tie the reason to their stated mood, "
                        "the candidate's real genres, length and synopsis instead.\n"
                        "- Respect the mood, especially length requests like 'short' (check Length) and tone.\n"
                        "- You may mention how a pick compares to something they disliked if relevant, without being negative.\n"
                        "- No spoilers. No generic filler like 'you will love the characters'. Do not mention AniList IDs in the reason."
                    ),
                },
            ]

            raw_picks: list[tuple[int, str]] = []
            try:
                raw_picks = await _ask_json_model(
                    client,
                    model=model,
                    messages=rank_messages,
                    schema=RANK_SCHEMA,
                    settings=settings,
                    validator=lambda parsed: _extract_picks(parsed, candidate_by_id, max_picks),
                    temperature=0.5,
                )
            except ValueError as exc:
                logger.warning("Ranking JSON was unusable (%s); using grounded fallback reasons", exc)
                raw_picks = []

        picks = _finalize_picks(
            raw_picks,
            candidates,
            candidate_by_id,
            profile=profile,
            mood=mood,
            media_filter=filter_value,
        )
        if not picks:
            yield _ndjson(
                {
                    "type": "error",
                    "code": "no_picks",
                    "message": "No recommendations could be selected. Try regenerating.",
                }
            )
            return

        created_at = utc_now_iso()
        media_picks = [(candidate_by_id[anilist_id], reason) for anilist_id, reason in picks]
        await asyncio.to_thread(_save_recommendations, media_picks, created_at)
        saved = await asyncio.to_thread(list_recommendations)
        yield _ndjson(
            {
                "type": "done",
                "recommendations": saved["recommendations"],
                "generated_at": saved["generated_at"],
                "model_used": model,
            }
        )
    except OllamaError as exc:
        yield _ndjson({"type": "error", "code": exc.code, "message": exc.message})
    except AniListError as exc:
        yield _ndjson({"type": "error", "code": exc.code, "message": exc.message})
    except AppError as exc:
        yield _ndjson({"type": "error", "code": exc.code, "message": exc.message})
    except asyncio.CancelledError:
        raise
    except Exception:  # pragma: no cover
        logger.exception("Recommendation generation failed")
        yield _ndjson(
            {
                "type": "error",
                "code": "internal_error",
                "message": "Something went wrong while generating recommendations. Check the backend logs and try again.",
            }
        )
