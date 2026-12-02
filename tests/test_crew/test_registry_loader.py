"""Shipped catalog loads, covers Crew roles, resolves prompt files."""

from __future__ import annotations

from CortexOS.crew.registry.loader import load_registry
from CortexOS.crew.roles import registry_ids


def test_loader_ships_every_capability_and_insight_agent() -> None:
    records = load_registry()
    ids = {record.id for record in records}
    assert set(registry_ids()) <= ids
    assert {
        "insight-planner",
        "insight-claim-checker",
        "insight-verifier",
        "insight-writer",
    } <= ids
    by_id = {record.id: record for record in records}
    assert by_id["ticket"].name == "Ticket"
    assert by_id["insight-planner"].owner == "insight-agents"
    assert by_id["insight-writer"].openvault_role == "summarize"
    assert by_id["insight-verifier"].openvault_role == "reason"
    assert by_id["insight-writer"].openvault_role != by_id["insight-verifier"].openvault_role


def test_loader_resolves_versioned_prompt_files() -> None:
    records = load_registry()
    for record in records:
        assert record.system_prompt.startswith("prompts/")
        assert record.system_prompt.endswith(".v1.md")
        assert record.workflow
        assert record.triggers
        assert record.spawn.max_concurrent >= 1
