"""Spawn and hand-off edges for the insight-agent flow."""

from __future__ import annotations

from CortexOS.crew.registry.graph import build_graph
from CortexOS.crew.registry.loader import load_registry


def test_graph_has_spawn_and_handoff_edges() -> None:
    graph = build_graph()
    ids = {node["id"] for node in graph.nodes}
    assert "insight-planner" in ids
    assert "ticket" in ids
    kinds = {(edge["from"], edge["to"], edge["kind"]) for edge in graph.edges}
    assert ("insight-planner", "insight-claim-checker", "spawns") in kinds
    assert ("insight-claim-checker", "insight-verifier", "hands_off_to") in kinds
    assert ("insight-verifier", "insight-writer", "hands_off_to") in kinds
    # spawn.by of the checker also records planner -> checker
    public = graph.public()
    assert public["nodes"]
    assert public["edges"]


def test_graph_nodes_match_loaded_records() -> None:
    records = load_registry()
    graph = build_graph(records)
    assert {node["id"] for node in graph.nodes} == {record.id for record in records}
