"""Reverse proxy at /apps/{id}/ — auth, path rewrite, localhost-only upstream."""

from __future__ import annotations

import json
import socket
import threading
import time

import pytest
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket

from CortexOS.execution import app_package, app_proxy, app_store
from CortexOS.execution.app_package import PORT_RANGE
from tests.api_key_isolation import TEST_STEWARD_KEY, TEST_VIEWER_KEY

GIVEN_NAME = "Hello World"


def _free_app_port() -> int:
    for port in range(PORT_RANGE[0], PORT_RANGE[1] + 1):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise RuntimeError("no free port in the app range")


def _seed_running(*, app_id: str, name: str, port: int) -> None:
    now = time.time()
    with app_store._lock, app_store._conn() as conn:
        conn.execute(
            """
            INSERT INTO apps (
              id, name, stack, status, port, dir, manifest, findings, reasons,
              unsafe_members, created_at, updated_at, approved_at, run_status
            ) VALUES (?, ?, 'python', 'approved', ?, '.', '{}', '[]', '[]', '[]', ?, ?, ?, 'running')
            """,
            (app_id, name, port, now, now, now),
        )


def _zip_static() -> bytes:
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("index.html", "<!doctype html><h1>proxy-hello</h1>")
    return buffer.getvalue()


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("PACK", "dms")
    monkeypatch.delenv("DMS_AUTH_DISABLED", raising=False)
    monkeypatch.setattr(app_store, "DB_PATH", tmp_path / "apps.db")
    monkeypatch.setattr(app_store, "APPS_ROOT", tmp_path / "apps")
    app_store.init()


def _upstream_app(port: int) -> Starlette:
    async def echo(request):
        body = await request.body()
        if request.url.path == "/go":
            return RedirectResponse(
                url=f"http://127.0.0.1:{port}/landed", status_code=302
            )
        return JSONResponse(
            {
                "path": request.url.path,
                "query": request.url.query,
                "method": request.method,
                "host": request.headers.get("host") or "",
                "x_api_key": request.headers.get("x-api-key") or "",
                "authorization": request.headers.get("authorization") or "",
                "cookie": request.headers.get("cookie") or "",
                "body": body.decode("utf-8", errors="replace"),
            }
        )

    async def ws_echo(websocket: WebSocket) -> None:
        await websocket.accept()
        try:
            while True:
                message = await websocket.receive_text()
                await websocket.send_text(message)
        except Exception:
            return

    return Starlette(
        routes=[
            WebSocketRoute("/ws", ws_echo),
            Route("/go", echo, methods=["GET"]),
            Route("/", echo, methods=["GET", "POST", "PUT", "PATCH", "DELETE"]),
            Route("/{path:path}", echo, methods=["GET", "POST", "PUT", "PATCH", "DELETE"]),
        ]
    )


@pytest.fixture
def upstream():
    import uvicorn

    port = _free_app_port()
    config = uvicorn.Config(
        _upstream_app(port), host="127.0.0.1", port=port, log_level="warning"
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.2)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                break
        time.sleep(0.05)
    else:
        server.should_exit = True
        pytest.fail("upstream did not bind")
    try:
        yield port
    finally:
        server.should_exit = True
        thread.join(timeout=5)


@pytest.fixture
def client():
    from CortexOS.api.app import create_app

    return TestClient(create_app())


def _hdr() -> dict[str, str]:
    return {"X-API-Key": TEST_VIEWER_KEY}


def test_list_keeps_the_name_given_at_import():
    imported = app_store.import_zip_bytes(_zip_static(), name=GIVEN_NAME)
    assert imported["ok"] is True
    app = imported["app"]
    assert app["name"] == GIVEN_NAME
    assert app["id"] != GIVEN_NAME
    assert app["manifest"]["name"] == GIVEN_NAME
    listed = next(a for a in app_store.list_apps() if a["id"] == app["id"])
    assert listed["name"] == GIVEN_NAME
    assert listed["url"] == f"/apps/{app['id']}/"


