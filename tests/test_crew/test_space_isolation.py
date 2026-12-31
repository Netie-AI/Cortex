"""Crew space isolation leaks no existence (#516).

A Crew space is a closed room. From space A, a name that belongs to an agent
in space B must be answered exactly like a name that belongs to nobody: same
reply text, same status code, same error body, same events, same stored
transcript rows, same log lines. If any of those differ, a caller in A can
probe for the names (and so the work) of another space.

Each test runs the same call twice from space A with the same target name:
once while that name exists in no space, and once after an agent with that
name has been created in space B. The two observations must be byte-identical
once per-row identity (ids, sequence numbers, timestamps) is removed - those
change on every write whether or not space B exists, so they carry no signal.
Every observation is what the caller in A actually receives (CLAUDE.md
section 8): tool reply text the model reads, HTTP status and body, the
operator transcript and the SSE event stream.

This also pins the other side of the same rule: a name taken in space B is
still free in space A, so a rename or spawn in A does not refuse (which would
itself be an existence leak) and never touches B's agent.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable, Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew.llm import ToolCall
from CortexOS.crew.runtime import RunContext
from CortexOS.crew.server import create_app
from tests.test_crew.conftest import FakeLLM, wait_run_done

OTHER = "Scout"  # the name that will exist only in space B
VOLATILE = frozenset({"id", "seq", "created_at", "updated_at", "ts", "run_id"})


def _strip(value: Any) -> Any:
    """Drop per-row identity; keep everything a caller could read as content."""
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k not in VOLATILE}
    if isinstance(value, (list, tuple)):
        return [_strip(v) for v in value]
    return value


class _Spy:
    """Records every bus event and log line produced while a probe runs."""

    def __init__(self, rig: SimpleNamespace, caplog: pytest.LogCaptureFixture) -> None:
        self.events: list[tuple[str, str, Any]] = []
        self._caplog = caplog
        real_emit = rig.bus.emit

        def emit(space_id: str, event: str, data: dict[str, Any]) -> None:
            self.events.append((space_id, event, data))
            real_emit(space_id, event, data)

        rig.bus.emit = emit

    def take(self) -> tuple[list[Any], list[tuple[str, int, str]]]:
        events, self.events = self.events, []
        logs = [(r.name, r.levelno, r.getMessage()) for r in self._caplog.records]
        self._caplog.clear()
        return events, logs


def _seed(rig: SimpleNamespace) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    space_a = rig.store.create_space("Space A")
    space_b = rig.store.create_space("Space B")
    manager_a = rig.runtime.ensure_manager(space_a["id"])
    rig.runtime.ensure_manager(space_b["id"])
    rig.store.upsert_agent(space_a["id"], "Writer", spawned_by=manager_a["id"])
    return space_a, space_b, manager_a


def _plant_other(rig: SimpleNamespace, space_b: dict[str, Any]) -> dict[str, Any]:
    """Make ``OTHER`` exist, but only in space B."""
    other = rig.store.upsert_agent(space_b["id"], OTHER, goal_text="space B work")
    assert rig.store.get_agent_by_name(space_b["id"], OTHER) is not None
    return other


async def _observe(
    rig: SimpleNamespace,
    spy: _Spy,
    space_a: dict[str, Any],
    call: Callable[[], Awaitable[Any]],
) -> dict[str, Any]:
    """Run ``call`` from space A and return everything its caller can see."""
    seen = {m["id"] for m in rig.store.list_messages(space_a["id"])}
    reply = await call()
    await wait_run_done(rig.runtime, space_a["id"])
    new_rows = [m for m in rig.store.list_messages(space_a["id"]) if m["id"] not in seen]
    events, logs = spy.take()
    return {
        "reply": _strip(reply),
        "rows": _strip(new_rows),
        "events": _strip(events),
        "logs": logs,
    }


def _assert_no_trace(obs: dict[str, Any], space_b: dict[str, Any], other: dict[str, Any]) -> None:
    """Nothing the caller in A sees may carry B's space id or B's agent id."""
    blob = repr(obs)
    assert space_b["id"] not in blob
    assert other["id"] not in blob
    assert "space B work" not in blob
    assert "Space B" not in blob


def _assert_b_untouched(rig: SimpleNamespace, space_b: dict[str, Any], other: dict[str, Any]) -> None:
    fresh = rig.store.get_agent(other["id"])
    assert fresh == other, "a call from space A changed an agent in space B"
    assert rig.store.list_messages(space_b["id"]) == [], (
        "a call from space A wrote into space B's transcript"
    )


def _tc(tool: str, **args: object) -> ToolCall:
    return ToolCall(id=f"c-{tool}", name=tool, args=dict(args))


# -- agent tools: every tool that takes another agent's name ---------------

TOOL_CALLS = [
    pytest.param(_tc("send_to_agent", name=OTHER, message="hello"), id="send_to_agent"),
    pytest.param(_tc("ask_agent", name=OTHER, question="status?"), id="ask_agent"),
    pytest.param(_tc("stop_agent", name=OTHER), id="stop_agent"),
    pytest.param(_tc("kill_agent", name=OTHER, reason="probe"), id="kill_agent"),
    pytest.param(_tc("set_agent_mode", name=OTHER, mode="goal", goal="x"), id="set_agent_mode"),
    pytest.param(_tc("rename_agent", old_name=OTHER, new_name="Renamed"), id="rename_agent"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("tc", TOOL_CALLS)
async def test_agent_tool_answers_other_space_name_like_a_name_in_no_space(
    rig: SimpleNamespace, caplog: pytest.LogCaptureFixture, tc: ToolCall
) -> None:
    caplog.set_level(logging.DEBUG)
    space_a, space_b, manager_a = _seed(rig)
    spy = _Spy(rig, caplog)
    ctx = RunContext(id="run-iso", space_id=space_a["id"])

    async def call() -> str:
        return await rig.runtime._execute_tool(ctx, manager_a, tc, is_manager=True)

    nowhere = await _observe(rig, spy, space_a, call)
    other = _plant_other(rig, space_b)
    spy.take()
    elsewhere = await _observe(rig, spy, space_a, call)

    # The reply the model reads is a refusal, not a fabricated success.
    assert nowhere["reply"].startswith(("no agent named", "DENIED"))
    assert OTHER in nowhere["reply"]  # it echoes the caller's own input, nothing else
    assert elsewhere == nowhere
    _assert_no_trace(elsewhere, space_b, other)
    _assert_b_untouched(rig, space_b, other)


# -- operator slash commands that take a teammate name ----------------------

SLASH = [
    pytest.param(f"/kill {OTHER} | probe", id="kill"),
    pytest.param(f"/stop {OTHER}", id="stop"),
    pytest.param(f"/idle {OTHER}", id="idle"),
    pytest.param(f"/wait {OTHER}", id="wait"),
    pytest.param(f"/goal {OTHER} | take over", id="goal"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("line", SLASH)
async def test_slash_command_answers_other_space_name_like_a_name_in_no_space(
    rig: SimpleNamespace, caplog: pytest.LogCaptureFixture, line: str
) -> None:
    caplog.set_level(logging.DEBUG)
    space_a, space_b, _ = _seed(rig)
    spy = _Spy(rig, caplog)

    async def call() -> dict[str, Any]:
        return await rig.runtime.on_user_message(space_a["id"], line)

    nowhere = await _observe(rig, spy, space_a, call)
    other = _plant_other(rig, space_b)
    spy.take()
    elsewhere = await _observe(rig, spy, space_a, call)

    shown = [r["content"] for r in nowhere["rows"] if r["role"] == "tool"]
    assert shown == [f"DENIED: no teammate named {OTHER}"]
    assert elsewhere == nowhere
    _assert_no_trace(elsewhere, space_b, other)
    _assert_b_untouched(rig, space_b, other)


@pytest.mark.asyncio
async def test_operator_mention_of_other_space_name_routes_like_a_name_in_no_space(
    rig: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    """``@Scout`` typed in space A goes to A's Manager whether or not B has a
    Scout; it never resolves to, wakes, or stamps B's agent."""
    caplog.set_level(logging.DEBUG)
    space_a, space_b, manager_a = _seed(rig)
    spy = _Spy(rig, caplog)

    async def call() -> dict[str, Any]:
        return await rig.runtime.on_user_message(space_a["id"], f"@{OTHER} hello there")

    nowhere = await _observe(rig, spy, space_a, call)
    other = _plant_other(rig, space_b)
    spy.take()
    elsewhere = await _observe(rig, spy, space_a, call)

    line = [r for r in nowhere["rows"] if r["role"] == "user"]
    assert len(line) == 1
    assert line[0]["to_agent_id"] == manager_a["id"]
    # The parser reports the token back as unresolved: no teammate, no agent id.
    assert line[0]["meta"]["mentions"] == [{"raw": OTHER, "name": OTHER, "kind": "unknown"}]
    assert line[0]["meta"]["a2a"]["to"] == "Manager"
    assert elsewhere == nowhere
    _assert_no_trace(elsewhere, space_b, other)
    _assert_b_untouched(rig, space_b, other)


