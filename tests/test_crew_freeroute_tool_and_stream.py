"""PATH_FREEROUTE must forward forced ``tool`` and ``stream_cb``.

Live eval on main dropped both: ``crew_llm.chat(..., tool="emit_verdict")``
sent ``tool_choice: auto`` (plain text, ``tool_calls=0``) and
``stream_cb`` was never invoked (``chunks_received=0``). The direct litellm
path already forwarded both. Sonnet 5.6 / Opus 5.6 then 400 on forced
``tool_choice``; FreeRoute retries once without the force.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from CortexOS.crew import llm as crew_llm
from CortexOS.crew.llm import LLMError

MESSAGES = [{"role": "user", "content": "Give the verdict."}]
EMIT_VERDICT = {
    "type": "function",
    "function": {
        "name": "emit_verdict",
        "description": "Emit the verdict",
        "parameters": {"type": "object", "properties": {}},
    },
}
FORCED_TOOL_CHOICE = {"type": "function", "function": {"name": "emit_verdict"}}
ANTHROPIC_TOOL_CHOICE_400 = (
    'tool_choice: type "tool" and "any" are not supported for this model'
)


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_forced_tool_sends_openai_tool_choice_on_openvault_body(armed_openvault) -> None:
    armed_openvault.reply(
        "",
        model="openai/gpt-oss-120b",
        tool_calls=[
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "emit_verdict", "arguments": "{}"},
            }
        ],
    )

    result = _run(
        crew_llm.chat(
            "openvault/openai/gpt-oss-120b",
            MESSAGES,
            tools=[EMIT_VERDICT],
            tool="emit_verdict",
        )
    )

    sent = armed_openvault.chat_calls[-1]["body"]
    assert sent["tool_choice"] == FORCED_TOOL_CHOICE
    assert sent["tools"] == [EMIT_VERDICT]
    assert [c.name for c in result.tool_calls] == ["emit_verdict"]


def test_tools_without_forced_tool_still_send_auto(armed_openvault) -> None:
    armed_openvault.reply("plain text", model="openai/gpt-oss-120b")

    _run(
        crew_llm.chat(
            "openvault/openai/gpt-oss-120b",
            MESSAGES,
            tools=[EMIT_VERDICT],
        )
    )

    sent = armed_openvault.chat_calls[-1]["body"]
    assert sent["tool_choice"] == "auto"
    assert sent["tools"] == [EMIT_VERDICT]


def test_stream_cb_receives_nonempty_text_on_freeroute(armed_openvault) -> None:
    chunks: list[str] = []

    async def cb(text: str) -> None:
        chunks.append(text)

    armed_openvault.reply("The verdict is ready.", model="openai/gpt-oss-120b")

    result = _run(
        crew_llm.chat(
            "openvault/openai/gpt-oss-120b",
            MESSAGES,
            stream_cb=cb,
        )
    )

    assert result.text == "The verdict is ready."
    assert chunks
    assert "".join(chunks) == "The verdict is ready."
    assert any(chunk.strip() for chunk in chunks)


def test_unsupported_tool_choice_400_retries_without_force(armed_openvault) -> None:
    armed_openvault.reply(
        status=400,
        error_type="invalid_request_error",
        message=ANTHROPIC_TOOL_CHOICE_400,
    )
    armed_openvault.reply(
        "",
        model="claude-sonnet-4-6",
        tool_calls=[
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "emit_verdict", "arguments": "{}"},
            }
        ],
    )

    result = _run(
        crew_llm.chat(
            "openvault/claude-sonnet-4-6",
            MESSAGES,
            tools=[EMIT_VERDICT],
            tool="emit_verdict",
        )
    )

    bodies = [c["body"] for c in armed_openvault.chat_calls]
    assert len(bodies) == 2
    assert bodies[0]["tool_choice"] == FORCED_TOOL_CHOICE
    assert bodies[1]["tool_choice"] == "auto"
    assert [c.name for c in result.tool_calls] == ["emit_verdict"]


def test_other_400_does_not_retry_forced_tool(armed_openvault) -> None:
    armed_openvault.reply(
        status=400,
        error_type="invalid_request_error",
        message="messages: text content cannot be empty",
    )

    with pytest.raises(LLMError) as err:
        _run(
            crew_llm.chat(
                "openvault/openai/gpt-oss-120b",
                MESSAGES,
                tools=[EMIT_VERDICT],
                tool="emit_verdict",
            )
        )

    assert len(armed_openvault.chat_calls) == 1
    assert armed_openvault.chat_calls[0]["body"]["tool_choice"] == FORCED_TOOL_CHOICE
    assert "tool_choice is not supported" not in str(err.value)
