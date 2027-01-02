"""FastAPI application for the local-first Anime Tracker."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from . import (
    __version__,
    anilist,
    chat,
    config,
    entries,
    mobile,
    models as model_catalog,
    ollama_client,
    ollama_service,
    recommendations,
    tracking,
    updates,
)
from .db import db_path, db_session, init_db, read_session, utc_now_iso
from .errors import AppError, NotFoundError, OllamaError, ValidationError
from .schemas import (
    ChatRequest,
    EntryCreate,
    EntryUpdate,
    MobileFeatureRequest,
    ModelPullRequest,
    OnboardingCompleteRequest,
    RecommendationRequest,
    SettingsUpdate,
    SwitchModelRequest,
    TrackingFeatureRequest,
    TrackingLinkRequest,
    TrackingObserveRequest,
    TrackingOpenRequest,
    UnloadRequest,
    UpdateDismissRequest,
    UpdateInstallRequest,
)
from .settings import get_setting, read_settings, set_setting, write_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("anime_tracker")

STREAM_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",
    "Connection": "keep-alive",
}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    # Repair any gaps/duplicates left by a crash so the ranking is always 1..N.
    try:
        with db_session() as conn:
            entries.normalize_ranks(conn)
            entries.update_cached_anime_titles(conn)
        tracking.repair_dirty_entry_titles()
    except Exception:  # pragma: no cover
        logger.exception("Could not update saved rankings or anime titles at startup")
    try:
        mobile.sync_listener()
    except Exception:
        logger.exception("Could not start the phone tracking listener")
    try:
        mobile.schedule_startup_metadata_repair()
    except Exception:  # pragma: no cover
        logger.exception("Could not schedule startup metadata repair")
    logger.info("Anime Tracker API ready · SQLite: %s", db_path())
    try:
        yield
    finally:
        try:
            mobile.stop_listener()
        except Exception:
            logger.exception("Could not stop the phone tracking listener")
        await anilist.close_client()


app = FastAPI(
    title="Anime Tracker API",
    version=__version__,
    description="Local-first anime & manga tracker with local Ollama tool calling and AniList data.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------


@app.exception_handler(AppError)
async def app_error_handler(_request: Request, exc: AppError):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail(), "error": exc.message, "code": exc.code},
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_request: Request, exc: RequestValidationError):
    errors = exc.errors()
    message = "Invalid request."
    if errors:
        first = errors[0]
        location = ".".join(str(part) for part in first.get("loc", ()) if part != "body")
        raw_message = str(first.get("msg", "Invalid value"))
        if raw_message.startswith("Value error, "):
            raw_message = raw_message[len("Value error, ") :]
        message = f"{location}: {raw_message}" if location else raw_message
    return JSONResponse(
        status_code=422,
        content={"detail": {"code": "validation_error", "message": message, "error": message}},
    )


# ---------------------------------------------------------------------------
# Health / settings / stats / export
# ---------------------------------------------------------------------------


@app.get("/api/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "app": config.APP_NAME,
        "version": __version__,
        "time": utc_now_iso(),
        "database": db_path().name,
        "database_path": str(db_path()),
        "ollama_url": config.OLLAMA_URL,
        "packaged": config.is_frozen(),
        "can_self_update": config.can_self_update(),
        "ui_bundled": config.frontend_dist_dir() is not None,
    }


@app.get("/api/stats")
async def stats() -> dict[str, Any]:
    all_entries = entries.list_entries()
    active = [entry for entry in all_entries if entries.is_active_entry(entry)]
    categories = dict.fromkeys(entries.CATEGORY_ORDER, 0)
    for entry in all_entries:
        category = entry["ranking_category"] or entry["category"]
        categories[category] = categories.get(category, 0) + 1
    return {
        "entries": len(all_entries),
        "active": len(active),
        "anime": sum(1 for entry in all_entries if entry["media_type"] == "ANIME"),
        "manga": sum(1 for entry in all_entries if entry["media_type"] == "MANGA"),
        "ranked": sum(1 for entry in all_entries if entry["rank_position"] is not None),
        "categories": categories,
    }


@app.get("/api/settings")
async def get_settings() -> dict[str, Any]:
    with read_session() as conn:
        return read_settings(conn)


@app.put("/api/settings")
async def put_settings(payload: SettingsUpdate) -> dict[str, Any]:
    updates = payload.model_dump(exclude_unset=True)
    updates = {key: value for key, value in updates.items() if value is not None}
    with db_session() as conn:
        current = read_settings(conn)
        updated = write_settings(conn, current, updates)
        if bool(updated.get("romance_category")) != bool(current.get("romance_category")):
            entries.apply_romance_mode(conn, bool(updated.get("romance_category")))
        elif updated["romance_category"] and updated["separate_media_rankings"] != current["separate_media_rankings"]:
            entries.normalize_ranks(conn)
    return updated


@app.get("/api/export")
async def export_data() -> JSONResponse:
    with read_session() as conn:
        settings = read_settings(conn)
        options = entries.ranking_options(conn)
        raw_entries = conn.execute(
            "SELECT * FROM media_entries ORDER BY (rank_position IS NULL), rank_position ASC, id ASC"
        ).fetchall()
        raw_messages = conn.execute("SELECT * FROM chat_messages ORDER BY id ASC").fetchall()
        raw_recs = conn.execute("SELECT * FROM recommendations_cache ORDER BY id ASC").fetchall()
        cache_count = conn.execute("SELECT COUNT(*) AS count FROM anilist_cache").fetchone()["count"]

    export_entries = [entries.row_to_entry(row, **options) for row in raw_entries]
    export_messages = [chat._row_to_message(row) for row in raw_messages]

    export_recs: list[dict[str, Any]] = []
    for row in raw_recs:
        try:
            import json

            genres = json.loads(row["genres"] or "[]")
        except (TypeError, ValueError):
            genres = []
        export_recs.append(
            {
                "anilist_id": row["anilist_id"],
                "title": row["title"],
                "cover_image": row["cover_image"],
                "reason": row["reason"],
                "media_type": row["media_type"],
                "genres": genres,
                "status": row["status"],
                "total_units": row["total_units"],
                "created_at": row["created_at"],
            }
        )

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    payload = {
        "app": config.APP_NAME,
        "version": __version__,
        "exported_at": utc_now_iso(),
        "settings": settings,
        "media_entries": export_entries,
        "chat_messages": export_messages,
        "recommendations_cache": export_recs,
        "counts": {
            "media_entries": len(export_entries),
            "chat_messages": len(export_messages),
            "recommendations": len(export_recs),
            "anilist_cache_entries": cache_count,
        },
    }
    return JSONResponse(
        content=payload,
        headers={
            "Content-Disposition": f'attachment; filename="anime-tracker-backup-{stamp}.json"',
            "Cache-Control": "no-store",
        },
    )


# ---------------------------------------------------------------------------
# Ollama discovery + VRAM control
# ---------------------------------------------------------------------------


@app.get("/api/ollama/tags")
async def ollama_tags() -> dict[str, Any]:
    return await ollama_client.fetch_tags()


@app.get("/api/ollama/ps")
async def ollama_ps() -> dict[str, Any]:
    return await ollama_client.fetch_ps()


@app.post("/api/ollama/switch")
async def ollama_switch(payload: SwitchModelRequest) -> dict[str, Any]:
    with read_session() as conn:
        settings = read_settings(conn)
    target = payload.model.strip()
    return await ollama_client.switch_active_model(target, int(settings["num_ctx"]))


@app.post("/api/ollama/unload")
async def ollama_unload(payload: UnloadRequest | None = None) -> dict[str, Any]:
    with read_session() as conn:
        settings = read_settings(conn)
    ps = await ollama_client.fetch_ps()
    if not ps["online"]:
        raise OllamaError(ollama_client.offline_message(), code="ollama_offline", status_code=503)
    loaded = [item["name"] for item in ps["models"]]
    if not loaded:
        return {"ok": True, "unloaded": [], "message": "No model is currently loaded."}
    unloaded = await ollama_client.unload_all_loaded(int(settings["num_ctx"]))
    return {
        "ok": True,
        "unloaded": unloaded,
        "requested_model": payload.model if payload else None,
        "message": "Unloaded " + ", ".join(unloaded),
    }


@app.post("/api/ollama/start")
async def ollama_start() -> dict[str, Any]:
    """Quietly start a local Ollama install if it isn't running."""

    return await ollama_service.ensure_running()


