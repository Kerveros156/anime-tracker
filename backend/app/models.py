"""Curated AI model catalog, hardware hints and in-app model downloads.

The app offers three ready-to-use, tool-capable Ollama models. Users pick one
inside the app (no terminal), and the backend proxies Ollama's ``/api/pull``
stream as clean NDJSON progress events for the UI.
"""

from __future__ import annotations

import asyncio
import ctypes
import json
import logging
import subprocess
import sys
import threading
from typing import Any, AsyncIterator

import httpx

from . import config, ollama_client
from .db import read_session
from .errors import AppError
from .settings import get_setting, read_settings

logger = logging.getLogger("anime_tracker.models")

MODEL_CATALOG: list[dict[str, Any]] = [
    {
        "id": "small",
        "model": "qwen3.5:4b",
        "tier": "Small",
        "name": "Qwen 3.5 4B",
        "tagline": "Fast & light",
        "description": "Quick answers and solid tool use on almost any laptop. A great starting point if you don't have a big GPU.",
        "size_gb": 3.3,
        "requirements": "4–8 GB VRAM or 16 GB RAM",
        "suggested_num_ctx": 16384,
    },
    {
        "id": "medium",
        "model": "qwen3.5:9b",
        "tier": "Medium",
        "name": "Qwen 3.5 9B",
        "tagline": "Balanced",
        "description": "Smarter planning, better recommendations and richer chats. The sweet spot for most gaming or creator laptops.",
        "size_gb": 6.6,
        "requirements": "8–12 GB VRAM",
        "suggested_num_ctx": 32768,
    },
    {
        "id": "large",
        "model": "gemma4:12b",
        "tier": "Large",
        "name": "Gemma 4 12B",
        "tagline": "Best quality",
        "description": "The most thoughtful conversations and recommendations. Needs a roomy GPU to run comfortably.",
        "size_gb": 7.7,
        "requirements": "12 GB+ VRAM",
        "suggested_num_ctx": 32768,
    },
]

_CATALOG_MODELS = {entry["model"] for entry in MODEL_CATALOG}


def find_catalog_model(model_or_id: str) -> dict[str, Any] | None:
    text = str(model_or_id or "").strip().lower()
    for entry in MODEL_CATALOG:
        if text in (entry["id"], entry["model"].lower()):
            return entry
    return None


# ---------------------------------------------------------------------------
# Hardware hints (best effort, cached for the process lifetime)
# ---------------------------------------------------------------------------

_hardware_cache: dict[str, Any] | None = None
_hardware_lock = threading.Lock()


def _run_quiet(args: list[str], timeout: float = 4.0) -> str:
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "timeout": timeout,
        "check": False,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        return subprocess.run(args, **kwargs).stdout or ""
    except Exception:
        return ""


def _total_ram_gb() -> float | None:
    if sys.platform != "win32":
        return None

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    try:
        status = MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return round(status.ullTotalPhys / (1024**3), 1)
    except Exception:
        pass
    return None


def _windows_gpus() -> list[dict[str, Any]]:
    import winreg

    results: list[dict[str, Any]] = []
    base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as key:
            index = 0
            while True:
                try:
                    sub = winreg.EnumKey(key, index)
                except OSError:
                    break
                index += 1
                if not sub.isdigit():
                    continue
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + "\\" + sub) as gpu:
                        desc, _ = winreg.QueryValueEx(gpu, "DriverDesc")
                        vram = 0
                        for value_name in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                            try:
                                raw, _ = winreg.QueryValueEx(gpu, value_name)
                                if isinstance(raw, (bytes, bytearray)):
                                    raw = int.from_bytes(raw[:8], "little")
                                vram = max(vram, int(raw))
                                break
                            except OSError:
                                continue
                        results.append(
                            {
                                "name": str(desc),
                                "vram_gb": round(vram / (1024**3), 1) if vram else 0.0,
                            }
                        )
                except OSError:
                    continue
    except OSError:
        pass
    return results


def _recommend_tier(vram_gb: float | None, ram_gb: float | None) -> str | None:
    if vram_gb:
        if vram_gb >= 11.0:
            return "large"
        if vram_gb >= 7.0:
            return "medium"
        return "small"
    if ram_gb is None:
        return None
    # No dedicated GPU detected: keep expectations modest (CPU inference is slow).
    return "small" if ram_gb < 32 else "medium"


def detect_hardware() -> dict[str, Any]:
    global _hardware_cache
    with _hardware_lock:
        if _hardware_cache is not None:
            return _hardware_cache

        gpu_name: str | None = None
        vram_gb: float | None = None
        ram_gb = _total_ram_gb()

        if sys.platform == "win32":
            output = _run_quiet(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]
            )
            best: tuple[str, float] | None = None
            for line in output.splitlines():
                parts = [part.strip() for part in line.split(",")]
                if len(parts) < 2 or not parts[0]:
                    continue
                try:
                    memory = round(float(parts[1]) / 1024.0, 1)
                except ValueError:
                    continue
                if best is None or memory > best[1]:
                    best = (parts[0], memory)
            if best:
                gpu_name, vram_gb = best
            else:
                gpus = [
                    gpu
                    for gpu in _windows_gpus()
                    if gpu["name"]
                    and "basic" not in gpu["name"].lower()
                    and "remote" not in gpu["name"].lower()
                ]
                if gpus:
                    top = max(gpus, key=lambda item: item["vram_gb"])
                    gpu_name = top["name"]
                    vram_gb = top["vram_gb"] or None

        _hardware_cache = {
            "gpu_name": gpu_name,
            "vram_gb": vram_gb,
            "ram_gb": ram_gb,
            "recommended_tier": _recommend_tier(vram_gb, ram_gb),
            "detected": bool(gpu_name or ram_gb),
        }
        return _hardware_cache


