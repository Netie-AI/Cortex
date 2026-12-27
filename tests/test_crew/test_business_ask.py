"""A helper asks DMS. Its answer comes through whole, and a non-answer stays one."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from CortexOS.crew import bots, business_ask
from CortexOS.crew.llm import LLMResult, ToolCall
from tests.test_crew.conftest import wait_run_done


@pytest.fixture()
def dms(monkeypatch: pytest.MonkeyPatch):
    seen: list[Any] = []
    reply: dict[str, Any] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            raw = self.rfile.read(int(self.headers["content-length"]))
            seen.append((self.path, json.loads(raw)))
            data = json.dumps(reply["body"]).encode()
            self.send_response(reply.get("code", 200))
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_a: object) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("CREW_DMS_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("CREW_DMS_SPACE", "space-1")
    yield reply, seen
    server.shutdown()


def test_answer_and_rows_come_through(dms) -> None:
    reply, seen = dms
    reply["body"] = {"text": "Tembusu owes RM 59,848.26.", "rows": [{"customer": "Tembusu, KL", "owed": "59848.26"}]}
    out = business_ask.run("Who owes most?")
    assert out == 'Tembusu owes RM 59,848.26.\n\nrows:\ncustomer,owed\n"Tembusu, KL",59848.26\n'
    assert seen == [("/v1/chat/ask", {"question": "Who owes most?", "space_id": "space-1"})]


def test_the_date_of_the_data_is_passed_on(dms) -> None:
    dms[0]["body"] = {"text": "RM 5.", "as_of": "2026-12-21"}
    assert business_ask.run("owed?") == "RM 5.\n(data as of 2026-12-21)"


def test_a_cut_list_says_so(dms) -> None:
    dms[0]["body"] = {"text": "All.", "rows": [{"n": i} for i in range(101)]}
    assert "first 100 of 101" in business_ask.run("list")


def test_every_row_is_saved_by_code(dms) -> None:
    """A helper typed 143 invoices into a file by hand. The answer of the model was cut off in the middle, four times."""
    kept: list[str] = []

    def save(table: str) -> str:
        kept.append(table)
        return "wrote owed.csv (9 bytes)"

    dms[0]["body"] = {"text": "All.", "rows": [{"n": i, "who": f"Kedai {i}, KL"} for i in range(143)]}
    out = business_ask.run("list", save)
    assert out.startswith("All.\n(wrote owed.csv (9 bytes): all 143 rows)\n\nrows (first 100 of 143):\nn,who\n")
    assert kept[0].splitlines()[0] == "n,who" and kept[0].splitlines()[-1] == '142,"Kedai 142, KL"' and len(kept[0].splitlines()) == 144

    dms[0]["body"]["values"] = [{"id": "v_count", "label": "row_count", "value": 2000.0}]
    assert "only the first 143 of 2000 rows" in business_ask.run("list", save)
    dms[0]["body"] = {"text": "RM 5.", "rows": []}
    assert business_ask.run("owed?", save) == "RM 5.\n(nothing was saved: this answer has no rows)"
    dms[0]["body"] = {"text": "Which do you mean?", "badge": "reconfirm", "rows": [{"x": 7}]}
    assert business_ask.run("q", save).startswith("NO ANSWER YET") and len(kept) == 2


@pytest.mark.asyncio
async def test_the_rows_are_a_file_of_the_helper(rig, dms, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import team_room
    from CortexOS.crew.workspace import workspace_for

    dms[0]["body"] = {"text": "Two.", "rows": [{"customer": "Tembusu", "owed": 59848.26}, {"customer": "Seri", "owed": 9450}]}
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    space = rig.store.create_space("Sales")["id"]
    rig.llm.manager += [
        LLMResult(tool_calls=[ToolCall(id="1", name="ask_business", args={"question": "who owes?", "save_as": "owed.csv"})]),
        LLMResult(tool_calls=[ToolCall(id="2", name="ask_business", args={"question": "who owes?", "save_as": "../owed.csv"})]),
        LLMResult(tool_calls=[ToolCall(id="3", name="ask_business", args={"question": "who owes?", "save_as": "owed.md"})]),
        LLMResult(text="It is in owed.csv."),
    ]
    await rig.runtime.on_user_message(space, "who owes us?")
    await wait_run_done(rig.runtime, space)
    folder = workspace_for(rig.settings.data_dir, space).root
    assert (folder / "owed.csv").read_text("utf-8") == "customer,owed\nTembusu,59848.26\nSeri,9450\n"
    assert [p.name for p in folder.rglob("*") if p.is_file()] == ["owed.csv"]
    said = [m["content"] for m in rig.llm.calls[-1]["messages"] if m["role"] == "tool"]
    assert "(wrote owed.csv" in said[0]
    assert said[1] == "DENIED: path escapes workspace. Nothing was asked"
    assert said[2].startswith("DENIED: save_as is a file name that ends in .csv") and said[2].endswith("Nothing was asked")
    assert team_room.files_made(rig.store, space, 0) == ["owed.csv"]


@pytest.mark.parametrize(
    ("body", "code", "says"),
    [
        ({"text": "I have no cost column.", "abstained": True}, 200, "NO ANSWER"),
        ({"text": "RM 5", "demo_fallback_used": True}, 200, "only sample data"),
        ({"text": ""}, 200, "sent no answer"),
        ([], 200, "sent no answer"),
        ({"detail": "no"}, 403, "code 403"),
    ],
)
def test_a_non_answer_never_looks_like_one(dms, body: Any, code: int, says: str) -> None:
    dms[0].update(body=body, code=code)
    out = business_ask.run("q")
    assert says in out and "RM 5" not in out


@pytest.mark.parametrize("url", ["https://dms.example", "http://10.0.0.2:8080", "http://127.0.0.1@evil.test"])
def test_only_this_computer(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setenv("CREW_DMS_URL", url)
    monkeypatch.setenv("CREW_DMS_SPACE", "s")
    assert "on this computer" in business_ask.run("q")


@pytest.mark.asyncio
async def test_a_helper_uses_it_and_never_the_demo_engine(rig, dms, monkeypatch: pytest.MonkeyPatch) -> None:
    dms[0]["body"] = {"text": "Owed: RM 7.", "rows": []}
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    space = rig.store.create_space("Sales")["id"]
    rig.llm.manager += [
        LLMResult(tool_calls=[ToolCall(id="1", name="ask_business", args={"question": "owed?"})]),
        LLMResult(tool_calls=[ToolCall(id="2", name="cortex_ask", args={"question": "owed?"})]),
        LLMResult(text="RM 7"),
    ]
    await rig.runtime.on_user_message(space, "how much is owed?")
    await wait_run_done(rig.runtime, space)
    offered = {t["function"]["name"] for t in rig.llm.calls[0]["tools"]}
    assert "ask_business" in offered and not {"cortex_ask", "cortex_insights"} & offered
    results = [m["content"] for m in rig.llm.calls[-1]["messages"] if m["role"] == "tool"]
    assert results[0] == "Owed: RM 7." and results[1].startswith("DENIED")
    monkeypatch.delenv("CREW_DMS_URL")
    assert "ask_business" not in {s["function"]["name"] for s in bots.fit_specs([])}


@pytest.mark.parametrize("badge", ["reconfirm", "RECONFIRM", "engine_error", "a_badge_from_next_year"])
def test_only_a_known_answer_badge_is_an_answer(dms, badge: str) -> None:
    dms[0]["body"] = {"text": "Did you mean SKU-BETA, RM 12,400?", "badge": badge, "rows": [{"x": 7}]}
    out = business_ask.run("q")
    assert out == "NO ANSWER YET: Did you mean SKU-BETA, RM 12,400?"


@pytest.mark.parametrize("badge", ["abstain", "blocked"])
def test_a_refusal_badge_is_no_answer_even_without_the_flag(dms, badge: str) -> None:
    dms[0]["body"] = {"text": "Not granted.", "badge": badge, "rows": [{"x": 7}]}
    assert business_ask.run("q") == "NO ANSWER from the business data: Not granted."


@pytest.mark.parametrize("badge", [*sorted(business_ask.ANSWERED), None])
def test_an_answer_badge_passes(dms, badge: str | None) -> None:
    dms[0]["body"] = {"text": "RM 5.", "badge": badge}
    assert business_ask.run("q") == "RM 5."


def test_every_badge_in_the_contract_was_thought_about() -> None:
    from cortex_contract.answer import Badge

    assert {b.value for b in Badge} == business_ask.ANSWERED | business_ask.REFUSED | {"reconfirm"}


def test_a_question_goes_whole_or_not_at_all(dms) -> None:
    dms[0]["body"] = {"text": "RM 5."}
    whole = "x" * business_ask.MAX_QUESTION
    assert business_ask.run(whole) == "RM 5." and dms[1][-1][1]["question"] == whole
    out = business_ask.run(whole + "y")
    assert out.startswith("DENIED: this question is too long") and "Nothing was asked" in out
    assert len(dms[1]) == 1


@pytest.mark.parametrize(
    ("badge", "is_answer"),
    [("AI_SQL_RAN", True), ("L2_VALIDATED", True), ("L1_GOVERNED_METRIC", True), ("L0_CERTIFIED", True),
     ("certified", True), ("L2_ANOMALOUS", False), ("reconfirm", False), ("SOMETHING_NEW", False)],
)
def test_the_names_dms_really_sends_are_known(badge, is_answer, monkeypatch):
    """A live reply carries AI_SQL_RAN. Without it here every right answer read as NO ANSWER YET."""
    import io
    import json

    monkeypatch.setenv("CREW_DMS_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("CREW_DMS_SPACE", "s")
    reply = io.BytesIO(json.dumps({"text": "180 invoices.", "badge": badge, "abstained": False}).encode())
    monkeypatch.setattr("urllib.request.OpenerDirector.open", lambda *_a, **_k: reply)
    from CortexOS.crew import business_ask

    said = business_ask.run("How many invoices?")
    assert said.startswith("180 invoices.") is is_answer, said