# ---------------------------------------------------------------------------
# In-app model catalog + downloads
# ---------------------------------------------------------------------------


@app.get("/api/models/catalog")
async def models_catalog() -> dict[str, Any]:
    return await model_catalog.build_catalog()


@app.get("/api/hardware")
async def hardware() -> dict[str, Any]:
    return model_catalog.detect_hardware()


@app.post("/api/models/pull")
async def models_pull(payload: ModelPullRequest) -> StreamingResponse:
    entry = model_catalog.find_catalog_model(payload.model)
    if entry is None:
        raise ValidationError("That model isn't in the Anime Tracker catalog.")
    generator = model_catalog.start_pull(entry)
    return StreamingResponse(generator, media_type="application/x-ndjson", headers=STREAM_HEADERS)


@app.post("/api/onboarding/complete")
async def onboarding_complete(payload: OnboardingCompleteRequest) -> dict[str, Any]:
    data = payload.model_dump(exclude_unset=True)
    patch = {
        key: data[key]
        for key in ("default_model", "num_ctx")
        if data.get(key) is not None
    }
    with db_session() as conn:
        current = read_settings(conn)
        updated = write_settings(conn, current, patch) if patch else current
        set_setting(conn, "onboarding_complete", "1")
    return {"onboarding_complete": True, "settings": updated}


