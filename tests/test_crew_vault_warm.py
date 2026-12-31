"""A slow vault makes nobody wait but the vault: one person's page never stops everybody else's."""

from __future__ import annotations

import asyncio
import os
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest

from CortexOS.crew import openvault, vault_warm
from CortexOS.crew.config import resolve_providers
from CortexOS.integrations import freeroute as core
from CortexOS.integrations import openvault_client
from tests.test_crew_signin import env, make  # noqa: F401


@pytest.fixture()
def vault(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[str, int]]]:
    """A vault that answers. Gives each question it got, and the thread that waited for the answer."""
    asked: list[tuple[str, int]] = []

    class Door(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = b'{"ok": true, "keys": []}'
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            return

    # Both ways Crew asks the vault: httpx, and the client of the engine.
    by_httpx, by_engine = httpx.HTTPTransport.handle_request, openvault_client.request_json

    def noted_httpx(self: Any, request: httpx.Request) -> httpx.Response:
        asked.append((request.url.path, threading.get_ident()))
        return by_httpx(self, request)

    def noted_engine(method: str, path: str, **how: Any) -> Any:
        asked.append((path, threading.get_ident()))
        return by_engine(method, path, **how)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", noted_httpx)
    monkeypatch.setattr(openvault_client, "request_json", noted_engine)
    door = ThreadingHTTPServer(("127.0.0.1", 0), Door)
    door.daemon_threads = True
    threading.Thread(target=door.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{door.server_port}"
    monkeypatch.setenv("CORTEX_FREEROUTE", "1")  # the other tests have it off
    monkeypatch.setenv("CREW_OPENVAULT_URL", url)
    monkeypatch.setenv("OPENVAULT_URL", url)
    yield asked
    door.shutdown()
    door.server_close()


async def _page(app: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8020")


def test_no_page_and_no_message_makes_the_event_loop_wait_for_the_vault(
    env: pytest.MonkeyPatch, tmp_path: Path, vault: list[tuple[str, int]]  # noqa: F811
) -> None:
    """Who asked is checked, not how long it took: a busy test machine stands still by itself now and then."""
    env.setenv("CREW_OPENVAULT", "1")
    env.setenv("CREW_SIGNIN", "0")
    env.setenv("CREW_AUDIENCE", "")
    for name in [n for n in os.environ if n.endswith("_API_KEY") or n in {"CREW_MODEL", "CREW_PROVIDER", "CREW_OPENAI_BASE_URL"}]:
        env.delenv(name)  # an earlier test in the same process may have left a provider
    app = make(tmp_path)
    said: list[Any] = []

    async def go() -> int:
        async with app.router.lifespan_context(app), await _page(app) as page:
            core.reset()
            openvault.reset_vault_cache()  # as after five seconds in which nobody asked
            vault.clear()
            for path in ("/crew/health", "/crew/providers", "/crew/desk", "/crew/connectors", "/crew/assign", "/crew/freeroute"):
                got = await page.get(path)
                assert got.status_code == 200, got.text
                said.append(got.json())
            space = (await page.post("/crew/spaces", json={"title": "One"})).json()["id"]
            said.append((await page.post(f"/crew/spaces/{space}/messages", json={"text": "What is due this week?"})).json())
            return threading.get_ident()

    loop = asyncio.run(go())
    assert {"/api/freeroute/status", "/api/keys", "/api/healthz"} <= {path for path, _ in vault}, "the control: it was asked"
    assert [path for path, thread in vault if thread == loop] == []
    assert said[0]["openvault"]["ok"] is True  # the page still gets a true answer, asked for it now
    assert "No model provider is configured" in said[-1]["error"]  # and the sender a clear one


async def _nothing(scope: Any, receive: Any, send: Any) -> None:
    resolve_providers()


def _http(path: str) -> dict[str, Any]:
    return {"type": "http", "path": path}


def test_the_answers_are_renewed_before_they_run_out(monkeypatch: pytest.MonkeyPatch, vault: list[tuple[str, int]]) -> None:
    """Reads go on for longer than an answer is kept, and none of them has to ask."""
    monkeypatch.setenv("CREW_OPENVAULT", "1")
    monkeypatch.setenv("CREW_ALLOW_OLLAMA", "0")
    monkeypatch.setattr(vault_warm, "EVERY_S", 0.1)
    monkeypatch.setattr(core, "ARMING_TTL_S", 1.0)
    monkeypatch.setitem(openvault.list_vault_keys.__kwdefaults__, "ttl", 1.0)
    core.reset()
    openvault.reset_vault_cache()

    async def go() -> int:
        warm = vault_warm.Warm(_nothing)  # type: ignore[arg-type]
        for _ in range(25):
            await warm(_http("/crew/jobs"), None, None)  # type: ignore[arg-type]
            await asyncio.sleep(0.1)
        return threading.get_ident()

    loop = asyncio.run(go())
    assert len(vault) > 10
    assert [path for path, thread in vault if thread == loop] == []


def test_the_slowest_vault_is_still_renewed_in_time() -> None:
    """Two questions of 1.5 s in one round, and a round begun every EVERY_S."""
    assert 2 * 1.5 + vault_warm.EVERY_S < core.ARMING_TTL_S
    assert 1.5 + vault_warm.EVERY_S < openvault.list_vault_keys.__kwdefaults__["ttl"]


@pytest.mark.parametrize(("path", "on"), [("/healthz", "1"), ("/app.js", "1"), ("/crew/jobs", "0")])
def test_nothing_is_asked_when_there_is_no_need(
    monkeypatch: pytest.MonkeyPatch, vault: list[tuple[str, int]], path: str, on: str
) -> None:
    monkeypatch.setenv("CREW_OPENVAULT", on)

    async def done(scope: Any, receive: Any, send: Any) -> None:
        return

    async def go() -> None:
        await vault_warm.Warm(done)(_http(path), None, None)  # type: ignore[arg-type]
        await asyncio.sleep(0.05)

    asyncio.run(go())
    assert vault == []


def test_the_rounds_stop_when_nobody_uses_crew_and_start_again(
    monkeypatch: pytest.MonkeyPatch, vault: list[tuple[str, int]]
) -> None:
    monkeypatch.setenv("CREW_OPENVAULT", "1")
    monkeypatch.setattr(vault_warm, "EVERY_S", 0.02)
    monkeypatch.setattr(vault_warm, "QUIET_S", 0.1)

    async def done(scope: Any, receive: Any, send: Any) -> None:
        return

    async def go() -> None:
        warm = vault_warm.Warm(done)
        for _ in range(2):
            vault.clear()
            await warm(_http("/crew/jobs"), None, None)  # type: ignore[arg-type]
            assert vault, "the first request waited for a first answer"
            assert warm._rounds is not None
            await asyncio.wait_for(warm._rounds, 10)

    asyncio.run(go())


def test_a_vault_that_breaks_does_not_break_the_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_OPENVAULT", "1")
    seen: list[str] = []

    def breaks() -> None:
        raise OSError("gone")

    async def done(scope: Any, receive: Any, send: Any) -> None:
        seen.append(scope["path"])

    monkeypatch.setattr(vault_warm, "_ask_armed", breaks)
    monkeypatch.setattr(vault_warm, "_ask_rows", breaks)
    asyncio.run(vault_warm.Warm(done)(_http("/crew/jobs"), None, None))  # type: ignore[arg-type]
    assert seen == ["/crew/jobs"]
