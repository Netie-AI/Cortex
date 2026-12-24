"""DeepSeek with tools, on both ways to a model, and what a person reads when it does not answer.

The model is ``tests/stand_in_model.py`` with DeepSeek's own strictness: it thinks unless told not to,
and a request with tools that leaves out earlier ``reasoning_content`` is a 400
(https://api-docs.deepseek.com/guides/thinking_mode/). The direct way really goes over HTTP on this
computer. The way through OpenVault stops at its HTTP answer, which is made here.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from CortexOS.crew import llm, model_words, team_room
from CortexOS.crew.runtime import _replay_steps
from CortexOS.integrations import freeroute as core
from tests import stand_in_model as stand_in
from tests.stand_in_model import MODEL_ID, SECRET_THOUGHT, StandIn
from tests.test_crew.test_provider_seam import OV, OV_STATUS

pytest_plugins = ["tests.test_crew.conftest"]
# ``ov_http`` and ``seam_env`` are fixtures of the seam's own tests.
from tests.test_crew.test_provider_seam import ov_http, seam_env  # noqa: E402, F401

FLASH = "deepseek/deepseek-flash"
TOOLS = [
    {"type": "function", "function": {"name": n, "description": n, "parameters": {"type": "object", "properties": {k: {"type": "string"} for k in keys}}}}
    for n, keys in {"ws_ls": ["path"], "ws_write": ["path", "content"], "table_calc": ["sql"]}.items()
]
ASK = [{"role": "user", "content": "What is the total by region?"}]
#: A second step as Crew sends it: the earlier turn has its tool call and nothing of what the model thought.
SECOND = [
    *ASK,
    {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "ws_ls", "arguments": "{}"}}]},
    {"role": "tool", "tool_call_id": "c1", "content": "file\tsales.csv\t99"},
]


@pytest.fixture()
def direct(seam_env: pytest.MonkeyPatch) -> pytest.MonkeyPatch:  # noqa: F811
    seam_env.setenv(llm.DEMO_DIRECT_ENV, "1")
    seam_env.setenv("DEEPSEEK_API_KEY", "made-up")
    seam_env.setenv("OPENAI_API_KEY", "made-up")
    seam_env.setattr(llm, "AGAIN_AFTER_S", 0.01)
    return seam_env


async def _ask(url: str, messages: list[dict[str, Any]] = ASK, model: str = FLASH, stream: bool = False) -> tuple[llm.LLMResult, str]:
    heard: list[str] = []

    async def hear(text: str) -> None:
        heard.append(text)

    got = await llm.chat(model, messages, tools=TOOLS, api_base=url, stream_cb=hear if stream else None)
    return got, "".join(heard)


# -- thinking and tools -------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_the_second_step_of_a_tool_loop_works_directly(direct: Any, caplog: pytest.LogCaptureFixture, stream: bool) -> None:
    caplog.set_level(logging.INFO)
    with StandIn(like_deepseek=True) as model:
        got, heard = await _ask(model.url, SECOND, stream=stream)
        assert [(c.name, c.args) for c in got.tool_calls] == [("table_calc", {"sql": ""})]
        assert model.seen[0]["thinking"] == {"type": "disabled"} and len(model.seen) == 1
    assert SECRET_THOUGHT.split()[0] not in f"{got} {heard} {caplog.text}"


@pytest.mark.asyncio
async def test_the_stand_in_is_as_strict_as_deepseek(direct: Any) -> None:
    """Without this the test above could not fail."""
    direct.setattr(llm, "_without_thinking", lambda *_a: {})
    with StandIn(like_deepseek=True) as model:
        with pytest.raises(llm.LLMError, match="reasoning_content") as said:
            await _ask(model.url, SECOND)
        assert said.value.kind == model_words.REQUEST and len(model.seen) == 1, "a bad request is not sent twice"


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_reasoning_that_comes_anyway_is_heard_by_nobody(direct: Any, caplog: pytest.LogCaptureFixture, stream: bool) -> None:
    caplog.set_level(logging.INFO)
    direct.setattr(llm, "_without_thinking", lambda *_a: {})
    with StandIn(like_deepseek=True) as model:
        got, heard = await _ask(model.url, stream=stream)
        assert got.tool_calls
    assert SECRET_THOUGHT.split()[0] not in f"{got!r} {heard} {caplog.text}"


def _through(model: StandIn, provider: str = "deepseek") -> Callable[[httpx.Request], httpx.Response]:
    """OpenVault's answer, with this model behind it."""

    def answer(req: httpx.Request) -> httpx.Response:
        status, body = model.reply(json.loads(req.content))
        return httpx.Response(status, json={**body, "provider": provider})

    return answer


