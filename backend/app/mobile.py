"""Phone tracking API for the optional Firefox Android extension.

This module runs a small, separate FastAPI listener on the local network.  It
never exposes the main desktop API: every observation/action request must carry
a per-device bearer token that was issued by a one-time, expiring pairing code.
Only the SHA-256 digest of tokens and pairing codes is stored in SQLite.

The listener reuses the same tracking engine as the desktop managed browser
(``app.tracking``) for matching, season mapping, forward-only progress, links,
activity log and undo.  It keeps its own per-tab session table instead of the
desktop's single global ``_SESSION``.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import secrets
import socket
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError as PydanticValidationError

from . import anilist, config, entries, tracking
from .db import db_path, db_session, read_session, utc_now_iso
from .errors import AppError, NotFoundError, ValidationError
from .settings import get_setting, set_setting

logger = logging.getLogger("anime_tracker.mobile")

API_VERSION = 1
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8765
PAIRING_TTL_SECONDS = 600
MAX_BODY_BYTES = 256 * 1024
RATE_WINDOW_SECONDS = 60.0
PAIR_RATE_LIMIT = 12
REQUEST_RATE_LIMIT = 240
MAX_EVENTS = 5000
DEVICE_SEEN_INTERVAL_SECONDS = 60.0
EVENT_CLEANUP_INTERVAL_SECONDS = 300.0
EVENT_CLEANUP_EVERY_STORES = 200

_LOCK = threading.RLock()
_SERVER: uvicorn.Server | None = None
_THREAD: threading.Thread | None = None
_LAST_ERROR: str | None = None
_RATE_LIMITS: dict[str, deque[float]] = defaultdict(deque)
_EVENT_CLEANUP_STATE = {"at": time.monotonic(), "stores": 0}
_ANDROID_UPDATE_CACHE: dict[str, Any] = {"key": None, "info": None}

# (device_id, tab_id) -> tracking session dict
_SESSIONS: dict[tuple[str, str], dict[str, Any]] = {}
# (device_id, tab_id) -> last observation / candidate choices
_TAB_CONTEXT: dict[tuple[str, str], dict[str, Any]] = {}


# ---------------------------------------------------------------------------
# Settings / helpers
# ---------------------------------------------------------------------------


def _mobile_host() -> str:
    raw = str(_setting_value("tracking_mobile_host", DEFAULT_HOST) or DEFAULT_HOST).strip()
    return raw or DEFAULT_HOST


def _mobile_port() -> int:
    raw = str(_setting_value("tracking_mobile_port", str(DEFAULT_PORT)) or DEFAULT_PORT).strip()
    try:
        port = int(raw)
    except ValueError:
        port = DEFAULT_PORT
    return port if 1024 <= port <= 65535 else DEFAULT_PORT


def _setting_value(key: str, default: str) -> str:
    try:
        with read_session() as conn:
            return str(get_setting(conn, key, default) or default)
    except Exception:
        return default


def _set_setting_value(key: str, value: str) -> None:
    with db_session() as conn:
        set_setting(conn, key, value)


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _normalize_pairing_code(code: str) -> str:
    return "".join(ch for ch in str(code or "").upper() if ch.isalnum())


def _mobile_enabled_setting() -> bool:
    return _setting_value("tracking_mobile_enabled", "0") == "1"


def _feature_enabled() -> bool:
    try:
        return bool(tracking._read_feature().get("enabled"))
    except Exception:
        return False


def _lan_ipv4_addresses() -> list[str]:
    found: set[str] = set()
    try:
        for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = item[4][0]
            if ip and not ip.startswith("127."):
                found.add(ip)
    except Exception:
        pass
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                found.add(ip)
        finally:
            sock.close()
    except Exception:
        pass
    return sorted(found)


def list_server_urls(port: int | None = None, host: str | None = None) -> list[dict[str, str]]:
    port = int(port or _mobile_port())
    host = str(host if host is not None else _mobile_host()).strip() or DEFAULT_HOST
    urls: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(url: str, label: str) -> None:
        if url in seen:
            return
        seen.add(url)
        urls.append({"url": url, "label": label})

    if host not in ("0.0.0.0", "::", ""):
        if host in ("127.0.0.1", "localhost", "::1"):
            add(f"http://127.0.0.1:{port}", "This computer only")
        else:
            label = "Tailscale" if _is_tailscale_host(host) else "Local network"
            add(f"http://{host}:{port}", label)
        return urls

    add(f"http://127.0.0.1:{port}", "This computer only")
    for ip in _lan_ipv4_addresses():
        label = "Tailscale" if _is_tailscale_host(ip) else "Local network"
        add(f"http://{ip}:{port}", label)
    return urls


def _is_tailscale_host(value: str) -> bool:
    text = str(value or "").strip().lower().strip("[]")
    if text.endswith(".ts.net"):
        return True
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    return isinstance(ip, ipaddress.IPv4Address) and ip in ipaddress.ip_network("100.64.0.0/10")


# ---------------------------------------------------------------------------
# Pairing / device tokens
# ---------------------------------------------------------------------------


def _clean_device_name(name: Any) -> str:
    text = " ".join(str(name or "").split())[:60]
    return text or "Android phone"


def create_pairing_code() -> dict[str, Any]:
    """Create a one-time, short-lived pairing code.  Only its hash is stored."""

    if not _mobile_enabled_setting():
        raise AppError(
            "Turn on phone tracking before generating a pairing code.",
            code="mobile_disabled",
            status_code=409,
        )
    if not _listener_running():
        raise AppError(
            "The phone tracking listener is not running. Toggle phone tracking off and on if this keeps happening.",
            code="mobile_listener_stopped",
            status_code=503,
        )
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    raw = "".join(secrets.choice(alphabet) for _ in range(8))
    code = f"{raw[:4]}-{raw[4:]}"
    now = datetime.now(timezone.utc)
    expires = now + timedelta(seconds=PAIRING_TTL_SECONDS)
    now_iso = now.isoformat(timespec="seconds")
    expires_iso = expires.isoformat(timespec="seconds")
    with db_session() as conn:
        # Drop long-expired pairing rows so the small table never grows.
        conn.execute(
            "DELETE FROM mobile_pairing_codes WHERE expires_at < ?",
            ((now - timedelta(days=1)).isoformat(timespec="seconds"),),
        )
        conn.execute(
            "INSERT INTO mobile_pairing_codes (code_hash, expires_at, created_at) VALUES (?, ?, ?)",
            (_sha256(_normalize_pairing_code(code)), expires_iso, now_iso),
        )
    port = _mobile_port()
    return {
        "code": code,
        "expires_at": expires_iso,
        "ttl_seconds": PAIRING_TTL_SECONDS,
        "port": port,
        "urls": list_server_urls(port),
    }


def pair_device(code: Any, device_name: Any = None) -> dict[str, Any]:
    normalized = _normalize_pairing_code(str(code or ""))
    if len(normalized) != 8:
        raise AppError("Pairing code is invalid or expired.", code="mobile_pair_invalid", status_code=401)
    code_hash = _sha256(normalized)
    now = utc_now_iso()
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM mobile_pairing_codes WHERE code_hash = ?", (code_hash,)
        ).fetchone()
        if (
            not row
            or row["used_at"] is not None
            or not hmac.compare_digest(str(row["code_hash"]), code_hash)
            or str(row["expires_at"]) <= now
        ):
            raise AppError(
                "Pairing code is invalid or expired. Generate a new code on the desktop app.",
                code="mobile_pair_invalid",
                status_code=401,
            )
        updated = conn.execute(
            "UPDATE mobile_pairing_codes SET used_at = ? WHERE id = ? AND used_at IS NULL",
            (now, int(row["id"])),
        )
        if updated.rowcount != 1:
            raise AppError(
                "Pairing code was already used. Generate a new code on the desktop app.",
                code="mobile_pair_invalid",
                status_code=401,
            )
        token = secrets.token_urlsafe(32)
        device_id = uuid.uuid4().hex
        name = _clean_device_name(device_name)
        conn.execute(
            "INSERT INTO mobile_devices (id, name, token_hash, created_at, last_seen_at, revoked) "
            "VALUES (?, ?, ?, ?, ?, 0)",
            (device_id, name, _sha256(token), now, now),
        )
    logger.info("Paired mobile tracking device %s (%s)", device_id[:8], name)
    return {
        "ok": True,
        "device_id": device_id,
        "device_name": name,
        "token": token,
        "api_version": API_VERSION,
        "created_at": now,
    }


def authenticate_token(token: str | None) -> dict[str, Any] | None:
    if not token:
        return None
    token_hash = _sha256(str(token))
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM mobile_devices WHERE token_hash = ? AND revoked = 0",
            (token_hash,),
        ).fetchone()
        if not row or not hmac.compare_digest(str(row["token_hash"]), token_hash):
            return None
        data = dict(row)
        data.pop("token_hash", None)
        now_dt = datetime.now(timezone.utc)
        previous_raw = str(row["last_seen_at"] or "")
        needs_update = True
        if previous_raw:
            try:
                previous = datetime.fromisoformat(previous_raw)
                if previous.tzinfo is None:
                    previous = previous.replace(tzinfo=timezone.utc)
                needs_update = (now_dt - previous).total_seconds() >= DEVICE_SEEN_INTERVAL_SECONDS
            except ValueError:
                needs_update = True
        # The extension talks to this API every few seconds while a page is
        # open.  Persisting last_seen on every request needlessly writes SQLite;
        # a once-a-minute heartbeat is plenty for the Settings device list.
        if needs_update:
            now = now_dt.isoformat(timespec="seconds")
            conn.execute(
                "UPDATE mobile_devices SET last_seen_at = ? WHERE id = ?", (now, row["id"])
            )
            data["last_seen_at"] = now
        return data


def list_devices() -> list[dict[str, Any]]:
    with read_session() as conn:
        rows = conn.execute(
            "SELECT id, name, created_at, last_seen_at, revoked FROM mobile_devices "
            "WHERE revoked = 0 ORDER BY created_at DESC"
        ).fetchall()
    return [dict(row) for row in rows]


def revoke_device(device_id: str) -> bool:
    device_id = str(device_id or "").strip()
    if not device_id:
        raise ValidationError("Unknown device.")
    with db_session() as conn:
        result = conn.execute(
            "UPDATE mobile_devices SET revoked = 1 WHERE id = ? AND revoked = 0",
            (device_id,),
        )
    with _LOCK:
        for key in [key for key in _SESSIONS if key[0] == device_id]:
            _SESSIONS.pop(key, None)
        for key in [key for key in _TAB_CONTEXT if key[0] == device_id]:
            _TAB_CONTEXT.pop(key, None)
    if result.rowcount < 1:
        raise NotFoundError("That phone is not paired anymore.")
    logger.info("Revoked mobile tracking device %s", device_id[:8])
    return True


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class PairRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    code: str = Field(min_length=1, max_length=40)
    device_name: str | None = Field(default=None, max_length=80)


class ObserveRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    event_id: str = Field(min_length=8, max_length=120)
    tab_id: str = Field(min_length=1, max_length=120)
    seq: int = Field(default=0, ge=0)
    href: str = Field(default="", max_length=2000)
    title: str = Field(default="", max_length=600)
    visibility: str = Field(default="visible", max_length=24)
    facts: dict[str, Any] = Field(default_factory=dict)
    reader: dict[str, Any] | None = None
    snapshots: list[dict[str, Any]] = Field(default_factory=list)
    epochs: dict[str, int] = Field(default_factory=dict)


class ActionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    event_id: str = Field(min_length=8, max_length=120)
    tab_id: str = Field(min_length=1, max_length=120)
    seq: int = Field(default=0, ge=0)
    action: str = Field(min_length=1, max_length=64)
    value: Any = None
    epochs: dict[str, int] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Security gates
# ---------------------------------------------------------------------------


def _allowed_host(header_value: str) -> bool:
    raw = str(header_value or "").strip().lower()
    if not raw:
        return False
    if raw.startswith("["):
        host = raw[1:].split("]", 1)[0]
    elif raw.count(":") == 1:
        host = raw.rsplit(":", 1)[0]
    else:
        host = raw
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    if host.endswith(".ts.net") or host.endswith(".local"):
        return True
    if host == socket.gethostname().lower():
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    # Private LAN, loopback, link-local and Tailscale/CGNAT ranges.  Public
    # hostnames/IPs are rejected so a DNS-rebinding page cannot reach this API.
    return bool(ip.is_loopback or ip.is_private or ip.is_link_local or not ip.is_global)


def _allowed_origin(header_value: str | None) -> bool:
    if header_value is None or str(header_value).strip() == "":
        return True
    origin = str(header_value).strip().lower()
    # The extension background page sends its moz-extension:// origin (or no
    # Origin at all); normal web pages must never be able to call this API.
    return origin.startswith("moz-extension://") or origin.startswith("chrome-extension://")


def _client_host(request: Request) -> str:
    try:
        return str(request.client.host if request.client else "unknown")
    except Exception:
        return "unknown"


def _rate_limit(key: str, limit: int, window: float = RATE_WINDOW_SECONDS) -> bool:
    now = time.monotonic()
    bucket = _RATE_LIMITS[key]
    while bucket and now - bucket[0] > window:
        bucket.popleft()
    if len(bucket) >= limit:
        return False
    bucket.append(now)
    return True


async def _read_json(request: Request) -> dict[str, Any]:
    raw_length = request.headers.get("content-length")
    if raw_length:
        try:
            if int(raw_length) > MAX_BODY_BYTES:
                raise AppError("Request body is too large.", code="mobile_body_too_large", status_code=413)
        except ValueError:
            raise AppError("Invalid Content-Length.", code="mobile_bad_request", status_code=400)
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_BODY_BYTES:
            raise AppError("Request body is too large.", code="mobile_body_too_large", status_code=413)
        chunks.append(chunk)
    try:
        data = json.loads(b"".join(chunks).decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise AppError("Invalid JSON body.", code="mobile_bad_request", status_code=400) from None
    if not isinstance(data, dict):
        raise AppError("JSON body must be an object.", code="mobile_bad_request", status_code=400)
    return data


def _require_bearer(request: Request) -> dict[str, Any]:
    header = str(request.headers.get("authorization") or "").strip()
    if not header.lower().startswith("bearer "):
        raise AppError("Missing device token.", code="mobile_unauthorized", status_code=401)
    token = header[7:].strip()
    device = authenticate_token(token)
    if device is None:
        raise AppError("Device token is invalid or was revoked.", code="mobile_unauthorized", status_code=401)
    return device


# ---------------------------------------------------------------------------
# Mobile request processing
# ---------------------------------------------------------------------------


def _cleanup_old_events() -> None:
    try:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
        with db_session() as conn:
            conn.execute("DELETE FROM mobile_events WHERE created_at < ?", (cutoff,))
            count = conn.execute("SELECT COUNT(*) AS n FROM mobile_events").fetchone()["n"]
            if int(count or 0) > MAX_EVENTS:
                extra = int(count) - MAX_EVENTS
                conn.execute(
                    "DELETE FROM mobile_events WHERE event_id IN "
                    "(SELECT event_id FROM mobile_events ORDER BY created_at ASC LIMIT ?)",
                    (extra,),
                )
    except Exception:
        logger.debug("Could not prune mobile events", exc_info=True)


def _dedupe_lookup(event_id: str, device_id: str) -> dict[str, Any] | None:
    with read_session() as conn:
        row = conn.execute(
            "SELECT device_id, response_json FROM mobile_events WHERE event_id = ?",
            (event_id,),
        ).fetchone()
    if not row:
        return None
    if str(row["device_id"]) != device_id:
        raise AppError(
            "This event id belongs to another device.", code="mobile_event_conflict", status_code=409
        )
    try:
        return json.loads(row["response_json"])
    except Exception:
        return None


def _maybe_cleanup_old_events() -> None:
    state = _EVENT_CLEANUP_STATE
    state["stores"] = int(state.get("stores") or 0) + 1
    now = time.monotonic()
    if (
        int(state["stores"]) < EVENT_CLEANUP_EVERY_STORES
        and now - float(state.get("at") or 0.0) < EVENT_CLEANUP_INTERVAL_SECONDS
    ):
        return
    state["stores"] = 0
    state["at"] = now
    _cleanup_old_events()


def _dedupe_store(event_id: str, device_id: str, response: dict[str, Any]) -> None:
    payload = json.dumps(response, separators=(",", ":"), ensure_ascii=False)
    try:
        with db_session() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO mobile_events (event_id, device_id, response_json, created_at) "
                "VALUES (?, ?, ?, ?)",
                (event_id, device_id, payload, utc_now_iso()),
            )
    except Exception:
        logger.exception("Could not store mobile event dedupe row")
        return
    _maybe_cleanup_old_events()


def _epochs_for_request(req_epochs: dict[str, int] | Any, entry_id: int) -> int:
    if not isinstance(req_epochs, dict):
        return 0
    for key in (str(entry_id), entry_id):
        if key in req_epochs:
            try:
                value = int(req_epochs.get(key))
            except (TypeError, ValueError):
                continue
            if value >= 0:
                return value
    return 0


_SERIES_STATUS_ALIASES = {
    "ONGOING": "RELEASING",
    "PUBLISHING": "RELEASING",
    "CURRENTLY PUBLISHING": "RELEASING",
    "AIRING": "RELEASING",
    "COMPLETED": "FINISHED",
    "COMPLETE": "FINISHED",
    "ENDED": "FINISHED",
    "ON HOLD": "HIATUS",
    "PAUSED": "HIATUS",
    "CANCELED": "CANCELLED",
    "DROPPED": "CANCELLED",
    "UPCOMING": "NOT_YET_RELEASED",
    "ANNOUNCED": "NOT_YET_RELEASED",
    "NOT YET RELEASED": "NOT_YET_RELEASED",
}


def _clean_cover_url(value: Any) -> str:
    url = str(value or "").strip()
    if not url or len(url) > 2000:
        return ""
    if not (url.lower().startswith("http://") or url.lower().startswith("https://")):
        return ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    host = (parts.hostname or "").lower()
    # AnimePahe rotates its domains; posters copied from older mirrors stop
    # loading, while the .com poster CDN still serves the same paths.
    if host.startswith("i.animepahe.") and host != "i.animepahe.com":
        url = urlunsplit(
            (parts.scheme, "i.animepahe.com", parts.path, parts.query, parts.fragment)
        )
    return url


def _positive_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _clean_series_status(value: Any) -> str:
    text = " ".join(str(value or "").replace("_", " ").split()).upper()
    if not text:
        return ""
    canonical = text.replace(" ", "_")
    if canonical in entries.STATUSES:
        return canonical
    return _SERIES_STATUS_ALIASES.get(text, "")


ANILIST_METADATA_TIMEOUT_SECONDS = 4.5
ANILIST_METADATA_RETRY_SECONDS = 300.0
_ANILIST_LOOKUP_FAILED: dict[tuple[str, int, str, str], float] = {}
# A single AniList lookup runs at a time (the shared HTTP client is bound to
# its event loop).  Metadata repair for already-linked entries happens on a
# background thread so no mobile request waits on a third-party network call.
_ANILIST_LOOKUP_LOCK = threading.Lock()
_ANILIST_STATE_LOCK = threading.RLock()
_ANILIST_INFLIGHT: set[tuple[str, int, str, str]] = set()
_ANILIST_ENRICH_THREADS: set[threading.Thread] = set()


def _needs_anilist_metadata(entry: dict[str, Any]) -> bool:
    if entry.get("anilist_id"):
        return False
    return not bool(entry.get("genres") or [])


def _anilist_candidate_score(
    candidate: dict[str, Any], query_norm: str, query_tokens: list[str]
) -> int:
    titles = [candidate.get("title")]
    anilist_id = _positive_int(candidate.get("anilist_id"))
    if anilist_id:
        cached, _fresh = anilist._cache_get(anilist._media_cache_key(anilist_id))
        raw = cached.get("Media") if isinstance(cached, dict) else None
        if isinstance(raw, dict):
            block = raw.get("title") if isinstance(raw.get("title"), dict) else {}
            titles.extend(str(value) for value in block.values() if value)
            synonyms = raw.get("synonyms") or []
            if isinstance(synonyms, list):
                titles.extend(str(value) for value in synonyms if value)
    best = 0
    for title in titles:
        normalized = anilist._normalize_search_text(title)
        if not normalized:
            continue
        best = max(best, anilist._title_match_score(normalized, query_norm, query_tokens))
    return best


def _lookup_anilist_media(title: str, media_type: str) -> dict[str, Any] | None:
    """Best-effort synchronous AniList lookup for a mobile-added title."""

    query_text = " ".join(str(title or "").split())
    query_norm = anilist._normalize_search_text(query_text)
    if not query_norm or media_type not in ("ANIME", "MANGA"):
        return None
    query_tokens = query_norm.split()

    async def resolve() -> dict[str, Any] | None:
        loop_id = id(asyncio.get_running_loop())
        try:
            page = await asyncio.wait_for(
                anilist.search_anilist(query_text, media_type, per_page=5),
                timeout=3.5,
            )
            candidates = page.get("results") if isinstance(page, dict) else []
            best: dict[str, Any] | None = None
            best_score = 0
            for candidate in candidates or []:
                if not isinstance(candidate, dict):
                    continue
                if candidate.get("media_type") != media_type:
                    continue
                score = _anilist_candidate_score(candidate, query_norm, query_tokens)
                if score > best_score:
                    best, best_score = candidate, score
            # Only attach metadata for an exact (normalized) title/synonym
            # match; a prefix match could put the entry in the wrong list.
            if best is None or best_score < 100:
                return None
            if (
                media_type == "ANIME"
                and str(best.get("format") or "") in anilist.GROUPABLE_FORMATS
            ):
                try:
                    full = await asyncio.wait_for(
                        anilist.fetch_media_for_entry(int(best["anilist_id"])),
                        timeout=2.5,
                    )
                    if isinstance(full, dict) and full.get("media_type") == media_type:
                        return full
                except Exception:
                    pass
            return best
        finally:
            if anilist._client_loop_id == loop_id and anilist._client is not None:
                try:
                    await anilist.close_client()
                except Exception:
                    pass

    deadline = time.monotonic() + ANILIST_METADATA_TIMEOUT_SECONDS
    if not _ANILIST_LOOKUP_LOCK.acquire(timeout=1.0):
        return None
    try:
        remaining = max(0.2, deadline - time.monotonic())
        return asyncio.run(asyncio.wait_for(resolve(), timeout=remaining))
    except Exception:
        logger.debug("AniList metadata lookup failed for %r", title, exc_info=True)
        return None
    finally:
        _ANILIST_LOOKUP_LOCK.release()


def _enrich_entry_from_anilist(
    entry_id: int,
    title: str,
    media_type: str,
    *,
    entry: dict[str, Any] | None = None,
    include_seasons: bool = True,
) -> dict[str, Any] | None:
    if entry is None:
        try:
            entry = entries.get_entry(int(entry_id))
        except NotFoundError:
            return None
    if not _needs_anilist_metadata(entry):
        return entry
    normalized_title = " ".join(str(title or entry.get("title") or "").split())
    lookup_key = (
        str(db_path()),
        int(entry_id),
        normalized_title.casefold(),
        str(media_type or ""),
    )
    now = time.monotonic()
    with _ANILIST_STATE_LOCK:
        failed_at = _ANILIST_LOOKUP_FAILED.get(lookup_key)
    if failed_at is not None and now - failed_at < ANILIST_METADATA_RETRY_SECONDS:
        return entry
    media = _lookup_anilist_media(normalized_title, str(media_type or ""))
    if not isinstance(media, dict):
        with _ANILIST_STATE_LOCK:
            _ANILIST_LOOKUP_FAILED[lookup_key] = now
            if len(_ANILIST_LOOKUP_FAILED) > 256:
                cutoff = now - ANILIST_METADATA_RETRY_SECONDS
                for key, stamp in list(_ANILIST_LOOKUP_FAILED.items()):
                    if stamp <= cutoff:
                        _ANILIST_LOOKUP_FAILED.pop(key, None)
        return entry
    with _ANILIST_STATE_LOCK:
        _ANILIST_LOOKUP_FAILED.pop(lookup_key, None)
    try:
        updated = entries.apply_anilist_metadata(
            int(entry_id), media, include_seasons=include_seasons
        )
    except Exception:
        logger.exception("Could not apply AniList metadata to entry %s", entry_id)
        with _ANILIST_STATE_LOCK:
            _ANILIST_LOOKUP_FAILED[lookup_key] = now
        return entry
    return updated if isinstance(updated, dict) else entry


def _schedule_anilist_enrichment(
    entry_id: int,
    title: str,
    media_type: str,
    *,
    include_seasons: bool = False,
) -> None:
    """Repair a genre-less linked entry off the request path."""

    normalized_title = " ".join(str(title or "").split())
    key = (
        str(db_path()),
        int(entry_id),
        normalized_title.casefold(),
        str(media_type or ""),
    )
    with _ANILIST_STATE_LOCK:
        if key in _ANILIST_INFLIGHT:
            return
        _ANILIST_INFLIGHT.add(key)

    def worker() -> None:
        try:
            _enrich_entry_from_anilist(
                int(entry_id),
                normalized_title,
                str(media_type or ""),
                include_seasons=include_seasons,
            )
        except Exception:
            logger.debug("Background AniList enrichment failed", exc_info=True)
        finally:
            with _ANILIST_STATE_LOCK:
                _ANILIST_INFLIGHT.discard(key)
                _ANILIST_ENRICH_THREADS.discard(threading.current_thread())

    thread = threading.Thread(
        target=worker, name=f"anilist-mobile-{entry_id}", daemon=True
    )
    with _ANILIST_STATE_LOCK:
        _ANILIST_ENRICH_THREADS.add(thread)
    thread.start()


def _wait_for_anilist_enrichment(timeout: float = 3.0) -> None:
    """Test/teardown helper: wait for outstanding background metadata repairs."""

    deadline = time.monotonic() + max(0.0, float(timeout))
    while True:
        with _ANILIST_STATE_LOCK:
            threads = [t for t in _ANILIST_ENRICH_THREADS if t.is_alive()]
        if not threads:
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        threads[0].join(min(remaining, 0.1))


def schedule_startup_metadata_repair() -> int:
    """Repair phone-added entries that were saved without AniList metadata.

    Older extension builds could save a raw page title (for example
    "Watch Foo - 1 Online"), which made the immediate exact-title lookup miss.
    The title cleanup runs synchronously at startup; the AniList lookups run
    in background threads so app startup is never blocked.
    """

    with read_session() as conn:
        rows = conn.execute(
            """
            SELECT e.id, e.title, e.media_type
            FROM media_entries AS e
            WHERE e.anilist_id IS NULL
              AND (e.genres IS NULL OR TRIM(e.genres) IN ('', '[]'))
              AND (
                  EXISTS (
                      SELECT 1 FROM tracking_links AS l WHERE l.entry_id = e.id
                  )
                  OR e.cover_image IS NULL OR TRIM(e.cover_image) = ''
                  OR (e.total_units IS NULL AND e.latest_aired_unit IS NULL)
              )
            ORDER BY e.id DESC
            LIMIT 25
            """
        ).fetchall()
    scheduled = 0
    for row in rows:
        source = (
            tracking.ANIME_SOURCE
            if str(row["media_type"] or "").upper() == "ANIME"
            else tracking.MANGA_SOURCE
        )
        title = tracking._clean_site_title(row["title"] or "", source) or str(row["title"] or "")
        if not title:
            continue
        _schedule_anilist_enrichment(
            int(row["id"]),
            title,
            str(row["media_type"] or "MANGA"),
            include_seasons=False,
        )
        scheduled += 1
    return scheduled


def _prefetch_add_entry_anilist(device_id: str, tab_id: str) -> dict[str, Any] | None:
    """Resolve new-entry metadata outside the global mobile lock."""

    owner = (device_id, tab_id)
    with _LOCK:
        context = _TAB_CONTEXT.get(owner) or {}
        series = context.get("series")
        source = context.get("source")
    if not isinstance(series, dict) or not source:
        return None
    expected_type = "ANIME" if source == tracking.ANIME_SOURCE else "MANGA"
    title = tracking._clean_site_title(series.get("title") or "", source)
    if not title:
        title = tracking._clean_site_title(series.get("key") or "", source) or "Untitled"
    media = _lookup_anilist_media(title, expected_type)
    return {
        "title": title,
        "media_type": expected_type,
        "media": media if isinstance(media, dict) else None,
    }


def _latest_unit_from_facts(facts: dict[str, Any]) -> int | None:
    units = facts.get("units") if isinstance(facts.get("units"), list) else []
    best = 0
    for raw in units:
        if not isinstance(raw, dict):
            continue
        number = tracking._unit_number_from(
            raw.get("number"), raw.get("label"), raw.get("title")
        )
        if number is not None and number > best:
            best = number
    return best or None


def _series_metadata(
    facts: dict[str, Any], series: dict[str, Any] | None = None
) -> dict[str, Any]:
    meta = facts.get("seriesMeta") if isinstance(facts.get("seriesMeta"), dict) else {}
    series = series if isinstance(series, dict) else {}
    cover = _clean_cover_url(
        meta.get("cover")
        or meta.get("coverImage")
        or meta.get("cover_image")
        or series.get("cover_image")
        or series.get("cover")
    )
    latest = None
    for candidate in (
        meta.get("latestUnit"),
        meta.get("latest_unit"),
        meta.get("latest"),
        meta.get("chapterCount"),
        series.get("latest_aired_unit"),
        series.get("latestUnit"),
    ):
        latest = _positive_int(candidate)
        if latest is not None:
            break
    if latest is None:
        latest = _latest_unit_from_facts(facts)
    status = _clean_series_status(meta.get("status") or series.get("status"))
    return {"cover_image": cover, "latest_aired_unit": latest, "status": status}


def _observed_series(source: str, facts: dict[str, Any]) -> dict[str, Any] | None:
    series = facts.get("series") if isinstance(facts.get("series"), dict) else None
    page_unit = facts.get("pageUnit") if isinstance(facts.get("pageUnit"), dict) else None
    url = ""
    key = ""
    title = ""
    if series and series.get("url"):
        parsed = tracking._canonical_series_url(source, str(series.get("url")))
        if parsed:
            key, url = parsed
        else:
            key = str(series.get("key") or "")
            url = str(series.get("url") or "")
        title = tracking._clean_site_title(series.get("title") or "", source)
    elif page_unit and (page_unit.get("seriesUrl") or page_unit.get("seriesKey")):
        raw_url = page_unit.get("seriesUrl") or ""
        parsed = tracking._canonical_series_url(source, str(raw_url)) if raw_url else None
        if parsed:
            key, url = parsed
        else:
            key = str(page_unit.get("seriesKey") or "")
            url = str(raw_url or "")
        title = tracking._clean_site_title(page_unit.get("seriesTitle") or "", source)
    if not key or not url:
        return None
    result: dict[str, Any] = {"key": key, "url": url, "title": title}
    meta = _series_metadata(facts, series)
    if meta["cover_image"]:
        result["cover_image"] = meta["cover_image"]
    if meta["latest_aired_unit"]:
        result["latest_aired_unit"] = meta["latest_aired_unit"]
    if meta["status"]:
        result["status"] = meta["status"]
    return result


def _enrich_entry_from_series(
    entry_id: int,
    series: dict[str, Any] | None,
    facts: dict[str, Any],
    *,
    entry: dict[str, Any] | None = None,
    source: str | None = None,
) -> dict[str, Any] | None:
    if entry is None:
        try:
            entry = entries.get_entry(int(entry_id))
        except NotFoundError:
            return None
    if not isinstance(series, dict):
        series = {}
    if source not in (tracking.ANIME_SOURCE, tracking.MANGA_SOURCE):
        detected = tracking._detect_source(str(series.get("url") or ""))
        if detected:
            source = detected
        else:
            source = (
                tracking.ANIME_SOURCE
                if str(entry.get("media_type") or "").upper() == "ANIME"
                else tracking.MANGA_SOURCE
            )
    meta = _series_metadata(facts, series)
    updates: dict[str, Any] = {}
    raw_title = str(entry.get("title") or "")
    if raw_title:
        cleaned_title = tracking._clean_site_title(raw_title, source)
        if cleaned_title and cleaned_title != raw_title:
            updates["title"] = cleaned_title
    cover = meta["cover_image"]
    stored_cover = str(entry.get("cover_image") or "").strip()
    clean_stored = _clean_cover_url(stored_cover) if stored_cover else ""
    missing_cover = not clean_stored
    stale_cover = bool(clean_stored and clean_stored != stored_cover)
    current_latest = _positive_int(entry.get("latest_aired_unit")) or 0
    if cover and (missing_cover or stale_cover):
        updates["cover_image"] = cover
    elif stale_cover:
        updates["cover_image"] = clean_stored
    latest = meta["latest_aired_unit"]
    if latest:
        total = entry.get("total_units")
        if isinstance(total, int) and total > 0:
            latest = min(latest, total)
        if latest > current_latest:
            updates["latest_aired_unit"] = latest
    # Entries created by older mobile builds only had the default FINISHED
    # status and no cover/chapter metadata.  Repair that once when the first
    # site metadata arrives; later desktop status edits are left alone.
    if (
        missing_cover
        and current_latest == 0
        and meta["status"]
        and str(entry.get("status") or "").upper() == "FINISHED"
    ):
        updates["status"] = meta["status"]
    if not updates:
        return entry
    try:
        return entries.update_entry(int(entry_id), updates)
    except AppError:
        logger.exception("Could not enrich mobile-added entry %s from site metadata", entry_id)
        return entry


def _find_linked_entry(source: str, series_key: str, series_url: str) -> tuple[int, int | None] | None:
    with read_session() as conn:
        row = conn.execute(
            "SELECT entry_id FROM tracking_links WHERE source = ? "
            "AND (series_key = ? OR series_url = ?) LIMIT 1",
            (source, series_key, series_url),
        ).fetchone()
        if row:
            entry_id = int(row["entry_id"])
            season_row = conn.execute(
                "SELECT season_index FROM tracking_season_links WHERE entry_id = ? AND source = ? "
                "AND (series_key = ? OR series_url = ?) LIMIT 1",
                (entry_id, source, series_key, series_url),
            ).fetchone()
            return entry_id, int(season_row["season_index"]) if season_row else 0
        row = conn.execute(
            "SELECT entry_id, season_index FROM tracking_season_links WHERE source = ? "
            "AND (series_key = ? OR series_url = ?) ORDER BY updated_at DESC LIMIT 1",
            (source, series_key, series_url),
        ).fetchone()
        if row:
            return int(row["entry_id"]), int(row["season_index"])
    return None


def _configure_mobile_season(
    session: dict[str, Any], entry: dict[str, Any], season_row: dict[str, Any] | None
) -> None:
    rows = session.get("season_rows") or []
    if not rows or session.get("source") != tracking.ANIME_SOURCE or not isinstance(season_row, dict):
        return
    session["focus_season"] = season_row
    session["season"] = season_row
    session["season_offset"] = int(season_row.get("offset") or 0)
    session["focus_aliases"] = list(
        season_row.get("aliases") or [tracking._normalize_title(season_row.get("title") or "")]
    )
    session["focus_title"] = season_row.get("title") or session["entry_title"]
    session["focus_year"] = season_row.get("year") or session.get("entry_year")
    session["focus_units"] = int(season_row.get("episodes") or 0)
    session["focus_format"] = season_row.get("format") or session.get("entry_format")
    session["search_query"] = season_row.get("title") or session["entry_title"]
    offset = int(season_row.get("offset") or 0)
    episodes = max(1, int(season_row.get("episodes") or 1))
    progress = int(entry.get("progress") or 0)
    if session.get("caught_up"):
        local = int(season_row.get("progress") or 0)
        if local <= 0:
            local = progress - offset
        local = max(1, min(episodes, local or episodes))
    else:
        local = progress + 1 - offset
        local = max(1, min(episodes, local))
    session["target_unit"] = local
    session["global_target"] = offset + local
    link = tracking.get_season_link(int(entry["id"]), session["source"], int(season_row["index"]))
    if link is not None:
        session["link"] = link


def _season_row_for_index(session: dict[str, Any], index: int | None) -> dict[str, Any] | None:
    rows = session.get("season_rows") or []
    if index is None:
        return None
    for row in rows:
        if int(row.get("index") or 0) == int(index):
            return row
    return None


def _build_mobile_session(
    device_id: str,
    tab_id: str,
    entry: dict[str, Any],
    source: str,
    *,
    season_row: dict[str, Any] | None = None,
    confirmed_link: tuple[str, str, str | None] | None = None,
) -> dict[str, Any]:
    session = tracking.build_entry_session(entry, queue_initial=False)
    session["mobile"] = True
    session["device_id"] = device_id
    session["tab_id"] = tab_id
    if source == tracking.ANIME_SOURCE and season_row is not None:
        _configure_mobile_season(session, entry, season_row)
        # Re-resolve the link for the newly selected season.
        link = tracking.get_season_link(int(entry["id"]), source, int(season_row["index"]))
        session["link"] = link
        tracking._bind_season_to_link(session, link)
        if confirmed_link is not None:
            url, title, _unused = confirmed_link
            season_index = int(season_row["index"])
            saved = tracking.upsert_link(
                int(entry["id"]),
                source,
                url,
                title,
                season_index=season_index,
                season_title=str(season_row.get("title") or "") or None,
            )
            session["link"] = saved
            tracking._bind_season_to_link(session, saved)
    elif confirmed_link is not None:
        url, title, _unused = confirmed_link
        season_index, season_title = tracking._session_link_scope(session)
        saved = tracking.upsert_link(
            int(entry["id"]),
            source,
            url,
            title,
            season_index=season_index,
            season_title=season_title,
        )
        session["link"] = saved
        tracking._bind_season_to_link(session, saved)
    return session


def _score_entry_against_series(
    entry: dict[str, Any],
    source: str,
    candidate: dict[str, Any],
) -> tuple[float, str, dict[str, Any] | None]:
    base = tracking.build_entry_session(entry, queue_initial=False)
    raw = {
        "url": candidate["url"],
        "title": candidate["title"],
        "context": candidate.get("context") or "",
        "year": candidate.get("year"),
        "format": candidate.get("format"),
        "units": candidate.get("units"),
    }
    annotated = tracking._annotate_candidate(source, raw)
    if annotated is None:
        return 0.0, "invalid series URL", None
    emitted = dict(annotated)

    def score_with(
        aliases: list[str],
        title: str,
        year: Any,
        fmt: Any,
        units: Any,
    ) -> tuple[float, str]:
        probe = dict(base)
        probe["source"] = source
        probe["focus_aliases"] = [alias for alias in aliases if alias]
        probe["aliases"] = probe["focus_aliases"]
        probe["focus_title"] = title
        probe["entry_title"] = title
        probe["focus_year"] = year
        probe["entry_year"] = year
        probe["focus_format"] = fmt
        probe["entry_format"] = fmt
        probe["focus_units"] = units
        probe["total_units"] = units
        item = dict(emitted)
        score, note = tracking._score_candidate(probe, item)
        return float(score), str(note)

    best_score, best_note = score_with(
        list(base.get("aliases") or []),
        entry.get("title") or "",
        tracking._entry_year(entry),
        base.get("entry_format"),
        entry.get("total_units"),
    )
    best_row: dict[str, Any] | None = None
    for row in base.get("season_rows") or []:
        row_score, row_note = score_with(
            list(row.get("aliases") or [tracking._normalize_title(row.get("title") or "")]),
            row.get("title") or "",
            row.get("year") or tracking._entry_year(entry),
            row.get("format") or base.get("entry_format"),
            row.get("episodes"),
        )
        if row_score > best_score:
            best_score, best_note, best_row = row_score, row_note, row
        elif row_score == best_score and best_row is None:
            # Entry-level aliases include every season title, so a site page
            # for one season can tie the base entry score.  Bind the row whose
            # own title matched (ties keep the earliest matching row).
            best_row = row
    return round(best_score, 3), best_note, best_row


def _rank_mobile_entries(
    source: str,
    series: dict[str, Any],
    excluded: set[str] | None = None,
) -> list[dict[str, Any]]:
    media_type = "ANIME" if source == tracking.ANIME_SOURCE else "MANGA"
    try:
        all_entries = entries.list_entries(media_type)
    except Exception:
        all_entries = []
    candidate = {
        "url": series["url"],
        "title": series.get("title") or "",
        "context": "",
    }
    if not candidate["title"]:
        return []
    excluded = excluded or set()
    ranked: list[dict[str, Any]] = []
    for entry in all_entries:
        if entry.get("media_type") != media_type:
            continue
        token = f"{entry['id']}:{series['key']}"
        if token in excluded:
            continue
        score, note, row = _score_entry_against_series(entry, source, candidate)
        if score <= 0:
            continue
        ranked.append(
            {
                "entry": entry,
                "entry_id": int(entry["id"]),
                "title": entry.get("title") or "",
                "score": score,
                "match_note": note,
                "season_row": row,
            }
        )
    ranked.sort(key=lambda item: (-item["score"], item["title"]))
    return ranked


def _series_kind(source: str) -> str:
    return "anime" if source == tracking.ANIME_SOURCE else "manga"


def _add_entry_action(series: dict[str, Any], source: str, *, primary: bool) -> dict[str, Any]:
    title = tracking._clean_site_title(series.get("title") or "", source) or "this series"
    return {
        "id": "add_entry",
        "value": None,
        "label": f"Add “{title}” as new {_series_kind(source)}",
        "primary": primary,
    }


def _choice_overlay(
    series: dict[str, Any],
    ranked: list[dict[str, Any]],
    source: str,
    *,
    rejected: bool = False,
) -> dict[str, Any]:
    actions: list[dict[str, Any]] = []
    for index, item in enumerate(ranked[:5]):
        score_pct = int(round(float(item["score"]) * 100))
        label = f"{item['title']} ({score_pct}% match)"
        actions.append(
            {
                "id": "choose_entry",
                "value": item["entry_id"],
                "label": label,
                "primary": index == 0,
            }
        )
    actions.append(_add_entry_action(series, source, primary=False))
    actions.append({"id": "dismiss", "label": "Not now", "primary": False})
    title = "Which list title is this?"
    body = (
        f"Found “{series.get('title') or series['key']}” on the site. "
        "Pick the matching title from your list once — it will be remembered. "
        "Nothing fit? Add it to your list here."
    )
    if rejected:
        title = "Pick the right title"
        body = "That link was not the right one. " + body
    return {
        "id": f"mobile-choose:{series['key']}:{','.join(str(item['entry_id']) for item in ranked[:5])}",
        "tone": "brand",
        "title": title,
        "body": body,
        "actions": actions,
    }


def _unmatched_overlay(
    series: dict[str, Any], ranked: list[dict[str, Any]], source: str
) -> dict[str, Any]:
    if ranked:
        return _choice_overlay(series, ranked, source)
    kind = _series_kind(source)
    return {
        "id": f"mobile-unmatched:{series['key']}",
        "tone": "warn",
        "title": "Not in your list yet",
        "body": (
            f"Found “{series.get('title') or series['key']}” on the site, but it is not in your list. "
            f"Add it as a new {kind} to start tracking it from this page."
        ),
        "actions": [
            _add_entry_action(series, source, primary=True),
            {"id": "dismiss", "label": "Not now", "primary": False},
        ],
    }


def _resolve_mobile_session(
    device_id: str,
    tab_id: str,
    context: dict[str, Any],
    source: str,
    facts: dict[str, Any],
    *,
    force_choice: bool = False,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    series = _observed_series(source, facts)
    if series is None:
        return None, None
    context["series"] = series
    context["source"] = source

    linked = _find_linked_entry(source, series["key"], series["url"])
    if linked is not None:
        entry_id, season_index = linked
        try:
            entry = entries.get_entry(entry_id)
        except NotFoundError:
            entry = None
        expected_media = "ANIME" if source == tracking.ANIME_SOURCE else "MANGA"
        if entry is not None and entry.get("media_type") == expected_media:
            probe = tracking.build_entry_session(entry, queue_initial=False)
            row = _season_row_for_index(probe, season_index) if source == tracking.ANIME_SOURCE else None
            session = _build_mobile_session(
                device_id, tab_id, entry, source, season_row=row
            )
            if session.get("link") is None:
                # The link table matched, but the season lookup did not; use
                # the matched series itself as a confirmed link.
                season_index_scope, season_title = tracking._session_link_scope(session)
                saved = tracking.upsert_link(
                    entry_id,
                    source,
                    series["url"],
                    series.get("title") or series["key"],
                    season_index=season_index_scope,
                    season_title=season_title,
                )
                session["link"] = saved
                tracking._bind_season_to_link(session, saved)
            _SESSIONS[(device_id, tab_id)] = session
            return session, None

    excluded = set(context.get("rejected_series") or [])
    ranked = _rank_mobile_entries(source, series, excluded=excluded)
    if not ranked:
        context["choices"] = []
        overlay = _unmatched_overlay(series, ranked, source)
        context["last_overlay"] = overlay
        if context.get("dismissed_choice_for") == series["key"] and not force_choice:
            return None, None
        return None, overlay

    confident = (
        not force_choice
        and float(ranked[0]["score"]) >= tracking.CONFIRM_SCORE
        and (
            len(ranked) == 1
            or float(ranked[0]["score"]) - float(ranked[1]["score"]) >= tracking.CONFIRM_GAP
        )
    )
    if confident:
        top = ranked[0]
        entry = top["entry"]
        session = _build_mobile_session(
            device_id, tab_id, entry, source, season_row=top.get("season_row")
        )
        provisional = {
            "id": None,
            "entry_id": int(entry["id"]),
            "source": source,
            "series_key": series["key"],
            "series_url": series["url"],
            "series_title": series.get("title") or entry.get("title") or "",
            "pending": True,
            "season_title": (
                str(top["season_row"].get("title") or "") or None
                if isinstance(top.get("season_row"), dict)
                else None
            ),
        }
        session["link"] = provisional
        if source == tracking.ANIME_SOURCE and isinstance(top.get("season_row"), dict):
            _configure_mobile_season(session, entry, top["season_row"])
            session["link"] = provisional
        tracking._bind_season_to_link(session, provisional)
        session["phase"] = "confirming"
        session["phase_text"] = "Confirm this series to start tracking."
        _SESSIONS[(device_id, tab_id)] = session
        context["choices"] = []
        return session, None

    context["choices"] = [item["entry_id"] for item in ranked[:5]]
    overlay = _choice_overlay(series, ranked, source, rejected=force_choice)
    context["last_overlay"] = overlay
    if context.get("dismissed_choice_for") == series["key"] and not force_choice:
        return None, None
    return None, overlay


def _sync_session_from_entry(session: dict[str, Any]) -> tuple[dict[str, Any] | None, int, bool]:
    try:
        with read_session() as conn:
            entry = entries.get_entry(int(session["entry_id"]), conn=conn)
            epoch = tracking.progress_epoch(int(entry["id"]), conn=conn)
    except NotFoundError:
        session["phase"] = "error"
        session["phase_text"] = "The linked title was removed from your list."
        _SESSIONS.pop((str(session.get("device_id")), str(session.get("tab_id"))), None)
        return None, 0, False
    session["progress"] = int(entry.get("progress") or 0)
    session["total_units"] = entry.get("total_units")
    session["entry_status"] = entry.get("status")
    progress = int(entry.get("progress") or 0)
    total = entry.get("total_units")
    session["caught_up"] = bool(
        isinstance(total, int) and total > 0 and progress >= total
    )
    # If progress was undone (or edited down) on the desktop, let the next
    # fresh observation of the same page be recognized again.  Stale queued
    # observations are still blocked by the epoch guard.
    current = session.get("current_unit")
    if isinstance(current, dict) and current.get("completed"):
        current_global = int(current.get("global_number") or current.get("number") or 0)
        if current_global > progress:
            current["completed"] = False
    return entry, epoch, False


def _process_session_observation(
    session: dict[str, Any],
    obs: dict[str, Any],
    *,
    client_epoch: int,
    current_epoch: int,
    preserve_suggested: bool = False,
) -> None:
    """Run the shared snapshot engine for one mobile observation."""

    session["suppress_progress"] = bool(client_epoch < current_epoch)
    facts = obs.get("facts") if isinstance(obs.get("facts"), dict) else {}
    top = {
        "href": str(obs.get("href") or ""),
        "title": str(obs.get("title") or ""),
        "visibility": str(obs.get("visibility") or "visible"),
        "facts": facts,
    }
    reader = obs.get("reader")
    if not isinstance(reader, dict):
        reader = facts.get("reader")
    if isinstance(reader, dict):
        top["reader"] = reader
    snapshots = [
        dict(item)
        for item in (obs.get("snapshots") if isinstance(obs.get("snapshots"), list) else [])
        if isinstance(item, dict)
    ][:12]
    try:
        tracking._process_snapshot(session, top, snapshots)
        link = session.get("link")
        current = session.get("current_unit")
        if (
            isinstance(link, dict)
            and link.get("pending")
            and session.get("overlay") is None
            and not (isinstance(current, dict) and current.get("completed"))
        ):
            tracking._set_overlay(
                session,
                tracking._pending_link_overlay(
                    session, link, started=bool(isinstance(current, dict))
                ),
            )
    finally:
        session["suppress_progress"] = False
        session.pop("pending_navigate", None)
        # Mobile never redirects automatically except for an explicit home
        # launch marker; otherwise navigation follows an explicit action.
        if not preserve_suggested:
            session.pop("suggested_navigate", None)


def _entry_summary(entry: dict[str, Any], session: dict[str, Any] | None, epoch: int) -> dict[str, Any]:
    current = session.get("current_unit") if isinstance(session, dict) else None
    return {
        "id": int(entry["id"]),
        "title": entry.get("title"),
        "media_type": entry.get("media_type"),
        "progress": int(entry.get("progress") or 0),
        "total_units": entry.get("total_units"),
        "user_completed": bool(entry.get("user_completed")),
        "status": entry.get("status"),
        "epoch": epoch,
        "current_unit": current.get("number") if isinstance(current, dict) else None,
        "current_label": current.get("label") if isinstance(current, dict) else None,
        "current_global": current.get("global_number") if isinstance(current, dict) else None,
        "completed": bool(current.get("completed")) if isinstance(current, dict) else False,
    }


def _launch_url(url: str) -> str:
    """Mark a home-screen launch so the first series observation opens the target unit."""

    if not url:
        return url
    separator = "&" if "#" in url else "#"
    return f"{url}{separator}at-launch=1"


def _requested_launch(href: str) -> bool:
    try:
        fragment = urlsplit(str(href or "")).fragment
    except ValueError:
        return False
    return "at-launch=1" in fragment.split("&")


def _library_item(entry: dict[str, Any]) -> dict[str, Any]:
    """Serialize one list entry for the native Android tracker home screen."""

    session = tracking.build_entry_session(entry, queue_initial=False)
    epoch = tracking.progress_epoch(int(entry["id"]))
    summary = _entry_summary(entry, session, epoch)
    progress = int(entry.get("progress") or 0)
    total = entry.get("total_units")
    total_int = int(total) if isinstance(total, int) and total > 0 else None
    caught_up = bool(total_int is not None and progress >= total_int)
    target = int(session.get("target_unit") or 1)
    link = session.get("link")
    linked = isinstance(link, dict) and not bool(link.get("pending"))
    if linked:
        next_url = _launch_url(tracking._series_navigate_url(session, link))
    else:
        next_url = tracking._search_url(session)
    next_label = tracking._unit_label(session, target, None)
    if session["source"] == tracking.ANIME_SOURCE:
        next_label = f"Episode {target}"
    else:
        next_label = f"Chapter {target}"
    season = session.get("season") if isinstance(session.get("season"), dict) else None
    item = dict(summary)
    item.update(
        {
            "title": tracking._clean_site_title(
                str(entry.get("title") or ""),
                session["source"],
            )
            or entry.get("title"),
            "cover_url": _clean_cover_url(entry.get("cover_image")),
            "source": session["source"],
            "source_label": "AnimePahe" if session["source"] == tracking.ANIME_SOURCE else "WeebCentral",
            "season_title": season.get("title") if season else None,
            "target_unit": target,
            "next_label": next_label,
            "next_url": next_url,
            "linked": linked,
            "caught_up": caught_up,
            "progress_label": f"{progress}/{total_int}" if total_int else str(progress),
            "status": entry.get("status") or "",
            "latest_aired_unit": entry.get("latest_aired_unit"),
            "next_release": entry.get("next_release"),
            "updated_at": entry.get("updated_at"),
        }
    )
    return item


def build_library_payload() -> dict[str, Any]:
    """Current list with ready-to-open next-unit targets for the phone app."""

    items: list[dict[str, Any]] = []
    for entry in entries.list_entries():
        try:
            items.append(_library_item(entry))
        except Exception:
            logger.exception("Could not build mobile library item for entry %s", entry.get("id"))
    return {
        "ok": True,
        "api_version": API_VERSION,
        "server_time": utc_now_iso(),
        "count": len(items),
        "entries": items,
    }


def _response(
    *,
    ok: bool = True,
    event_id: str | None = None,
    session: dict[str, Any] | None = None,
    entry: dict[str, Any] | None = None,
    epoch: int | None = None,
    overlay: dict[str, Any] | None = None,
    navigate: str | None = None,
    stale: bool = False,
    message: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "ok": bool(ok),
        "api_version": API_VERSION,
        "server_time": utc_now_iso(),
    }
    if event_id:
        payload["event_id"] = event_id
    if message:
        payload["message"] = message
    if session is not None and entry is not None:
        if epoch is None:
            epoch = tracking.progress_epoch(int(entry["id"]))
        tracking._prune_overlay(session)
        if overlay is None:
            overlay = session.get("overlay")
        elif overlay:
            session["overlay"] = overlay
        payload.update(
            {
                "tracked": True,
                "entry_id": int(entry["id"]),
                "entry": _entry_summary(entry, session, int(epoch)),
                "entry_epoch": int(epoch),
                "epochs": {str(entry["id"]): int(epoch)},
                "overlay": overlay,
                "navigate": navigate,
                "linked": bool(session.get("link")) and not bool((session.get("link") or {}).get("pending")),
                "link_pending": bool((session.get("link") or {}).get("pending")),
                "phase": session.get("phase"),
                "phase_text": session.get("phase_text"),
                "current_unit": (
                    {
                        "number": session["current_unit"].get("number"),
                        "global_number": session["current_unit"].get("global_number"),
                        "label": session["current_unit"].get("label"),
                        "completed": bool(session["current_unit"].get("completed")),
                    }
                    if isinstance(session.get("current_unit"), dict)
                    else None
                ),
                "season_title": (
                    session["season"].get("title")
                    if isinstance(session.get("season"), dict)
                    else None
                ),
                "stale": bool(stale),
            }
        )
    else:
        payload.update(
            {
                "tracked": False,
                "overlay": overlay,
                "navigate": navigate,
                "stale": bool(stale),
            }
        )
    return payload


def _handle_observe(device: dict[str, Any], req: ObserveRequest) -> dict[str, Any]:
    device_id = str(device["id"])
    key = (device_id, req.tab_id)
    context = _TAB_CONTEXT.setdefault(
        key,
        {
            "last_observe": None,
            "choices": [],
            "rejected_series": set(),
            "series": None,
            "source": None,
        },
    )
    obs = req.model_dump()
    context["last_observe"] = obs
    href = str(req.href or "")
    source = tracking._detect_source(href)
    if source is None:
        return _response(event_id=req.event_id, overlay=None)

    facts = req.facts if isinstance(req.facts, dict) else {}
    series = _observed_series(source, facts)

    session = _SESSIONS.get(key)
    if session is not None:
        if session.get("source") != source:
            _SESSIONS.pop(key, None)
            session = None
        elif series is not None:
            link = session.get("link")
            link_key = str(link.get("series_key") or "") if isinstance(link, dict) else ""
            if link_key and link_key != series["key"]:
                # The user opened a different series (or another season page).
                # Try to bind a remembered season link for the same entry first.
                rebound = None
                if source == tracking.ANIME_SOURCE and session.get("season_rows"):
                    try:
                        entry = entries.get_entry(int(session["entry_id"]))
                    except NotFoundError:
                        entry = None
                    if entry is not None:
                        for row in tracking._season_rows(entry):
                            row_link = tracking.get_season_link(
                                int(entry["id"]), source, int(row["index"])
                            )
                            if row_link and str(row_link.get("series_key") or "") == series["key"]:
                                _configure_mobile_season(session, entry, row)
                                session["link"] = row_link
                                tracking._bind_season_to_link(session, row_link)
                                rebound = session
                                break
                if rebound is None:
                    _SESSIONS.pop(key, None)
                    session = None

    if session is None:
        session, choice_overlay = _resolve_mobile_session(
            device_id, req.tab_id, context, source, facts
        )
        if session is None:
            return _response(event_id=req.event_id, overlay=choice_overlay)

    entry, epoch, _ = _sync_session_from_entry(session)
    if entry is None:
        _SESSIONS.pop(key, None)
        return _response(event_id=req.event_id, overlay=None, ok=False, message="Entry was removed.")

    if (
        series is not None
        and isinstance(session.get("link"), dict)
        and not session["link"].get("pending")
    ):
        enriched = _enrich_entry_from_series(
            int(session["entry_id"]), series, facts, entry=entry, source=source
        )
        if enriched is not None and enriched is not entry:
            entry = enriched
            session["progress"] = int(entry.get("progress") or 0)
            session["total_units"] = entry.get("total_units")
            session["entry_status"] = entry.get("status")
        if _needs_anilist_metadata(entry):
            # Older phone-added entries had no AniList id/genres; repair them
            # in the background on the next linked page observation so the
            # request never waits on a third-party network call.
            _schedule_anilist_enrichment(
                int(session["entry_id"]),
                tracking._clean_site_title(
                    series.get("title") or entry.get("title") or "", source
                ),
                str(entry.get("media_type") or "MANGA"),
                include_seasons=False,
            )

    client_epoch = _epochs_for_request(req.epochs, int(entry["id"]))
    stale = bool(client_epoch < epoch)
    launch_requested = _requested_launch(href) or bool(session.get("launch_requested"))
    if launch_requested:
        session["launch_requested"] = True
    _process_session_observation(
        session,
        obs,
        client_epoch=client_epoch,
        current_epoch=epoch,
        preserve_suggested=launch_requested,
    )
    entry, epoch, _ = _sync_session_from_entry(session)
    if entry is None:
        return _response(event_id=req.event_id, overlay=None, ok=False, message="Entry was removed.")
    navigate = None
    link = session.get("link")
    if (
        launch_requested
        and isinstance(link, dict)
        and not link.get("pending")
        and not bool(session.get("caught_up"))
    ):
        suggested = session.get("suggested_navigate")
        if isinstance(suggested, str) and suggested:
            navigate = suggested
    if navigate is not None or session.get("caught_up"):
        # One home-screen launch yields at most one navigation directive;
        # keeping the flag would redirect every later page load on the unit.
        session.pop("launch_requested", None)
        session.pop("suggested_navigate", None)
    return _response(
        event_id=req.event_id,
        session=session,
        entry=entry,
        epoch=epoch,
        stale=stale,
        navigate=navigate,
    )


def _candidate_entry_id(value: Any) -> int:
    try:
        entry_id = int(value)
    except (TypeError, ValueError):
        raise ValidationError("Unknown list title.") from None
    if entry_id <= 0:
        raise ValidationError("Unknown list title.")
    return entry_id


def _handle_action(
    device: dict[str, Any],
    req: ActionRequest,
    *,
    prefetched_anilist: dict[str, Any] | None = None,
) -> dict[str, Any]:
    device_id = str(device["id"])
    key = (device_id, req.tab_id)
    context = _TAB_CONTEXT.get(key) or {}
    session = _SESSIONS.get(key)
    action = str(req.action or "").strip()
    value = req.value

    if action == "choose_entry":
        entry_id = _candidate_entry_id(value)
        series = context.get("series")
        source = context.get("source")
        if not isinstance(series, dict) or not source:
            return _response(
                event_id=req.event_id,
                ok=False,
                overlay={
                    "id": "mobile-stale-page",
                    "tone": "warn",
                    "title": "Reload the page",
                    "body": "The site page changed before it could be linked. Reload and try again.",
                    "actions": [{"id": "dismiss", "label": "OK", "primary": True}],
                },
            )
        try:
            entry = entries.get_entry(entry_id)
        except NotFoundError:
            return _response(
                event_id=req.event_id,
                ok=False,
                message="That title is no longer in your list.",
            )
        expected_type = "ANIME" if source == tracking.ANIME_SOURCE else "MANGA"
        if entry.get("media_type") != expected_type:
            return _response(
                event_id=req.event_id,
                ok=False,
                message="That title is for a different media type.",
            )
        matches = _rank_mobile_entries(source, series)
        chosen = next((item for item in matches if item["entry_id"] == entry_id), None)
        row = chosen.get("season_row") if chosen else None
        if row is None and source == tracking.ANIME_SOURCE:
            rows = tracking._season_rows(entry)
            if rows:
                row = tracking._match_season_row(rows, series.get("title")) or (
                    rows[0] if len(rows) == 1 else None
                )
        season_row = row
        session = _build_mobile_session(
            device_id,
            req.tab_id,
            entry,
            source,
            season_row=season_row,
            confirmed_link=(series["url"], series.get("title") or entry.get("title"), None),
        )
        session["revision"] = int(session.get("revision") or 0) + 1
        session["phase"] = "linked"
        session["phase_text"] = "Linked. Tracking your next unit."
        session["overlay"] = None
        _SESSIONS[key] = session
        context["rejected_series"] = set()
        context["choices"] = []
        context["last_overlay"] = None
        context["dismissed_choice_for"] = None
        tracking._show_toast(
            session,
            f"Linked to “{series.get('title') or entry.get('title')}”",
            f"Saved for “{entry.get('title')}”.",
            3200,
        )
        obs = context.get("last_observe")
        epoch = tracking.progress_epoch(entry_id)
        stale = False
        if isinstance(obs, dict):
            client_epoch = _epochs_for_request(req.epochs, entry_id)
            stale = bool(client_epoch < epoch)
            _process_session_observation(
                session, obs, client_epoch=client_epoch, current_epoch=epoch
            )
        entry, epoch, _ = _sync_session_from_entry(session)
        if entry is None:
            return _response(event_id=req.event_id, ok=False, message="Entry was removed.")
        return _response(
            event_id=req.event_id,
            session=session,
            entry=entry,
            epoch=epoch,
            stale=stale,
        )

    if action == "add_entry":
        series = context.get("series")
        source = context.get("source")
        if not isinstance(series, dict) or not source or not series.get("url"):
            return _response(
                event_id=req.event_id,
                ok=False,
                overlay={
                    "id": "mobile-stale-page",
                    "tone": "warn",
                    "title": "Reload the page",
                    "body": "The site page changed before it could be added. Reload and try again.",
                    "actions": [{"id": "dismiss", "label": "OK", "primary": True}],
                },
            )
        expected_type = "ANIME" if source == tracking.ANIME_SOURCE else "MANGA"
        title = tracking._clean_site_title(series.get("title") or "", source)
        if not title:
            title = tracking._clean_site_title(series.get("key") or "", source) or "Untitled"
        entry = None
        linked = _find_linked_entry(source, str(series.get("key") or ""), str(series.get("url") or ""))
        if linked is not None:
            try:
                existing = entries.get_entry(int(linked[0]))
            except NotFoundError:
                existing = None
            if existing is not None and existing.get("media_type") == expected_type:
                entry = existing
        obs = context.get("last_observe")
        obs_facts = (
            obs.get("facts")
            if isinstance(obs, dict) and isinstance(obs.get("facts"), dict)
            else {}
        )
        meta = _series_metadata(obs_facts, series)
        if entry is None:
            payload: dict[str, Any] = {"title": title, "media_type": expected_type}
            if meta["cover_image"]:
                payload["cover_image"] = meta["cover_image"]
            if meta["latest_aired_unit"]:
                payload["latest_aired_unit"] = meta["latest_aired_unit"]
            if meta["status"]:
                payload["status"] = meta["status"]
            entry = entries.add_manual_entry(payload)
        else:
            enriched = _enrich_entry_from_series(
                int(entry["id"]), series, obs_facts, source=source
            )
            if enriched is not None:
                entry = enriched
        if (
            isinstance(prefetched_anilist, dict)
            and prefetched_anilist.get("title") == title
            and prefetched_anilist.get("media_type") == expected_type
            and isinstance(prefetched_anilist.get("media"), dict)
            and _needs_anilist_metadata(entry)
        ):
            try:
                meta_entry = entries.apply_anilist_metadata(
                    int(entry["id"]),
                    prefetched_anilist["media"],
                    include_seasons=True,
                )
                if isinstance(meta_entry, dict):
                    entry = meta_entry
            except Exception:
                logger.exception("Could not apply AniList metadata to new entry %s", entry.get("id"))
        entry_id = int(entry["id"])
        session = _build_mobile_session(
            device_id,
            req.tab_id,
            entry,
            source,
            confirmed_link=(series["url"], title, None),
        )
        session["revision"] = int(session.get("revision") or 0) + 1
        session["phase"] = "linked"
        session["phase_text"] = "Added to your list. Tracking this page."
        session["overlay"] = None
        _SESSIONS[key] = session
        context["choices"] = []
        context["last_overlay"] = None
        context["dismissed_choice_for"] = None
        tracking._show_toast(
            session,
            f"Added ?{entry.get('title') or title}?",
            f"Saved as a new {_series_kind(source)} and linked to this site page.",
            3600,
        )
        epoch = tracking.progress_epoch(entry_id)
        stale = False
        if isinstance(obs, dict):
            client_epoch = _epochs_for_request(req.epochs, entry_id)
            stale = bool(client_epoch < epoch)
            _process_session_observation(
                session, obs, client_epoch=client_epoch, current_epoch=epoch
            )
        entry, epoch, _ = _sync_session_from_entry(session)
        if entry is None:
            return _response(event_id=req.event_id, ok=False, message="Entry was removed.")
        return _response(
            event_id=req.event_id,
            session=session,
            entry=entry,
            epoch=epoch,
            stale=stale,
        )

    if action == "reject_candidate":
        if session is not None and isinstance(session.get("link"), dict) and session["link"].get("pending"):
            link = session["link"]
            series = {
                "key": str(link.get("series_key") or ""),
                "url": str(link.get("series_url") or ""),
                "title": str(link.get("series_title") or ""),
            }
            rejected = context.setdefault("rejected_series", set())
            rejected.add(f"{session['entry_id']}:{series['key']}")
            _SESSIONS.pop(key, None)
            source = str(session.get("source") or context.get("source") or "")
            if source and series["key"]:
                context["series"] = series
                context["source"] = source
                ranked = _rank_mobile_entries(source, series, excluded=rejected)
                context["choices"] = [item["entry_id"] for item in ranked[:5]]
                overlay = (
                    _choice_overlay(series, ranked, source, rejected=True)
                    if ranked
                    else _unmatched_overlay(series, [], source)
                )
                return _response(event_id=req.event_id, overlay=overlay)
        return _response(event_id=req.event_id, overlay=None)

    if action == "manual_mark":
        if session is None:
            return _response(
                event_id=req.event_id,
                ok=False,
                message="Open a tracked episode or chapter first.",
            )
        entry, epoch, _ = _sync_session_from_entry(session)
        if entry is None:
            return _response(event_id=req.event_id, ok=False, message="Entry was removed.")
        client_epoch = _epochs_for_request(req.epochs, int(entry["id"]))
        if client_epoch < epoch:
            return _response(
                event_id=req.event_id,
                session=session,
                entry=entry,
                epoch=epoch,
                stale=True,
                overlay={
                    "id": f"mobile-stale-epoch:{entry['id']}:{epoch}",
                    "tone": "warn",
                    "title": "Progress changed",
                    "body": "An earlier update was undone after this page loaded. Your list already has the newer progress.",
                    "actions": [{"id": "dismiss", "label": "OK", "primary": True}],
                },
            )
        current = session.get("current_unit")
        if not isinstance(current, dict):
            obs = context.get("last_observe")
            facts = obs.get("facts") if isinstance(obs, dict) and isinstance(obs.get("facts"), dict) else {}
            page_unit = facts.get("pageUnit") if isinstance(facts.get("pageUnit"), dict) else None
            number = tracking._unit_number_from(
                (page_unit or {}).get("number"),
                (page_unit or {}).get("label"),
                (page_unit or {}).get("title"),
            )
            if number and number > 0:
                local, global_number, row = tracking._map_site_unit(session, number)
                if local <= 0:
                    local = number
                    global_number = number + int(session.get("season_offset") or 0)
                label = tracking._unit_label(session, local, None, season_row=row)
                session["current_unit"] = {
                    "number": number,
                    "global_number": global_number,
                    "label": label,
                    "url": str((obs or {}).get("href") or ""),
                    "first_seen": time.monotonic(),
                    "completed": False,
                    "visibility_seen": True,
                }
                current = session["current_unit"]
        if not isinstance(current, dict):
            return _response(
                event_id=req.event_id,
                ok=False,
                message="Open an episode or chapter page first.",
            )
        global_number = int(current.get("global_number") or current.get("number") or 0)
        label = str(current.get("label") or f"Item {global_number}")
        updated = tracking._apply_progress(
            session, global_number, label, reason="marked manually"
        )
        current["completed"] = True
        if isinstance(session.get("link"), dict) and session["link"].get("pending"):
            tracking._persist_pending_link(session, quiet=True)
        if updated is not None:
            tracking._show_toast(
                session,
                f"{label} marked as {'watched' if session['media_type'] == 'ANIME' else 'read'}",
                f"“{session['entry_title']}” is now at {session.get('progress')}/{session.get('total_units') or '?'}.",
                4200,
            )
        else:
            tracking._show_toast(
                session,
                "Already up to date",
                f"“{session['entry_title']}” is already at {session.get('progress')}/{session.get('total_units') or '?'}.",
                3200,
            )
        entry, epoch, _ = _sync_session_from_entry(session)
        if entry is None:
            return _response(event_id=req.event_id, ok=False, message="Entry was removed.")
        return _response(event_id=req.event_id, session=session, entry=entry, epoch=epoch)

    if session is None:
        if action == "dismiss" and context:
            context["last_overlay"] = None
            series = context.get("series") if isinstance(context.get("series"), dict) else None
            if series and series.get("key"):
                context["dismissed_choice_for"] = series["key"]
            return _response(event_id=req.event_id, overlay=None)
        return _response(event_id=req.event_id, overlay=None)
    if session is not None and action == "dismiss":
        # Also clear a transient mobile choice overlay stored only in context.
        if context:
            context["last_overlay"] = None
        session["overlay"] = None
        tracking._handle_action(session, action, value)
        entry, epoch, _ = _sync_session_from_entry(session)
        if entry is None:
            return _response(event_id=req.event_id, ok=False, overlay=None)
        return _response(event_id=req.event_id, session=session, entry=entry, epoch=epoch)

    entry, epoch, _ = _sync_session_from_entry(session)
    if entry is None:
        return _response(event_id=req.event_id, ok=False, message="Entry was removed.")

    if action == "confirm_candidate" and isinstance(session.get("link"), dict):
        session["suppress_progress"] = False
        tracking._handle_action(session, action, value)
        entry, epoch, _ = _sync_session_from_entry(session)
        if entry is None:
            return _response(event_id=req.event_id, ok=False, message="Entry was removed.")
        navigate = None
        if session.get("launch_requested"):
            suggested = session.get("suggested_navigate")
            if isinstance(suggested, str) and suggested:
                navigate = suggested
        if navigate is not None:
            session.pop("launch_requested", None)
            session.pop("suggested_navigate", None)
        return _response(
            event_id=req.event_id,
            session=session,
            entry=entry,
            epoch=epoch,
            navigate=navigate,
        )

    navigate: str | None = None
    session.pop("suggested_navigate", None)
    session.pop("launch_requested", None)
    tracking._handle_action(session, action, value)
    if action in {"next_unit", "next_season"}:
        session.pop("pending_navigate", None)
        navigate = session.pop("suggested_navigate", None)
    elif action in {"link_current_series", "relink_current"}:
        # Linking from the mobile link-page prompt persists the link; the user
        # stays on the current series page and picks an episode/chapter there.
        navigate = None
        session.pop("pending_navigate", None)
        session.pop("suggested_navigate", None)
    entry, epoch, _ = _sync_session_from_entry(session)
    if entry is None:
        return _response(event_id=req.event_id, ok=False, message="Entry was removed.")
    return _response(
        event_id=req.event_id,
        session=session,
        entry=entry,
        epoch=epoch,
        navigate=navigate,
    )


def process_observe(device: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    req = ObserveRequest.model_validate(data)
    event_id = req.event_id
    device_id = str(device["id"])
    cached = _dedupe_lookup(event_id, device_id)
    if cached is not None:
        return cached
    with _LOCK:
        cached = _dedupe_lookup(event_id, device_id)
        if cached is not None:
            return cached
        try:
            response = _handle_observe(device, req)
        except AppError:
            raise
        except Exception:
            logger.exception("Mobile observe failed")
            response = _response(
                event_id=event_id,
                ok=False,
                message="Tracking could not process this page update.",
            )
        _dedupe_store(event_id, device_id, response)
        return response


def process_action(device: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    req = ActionRequest.model_validate(data)
    event_id = req.event_id
    device_id = str(device["id"])
    cached = _dedupe_lookup(event_id, device_id)
    if cached is not None:
        return cached
    prefetched_anilist = None
    if req.action == "add_entry":
        prefetched_anilist = _prefetch_add_entry_anilist(device_id, req.tab_id)
    with _LOCK:
        cached = _dedupe_lookup(event_id, device_id)
        if cached is not None:
            return cached
        try:
            response = _handle_action(
                device, req, prefetched_anilist=prefetched_anilist
            )
        except AppError:
            raise
        except Exception:
            logger.exception("Mobile action failed")
            response = _response(
                event_id=event_id,
                ok=False,
                message="Tracking could not process that action.",
            )
        _dedupe_store(event_id, device_id, response)
        return response


# ---------------------------------------------------------------------------
# Android app self-update (served from the desktop build output)
# ---------------------------------------------------------------------------


def _android_apk_path() -> Path | None:
    """Locate the newest Android build the desktop can hand to a paired phone."""

    candidates: list[Path] = []
    override = os.getenv("ANIME_TRACKER_ANDROID_APK", "").strip()
    if override:
        candidates.append(Path(override).expanduser())
    candidates.extend(
        [
            config.ROOT_DIR / "android" / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk",
            config.bundle_dir() / "android" / "app-debug.apk",
            config.data_dir() / "android" / "app-debug.apk",
        ]
    )
    for candidate in candidates:
        try:
            if candidate.is_file() and candidate.stat().st_size > 0:
                return candidate.resolve()
        except OSError:
            continue
    return None


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _android_update_info() -> dict[str, Any]:
    """Metadata for the Android build currently sitting in the project folder."""

    path = _android_apk_path()
    if path is None:
        return {
            "ok": True,
            "available": False,
            "error": "No Android build is available on this computer yet.",
        }
    try:
        stat = path.stat()
    except OSError:
        return {
            "ok": True,
            "available": False,
            "error": "The Android build could not be read.",
        }
    sidecar = path.with_suffix(".json")
    try:
        sidecar_stat = sidecar.stat()
        sidecar_key = f"{sidecar_stat.st_mtime_ns}:{sidecar_stat.st_size}"
    except OSError:
        sidecar_key = "-"
    cache_key = f"{path}:{stat.st_mtime_ns}:{stat.st_size}:{sidecar_key}"
    cached = _ANDROID_UPDATE_CACHE.get("info")
    if _ANDROID_UPDATE_CACHE.get("key") == cache_key and isinstance(cached, dict):
        return dict(cached)

    meta: dict[str, Any] = {}
    if sidecar.is_file():
        try:
            parsed = json.loads(sidecar.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                meta = parsed
        except Exception:
            meta = {}
    try:
        version_code = int(meta.get("version_code") or 0)
    except (TypeError, ValueError):
        version_code = 0
    if version_code <= 0:
        return {
            "ok": True,
            "available": False,
            "error": "The Android build is missing update metadata. Rebuild the APK.",
        }
    info = {
        "ok": True,
        "available": True,
        "version_code": version_code,
        "version_name": str(meta.get("version_name") or "").strip(),
        "size": stat.st_size,
        "sha256": _file_sha256(path),
        "built_at": str(meta.get("built_at") or "").strip(),
        "apk_url": f"/api/mobile/v1/android/app.apk?v={version_code}",
    }
    _ANDROID_UPDATE_CACHE["key"] = cache_key
    _ANDROID_UPDATE_CACHE["info"] = info
    return dict(info)


# ---------------------------------------------------------------------------
# Separate mobile FastAPI app/listener
# ---------------------------------------------------------------------------


def create_mobile_app() -> FastAPI:
    mobile_app = FastAPI(
        title="Anime Tracker Phone API",
        version=config.APP_VERSION,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @mobile_app.middleware("http")
    async def mobile_guard(request: Request, call_next):
        response = None
        if not _allowed_host(request.headers.get("host") or ""):
            response = JSONResponse(
                status_code=403,
                content={"detail": {"code": "mobile_bad_host", "message": "Host not allowed."}},
            )
        elif not _allowed_origin(request.headers.get("origin")):
            response = JSONResponse(
                status_code=403,
                content={"detail": {"code": "mobile_bad_origin", "message": "Origin not allowed."}},
            )
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        # Deliberately no permissive CORS headers: only the extension
        # background page (moz-extension origin/no origin) may call this API.
        return response

    @mobile_app.exception_handler(AppError)
    async def mobile_app_error(_request: Request, exc: AppError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail(), "error": exc.message, "code": exc.code},
        )

    @mobile_app.exception_handler(PydanticValidationError)
    async def mobile_validation_error(_request: Request, exc: PydanticValidationError):
        errors = exc.errors()
        message = "Invalid request."
        if errors:
            first = errors[0]
            location = ".".join(str(part) for part in first.get("loc", ()))
            message = f"{location}: {first.get('msg', 'Invalid value')}" if location else str(first.get("msg"))
        return JSONResponse(
            status_code=422,
            content={"detail": {"code": "validation_error", "message": message}},
        )

    @mobile_app.get("/api/mobile/v1/health")
    async def mobile_health(request: Request):
        if not _rate_limit(f"health:{_client_host(request)}", 120):
            return JSONResponse(status_code=429, content={"detail": {"code": "rate_limited", "message": "Too many requests."}})
        return {
            "ok": True,
            "app": "Anime Tracker",
            "api_version": API_VERSION,
            "version": config.APP_VERSION,
        }

    @mobile_app.get("/api/mobile/v1/status")
    async def mobile_status(request: Request):
        device = _require_bearer(request)
        if not _rate_limit(f"status:{device['id']}", REQUEST_RATE_LIMIT):
            return JSONResponse(status_code=429, content={"detail": {"code": "rate_limited", "message": "Too many requests."}})
        return {
            "ok": True,
            "api_version": API_VERSION,
            "version": config.APP_VERSION,
            "device": {
                "id": device["id"],
                "name": device["name"],
                "created_at": device.get("created_at"),
            },
        }

    @mobile_app.get("/api/mobile/v1/library")
    async def mobile_library(request: Request):
        device = _require_bearer(request)
        if not _rate_limit(f"library:{device['id']}", REQUEST_RATE_LIMIT):
            return JSONResponse(status_code=429, content={"detail": {"code": "rate_limited", "message": "Too many requests."}})
        payload = await asyncio.to_thread(build_library_payload)
        return payload

    @mobile_app.get("/api/mobile/v1/android/latest")
    async def mobile_android_latest(request: Request):
        device = _require_bearer(request)
        if not _rate_limit(f"update:{device['id']}", REQUEST_RATE_LIMIT):
            return JSONResponse(status_code=429, content={"detail": {"code": "rate_limited", "message": "Too many requests."}})
        return await asyncio.to_thread(_android_update_info)

    @mobile_app.get("/api/mobile/v1/android/app.apk")
    async def mobile_android_apk(request: Request):
        device = _require_bearer(request)
        if not _rate_limit(f"apk:{device['id']}", 60):
            return JSONResponse(status_code=429, content={"detail": {"code": "rate_limited", "message": "Too many requests."}})
        path = await asyncio.to_thread(_android_apk_path)
        if path is None:
            return JSONResponse(
                status_code=404,
                content={
                    "detail": {
                        "code": "android_build_missing",
                        "message": "No Android build is available on this computer yet.",
                    }
                },
            )
        info = await asyncio.to_thread(_android_update_info)
        return FileResponse(
            str(path),
            media_type="application/vnd.android.package-archive",
            filename="AnimeTracker-Android.apk",
            headers={"X-Update-Version-Code": str(info.get("version_code") or 0)},
        )

    @mobile_app.post("/api/mobile/v1/pair")
    async def mobile_pair(request: Request):
        if not _rate_limit(f"pair:{_client_host(request)}", PAIR_RATE_LIMIT, 600.0):
            return JSONResponse(status_code=429, content={"detail": {"code": "rate_limited", "message": "Too many pairing attempts."}})
        data = await _read_json(request)
        try:
            payload = PairRequest.model_validate(data)
        except PydanticValidationError as exc:
            return JSONResponse(status_code=422, content={"detail": {"code": "validation_error", "message": str(exc.errors()[0].get("msg"))}})
        return pair_device(payload.code, payload.device_name)

    @mobile_app.post("/api/mobile/v1/observe")
    async def mobile_observe(request: Request):
        device = _require_bearer(request)
        if not _rate_limit(f"req:{device['id']}", REQUEST_RATE_LIMIT):
            return JSONResponse(status_code=429, content={"detail": {"code": "rate_limited", "message": "Too many requests."}})
        data = await _read_json(request)
        try:
            payload = ObserveRequest.model_validate(data)
        except PydanticValidationError as exc:
            return JSONResponse(status_code=422, content={"detail": {"code": "validation_error", "message": str(exc.errors()[0].get("msg"))}})
        response = await asyncio.to_thread(process_observe, device, payload.model_dump())
        return response

    @mobile_app.post("/api/mobile/v1/action")
    async def mobile_action(request: Request):
        device = _require_bearer(request)
        if not _rate_limit(f"req:{device['id']}", REQUEST_RATE_LIMIT):
            return JSONResponse(status_code=429, content={"detail": {"code": "rate_limited", "message": "Too many requests."}})
        data = await _read_json(request)
        try:
            payload = ActionRequest.model_validate(data)
        except PydanticValidationError as exc:
            return JSONResponse(status_code=422, content={"detail": {"code": "validation_error", "message": str(exc.errors()[0].get("msg"))}})
        response = await asyncio.to_thread(process_action, device, payload.model_dump())
        return response

    return mobile_app


# ---------------------------------------------------------------------------
# Listener lifecycle
# ---------------------------------------------------------------------------


def _listener_running() -> bool:
    with _LOCK:
        return bool(_SERVER is not None and _SERVER.started and _THREAD is not None and _THREAD.is_alive())


def start_listener(*, host: str | None = None, port: int | None = None) -> dict[str, Any]:
    global _SERVER, _THREAD, _LAST_ERROR
    with _LOCK:
        if _listener_running():
            return {"running": True, "host": _mobile_host(), "port": _mobile_port(), "error": None}
        if _SERVER is not None:
            try:
                _SERVER.should_exit = True
            except Exception:
                pass
            _SERVER = None
            _THREAD = None
        bind_host = str(host or _mobile_host())
        bind_port = int(port or _mobile_port())
        app = create_mobile_app()
        uv_config = uvicorn.Config(
            app,
            host=bind_host,
            port=bind_port,
            log_level="warning",
            access_log=False,
            lifespan="off",
        )
        server = uvicorn.Server(uv_config)
        try:
            server.install_signal_handlers = lambda: None  # type: ignore[assignment]
        except Exception:
            pass
        thread = threading.Thread(target=server.run, name="anime-tracker-mobile-api", daemon=True)
        thread.start()
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            if server.started:
                break
            if not thread.is_alive():
                break
            time.sleep(0.05)
        if not server.started:
            try:
                server.should_exit = True
            except Exception:
                pass
            _SERVER = None
            _THREAD = None
            _LAST_ERROR = (
                f"Could not listen on {bind_host}:{bind_port}. "
                "The port may be in use or blocked by the firewall."
            )
            logger.warning(_LAST_ERROR)
            return {"running": False, "host": bind_host, "port": bind_port, "error": _LAST_ERROR}
        _SERVER = server
        _THREAD = thread
        _LAST_ERROR = None
        logger.info("Phone tracking API listening on %s:%s", bind_host, bind_port)
        return {"running": True, "host": bind_host, "port": bind_port, "error": None}


def stop_listener() -> None:
    global _SERVER, _THREAD
    with _LOCK:
        server = _SERVER
        thread = _THREAD
        _SERVER = None
        _THREAD = None
        if server is not None:
            try:
                server.should_exit = True
            except Exception:
                pass
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)


def sync_listener() -> dict[str, Any]:
    """Start/stop the listener to match the saved tracking settings."""

    global _LAST_ERROR
    should_run = _mobile_enabled_setting() and _feature_enabled()
    if should_run:
        return start_listener()
    stop_listener()
    with _LOCK:
        _LAST_ERROR = None
    return {"running": False, "host": _mobile_host(), "port": _mobile_port(), "error": None}


def on_tracking_uninstalled() -> None:
    stop_listener()
    with _LOCK:
        _SESSIONS.clear()
        _TAB_CONTEXT.clear()
        _RATE_LIMITS.clear()
        _EVENT_CLEANUP_STATE["at"] = time.monotonic()
        _EVENT_CLEANUP_STATE["stores"] = 0


def mobile_status() -> dict[str, Any]:
    running = _listener_running()
    host = _mobile_host()
    port = _mobile_port()
    return {
        "enabled": _mobile_enabled_setting() and _feature_enabled(),
        "preference_enabled": _mobile_enabled_setting(),
        "feature_enabled": _feature_enabled(),
        "running": running,
        "host": host,
        "port": port,
        "urls": list_server_urls(port, host),
        "devices": list_devices(),
        "error": _LAST_ERROR,
        "api_version": API_VERSION,
        "security": {
            "token_storage": "hashed",
            "pairing_ttl_seconds": PAIRING_TTL_SECONDS,
            "transport_note": (
                "Use Tailscale (HTTPS or an encrypted tailnet) for phone traffic. "
                "Plain LAN HTTP is only for a trusted home network."
            ),
        },
    }


def set_mobile_enabled(enabled: bool) -> dict[str, Any]:
    if enabled and not _feature_enabled():
        raise AppError(
            "Turn on Watch/Read tracking first, then enable phone tracking.",
            code="tracking_disabled",
            status_code=409,
        )
    _set_setting_value("tracking_mobile_enabled", "1" if enabled else "0")
    if enabled:
        start_listener()
    else:
        stop_listener()
    return mobile_status()
