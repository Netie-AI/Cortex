"""Which names Crew answers to: a foreign name gets nothing, and every real way in still works."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import hosts
from CortexOS.crew.config import CrewSettings
from CortexOS.crew.server import create_app
from tests.test_crew.conftest import FakeBridge, FakeLLM

#: What the browser, the proxy on the NAS (it passes the typed name on), the health check and other containers send.
REAL = (
    "netie.tailc6ff2e.ts.net:8806", "abc.trycloudflare.com", "abc.trycloudflare.com:443", "192.168.137.65:8806", "100.95.23.108:8806", "127.0.0.1:8021", "127.0.0.1", "localhost:8021", "netie-core:8021",
    "[::1]:8021", "10.0.0.4", "172.17.0.2:8021", "169.254.3.4", "[fd7a:115c:a1e0::1]:8021", "NETIE.tailc6ff2e.TS.NET", "netie.tailc6ff2e.ts.net.", "crew.localhost:8021",
)  # fmt: skip
FOREIGN = (
    "evil.example", "evil.example:8806", "8.8.8.8", "[2606:4700::1111]:80", "ts.net.evil.example", "evilts.net", "ts.net", "127.0.0.1.nip.io", "localhost.evil.example",
    "192.168.137.65.evil.example:8806", "evil.example:80:80", "a@127.0.0.1", "[::1].evil.example", "evil.example.", "trycloudflare.com", "trycloudflare.com.evil.example", "",
)  # fmt: skip


@pytest.fixture()
def http(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    for name in ("CREW_DMS_URL", "CREW_DMS_SPACE", "CREW_HOSTS", "CREW_ROUTINES"):
        monkeypatch.delenv(name, raising=False)
    for name, value in {"CREW_AUDIENCE": "customer", "CREW_SIGNIN": "0", "CREW_OPENVAULT": "0", "CREW_LIVE_PROBES": "0", "CREW_ALLOW_OLLAMA": "0"}.items():
        monkeypatch.setenv(name, value)
    settings = CrewSettings(data_dir=tmp_path, port=0, engine_url="http://127.0.0.1:9", engine_session="t", master_computer_control=False)
    with TestClient(create_app(settings, llm_chat=FakeLLM(), bridge=FakeBridge())) as client:
        yield client


@pytest.mark.parametrize("host", REAL)
def test_every_real_way_in_works(http: Any, host: str) -> None:
    for path in ("/app", "/crew/company/today", "/crew/bots/status"):
        assert http.get(path, headers={"host": host}).status_code == 200, (host, path)


@pytest.mark.parametrize("host", FOREIGN)
def test_a_foreign_name_reads_nothing_and_opens_nothing(http: Any, host: str) -> None:
    http.post("/crew/company/tasks", json={"title": "Ring the supplier", "due_on": "2026-01-01"})
    own = {"host": host, "origin": f"http://{host}", "sec-fetch-site": "same-origin"}
    for verb, path in (("GET", "/crew/company/today"), ("GET", "/app"), ("GET", "/v1/belt"), ("POST", "/crew/care/doors/support"), ("POST", "/crew/schedule/keep")):
        res = http.request(verb, path, headers=own, **({"json": {}} if verb == "POST" else {}))
        assert res.status_code == 421 and "supplier" not in res.text and "code" not in res.json(), (host, path)
    assert not [d for d in http.get("/crew/care").json()["doors"] if d["open"]]


def test_a_name_from_the_settings_is_added_to_the_ones_that_always_work(http: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_HOSTS", "netie.example.com, *.corp.example")
    for host, code in {"netie.example.com": 200, "Netie.Example.com:443": 200, "a.corp.example": 200, "corp.example": 421, "xcorp.example": 421, "example.com": 421, "netie.tailc6ff2e.ts.net": 200}.items():
        assert http.get("/crew/company/today", headers={"host": host}).status_code == code, host


def test_two_names_at_once_are_refused_and_no_name_is_an_old_health_check() -> None:
    import asyncio

    said: list[int] = []

    async def app(_scope: Any, _receive: Any, _send: Any) -> None:
        said.append(200)

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            said.append(message["status"])

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    def ask(*names: bytes) -> int:
        asyncio.run(hosts.Hosts(app)({"type": "http", "method": "GET", "path": "/", "headers": [(b"host", n) for n in names]}, receive, send))
        return said.pop()

    with pytest.MonkeyPatch.context() as m:
        m.setenv("CREW_AUDIENCE", "customer")
        assert (ask(b"127.0.0.1", b"evil.example"), ask(), ask(b"127.0.0.1")) == (421, 200, 200)
        m.setenv("CREW_AUDIENCE", "")
        assert ask(b"evil.example") == 200, "the operator's own desk is not changed by this"