# -- a name taken in B is still free in A -----------------------------------


@pytest.mark.asyncio
async def test_rename_in_a_to_a_name_taken_only_in_b_succeeds_and_leaves_b_alone(
    rig: SimpleNamespace,
) -> None:
    space_a, space_b, manager_a = _seed(rig)
    other = _plant_other(rig, space_b)
    ctx = RunContext(id="run-iso", space_id=space_a["id"])

    reply = await rig.runtime._execute_tool(
        ctx, manager_a, _tc("rename_agent", old_name="Writer", new_name=OTHER), is_manager=True
    )

    assert reply == f"renamed Writer -> {OTHER}"
    mine = rig.store.get_agent_by_name(space_a["id"], OTHER)
    assert mine is not None and mine["id"] != other["id"]
    _assert_no_trace({"reply": reply}, space_b, other)
    _assert_b_untouched(rig, space_b, other)


@pytest.mark.asyncio
async def test_spawn_in_a_with_a_name_taken_only_in_b_makes_a_new_agent_in_a(
    rig: SimpleNamespace,
) -> None:
    space_a, space_b, _ = _seed(rig)
    other = _plant_other(rig, space_b)

    result = await rig.runtime.operator_spawn(space_a["id"], {"name": OTHER, "brief": "fresh"})

    assert not result.get("error"), result
    agent = result["agent"]
    assert agent["name"] == OTHER
    assert agent["space_id"] == space_a["id"]
    assert agent["id"] != other["id"]
    _assert_no_trace({"reply": result}, space_b, other)
    _assert_b_untouched(rig, space_b, other)


