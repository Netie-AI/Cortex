"""An answer that ends at its length limit is not finished.

On 27 Dec 2026 a helper wrote a table of 143 invoices. Its answer was cut off at 4,096 tokens, in the middle of the call, and the
file was saved with 0 bytes. It tried five times, until the job had used its limit: "This was too much work for one helper."
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from CortexOS.crew import cut_off, llm, openvault
from CortexOS.crew.llm import LLMError, LLMResult, ToolCall
from CortexOS.crew.workspace import workspace_for
from CortexOS.integrations import freeroute
from tests.test_crew.conftest import wait_run_done

LOOK = [{"type": "function", "function": {"name": "ws_ls", "parameters": {"type": "object", "properties": {}}}}]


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
    assert said == "Saved." and told[0] == cut_off.CALL and told[1].startswith("wrote owed.csv (14 bytes)")
    assert (workspace_for(rig.settings.data_dir, rig.space).root / "owed.csv").read_text("utf-8") == "customer,owed\n"


@pytest.mark.asyncio
async def test_half_a_call_is_never_run(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The fifth one in a row was run. A provider had closed it, so it looked like a whole call, and the file ended in the middle of a name."""
    half = [LLMResult(text="I save it.", tool_calls=[write(str(n), path="owed.csv", content="customer,owed\nSeri,10\nTemb")], finish_reason="length") for n in range(9)]
    said, told = await ask(rig, monkeypatch, *half)
    assert said == cut_off.GAVE_UP and told == [cut_off.CALL] * cut_off.MOST and len(rig.llm.calls) == cut_off.MOST + 1
    assert not list(workspace_for(rig.settings.data_dir, rig.space).root.rglob("*.csv"))