# ---------------------------------------------------------------------------
# In-app update notifications + one-click self-update
# ---------------------------------------------------------------------------


@app.get("/api/updates/check")
async def updates_check(force: bool = Query(default=False)) -> dict[str, Any]:
    return await updates.check_for_update(force=force)


@app.post("/api/updates/dismiss")
async def updates_dismiss(payload: UpdateDismissRequest) -> dict[str, Any]:
    updates.dismiss_update(payload.version)
    return {"ok": True, "dismissed_version": payload.version}


@app.post("/api/updates/install")
async def updates_install(request: Request, payload: UpdateInstallRequest | None = None) -> StreamingResponse:
    generator = await updates.install_update_stream(
        request.app.state, payload.version if payload else None
    )
    return StreamingResponse(generator, media_type="application/x-ndjson", headers=STREAM_HEADERS)


# ---------------------------------------------------------------------------
# AniList search + sync
# ---------------------------------------------------------------------------


@app.get("/api/anilist/search")
async def anilist_search(
    query: str = Query(default="", max_length=120),
    media_type: str | None = Query(default=None),
    genre: str | None = Query(default=None, max_length=32),
    exclude_genre: str | None = Query(default=None, max_length=32),
    page: int = Query(default=1, ge=1, le=100),
    per_page: int = Query(default=12, ge=1, le=24),
) -> dict[str, Any]:
    extra: dict[str, Any] = {}
    if genre:
        extra["genre"] = genre
    if exclude_genre:
        extra["exclude_genre"] = exclude_genre
    return await anilist.search_anilist(
        query, media_type, page=page, per_page=per_page, **extra
    )


@app.post("/api/sync/anilist")
async def sync_anilist() -> dict[str, Any]:
    result = await entries.refresh_entries_from_anilist()
    return result


# ---------------------------------------------------------------------------
# Entries (ranking list + status)
# ---------------------------------------------------------------------------


@app.get("/api/entries")
async def list_entries(media_type: str | None = Query(default=None)) -> list[dict[str, Any]]:
    return await entries.list_entries_with_legacy_sync(media_type)


@app.get("/api/status")
async def active_entries(media_type: str | None = Query(default=None)) -> list[dict[str, Any]]:
    items = await entries.list_entries_with_legacy_sync(media_type)
    return [entry for entry in items if entries.is_active_entry(entry)]


@app.post("/api/entries", status_code=201)
async def create_entry(payload: EntryCreate) -> dict[str, Any]:
    if payload.anilist_id is not None:
        media = await anilist.fetch_media_for_entry(payload.anilist_id)
        if not media:
            raise NotFoundError("That title could not be found on AniList.")
        entry, _created = entries.add_entry_from_anilist(
            media,
            progress=payload.progress,
            user_completed=payload.user_completed,
            liked_notes=payload.liked_notes,
            disliked_notes=payload.disliked_notes,
            update_existing=False,
        )
        return entry

    if not payload.title or not payload.title.strip():
        raise ValidationError("Title is required for a manual entry.")
    if not payload.media_type:
        raise ValidationError("Choose Anime or Manga for a manual entry.")
    entry = entries.add_manual_entry(payload.model_dump())
    return entry


@app.patch("/api/entries/{entry_id}")
async def patch_entry(entry_id: int, payload: EntryUpdate) -> dict[str, Any]:
    updates = payload.model_dump(exclude_unset=True)
    return entries.update_entry(entry_id, updates)


@app.delete("/api/entries/{entry_id}")
async def remove_entry(entry_id: int) -> dict[str, Any]:
    entries.delete_entry(entry_id)
    return {"ok": True, "deleted": entry_id}


# ---------------------------------------------------------------------------
# Chat with tool calling (streaming NDJSON)
# ---------------------------------------------------------------------------


@app.get("/api/chat/messages")
async def chat_messages() -> list[dict[str, Any]]:
    return chat.list_messages()


@app.delete("/api/chat/messages")
async def clear_chat_messages() -> dict[str, Any]:
    chat.clear_messages()
    return {"ok": True}


@app.post("/api/chat/stream")
async def chat_stream(payload: ChatRequest) -> StreamingResponse:
    generator = chat.chat_stream(payload.message, payload.model)
    return StreamingResponse(generator, media_type="application/x-ndjson", headers=STREAM_HEADERS)


# ---------------------------------------------------------------------------
# Recommendations
# ---------------------------------------------------------------------------


@app.get("/api/recommendations")
async def get_recommendations() -> dict[str, Any]:
    return recommendations.list_recommendations()


