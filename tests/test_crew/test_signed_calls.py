"""Some models want back what they sent beside a call for a tool.

Gemini 3 signs its calls and refuses the whole conversation (HTTP 400) when that signature does not come back, also when another
model made the call. Other providers refuse a word that they do not know. OpenVault picks the model for each turn and stops at a
400, so every chat in which a helper used a tool broke off there. The refusals here are the ones of the live OpenVault of 27 Dec 2026.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest

from CortexOS.crew import llm, openvault, runtime, secret_mask
from CortexOS.crew.llm import LLMError, LLMResult, ToolCall
from tests.test_crew.conftest import wait_run_done

SIGNED = {"google": {"thought_signature": "ErcBCrQBAVjVB3vIYukgK7X+aK1NCudqs0lPW6VssCstbJXNLILgb+eHuSguaY8E"}}
CALL = {"id": "call_1", "type": "function", "function": {"name": "memory_recall", "arguments": '{"query": "who owes us"}'}}
REFUSED = (400, {"error": {"message": "request rejected by upstream (non-retryable)", "type": "openvault_non_retryable"}})


def talk(**more: Any) -> list[dict[str, Any]]:
    """A conversation in which one tool was used. ``more`` stands beside the call."""
    return [
        {"role": "user", "content": "Who owes us money?"},
        {"role": "assistant", "content": "", "tool_calls": [{**CALL, **more}, {**CALL, "id": "call_2"}]},
        {"role": "tool", "tool_call_id": "call_1", "content": "RM 18,450"},
        {"role": "tool", "tool_call_id": "call_2", "content": "RM 7,320"},
    ]


def firsts(body: dict[str, Any]) -> list[Any]:
    """What stands beside the first call of each answer that is sent back."""
    return [m["tool_calls"][0].get("extra_content") for m in body["messages"] if m.get("tool_calls")]


def marked(body: dict[str, Any] | None) -> list[int]:
    """The places of the messages with a mark: all up to there is to be kept for the next step."""
    return [n for n, m in enumerate((body or {}).get("messages") or []) if "cache_control" in m]


@pytest.fixture()
def picky(armed_openvault: Any, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """OpenVault with one model behind it: ``claude`` takes all, ``gemini`` wants its signature, ``google`` wants it and refuses a mark for what is
    to be kept, and ``strict`` refuses every word that it does not know."""
    from CortexOS.integrations import freeroute, openvault_client

    now = SimpleNamespace(model="gemini", vault=armed_openvault)

    def send(method: str, path: str, *, body: Any = None, **how: Any) -> Any:
        beside = firsts(body) if path == "/v1/chat/completions" else []
        wants = now.model in {"gemini", "google"} and None in beside
        if wants or (now.model in {"google", "strict"} and marked(body)) or (now.model == "strict" and any(beside)):
            armed_openvault.calls.append({"path": path, "body": dict(body), "headers": {}})
            return REFUSED
        return armed_openvault(method, path, body=body, **how)

    monkeypatch.setattr(openvault_client, "request_json", send)
    freeroute.reset()
    return now


def test_a_job_with_a_tool_in_it_ends_with_an_answer(picky: Any, rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_MODEL", "openvault/auto")
    monkeypatch.setenv("CREW_OPENVAULT", "1")  # ``rig`` had switched it off
    monkeypatch.setattr(openvault, "list_vault_keys", lambda **_: [])  # the page of the keys, not the way to a model
    rig.runtime._llm = llm.chat
    picky.vault.reply(tool_calls=[{**CALL, "extra_content": SIGNED}])
    picky.vault.reply("Restoran Seri Melur owes RM 18,450.")

    async def ask() -> str:
        space = rig.store.create_space("HQ")
        await rig.runtime.on_user_message(space["id"], "Who owes us money?")
        await wait_run_done(rig.runtime, space["id"])
        return space["id"]

    said = rig.store.list_messages(asyncio.run(ask()))[-1]
    assert (said["role"], said["content"]) == ("assistant", "Restoran Seri Melur owes RM 18,450.")
    assert [firsts(c["body"]) for c in picky.vault.chat_calls] == [[], [SIGNED]], "the very signature it came with"
    kept = [s["payload"] for s in rig.store.list_run_steps(rig.store.list_runs(said["space_id"])[0]["id"]) if s["kind"] == "call"]
    again: list[dict[str, Any]] = []
    runtime._replay_steps(again, [{"kind": "call", "step": 1, "payload": json.loads(json.dumps(kept[0]))}])
    assert firsts({"messages": again}) == [SIGNED], "a restart in the middle does not lose it"


def test_a_call_that_another_model_made_is_no_reason_to_stop(picky: Any) -> None:
    before = talk()
    picky.vault.reply("RM 25,770 in all.")
    assert asyncio.run(openvault.chat(before, tools=[], model="auto")).text == "RM 25,770 in all."
    (sent,) = [c["body"] for c in picky.vault.chat_calls]
    assert firsts(sent) == [llm.UNSIGNED] and "extra_content" not in sent["messages"][1]["tool_calls"][1]
    assert before == talk(), "the conversation itself stays as it is"


def test_a_model_that_knows_no_signatures_is_asked_without_them(picky: Any) -> None:
    picky.model = "strict"
    picky.vault.reply("RM 25,770 in all.")
    assert asyncio.run(openvault.chat(talk(extra_content=SIGNED), model="auto")).text == "RM 25,770 in all."
    assert [firsts(c["body"]) for c in picky.vault.chat_calls] == [[SIGNED], [None]]


RULES = {"role": "system", "content": "You help.", "cache_control": {"type": "ephemeral"}}
OWED = [{"type": "function", "function": {"name": "memory_recall", "description": "notes", "parameters": {"type": "object", "properties": {}}}}]


@pytest.mark.parametrize(("model", "marks"), [("claude", [[0, 4]]), ("gemini", [[0, 4]]), ("google", [[0, 4], []]), ("strict", [[0, 4], [], []])])
def test_each_model_gets_the_form_that_it_takes(picky: Any, model: str, marks: list[list[int]]) -> None:
    """What stands before the last message costs a tenth in the next step when it is marked (Anthropic). On 27 Dec 2026 a chat with one tool
    paid all of it again seven times. The way to Google refuses that mark, and Cerebras the signature as well."""
    picky.model, before = model, [RULES, *talk()]
    picky.vault.reply("RM 25,770 in all.")
    assert asyncio.run(openvault.chat(before, tools=OWED, model="auto")).text == "RM 25,770 in all."
    assert [marked(c["body"]) for c in picky.vault.chat_calls] == marks
    assert before == [RULES, *talk()], "the conversation itself stays as it is"


def test_the_first_step_is_not_lost_to_a_mark_either(picky: Any) -> None:
    picky.model = "strict"
    picky.vault.reply("Hello.")
    assert asyncio.run(openvault.chat([RULES, {"role": "user", "content": "hello"}], tools=OWED, model="auto")).text == "Hello."
    assert [marked(c["body"]) for c in picky.vault.chat_calls] == [[0, 1], []]


def test_what_has_no_next_step_is_not_marked(picky: Any) -> None:
    picky.vault.reply("A plan.")
    asyncio.run(openvault.chat([RULES, {"role": "user", "content": "plan it"}], model="auto"))
    assert [marked(c["body"]) for c in picky.vault.chat_calls] == [[0]]


def test_what_is_refused_for_another_reason_is_not_asked_over_and_over(picky: Any) -> None:
    for conversation, times in (([{"role": "user", "content": "hello"}], 1), (talk(extra_content=SIGNED), 2), ([RULES, *talk()], 3)):
        picky.vault.calls.clear()
        for _ in range(3):
            picky.vault.replies.append(REFUSED)
        with pytest.raises(LLMError, match="HTTP 400"):
            asyncio.run(openvault.chat(conversation, model="auto"))
        assert len(picky.vault.chat_calls) == times
        picky.vault.replies.clear()


def test_a_signature_is_not_taken_for_a_secret() -> None:
    odd = "sk-" + "Zq8vN2kR7tY4wP1mX6cB9dF3" * 2
    sent = secret_mask._for_a_model([{"role": "user", "content": f"key {odd}"}, *talk(extra_content={"google": {"thought_signature": odd}})])
    assert odd not in sent[0]["content"] and firsts({"messages": sent}) == [{"google": {"thought_signature": odd}}]


@pytest.mark.parametrize("streamed", [False, True])
def test_a_provider_without_openvault_gets_its_signature_back_too(monkeypatch: pytest.MonkeyPatch, streamed: bool) -> None:
    """A gateway with an address of its own, such as the one of the guest trial. Who never signed is told nothing about it."""
    monkeypatch.setenv("CREW_DEMO_DIRECT", "1")
    asked: list[list[dict[str, Any]]] = []
    call = SimpleNamespace(id="call_1", index=0, function=SimpleNamespace(name="memory_recall", arguments="{}"), extra_content=SIGNED)

    async def complete(**how: Any) -> Any:
        asked.append(how["messages"])
        part = SimpleNamespace(content="", tool_calls=[call])
        choice = SimpleNamespace(message=part, delta=part, finish_reason="tool_calls")

        async def chunks() -> Any:
            yield SimpleNamespace(choices=[choice], usage=None)

        return chunks() if how.get("stream") else SimpleNamespace(choices=[choice], usage=None)

    monkeypatch.setattr(llm, "_litellm", lambda: SimpleNamespace(acompletion=complete))

    async def heard(_text: str) -> None:
        return None

    def ask(messages: list[dict[str, Any]]) -> LLMResult:
        return asyncio.run(llm.chat("openai/reason", messages, api_base="http://127.0.0.1:1/v1", stream_cb=heard if streamed else None))

    got = ask(talk())
    assert asked[-1] == talk() and got.tool_calls == [ToolCall("call_1", "memory_recall", {}, SIGNED)]
    ask([*talk(), llm.said(got)])
    assert firsts({"messages": asked[-1]}) == [llm.UNSIGNED, SIGNED]