def test_api_list_shows_the_given_name(client):
    import base64

    payload = base64.b64encode(_zip_static()).decode()
    imported = client.post(
        "/api/apps/import",
        json={"zip_base64": payload, "name": GIVEN_NAME},
        headers={"X-API-Key": TEST_STEWARD_KEY},
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["app"]["name"] == GIVEN_NAME
    names = [a["name"] for a in client.get("/api/apps", headers=_hdr()).json()["apps"]]
    assert GIVEN_NAME in names


def test_proxy_is_401_without_a_key(client, upstream):
    app_id = "app-proxy01"
    _seed_running(app_id=app_id, name=GIVEN_NAME, port=upstream)
    res = client.get(f"/apps/{app_id}/")
    assert res.status_code == 401
    assert res.json() == {"detail": "Valid API key required (X-API-Key or Bearer)"}


def test_proxy_is_200_with_a_valid_key(client, upstream):
    app_id = "app-proxy02"
    _seed_running(app_id=app_id, name=GIVEN_NAME, port=upstream)
    res = client.get(f"/apps/{app_id}/", headers=_hdr())
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["path"] == "/"
    assert body["method"] == "GET"
    assert body["host"].startswith("127.0.0.1:")
    assert body["x_api_key"] == ""
    assert body["authorization"] == ""
    assert body["cookie"] == ""


def test_proxy_rewrites_the_path_and_query(client, upstream):
    app_id = "app-proxy03"
    _seed_running(app_id=app_id, name=GIVEN_NAME, port=upstream)
    res = client.get(f"/apps/{app_id}/nested/page?q=1", headers=_hdr())
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["path"] == "/nested/page"
    assert body["query"] == "q=1"


def test_proxy_forwards_post_body(client, upstream):
    app_id = "app-proxy04"
    _seed_running(app_id=app_id, name=GIVEN_NAME, port=upstream)
    res = client.post(f"/apps/{app_id}/submit", json={"n": 7}, headers=_hdr())
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["method"] == "POST"
    assert body["path"] == "/submit"
    assert json.loads(body["body"]) == {"n": 7}


def test_proxy_rewrites_location_to_the_app_prefix(client, upstream):
    app_id = "app-proxy05"
    _seed_running(app_id=app_id, name=GIVEN_NAME, port=upstream)
    res = client.get(f"/apps/{app_id}/go", headers=_hdr(), follow_redirects=False)
    assert res.status_code == 302
    assert res.headers["location"] == f"/apps/{app_id}/landed"


def test_proxy_websocket_echo(client, upstream):
    app_id = "app-proxy06"
    _seed_running(app_id=app_id, name=GIVEN_NAME, port=upstream)
    with client.websocket_connect(f"/apps/{app_id}/ws", headers=_hdr()) as ws:
        ws.send_text("ping")
        assert ws.receive_text() == "ping"


def test_proxy_websocket_is_401_without_a_key(client, upstream):
    app_id = "app-proxy07"
    _seed_running(app_id=app_id, name=GIVEN_NAME, port=upstream)
    with pytest.raises(Exception) as caught:
        with client.websocket_connect(f"/apps/{app_id}/ws"):
            pass
    exc = caught.value
    text = f"{type(exc).__name__}:{exc!s}:{getattr(exc, 'status_code', '')}:{getattr(exc, 'response', None)}"
    assert "401" in text or "403" in text or "denied" in text.lower(), text


def test_not_running_is_404_with_a_key(client):
    imported = app_store.import_zip_bytes(_zip_static(), name=GIVEN_NAME)
    app_id = imported["app"]["id"]
    res = client.get(f"/apps/{app_id}/", headers=_hdr())
    assert res.status_code == 404


def test_upstream_url_never_leaves_loopback():
    port = PORT_RANGE[0]
    url = app_proxy.upstream_url(port, "http://evil.example/x", scheme="http")
    assert urlparse_host(url) == "127.0.0.1"
    assert f":{port}/" in url or url.endswith(f":{port}")
    url = app_proxy.upstream_url(port, "../secret", scheme="http")
    assert url == f"http://127.0.0.1:{port}/secret"
    with pytest.raises(ValueError):
        app_proxy.upstream_url(80, "/", scheme="http")
    with pytest.raises(ValueError):
        app_proxy.upstream_url(8765, "/", scheme="http")


def urlparse_host(url: str) -> str | None:
    from urllib.parse import urlparse

    return urlparse(url).hostname


def test_port_outside_app_range_is_not_proxied(client):
    app_id = "app-proxy08"
    now = time.time()
    with app_store._lock, app_store._conn() as conn:
        conn.execute(
            """
            INSERT INTO apps (
              id, name, stack, status, port, dir, manifest, findings, reasons,
              unsafe_members, created_at, updated_at, approved_at, run_status
            ) VALUES (?, ?, 'python', 'approved', 80, '.', '{}', '[]', '[]', '[]', ?, ?, ?, 'running')
            """,
            (app_id, GIVEN_NAME, now, now, now),
        )
    res = client.get(f"/apps/{app_id}/", headers=_hdr())
    assert res.status_code == 404
    assert app_proxy.resolve_running_port(app_id) is None


def test_static_manifest_binds_loopback():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "index.html").write_text("<h1>x</h1>", encoding="utf-8")
        manifest = app_package.generate_manifest(root, name=GIVEN_NAME)
    assert manifest["name"] == GIVEN_NAME
    assert manifest["commands"]["start"] == [
        "python",
        "-m",
        "http.server",
        "--bind",
        "127.0.0.1",
        "{port}",
    ]


def test_running_static_app_is_reachable_through_the_proxy(client):
    imported = app_store.import_zip_bytes(_zip_static(), name=GIVEN_NAME)
    app_id = imported["app"]["id"]
    assert app_store.approve(app_id)["ok"] is True
    started = app_store.start_app(app_id)
    assert started["ok"] is True, started
    assert started["url"] == f"/apps/{app_id}/"
    try:
        res = client.get(f"/apps/{app_id}/", headers=_hdr())
        assert res.status_code == 200, res.text
        assert "proxy-hello" in res.text
        listed = next(a for a in client.get("/api/apps", headers=_hdr()).json()["apps"] if a["id"] == app_id)
        assert listed["name"] == GIVEN_NAME
    finally:
        app_store.stop_app(app_id)