@app.post("/api/recommendations/stream")
async def generate_recommendations(payload: RecommendationRequest) -> StreamingResponse:
    generator = recommendations.generate_recommendations_stream(
        media_filter=payload.media_type,
        mood_prompt=payload.prompt,
        requested_model=payload.model,
    )
    return StreamingResponse(generator, media_type="application/x-ndjson", headers=STREAM_HEADERS)


# ---------------------------------------------------------------------------
# Optional managed-browser watch/read tracking
# ---------------------------------------------------------------------------


@app.get("/api/tracking/status")
async def tracking_status() -> dict[str, Any]:
    return tracking.status_payload()


@app.post("/api/tracking/feature")
async def tracking_feature(payload: TrackingFeatureRequest) -> dict[str, Any]:
    return tracking.set_feature(payload.action)


@app.post("/api/tracking/open")
async def tracking_open(payload: TrackingOpenRequest, request: Request) -> dict[str, Any]:
    base = f"{request.url.scheme}://{request.url.netloc}"
    return tracking.open_entry(payload.entry_id, api_base=base)


@app.post("/api/tracking/close")
async def tracking_close() -> dict[str, Any]:
    tracking.close_active(clear_error=True)
    return tracking.status_payload()


@app.post("/api/tracking/link")
async def tracking_link(payload: TrackingLinkRequest) -> dict[str, Any]:
    source = (payload.source or "").strip().lower()
    if not source:
        entry = entries.get_entry(payload.entry_id)
        source = tracking._source_for_media(entry["media_type"])
    link = tracking.upsert_link(
        payload.entry_id, source, payload.series_url, payload.series_title
    )
    return {"link": link, **tracking.status_payload()}


@app.delete("/api/tracking/link/{entry_id}")
async def tracking_unlink(entry_id: int) -> dict[str, Any]:
    tracking.unlink_entry(entry_id)
    return tracking.status_payload()


@app.post("/api/tracking/events/{event_id}/undo")
async def tracking_undo(event_id: int) -> dict[str, Any]:
    return tracking.undo_event(event_id)


@app.post("/api/tracking/browser/observe")
async def tracking_observe(payload: TrackingObserveRequest) -> dict[str, Any]:
    return tracking.browser_observe(payload.session_id, payload.model_dump())


@app.get("/api/tracking/browser/poll/{session_id}")
async def tracking_poll(session_id: str) -> dict[str, Any]:
    return tracking.browser_poll(session_id)


# ---------------------------------------------------------------------------
# Optional phone tracking (Firefox Android extension)
# ---------------------------------------------------------------------------


@app.get("/api/tracking/mobile")
async def tracking_mobile_status() -> dict[str, Any]:
    return mobile.mobile_status()


@app.post("/api/tracking/mobile/feature")
async def tracking_mobile_feature(payload: MobileFeatureRequest) -> dict[str, Any]:
    return mobile.set_mobile_enabled(payload.action == "enable")


@app.post("/api/tracking/mobile/pairing")
async def tracking_mobile_pairing() -> dict[str, Any]:
    return mobile.create_pairing_code()


@app.delete("/api/tracking/mobile/devices/{device_id}")
async def tracking_mobile_revoke(device_id: str) -> dict[str, Any]:
    mobile.revoke_device(device_id)
    return mobile.mobile_status()


# ---------------------------------------------------------------------------
# Bundled React UI (packaged desktop app / production build)
# ---------------------------------------------------------------------------


def _api_not_found() -> JSONResponse:
    message = "Not found"
    return JSONResponse(
        status_code=404,
        content={"detail": {"code": "not_found", "message": message, "error": message}},
    )


@app.get("/{full_path:path}", include_in_schema=False)
async def serve_frontend(full_path: str):
    if full_path == "api" or full_path.startswith("api/"):
        return _api_not_found()

    dist = config.frontend_dist_dir()
    if dist is None:
        if full_path in ("", "index.html"):
            return JSONResponse(
                {
                    "app": config.APP_NAME,
                    "version": __version__,
                    "message": "UI build not found. Run `npm run build` inside frontend/ or use the dev server.",
                }
            )
        raise NotFoundError("Not found")

    try:
        root = dist.resolve()
        candidate = (root / full_path).resolve()
        candidate.relative_to(root)
    except (OSError, ValueError):
        raise NotFoundError("Not found") from None

    if candidate.is_file():
        is_asset = "assets" in candidate.relative_to(root).parts[:1]
        headers = (
            {"Cache-Control": "public, max-age=31536000, immutable"}
            if is_asset
            else {"Cache-Control": "no-cache"}
        )
        return FileResponse(candidate, headers=headers)

    if not Path(full_path).suffix:
        index = root / "index.html"
        if index.is_file():
            return FileResponse(index, media_type="text/html", headers={"Cache-Control": "no-cache"})
    raise NotFoundError("Not found")
