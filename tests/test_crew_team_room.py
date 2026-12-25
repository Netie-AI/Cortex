"""The team room: what the person sees of a job, and the rules that keep a team in order."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import bots, team_room
from CortexOS.crew.llm import LLMError
from tests.crew_team_fake import HOSTILE, TeamModel, build, call, month_end, prepare, spawn

pytest_plugins = ["tests.test_crew.conftest"]


@pytest.fixture()
def rooms(tmp_path: Path, crew_env: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., Any]]:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    monkeypatch.delenv("CREW_JOB_TOKENS", raising=False)
    monkeypatch.delenv("CREW_ROUTINES", raising=False)
    monkeypatch.delenv("CREW_DMS_SPACE", raising=False)
    opened: list[TestClient] = []

    def start(scripts: dict[str, list[Any]] | None = None, slow: float = 0.0) -> Any:
        model = TeamModel(slow, scripts)
        app = build(tmp_path / f"d{len(opened)}", model)
        http = TestClient(app)
        http.__enter__()
        opened.append(http)
        crew = app.state.crew
        space = prepare(crew)
        base = f"/crew/team/{space}"

        def view(**q: Any) -> dict[str, Any]:
            res = http.get(base, params=q)
            assert res.status_code == 200, res.text
            return res.json()

        def ask(text: str = "Close November for me.") -> None:
            assert http.post(f"/crew/spaces/{space}/messages", json={"text": text}).status_code == 200

        def until(ok: Callable[[dict[str, Any]], Any], timeout: float = 15.0) -> dict[str, Any]:
            end = time.monotonic() + timeout
            while True:
                seen = view()
                if ok(seen):
                    return seen
                assert time.monotonic() < end, json.dumps(seen, indent=1)[:6000]
                time.sleep(0.02)

        return SimpleNamespace(http=http, crew=crew, model=model, space=space, base=base, view=view, ask=ask, until=until)

    yield start
    for http in opened:
        http.__exit__(None, None, None)


def done(v: dict[str, Any]) -> bool:
    return bool(v["job"]) and not v["job"]["live"]


def person(v: dict[str, Any], name: str) -> dict[str, Any]:
    return next(h for h in v["helpers"] if h["name"] == name)


# -- a whole job ---------------------------------------------------------------


def test_a_lead_and_three_helpers_work_at_once_and_talk(rooms: Any) -> None:
    room = rooms(slow=0.05)
    room.ask()
    busy = room.until(lambda v: sum(h["state"] in {"working", "waiting"} for h in v["helpers"]) == 3 and v["lead"]["state"] == "waiting")
    assert busy["job"]["state"] == "working"
    assert busy["lead"]["now"].startswith("Waiting for ")
    asking = room.until(lambda v: person(v, "Stock checker")["state"] == "waiting")
    assert person(asking, "Stock checker")["now"] == "Waiting for Sales reader"
    v = room.until(done)
    assert room.model.most_at_once == 3
    assert [h["state"] for h in v["helpers"]] == ["done"] * 3
    assert v["job"]["state"] == "done" and v["job"]["title"] == "Close November for me."
    kinds = [(t["from"], t["kind"], t["to"]) for t in v["talk"]]
    assert kinds[0] == ("You", "you", "Month End")
    assert kinds[1:4] == [("Month End", "brief", n) for n in ("Sales reader", "Stock checker", "Payment chaser")]
    assert ("Stock checker", "ask", "Sales reader") in kinds and ("Sales reader", "reply", "Stock checker") in kinds
    assert kinds[-1] == ("Month End", "answer", "You")
    assert [t["seq"] for t in v["talk"]] == sorted(t["seq"] for t in v["talk"])
    assert {f["name"]: f["by"] for f in v["files"]} == {
        "sales-summary.csv": "Sales reader", "to-order.csv": "Stock checker", "reminders.md": "Payment chaser",
    }
    assert "Reading sales.csv" in [s["text"] for s in person(v, "Sales reader")["steps"]]
    assert sum(h["tokens"] for h in [v["lead"], *v["helpers"]]) == v["job"]["tokens"] > 0
    for h in v["helpers"]:
        assert h["work"] and all(w["to"] >= w["from"] for w in h["work"])
    # One wait collected all three reports: the lead called the model five times, not seven.
    assert sum(who == "lead" for who, _ in room.model.calls) == 5


def test_nothing_private_or_internal_reaches_the_room(rooms: Any) -> None:
    room = rooms()
    room.ask()
    room.until(done)
    room.crew.store.add_message(room.space, "system", "Compacted: archived 12 turns to secret-archive.md")
    room.crew.store.add_message(room.space, "system", "Run crashed: KeyError: 'sk-live-123'")
    text = room.http.get(room.base).text
    for private in ("18200", "SELECT", "ws_read", "ws_write", "table_calc", "spawn_agent", "secret-archive", "sk-live", "KeyError", "role_prompt", "Rules:"):
        assert private not in text, private
    assert "The job broke off" in text


def test_a_tool_call_is_one_plain_line() -> None:
    line = team_room.step_line
    assert line("ws_read", {"path": "../a/b\\sales.csv"}) == "Reading sales.csv"
    assert line("ws_write", {"path": "x.csv", "content": "secret"}) == "Writing x.csv"
    assert line("ws_read", {"path": "a\nb\u202e" + "x" * 200 + ".csv"}).count("\n") == 0
    assert len(line("ws_read", {"path": "x" * 500})) < 100
    assert line("web_fetch", {"url": "https://user:pw@shop.example/p?key=1"}) == "Opening shop.example"
    assert line("web_fetch", {"url": "http://[bad"}) == "Opening a web page"
    assert line("pointer.pointer_act", {}) == line("mcp_pointer_pointer_act", {}) == "Using the computer"
    assert line("something_new", {"a": "secret"}) == "Working" and line(None, None) == "Working"


def test_an_approval_shows_every_step_in_full() -> None:
    steps = [
        {"type": "open", "value": "notepad"}, {"type": "type", "value": "hi", "text": "other", "safety": "low"},
        {"type": "press", "value": "enter"}, {"type": "click", "x": 3, "y": 4, "button": "right"},
        {"type": "wait", "ms": 1500}, {"type": "odd", "to": "x"}, "raw",
    ]
    row = {"id": "c", "tool": "pointer.pointer_act", "args": {"actions": steps}}
    assert team_room.ask_view(row, "Ana")["lines"] == [
        "Open notepad", 'Type "hi" {"text": "other"}', "Press enter", 'Click at 3, 4 {"button": "right"}',
        "Wait 1.5 seconds", 'odd {"to": "x"}', "raw",
    ]


def test_a_hostile_message_stays_text(rooms: Any) -> None:
    room = rooms({"lead": [spawn("Reader", HOSTILE, ""), "ok"], "Reader": [HOSTILE]})
    room.ask(HOSTILE)
    v = room.until(done)
    assert v["job"]["title"] == person(v, "Reader")["brief"] == HOSTILE
    assert [t["text"] for t in v["talk"]][:2] == [HOSTILE, HOSTILE]
    ui = Path(team_room.__file__).parent / "ui"
    page = (ui / "co-team.js").read_text(encoding="utf-8")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(", page)


# -- steering --------------------------------------------------------------------


def test_stop_one_helper_in_mid_run(rooms: Any) -> None:
    scripts = month_end()
    scripts["Payment_chaser"] = [(60.0, "never said")]
    room = rooms(scripts, slow=0.05)
    room.ask()
    v = room.until(lambda v: len(v["helpers"]) == 3)
    slow = person(v, "Payment chaser")["id"]
    assert room.http.post(f"{room.base}/{slow}/stop").json() == {"ok": True, "stopped": True}
    v = room.until(done)
    assert person(v, "Payment chaser")["state"] == "stopped"
    assert {person(v, n)["state"] for n in ("Sales reader", "Stock checker")} == {"done"}
    assert v["job"]["state"] == "done"
    assert ("You", "stopped", "Payment chaser") in [(t["from"], t["kind"], t["to"]) for t in v["talk"]]
    told = json.dumps([m for who, m in room.model.calls if who == "lead"][3])
    assert "The person stopped me before I finished" in told
    assert room.http.post(f"{room.base}/{slow}/stop").json()["stopped"] is False


def test_only_the_person_can_wake_a_helper_they_stopped(rooms: Any) -> None:
    room = rooms({"lead": [[spawn("Quiet", "wait", ""), spawn("Talker", "talk", "")], call("wait_for_replies"), spawn("Quiet", "again", ""), "ok"], "Quiet": [(60, "never"), "Back again."], "Talker": [(4, call("ws_ls")), call("send_to_agent", name="Quiet", message="hello?"), call("ask_agent", name="Quiet", question="there?"), (8, "done")]}, slow=0.05)
    room.ask()
    v = room.until(lambda v: len(v["helpers"]) == 2)
    quiet = person(v, "Quiet")["id"]
    room.http.post(f"{room.base}/{quiet}/stop")
    room.until(lambda v: person(v, "Talker")["steps"])
    time.sleep(0.25)
    assert person(room.view(), "Quiet")["state"] == "stopped"
    v = room.until(done)
    assert person(v, "Quiet")["state"] == "stopped" and sum(who == "Quiet" for who, _ in room.model.calls) == 1
    assert any("the person stopped Quiet" in t for t in told_lead(room, 9))
    room.http.post(f"{room.base}/{quiet}/say", json={"text": "Carry on please"})
    assert person(room.until(lambda v: done(v) and v["talk"][0]["text"] == "Carry on please"), "Quiet")["state"] == "done"


def test_stopping_a_helper_takes_its_open_question_away(rooms: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    room = rooms({"lead": [spawn("Opener", "open it", ""), "Done without it."], "Opener": [call("web_fetch", url="https://a.example/x")]})
    real = room.crew.runtime._execute_tool

    async def asks(ctx: Any, row: Any, tc: Any, *, is_manager: bool) -> str:
        if tc.name == "web_fetch":
            return await room.crew.runtime._await_confirm(ctx, row, "web_fetch", tc.args)
        return await real(ctx, row, tc, is_manager=is_manager)

    monkeypatch.setattr(room.crew.runtime, "_execute_tool", asks)
    room.ask()
    v = room.until(lambda v: v["asks"])
    assert v["asks"][0]["title"] == "Opener wants to open this web page"
    assert v["asks"][0]["lines"] == ["https://a.example/x"]
    assert person(v, "Opener")["state"] == "needs_you" and v["job"]["state"] == "needs_you"
    room.http.post(f"{room.base}/{person(v, 'Opener')['id']}/stop")
    room.until(done)
    assert room.crew.store.pending_confirms(room.space) == []


def test_the_person_starts_messages_and_wakes_a_helper(rooms: Any) -> None:
    room = rooms({"lead": ["On it.", "It found two."], "Price_scout": [(1, "Two prices found."), "Three now."]}, slow=0.05)
    assert room.view()["job"] is None
    res = room.http.post(f"{room.base}/helper", json={"name": "Price scout", "brief": "/kill find prices"})
    assert res.status_code == 200, res.text
    v = room.until(done)
    scout = person(v, "Price scout")
    assert (scout["brief"], scout["state"]) == ("/kill find prices", "done")
    assert [t["kind"] for t in v["talk"]] == ["you", "report", "answer"]
    assert v["talk"][-1]["text"] == "It found two."  # it waited instead of saying "On it."
    first_job = v["job"]["id"]
    assert room.http.post(f"{room.base}/{scout['id']}/say", json={"text": "Look again"}).status_code == 200
    v = room.until(lambda v: done(v) and v["job"]["id"] != first_job)
    assert person(v, "Price scout")["state"] == "done"
    assert [j["id"] for j in v["jobs"]] == [v["job"]["id"], first_job]
    assert room.view(job=first_job)["talk"][0]["text"] == "/kill find prices"
    log = [(x["action"], x["subject"]) for x in room.http.get("/crew/activity").json()["items"]]
    assert ("started a helper", "Price scout") in log


@pytest.mark.parametrize(
    ("body", "code"),
    [({"name": "", "brief": "x"}, 422), ({"name": "A", "brief": " "}, 422), ({"name": "___", "brief": "x"}, 422),
     ({"name": "Manager", "brief": "x"}, 409), ({"name": "month end", "brief": "x"}, 409), ({"name": "A" * 99, "brief": "x"}, 422)],
)
def test_a_bad_helper_is_refused_in_plain_words(rooms: Any, body: dict[str, str], code: int) -> None:
    room = rooms()
    res = room.http.post(f"{room.base}/helper", json=body)
    assert res.status_code == code and isinstance(res.json()["detail"], str)
    assert room.view()["helpers"] == []


def test_the_room_is_shut_outside_customer_mode_and_to_other_spaces(rooms: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    room = rooms({"lead": [spawn("Reader", "read", ""), "ok"], "Reader": ["ok"]})
    room.ask()
    reader = person(room.until(done), "Reader")["id"]
    other = room.crew.store.create_space("Other")["id"]
    assert room.http.post(f"/crew/team/{other}/{reader}/stop").status_code == 404
    assert room.http.post(f"/crew/team/{other}/{reader}/say", json={"text": "x"}).status_code == 404
    assert room.http.get("/crew/team/nothing").status_code == 404
    assert room.http.get(room.base, params={"job": "nothing"}).status_code == 404
    monkeypatch.delenv("CREW_AUDIENCE")
    assert room.http.get(room.base).status_code == 404
    assert room.http.post(f"{room.base}/helper", json={"name": "A", "brief": "b"}).status_code == 404


# -- the rules of the team -----------------------------------------------------------


def told_lead(room: Any, turn: int) -> list[str]:
    return [m["content"] for who, ms in room.model.calls if who == "lead" for m in ms if m["role"] == "tool"][-turn:]


def test_two_running_helpers_never_share_an_output_file(rooms: Any) -> None:
    room = rooms(
        {
            "lead": [[spawn("One", "write", "Out/a.csv"), spawn("Two", "write", "./out\\A.csv"), spawn("Three", "write", "b.csv")], "ok"],
            "One": [(30, "done")],
            "Three": [call("ws_write", path="out/a.csv", content="mine"), call("ws_write", path="b.csv", content="mine"), "done"],
        },
        slow=0.05,
    )
    room.ask()
    v = room.until(done)
    assert [h["name"] for h in v["helpers"]] == ["One", "Three"]
    assert any(t.startswith("DENIED: One is already making") for t in told_lead(room, 9))
    assert [f["name"] for f in v["files"]] == ["b.csv"]
    assert [s["bad"] for s in person(v, "Three")["steps"]] == [True, False]


def test_a_file_is_free_again_when_its_helper_is_done(rooms: Any) -> None:
    room = rooms(
        {
            "lead": [spawn("One", "write", "a.csv"), call("wait_for_replies"), spawn("Two", "fix", "a.csv"), "ok"],
            "One": [call("ws_write", path="a.csv", content="1"), "done"],
            "Two": [call("ws_write", path="a.csv", content="2"), "done"],
        }
    )
    room.ask()
    v = room.until(done)
    assert [h["state"] for h in v["helpers"]] == ["done", "done"]
    assert (room.crew.settings.data_dir / "spaces" / room.space / "ws" / "a.csv").read_text() == "2"


def test_five_at_once_and_the_same_name_is_one_helper(rooms: Any) -> None:
    six = [spawn(f"H{i}", "work", "") for i in range(6)]
    room = rooms({"lead": [[*six, spawn("H0", "again", "")], call("wait_for_replies"), spawn("H0", "more", ""), "ok"], **{f"H{i}": [(2, "done"), "again done"] for i in range(6)}}, slow=0.05)
    room.ask()
    v = room.until(done)
    said = told_lead(room, 99)
    assert any("5 helpers already work" in t for t in said) and any("H0 is still working" in t for t in said)
    assert any("already on the team" in t for t in said)
    assert len(v["helpers"]) == 5 and room.model.most_at_once == 5
    assert sum(who == "H0" for who, _ in room.model.calls) == 2


def test_one_failed_helper_does_not_sink_the_job(rooms: Any) -> None:
    room = rooms({"lead": [[spawn("Good", "a", ""), spawn("Bad", "b", "")], call("wait_for_replies"), "Half is done."], "Good": ["fine"], "Bad": [LLMError("model call failed: key sk-1 at http://10.0.0.1")]})
    room.ask()
    v = room.until(done)
    assert v["job"]["state"] == "done" and v["talk"][-1]["text"] == "Half is done."
    assert (person(v, "Good")["state"], person(v, "Bad")["state"]) == ("done", "failed")
    assert "sk-1" not in json.dumps(v)


def test_a_long_result_goes_in_a_file(rooms: Any) -> None:
    long = "A line of the report.\n" * 400
    room = rooms({"lead": [spawn("Writer", "write", ""), "ok"], "Writer": [long]})
    room.ask()
    v = room.until(done)
    report = next(t for t in v["talk"] if t["kind"] == "report")
    assert len(report["text"]) <= bots.REPORT_CHARS and "Writer-full-result.md" in report["text"]
    assert [f["name"] for f in v["files"]] == ["Writer-full-result.md"]
    kept = room.crew.settings.data_dir / "spaces" / room.space / "ws" / "Writer-full-result.md"
    assert kept.read_text().strip() == long.strip()


def test_names_in_any_language_stay_apart(rooms: Any) -> None:
    room = rooms({"lead": [[spawn("\u4ef7\u683c", "a", ""), spawn("\u5e93\u5b58", "b", "")], "ok"]})
    room.ask()
    assert [h["name"] for h in room.until(done)["helpers"]] == ["\u4ef7\u683c", "\u5e93\u5b58"]


# -- the token budget ------------------------------------------------------------------


@pytest.mark.parametrize("answer", [True, False])
def test_the_job_pauses_at_its_token_limit_and_asks(rooms: Any, monkeypatch: pytest.MonkeyPatch, answer: bool) -> None:
    monkeypatch.setenv("CREW_JOB_TOKENS", "6000")
    room = rooms(slow=0.01)
    room.ask()
    v = room.until(lambda v: v["job"]["state"] == "paused")
    (ask,) = v["asks"]
    assert ask["kind"] == "budget" and ask["yes"] == "Go on, up to 6,000 more" and "Go on?" in ask["title"]
    time.sleep(0.4)  # calls already in flight end; then nobody calls the model
    calls = len(room.model.calls)
    time.sleep(0.4)
    assert len(room.model.calls) == calls and len(room.view()["asks"]) == 1
    if not answer:
        room.http.post(f"/crew/confirms/{ask['id']}", json={"approved": False})
        v = room.until(done)
        assert v["job"]["state"] == "stopped" and len(room.model.calls) == calls
        assert "not finished" in v["talk"][-1]["text"]
        return
    limit = v["job"]["token_limit"]
    while not done(v):
        for a in v["asks"]:
            room.http.post(f"/crew/confirms/{a['id']}", json={"approved": True})
        v = room.until(lambda v: done(v) or v["asks"])
    assert v["job"]["state"] == "done" and v["job"]["token_limit"] > limit


def asked(room: Any, who: str) -> int:
    return sum(name == who for name, _ in room.model.calls)


def heard(room: Any, who: str) -> str:
    """What this helper read last, tools and all."""
    return json.dumps([m for name, m in room.model.calls if name == who][-1], default=str)


def test_a_helper_that_answers_in_words_is_told_once_and_then_believed(rooms: Any) -> None:
    """It was told to use its tool again and again, a call for every step it had left, and whoever asked waited a minute and a half for
    words that were there all the time. And the lead got those words, and not the report from before the question."""
    room = rooms({
        "lead": [[spawn("Asker", "ask", ""), spawn("Other", "work", "")], call("wait_for_replies"), "Both are done."],
        "Other": [(6, "The report: 140 pallets."), "Tiles went 26% faster.", "Tiles went 26% faster."],
        "Asker": [call("ask_agent", name="Other", question="Did tiles go faster?"), "Thank you."],
    }, slow=0.05)  # fmt: skip
    room.ask()
    v = room.until(done)
    assert "Other answered: Tiles went 26% faster." in heard(room, "Asker") and asked(room, "Other") == 3
    told = [t["text"] for t in v["talk"] if t["from"] == "Other" and t["to"] == "Month End"]
    assert told == ["The report: 140 pallets."] and v["job"]["state"] == "done"


def test_whoever_asked_goes_on_when_the_other_ends_without_an_answer(rooms: Any) -> None:
    room = rooms({
        "lead": [[spawn("Asker", "ask", ""), spawn("Other", "work", "")], call("wait_for_replies"), "Both are done."],
        "Other": [(6, call("ws_ls")), call("finish", summary="I am done.")],
        "Asker": [call("ask_agent", name="Other", question="Well?"), "Then without it."],
    }, slow=0.05)  # fmt: skip
    room.ask()
    v = room.until(done)
    assert "no answer: it has finished" in heard(room, "Asker") and v["job"]["state"] == "done"


@pytest.mark.parametrize("limit", ["tokens", "calls"])
def test_mail_at_the_limit_does_not_wake_a_helper_for_ever(rooms: Any, monkeypatch: pytest.MonkeyPatch, limit: str) -> None:
    """Broke once: a question lay in the box of a helper that had to stop. It woke, stopped, and
    woke again without a pause, and the whole server stood still."""
    room = rooms({"lead": [[spawn("Asker", "ask", ""), spawn("Other", "work", "")], "ok"], "Other": [(6, call("ws_ls"))], "Asker": [call("ask_agent", name="Other", question="Well?"), "done"]}, slow=0.05)
    if limit == "tokens":
        monkeypatch.setenv("CREW_JOB_TOKENS", "3000")
    else:
        room.crew.settings.max_llm_calls_per_run = 4
    room.ask()
    v = room.until(lambda v: v["asks"] or done(v))
    for ask in v["asks"]:
        room.http.post(f"/crew/confirms/{ask['id']}", json={"approved": False})
    v = room.until(done)
    reports = [t for t in v["talk"] if t["kind"] in {"report", "reply"} and t["from"] == "Other"]
    assert len(reports) == 1


def test_no_limit_unless_it_is_set(rooms: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    for bad in ("", "0", "lots", "-5"):
        monkeypatch.setenv("CREW_JOB_TOKENS", bad)
        assert bots.job_tokens() == 0
    room = rooms()
    room.ask()
    assert room.until(done)["job"]["token_limit"] is None
    monkeypatch.setenv("CREW_JOB_TOKENS", "100")
    monkeypatch.delenv("CREW_AUDIENCE")
    assert bots.job_tokens() == 0


# -- the page, in a real browser -----------------------------------------------------------


@pytest.fixture()
def page(tmp_path: Path, crew_env: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """The real server and a real browser. Skipped where either is not installed."""
    import os
    import threading

    api = pytest.importorskip("playwright.sync_api")
    uvicorn = pytest.importorskip("uvicorn")
    found = [os.environ.get("CREW_TEST_CHROME", ""), "/usr/bin/google-chrome", *map(str, Path("/opt/pw-browsers").glob("chromium-*/chrome-linux64/chrome"))]
    chrome = next((p for p in found if p and Path(p).is_file()), None)
    if chrome is None:
        pytest.skip("no Chrome here")
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    monkeypatch.delenv("CREW_JOB_TOKENS", raising=False)
    monkeypatch.delenv("CREW_DMS_SPACE", raising=False)
    many = [call("send_to_agent", name="Manager", message=f"Line {i}. " + "More words here. " * 12) for i in range(11)]
    model = TeamModel(0.2, {"lead": [[spawn("Reader", HOSTILE, ""), spawn("Quiet", "wait", "")], "ok"], "Reader": [*many, HOSTILE], "Quiet": [(60, "never")]})
    app = build(tmp_path / "web", model)
    space = prepare(app.state.crew, "Browser Team")
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    with api.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chrome, args=["--no-proxy-server"])
        tab = browser.new_page(viewport={"width": 1280, "height": 720})
        tab.goto(f"http://127.0.0.1:{port}/app#/team/{space}")
        tab.wait_for_selector(".team")
        yield tab
        browser.close()
    server.should_exit = True
    server.force_exit = True
    thread.join(10)


def test_in_the_browser_markup_is_text_and_reading_back_does_not_jump(page: Any) -> None:
    page.fill(".talk__row textarea", HOSTILE)
    page.click(".talk__row button")
    page.wait_for_selector(".lane1:nth-child(3)")
    page.wait_for_selector(".talk__l:nth-child(7)")
    # Nobody scrolled, so the page follows the newest line.
    assert page.eval_on_selector(".talk__log", "e => e.scrollHeight - e.scrollTop - e.clientHeight") < 60
    page.hover(".talk__log")
    page.mouse.wheel(0, -20000)
    page.wait_for_selector(".talk__more:not([hidden])")
    page.wait_for_function("() => document.querySelector('.talk__log').scrollTop === 0")  # a wheel glides there, and new lines come meanwhile
    page.wait_for_selector(f".talk__l:nth-child({page.locator('.talk__l').count() + 2})")
    assert page.eval_on_selector(".talk__log", "e => e.scrollTop") == 0
    assert "new" in page.inner_text(".talk__more")
    page.click('[aria-label="Stop Quiet"]')
    page.wait_for_selector(".team__sum[data-state=done]")
    page.wait_for_selector(".talk__l:nth-child(16)")
    assert page.locator('.lane1[data-state="stopped"]').count() == 1
    assert page.evaluate("window.broken") is None and page.locator(".team img, .team script").count() == 0
    assert "<script>window.broken=1</script>" in page.inner_text(".talk__log")
    page.reload()
    page.wait_for_selector(".lane1:nth-child(3)")
    assert page.locator(".talk__l").count() == 17