@pytest.mark.asyncio
async def test_only_what_is_cut_off_in_a_row_counts(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A helper with a lot to write goes on for as long as it gets on."""
    pairs = [[LLMResult(tool_calls=[write(f"{n}a", path=f"{n}.md")], finish_reason="length"), LLMResult(tool_calls=[write(f"{n}b", path=f"{n}.md", content=f"part {n}")])] for n in range(cut_off.MOST + 1)]
    said, told = await ask(rig, monkeypatch, *[one for pair in pairs for one in pair], LLMResult(text="All parts are there."))
    assert said == "All parts are there." and told.count(cut_off.CALL) == cut_off.MOST + 1 == sum(t.startswith("wrote ") for t in told)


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
    assert [m["content"] for m in rig.llm.calls[1]["messages"][-2:]] == ["Tembusu owes the mo", cut_off.WORDS]


@pytest.mark.asyncio
@pytest.mark.parametrize("fails", [LLMError("OpenVault answered HTTP 500"), LLMError("FreeRoute answer unusable for crew-act")])
async def test_what_was_said_stays_when_the_rest_does_not_come(rig: Any, monkeypatch: pytest.MonkeyPatch, fails: LLMError) -> None:
    """The person read "The run failed", and the 1,300 characters before that were gone."""
    parts = [LLMResult(text="Tembusu owes the most: RM 1,200. ", finish_reason="length"), LLMResult(text="Seri owes", finish_reason="length")]
    real = rig.runtime._llm

    async def model(*args: Any, **how: Any) -> LLMResult:
        if len(rig.llm.calls) == 2:
            raise fails
        return await real(*args, **how)

    monkeypatch.setattr(rig.runtime, "_llm", model)
    said, _told = await ask(rig, monkeypatch, *parts)
    assert said == f"Tembusu owes the most: RM 1,200. Seri owes\n\n{cut_off.NOT_ALL}"
    assert [m["role"] for m in rig.store.list_messages(rig.space)] == ["user", "assistant"]


@pytest.mark.asyncio
async def test_a_first_part_stays_the_first_part(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """After a part of an answer a model used up its length by thinking. It was told to answer anew, in fewer words, and that stood
    right behind the part: "Tembusu owes the moTembusu owes the most"."""
    said, _told = await ask(rig, monkeypatch, LLMResult(text="Tembusu owes the mo", finish_reason="length"), LLMResult(text="", finish_reason="length"), LLMResult(text="st.", finish_reason="stop"))
    assert said == "Tembusu owes the most." and [m["content"] for m in rig.llm.calls[-1]["messages"][-3:]] == ["Tembusu owes the mo", cut_off.WORDS, cut_off.WORDS]


@pytest.mark.asyncio
async def test_who_begins_again_from_the_beginning_is_not_read_twice(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Some models do not go on. They write it all once more."""
    first, again = "Tembusu owes the most: RM 59. Seri", "Tembusu owes the most: RM 59. Seri owes RM 10. Ara ow"
    said, _told = await ask(rig, monkeypatch, LLMResult(text=first, finish_reason="length"), LLMResult(text=again, finish_reason="length"), LLMResult(text="es RM 7.", finish_reason="stop"))
    assert said == "Tembusu owes the most: RM 59. Seri owes RM 10. Ara owes RM 7."


@pytest.mark.asyncio
async def test_a_table_that_goes_on_under_its_first_line_again_keeps_every_row(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    head = "| Customer | Amount that is still open | Days since the invoice |\n|---|---|---|\n"
    said, _told = await ask(rig, monkeypatch, LLMResult(text=f"{head}| Tembusu | RM 59 | 12 |\n", finish_reason="length"), LLMResult(text=f"{head}| Seri | RM 10 | 40 |", finish_reason="stop"))
    assert "| Tembusu | RM 59 | 12 |" in said and "| Seri | RM 10 | 40 |" in said


HEAD = "| who | owed |\n|---|---|\n"


@pytest.mark.parametrize(
    ("parts", "right"),
    [
        (["Tembusu owes the most.\n", "Seri owes RM 10 since March.\nAra", "Seri owes RM 10 since March.\nAra owes RM 7."], "Tembusu owes the most.\nSeri owes RM 10 since March.\nAra owes RM 7."),
        (["Tembusu owes the most:\nRM 59. Seri", "Tembusu owes the most: RM 59. Seri owes RM 10."], "Tembusu owes the most: RM 59. Seri owes RM 10."),
        (["Tembusu owes the most, RM 59 since the 3rd of May. Seri", "Here is all of it:\nTembusu owes the most, RM 59 since the 3rd of May. Seri owes RM 10."], "Here is all of it:\nTembusu owes the most, RM 59 since the 3rd of May. Seri owes RM 10."),
        ([HEAD + "| Seri | 10 |\n", HEAD + "| Ara | 7 |\n", "| Mei | 5 |"], HEAD + "| Seri | 10 |\n" + HEAD + "| Ara | 7 |\n| Mei | 5 |"),
        (["Seri owes RM 10. ", "Seri owes"], "Seri owes RM 10. Seri owes"),
        (["No. ", "No. 5 is open."], "No. No. 5 is open."),
        (["1. Seri\n2. Ara\n", "3. Tan\n4. Mei\n", "5. Lim"], "1. Seri\n2. Ara\n3. Tan\n4. Mei\n5. Lim"),
    ],
    ids=["its last part again", "a blank for a new line", "a word before it", "a table under its first lines again", "less than all is new", "a few letters are no sign", "a list that goes on"],
)
def test_nobody_reads_it_twice_and_nothing_is_lost(parts: list[str], right: str) -> None:
    cut = cut_off.CutOff()
    for part in parts[:-1]:
        assert cut.goes_on(LLMResult(text=part, finish_reason="length"), [])
    assert cut.whole(LLMResult(text=parts[-1], finish_reason="stop")).text == right


@pytest.mark.asyncio
async def test_a_rest_without_a_word_is_no_rest(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    said, _told = await ask(rig, monkeypatch, LLMResult(text="Tembusu owes the mo", finish_reason="length"), LLMResult(text=" ", finish_reason="stop"))
    assert said == f"Tembusu owes the mo\n\n{cut_off.NOT_ALL}"


@pytest.mark.asyncio
async def test_the_next_question_has_its_own_times(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The first answer used up its four times. Meanwhile the person asked something else, and that answer is cut off once."""
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    space = rig.store.create_space("Sales")["id"]
    answers = [LLMResult(text=f"{n} ", finish_reason="length") for n in range(cut_off.MOST + 1)] + [LLMResult(text="Ara owes the le", finish_reason="length"), LLMResult(text="ast.")]

    async def model(*_: Any, **__: Any) -> LLMResult:
        if len(answers) == 3:
            await rig.runtime.on_user_message(space, "and who owes the least?")
        return answers.pop(0)

    monkeypatch.setattr(rig.runtime, "_llm", model)
    await rig.runtime.on_user_message(space, "a table of who owes us")
    await wait_run_done(rig.runtime, space)
    assert [m["content"] for m in rig.store.list_messages(space) if m["role"] == "assistant"] == [f"0 1 2 3 4\n\n{cut_off.NOT_ALL}", "Ara owes the least."]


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
    assert said == f"0 1 2 3 4\n\n{cut_off.NOT_ALL}" and len(rig.llm.calls) == cut_off.MOST + 1, "and what is not all of it says so"


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", ["steps", "tokens"])
async def test_what_was_said_stays_when_the_limit_of_the_job_comes(rig: Any, monkeypatch: pytest.MonkeyPatch, limit: str) -> None:
    looks = rig.settings.max_steps_per_agent - 1 if limit == "steps" else 0
    if limit == "tokens":
        allowed = iter([True, False])
        monkeypatch.setattr(rig.runtime, "_within_budget", lambda ctx: asyncio.sleep(0, next(allowed)))
    calls = [LLMResult(tool_calls=[ToolCall(id=str(n), name="ws_ls", args={})]) for n in range(looks)]
    said, _told = await ask(rig, monkeypatch, *calls, LLMResult(text="Tembusu owes the most. Seri", finish_reason="length"))
    first, not_all, why = said.split("\n\n")
    assert (first, not_all) == ("Tembusu owes the most. Seri", cut_off.NOT_ALL) and ("limit" in why or "tokens" in why)


@pytest.mark.asyncio
async def test_a_model_that_only_thinks_is_not_asked_for_ever(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """It uses its whole length to think, and says nothing. Each of these calls costs the most that one can cost."""
    said, _told = await ask(rig, monkeypatch, *[LLMResult(text="", finish_reason="length") for _ in range(30)])
    asked = [m["content"] for m in rig.llm.calls[-1]["messages"] if m["role"] == "user"]
    assert len(rig.llm.calls) <= cut_off.MOST + 3 and asked.count(cut_off.BLANK) == cut_off.MOST and said and "limit" not in said


def test_openvault_says_that_it_was_cut_off_and_is_asked_for_enough(armed_openvault: Any) -> None:
    armed_openvault.reply("Tembusu owes the mo")
    armed_openvault.replies[0][1]["choices"][0]["finish_reason"] = "length"
    got = asyncio.run(llm.chat("openvault/auto", [{"role": "user", "content": "who owes?"}]))
    assert got.finish_reason == "length" and armed_openvault.chat_calls[0]["body"]["max_tokens"] == llm.OUT_TOKENS
    assert openvault.chat.__kwdefaults__["max_tokens"] <= llm.OUT_TOKENS


@pytest.mark.parametrize(("model", "asked"), [("openai/gpt-4-turbo", 4096), ("gemini/gemini-2.5-flash", llm.OUT_TOKENS), ("openai/nobody-knows-it", llm.OUT_TOKENS)])
def test_a_provider_without_openvault_is_asked_for_what_it_can_give(monkeypatch: pytest.MonkeyPatch, model: str, asked: int) -> None:
    monkeypatch.setenv("CREW_DEMO_DIRECT", "1")
    seen: list[int] = []

    async def complete(**how: Any) -> Any:
        seen.append(how["max_tokens"])
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="Tembusu.", tool_calls=None), finish_reason="stop")], usage=None)

    known = {"gpt-4-turbo": {"max_output_tokens": 4096}, "gemini/gemini-2.5-flash": {"max_output_tokens": 65535}}
    monkeypatch.setattr(llm, "_litellm", lambda: SimpleNamespace(acompletion=complete, model_cost=known))
    assert asyncio.run(llm.chat(model, [{"role": "user", "content": "who owes?"}])).text == "Tembusu." and seen == [asked]


def test_openvault_says_that_an_answer_was_used_up_by_thinking(armed_openvault: Any) -> None:
    """That came as an error, so nobody told the model to answer in fewer words, and the job ended there. Who asks only once has to
    know that there is no answer, so for them it stays one."""
    for finish in ("length", "length", "stop"):
        armed_openvault.reply("")
        armed_openvault.replies[-1][1]["choices"][0]["finish_reason"] = finish
    got = asyncio.run(llm.chat("openvault/auto", [{"role": "user", "content": "who owes?"}], tools=LOOK))
    assert (got.text, got.tool_calls, got.finish_reason) == ("", [], "length")
    for tools in (None, LOOK):
        with pytest.raises(LLMError, match="unusable"):
            asyncio.run(llm.chat("openvault/auto", [{"role": "user", "content": "who owes?"}], tools=tools))


@pytest.mark.parametrize("finish", ["stop", "length"])
def test_what_was_not_made_on_this_computer_stays_refused(armed_openvault: Any, monkeypatch: pytest.MonkeyPatch, finish: str) -> None:
    """Whoever keeps everything on this computer was asked six times more, and each time the talk went out."""
    monkeypatch.setenv(freeroute.LOCAL_ONLY_ENV, "1")
    here = armed_openvault.hop("ollama", 5) | {"served_local": True}
    armed_openvault.hops.insert(0, here)
    armed_openvault.catalogue["ollama"] = ["qwen3:8b"]
    armed_openvault.reply("Tembusu owes RM 59", model="openai/gpt-oss-120b")
    armed_openvault.replies[-1][1].update({"served_provider": "groq", "served_model": "openai/gpt-oss-120b", "served_local": False})
    armed_openvault.replies[-1][1]["choices"][0]["finish_reason"] = finish
    with pytest.raises(LLMError, match="did not serve locally"):
        asyncio.run(llm.chat("openvault/auto", [{"role": "user", "content": "who owes?"}], tools=LOOK))
    assert len(armed_openvault.chat_calls) == 1


@pytest.mark.parametrize("tools", [None, LOOK])
def test_a_model_that_gives_only_short_answers_is_asked_for_one(armed_openvault: Any, tools: Any) -> None:
    """Its provider refuses a call that asks for more than the model can give, and OpenVault goes to no other model after that."""

    def answer(method: str, path: str, *, body: Any = None, **how: Any) -> Any:
        if path != "/v1/chat/completions" or body["max_tokens"] <= 4096:
            return real(method, path, body=body, **how)
        seen.append(body["max_tokens"])
        return 400, {"error": {"message": "max_tokens is too large: 8192. This model supports at most 4096 completion tokens"}}

    from CortexOS.integrations import openvault_client

    real, seen = openvault_client.request_json, []
    armed_openvault.reply("Tembusu.")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(openvault_client, "request_json", answer)
        got = asyncio.run(llm.chat("openvault/auto", [{"role": "user", "content": "who owes?"}], tools=tools))
    assert got.text == "Tembusu." and seen and set(seen) == {llm.OUT_TOKENS}
