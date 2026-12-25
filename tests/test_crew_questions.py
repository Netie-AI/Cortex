"""A question with choices: answered once, only with a choice that is there, kept over a restart, and never a permission."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import approvals, questions, store
from tests.crew_bots_fake import Office, wire
from tests.crew_netie_fake import World, call

ASK = {"question": "Which branch should get the bolts?", "options": [{"label": "Klang", "hint": "Two days"}, {"label": "Ipoh"}]}


@pytest.fixture()
def office(tmp_path: Path) -> Iterator[Office]:
    w = World(tmp_path / "data")
    wire(w.app)
    with TestClient(w.app) as http:
        w.http = http
        o = Office(w)
        o.helper("Buying", "buying")
        yield o
    w.close()


def until(get: Callable[[], Any]) -> Any:
    for _ in range(300):
        got = get()
        if got:
            return got
        time.sleep(0.02)
    raise AssertionError("it did not happen in time")


def asked(o: Office, **more: Any) -> dict[str, Any]:
    o.say("Buying", "Order the bolts.", call("ask_person", **{**ASK, **more}), "I asked you which branch.")
    return next(q for q in o.w.ask("GET", "/questions") if q["state"] == "open")


def said(o: Office) -> list[str]:
    return [m["content"] for m in o.w.crew.store.list_messages(o.ids["Buying"]) if m["role"] == "user"]


def idle(o: Office) -> None:
    until(lambda: not o.w.crew.runtime._space_run.get(o.ids["Buying"]))


def test_one_press_answers_and_the_helper_goes_on(office: Office) -> None:
    q = asked(office)
    assert q["who"] == "Buying" and [c["label"] for c in q["options"]] == ["Klang", "Ipoh"] and not q["told"]
    office.w.model.room = ["Ordered for Klang."]
    got = office.w.ask("POST", f"/questions/{q['id']}/answer", {"picks": ["1"]})
    assert got["state"] == "answered" and got["told"] and got["problem"] == ""
    idle(office)
    assert said(office)[-1] == 'My answer to "Which branch should get the bolts?": Klang'
    items = office.w.ask("GET", f"/bots/{office.ids['Buying']}/chat")["items"]
    assert [i["kind"] for i in items if i["kind"] != "routine"] == ["you", "said", "question", "said"]  # the card stands for the message
    assert items[-1]["text"] == "Ordered for Klang." and office.w.ask("GET", "/questions") == []


def test_the_second_press_is_told_and_changes_nothing(office: Office) -> None:
    q = asked(office)
    office.w.ask("POST", f"/questions/{q['id']}/answer", {"picks": ["1"]})
    idle(office)
    before = said(office)
    got = office.w.ask("POST", f"/questions/{q['id']}/answer", {"picks": ["2"]}, 409)
    assert "answered already" in got["detail"]
    assert said(office) == before and questions.store_for(office.w.crew.settings.data_dir).get(q["id"])["picks"] == ["1"]


@pytest.mark.parametrize("body", [{"picks": ["3"]}, {"picks": ["Klang"]}, {"picks": []}, {}, {"picks": ["1", "2"]}, {"picks": ["1", "1"]}, {"picks": "1"}, {"other": "Johor"}, {"picks": ["1"], "other": "Johor"}])
def test_an_answer_that_is_not_on_offer_is_refused_and_the_question_stays(office: Office, body: dict[str, Any]) -> None:
    q = asked(office)
    before = said(office)
    office.w.ask("POST", f"/questions/{q['id']}/answer", body, 422)
    assert [x["id"] for x in office.w.ask("GET", "/questions")] == [q["id"]] and said(office) == before


def test_many_and_own_words_only_where_the_question_allows_them(office: Office) -> None:
    q = asked(office, many=True, other=True)
    got = office.w.ask("POST", f"/questions/{q['id']}/answer", {"picks": ["2", "1"], "other": "and five to Johor"})
    assert got["state"] == "answered"
    assert said(office)[-1].endswith(": Klang, Ipoh, and five to Johor")


def test_a_question_and_its_answer_outlive_a_restart(office: Office, tmp_path: Path) -> None:
    q = asked(office)
    space = office.ids["Buying"]
    office.w.crew.store.close()
    questions._open.clear()
    office.w.close()
    again = World(tmp_path / "data")
    wire(again.app)
    with TestClient(again.app) as http:
        again.http = http
        assert [x["id"] for x in again.ask("GET", "/questions")] == [q["id"]]
        again.model.room = ["Ordered for Ipoh."]
        assert again.ask("POST", f"/questions/{q['id']}/answer", {"picks": ["2"]})["told"]
        until(lambda: not again.crew.runtime._space_run.get(space))
        assert again.ask("GET", f"/bots/{space}/chat")["items"][-1]["text"] == "Ordered for Ipoh."
    questions._open.clear()
    questions.store_for(tmp_path / "data")
    assert questions.store_for(tmp_path / "data").get(q["id"])["state"] == "answered"


def test_an_answer_never_counts_as_an_approval(office: Office, monkeypatch: pytest.MonkeyPatch) -> None:
    pressed: list[Any] = []
    monkeypatch.setattr(store.CrewStore, "decide_confirm", lambda *a, **k: pressed.append(a))
    monkeypatch.setattr(approvals.ApprovalBook, "record_approve", lambda *a, **k: pressed.append(a))
    space, crew = office.ids["Buying"], office.w.crew
    lead = crew.runtime.ensure_manager(space)
    waiting = crew.store.create_confirm(space, run_id="r", agent_id=lead["id"], tool="web_fetch", args={"url": "https://prices.example/"})
    q = asked(office, question="May I open the supplier's page?", options=[{"label": "Yes, allow web_fetch"}, {"label": "No"}])
    office.w.model.room = [call("web_fetch", url="https://prices.example/"), "I could not open it."]
    office.w.ask("POST", f"/questions/{q['id']}/answer", {"picks": ["1"]})
    idle(office)
    assert pressed == [] and [c["id"] for c in crew.store.pending_confirms(space)] == [waiting["id"]]
    tried = [m["content"] for m in crew.store.list_messages(space) if m["role"] == "tool" and m["meta"]["tool"] == "web_fetch"]
    assert len(tried) == 1 and tried[0].startswith("DENIED")
    assert crew.approvals.covers("web_fetch", "web_fetch") is None


def test_the_tool_says_nothing_is_answered_and_refuses_bad_questions(office: Office) -> None:
    space, crew = office.ids["Buying"], office.w.crew

    def run(**args: Any) -> str:
        return questions.run_tool(crew, space, "Buying", {**ASK, **args})

    for bad in ({"question": " "}, {"options": [{"label": "One"}]}, {"options": [{"label": str(n)} for n in range(5)]}, {"options": [{"label": "Yes"}, {"label": "yes"}]}, {"options": "Klang"},
                {"question": "What is your password for the bank?"}, {"question": "Give me the OTP"}, {"options": [{"label": "x" * 61}, {"label": "b"}]}):  # fmt: skip
        assert run(**bad).startswith("DENIED"), bad
    assert office.w.ask("GET", "/questions") == []
    first = run()
    assert first.startswith("ASKED") and "not a permission" in first
    assert "asked that already" in run()
    assert run(question="Second?").startswith("ASKED") and run(question="Third?").startswith("ASKED")
    assert "waiting already" in run(question="Fourth?")


def test_skipping_tells_the_helper_and_an_answer_with_no_model_is_kept(office: Office, monkeypatch: pytest.MonkeyPatch) -> None:
    q = asked(office)
    office.w.ask("POST", f"/questions/{q['id']}/answer", {"skip": True})
    idle(office)
    assert "I am skipping it" in said(office)[-1]
    q = asked(office, question="Which day?")
    monkeypatch.delenv("CREW_MODEL")
    monkeypatch.setattr("CortexOS.crew.runtime.active_provider", lambda: None)
    got = office.w.ask("POST", f"/questions/{q['id']}/answer", {"picks": ["1"]})
    assert got["state"] == "answered" and not got["told"] and "could not be told" in got["problem"]
    assert [x["id"] for x in office.w.ask("GET", "/questions")] == [q["id"]]  # it still shows, as not told
    monkeypatch.undo()
    assert office.w.ask("POST", f"/questions/{q['id']}/tell", {})["told"]
    office.w.ask("POST", f"/questions/{q['id']}/tell", {}, 409)


def test_a_question_in_somebody_elses_private_thread_is_not_there(tmp_path: Path) -> None:
    w = World(tmp_path / "data", people=True)
    wire(w.app)
    with TestClient(w.app) as http:
        w.http = http
        w.signin.sign_in("Aina Rahman")
        thread = w.ask("POST", "/netie/threads")["id"]
        assert questions.run_tool(w.crew, thread, "Netie", ASK).startswith("ASKED")
        q = w.ask("GET", "/questions")[0]
        w.signin.sign_in("Ben Ooi")
        assert w.ask("GET", "/questions") == []
        w.ask("POST", f"/questions/{q['id']}/answer", {"picks": ["1"]}, 404)
        w.signin.sign_in("Aina Rahman")
        assert w.ask("POST", f"/questions/{q['id']}/answer", {"picks": ["1"]})["answered_by"] == "Aina Rahman"
        assert w.loop.brain.writers(thread)  # Netie knows who wrote the answer
        until(lambda: not w.crew.runtime._space_run.get(thread))
    w.close()
