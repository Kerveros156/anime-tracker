"""Thin async wrapper around the local Ollama HTTP API."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from . import config
from .errors import OllamaError

# Generous read timeout: local 12B models can take a while to think on first load.
DEFAULT_TIMEOUT = httpx.Timeout(connect=5.0, read=None, write=60.0, pool=5.0)
SHORT_TIMEOUT = httpx.Timeout(20.0, connect=3.0)


def offline_message() -> str:
    return (
        "Ollama is offline. Start it by running `ollama serve` in a terminal, "
        "then try again."
    )


def missing_model_message(model: str) -> str:
    return (
        f"Model “{model}” isn't installed. Run `ollama pull {model}` in a terminal, "
        "or pick an installed model from the dropdown."
    )


def _model_name(model: str | None) -> str:
    return model or "the selected model"


def ollama_http_error(status: int, body_text: str, model: str) -> OllamaError:
    """Map an Ollama error response to a friendly, actionable exception."""

    detail = ""
    try:
        parsed = json.loads(body_text)
        if isinstance(parsed, dict):
            detail = str(parsed.get("error") or parsed.get("message") or "")
    except ValueError:
        detail = body_text.strip()[:400]

    lowered = detail.lower()
    if (
        status == 404
        or "not found" in lowered
        or "try pulling" in lowered
        or "pull model" in lowered
        or "no such model" in lowered
    ):
        return OllamaError(missing_model_message(model), code="model_not_found", status_code=404)
    if "does not support tools" in lowered or "tool" in lowered and "not support" in lowered:
        return OllamaError(
            f"Model “{model}” doesn't support tool calling. Try a tool-capable model such as "
            "gemma4:12b or qwen3.5:9b, or pick one with tool support from the dropdown.",
            code="tools_not_supported",
            status_code=400,
        )
    if "out of memory" in lowered or "memory" in lowered and "alloc" in lowered:
        return OllamaError(
            f"Ollama ran out of memory while loading “{model}”. Unload other models or lower "
            "num_ctx in Settings & Sync, then try again.",
            code="ollama_oom",
            status_code=503,
        )
    if "context" in lowered and ("exceed" in lowered or "too long" in lowered):
        return OllamaError(
            f"The conversation is longer than “{model}”'s context window. Raise num_ctx in "
            "Settings & Sync or clear the chat.",
            code="context_length",
            status_code=400,
        )
    message = f"Ollama returned an error ({status})"
    if detail:
        message += f": {detail[:300]}"
    return OllamaError(message, code="ollama_error", status_code=503 if status >= 500 else 400)


def _offline_error() -> OllamaError:
    return OllamaError(offline_message(), code="ollama_offline", status_code=503)


async def _read_error(response: httpx.Response) -> str:
    try:
        return (await response.aread()).decode("utf-8", errors="replace")
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Discovery / VRAM management
# ---------------------------------------------------------------------------


async def fetch_tags() -> dict[str, Any]:
    """GET /api/tags. Always returns a dict (``online: False`` when unreachable)."""

    try:
        async with httpx.AsyncClient(timeout=SHORT_TIMEOUT) as client:
            response = await client.get(f"{config.OLLAMA_URL}/api/tags")
    except (httpx.TimeoutException, httpx.RequestError):
        return {"online": False, "models": [], "error": offline_message()}
    if response.status_code != 200:
        return {
            "online": False,
            "models": [],
            "error": f"Ollama answered with HTTP {response.status_code}. Is `ollama serve` running?",
        }
    try:
        data = response.json()
    except ValueError:
        return {"online": False, "models": [], "error": "Ollama returned an unreadable response."}

    models: list[dict[str, Any]] = []
    for item in data.get("models") or []:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        details = item.get("details") or {}
        size = item.get("size") or 0
        models.append(
            {
                "name": item.get("name"),
                "model": item.get("model") or item.get("name"),
                "size": size,
                "size_gb": round(float(size) / (1024**3), 2) if size else None,
                "parameter_size": details.get("parameter_size") or "",
                "quantization_level": details.get("quantization_level") or "",
                "family": details.get("family") or "",
                "modified_at": item.get("modified_at"),
            }
        )
    return {"online": True, "models": models, "error": None}


async def fetch_ps() -> dict[str, Any]:
    """GET /api/ps — which models are currently occupying VRAM."""

    try:
        async with httpx.AsyncClient(timeout=SHORT_TIMEOUT) as client:
            response = await client.get(f"{config.OLLAMA_URL}/api/ps")
    except (httpx.TimeoutException, httpx.RequestError):
        return {"online": False, "models": [], "error": offline_message()}
    if response.status_code != 200:
        return {
            "online": False,
            "models": [],
            "error": f"Ollama answered with HTTP {response.status_code}. Is `ollama serve` running?",
        }
    try:
        data = response.json()
    except ValueError:
        return {"online": False, "models": [], "error": "Ollama returned an unreadable response."}

    models: list[dict[str, Any]] = []
    for item in data.get("models") or []:
        if not isinstance(item, dict):
            continue
        name = item.get("name") or item.get("model")
        if not name:
            continue
        size = int(item.get("size") or 0)
        size_vram = int(item.get("size_vram") or 0)
        models.append(
            {
                "name": name,
                "model": item.get("model") or name,
                "size": size,
                "size_vram": size_vram,
                "size_gb": round(size / (1024**3), 2) if size else 0.0,
                "size_vram_gb": round(size_vram / (1024**3), 2) if size_vram else 0.0,
                "expires_at": item.get("expires_at"),
                "context_length": item.get("context_length"),
            }
        )
    return {"online": True, "models": models, "error": None}


async def unload_model(client: httpx.AsyncClient, model: str, num_ctx: int) -> None:
    """POST /api/chat with ``keep_alive: 0`` to immediately release a model's VRAM."""

    body = {
        "model": model,
        "keep_alive": 0,
        "options": {"num_ctx": int(num_ctx)},
    }
    try:
        response = await client.post(f"{config.OLLAMA_URL}/api/chat", json=body)
    except (httpx.TimeoutException, httpx.RequestError):
        raise _offline_error() from None
    if response.status_code >= 400:
        raise ollama_http_error(response.status_code, response.text, model)


