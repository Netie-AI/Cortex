"""Flow graph: agents as nodes, spawn and hand-off as edges."""

from __future__ import annotations

from typing import Any

from CortexOS.crew.registry.catalog import SPECIAL_SPAWNERS
from CortexOS.crew.registry.loader import load_registry
from CortexOS.crew.registry.models import AgentRecord


class RegistryGraph:
    def __init__(self, nodes: list[dict[str, Any]], edges: list[dict[str, str]]) -> None:
        self.nodes = nodes
        self.edges = edges

    def public(self) -> dict[str, Any]:
        return {"nodes": list(self.nodes), "edges": list(self.edges)}


def build_graph(records: list[AgentRecord] | None = None) -> RegistryGraph:
    catalog = records if records is not None else load_registry()
    known = {record.id for record in catalog}
    nodes = [
        {
            "id": record.id,
            "name": record.name,
            "role": record.role,
            "owner": record.owner,
        }
        for record in catalog
    ]
    edges: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()

    def add(src: str, dst: str, kind: str) -> None:
        if src not in known or dst not in known or src == dst:
            return
        key = (src, dst, kind)
        if key in seen:
            return
        seen.add(key)
        edges.append({"from": src, "to": dst, "kind": kind})

    for record in catalog:
        for step in record.workflow:
            if step.spawn:
                add(record.id, step.spawn, "spawns")
            if step.handoff:
                add(record.id, step.handoff, "hands_off_to")
        for spawner in record.spawn.by:
            if spawner in SPECIAL_SPAWNERS:
                continue
            add(spawner, record.id, "spawns")
    return RegistryGraph(nodes, edges)
