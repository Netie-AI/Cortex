"""A slow vault makes nobody wait but the vault: one person's page never stops everybody else's."""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest

from CortexOS.crew import config, openvault, vault_state
from tests.test_crew_signin import env, make  # noqa: F401

SLOW_S = 0.8


@pytest.fixture()
def slow_vault(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, float]]:
    """A vault that answers every question, ``wait`` seconds late."""
    how = {"wait": 0.0, "asked": 0}

    class Door(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            how["asked"] += 1
            time.sleep(how["wait"])
            body = b'{"ok": true, "keys": []}'
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            with contextlib.suppress(OSError):
                self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            return

    door = ThreadingHTTPServer(("127.0.0.1", 0), Door)
    door.daemon_threads = True
    threading.Thread(target=door.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{door.server_port}"
    monkeypatch.setenv("CREW_OPENVAULT", "1")
    monkeypatch.setenv("CREW_OPENVAULT_URL", url)
    monkeypatch.setenv("OPENVAULT_URL", url)
    yield how
    door.shutdown()
    door.server_close()


async def _longest_wait_of_the_others(app: Any, visit: Any) -> float:
    """How long the event loop, and with it every other person, stood still while ``visit`` ran."""
    longest, going = 0.0, True

    async def others() -> None:
        nonlocal longest
        while going:
            began = time.perf_counter()
            await asyncio.sleep(0.01)
            longest = max(longest, time.perf_counter() - began)

    watch = asyncio.create_task(others())
    await asyncio.sleep(0.05)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8020") as page:
            await visit(page)
    finally:
        going = False
        await watch
    return longest


def test_a_slow_vault_does_not_stop_everybody(
    env: pytest.MonkeyPatch, tmp_path: Path, slow_vault: dict[str, float], monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    env.setenv("CREW_OPENVAULT", "1")
    env.setenv("CREW_SIGNIN", "0")
    env.setenv("CREW_AUDIENCE", "")
    env.delenv("CREW_MODEL")
    app = make(tmp_path)
    said: list[Any] = []

    async def go() -> float:
        async with app.router.lifespan_context(app):
            slow_vault["wait"] = SLOW_S
            # Every cache is past its time, as after five quiet seconds.
            openvault._VAULT_CACHE = (0.0, ())
            openvault.core.reset()
            monkeypatch.setattr(vault_state, "FRESH_S", 0.0)

            async def visit(page: httpx.AsyncClient) -> None:
                for path in ("/crew/health", "/crew/providers", "/crew/desk"):
                    got = await page.get(path)
                    assert got.status_code == 200, got.text
                    said.append(got.json())
                space = (await page.post("/crew/spaces", json={"title": "One"})).json()["id"]
                sent = await page.post(f"/crew/spaces/{space}/messages", json={"text": "What is due this week?"})
                said.append(sent.json())

            return await _longest_wait_of_the_others(app, visit)

    longest = asyncio.run(go())
    assert longest < SLOW_S / 2, f"everybody waited {longest:.2f} s"
    assert said[0]["openvault"]["ok"] is True  # the page still gets a true answer, asked for it now
    assert "No model provider is configured" in said[-1]["error"]  # and the sender a clear one


def test_a_new_key_is_seen_by_the_very_next_read(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = {"n": 1}

    async def go() -> list[int]:
        async with vault_state.keep(lambda: rows["n"]):
            rows["n"] = 2
            before = vault_state.read(lambda: rows["n"])
            openvault.reset_vault_cache()  # what adding, changing and removing a key does
            return [before, vault_state.read(lambda: rows["n"])]

    assert asyncio.run(go()) == [1, 2]


def test_an_old_answer_is_asked_again_behind_and_a_very_old_one_is_not_used(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = {"n": 1}

    async def go() -> list[int]:
        async with vault_state.keep(lambda: rows["n"]):
            rows["n"] = 2
            monkeypatch.setattr(vault_state, "FRESH_S", 0.0)
            seen = [vault_state.read(lambda: rows["n"])]
            await asyncio.sleep(0.2)
            seen.append(vault_state.read(lambda: rows["n"]))
            rows["n"] = 3
            monkeypatch.setattr(vault_state, "OLDEST_S", 0.0)
            return [*seen, vault_state.read(lambda: rows["n"])]

    assert asyncio.run(go()) == [1, 2, 3]


def test_an_answer_from_before_a_key_change_is_not_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    async def go() -> int:
        async with vault_state.keep(lambda: 1):
            def slowly() -> int:
                vault_state.forget()  # a key is added while this answer is on its way
                return 1

            await asyncio.to_thread(vault_state._ask, slowly)
            return vault_state.read(lambda: 2)

    assert asyncio.run(go()) == 2


def test_another_vault_address_is_another_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    async def go() -> int:
        async with vault_state.keep(lambda: 1):
            monkeypatch.setenv("CREW_OPENVAULT_URL", "http://127.0.0.1:1")
            return vault_state.read(lambda: 2)

    assert asyncio.run(go()) == 2


def test_without_a_running_crew_a_read_asks_every_time() -> None:
    async def go() -> list[int]:
        return [vault_state.read(lambda: 1), vault_state.read(lambda: 2)]

    assert asyncio.run(go()) == [1, 2]
    assert config.resolve_providers()
