"""ROUTER-ADAPTERS-FREEROUTE-01 (Cortex#357): no routed completion reaches a provider directly.

Founder rule 2026-12-02: no Claude API spend outside OpenVault. Cortex keeps no
provider adapters. Every routed completion goes through OpenVault FreeRoute,
or it gets a named refusal: ``model_route_unavailable`` when no route serves,
``model_provider_pin_refused`` when a node names a provider.

Every route test sets ``ANTHROPIC_API_KEY`` and ``OPENAI_API_KEY`` to sentinel
values, replaces ``litellm.acompletion``/``litellm.completion`` with a
counter, and blocks sockets. The litellm count must stay 0 on every route,
and each response body is read for the refusal name or the served text
(CLAUDE.md rule 10).
"""

from __future__ import annotations

import ast
import json
import socket
import time
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient

from CortexOS.execution.model_router import BIG_API_PLACEHOLDER, ModelRequest, ModelRouter
from CortexOS.integrations import freeroute
from CortexOS.routing.adapters import (
    FREEROUTE,
    MODEL_PROVIDER_PIN_REFUSED,
    MODEL_ROUTE_UNAVAILABLE,
    FreeRouteAdapter,
    ModelProviderPinRefused,
)
from CortexOS.routing.tiers import Tier
from tests.test_api.test_run_spend_auth import _boot, _drain_workflows

ROOT = Path(__file__).resolve().parents[1]
STEWARD = {"X-API-Key": "sk-steward-test"}
SERVED_TEXT = "served by openvault"


def _dag(provider: str | None) -> dict[str, Any]:
    node: dict[str, Any] = {
        "id": "j1",
        "kind": "llm_judged",
        "default_tier": "T3",
        "max_tier": "T3",
        "prompt": "route probe",
        "max_tokens": 8,
        "cost_ceiling_myr": 10.0,
        "inputs": [],
    }
    if provider is not None:
        node["provider"] = provider
    return {
        "version": "2.0",
        "intent_hash": "h",
        "entry_node_id": "j1",
        "output_node_id": "e1",
        "nodes": [node, {"id": "e1", "kind": "EMIT", "tier": 0, "inputs": ["j1"]}],
    }


@pytest.fixture
def probe(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest):
    """Sentinel keys and litellm; FreeRoute armed or unarmed; sockets blocked."""
    import litellm

    armed = bool(getattr(request, "param", False))
    counts = {"litellm": 0, "freeroute": 0}
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sentinel-anthropic-not-a-key")
    monkeypatch.setenv("OPENAI_API_KEY", "sentinel-openai-not-a-key")

    async def _acompletion(*_a: Any, **_k: Any) -> Any:
        counts["litellm"] += 1
        raise AssertionError("direct provider call")

    def _completion(*_a: Any, **_k: Any) -> Any:
        counts["litellm"] += 1
        raise AssertionError("direct provider call")

    def _complete(*_a: Any, **_k: Any) -> freeroute.Completion:
        counts["freeroute"] += 1
        if not armed:
            return freeroute.Completion(ok=False, reason="FreeRoute not armed: test")
        return freeroute.Completion(
            ok=True,
            text=SERVED_TEXT,
            usage={"prompt_tokens": 3, "completion_tokens": 4},
        )

    real_connect = socket.socket.connect

    def _connect(self: Any, address: Any) -> Any:
        # Loopback stays open: Windows builds its event loop on a local socketpair.
        host = address[0] if isinstance(address, tuple) else ""
        if host in {"127.0.0.1", "::1", "localhost"}:
            return real_connect(self, address)
        raise OSError("sockets blocked")

    monkeypatch.setattr(litellm, "acompletion", _acompletion)
    monkeypatch.setattr(litellm, "completion", _completion)
    monkeypatch.setattr(freeroute, "complete", _complete)
    monkeypatch.setattr(socket.socket, "connect", _connect)
    try:
        yield counts
    finally:
        _drain_workflows()


def _wait_task(client: TestClient, task_id: str, seconds: float = 20.0) -> dict[str, Any]:
    deadline = time.time() + seconds
    task: dict[str, Any] = {}
    while time.time() < deadline:
        res = client.get(f"/api/workflows/task/{task_id}", headers=STEWARD)
        assert res.status_code == 200, res.text
        task = res.json()["task"]
        if str(task.get("status")) not in {"queued", "running", "active", "pending"}:
            return task
        time.sleep(0.1)
    return task


# -- M1: every router names no provider -------------------------------------------


@pytest.mark.parametrize("provider", [None, BIG_API_PLACEHOLDER, FREEROUTE])
@pytest.mark.parametrize("tier", [Tier.T1, Tier.T2, Tier.T3])
def test_an_unpinned_node_routes_to_freeroute(provider: str | None, tier: Tier) -> None:
    routed = ModelRouter().route(
        ModelRequest(
            request_type="probe", prompt="x", default_tier=tier, max_tier=tier, provider=provider
        )
    )
    assert routed.provider == FREEROUTE
    assert isinstance(routed.adapter, FreeRouteAdapter)
    assert "claude" not in routed.model and "qwen" not in routed.model


@pytest.mark.parametrize("provider", ["anthropic", "openai", "self_hosted", "groq"])
def test_a_provider_pin_is_refused_by_name(provider: str) -> None:
    with pytest.raises(ModelProviderPinRefused, match=MODEL_PROVIDER_PIN_REFUSED):
        ModelRouter().route(
            ModelRequest(
                request_type="probe",
                prompt="x",
                default_tier=Tier.T3,
                max_tier=Tier.T3,
                provider=provider,
            )
        )


