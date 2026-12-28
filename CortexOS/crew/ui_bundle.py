"""The app for a slow line: packed, compressed, kept by the browser, with the less used pages fetched when opened.

The files in ``ui/`` stay as they are and stay readable. At start this server joins the ones of the first screen
into one script and one stylesheet, and the others into one script for each part, each named after what is in it,
so a browser may keep them for good and an updated file gets a new name. ``CREW_UI_PLAIN=1`` serves the files one by
one. There is no build step and nothing to install. What is written for whoever reads the files stays in them: a
comment that has its lines to itself is not sent, and every line of code keeps its number.
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import html
import json
import os
import re
import threading
import zlib
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from CortexOS.crew import signin

try:  # used when somebody has installed it; nothing needs it
    import brotli  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover
    brotli = None

#: part -> (its files, in the order they are read; the parts it borrows from). A file of app.html that is in no
#: part belongs to the first load, so a new one works without a line here.
PARTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "docs": (("co-docs-edit", "co-docs"), ("tables", "web")),
    "tables": (("co-tables", "co-when"), ()),
    "calendar": (("co-calendar",), ()),
    "stock": (("co-stock3d", "co-stock"), ("machines",)),
    "mail": (("co-mail",), ()),
    "past": (("co-past",), ()),
    "skills": (("co-skills",), ()),
    "chat": (("co-chat", "co-beside"), ("skills", "flows", "computers", "trail")),
    "flows": (("co-flows", "co-constructor"), ()),
    "machines": (("co-machines",), ()),
    "computers": (("co-computers",), ()),
    "web": (("co-web",), ()),
    "check": (("co-check",), ()),
    "films": (("co-film",), ()),
    "meetings": (("co-meetings",), ()),
    "apps": (("co-apps",), ()),
    "billing": (("co-billing",), ()),
    "bills": (("co-bills",), ()),
    "demo": (("co-demo",), ()),
    "setup": (("co-setup",), ()),
    "trail": (("co-trail",), ()),
    "vault": (("co-vault",), ()),
    "laptop": (("co-laptop",), ()),
    "team": (("co-team",), ()),
    "care": (("co-care",), ()),
    "plan": (("co-schedule",), ()),
    "data": (("co-data",), ()),
    "jobs": (("co-jobs-page",), ()),
    "tour": (("co-tour",), ()),
}
FOREVER = "public, max-age=31536000, immutable"
APP_HEADERS = {
    "Cache-Control": "no-cache",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; object-src 'none'; "
    "frame-ancestors 'self'; base-uri 'none'",
}
_SCRIPT = re.compile(r'[ \t]*<script src="/([A-Za-z0-9_-]+)\.js"></script>\n')
_STYLE = re.compile(r'[ \t]*<link rel="stylesheet" href="/([A-Za-z0-9_-]+)\.css" />\n')
_NOTE = re.compile(r"^[ \t]*/\*(?:(?!\*/)[\s\S])*\*/[ \t]*\n", re.MULTILINE)


def without_notes(text: str) -> str:
    """The code without the comments that stand alone. One inside a text over several lines would go too: the test looks for that."""
    return _NOTE.sub(lambda m: "\n" * m[0].count("\n"), text)


def plain() -> bool:
    return os.environ.get("CREW_UI_PLAIN", "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class File:
    media: str
    body: bytes
    packed: dict[str, bytes]


def _file(media: str, body: bytes) -> File:
    packed = {"gzip": gzip.compress(body, 9, mtime=0)}
    if brotli is not None:  # pragma: no cover
        packed["br"] = brotli.compress(body, quality=11)
    return File(media, body, packed)


@dataclass
class Built:
    stamp: tuple[Any, ...]
    page: File
    files: dict[str, File]
    etag: str


class Bundles:
    """What is served. Made at start, and again when a file of ``ui/`` has changed."""

    def __init__(self, ui: Path) -> None:
        self.ui = ui
        self._built: Built | None = None
        self._lock = threading.Lock()

    def _stamp(self) -> tuple[Any, ...]:
        found = [(e.name, s.st_mtime_ns, s.st_size) for e in os.scandir(self.ui) if e.is_file() and (s := e.stat())]
        return (signin.enabled(), *sorted(found))

    def current(self) -> Built:
        stamp = self._stamp()
        with self._lock:
            if self._built is None or self._built.stamp != stamp:
                self._built = self._build(stamp)
            return self._built

    def _build(self, stamp: tuple[Any, ...]) -> Built:
        page = (self.ui / "app.html").read_text(encoding="utf-8")
        scripts, styles = _SCRIPT.findall(page), _STYLE.findall(page)
        files: dict[str, File] = {}

        def join(kind: str, name: str, names: list[str]) -> str:
            end = ".js" if kind == "js" else ".css"
            sep = "\n;\n" if kind == "js" else "\n"
            body = sep.join(without_notes((self.ui / f"{n}{end}").read_text(encoding="utf-8")) for n in names).encode()
            address = f"b-{name}-{hashlib.sha256(body).hexdigest()[:16]}{end}"
            files[address] = _file("text/javascript" if kind == "js" else "text/css", body)
            return "/" + address

        later = {n for names, _ in PARTS.values() for n in names}
        first = [n for n in scripts if n not in later]
        if signin.enabled():
            first.append("signin-app")  # who is here, and back to the door when the session ends
        parts = {
            part: {"js": join("js", part, list(names)), "needs": list(needs)}
            for part, (names, needs) in PARTS.items()
            if all(n in scripts for n in names)
        }
        css, js = join("css", "app", styles), join("js", "app", first)
        note = html.escape(json.dumps(parts, separators=(",", ":")), quote=True)
        out, seen = page, iter([f'  <link rel="stylesheet" href="{css}" />\n  <meta name="netie-lazy" content="{note}" />\n'])
        out = _STYLE.sub(lambda _: next(seen, ""), out)
        script = iter([f'  <script src="{js}"></script>\n'])
        out = _SCRIPT.sub(lambda _: next(script, ""), out)
        body = out.encode()
        return Built(stamp, _file("text/html; charset=utf-8", body), files, f'"{hashlib.sha256(body).hexdigest()[:20]}"')


def _send(request: Request, file: File, headers: dict[str, str]) -> Response:
    accepts = request.headers.get("accept-encoding", "")
    headers = {**headers, "Vary": "Accept-Encoding", "X-Content-Type-Options": "nosniff"}
    for coding in ("br", "gzip"):
        if coding in file.packed and coding in accepts:
            return Response(file.packed[coding], media_type=file.media, headers={**headers, "Content-Encoding": coding})
    return Response(file.body, media_type=file.media, headers=headers)


def install(app: FastAPI, ui: Path) -> None:
    """``/app`` packed, and its files. Call before the single files are routed: the first route to match answers."""
    if plain() or not (ui / "app.html").is_file():
        return
    bundles = Bundles(ui)
    bundles.current()  # made at start, so the first visitor does not wait for it
    app.state.bundles = bundles

    @app.get("/app", name="app.html")
    def page(request: Request) -> Response:
        built = bundles.current()
        headers = {**APP_HEADERS, "ETag": built.etag}
        if request.headers.get("if-none-match") == built.etag:
            return Response(status_code=304, headers=headers)
        return _send(request, built.page, headers)

    @app.get("/b-{name}")
    def packed(name: str, request: Request) -> Response:
        file = bundles.current().files.get("b-" + name)
        if file is None:  # an older name: the app was updated, and the page asks for /app again
            return JSONResponse({"detail": "This file was replaced by a newer one."}, 404, {"Cache-Control": "no-store"})
        return _send(request, file, {"Cache-Control": FOREVER})


# -- many reads in one request ------------------------------------------------

MOST = 30
_ALONE = {"alone": True}
_KEEP = ("content-type", "x-netie-", "x-crew-")  # what an answer begins its header names with: a page reads its own from a pack too


class _NotWords(Exception):
    """A stream or a file: the page asks for it by itself."""


async def _read(request: Request, address: str) -> dict[str, Any]:
    """One GET, through the whole application, gate included, as the same person."""
    path, _, query = address.partition("?")
    if not path.startswith("/crew/") or unquote(path).rstrip("/") == signin.PACK:
        return _ALONE
    outer = request.scope
    drop = {b"accept-encoding", b"if-none-match", b"range", b"content-length"}
    scope: Scope = {
        **{k: outer[k] for k in ("type", "asgi", "http_version", "scheme", "server", "client", "root_path") if k in outer},
        "method": "GET",
        "path": unquote(path),
        "raw_path": path.encode("latin-1", "replace"),
        "query_string": query.encode("latin-1", "replace"),
        "headers": [(k, v) for k, v in outer["headers"] if k not in drop],
        "state": dict(outer.get("state") or {}),
    }
    status, headers, body, asked = 500, Headers(), bytearray(), False

    async def receive() -> Message:
        nonlocal asked
        if asked:
            await asyncio.Event().wait()  # nobody hangs up on a read from inside
        asked = True
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        nonlocal status, headers
        if message["type"] == "http.response.start":
            status, headers = message["status"], Headers(raw=list(message.get("headers", [])))
            if status < 300 and not headers.get("content-type", "").startswith("application/json"):
                raise _NotWords
        elif message["type"] == "http.response.body":
            body.extend(message.get("body", b""))

    try:
        await request.app(scope, receive, send)
        return {"status": status, "headers": {k: v for k, v in headers.items() if k.startswith(_KEEP)}, "body": body.decode()}
    except Exception:  # noqa: BLE001 - asked alone, the same fault is shown and recorded as usual
        return _ALONE


def install_pack(app: FastAPI) -> None:
    @app.get(signin.PACK)
    async def pack(request: Request) -> Response:
        asked = request.query_params.getlist("p")[:MOST]
        small = "gzip" in request.headers.get("accept-encoding", "")

        async def lines() -> AsyncIterator[bytes]:
            """One line for each answer, sent when it is ready: a slow figure does not hold back the page."""
            pack_ = zlib.compressobj(5, zlib.DEFLATED, 31) if small else None

            async def one(n: int, address: str) -> tuple[int, dict[str, Any]]:
                return n, await _read(request, address)

            jobs = [asyncio.create_task(one(n, a)) for n, a in enumerate(asked)]
            try:
                for done in asyncio.as_completed(jobs):
                    n, item = await done
                    line = json.dumps([n, item]).encode() + b"\n"
                    yield pack_.compress(line) + pack_.flush(zlib.Z_SYNC_FLUSH) if pack_ else line
                if pack_:
                    yield pack_.flush()
            finally:
                for job in jobs:
                    job.cancel()

        headers = {"Cache-Control": "no-store", "Vary": "Accept-Encoding", "X-Accel-Buffering": "no"} | ({"Content-Encoding": "gzip"} if small else {})
        return StreamingResponse(lines(), media_type="application/x-ndjson", headers=headers)


# -- compression --------------------------------------------------------------

_TEXT = ("text/", "application/json", "application/javascript", "application/manifest+json", "image/svg+xml")
SMALL, BIG = 600, 8 * 1024 * 1024


class Compress:
    """gzip for an answer of words whose length is known. A stream, a file for download in parts, or a picture passes as it is."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "GET" or "gzip" not in Headers(scope=scope).get("accept-encoding", ""):
            await self.app(scope, receive, send)
            return
        held: Message | None = None
        parts = bytearray()

        async def out(message: Message) -> None:
            nonlocal held
            if message["type"] == "http.response.start":
                got = Headers(raw=list(message.get("headers", [])))
                kind, size = got.get("content-type", ""), int(got.get("content-length") or 0)
                if (message["status"] == 200 and kind.startswith(_TEXT) and not kind.startswith("text/event-stream")
                        and SMALL <= size <= BIG and "content-encoding" not in got and "content-disposition" not in got):
                    held = message
                    return
            elif held is not None and message["type"] == "http.response.body":
                parts.extend(message.get("body", b""))
                if message.get("more_body"):
                    return
                body = await asyncio.to_thread(gzip.compress, bytes(parts), 5, mtime=0)
                headers = MutableHeaders(raw=list(held.get("headers", [])))
                headers["content-encoding"] = "gzip"
                headers["content-length"] = str(len(body))
                headers.add_vary_header("Accept-Encoding")
                del headers["accept-ranges"]
                await send({**held, "headers": headers.raw})
                held = None
                await send({"type": "http.response.body", "body": body})
                return
            elif held is not None:  # a file handed over by path: let it go as it is
                await send(held)
                held = None
            await send(message)

        await self.app(scope, receive, out)