@pytest.mark.asyncio
@pytest.mark.parametrize("pin", ["openvault/deepseek-flash", FLASH])
async def test_the_second_step_works_through_openvault(ov_http: respx.MockRouter, caplog: pytest.LogCaptureFixture, pin: str) -> None:  # noqa: F811
    caplog.set_level(logging.DEBUG)
    model = StandIn(like_deepseek=True)
    ov_http.post(f"{OV}/v1/chat/completions").mock(side_effect=_through(model))
    got = await llm.chat(pin, SECOND, tools=TOOLS)
    assert [c.name for c in got.tool_calls] == ["table_calc"] and got.model == MODEL_ID
    assert model.seen[0]["thinking"] == {"type": "disabled"}
    assert SECRET_THOUGHT.split()[0] not in f"{got!r} {caplog.text}"


@pytest.mark.asyncio
async def test_no_other_model_gets_deepseeks_field(ov_http: respx.MockRouter) -> None:  # noqa: F811
    model = StandIn()
    ov_http.post(f"{OV}/v1/chat/completions").mock(side_effect=_through(model))
    for pin in ("openvault/claude-sonnet-5", "openvault/deepseek-ai/DeepSeek-V4", "openvault/auto"):
        await llm.chat(pin, ASK, tools=TOOLS)
        sent = model.seen[-1]
        assert ("thinking" in sent) is sent["model"].startswith("deepseek-"), sent["model"]


def test_the_core_drops_reasoning_from_what_it_hands_on(ov_http: respx.MockRouter) -> None:  # noqa: F811
    model = StandIn(like_deepseek=True)
    ov_http.post(f"{OV}/v1/chat/completions").mock(side_effect=_through(model))
    done = core.complete("crew-think", ASK, pin="deepseek-flash")  # no tools: other callers may let it think
    assert "thinking" not in model.seen[0] and done.ok
    assert SECRET_THOUGHT not in repr(done)


# -- what a person reads ------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("code", "kind", "says", "asked"),
    [
        (402, "funds", "has no money left", 1),
        (429, "busy", "too many requests at once. Try again in a minute", 2),
        (500, "down", "not working properly right now", 2),
        (503, "down", "not working properly right now", 2),
        (401, "key", "did not accept the key", 1),
        (400, "request", "Asking again will not help", 1),
    ],
)
async def test_each_refusal_is_one_plain_sentence(direct: Any, stream: bool, code: int, kind: str, says: str, asked: int) -> None:
    with StandIn(fail=code, times=99) as model:
        with pytest.raises(llm.LLMError) as said:
            await _ask(model.url, stream=stream)
        assert [r["model"] for r in model.seen] == ["deepseek-flash"] * asked, "the same model, never another one"
    assert said.value.kind == kind and says in said.value.plain and said.value.plain.startswith("The AI service (DeepSeek)")
    assert "Error" not in said.value.plain and str(code) not in said.value.plain and "stand-in" in str(said.value).split("\n", 1)[1]


