"""Offline workflow dry-run: two agents, one spawn, no network."""

from __future__ import annotations

import socket

import pytest

from CortexOS.crew.registry.dry_run import dry_run
from CortexOS.crew.registry.emulators import McpEmulator, ProviderEmulator
from CortexOS.crew.registry.loader import load_registry


@pytest.fixture()
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*_args, **_kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("network forbidden in registry dry-run")

    monkeypatch.setattr(socket, "socket", blocked)


def test_dry_run_planner_spawns_claim_checker(no_network) -> None:
    provider = ProviderEmulator(replies={"reason": "plan: departments=2", "tool": "claims:ok"})
    mcp = McpEmulator()
    result = dry_run(
        "insight-planner",
        {"question": "which department has a problem"},
        provider=provider,
        mcp=mcp,
    )
    fired_kinds = {row["kind"] for row in result.fired}
    assert "manual" in fired_kinds
    assert "condition" in fired_kinds
    assert result.steps[0]["id"] == "draft_plan"
    assert result.steps[0]["ended"] is True
    assert "insight-claim-checker" in result.spawned
    assert result.children
    assert result.children[0].agent_id == "insight-claim-checker"
    assert result.children[0].steps
    assert provider.calls
    assert all(call["role"] in {"reason", "tool", "summarize"} for call in provider.calls)
    public = result.public()
    assert public["agent_id"] == "insight-planner"
    assert "insight-claim-checker" in public["spawned"]


def test_dry_run_browser_uses_mcp_emulator(no_network) -> None:
    mcp = McpEmulator(replies={("windows-mcp", "Screenshot"): {"ok": True, "png": "stub"}})
    result = dry_run("browser", {"brief": "capture the desk"}, mcp=mcp)
    assert result.fired
    assert result.outputs["mcp.windows-mcp.Screenshot"]["png"] == "stub"
    assert mcp.calls[0]["server"] == "windows-mcp"


def test_condition_miss_skips_workflow(no_network) -> None:
    records = [r for r in load_registry() if r.id == "insight-planner"]
    planner = records[0].model_copy(
        update={"triggers": [t for t in records[0].triggers if t.kind == "condition"]}
    )
    result = dry_run(
        "insight-planner",
        {},
        records=[planner, *[r for r in load_registry() if r.id != "insight-planner"]],
    )
    assert result.fired == []
    assert result.steps == []
    assert result.spawned == []