def test_the_default_registry_is_freeroute_only() -> None:
    router = ModelRouter()
    assert set(router.adapter_registry) == {FREEROUTE}
    assert not hasattr(router, "provider_aliases")


def test_every_model_router_site_takes_the_default_registry() -> None:
    """All served ModelRouter() sites get the FreeRoute-only default. None injects a registry."""
    sites: list[str] = []
    for top in ("CortexOS", "packs"):
        for path in (ROOT / top).rglob("*.py"):
            if "tests" in path.parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and getattr(node.func, "id", getattr(node.func, "attr", "")) == "ModelRouter"
                ):
                    rel = path.relative_to(ROOT).as_posix()
                    sites.append(f"{rel}:{node.lineno}")
                    assert not node.args and not node.keywords, (
                        f"{rel}:{node.lineno} customises ModelRouter"
                    )
    # dag_run, lifespan, gen_cfsm, run_plan (2), workflow_runner, constructor_routes.
    assert len(sites) == 7, sites


# -- M2: no route, no direct call: a named refusal on every served route ----------


@pytest.mark.parametrize("probe", [False], indirect=True)
def test_run_with_a_provider_pin_is_refused_by_name(monkeypatch, probe) -> None:
    app = _boot(monkeypatch, "dms", None)
    with TestClient(app) as client:
        res = client.post(
            "/run", json={"dag": _dag("anthropic"), "run_id": "pin", "context": {}}, headers=STEWARD
        )
    assert res.status_code == 422, res.text
    assert res.json()["detail"]["refusal"] == MODEL_PROVIDER_PIN_REFUSED
    assert probe == {"litellm": 0, "freeroute": 0}


@pytest.mark.parametrize("probe", [False], indirect=True)
def test_run_with_no_route_is_model_route_unavailable(monkeypatch, probe) -> None:
    app = _boot(monkeypatch, "dms", None)
    with TestClient(app) as client:
        res = client.post(
            "/run", json={"dag": _dag(None), "run_id": "noroute", "context": {}}, headers=STEWARD
        )
    assert res.status_code == 503, res.text
    detail = res.json()["detail"]
    assert detail["refusal"] == MODEL_ROUTE_UNAVAILABLE
    assert "FreeRoute not armed" in detail["error"]
    assert probe["litellm"] == 0 and probe["freeroute"] == 1


@pytest.mark.parametrize("probe", [False], indirect=True)
def test_engine_run_with_no_route_is_model_route_unavailable(monkeypatch, probe) -> None:
    app = _boot(monkeypatch, "dms", None)
    body = {"prompt": "p", "architecture_preset": "dag", "dag": _dag(None), "session_id": "eng"}
    with TestClient(app) as client:
        res = client.post("/api/engine/run", json=body, headers=STEWARD)
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["ok"] is False and out["status"] == "refused"
    assert out["refusal"] == MODEL_ROUTE_UNAVAILABLE
    assert probe["litellm"] == 0 and probe["freeroute"] == 1


@pytest.mark.parametrize("probe", [False], indirect=True)
def test_default_workflow_spills_nothing_to_a_provider(monkeypatch, probe) -> None:
    """The bare-goal default (deep_research), no hardware probe: spill is on."""
    app = _boot(monkeypatch, "dms", None)
    with TestClient(app) as client:
        res = client.post("/api/workflows/run", json={"goal": "x"}, headers=STEWARD)
        assert res.status_code == 200, res.text
        task = _wait_task(client, res.json()["task_id"])
    assert probe["litellm"] == 0
    assert probe["freeroute"] >= 1
    assert MODEL_ROUTE_UNAVAILABLE in json.dumps(task), task


# -- M3: a fix, not a switch-off: armed FreeRoute serves every route ---------------


@pytest.mark.parametrize("probe", [True], indirect=True)
def test_run_is_served_through_freeroute(monkeypatch, probe) -> None:
    app = _boot(monkeypatch, "dms", None)
    with TestClient(app) as client:
        res = client.post(
            "/run", json={"dag": _dag(None), "run_id": "served", "context": {}}, headers=STEWARD
        )
    assert res.status_code == 200, res.text
    assert res.json()["nodes"]["j1"]["output"]["content"] == SERVED_TEXT
    assert probe == {"litellm": 0, "freeroute": 1}


@pytest.mark.parametrize("probe", [True], indirect=True)
def test_engine_run_is_served_through_freeroute(monkeypatch, probe) -> None:
    app = _boot(monkeypatch, "dms", None)
    body = {"prompt": "p", "architecture_preset": "dag", "dag": _dag(None), "session_id": "eng2"}
    with TestClient(app) as client:
        res = client.post("/api/engine/run", json=body, headers=STEWARD)
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["ok"] is True and out["status"] == "completed"
    assert out["nodes"]["j1"]["output"]["content"] == SERVED_TEXT
    assert probe == {"litellm": 0, "freeroute": 1}


@pytest.mark.parametrize("probe", [True], indirect=True)
def test_default_workflow_runs_on_freeroute(monkeypatch, probe) -> None:
    app = _boot(monkeypatch, "dms", None)
    with TestClient(app) as client:
        res = client.post("/api/workflows/run", json={"goal": "x"}, headers=STEWARD)
        assert res.status_code == 200, res.text
        task = _wait_task(client, res.json()["task_id"])
    assert probe["litellm"] == 0
    assert probe["freeroute"] >= 1
    assert MODEL_ROUTE_UNAVAILABLE not in json.dumps(task), task
