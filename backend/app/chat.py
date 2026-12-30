"""Streaming chat loop with multi-step Ollama tool calling and SQLite history."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, AsyncIterator

import httpx

from . import config, ollama_client, prompts, tools
from .db import db_session, read_session, utc_now_iso
from .errors import AppError, OllamaError
from .settings import read_settings

logger = logging.getLogger("anime_tracker.chat")

MAX_TOOL_STEPS = 8
HISTORY_MESSAGE_LIMIT = 16
_RELEASE_QUESTION = re.compile(
    r"(?:(?:are there )?(?:any )?(?:(?P<media>anime|manga) )?|what(?:'s| is) )"
    r"(?:airing|releasing|coming out) (?:in|over|within) (?:the )?next (?P<days>\d{1,3}) days"
    r"(?: (?:from|on|in) my list)?[?.!]*",
    re.IGNORECASE,
)


def _ndjson(event: dict[str, Any]) -> str:
    return json.dumps(event, ensure_ascii=False, default=str) + "\n"


def _saved_release_reply(question: re.Match[str]) -> str:
    scope = question["media"]
    media_type = scope.upper() if scope else None
    result = tools.get_upcoming_releases(int(question["days"]))
    releases = [item for item in result["releases"] if media_type in (None, item["media_type"])]
    days = result["days_ahead"]
    category = f" {scope.lower()}" if scope else ""
    if not releases:
        content = f"I found no confirmed{category} releases on your list in the next {days} days."
        if any(media_type in (None, item["media_type"]) for item in result["undated"]):
            content += " Some titles on your list have no confirmed release date."
        return content
    lines = [f"From your list, in the next {days} days:", ""]
    for item in releases:
        label = item["label"]
        if item["kind"] == "episode" and item["episode"] is not None:
            label = f"{label}, episode {item['episode']}" if label else f"Episode {item['episode']}"
        detail = f" ({label})" if label else ""
        lines.append(f"- **{item['title']}**{detail} — {item['airing_at_readable']}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Chat history stored in SQLite
# ---------------------------------------------------------------------------


def _row_to_message(row: Any) -> dict[str, Any]:
    tool_calls: list[Any] = []
    raw_tool_calls = row["tool_calls"]
    if raw_tool_calls:
        try:
            parsed = json.loads(raw_tool_calls)
            if isinstance(parsed, list):
                tool_calls = parsed
        except (TypeError, ValueError):
            tool_calls = []
    return {
        "id": row["id"],
        "role": row["role"],
        "content": row["content"],
        "tool_calls": tool_calls,
        "model_used": row["model_used"],
        "created_at": row["created_at"],
    }


def list_messages() -> list[dict[str, Any]]:
    with read_session() as conn:
        rows = conn.execute("SELECT * FROM chat_messages ORDER BY id ASC").fetchall()
    return [_row_to_message(row) for row in rows]


def clear_messages() -> None:
    with db_session() as conn:
        conn.execute("DELETE FROM chat_messages")


def save_user_message(content: str) -> dict[str, Any]:
    created_at = utc_now_iso()
    with db_session() as conn:
        cursor = conn.execute(
            "INSERT INTO chat_messages (role, content, tool_calls, model_used, created_at) "
            "VALUES ('user', ?, NULL, NULL, ?)",
            (content, created_at),
        )
        row = conn.execute("SELECT * FROM chat_messages WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return _row_to_message(row)


def save_assistant_message(content: str, tool_events: list[dict[str, Any]], model: str) -> dict[str, Any]:
    created_at = utc_now_iso()
    serialized_events = json.dumps(tool_events, ensure_ascii=False) if tool_events else None
    with db_session() as conn:
        cursor = conn.execute(
            "INSERT INTO chat_messages (role, content, tool_calls, model_used, created_at) "
            "VALUES ('assistant', ?, ?, ?, ?)",
            (content, serialized_events, model, created_at),
        )
        row = conn.execute("SELECT * FROM chat_messages WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return _row_to_message(row)


def _load_history(limit: int = HISTORY_MESSAGE_LIMIT) -> list[dict[str, str]]:
    with read_session() as conn:
        rows = conn.execute(
            "SELECT role, content FROM chat_messages ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    history: list[dict[str, str]] = []
    for row in reversed(rows):
        content = str(row["content"] or "").strip()
        if not content:
            continue
        # Keep old turns from crowding out the current request on small context sizes.
        if len(content) > 6000:
            content = content[:6000].rstrip() + "\n…[truncated]"
        history.append({"role": row["role"], "content": content})
    return history


# ---------------------------------------------------------------------------
# Tool call normalisation
# ---------------------------------------------------------------------------


def _normalize_tool_calls(raw_calls: Any) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    if not isinstance(raw_calls, list):
        return normalized
    for raw in raw_calls:
        if not isinstance(raw, dict):
            continue
        function = raw.get("function") if isinstance(raw.get("function"), dict) else {}
        name = function.get("name") or raw.get("name")
        if not name:
            continue
        arguments = function.get("arguments", raw.get("arguments", {}))
        if isinstance(arguments, str):
            try:
                parsed = json.loads(arguments) if arguments.strip() else {}
                arguments = parsed if isinstance(parsed, dict) else {}
            except ValueError:
                arguments = {}
        if not isinstance(arguments, dict):
            arguments = {}
        call: dict[str, Any] = {"function": {"name": str(name), "arguments": arguments}}
        if raw.get("id"):
            call["id"] = raw["id"]
        normalized.append(call)
    return normalized


# ---------------------------------------------------------------------------
# Streaming chat
# ---------------------------------------------------------------------------


async def chat_stream(user_message: str, requested_model: str | None = None) -> AsyncIterator[str]:
    """Yield NDJSON events: start, thinking, delta, tool_start, tool_result, done, error."""

    message_text = str(user_message or "").strip()
    if not message_text:
        yield _ndjson({"type": "error", "code": "empty_message", "message": "Type a message first."})
        return

    try:
        with read_session() as conn:
            settings = read_settings(conn)
    except Exception as exc:  # pragma: no cover - DB failure safety net
        logger.exception("Could not read settings")
        yield _ndjson({"type": "error", "code": "db_error", "message": f"Could not read local settings: {exc}"})
        return

    model = str(requested_model or settings["default_model"]).strip() or settings["default_model"]

    try:
        user_row = save_user_message(message_text)
        history = _load_history()
    except Exception as exc:  # pragma: no cover
        logger.exception("Could not save chat message")
        yield _ndjson({"type": "error", "code": "db_error", "message": f"Could not save your message locally: {exc}"})
        return

    yield _ndjson(
        {
            "type": "start",
            "user_message": user_row,
            "model": model,
            "settings": {"num_ctx": settings["num_ctx"], "keep_alive": settings["keep_alive"]},
        }
    )

    release_question = _RELEASE_QUESTION.fullmatch(message_text)
    if release_question:
        content = _saved_release_reply(release_question)
        yield _ndjson({"type": "delta", "content": content})
        yield _ndjson({"type": "done", "message": save_assistant_message(content, [], model)})
        return

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": prompts.build_system_prompt()},
        *history,
    ]
    preamble_parts: list[str] = []
    tool_events: list[dict[str, Any]] = []
    final_content = ""
    final_found = False

    try:
        async with httpx.AsyncClient(timeout=ollama_client.DEFAULT_TIMEOUT) as client:
            for step in range(1, MAX_TOOL_STEPS + 1):
                body = {
                    "model": model,
                    "messages": messages,
                    "stream": True,
                    "tools": tools.TOOL_SCHEMAS,
                    "keep_alive": settings["keep_alive"],
                    "options": {
                        "num_ctx": int(settings["num_ctx"]),
                        "temperature": 0.4,
                    },
                }

                turn_parts: list[str] = []
                raw_tool_calls: Any = None

                try:
                    async with client.stream("POST", f"{config.OLLAMA_URL}/api/chat", json=body) as response:
                        if response.status_code >= 400:
                            error_text = (await response.aread()).decode("utf-8", errors="replace")
                            raise ollama_client.ollama_http_error(response.status_code, error_text, model)

                        async for line in response.aiter_lines():
                            line = line.strip()
                            if not line:
                                continue
                            try:
                                chunk = json.loads(line)
                            except ValueError:
                                continue
                            if not isinstance(chunk, dict):
                                continue
                            if chunk.get("error"):
                                raise ollama_client.ollama_http_error(
                                    500, json.dumps({"error": str(chunk["error"])}), model
                                )
                            message = chunk.get("message") if isinstance(chunk.get("message"), dict) else {}
                            thinking_delta = message.get("thinking")
                            if thinking_delta:
                                yield _ndjson({"type": "thinking", "content": str(thinking_delta)})
                            content_delta = message.get("content")
                            if content_delta:
                                text = str(content_delta)
                                turn_parts.append(text)
                                yield _ndjson({"type": "delta", "content": text})
                            if message.get("tool_calls"):
                                raw_tool_calls = message["tool_calls"]
                except OllamaError:
                    raise
                except (httpx.TimeoutException, httpx.RequestError):
                    raise OllamaError(
                        ollama_client.offline_message(), code="ollama_offline", status_code=503
                    ) from None

                turn_content = "".join(turn_parts)
                normalized_calls = _normalize_tool_calls(raw_tool_calls)

                if not normalized_calls:
                    final_content = turn_content
                    final_found = True
                    break

                # The model wants to inspect data before giving its real answer.
                if turn_content.strip():
                    preamble_parts.append(turn_content.strip())

                messages.append(
                    {
                        "role": "assistant",
                        "content": turn_content,
                        "tool_calls": normalized_calls,
                    }
                )

                for call in normalized_calls:
                    function = call["function"]
                    name = function["name"]
                    arguments = function.get("arguments") if isinstance(function.get("arguments"), dict) else {}
                    label = tools.TOOL_LABELS.get(name, "Used a tool")
                    call_id = f"step{step}-call{len(tool_events) + 1}"

                    yield _ndjson(
                        {
                            "type": "tool_start",
                            "id": call_id,
                            "name": name,
                            "label": label,
                            "arguments": arguments,
                        }
                    )

                    ok = True
                    error_message: str | None = None
                    result: dict[str, Any] | None = None
                    try:
                        result = await tools.execute_tool(name, arguments)
                    except AppError as exc:
                        ok = False
                        error_message = exc.message
                        result = {"error": exc.message}
                    except Exception as exc:  # keep the conversation alive on tool bugs
                        logger.exception("Tool %s crashed", name)
                        ok = False
                        error_message = f"The {name} tool failed unexpectedly."
                        result = {"error": error_message}

                    summary = tools.summarize_tool_result(name, arguments, result if ok else None, error_message)

                    yield _ndjson(
                        {
                            "type": "tool_result",
                            "id": call_id,
                            "name": name,
                            "label": label,
                            "ok": ok,
                            "summary": summary,
                            "error": error_message,
                        }
                    )
                    tool_events.append(
                        {
                            "id": call_id,
                            "name": name,
                            "label": label,
                            "summary": summary,
                            "ok": ok,
                        }
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_name": name,
                            "content": json.dumps(result, ensure_ascii=False, default=str),
                        }
                    )

                if preamble_parts:
                    # Keep live-streamed commentary visually separated from the final answer.
                    yield _ndjson({"type": "delta", "content": "\n\n"})

        if not final_found:
            final_content = (
                "I gathered the data but couldn't finish the answer within the tool-call limit. "
                "Please ask again, perhaps a little more specifically."
            )
            yield _ndjson({"type": "delta", "content": final_content})

        if not final_content.strip():
            if preamble_parts:
                # The model only wrote pre-tool commentary; keep that as the reply.
                stored_content = "\n\n".join(preamble_parts)
            else:
                final_content = "I couldn't generate a reply to that. Please try rephrasing your question."
                yield _ndjson({"type": "delta", "content": final_content})
                stored_content = final_content
        else:
            stored_parts = [*preamble_parts, final_content.strip()] if preamble_parts else [final_content.strip()]
            stored_content = "\n\n".join(part for part in stored_parts if part)

        try:
            assistant_row = save_assistant_message(stored_content, tool_events, model)
        except Exception as exc:  # pragma: no cover
            logger.exception("Could not save assistant message")
            yield _ndjson(
                {
                    "type": "error",
                    "code": "db_error",
                    "message": f"Got a reply but couldn't save it locally: {exc}",
                }
            )
            return

        yield _ndjson({"type": "done", "message": assistant_row})

    except OllamaError as exc:
        yield _ndjson({"type": "error", "code": exc.code, "message": exc.message})
    except AppError as exc:
        yield _ndjson({"type": "error", "code": exc.code, "message": exc.message})
    except Exception:  # pragma: no cover - last-resort safety net
        logger.exception("Unexpected chat failure")
        yield _ndjson(
            {
                "type": "error",
                "code": "internal_error",
                "message": "Something went wrong while chatting with Ollama. Check the backend logs and try again.",
            }
        )