# ---------------------------------------------------------------------------
# Catalog payload for the UI
# ---------------------------------------------------------------------------


async def build_catalog() -> dict[str, Any]:
    tags = await ollama_client.fetch_tags()
    installed: set[str] = set()
    if tags["online"]:
        installed = {model["name"] for model in tags.get("models", [])}

    models: list[dict[str, Any]] = []
    for entry in MODEL_CATALOG:
        item = dict(entry)
        item["installed"] = (entry["model"] in installed) if tags["online"] else None
        models.append(item)

    with read_session() as conn:
        onboarding_complete = get_setting(conn, "onboarding_complete", "0") == "1"
        settings = read_settings(conn)

    return {
        "models": models,
        "ollama_online": bool(tags["online"]),
        "ollama_error": tags.get("error"),
        "onboarding_complete": onboarding_complete,
        "default_model": settings["default_model"],
        "other_installed": sorted(name for name in installed if name not in _CATALOG_MODELS),
        "hardware": detect_hardware(),
        "active_pull": _active_pull,
    }


# ---------------------------------------------------------------------------
# Model download (Ollama /api/pull -> normalized NDJSON)
# ---------------------------------------------------------------------------

_active_pull: str | None = None


def active_pull() -> str | None:
    return _active_pull


def _line(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False) + "\n"


def _friendly_pull_error(model: str, detail: str) -> str:
    lowered = detail.lower()
    if "not found" in lowered or "no such model" in lowered:
        return f"“{model}” isn't available from the Ollama library right now. Try again later."
    if "timeout" in lowered or "deadline" in lowered:
        return f"Ollama timed out while downloading “{model}”. Check your internet connection and try again."
    if "space" in lowered or "disk" in lowered:
        return f"Not enough free disk space to download “{model}”."
    return f"Could not download “{model}”: {detail[:300]}"


def start_pull(entry: dict[str, Any]) -> AsyncIterator[str]:
    """Claim the single download slot and return an NDJSON generator for the pull."""

    global _active_pull
    if _active_pull:
        raise AppError(
            f"“{_active_pull}” is already downloading. Wait for it to finish first.",
            code="pull_in_progress",
            status_code=409,
        )

    model = entry["model"]
    _active_pull = model

    async def generator() -> AsyncIterator[str]:
        global _active_pull
        layers: dict[str, dict[str, int]] = {}
        last_status: str | None = None
        last_percent = -1.0
        try:
            timeout = httpx.Timeout(connect=10.0, read=None, write=30.0, pool=10.0)
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream(
                    "POST",
                    f"{config.OLLAMA_URL}/api/pull",
                    json={"model": model, "stream": True},
                ) as response:
                    if response.status_code >= 400:
                        body = (await response.aread()).decode("utf-8", errors="replace")
                        error = ollama_client.ollama_http_error(response.status_code, body, model)
                        yield _line(
                            {
                                "type": "error",
                                "model": model,
                                "code": error.code,
                                "message": error.message,
                            }
                        )
                        return

                    async for raw_line in response.aiter_lines():
                        raw_line = raw_line.strip()
                        if not raw_line:
                            continue
                        try:
                            data = json.loads(raw_line)
                        except ValueError:
                            continue
                        if not isinstance(data, dict):
                            continue
                        if data.get("error"):
                            yield _line(
                                {
                                    "type": "error",
                                    "model": model,
                                    "code": "pull_failed",
                                    "message": _friendly_pull_error(model, str(data["error"])),
                                }
                            )
                            return

                        status = str(data.get("status") or "")
                        digest = data.get("digest")
                        if digest:
                            layer = layers.setdefault(str(digest), {"total": 0, "completed": 0})
                            if isinstance(data.get("total"), (int, float)):
                                layer["total"] = max(layer["total"], int(data["total"]))
                            if isinstance(data.get("completed"), (int, float)):
                                layer["completed"] = max(layer["completed"], int(data["completed"]))

                        total = sum(layer["total"] for layer in layers.values())
                        completed = sum(
                            min(layer["completed"], layer["total"]) if layer["total"] else layer["completed"]
                            for layer in layers.values()
                        )
                        if total <= 0 and isinstance(data.get("total"), (int, float)):
                            total = int(data["total"])
                            completed = int(data.get("completed") or 0)

                        done = status == "success"
                        percent: float | None
                        if done:
                            percent = 100.0
                        elif total > 0:
                            percent = round(min(100.0, completed * 100.0 / total), 1)
                        else:
                            percent = None

                        if (
                            not done
                            and status == last_status
                            and percent is not None
                            and last_percent >= 0
                            and percent - last_percent < 0.15
                            and completed < total
                        ):
                            continue
                        last_status = status
                        if percent is not None:
                            last_percent = percent

                        yield _line(
                            {
                                "type": "progress",
                                "model": model,
                                "status": status,
                                "total": total,
                                "completed": completed,
                                "percent": percent,
                                "done": done,
                            }
                        )

            yield _line({"type": "done", "model": model, "ok": True, "percent": 100.0})
        except httpx.TimeoutException:
            yield _line(
                {
                    "type": "error",
                    "model": model,
                    "code": "ollama_timeout",
                    "message": "Ollama stopped responding while downloading the model. Check your internet connection and try again.",
                }
            )
        except httpx.RequestError:
            yield _line(
                {
                    "type": "error",
                    "model": model,
                    "code": "ollama_offline",
                    "message": ollama_client.offline_message(),
                }
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Model download failed unexpectedly")
            yield _line(
                {
                    "type": "error",
                    "model": model,
                    "code": "pull_failed",
                    "message": f"The model download failed: {exc}",
                }
            )
        finally:
            _active_pull = None

    return generator()
