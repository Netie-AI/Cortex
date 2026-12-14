"""Read-only registry routes. Flag off is the same 404 as an unknown path."""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew.registry.flag import ENV
from CortexOS.crew.server import create_app


@pytest.fixture()
def flag_on(monkeypatch: pytest.MonkeyPatch, crew_env) -> None:
    monkeypatch.setenv(ENV, "1")


@pytest.fixture()
def client_on(settings, flag_on) -> Iterator[SimpleNamespace]:
    app = create_app(settings, llm_chat=None)
    with TestClient(app) as tc:
        yield SimpleNamespace(http=tc)


@pytest.fixture()
def client_off(settings, crew_env, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    monkeypatch.delenv(ENV, raising=False)
    app = create_app(settings, llm_chat=None)
    with TestClient(app) as tc:
        yield SimpleNamespace(http=tc)


def test_health_still_ok_when_flag_on(client_on) -> None:
    health = client_on.http.get("/crew/health")
    assert health.status_code == 200
    assert health.json()["ok"] is True


def test_list_and_get_agent(client_on) -> None:
    listed = client_on.http.get("/crew/registry/agents")
    assert listed.status_code == 200
    body = listed.json()
    assert body["ok"] is True
    ids = {row["id"] for row in body["agents"]}
    assert "ticket" in ids
    assert "insight-planner" in ids
    one = client_on.http.get("/crew/registry/agents/ticket")
    assert one.status_code == 200
    agent = one.json()["agent"]
    assert agent["id"] == "ticket"
    assert agent["openvault_role"] == "reason"
    assert agent["system_prompt"] == "prompts/ticket.v1.md"
    assert "model" not in agent
    assert "provider" not in agent


def test_unknown_agent_is_honest_404(client_on) -> None:
    resp = client_on.http.get("/crew/registry/agents/not-an-agent")
    assert resp.status_code == 404
    body = resp.json()
    assert body == {"ok": False, "error": "unknown_agent", "id": "not-an-agent"}
    assert "Traceback" not in resp.text
    assert "Internal Server Error" not in resp.text


def test_graph_route(client_on) -> None:
    resp = client_on.http.get("/crew/registry/graph")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert any(node["id"] == "insight-planner" for node in body["nodes"])
    kinds = {(edge["from"], edge["to"], edge["kind"]) for edge in body["edges"]}
    assert ("insight-planner", "insight-claim-checker", "spawns") in kinds


def test_flag_off_matches_unknown_path(client_off) -> None:
    unknown = client_off.http.get("/crew/this-path-does-not-exist-registry")
    listed = client_off.http.get("/crew/registry/agents")
    graph = client_off.http.get("/crew/registry/graph")
    detail = client_off.http.get("/crew/registry/agents/ticket")
    assert listed.status_code == unknown.status_code == 404
    assert listed.content == unknown.content
    assert graph.content == unknown.content
    assert detail.content == unknown.content


@pytest.mark.parametrize("value", ["true", "yes", "on", "01", " 1", "1 "])
def test_non_digit_flag_stays_off(
    settings, crew_env, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv(ENV, value)
    app = create_app(settings, llm_chat=None)
    with TestClient(app) as tc:
        resp = tc.get("/crew/registry/agents")
        unknown = tc.get("/crew/this-path-does-not-exist-registry")
        assert resp.status_code == 404
        assert resp.content == unknown.content