@pytest.mark.asyncio
async def test_a_short_wait_is_kept_and_a_long_one_is_said(direct: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []

    async def sleep(s: float) -> None:
        waits.append(s)

    monkeypatch.setattr(llm.asyncio, "sleep", sleep)
    with StandIn(fail=429, times=1, retry_after="7") as model:
        got, _ = await _ask(model.url)
        assert got.tool_calls and 7.0 in waits and len(model.seen) == 2
    waits.clear()
    with StandIn(fail=429, times=9, retry_after="300") as model:
        with pytest.raises(llm.LLMError, match="Try again in 5 minutes"):
            await _ask(model.url)
        assert len(model.seen) == 1 and 300.0 not in waits


@pytest.mark.asyncio
async def test_an_empty_answer_and_one_cut_before_its_first_word(direct: Any) -> None:
    with StandIn() as model:
        with pytest.raises(llm.LLMError, match="empty answer, so there is nothing to show"):
            await _ask(model.url, [{"role": "user", "content": "/stand-in empty"}])
        assert len(model.seen) == 2, "asked once more, then said"
    with pytest.raises(llm.LLMError, match="used up the length of its answer"):
        llm.checked(llm.LLMResult(finish_reason="length"))
    with pytest.raises(llm.LLMError, match="content rules"):
        llm.checked(llm.LLMResult(finish_reason="content_filter"))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("hops", "status", "says"),
    [
        (["shop key: HTTP 402 Insufficient Balance (quota_exhausted)", "shop key: deepseek-v4-pro parked"], 502, "has no money left"),
        (["a: HTTP 429 slow down (rate_limit)", "b: deepseek-flash parked"], 502, "too many requests at once. Try again in 12 seconds"),
        (["a: HTTP 401 (auth_fail)"], 502, "did not accept the key"),
        (["a: HTTP 503 (hard_fail)", "b: HTTP 429 (rate_limit)"], 502, "not working properly right now"),
        (["a: HTTP 400 (non_retryable)"], 400, "Asking again will not help"),
    ],
)
async def test_what_openvault_says_about_its_tries_becomes_a_sentence(ov_http: respx.MockRouter, monkeypatch: pytest.MonkeyPatch, hops: list[str], status: int, says: str) -> None:  # noqa: F811
    async def sleep(_s: float) -> None:
        return None

    monkeypatch.setattr(llm.asyncio, "sleep", sleep)
    refusal = {"error": {"message": "all OpenVault fallback hops failed", "type": "openvault_fallback_exhausted", "details": hops}}
    ov_http.post(f"{OV}/v1/chat/completions").mock(return_value=httpx.Response(status, json=refusal, headers={"Retry-After": "12"}))
    with pytest.raises(llm.LLMError) as said:
        await llm.chat("openvault/deepseek-flash", ASK, tools=TOOLS)
    assert says in said.value.plain and "all OpenVault fallback hops failed" in str(said.value)


@pytest.mark.asyncio
async def test_openvaults_own_refusal_keeps_its_own_words(ov_http: respx.MockRouter) -> None:  # noqa: F811
    """A budget set in OpenVault is no empty DeepSeek account, and must not read like one."""
    ov_http.post(f"{OV}/v1/chat/completions").mock(return_value=httpx.Response(402, json={"error": {"message": "daily cap reached", "type": "openvault_budget_exceeded"}}))
    with pytest.raises(llm.LLMError, match="daily cap reached") as said:
        await llm.chat("openvault/deepseek-flash", ASK)
    assert "no money left" not in str(said.value)


# -- a call whose fields cannot be read never runs ----------------------------


@pytest.mark.parametrize(
    ("raw", "finish", "args", "problem"),
    [
        ('{"path": "a.csv"}', "tool_calls", {"path": "a.csv"}, ""),
        ("", "tool_calls", {}, ""),
        ('{"path": "a.cs', "tool_calls", {}, "not valid JSON"),
        ('{"path": "a.cs', "length", {}, "cut off in the middle"),
        ("", "length", {}, "cut off before"),
        ('["a.csv"]', "tool_calls", {}, "not a JSON object"),
    ],
)
def test_the_fields_of_a_tool_call(raw: str, finish: str, args: dict[str, Any], problem: str) -> None:
    got, said = model_words.tool_args(raw, finish)
    assert got == args and (problem in said if problem else said == "")


def test_a_broken_call_stays_broken_after_a_restart() -> None:
    call = {"id": "c1", "name": "ws_write", "args": {}, "problem": "its fields were not valid JSON."}
    _, pending, _ = _replay_steps([], [{"kind": "call", "step": 1, "payload": {"text": "", "tool_calls": [call]}}])
    assert pending[0].problem


# -- a whole job, in the real app ---------------------------------------------


class Job:
    def __init__(self, folder: Path) -> None:
        from CortexOS.crew.config import CrewSettings
        from CortexOS.crew.server import create_app
        from CortexOS.crew.workspace import workspace_for
        from tests.test_crew.conftest import FakeBridge

        settings = CrewSettings(data_dir=folder, port=0, engine_url="http://127.0.0.1:9", engine_session="t", master_computer_control=False)
        self.app = create_app(settings, bridge=FakeBridge())  # no script: the real ``llm.chat``
        self.http = TestClient(self.app)
        self.crew = self.app.state.crew
        self.space = str(self.crew.store.create_space("Sales helper")["id"])
        self.files = workspace_for(folder, self.space)
        self.files.write("sales.csv", "order no,region,amount\n1,North,1200.50\n2,South,300\n3,North,99.50\n")

    def ask(self, text: str) -> str:
        assert self.http.post(f"/crew/spaces/{self.space}/messages", json={"text": text}).status_code == 200
        end = time.monotonic() + 30
        while time.monotonic() < end:
            if not self.crew.runtime._space_run.get(self.space):
                return str(self.rows()[-1]["content"])
            time.sleep(0.02)
        raise AssertionError(json.dumps(self.rows(), indent=1, default=str)[:3000])

    def rows(self) -> list[dict[str, Any]]:
        return self.crew.store.list_messages(self.space, limit=500)


