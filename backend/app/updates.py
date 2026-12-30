"""In-app update notifications and one-click self-update (GitHub Releases).

The backend checks the public GitHub Releases feed for the latest version,
compares it with the running app version, and (when the app is the installed
desktop build) downloads the new installer, verifies its SHA-256, and hands
off to a small hidden PowerShell helper that waits for this process to exit,
runs the installer silently and relaunches the updated app.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, AsyncIterator

import httpx

from . import config
from .db import db_session, read_session
from .settings import get_setting, set_setting

logger = logging.getLogger("anime_tracker.updates")

CHECK_TTL = 600.0
ERROR_TTL = 60.0

SETUP_ASSET_NAME = "animetracker-setup.exe"
CHECKSUMS_ASSET_NAME = "sha256sums.txt"

CHECK_HEADERS = {
    "User-Agent": f"AnimeTrackerUpdater/{config.APP_VERSION}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}

_VERSION_RE = re.compile(r"^[vV]?(\d+(?:\.\d+)*)(?:-([0-9A-Za-z.-]+))?$")

_cache: dict[str, Any] = {"key": None, "at": 0.0, "payload": None, "is_error": False}

# Temp/state inside the updater; guarded by a lock so only one download runs.
_install_lock = asyncio.Lock()


# ---------------------------------------------------------------------------
# Version comparison
# ---------------------------------------------------------------------------


def parse_version(text: str | None) -> tuple[tuple[int, ...], str | None] | None:
    """Parse ``v1.2.3`` / ``1.2.3-beta.1`` into (numeric tuple, prerelease)."""

    if not text:
        return None
    match = _VERSION_RE.match(str(text).strip())
    if not match:
        return None
    numbers = tuple(int(part) for part in match.group(1).split("."))
    prerelease = match.group(2)
    return numbers, prerelease


def _pad(a: tuple[int, ...], b: tuple[int, ...]) -> tuple[tuple[int, ...], tuple[int, ...]]:
    length = max(len(a), len(b))
    return a + (0,) * (length - len(a)), b + (0,) * (length - len(b))


def is_newer_version(candidate: str | None, current: str | None) -> bool:
    """True when ``candidate`` is a newer release than ``current``."""

    parsed_candidate = parse_version(candidate)
    parsed_current = parse_version(current)
    if not parsed_candidate or not parsed_current:
        return False
    cand_nums, cand_pre = parsed_candidate
    cur_nums, cur_pre = parsed_current
    cand_padded, cur_padded = _pad(cand_nums, cur_nums)
    if cand_padded != cur_padded:
        return cand_padded > cur_padded
    # Same numeric version: a final release is newer than a pre-release.
    if cand_pre is None and cur_pre is None:
        return False
    if cand_pre is None:
        return True
    if cur_pre is None:
        return False
    return cand_pre > cur_pre


# ---------------------------------------------------------------------------
# Settings helpers (internal keys, separate from the user-facing settings)
# ---------------------------------------------------------------------------


def dismissed_version() -> str | None:
    try:
        with read_session() as conn:
            return get_setting(conn, "dismissed_update_version")
    except Exception:
        return None


def dismiss_update(version: str) -> None:
    with db_session() as conn:
        set_setting(conn, "dismissed_update_version", str(version or "").strip()[:64])


# ---------------------------------------------------------------------------
# Update check
# ---------------------------------------------------------------------------


def _parse_checksums(text: str) -> dict[str, str]:
    """Parse ``SHA256SUMS.txt`` (``<hex>  <filename>`` or plain ``<hex>`` lines)."""

    hashes: dict[str, str] = {}
    loose: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) == 2:
            digest, name = parts
            name = name.strip().lstrip("*")
            if re.fullmatch(r"[0-9a-fA-F]{64}", digest):
                hashes[name.lower()] = digest.lower()
                hashes[Path(name).name.lower()] = digest.lower()
        elif re.fullmatch(r"[0-9a-fA-F]{64}", line):
            loose.append(line.lower())
    if loose and not hashes:
        hashes["*"] = loose[0]
    return hashes


def _empty_payload(error: str | None = None) -> dict[str, Any]:
    return {
        "current_version": config.APP_VERSION,
        "latest_version": None,
        "update_available": False,
        "release_name": None,
        "release_notes": None,
        "published_at": None,
        "html_url": None,
        "asset_name": None,
        "asset_size": None,
        "asset_url": None,
        "checksums_url": None,
        "asset_sha256": None,
        "can_self_update": config.can_self_update(),
        "packaged": config.is_frozen(),
        "dismissed": False,
        "dismissed_version": None,
        "checked_at": time.time(),
        "error": error,
    }


async def _fetch_latest_release() -> tuple[dict[str, Any] | None, str | None, int]:
    """Return (release JSON, friendly error, ttl hint)."""

    url = f"https://api.github.com/repos/{config.GITHUB_REPO}/releases/latest"
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(8.0, connect=4.0), follow_redirects=True
        ) as client:
            response = await client.get(url, headers=CHECK_HEADERS)
    except httpx.TimeoutException:
        return None, "GitHub took too long to answer. Check your internet connection and try again.", ERROR_TTL
    except httpx.RequestError:
        return None, "Couldn't reach GitHub to check for updates. Check your internet connection and try again.", ERROR_TTL

    if response.status_code == 404:
        # No published release yet — not an error, just nothing to offer.
        return {"__no_release__": True}, None, CHECK_TTL
    if response.status_code in (403, 429):
        return None, "GitHub is limiting update checks right now. Please try again in a few minutes.", ERROR_TTL
    if response.status_code != 200:
        return None, f"GitHub answered with HTTP {response.status_code} while checking for updates.", ERROR_TTL
    try:
        data = response.json()
    except ValueError:
        return None, "GitHub returned an unreadable response while checking for updates.", ERROR_TTL
    if not isinstance(data, dict):
        return None, "GitHub returned an unexpected response while checking for updates.", ERROR_TTL
    return data, None, CHECK_TTL


def _payload_from_release(release: dict[str, Any]) -> dict[str, Any]:
    payload = _empty_payload()
    if release.get("__no_release__"):
        return payload

    tag = str(release.get("tag_name") or "").strip()
    parsed = parse_version(tag)
    if not parsed:
        payload["error"] = "The latest GitHub release has an unexpected version tag."
        return payload

    latest_version = str(tag).strip().lstrip("vV")
    payload["latest_version"] = latest_version
    payload["update_available"] = is_newer_version(tag, config.APP_VERSION)
    payload["release_name"] = release.get("name") or f"Anime Tracker {latest_version}"
    notes = release.get("body") or ""
    payload["release_notes"] = str(notes)[:40000]
    payload["published_at"] = release.get("published_at")
    payload["html_url"] = release.get("html_url") or f"https://github.com/{config.GITHUB_REPO}/releases/latest"

    assets = release.get("assets") if isinstance(release.get("assets"), list) else []
    setup_asset: dict[str, Any] | None = None
    checksums_asset: dict[str, Any] | None = None
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        lowered = name.lower()
        if lowered == SETUP_ASSET_NAME or (
            setup_asset is None and lowered.endswith(".exe") and "setup" in lowered and "anime" in lowered
        ):
            setup_asset = asset
        if lowered == CHECKSUMS_ASSET_NAME or (checksums_asset is None and lowered.endswith(".txt") and "sha256" in lowered):
            checksums_asset = asset

    if setup_asset:
        payload["asset_name"] = setup_asset.get("name")
        payload["asset_size"] = setup_asset.get("size")
        payload["asset_url"] = setup_asset.get("browser_download_url")
        digest = str(setup_asset.get("digest") or "")
        if digest.lower().startswith("sha256:"):
            payload["asset_sha256"] = digest.split(":", 1)[1].strip().lower() or None
    if checksums_asset:
        payload["checksums_url"] = checksums_asset.get("browser_download_url")
    return payload


def _apply_dismissed(payload: dict[str, Any]) -> dict[str, Any]:
    dismissed = dismissed_version()
    result = dict(payload)
    result["dismissed_version"] = dismissed
    result["dismissed"] = bool(
        dismissed and result.get("latest_version") and dismissed == result["latest_version"]
    )
    result["can_self_update"] = config.can_self_update()
    result["packaged"] = config.is_frozen()
    return result


async def check_for_update(force: bool = False) -> dict[str, Any]:
    """Ask GitHub Releases for the newest version (cached for a few minutes)."""

    global _cache
    key = f"{config.GITHUB_REPO}@{config.APP_VERSION}"
    now = time.monotonic()
    cached = _cache.get("payload")
    if (
        not force
        and cached is not None
        and _cache.get("key") == key
        and now - float(_cache.get("at") or 0.0) < (_cache.get("ttl") or CHECK_TTL)
    ):
        return _apply_dismissed(cached)

    release, error, ttl = await _fetch_latest_release()
    if error or release is None:
        payload = _empty_payload(error or "Could not check for updates.")
        is_error = True
    else:
        payload = _payload_from_release(release)
        is_error = bool(payload.get("error"))
    _cache = {"key": key, "at": now, "payload": payload, "is_error": is_error, "ttl": ttl}
    return _apply_dismissed(payload)


def clear_update_cache() -> None:
    global _cache
    _cache = {"key": None, "at": 0.0, "payload": None, "is_error": False, "ttl": 0}


# ---------------------------------------------------------------------------
# Download + verified self-update
# ---------------------------------------------------------------------------


def _line(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False) + "\n"


async def _resolve_sha256(
    client: httpx.AsyncClient, payload: dict[str, Any]
) -> tuple[str | None, str | None]:
    """Return (expected hash, error message)."""

    if payload.get("asset_sha256"):
        return str(payload["asset_sha256"]).lower(), None
    checksums_url = payload.get("checksums_url")
    if not checksums_url:
        return None, "This release doesn't include a checksum yet, so the update can't be verified and was cancelled."
    try:
        response = await client.get(checksums_url, headers={"User-Agent": CHECK_HEADERS["User-Agent"]}, timeout=15.0)
    except httpx.RequestError:
        return None, "Couldn't download the update checksum file. Check your internet connection and try again."
    if response.status_code != 200:
        return None, "Couldn't download the update checksum file (GitHub answered HTTP %s)." % response.status_code
    hashes = _parse_checksums(response.text)
    asset_name = str(payload.get("asset_name") or SETUP_ASSET_NAME)
    expected = hashes.get(asset_name.lower()) or hashes.get(Path(asset_name).name.lower()) or hashes.get("*")
    if not expected:
        return None, "The update checksum file doesn't list the installer, so the update was cancelled."
    return expected, None


_APPLY_SCRIPT = r"""
param(
  [int]$ProcessId,
  [string]$InstallerPath,
  [string]$LogPath,
  [string]$FallbackExe
)
$ErrorActionPreference = 'SilentlyContinue'
try {
  $proc = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
  if ($proc) { [void]$proc.WaitForExit(180000) }
} catch {}
Start-Sleep -Milliseconds 800
$exitCode = 1
try {
  $argsList = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/CLOSEAPPLICATIONS', '/launch=1', ('/LOG="{0}"' -f $LogPath))
  $installer = Start-Process -FilePath $InstallerPath -ArgumentList $argsList -Wait -PassThru
  $exitCode = $installer.ExitCode
} catch {
  $exitCode = 1
}
if ($exitCode -ne 0 -and $FallbackExe -and (Test-Path -LiteralPath $FallbackExe)) {
  try { Start-Process -FilePath $FallbackExe } catch {}
}
exit 0
""".lstrip()


def _powershell_path() -> str:
    system_root = os.environ.get("SystemRoot") or r"C:\Windows"
    candidate = Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if candidate.is_file():
        return str(candidate)
    return "powershell.exe"


def _spawn_apply_helper(installer_path: Path, log_path: Path) -> None:
    """Launch a hidden helper that waits for this process to exit, installs, relaunches."""

    work_dir = installer_path.parent
    script_path = work_dir / "apply_update.ps1"
    script_path.write_text(_APPLY_SCRIPT, encoding="utf-8")

    fallback_exe = sys.executable if config.is_frozen() else ""
    command = [
        _powershell_path(),
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-WindowStyle",
        "Hidden",
        "-File",
        str(script_path),
        "-ProcessId",
        str(os.getpid()),
        "-InstallerPath",
        str(installer_path),
        "-LogPath",
        str(log_path),
        "-FallbackExe",
        fallback_exe,
    ]
    creationflags = 0
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if creationflags:
        kwargs["creationflags"] = creationflags
    subprocess.Popen(command, **kwargs)


async def install_update_stream(app_state: Any, requested_version: str | None = None) -> AsyncIterator[str]:
    """Download, verify and apply the latest installer, streaming NDJSON progress."""

    async def generator() -> AsyncIterator[str]:
        installer_path: Path | None = None
        try:
            if not config.can_self_update():
                yield _line(
                    {
                        "type": "error",
                        "code": "self_update_unavailable",
                        "message": "Automatic updates only work in the installed desktop app.",
                    }
                )
                return
            if sys.platform != "win32":
                yield _line(
                    {
                        "type": "error",
                        "code": "unsupported_platform",
                        "message": "In-app update installation is only supported on Windows.",
                    }
                )
                return

            async with _install_lock:
                payload = await check_for_update(force=False)
                if payload.get("error") and not payload.get("latest_version"):
                    yield _line({"type": "error", "code": "update_check_failed", "message": payload["error"]})
                    return
                if requested_version and payload.get("latest_version") and requested_version != payload["latest_version"]:
                    # A newer release appeared since the banner loaded; refresh and use it.
                    payload = await check_for_update(force=True)
                if not payload.get("update_available") or not payload.get("asset_url"):
                    yield _line(
                        {
                            "type": "error",
                            "code": "no_update",
                            "message": "No newer installer is available right now.",
                        }
                    )
                    return

                version = str(payload.get("latest_version") or "")
                asset_url = str(payload["asset_url"])
                asset_name = str(payload.get("asset_name") or f"AnimeTracker-Setup-{version}.exe")
                work_dir = Path(tempfile.gettempdir()) / "AnimeTracker-Update"
                work_dir.mkdir(parents=True, exist_ok=True)
                safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", asset_name) or "AnimeTracker-Setup.exe"
                installer_path = work_dir / f"{version}-{safe_name}"
                partial_path = installer_path.with_suffix(installer_path.suffix + ".part")
                for stale in (installer_path, partial_path):
                    try:
                        stale.unlink(missing_ok=True)
                    except OSError:
                        pass
                log_path = Path(tempfile.gettempdir()) / "AnimeTracker-update.log"

                yield _line(
                    {
                        "type": "progress",
                        "status": f"Downloading Anime Tracker {version}…",
                        "completed": 0,
                        "total": int(payload.get("asset_size") or 0),
                        "percent": 0.0,
                    }
                )

                timeout = httpx.Timeout(connect=10.0, read=60.0, write=30.0, pool=10.0)
                digest = hashlib.sha256()
                downloaded = 0
                total = int(payload.get("asset_size") or 0)
                last_emit = 0.0
                last_percent = -1.0
                async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                    try:
                        async with client.stream(
                            "GET", asset_url, headers={"User-Agent": CHECK_HEADERS["User-Agent"]}
                        ) as response:
                            if response.status_code != 200:
                                yield _line(
                                    {
                                        "type": "error",
                                        "code": "download_failed",
                                        "message": f"Couldn't download the update (GitHub answered HTTP {response.status_code}). Please try again.",
                                    }
                                )
                                return
                            header_length = response.headers.get("content-length")
                            if header_length and header_length.isdigit():
                                total = int(header_length)
                            with partial_path.open("wb") as handle:
                                async for chunk in response.aiter_bytes(chunk_size=256 * 1024):
                                    if not chunk:
                                        continue
                                    handle.write(chunk)
                                    digest.update(chunk)
                                    downloaded += len(chunk)
                                    now = time.monotonic()
                                    percent = round(min(100.0, downloaded * 100.0 / total), 1) if total > 0 else None
                                    if now - last_emit >= 0.25 or (percent is not None and percent - last_percent >= 1.0):
                                        last_emit = now
                                        if percent is not None:
                                            last_percent = percent
                                        yield _line(
                                            {
                                                "type": "progress",
                                                "status": f"Downloading Anime Tracker {version}…",
                                                "completed": downloaded,
                                                "total": total,
                                                "percent": percent,
                                            }
                                        )
                    except httpx.TimeoutException:
                        yield _line(
                            {
                                "type": "error",
                                "code": "download_timeout",
                                "message": "The update download timed out. Check your internet connection and try again.",
                            }
                        )
                        return
                    except httpx.RequestError:
                        yield _line(
                            {
                                "type": "error",
                                "code": "download_failed",
                                "message": "Couldn't download the update. Check your internet connection and try again.",
                            }
                        )
                        return

                    if downloaded <= 0:
                        yield _line(
                            {
                                "type": "error",
                                "code": "download_empty",
                                "message": "The update download came back empty. Please try again.",
                            }
                        )
                        return

                    actual_hash = digest.hexdigest().lower()
                    expected_hash, checksum_error = await _resolve_sha256(client, payload)
                    if checksum_error or not expected_hash:
                        yield _line(
                            {
                                "type": "error",
                                "code": "checksum_unavailable",
                                "message": checksum_error or "The update couldn't be verified, so it was cancelled.",
                            }
                        )
                        return
                    if actual_hash != expected_hash:
                        logger.warning(
                            "Update checksum mismatch: expected %s, got %s", expected_hash, actual_hash
                        )
                        yield _line(
                            {
                                "type": "error",
                                "code": "checksum_mismatch",
                                "message": "The downloaded update didn't pass its integrity check, so it was not installed. Please try again.",
                            }
                        )
                        return

                    partial_path.replace(installer_path)

                yield _line(
                    {
                        "type": "progress",
                        "status": "Verifying signature and preparing installer…",
                        "completed": downloaded,
                        "total": total or downloaded,
                        "percent": 100.0,
                    }
                )

                _spawn_apply_helper(installer_path, log_path)
                installer_path = None  # handed off to the helper; don't delete on exit
                yield _line(
                    {
                        "type": "restarting",
                        "version": version,
                        "message": "Update verified. Anime Tracker will restart in a moment to finish installing.",
                    }
                )

                hook = getattr(app_state, "request_exit", None)
                if callable(hook):

                    def _delayed_exit() -> None:
                        try:
                            hook()
                        except Exception:  # pragma: no cover - defensive
                            logger.exception("Failed to request app exit for update")

                    threading.Timer(0.9, _delayed_exit).start()
                else:
                    logger.info("Self-update staged but no desktop exit hook is attached (dev mode).")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Update failed unexpectedly")
            yield _line(
                {
                    "type": "error",
                    "code": "update_failed",
                    "message": f"The update failed: {exc}",
                }
            )
        finally:
            if installer_path is not None:
                try:
                    installer_path.with_suffix(installer_path.suffix + ".part").unlink(missing_ok=True)
                except OSError:
                    pass

    return generator()
