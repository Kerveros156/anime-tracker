"""Runtime configuration for the local Anime Tracker backend.

Works both as a plain source checkout (dev mode: data and the built frontend
live inside the project folder) and as a PyInstaller-frozen desktop app (data
lives in ``%LOCALAPPDATA%\\AnimeTracker``, bundled files in ``sys._MEIPASS``).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]

APP_NAME = "Anime Tracker"
APP_VERSION = "1.1.1"

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
ANILIST_URL = os.getenv("ANILIST_URL", "https://graphql.anilist.co")

# Public repository used for in-app update checks (GitHub Releases).
GITHUB_REPO = os.getenv("ANIME_TRACKER_REPO", "Kerveros156/anime-tracker")

DEFAULT_MODEL = "gemma4:12b"
DEFAULT_NUM_CTX = 32768
MIN_NUM_CTX = 2048
MAX_NUM_CTX = 65536
DEFAULT_KEEP_ALIVE = "5m"
DEFAULT_UI_THEME = "editorial"

ANILIST_USER_AGENT = "AnimeTrackerLocal/1.1 (local-first personal tracker)"


def is_frozen() -> bool:
    """True when running from a PyInstaller build (the installed desktop app)."""

    return bool(getattr(sys, "frozen", False))


def bundle_dir() -> Path:
    """Folder that holds bundled read-only resources."""

    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return ROOT_DIR


def data_dir() -> Path:
    """Writable folder for the SQLite database and app logs.

    - ``ANIME_TRACKER_DATA_DIR`` wins when set.
    - Frozen desktop builds use ``%LOCALAPPDATA%\\AnimeTracker`` so updates and
      reinstalls never touch the user's list.
    - Source checkouts keep ``tracker.db`` in the project root.
    """

    raw = os.getenv("ANIME_TRACKER_DATA_DIR")
    if raw:
        return Path(raw).expanduser().resolve()
    if is_frozen():
        base = os.getenv("LOCALAPPDATA") or os.getenv("APPDATA")
        if base:
            return (Path(base) / "AnimeTracker").resolve()
        return (Path.home() / ".local" / "share" / "AnimeTracker").resolve()
    return ROOT_DIR


def frontend_dist_dir() -> Path | None:
    """Locate the built React UI (served by FastAPI in packaged mode)."""

    candidates: list[Path] = []
    raw = os.getenv("ANIME_TRACKER_STATIC_DIR")
    if raw:
        candidates.append(Path(raw).expanduser())
    candidates.append(bundle_dir() / "frontend_dist")
    candidates.append(ROOT_DIR / "frontend" / "dist")
    for candidate in candidates:
        try:
            if (candidate / "index.html").is_file():
                return candidate.resolve()
        except OSError:
            continue
    return None


def can_self_update() -> bool:
    """Whether this process may download and install an app update itself."""

    if is_frozen():
        return True
    return os.getenv("ANIME_TRACKER_ALLOW_SELF_UPDATE") == "1"
