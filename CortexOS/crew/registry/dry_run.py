"""Walk one agent's workflow and fire its triggers. Offline, scripted."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from CortexOS.crew.registry.emulators import (
    ConnectorEmulator,
    HttpEmulator,
    McpEmulator,
    ProviderEmulator,
)
from CortexOS.crew.registry.loader import get_agent, load_registry
from CortexOS.crew.registry.models import AgentRecord, Predicate, Trigger


@dataclass
class DryRunResult:
    agent_id: str
    fired: list[dict[str, Any]]
    steps: list[dict[str, Any]]
    spawned: list[str]
    outputs: dict[str, Any]
    children: list[DryRunResult] = field(default_factory=list)

    def public(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "fired": list(self.fired),
            "steps": list(self.steps),
            "spawned": list(self.spawned),
            "outputs": dict(self.outputs),
            "children": [child.public() for child in self.children],
        }


def predicate_holds(predicate: Predicate, context: dict[str, Any]) -> bool:
    if predicate.field not in context:
        return False
    if predicate.op == "exists":
        return True
    actual = context[predicate.field]
    if predicate.op == "eq":
        return actual == predicate.value
    if predicate.op == "neq":
        return actual != predicate.value
    if predicate.op == "gt":
        return actual > predicate.value
    if predicate.op == "gte":
        return actual >= predicate.value
    if predicate.op == "lt":
        return actual < predicate.value
    if predicate.op == "lte":
        return actual <= predicate.value
    if predicate.op == "in":
        return actual in predicate.value
    return False


def trigger_fires(trigger: Trigger, context: dict[str, Any]) -> bool:
    if trigger.kind == "manual":
        return bool(context.get("manual", True))
    if trigger.kind == "schedule":
        return bool(context.get("schedule_due", False))
    if trigger.kind == "event":
        return context.get("event") == trigger.event
    if trigger.kind == "condition" and trigger.predicate is not None:
        return predicate_holds(trigger.predicate, context)
    return False


def dry_run(
    agent_id: str,
    context: dict[str, Any] | None = None,
    *,
    records: list[AgentRecord] | None = None,
    provider: ProviderEmulator | None = None,
    mcp: McpEmulator | None = None,
    http: HttpEmulator | None = None,
    connectors: ConnectorEmulator | None = None,
    _stack: tuple[str, ...] = (),
) -> DryRunResult:
    """Walk workflow steps using emulators. Recurses once per spawn/handoff."""
    catalog = records if records is not None else load_registry()
    record = get_agent(agent_id, catalog)
    ctx = dict(context or {})
    provider = provider or ProviderEmulator()
    mcp = mcp or McpEmulator()
    http = http or HttpEmulator()
    connectors = connectors or ConnectorEmulator()

    fired = []
    for trigger in record.triggers:
        if trigger_fires(trigger, ctx):
            fired.append({"kind": trigger.kind, "event": trigger.event})
    steps: list[dict[str, Any]] = []
    spawned: list[str] = []
    children: list[DryRunResult] = []
    outputs = dict(ctx)

    if not fired:
        return DryRunResult(
            agent_id=record.id,
            fired=[],
            steps=[],
            spawned=[],
            outputs=outputs,
            children=[],
        )

    if record.id in _stack:
        return DryRunResult(
            agent_id=record.id,
            fired=fired,
            steps=[{"id": "cycle", "ended": "refused", "reason": "spawn cycle"}],
            spawned=[],
            outputs=outputs,
            children=[],
        )

    reply = provider.complete(record.openvault_role, record.system_prompt)
    outputs[f"{record.id}.reply"] = reply
    connectors.probe("openvault")

    for api in record.tools.http:
        outputs[f"http.{api.method}.{api.path}"] = http.request(api.method, api.path)
    for grant in record.tools.mcp:
        for tool in grant.tools:
            outputs[f"mcp.{grant.server}.{tool}"] = mcp.call(grant.server, tool, {})

    for step in record.workflow:
        for name in step.outputs:
            outputs.setdefault(name, f"emulator:{record.id}:{name}")
        ended = {"id": step.id, "end": step.end.kind, "field": step.end.field}
        target = step.spawn or step.handoff
        if target and target not in _stack:
            child = dry_run(
                target,
                outputs,
                records=catalog,
                provider=provider,
                mcp=mcp,
                http=http,
                connectors=connectors,
                _stack=_stack + (record.id,),
            )
            children.append(child)
            spawned.append(target)
            if step.end.field:
                outputs[step.end.field] = target
            ended["spawned"] = target
        elif step.end.field:
            outputs.setdefault(step.end.field, outputs.get(step.end.field, True))
        ended["ended"] = True
        steps.append(ended)

    return DryRunResult(
        agent_id=record.id,
        fired=fired,
        steps=steps,
        spawned=spawned,
        outputs=outputs,
        children=children,
    )
