"""A blank turn is asked again, then said out loud; a cut tool result says it was cut."""

from __future__ import annotations

import pytest

from CortexOS.crew.llm import LLMResult, ToolCall

from .conftest import wait_run_done

pytestmark = pytest.mark.asyncio


async def _run(rig, text: str) -> str:
    space = rig.store.create_space("s")["id"]
    await rig.runtime.on_user_message(space, text)
    await wait_run_done(rig.runtime, space)
    return [m["content"] for m in rig.store.list_messages(space) if m["role"] == "assistant"][-1]


async def test_a_blank_turn_is_asked_once_more(rig) -> None:
    rig.llm.manager = [LLMResult(text="", model="m"), LLMResult(text="November sales were 12.", model="m")]
    assert await _run(rig, "sales?") == "November sales were 12."
    assert len(rig.llm.calls) == 2


async def test_two_blank_turns_say_so(rig) -> None:
    rig.llm.manager = [LLMResult(text=" ", model="m"), LLMResult(text="", model="m")]
    said = await _run(rig, "sales?")
    assert "did not give an answer" in said
    assert len(rig.llm.calls) == 2


async def test_a_long_tool_result_says_it_was_cut(rig) -> None:
    rig.llm.manager = [
        LLMResult(text="", model="m", tool_calls=[ToolCall(id="1", name="ws_write", args={"path": "a.txt", "content": "x" * 12000})]),
        LLMResult(text="", model="m", tool_calls=[ToolCall(id="2", name="ws_read", args={"path": "a.txt"})]),
        LLMResult(text="done", model="m"),
    ]
    assert await _run(rig, "go") == "done"
    seen = [m for m in rig.llm.calls[-1]["messages"] if m.get("role") == "tool"][-1]["content"]
    assert len(seen) <= 8000 and "cut here" in seen[-200:]
