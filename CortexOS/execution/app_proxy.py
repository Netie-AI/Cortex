"""Reverse proxy: a running app is reachable at ``/apps/{id}/`` on localhost only.

The app itself still binds ``127.0.0.1``. This module never takes a Host header
or a caller-supplied URL as the upstream: the target is always
``127.0.0.1:<assigned port>`` in the 88xx app range. API keys are stripped
before the untrusted app sees the request.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, NoReturn
from urllib.parse import urlparse

import httpx
from fastapi import HTTPException
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse
from starlette.types import Receive, Scope, Send
from starlette.websockets import WebSocket

from CortexOS.execution import app_package, app_store, humanize
from CortexOS.security.auth_port import UNAUTHENTICATED_DETAIL, require_role

_APP_PATH = re.compile(r"^/apps/([^/]+)(?:/(.*))?$")

_HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "host",
    }
)
_SECRET_HEADERS = frozenset({"authorization", "x-api-key", "cookie"})
_RESP_DROP = _HOP_BY_HOP | {"host"}

LOOPBACK_HOST = "127.0.0.1"


def parse_app_path(path: str) -> tuple[str, str] | None:
    """Return ``(app_id, rest)`` for ``/apps/{id}/...``; ``None`` for any other path."""
    match = _APP_PATH.match(path or "")
    if match is None:
        return None
    return match.group(1), match.group(2) or ""


def rest_path(rest: str) -> str:
    """Normalize the suffix after ``/apps/{id}`` into a path on the app.

    Never lets the suffix choose a host or a parent of ``/``.
    """
    parts: list[str] = []
    for part in (rest or "").replace("\\", "/").split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        if ":" in part or part.startswith("\\\\"):
            continue
        parts.append(part)
    return "/" + "/".join(parts)


def _assert_app_port(port: int) -> None:
    lo, hi = app_package.PORT_RANGE
    if not isinstance(port, int) or not (lo <= port <= hi):
        raise ValueError("port_out_of_range")


def upstream_url(port: int, rest: str, *, scheme: str, query: str = "") -> str:
    """Build a loopback-only upstream URL. Raises if the result would leave 127.0.0.1."""
    _assert_app_port(port)
    path = rest_path(rest)
    url = f"{scheme}://{LOOPBACK_HOST}:{port}{path}"
    if query:
        url = f"{url}?{query}"
    parsed = urlparse(url)
    if (
        parsed.hostname != LOOPBACK_HOST
        or parsed.scheme != scheme
        or parsed.port != port
    ):
        raise ValueError("upstream_not_loopback")
    return url


def resolve_running_port(app_id: str) -> int | None:
    if not app_id or "/" in app_id or "\\" in app_id or ":" in app_id:
        return None
    record = app_store.get_app(app_id)
    if record is None:
        return None
    if record.get("status") != app_store.STATUS_APPROVED:
        return None
    if record.get("run_status") != "running":
        return None
    raw_port = record.get("port")
    if raw_port is None:
        return None
    try:
        port = int(raw_port)
    except (TypeError, ValueError):
        return None
    lo, hi = app_package.PORT_RANGE
    if not (lo <= port <= hi):
        return None
    return port


def _outgoing_headers(headers: Any, port: int) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for key, value in headers.items():
        low = key.lower()
        if low in _HOP_BY_HOP or low in _SECRET_HEADERS:
            continue
        out.append((key, value))
    out.append(("Host", f"{LOOPBACK_HOST}:{port}"))
    return out


def _rewrite_location(value: str, app_id: str, port: int) -> str:
    prefix = f"/apps/{app_id}"
    parsed = urlparse(value)
    if parsed.scheme and parsed.hostname in {LOOPBACK_HOST, "localhost"} and parsed.port == port:
        path = parsed.path or "/"
        rewritten = prefix + path
        if parsed.query:
            rewritten = f"{rewritten}?{parsed.query}"
        return rewritten
    if value.startswith("/") and not value.startswith(prefix):
        return prefix + value
    return value


def _incoming_headers(headers: Any, app_id: str, port: int) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in headers.items():
        low = key.lower()
        if low in _RESP_DROP:
            continue
        if low == "location":
            out[key] = _rewrite_location(value, app_id, port)
        else:
            out[key] = value
    return out


def _fail(status: int, code: str) -> NoReturn:
    raise HTTPException(status_code=status, detail=humanize.explain(code))


async def proxy_http(request: Request, app_id: str, rest: str = "") -> Response:
    port = resolve_running_port(app_id)
    if port is None:
        _fail(404, "app_not_running" if app_store.get_app(app_id) else "unknown_app")

    try:
        url = upstream_url(port, rest, scheme="http", query=request.url.query or "")
    except ValueError:
        _fail(404, "app_not_running")

    body = await request.body()
    client = httpx.AsyncClient(
        timeout=httpx.Timeout(30.0, connect=5.0),
        trust_env=False,
        follow_redirects=False,
    )
    try:
        upstream_req = client.build_request(
            request.method,
            url,
            headers=_outgoing_headers(request.headers, port),
            content=body or None,
        )
        resp = await client.send(upstream_req, stream=True)
    except httpx.RequestError:
        await client.aclose()
        _fail(502, "app_unreachable")

    async def _close() -> None:
        await resp.aclose()
        await client.aclose()

    return StreamingResponse(
        resp.aiter_raw(),
        status_code=resp.status_code,
        headers=_incoming_headers(resp.headers, app_id, port),
        background=BackgroundTask(_close),
    )


async def _ws_http_error(send: Send, status: int, detail: Any) -> None:
    body = json.dumps({"detail": detail}).encode("utf-8")
    await send(
        {
            "type": "websocket.http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json")],
        }
    )
    await send({"type": "websocket.http.response.body", "body": body})


def _http_request_from_websocket(scope: Scope, receive: Receive) -> Request:
    """Authorizer expects an HTTP Request; copy headers off the websocket scope."""
    http_scope = dict(scope)
    http_scope["type"] = "http"
    http_scope["method"] = "GET"
    http_scope.setdefault("scheme", "ws" if scope.get("scheme") == "ws" else "http")
    http_scope.setdefault("http_version", "1.1")
    return Request(http_scope, receive)


async def _authorize_viewer(scope: Scope, receive: Receive) -> HTTPException | None:
    request = _http_request_from_websocket(scope, receive)
    try:
        await require_role("viewer")(request)
    except HTTPException as exc:
        return exc
    return None


async def _bridge(client_ws: WebSocket, upstream: Any) -> None:
    async def from_client() -> None:
        try:
            while True:
                message = await client_ws.receive()
                if message["type"] == "websocket.disconnect":
                    await upstream.close()
                    return
                if message.get("text") is not None:
                    await upstream.send(message["text"])
                elif message.get("bytes") is not None:
                    await upstream.send(message["bytes"])
        except Exception:
            try:
                await upstream.close()
            except Exception:
                pass

    async def from_upstream() -> None:
        try:
            async for payload in upstream:
                if isinstance(payload, (bytes, bytearray)):
                    await client_ws.send_bytes(bytes(payload))
                else:
                    await client_ws.send_text(str(payload))
        except Exception:
            try:
                await client_ws.close()
            except Exception:
                pass

    await asyncio.gather(from_client(), from_upstream(), return_exceptions=True)


async def proxy_websocket(scope: Scope, receive: Receive, send: Send) -> None:
    parsed = parse_app_path(scope.get("path") or "")
    if parsed is None:
        await _ws_http_error(send, 404, humanize.explain("unknown_app"))
        return

    app_id, rest = parsed
    refused = await _authorize_viewer(scope, receive)
    if refused is not None:
        detail = refused.detail if refused.status_code != 401 else UNAUTHENTICATED_DETAIL
        await _ws_http_error(send, refused.status_code, detail)
        return

    port = resolve_running_port(app_id)
    if port is None:
        code = "app_not_running" if app_store.get_app(app_id) else "unknown_app"
        await _ws_http_error(send, 404, humanize.explain(code))
        return

    query = (scope.get("query_string") or b"").decode("utf-8", errors="replace")
    try:
        url = upstream_url(port, rest, scheme="ws", query=query)
    except ValueError:
        await _ws_http_error(send, 404, humanize.explain("app_not_running"))
        return

    try:
        import websockets
    except ImportError:
        await _ws_http_error(send, 501, humanize.explain("adapter_unavailable"))
        return

    client_ws = WebSocket(scope, receive, send)
    await client_ws.accept()
    try:
        async with websockets.connect(url) as upstream:
            await _bridge(client_ws, upstream)
    except Exception:
        try:
            await client_ws.close(code=1011)
        except Exception:
            pass


class AppProxyWebSocketMiddleware:
    """Intercept websocket upgrades to ``/apps/{id}/...``; HTTP passes through."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket" and parse_app_path(scope.get("path") or ""):
            await proxy_websocket(scope, receive, send)
            return
        await self.app(scope, receive, send)
