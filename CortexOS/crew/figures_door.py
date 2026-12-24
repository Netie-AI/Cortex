"""The AI model for the business data, through the app.

DMS works a figure out with the help of an AI model. It holds no key and asks at one address, in the usual form
(``POST /v1/chat/completions``). In the one app that address is this door: it listens on this computer only, opens to
the one word that DMS has (``app_parts.key``), and asks the model the app itself uses, in the way the app always
asks (``llm.chat``: through OpenVault). So the key a company adds on the Vault page also serves its figures,
and what they cost is counted with the rest.

Nothing here is kept or logged: a request holds what is in the company's tables.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import threading
import uuid
from collections.abc import Awaitable, Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from CortexOS.crew import app_parts, model_words
from CortexOS.crew import llm as llm_mod

log = logging.getLogger(__name__)

PORT_ENV = "CREW_FIGURES_DOOR"
PATH = "/v1/chat/completions"
MAX_BODY = 8 * 1024 * 1024
MAX_TOKENS = 8192
WAIT_S = 180

NO_MODEL = "No AI model is connected, and the figures are worked out with one. Connect one on the Vault page, then try again. Files and Tables work without it."

Chat = Callable[..., Awaitable[llm_mod.LLMResult]]


def reply(got: llm_mod.LLMResult) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": got.text or None}
    if got.tool_calls:
        message["tool_calls"] = [
            {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.args, ensure_ascii=False)}}
            for c in got.tool_calls
        ]
    return {
        "id": "chatcmpl-" + uuid.uuid4().hex, "object": "chat.completion", "model": got.model,
        "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if got.tool_calls else got.finish_reason or "stop"}],
        "usage": {"prompt_tokens": got.prompt_tokens or 0, "completion_tokens": got.completion_tokens or 0},
    }  # fmt: skip


class Door:
    def __init__(self, port: int, word: str, loop: asyncio.AbstractEventLoop, chat: Chat) -> None:
        door = self
        self.word, self.loop, self.chat = word, loop, chat
        #: Why the model gave no answer the last time, for the person who looks at Numbers.
        self.problem = ""

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a: Any) -> None:
                return

            def do_GET(self) -> None:
                self.say(200 if self.path == "/api/healthz" else 404, {"status": "ok"} if self.path == "/api/healthz" else {})

            def do_POST(self) -> None:
                self.say(*door.answer(self))

            def say(self, status: int, body: dict[str, Any]) -> None:
                data = json.dumps(body, ensure_ascii=False).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True, name="figures-door").start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def answer(self, asked: BaseHTTPRequestHandler) -> tuple[int, dict[str, Any]]:
        def no(status: int, kind: str) -> tuple[int, dict[str, Any]]:
            asked.close_connection = True
            return status, {"error": {"type": kind, "message": kind}}

        if asked.path != PATH:
            return no(404, "not_found")
        said = asked.headers.get("Authorization", "").encode("utf-8", "replace")
        if not hmac.compare_digest(said, f"Bearer {self.word}".encode()):
            return no(401, "unauthorized")
        size = asked.headers.get("Content-Length", "")
        if not size.isdigit() or int(size) > MAX_BODY:
            return no(413, "too_large")
        try:
            body = json.loads(asked.rfile.read(int(size)))
            messages, tools = body["messages"], body.get("tools") or None
            most = min(max(int(body.get("max_tokens") or 4096), 1), MAX_TOKENS)
        except (ValueError, KeyError, TypeError, AttributeError):
            return no(400, "bad_request")
        try:
            route = llm_mod.resolve_route()
            call: Any = self.chat(route.model, messages, tools=tools, api_base=route.api_base, max_tokens=most, timeout=WAIT_S)
            got = asyncio.run_coroutine_threadsafe(call, self.loop).result(WAIT_S + 10)
        except llm_mod.LLMError as exc:
            log.warning("the figures got no answer from the model: %s", exc.kind or "not connected")
            self.problem = exc.plain if exc.kind else NO_MODEL
            return no(429 if exc.kind == model_words.BUSY else 502, exc.kind or "model_not_connected")
        except Exception as exc:  # noqa: BLE001 - DMS needs an answer, and the page shows which figures are missing
            log.warning("the figures got no answer from the model: %s", type(exc).__name__)
            self.problem = "The AI model did not answer."
            return no(502, "model_failed")
        self.problem = ""
        llm_mod.record_usage(got)
        return 200, reply(got)


def open_door(chat: Chat) -> Door | None:
    """None when this copy has no figures of its own beside it (``CREW_FIGURES_DOOR`` is empty)."""
    port = os.environ.get(PORT_ENV, "").strip()
    if not port:
        return None
    try:
        door = Door(int(port), app_parts.key("model"), asyncio.get_running_loop(), chat)
    except (app_parts.PartError, OSError, ValueError, OverflowError) as exc:
        log.error("the figures cannot ask the AI model, everything else works: %s", exc)
        return None
    log.info("the figures ask the AI model at 127.0.0.1:%s", door.port)
    return door
