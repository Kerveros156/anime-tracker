"""Locate and (re)start the local Ollama service when it is not already running.

The installer bundles Ollama, but a user may have closed it or stopped it from
the tray. Instead of showing a terminal command, the desktop app quietly tries
to bring the local server back up.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from . import config

logger = logging.getLogger("anime_tracker.ollama_service")

_start_lock = threading.Lock()


def is_local_ollama() -> bool:
    host = (urlparse(config.OLLAMA_URL).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1", "0.0.0.0")


async def is_online(timeout: float = 2.0) -> bool:
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(f"{config.OLLAMA_URL}/api/version")
        return response.status_code == 200
    except Exception:
        return False


def _candidate_dirs() -> list[Path]:
    dirs: list[Path] = []
    if sys.platform == "win32":
        local = os.getenv("LOCALAPPDATA")
        if local:
            dirs.append(Path(local) / "Programs" / "Ollama")
        for env_name in ("ProgramFiles", "ProgramFiles(x86)"):
            base = os.getenv(env_name)
            if base:
                dirs.append(Path(base) / "Ollama")
    else:
        dirs.extend([Path.home() / ".local" / "bin", Path("/usr/local/bin"), Path("/usr/bin"), Path("/opt/homebrew/bin")])
    return dirs


def find_ollama() -> dict[str, str]:
    """Return ``{"app": path, "cli": path}`` for the local Ollama install."""

    app_exe = ""
    cli_exe = ""
    for folder in _candidate_dirs():
        try:
            if sys.platform == "win32":
                app_candidate = folder / "ollama app.exe"
                cli_candidate = folder / "ollama.exe"
                if not app_exe and app_candidate.is_file():
                    app_exe = str(app_candidate)
                if not cli_exe and cli_candidate.is_file():
                    cli_exe = str(cli_candidate)
            else:
                cli_candidate = folder / "ollama"
                if not cli_exe and cli_candidate.is_file():
                    cli_exe = str(cli_candidate)
        except OSError:
            continue

    which = shutil.which("ollama")
    if which and not cli_exe:
        cli_exe = which
        if sys.platform == "win32" and not app_exe:
            sibling = Path(which).parent / "ollama app.exe"
            if sibling.is_file():
                app_exe = str(sibling)
    if sys.platform != "win32" and not app_exe:
        app_exe = ""
    return {"app": app_exe, "cli": cli_exe}


def _launch_kwargs() -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if sys.platform == "win32":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        if flags:
            kwargs["creationflags"] = flags
    return kwargs


def _spawn_ollama() -> str:
    """Start Ollama hidden; returns a short description of what was started."""

    with _start_lock:
        found = find_ollama()
        kwargs = _launch_kwargs()
        try:
            if sys.platform == "win32" and found["app"]:
                subprocess.Popen([found["app"]], **kwargs)
                return "ollama-app"
            if found["cli"]:
                subprocess.Popen([found["cli"], "serve"], **kwargs)
                return "ollama-serve"
        except OSError:
            logger.exception("Failed to launch Ollama from %s", found)
        return ""


async def ensure_running(wait_seconds: float = 15.0) -> dict[str, Any]:
    """Make sure a local Ollama server answers, starting it if needed."""

    if await is_online(timeout=2.0):
        return {"online": True, "started": False, "error": None}
    if not is_local_ollama():
        return {
            "online": False,
            "started": False,
            "error": f"Ollama at {config.OLLAMA_URL} is offline.",
        }

    action = await asyncio.to_thread(_spawn_ollama)
    if not action:
        return {
            "online": False,
            "started": False,
            "error": (
                "Ollama isn't installed on this PC yet. Install Ollama from ollama.com, "
                "or re-run the Anime Tracker installer."
            ),
        }

    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(1.0, float(wait_seconds))
    while loop.time() < deadline:
        if await is_online(timeout=1.0):
            return {"online": True, "started": True, "error": None, "launched": action}
        await asyncio.sleep(0.5)
    return {
        "online": False,
        "started": True,
        "error": "Ollama is still starting up. Give it a few seconds, then try again.",
        "launched": action,
    }
