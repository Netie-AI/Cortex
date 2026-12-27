"""An answer that ends at its length limit is not finished.

On 27 Dec 2026 a helper wrote a table of 143 invoices. Its answer was cut off at 4,096 tokens, in the middle of the call, and the
file was saved with 0 bytes. It tried five times, until the job had used its limit: "This was too much work for one helper."
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from CortexOS.crew import llm, openvault, runtime
from CortexOS.crew.llm import LLMResult, ToolCall
from CortexOS.crew.workspace import workspace_for
from tests.test_crew.conftest import wait_run_done


def write(call: str, **args: Any) -> ToolCall:
    return ToolCall(id=call, name="ws_write", args=args)


async def ask(rig: Any, monkeypatch: pytest.MonkeyPatch, *answers: LLMResult) -> tuple[str, list[str]]:
    """What the person reads at the end, and what the model was told by its tools."""
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    space = rig.store.create_space("Sales")["id"]
    rig.llm.manager += answers
    await rig.runtime.on_user_message(space, "a table of who owes us")
    await wait_run_done(rig.runtime, space)
    rig.space = space
    return rig.store.list_messages(space)[-1]["content"], [m["content"] for m in rig.llm.calls[-1]["messages"] if m["role"] == "tool"]


@pytest.mark.asyncio
async def test_half_a_call_is_not_run(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    said, told = await ask(
        rig, monkeypatch,
        LLMResult(tool_calls=[write("1", path="owed.csv")], finish_reason="length"),
        LLMResult(tool_calls=[write("2", path="owed.csv", content="customer,owed\n")], finish_reason="tool_calls"),
        LLMResult(text="Saved.", finish_reason="stop"),
    )
    assert said == "Saved." and told[0] == runtime.CUT_CALL and told[1].startswith("wrote owed.csv (14 bytes)")
    assert (workspace_for(rig.settings.data_dir, rig.space).root / "owed.csv").read_text("utf-8") == "customer,owed\n"


@pytest.mark.asyncio
async def test_a_call_without_what_it_needs_is_not_run(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Also when nobody said that it was cut off, or when it was no JSON."""
    _said, told = await ask(rig, monkeypatch, LLMResult(tool_calls=[write("1", path="owed.csv"), write("2")]), LLMResult(text="I could not save it."))
    assert told == [f"NOT RUN: {what} is missing, so nothing was done. Call it again with everything it needs." for what in ("content", "path, content")]
    assert not list(workspace_for(rig.settings.data_dir, rig.space).root.rglob("*.csv"))


@pytest.mark.asyncio
async def test_a_long_answer_is_read_whole(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    said, _told = await ask(
        rig, monkeypatch,
        LLMResult(text="Tembusu owes the mo", finish_reason="length"),
        LLMResult(text="st. Seri Melur is the ", finish_reason="length"),
        LLMResult(text="latest.", finish_reason="stop"),
    )
    assert said == "Tembusu owes the most. Seri Melur is the latest."
    assert [m["content"] for m in rig.llm.calls[1]["messages"][-2:]] == ["Tembusu owes the mo", runtime.CUT_WORDS]


@pytest.mark.asyncio
async def test_what_was_begun_before_a_tool_is_not_the_answer(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    said, _told = await ask(
        rig, monkeypatch,
        LLMResult(text="I will first look at", finish_reason="length"),
        LLMResult(text=" the files.", tool_calls=[ToolCall(id="1", name="ws_ls", args={})], finish_reason="tool_calls"),
        LLMResult(text="There are none.", finish_reason="stop"),
    )
    assert said == "There are none."


@pytest.mark.asyncio
async def test_a_model_that_never_ends_is_stopped(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    said, _told = await ask(rig, monkeypatch, *[LLMResult(text=f"{n} ", finish_reason="length") for n in range(20)])
    assert said == "0 1 2 3 4" and len(rig.llm.calls) == runtime.CUT_MOST + 1


def test_openvault_says_that_it_was_cut_off_and_is_asked_for_enough(armed_openvault: Any) -> None:
    armed_openvault.reply("Tembusu owes the mo")
    armed_openvault.replies[0][1]["choices"][0]["finish_reason"] = "length"
    got = asyncio.run(llm.chat("openvault/auto", [{"role": "user", "content": "who owes?"}]))
    assert got.finish_reason == "length" and armed_openvault.chat_calls[0]["body"]["max_tokens"] == llm.OUT_TOKENS
    assert openvault.chat.__kwdefaults__["max_tokens"] <= llm.OUT_TOKENS
