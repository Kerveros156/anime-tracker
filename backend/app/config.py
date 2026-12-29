"""Runtime configuration for the local Anime Tracker backend."""

from __future__ import annotations

import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]

APP_NAME = "Anime Tracker"
APP_VERSION = "1.0.0"

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
ANILIST_URL = os.getenv("ANILIST_URL", "https://graphql.anilist.co")

DEFAULT_MODEL = "gemma4:12b"
DEFAULT_NUM_CTX = 32768
MIN_NUM_CTX = 2048
MAX_NUM_CTX = 65536
DEFAULT_KEEP_ALIVE = "5m"

ANILIST_USER_AGENT = "AnimeTrackerLocal/1.0 (local-first personal tracker)"
