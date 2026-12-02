"""INSIGHTS-CANCEL-01 (F137): a caller that hangs up stops the ladder.

DMS gives up on ``POST /v1/insights`` at its deadline. Before this fix Cortex
went on climbing the CoT ladder (think, then up to HORIZON generate calls with
a think between each) and spent OpenVault calls on an answer nobody would
read. Overlapping asks burned the provider's daily quota (F136).

The fake OpenVault is the FreeRoute ``complete`` seam: it records every model
call. The disconnect tests drive the full app (``create_app()``, including the
dms pack's ``BaseHTTPMiddleware`` rate limiter) as a raw ASGI call, so the
client's ``http.disconnect`` arrives exactly as uvicorn delivers it. No network.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew.cot_climb import HORIZON
from CortexOS.crew.insights import CLIENT_GONE
from CortexOS.insights import schema_context as schema_mod
from packs.dms.security.rate_limit import reset_limiter

INTENT = "count qty on the supplied ledger"
SCHEMA = "\n".join(
    [
        "SCHEMA",
        "- alpha_ledger",
        "- qty integer",
    ]
)
# Retryable on the schema_context path (brute_force_scan): the ladder climbs
# the whole horizon on it. This is the expensive case F137 is about.
SQL_SCAN = "SELECT qty FROM alpha_ledger"
SQL_OK = "SELECT qty FROM alpha_ledger WHERE qty > 1"
HEADERS = {
    "Authorization": "Bearer ov_insights_cancel_test",
    "X-API-Key": "dms-demo-admin-key",
}
PAYLOAD = {"intent": INTENT, "ask": False, "generate": True, "schema_context": SCHEMA}
# Seconds a fake model call stays in flight. The client hangs up during it.
IN_FLIGHT_S = 0.05
# Every call the full ladder makes when no step validates (measured on base).
FULL_LADDER = ["think"] + ["generative_ask", "think"] * (HORIZON - 1) + ["generative_ask"]


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, tmp_path) -> Any:
    monkeypatch.setenv("PACK", "dms")
    monkeypatch.delenv("DMS_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("DMS_OPS_DB", str(tmp_path / "ops.db"))
    monkeypatch.setenv("CORTEX_FREEROUTE_SCOREBOARD", str(tmp_path / "routes.db"))
    monkeypatch.delenv("DMS_L2_ENABLED", raising=False)
    monkeypatch.delenv(schema_mod.ROW_CAP_ENV, raising=False)
    reset_limiter(per_minute=600)
    from CortexOS.api.app import create_app

    return create_app()


class FakeOpenVault:
    """Records every model call. Optionally hangs the client up during call N."""

    def __init__(self, sql: str, *, hang_up_on: int | None = None) -> None:
        self.sql = sql
        self.hang_up_on = hang_up_on
        self.calls: list[str] = []
        self.calls_after_hang_up: list[str] = []
        self.hung_up: asyncio.Event | None = None

    async def complete(self, messages=None, *, purpose="", prompt="", **kwargs):  # noqa: ANN001
        del messages, prompt, kwargs
        if self.hung_up is not None and self.hung_up.is_set():
            self.calls_after_hang_up.append(purpose)
        self.calls.append(purpose)
        if self.hang_up_on is not None and len(self.calls) == self.hang_up_on:
            assert self.hung_up is not None
            self.hung_up.set()
        # The call is in flight; the client may hang up meanwhile.
        await asyncio.sleep(IN_FLIGHT_S)
        if purpose == "think":
            return {"ok": True, "text": "use the supplied schema", "prompt_tokens": 2,
                    "completion_tokens": 1, "total_tokens": 3}
        return {"ok": True, "text": self.sql, "prompt_tokens": 5,
                "completion_tokens": 4, "total_tokens": 9}


def _bind(monkeypatch: pytest.MonkeyPatch, fake: FakeOpenVault) -> None:
    from CortexOS.crew import freeroute as fr

    armed = {"ok": True, "armed": True, "vault_live": True, "local_keys": False,
             "cloud_keys": False, "detail": "test-armed", "live_5000_ci": False}
    monkeypatch.setattr(fr, "arming", lambda: armed)
    monkeypatch.setattr(fr, "complete", fake.complete)


def _asgi_post(app: Any, fake: FakeOpenVault) -> tuple[int, dict[str, Any]]:
    """POST /v1/insights as raw ASGI. The client hangs up when the fake says so.

    ``receive`` hands over the body, then blocks until the client hangs up and
    answers ``http.disconnect``, as uvicorn does. With ``hang_up_on=None`` the
    client never hangs up. Returns the status and body Cortex sent.
    """
    body = json.dumps(PAYLOAD).encode("utf-8")
    sent: list[dict[str, Any]] = []

    async def run() -> None:
        fake.hung_up = asyncio.Event()
        body_sent = False
        response_done = asyncio.Event()

        async def receive() -> dict[str, Any]:
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            assert fake.hung_up is not None
            waiters = {
                asyncio.ensure_future(fake.hung_up.wait()),
                asyncio.ensure_future(response_done.wait()),
            }
            try:
                await asyncio.wait(waiters, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for waiter in waiters:
                    waiter.cancel()
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            sent.append(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                response_done.set()

        headers = [(b"content-type", b"application/json"),
                   (b"content-length", str(len(body)).encode())]
        headers += [(k.lower().encode(), v.encode()) for k, v in HEADERS.items()]
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/v1/insights",
            "raw_path": b"/v1/insights",
            "root_path": "",
            "query_string": b"",
            "headers": headers,
            "client": ("127.0.0.1", 50000),
            "server": ("127.0.0.1", 8000),
        }
        await app(scope, receive, send)

    asyncio.run(run())
    start = next(m for m in sent if m["type"] == "http.response.start")
    chunks = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return int(start["status"]), json.loads(chunks)


def _testclient_post(app: Any) -> tuple[int, dict[str, Any]]:
    client = TestClient(app, headers={"X-API-Key": "dms-demo-admin-key"})
    response = client.post("/v1/insights", json=PAYLOAD, headers=HEADERS)
    return response.status_code, response.json()


# --- connected: the ladder behaves exactly as before ------------------------


@pytest.mark.parametrize("transport", ["testclient", "asgi_never_hangs_up"])
def test_connected_full_ladder_unchanged(
    app: Any, monkeypatch: pytest.MonkeyPatch, transport: str
) -> None:
    """A caller that stays connected gets every ladder step and the same refusal."""
    fake = FakeOpenVault(SQL_SCAN)
    _bind(monkeypatch, fake)
    if transport == "testclient":
        status, body = _testclient_post(app)
    else:
        status, body = _asgi_post(app, fake)
    assert status == 200, body
    assert fake.calls == FULL_LADDER
    assert body["model_called"] is True
    assert body["values"] == []
    assert CLIENT_GONE not in json.dumps(body)
    assert body["generative"]["refuse_reason"] == "brute_force_scan"
    assert body["generative"]["climb"]["final"] == "SCHEMA_REFUSE"
    assert "brute_force_scan" in body["answer"]


@pytest.mark.parametrize("transport", ["testclient", "asgi_never_hangs_up"])
def test_connected_valid_sql_unchanged(
    app: Any, monkeypatch: pytest.MonkeyPatch, transport: str
) -> None:
    """A caller that stays connected still gets the validated SQL on the first step."""
    fake = FakeOpenVault(SQL_OK)
    _bind(monkeypatch, fake)
    if transport == "testclient":
        status, body = _testclient_post(app)
    else:
        status, body = _asgi_post(app, fake)
    assert status == 200, body
    assert fake.calls == ["think", "generative_ask"]
    assert body["ok"] is True
    assert body["status"] == "ABSTAIN"
    assert body["values"] == []
    # The schema_context path stamps its row cap on the validated SQL.
    assert body["sql_used"].startswith(SQL_OK)
    assert body["answer"].startswith("Validated SQL via FreeRoute")
    assert CLIENT_GONE not in json.dumps(body)


# --- disconnected: no model call after the client hangs up ------------------


@pytest.mark.parametrize("hang_up_on", list(range(1, len(FULL_LADDER))))
def test_hang_up_stops_before_next_model_call(
    app: Any, monkeypatch: pytest.MonkeyPatch, hang_up_on: int
) -> None:
    """The client hangs up during call N. Call N finishes; no call N+1 is sent."""
    fake = FakeOpenVault(SQL_SCAN, hang_up_on=hang_up_on)
    _bind(monkeypatch, fake)
    status, body = _asgi_post(app, fake)
    assert fake.calls_after_hang_up == []
    assert fake.calls == FULL_LADDER[:hang_up_on]
    # Nobody reads it, but the body Cortex sends is still the named refusal
    # shape: no number, no SQL served, the reason names the hang-up.
    assert status == 200, body
    assert body["values"] == []
    assert body["model_called"] is True
    assert body["generative"]["refuse_reason"] == CLIENT_GONE
    assert CLIENT_GONE in body["answer"]


def test_hang_up_adds_no_wire_field(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The hang-up envelope has exactly the keys of a refused model call."""
    from CortexOS.crew import freeroute as fr

    gone = FakeOpenVault(SQL_SCAN, hang_up_on=1)
    _bind(monkeypatch, gone)
    _status, hung_up = _asgi_post(app, gone)

    async def refused(messages=None, *, purpose="", prompt="", **kwargs):  # noqa: ANN001
        del messages, prompt, kwargs
        if purpose == "think":
            return {"ok": True, "text": "use the supplied schema", "prompt_tokens": 2,
                    "completion_tokens": 1, "total_tokens": 3}
        return {"ok": False, "refused": "provider refused"}

    monkeypatch.setattr(fr, "complete", refused)
    _status, refusal = _testclient_post(app)
    assert set(hung_up) == set(refusal)
    assert set(hung_up["generative"]) == set(refusal["generative"])
    assert set(hung_up["api"]) == set(refusal["api"])


def test_cancelled_before_first_call_sends_none() -> None:
    """run_insights: a caller already gone gets no model call at all."""
    from CortexOS.crew import freeroute as fr
    from CortexOS.crew import insights as insights_mod

    calls: list[str] = []

    async def complete(messages=None, *, purpose="", prompt="", **kwargs):  # noqa: ANN001
        del messages, prompt, kwargs
        calls.append(purpose)
        return {"ok": True, "text": SQL_OK}

    class Bridge:
        async def ask(self, question: str) -> dict[str, Any]:
            raise AssertionError("no engine trial on the schema_context path")

    armed = {"ok": True, "armed": True, "vault_live": True, "detail": "test-armed"}
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(fr, "arming", lambda: armed)
        out = asyncio.run(
            insights_mod.run_insights(
                INTENT,
                bridge=Bridge(),  # type: ignore[arg-type]
                ask=False,
                generate=True,
                complete=complete,
                bearer="ov_insights_cancel_test",
                schema_context=SCHEMA,
                cancelled=lambda: True,
            )
        )
    assert calls == []
    assert out["model_called"] is False
    assert out["values"] == []
    assert out["generative"]["refuse_reason"] == CLIENT_GONE
