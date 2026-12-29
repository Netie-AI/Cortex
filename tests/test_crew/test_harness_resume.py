"""HARNESS-02: memory scopes through the model's tools, and run resume.

In-process, with the scripted fake model from conftest. Every test asserts on
what the operator sees - the stored transcript - and on the prompt the model
was actually given (CLAUDE.md section 8). The cross-process kill is in
``test_service_restart.py``; this file pins the same behaviour without a
subprocess so a failure points at the runtime, not at process plumbing.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from CortexOS.crew import runtime as runtime_mod
from CortexOS.crew.events import EventBus
from CortexOS.crew.llm import LLMResult, ToolCall
from CortexOS.crew.mcp_client import MCPManager
from CortexOS.crew.runtime import CrewRuntime
from CortexOS.crew.store import CrewStore
from tests.test_crew.conftest import FakeBridge, FakeLLM, wait_run_done

pytestmark = pytest.mark.asyncio


def _tc(call_id: str, tool: str, **args: object) -> ToolCall:
    return ToolCall(id=call_id, name=tool, args=dict(args))


def _painted(store: CrewStore, space_id: str) -> str:
    return "\n".join(str(m.get("content") or "") for m in store.list_messages(space_id))


# ---- memory scopes through the model tools ------------------------------


async def test_model_remembers_with_scope_user_in_a_and_recalls_in_b(rig) -> None:
    a = rig.store.create_space("Space A")
    b = rig.store.create_space("Space B")
    rig.llm.manager.extend(
        [
            LLMResult(
                tool_calls=[
                    _tc(
                        "m1",
                        "remember",
                        name="report-currency",
                        description="currency the operator reads reports in",
                        body="MYR, not USD",
                        scope="user",
                    )
                ]
            ),
            LLMResult(text="Noted for every space."),
        ]
    )
    await rig.runtime.on_user_message(a["id"], "always report in MYR")
    await wait_run_done(rig.runtime, a["id"])

    rig.llm.manager.extend(
        [
            LLMResult(tool_calls=[_tc("r1", "recall", query="report currency", scope="user")]),
            LLMResult(text="You read reports in MYR."),
        ]
    )
    await rig.runtime.on_user_message(b["id"], "which currency do I use?")
    await wait_run_done(rig.runtime, b["id"])

    b_msgs = rig.store.list_messages(b["id"])
    recalled = [m for m in b_msgs if m["role"] == "tool" and m["meta"]["tool"] == "recall"]
    assert len(recalled) == 1
    assert "MYR, not USD" in recalled[0]["content"]
    assert "UNTRUSTED" in recalled[0]["content"].upper()
    assert b_msgs[-1]["role"] == "assistant"
    assert b_msgs[-1]["content"] == "You read reports in MYR."
    # the model in space B was handed the fact as a tool result
    last_prompt = rig.llm.calls[-1]["messages"]
    assert any(
        m.get("role") == "tool" and "MYR, not USD" in str(m.get("content")) for m in last_prompt
    )
    # and the Manager's roster in B already lists the user fact by name
    roster = str(rig.llm.calls[-2]["messages"][1]["content"])
    assert "report-currency" in roster
    # space B's own memory did not get it
    assert rig.runtime._mem(b["id"]).list_facts() == []


async def test_agent_scope_owner_is_the_calling_agent_not_a_model_argument(rig) -> None:
    space = rig.store.create_space("HQ")
    rig.llm.manager.extend(
        [
            LLMResult(
                tool_calls=[
                    _tc(
                        "m1",
                        "remember",
                        name="style",
                        description="how I write",
                        body="short",
                        scope="agent",
                        owner="someone-else",
                    )
                ]
            ),
            LLMResult(text="ok"),
        ]
    )
    await rig.runtime.on_user_message(space["id"], "remember your style")
    await wait_run_done(rig.runtime, space["id"])
    data = rig.settings.data_dir
    assert (data / "agents" / "manager" / "memory" / "style.md").is_file()
    assert not (data / "agents" / "someone-else").exists()


async def test_unknown_scope_is_denied_with_its_reason(rig) -> None:
    space = rig.store.create_space("HQ")
    rig.llm.manager.extend(
        [
            LLMResult(tool_calls=[_tc("r1", "recall", query="x", scope="global")]),
            LLMResult(text="Could not."),
        ]
    )
    await rig.runtime.on_user_message(space["id"], "recall globally")
    await wait_run_done(rig.runtime, space["id"])
    painted = _painted(rig.store, space["id"])
    assert "DENIED: unknown memory scope 'global'" in painted
    assert "Could not." in painted


# ---- resume -------------------------------------------------------------


class _Hang:
    """Queue sentinel: the model call never returns, like a process mid-request."""


class HangingLLM(FakeLLM):
    def __init__(self) -> None:
        super().__init__()
        self.hung = asyncio.Event()

    async def __call__(self, model: str, messages: list[dict[str, Any]], **kw: Any) -> LLMResult:
        head = str(messages[0].get("content", "")) if messages else ""
        queue = self.manager if head.startswith("You are the Manager") else self.teammate
        if queue and isinstance(queue[0], _Hang):
            self.calls.append({"model": model, "messages": messages, "tools": kw.get("tools")})
            self.hung.set()
            await asyncio.Event().wait()
        return await super().__call__(model, messages, **kw)


def _second_process(rig: Any) -> tuple[CrewRuntime, FakeLLM, CrewStore]:
    """A fresh store + runtime on the same data dir, as after a restart."""
    store = CrewStore(rig.settings.db_path)
    mcp = MCPManager(rig.settings.mcp_config_path, master_on=False)
    llm = FakeLLM()
    rt = CrewRuntime(store, EventBus(), rig.settings, mcp, FakeBridge(), llm_chat=llm)
    return rt, llm, store


async def _abandon(runtime: CrewRuntime) -> None:
    """Drop the first process's tasks without letting them write a status.

    A SIGKILL runs no ``finally``; cancelling would. So the tasks are left
    hanging until the test's assertions are done, then cancelled with the
    store already closed underneath them.
    """
    for ctx in list(runtime._runs.values()):
        for task in list(ctx.tasks):
            task.cancel()


async def test_killed_run_resumes_from_last_completed_tool_step(rig) -> None:
    hanging = HangingLLM()
    first = CrewRuntime(
        rig.store, rig.bus, rig.settings, rig.mcp, rig.bridge, llm_chat=hanging
    )
    space = rig.store.create_space("Resume")
    hanging.manager.extend(
        [
            LLMResult(tool_calls=[_tc("c1", "ws_write", path="step1.txt", content="one")]),
            LLMResult(tool_calls=[_tc("c2", "ws_write", path="step2.txt", content="two")]),
            _Hang(),  # type: ignore[list-item]
        ]
    )
    started = await first.on_user_message(space["id"], "write two files then report")
    run_id = started["run_id"]
    await asyncio.wait_for(hanging.hung.wait(), timeout=5)

    # "kill": the run row still says running, two tool steps are checkpointed
    assert rig.store.get_run(run_id)["status"] == "running"
    steps = rig.store.list_run_steps(run_id)
    assert [(s["kind"], s["tool_call_id"]) for s in steps] == [
        ("call", ""),
        ("result", "c1"),
        ("call", ""),
        ("result", "c2"),
    ]

    second, llm2, store2 = _second_process(rig)
    llm2.manager.append(LLMResult(text="Both files are written: step1.txt and step2.txt."))
    resumed = second.resume_interrupted()
    assert resumed == [
        {"run_id": run_id, "resumed": True, "from_step": 2, "kept_tool_calls": 2, "woken": []}
    ]
    await wait_run_done(second, space["id"])

    # the model after the restart saw both finished tool results; nothing re-ran
    prompt = llm2.calls[0]["messages"]
    tool_turns = [m for m in prompt if m.get("role") == "tool"]
    assert [m["tool_call_id"] for m in tool_turns] == ["c1", "c2"]
    assert "wrote step1.txt" in tool_turns[0]["content"]
    assert len(llm2.calls) == 1

    msgs = store2.list_messages(space["id"])
    writes = [m for m in msgs if m["role"] == "tool" and m["meta"]["tool"] == "ws_write"]
    assert len(writes) == 2  # once each, before the kill
    assert any(
        m["role"] == "system" and "resumed after a restart from step 2" in m["content"]
        for m in msgs
    )
    assert msgs[-1]["role"] == "assistant"
    assert msgs[-1]["content"] == "Both files are written: step1.txt and step2.txt."
    run = store2.get_run(run_id)
    assert run["status"] == "done"
    assert run["stats"]["resumes"] == 1
    assert run["stats"]["llm_calls"] == 3  # 2 before the kill + 1 after
    await _abandon(first)


async def test_an_orderly_stop_leaves_the_answer_to_be_finished_after_it(rig) -> None:
    """A deploy stops the service with SIGTERM. The question asked just before it was never answered
    and nothing said so: the stop marked the run cancelled, and only running ones are picked up."""
    hanging = HangingLLM()
    first = CrewRuntime(rig.store, rig.bus, rig.settings, rig.mcp, rig.bridge, llm_chat=hanging)
    space = rig.store.create_space("Deploy")
    hanging.manager.append(_Hang())  # type: ignore[arg-type]
    run_id = (await first.on_user_message(space["id"], "who owes us the most?"))["run_id"]
    await asyncio.wait_for(hanging.hung.wait(), timeout=5)

    await first.shutdown()
    await asyncio.sleep(0.05)  # as the rest of a shutdown does, which lets a cancelled run write its end

    second, llm2, store2 = _second_process(rig)
    llm2.manager.append(LLMResult(text="Serimelur, RM 18,450."))
    assert [r["resumed"] for r in second.resume_interrupted()] == [True]
    await wait_run_done(second, space["id"])
    assert store2.list_messages(space["id"])[-1]["content"] == "Serimelur, RM 18,450."
    assert store2.get_run(run_id)["status"] == "done"


async def test_kill_inside_a_batch_reruns_only_the_unfinished_calls(rig) -> None:
    space = rig.store.create_space("Batch")
    first = CrewRuntime(
        rig.store, rig.bus, rig.settings, rig.mcp, rig.bridge, llm_chat=FakeLLM()
    )
    real_execute = first._execute_tool
    hung = asyncio.Event()

    async def execute(ctx: Any, row: Any, tc: ToolCall, *, is_manager: bool) -> str:
        if tc.id == "b2":
            hung.set()
            await asyncio.Event().wait()
        return await real_execute(ctx, row, tc, is_manager=is_manager)

    first._execute_tool = execute  # type: ignore[method-assign]
    first._llm.manager.append(  # type: ignore[attr-defined]
        LLMResult(
            tool_calls=[
                _tc("b1", "ws_write", path="a.txt", content="A"),
                _tc("b2", "ws_write", path="b.txt", content="B"),
            ]
        )
    )
    run_id = (await first.on_user_message(space["id"], "write a and b"))["run_id"]
    await asyncio.wait_for(hung.wait(), timeout=5)

    second, llm2, store2 = _second_process(rig)
    llm2.manager.append(LLMResult(text="a and b written."))
    second.resume_interrupted()
    await wait_run_done(second, space["id"])

    writes = [
        m["meta"]["args"]["path"]
        for m in store2.list_messages(space["id"])
        if m["role"] == "tool" and m["meta"]["tool"] == "ws_write"
    ]
    assert writes == ["a.txt", "b.txt"]  # b1 kept, only b2 ran after the restart
    prompt = llm2.calls[0]["messages"]
    assert [m["tool_call_id"] for m in prompt if m.get("role") == "tool"] == ["b1", "b2"]
    assert store2.list_messages(space["id"])[-1]["content"] == "a and b written."
    assert store2.get_run(run_id)["status"] == "done"
    await _abandon(first)


async def test_a_run_that_keeps_dying_is_failed_with_its_reason(rig) -> None:
    space = rig.store.create_space("Loop")
    run = rig.store.create_run(space["id"])
    rig.store.update_run(run["id"], stats={"resumes": runtime_mod.MAX_RUN_RESUMES})
    out = rig.runtime.resume_interrupted()
    assert out[0]["resumed"] is False
    assert rig.store.get_run(run["id"])["status"] == "failed"
    painted = _painted(rig.store, space["id"])
    assert "not resumed: it was already resumed 2 time(s) and died again" in painted
    assert rig.llm.calls == []


async def test_resume_can_be_switched_off(rig, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_RESUME_RUNS", "0")
    space = rig.store.create_space("Off")
    run = rig.store.create_run(space["id"])
    rig.runtime.resume_interrupted()
    assert rig.store.get_run(run["id"])["status"] == "failed"
    assert "resume is off (CREW_RESUME_RUNS=0)" in _painted(rig.store, space["id"])
    assert rig.llm.calls == []


async def test_a_run_that_is_given_up_leaves_nobody_working(
    rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    from CortexOS.crew import life

    monkeypatch.setenv("CREW_RESUME_RUNS", "0")
    space = rig.store.create_space("Off")
    run = rig.store.create_run(space["id"])
    scout = rig.store.upsert_agent(space["id"], "Scout")
    rig.store.set_agent_status(scout["id"], life.STATUS_ACTIVE)
    waiter = rig.store.upsert_agent(space["id"], "Waiter")
    rig.store.set_agent_status(waiter["id"], life.STATUS_WAITING)
    out = rig.runtime.resume_interrupted()
    assert out[0]["resumed"] is False
    assert rig.store.get_run(run["id"])["status"] == "failed"
    for name in ("Scout", "Waiter"):
        row = rig.store.get_agent_by_name(space["id"], name)
        assert row is not None
        assert life.canonical_status(row.get("status")) not in life.WORKING
        assert life.hud_chip(row)["busy"] is False


async def test_a_stale_run_is_not_revived(rig) -> None:
    space = rig.store.create_space("Old")
    run = rig.store.create_run(space["id"])
    with rig.store._lock:
        rig.store._db.execute(
            "UPDATE runs SET started_at = ? WHERE id = ?",
            ("2026-01-01T00:00:00+00:00", run["id"]),
        )
        rig.store._db.commit()
    out = rig.runtime.resume_interrupted()
    assert out[0]["resumed"] is False
    assert rig.store.get_run(run["id"])["status"] == "failed"
    assert "started more than 24 h ago" in _painted(rig.store, space["id"])
    assert rig.llm.calls == []


async def test_finished_runs_are_left_alone(rig) -> None:
    space = rig.store.create_space("Done")
    rig.llm.manager.append(LLMResult(text="hi"))
    await rig.runtime.on_user_message(space["id"], "hello")
    await wait_run_done(rig.runtime, space["id"])
    assert rig.runtime.resume_interrupted() == []
