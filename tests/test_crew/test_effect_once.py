"""A tool that reaches outside the conversation is never run a second time by a restart.

Found by an independent check: Crew stopped during a send and started again sent it twice. A kill is
played at each point of a call: before the mark, after the mark, after the effect, after 'done'.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from CortexOS.crew.llm import LLMResult, ToolCall
from CortexOS.crew.runtime import CrewRuntime
from tests.test_crew.conftest import FakeLLM, wait_run_done
from tests.test_crew.test_harness_resume import _second_process

pytestmark = pytest.mark.asyncio

TOLD = "I may have already done this"


class Outside:
    """Where the effects land, and the point at which the first process dies."""

    def __init__(self, die: str = "") -> None:
        self.die, self.sent, self.dead = die, [], asyncio.Event()

    async def at(self, point: str) -> None:
        if point == self.die:
            self.dead.set()
            await asyncio.Event().wait()


def _wire(rt: CrewRuntime, world: Outside, *, asks: bool = False) -> None:
    async def tool(ctx: Any, row: Any, tc: ToolCall, *, is_manager: bool) -> str:
        if asks and await rt._await_confirm(ctx, row, tc.name, tc.args) != "approved":
            return "DENIED: no"
        await world.at("after_mark")
        world.sent.append(tc.args["to"])
        await world.at("after_effect")
        return f"sent to {tc.args['to']}"

    rt._run_tool = tool  # type: ignore[method-assign]


def _send(to: str, call: str = "s1", name: str = "send_mail") -> LLMResult:
    return LLMResult(tool_calls=[ToolCall(id=call, name=name, args={"to": to})])


def _words(store: Any, space: str) -> str:
    return "\n".join(str(m["content"]) for m in store.list_messages(space) if m["role"] == "assistant")


async def _die_at(rig: Any, point: str, to: str = "lim@x.example", title: str = "Send", world: Outside | None = None) -> tuple[Outside, str, str]:
    world = world or Outside(point)
    first = CrewRuntime(rig.store, rig.bus, rig.settings, rig.mcp, rig.bridge, llm_chat=FakeLLM())
    _wire(first, world)
    first._llm.manager.append(_send(to))  # type: ignore[attr-defined]
    if point == "before_mark":

        def die(*_a: Any, **_k: Any) -> int:
            world.dead.set()
            raise asyncio.CancelledError

        real, first.store.start_tool_mark = first.store.start_tool_mark, die
        first._closing = True  # a killed process writes no end for its run
    if point == "after_done":
        real_step = first.store.add_run_step

        def lose(run_id: str, space_id: str, agent_id: str, **kw: Any) -> Any:
            if kw["kind"] == "result":
                world.dead.set()
                first._closing = True
                raise asyncio.CancelledError
            return real_step(run_id, space_id, agent_id, **kw)

        first.store.add_run_step = lose  # type: ignore[method-assign]
    space = rig.store.create_space(title)
    run_id = (await first.on_user_message(space["id"], f"send it to {to}"))["run_id"]
    await asyncio.wait_for(world.dead.wait(), timeout=5)
    await asyncio.sleep(0.05)
    if point == "before_mark":
        first.store.start_tool_mark = real
    if point == "after_done":
        first.store.add_run_step = real_step  # type: ignore[method-assign]
    return world, space["id"], run_id


async def _resume(rig: Any, world: Outside, *answers: LLMResult) -> tuple[CrewRuntime, Any, Any]:
    second, llm, store = _second_process(rig)
    world.die = ""
    _wire(second, world)
    llm.manager.extend(answers)
    second.resume_interrupted()
    return second, llm, store


@pytest.mark.parametrize(("point", "sends", "told"), [("before_mark", 1, False), ("after_mark", 0, True), ("after_effect", 1, True), ("after_done", 1, False)])
async def test_a_kill_at_any_point_sends_at_most_once(rig, point: str, sends: int, told: bool) -> None:
    world, space, _ = await _die_at(rig, point)
    # The model, not told otherwise by the product, asks for the same send again.
    again = [] if point in {"before_mark"} else [_send("lim@x.example", "s2")]
    second, llm, store = await _resume(rig, world, *again, LLMResult(text="Done with it."))
    await wait_run_done(second, space)
    assert len(world.sent) == sends if point != "after_done" else world.sent == ["lim@x.example"]
    assert (TOLD in _words(store, space)) is told
    if told:
        results = [m["content"] for m in llm.calls[-1]["messages"] if m.get("role") == "tool"]
        assert all("NOT RUN AGAIN" in r for r in results)


async def test_asking_again_in_other_words_does_not_get_round_it(rig) -> None:
    world, space, _ = await _die_at(rig, "after_effect")
    second, _llm, _store = await _resume(rig, world, _send("LIM@x.example", "s2"), LLMResult(text="Left it."))
    await wait_run_done(second, space)
    assert world.sent == ["lim@x.example"]


async def test_a_call_of_the_same_batch_that_never_started_still_runs(rig) -> None:
    world = Outside()
    first = CrewRuntime(rig.store, rig.bus, rig.settings, rig.mcp, rig.bridge, llm_chat=FakeLLM())
    _wire(first, world)
    hang = first._run_tool

    async def only_the_first_hangs(ctx: Any, row: Any, tc: ToolCall, *, is_manager: bool) -> str:
        world.die = "after_effect" if tc.id == "s1" else ""
        return await hang(ctx, row, tc, is_manager=is_manager)

    first._run_tool = only_the_first_hangs  # type: ignore[method-assign]
    first._llm.manager.append(LLMResult(tool_calls=[*_send("a@x.example").tool_calls, *_send("b@x.example", "s2").tool_calls]))  # type: ignore[attr-defined]
    space = rig.store.create_space("Two")["id"]
    await first.on_user_message(space, "send both")
    await asyncio.wait_for(world.dead.wait(), timeout=5)
    second, _llm, _store = await _resume(rig, world, LLMResult(text="One left."))
    await wait_run_done(second, space)
    assert world.sent == ["a@x.example", "b@x.example"]


async def test_after_done_the_same_call_gives_its_result_and_does_nothing(rig) -> None:
    world, space, _ = await _die_at(rig, "after_done")
    second, llm, _store = await _resume(rig, world, LLMResult(text="It was sent."))
    await wait_run_done(second, space)
    assert world.sent == ["lim@x.example"]
    assert [m["content"] for m in llm.calls[0]["messages"] if m.get("role") == "tool"] == ["sent to lim@x.example"]


async def test_two_answers_resumed_together_each_keep_their_own_mark(rig) -> None:
    world, one, _ = await _die_at(rig, "after_effect", "a@x.example", "One")
    world.die, world.dead = "after_mark", asyncio.Event()
    _, two, _ = await _die_at(rig, "after_mark", "b@x.example", "Two", world)
    second, _llm, store = await _resume(rig, world, LLMResult(text="ok one"), LLMResult(text="ok two"))
    await wait_run_done(second, one)
    await wait_run_done(second, two)
    assert world.sent == ["a@x.example"]
    assert TOLD in _words(store, one) and TOLD in _words(store, two)


async def test_killed_while_waiting_for_a_yes_asks_again(rig) -> None:
    world = Outside()
    first = CrewRuntime(rig.store, rig.bus, rig.settings, rig.mcp, rig.bridge, llm_chat=FakeLLM())
    _wire(first, world, asks=True)
    first._llm.manager.append(_send("lim@x.example"))  # type: ignore[attr-defined]
    space = rig.store.create_space("Ask")
    await first.on_user_message(space["id"], "send it")
    for _ in range(100):
        if first._confirms:
            break
        await asyncio.sleep(0.02)
    assert first._confirms
    second, llm, store = _second_process(rig)
    _wire(second, world, asks=True)
    llm.manager.append(LLMResult(text="Sent."))
    second.resume_interrupted()
    for _ in range(100):
        if second._confirms:
            break
        await asyncio.sleep(0.02)
    assert second._confirms and world.sent == [] and TOLD not in _words(store, space["id"])
    for event, holder in list(second._confirms.values()):
        holder.update(approved=True, verdict="approved")
        event.set()
    await wait_run_done(second, space["id"])
    assert world.sent == ["lim@x.example"]


async def test_a_tool_declared_to_stay_in_the_conversation_runs_again(rig) -> None:
    world, space, _ = Outside("after_mark"), "", ""
    first = CrewRuntime(rig.store, rig.bus, rig.settings, rig.mcp, rig.bridge, llm_chat=FakeLLM())
    _wire(first, world)
    first._llm.manager.append(_send("notes", name="ws_read"))  # type: ignore[attr-defined]
    space = rig.store.create_space("Read")["id"]
    await first.on_user_message(space, "read it")
    await asyncio.wait_for(world.dead.wait(), timeout=5)
    second, _llm, store = await _resume(rig, world, LLMResult(text="Read."))
    await wait_run_done(second, space)
    assert world.sent == ["notes"] and TOLD not in _words(store, space)


async def test_only_an_mcp_tool_that_says_it_reads_is_taken_to_read(rig) -> None:
    client = type("C", (), {"tools": [{"name": "look", "annotations": {"readOnlyHint": True}}, {"name": "post"}]})()
    rig.runtime.mcp.clients["x"] = client
    rig.runtime._mcp_names.update({"x__look": ("x", "look"), "x__post": ("x", "post")})
    space = rig.store.create_space("HQ")
    row = rig.runtime.ensure_manager(space["id"])
    assert not rig.runtime._has_effect("x__look", True, row)
    assert rig.runtime._has_effect("x__post", True, row)
    del rig.runtime.mcp.clients["x"]
    assert rig.runtime._has_effect("no_such_tool", True, row)


async def test_every_tool_of_a_netie_room_and_its_helpers_is_taken_to_have_an_effect(rig, monkeypatch: pytest.MonkeyPatch) -> None:
    """Mail, meetings, tasks, files, warehouse sensors and computers: none declares itself harmless, so none is repeated."""
    from CortexOS.crew import company_app, netie_loop

    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    space = rig.store.create_space("HQ")
    row = rig.runtime.ensure_manager(space["id"])
    names = {s["function"]["name"] for s in company_app.specs()} | set(netie_loop.TOOL_NAMES) | {"computer_do", "computer_run", "computer_files", "machines_look", "mail_draft", "add_task", "save_record"}
    assert {"mail_draft", "add_task", "save_record", "computer_do"} <= names
    assert [n for n in sorted(names - {"ask_person", "ask_business"}) if not rig.runtime._has_effect(n, True, row)] == []
