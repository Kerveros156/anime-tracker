"""Typed access to the key/value ``settings`` table."""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from . import config
from .errors import ValidationError

# Go-style duration strings ("5m", "1h30m"), a plain number of seconds, "0" or "-1".
_KEEP_ALIVE_RE = re.compile(r"^(?:-?\d+(?:\.\d+)?|(?:-?\d+(?:\.\d+)?(?:ns|us|µs|μs|ms|s|m|h))+)$")
# Short lowercase theme ids such as "editorial", "classic" or "phosphor".
_UI_THEME_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")


def validate_num_ctx(value: Any) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValidationError("num_ctx must be a whole number.") from None
    if isinstance(value, bool) or number < config.MIN_NUM_CTX or number > config.MAX_NUM_CTX:
        raise ValidationError(
            f"num_ctx must be between {config.MIN_NUM_CTX:,} and {config.MAX_NUM_CTX:,} tokens."
        )
    return number


def validate_keep_alive(value: Any) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 24 or not _KEEP_ALIVE_RE.match(text):
        raise ValidationError(
            "keep_alive must look like 5m, 30m, 1h, 1h30m, 0, -1, or a number of seconds."
        )
    return text


def validate_model_name(value: Any) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 200 or any(ch in text for ch in "\r\n\t"):
        raise ValidationError("Model name must be a short, non-empty string.")
    return text


def validate_ui_theme(value: Any) -> str:
    text = str(value or "").strip().lower()
    if not _UI_THEME_RE.match(text):
        raise ValidationError("ui_theme must be a short lowercase theme id.")
    return text


def _validate_bool_setting(value: Any, key: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    text = str(value or "").strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off", ""):
        return False
    raise ValidationError(f"{key} must be true or false.")


def _parse_bool_setting(raw: dict[str, str], key: str) -> bool:
    try:
        return _validate_bool_setting(raw.get(key), key)
    except ValidationError:
        return False


def get_setting(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    """Read an internal (non-UI) setting value."""

    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row is not None else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    """Write an internal (non-UI) setting value inside an open transaction."""

    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )


def read_settings(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    raw = {row["key"]: row["value"] for row in rows}
    try:
        num_ctx = int(raw.get("num_ctx", config.DEFAULT_NUM_CTX))
    except (TypeError, ValueError):
        num_ctx = config.DEFAULT_NUM_CTX
    num_ctx = max(config.MIN_NUM_CTX, min(config.MAX_NUM_CTX, num_ctx))
    keep_alive = raw.get("keep_alive", config.DEFAULT_KEEP_ALIVE)
    if not _KEEP_ALIVE_RE.match(str(keep_alive)):
        keep_alive = config.DEFAULT_KEEP_ALIVE
    ui_theme = str(raw.get("ui_theme") or config.DEFAULT_UI_THEME).strip().lower()
    if not _UI_THEME_RE.match(ui_theme):
        ui_theme = config.DEFAULT_UI_THEME
    return {
        "default_model": (raw.get("default_model") or config.DEFAULT_MODEL).strip() or config.DEFAULT_MODEL,
        "num_ctx": num_ctx,
        "keep_alive": str(keep_alive),
        "ui_theme": ui_theme,
        "romance_category": _parse_bool_setting(raw, "romance_category"),
        "separate_media_rankings": _parse_bool_setting(raw, "separate_media_rankings"),
    }


def write_settings(conn: sqlite3.Connection, current: dict[str, Any], updates: dict[str, Any]) -> dict[str, Any]:
    merged = dict(current)
    if updates.get("default_model") is not None:
        merged["default_model"] = validate_model_name(updates["default_model"])
    if updates.get("num_ctx") is not None:
        merged["num_ctx"] = validate_num_ctx(updates["num_ctx"])
    if updates.get("keep_alive") is not None:
        merged["keep_alive"] = validate_keep_alive(updates["keep_alive"])
    if updates.get("ui_theme") is not None:
        merged["ui_theme"] = validate_ui_theme(updates["ui_theme"])
    for key in ("romance_category", "separate_media_rankings"):
        if updates.get(key) is not None:
            merged[key] = _validate_bool_setting(updates[key], key)

    for key, value in merged.items():
        if isinstance(value, bool):
            value = "1" if value else "0"
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )
    return merged