@pytest.fixture()
def job(direct: Any, tmp_path: Path) -> Iterator[Callable[..., Job]]:
    opened: list[Any] = []

    def start(**how: Any) -> tuple[Job, StandIn]:
        model = StandIn(**how)
        model.__enter__()
        opened.append(model)
        direct.setenv("CREW_AUDIENCE", "customer")
        direct.delenv("CREW_MODEL", raising=False)
        name = {"CREW_PROVIDER": "deepseek", "CREW_DEEPSEEK_BASE_URL": model.url} if model.like_deepseek else {"CREW_PROVIDER": "openai-compatible", "CREW_OPENAI_BASE_URL": model.url, "CREW_OPENAI_MODEL": MODEL_ID}
        for k, v in name.items():
            direct.setenv(k, v)
        made = Job(tmp_path / "crew")
        made.http.__enter__()
        opened.append(made.http)
        return made, model

    yield start
    for thing in reversed(opened):
        thing.__exit__(None, None, None)


@pytest.mark.parametrize("like_deepseek", [True, False])
def test_a_helper_job_from_the_files_to_a_saved_table(job: Any, tmp_path: Path, like_deepseek: bool) -> None:
    at, model = job(like_deepseek=like_deepseek)
    said = at.ask("Please make a file with the total amount by region.")
    assert "North,1300" in said and MODEL_ID in said, "the answer says who wrote it"
    assert (at.files.root / stand_in.OUT_FILE).read_text().split() == ["region,total", "amount", "North,1300", "South,300"]
    assert len(model.seen) == 5, "list, look at the tables, calculate, save, report"
    kept = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    assert SECRET_THOUGHT.encode() not in kept
    status = at.http.get("/crew/bots/status").json() if not like_deepseek else {}
    if status:
        assert MODEL_ID in status["model"] and "It is no AI" in status["model_detail"] and status["simulated"] is True


def test_a_broken_tool_call_does_not_run_and_the_job_goes_on(job: Any) -> None:
    at, model = job()
    said = at.ask("/stand-in bad-json total amount by region")
    tools = [m["content"] for m in at.rows() if m["role"] == "tool"]
    assert tools[0].startswith("TOOL ERROR: ws_ls did not run: its fields were not valid JSON")
    assert "not valid JSON" in json.dumps(model.seen[1]["messages"]) and MODEL_ID in said


def test_an_answer_that_was_cut_off_says_so(job: Any) -> None:
    at, _ = job()
    at.files.resolve("sales.csv").unlink()
    assert at.ask("/stand-in cut").endswith(model_words.CUT_OFF)


def test_a_refusal_stands_in_the_chat_as_a_sentence(job: Any) -> None:
    at, model = job(like_deepseek=True, fail=402, times=99)
    said = at.ask("Total by region?")
    assert said.startswith("Run failed: The AI service (DeepSeek) did not answer, because the account that pays for it has no money left.")
    assert len(model.seen) == 1
    seen = at.http.get(f"/crew/team/{at.space}")
    assert seen.status_code == 200 and model_words.sentence("funds", model=FLASH) in seen.text and "model call failed" not in seen.text


@pytest.mark.parametrize("kind", sorted(model_words._SAYS))
@pytest.mark.parametrize("wait_s", [None, 1, 45, 300])
def test_the_customer_reads_the_sentence_and_nothing_technical(kind: str, wait_s: float | None) -> None:
    said = str(llm.failed(kind, "model call failed (x): KeyError: 'sk-not-a-real-one'", model=FLASH, wait_s=wait_s))
    assert team_room.note_words(f"Run failed: {said}") == said.split("\n")[0]
    assert team_room.note_words("Run crashed: KeyError: 'The AI service'") == "The job broke off. Send the request again to retry."


assert OV_STATUS  # the fixture above answers with it