async def unload_all_loaded(num_ctx: int, *, except_model: str | None = None) -> list[str]:
    """Unload every currently resident Ollama model (optionally sparing one)."""

    ps = await fetch_ps()
    if not ps["online"]:
        raise _offline_error()
    targets = [
        item["name"]
        for item in ps["models"]
        if except_model is None or item["name"] != except_model
    ]
    unloaded: list[str] = []
    if not targets:
        return unloaded
    try:
        async with httpx.AsyncClient(timeout=SHORT_TIMEOUT) as client:
            for name in targets:
                await unload_model(client, name, num_ctx)
                unloaded.append(name)
    except OllamaError:
        raise
    return unloaded


async def switch_active_model(target_model: str, num_ctx: int) -> dict[str, Any]:
    """Make sure no other model is loaded before using ``target_model``."""

    tags = await fetch_tags()
    if not tags["online"]:
        raise _offline_error()
    installed = {model["name"] for model in tags["models"]}
    if target_model not in installed:
        raise OllamaError(missing_model_message(target_model), code="model_not_found", status_code=404)

    ps = await fetch_ps()
    if not ps["online"]:
        raise _offline_error()
    loaded = [item["name"] for item in ps["models"]]
    to_unload = [name for name in loaded if name != target_model]
    unloaded: list[str] = []
    if to_unload:
        try:
            async with httpx.AsyncClient(timeout=SHORT_TIMEOUT) as client:
                for name in to_unload:
                    await unload_model(client, name, num_ctx)
                    unloaded.append(name)
        except OllamaError:
            raise
    return {"ok": True, "model": target_model, "unloaded": unloaded, "already_loaded": loaded}


# ---------------------------------------------------------------------------
# Structured (non-streaming) JSON calls used by recommendations
# ---------------------------------------------------------------------------


def parse_json_loose(text: str) -> Any:
    """Parse JSON that may be wrapped in code fences or surrounded by chatter."""

    if text is None:
        raise ValueError("Empty response")
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except ValueError:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        return json.loads(cleaned[start : end + 1])
    start = cleaned.find("[")
    end = cleaned.rfind("]")
    if start != -1 and end > start:
        return json.loads(cleaned[start : end + 1])
    raise ValueError("Response did not contain JSON")


async def json_chat(
    client: httpx.AsyncClient,
    *,
    model: str,
    messages: list[dict[str, Any]],
    format_schema: dict[str, Any],
    settings: dict[str, Any],
    temperature: float = 0.5,
) -> Any:
    """One non-streaming Ollama chat call constrained to a JSON schema."""

    body = {
        "model": model,
        "messages": messages,
        "stream": False,
        "format": format_schema,
        "keep_alive": settings["keep_alive"],
        "options": {
            "num_ctx": int(settings["num_ctx"]),
            "temperature": temperature,
        },
    }
    try:
        response = await client.post(f"{config.OLLAMA_URL}/api/chat", json=body)
    except (httpx.TimeoutException, httpx.RequestError):
        raise _offline_error() from None
    if response.status_code >= 400:
        raise ollama_http_error(response.status_code, response.text, model)
    try:
        data = response.json()
    except ValueError:
        raise OllamaError("Ollama returned an unreadable response.", code="ollama_bad_response") from None
    if isinstance(data, dict) and data.get("error"):
        raise ollama_http_error(500, json.dumps({"error": data["error"]}), model)
    message = data.get("message") if isinstance(data, dict) else None
    content = (message or {}).get("content") or ""
    return parse_json_loose(content)
