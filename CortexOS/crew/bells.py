"""One line for everything a page listens to.

A browser keeps at most six connections to one address, over all its tabs, for as long as it speaks plain http, and that is what an
office network speaks. With a stream for each part of a page two tabs used them up, and after that every read waited without end. So a
tab has one line: ``GET /crew/bells?p=<a stream>&p=<a stream>``. ``PUT /crew/bells/<its id>`` says anew what it listens to.

Nothing is allowed here. Each stream is asked for from inside, through the whole application, gate included, as the person who names it,
the way ``ui_bundle.install_pack`` asks for its reads. So a private thread stays private, and a session that ends takes its streams with
it at the next beat. A stream that is refused says so for itself, and the others go on.

What comes down the line, as server-sent events:

    event: hello     its id, for the PUT
    event: beat      every 20 seconds, so that a line that died without a word is noticed
    [address, 200]   this stream is there. Any other number: refused with it, and 0: it was there and ended
    [address, "message", "{...}"]   what this stream says, word for word
"""

from __future__ import annotations

import asyncio
import codecs
import hmac
import json
import logging
import re
import secrets
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import unquote

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.datastructures import Headers
from starlette.types import Message, Scope

from CortexOS.crew import signin

log = logging.getLogger(__name__)

MOST = 12  # streams that one call may name
BEAT_S = 20.0
#: What waits for a slow reader. When it is full each stream waits too, falls behind on the bus, and says "resync" by itself.
WAITS = 200
#: Only a stream of the app itself, by its path.
_STREAM = re.compile(r"/crew/[^?#\s]{1,300}/events(?:\?[^#\s]{0,300})?")
_DROP = frozenset({b"accept-encoding", b"content-length", b"content-type", b"if-none-match", b"range", b"transfer-encoding"})
_GONE = "This line is not there any more."


def _whose() -> str:
    """The session behind a call, so that nobody hangs a stream on somebody else's line. Empty while sign-in is off."""
    person = signin.current()
    return person.session or person.id if person else ""


def wrong(named: Any) -> str:
    """Why this list is not taken, or nothing."""
    if not named or not isinstance(named, list) or not all(isinstance(a, str) and _STREAM.fullmatch(a) for a in named):
        return "Name the streams of this app, each by its path."
    return f"One line carries at most {MOST} streams." if len(set(named)) > MOST else ""


class Line:
    """What one tab hears."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.id = secrets.token_urlsafe(18)
        self.whose = _whose()
        self.frames: asyncio.Queue[str] = asyncio.Queue(WAITS)
        self.on: dict[str, asyncio.Task[None]] = {}

    def listen(self, outer: Scope, named: list[str]) -> None:
        """Exactly these from now on. One that is there already goes on as it is."""
        for address in [a for a in self.on if a not in named]:
            self.on.pop(address).cancel()
        for address in dict.fromkeys(named):
            if address not in self.on:
                self.on[address] = asyncio.create_task(self._carry(outer, address))

    def end(self) -> None:
        for task in self.on.values():
            task.cancel()
        self.on.clear()

    async def _say(self, *what: Any) -> None:
        await self.frames.put(f"data: {json.dumps(what)}\n\n")

    async def _carry(self, outer: Scope, address: str) -> None:
        """One stream, from its first word until it ends or nobody wants it any more."""
        status = 0
        try:
            status = await self._ask(outer, address)
        except Exception:  # noqa: BLE001 - one stream that breaks is said for itself, and never ends the others
            log.warning("a stream broke off: %s", address.partition("?")[0], exc_info=True)
        if self.on.get(address) is asyncio.current_task():
            del self.on[address]
        await self._say(address, status)

    async def _ask(self, outer: Scope, address: str) -> int:
        """Carries it until it ends. What it was refused with, or 0."""
        path, _, query = address.partition("?")
        scope: Scope = {
            **{k: outer[k] for k in ("type", "asgi", "http_version", "scheme", "server", "client", "root_path") if k in outer},
            "method": "GET",
            "path": unquote(path),
            "raw_path": path.encode("latin-1", "replace"),
            "query_string": query.encode("latin-1", "replace"),
            "headers": [(k, v) for k, v in outer["headers"] if k not in _DROP],
            "state": dict(outer.get("state") or {}),
        }
        words, rest, asked, refused = codecs.getincrementaldecoder("utf-8")("replace"), "", False, 0

        async def receive() -> Message:
            nonlocal asked
            if asked:
                await asyncio.Event().wait()  # whoever wants no more cancels it
            asked = True
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: Message) -> None:
            nonlocal rest, refused
            if message["type"] == "http.response.start":
                kind = Headers(raw=list(message.get("headers", []))).get("content-type", "")
                if message["status"] == 200 and kind.startswith("text/event-stream"):
                    await self._say(address, 200)
                else:
                    refused = message["status"] if message["status"] >= 300 else 415
            elif message["type"] == "http.response.body" and not refused:
                *blocks, rest = (rest + words.decode(message.get("body", b"")).replace("\r\n", "\n")).split("\n\n")
                for block in blocks:
                    name, data = _read(block)
                    if data:
                        await self._say(address, name, data)

        await self.app(scope, receive, send)
        return refused


def _read(block: str) -> tuple[str, str]:
    """The name and the words of one event. A comment, such as a ping, has none."""
    name, data = "message", []
    for line in block.split("\n"):
        field, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if field == "event":
            name = value
        elif field == "data":
            data.append(value)
    return name, "\n".join(data)


def install(app: FastAPI) -> None:
    lines: dict[str, Line] = {}

    @app.get(signin.BELLS)
    async def bells(request: Request) -> Response:
        named = request.query_params.getlist("p")
        if no := wrong(named):
            return JSONResponse({"detail": no}, 422)

        async def stream() -> AsyncIterator[str]:
            line = Line(request.app)
            lines[line.id] = line
            try:
                yield f"event: hello\ndata: {line.id}\n\n"
                line.listen(request.scope, named)
                while True:
                    try:
                        async with asyncio.timeout(BEAT_S):
                            frame = await line.frames.get()
                    except TimeoutError:
                        frame = "event: beat\ndata: 1\n\n"
                    yield frame
            finally:
                lines.pop(line.id, None)
                line.end()

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.put(signin.BELLS + "/{line_id}")
    async def listen(line_id: str, request: Request) -> Response:
        line = lines.get(line_id)
        if line is None or not hmac.compare_digest(line.whose.encode(), _whose().encode()):
            return JSONResponse({"detail": _GONE}, 404)
        try:
            named = (await request.json())["p"]
        except (ValueError, KeyError, TypeError):
            named = None
        if no := wrong(named):
            return JSONResponse({"detail": no}, 422)
        line.listen(request.scope, named)
        return Response(status_code=204)