# -- HTTP routes that address an agent --------------------------------------


@pytest.fixture()
def client(settings, crew_env) -> Iterator[SimpleNamespace]:
    app = create_app(settings, llm_chat=FakeLLM())
    with TestClient(app) as tc:
        yield SimpleNamespace(http=tc, crew=app.state.crew)


ROUTES = [
    pytest.param("stop", None, id="stop"),
    pytest.param("idle", None, id="idle"),
    pytest.param("wait", None, id="wait"),
    pytest.param("kill", {"reason": "probe"}, id="kill"),
    pytest.param("mode", {"mode": "goal", "goal": "x"}, id="mode"),
    pytest.param("accept", {"brief": "probe"}, id="accept"),
]


@pytest.mark.parametrize(("verb", "body"), ROUTES)
def test_http_agent_route_answers_other_space_agent_like_an_agent_in_no_space(
    client: SimpleNamespace, verb: str, body: dict[str, Any] | None
) -> None:
    http, store = client.http, client.crew.store
    space_a = http.post("/crew/spaces", json={"name": "Space A"}).json()
    space_b = http.post("/crew/spaces", json={"name": "Space B"}).json()
    other = store.upsert_agent(space_b["id"], OTHER, goal_text="space B work")
    nobody = str(uuid.uuid4())
    assert store.get_agent(nobody) is None

    def hit(agent_id: str) -> tuple[int, Any, dict[str, str]]:
        resp = http.post(f"/crew/spaces/{space_a['id']}/agents/{agent_id}/{verb}", json=body)
        headers = {k: v for k, v in resp.headers.items() if k.lower() != "date"}
        return resp.status_code, resp.json(), headers

    elsewhere = hit(other["id"])
    nowhere = hit(nobody)

    assert nowhere[0] == 404
    assert nowhere[1] == {"detail": "unknown agent"}
    assert elsewhere == nowhere
    assert space_b["id"] not in repr(elsewhere)
    assert store.get_agent(other["id"]) == other
    assert store.list_messages(space_b["id"]) == []


def test_http_agent_list_of_a_does_not_show_b(client: SimpleNamespace) -> None:
    http, store = client.http, client.crew.store
    space_a = http.post("/crew/spaces", json={"name": "Space A"}).json()
    space_b = http.post("/crew/spaces", json={"name": "Space B"}).json()
    before = http.get(f"/crew/spaces/{space_a['id']}/agents").json()
    store.upsert_agent(space_b["id"], OTHER, goal_text="space B work")
    after = http.get(f"/crew/spaces/{space_a['id']}/agents").json()

    assert after == before
    assert OTHER not in {a["name"] for a in after}
