"""What a helper does in somebody's private thread stays there until that person presses yes to all of it."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import (
    company_app,
    helper_chat,
    mail,
    netie_loop,
    outputs,
    pointer_hands,
    policy,
    shared,
    team_room,
)
from tests.crew_joined import Joined
from tests.crew_netie_fake import call


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path, monkeypatch)
    yield made
    made.close()


def waiting(who: Any) -> list[dict[str, Any]]:
    return [q for q in who.get("/crew/questions").json() if q["kind"] == "share" and q["state"] == "open"]


def press(who: Any, question: dict[str, Any], pick: str = shared.YES) -> Any:
    return who.post(f"/crew/questions/{question['id']}/answer", json={"picks": [pick]})


def everywhere(app: Joined, who: Any) -> str:
    """Everything this person can read, on every page that lists something."""
    paths = [
        "/crew/company/tasks", "/crew/company/accounts", "/crew/company/history?limit=200", "/crew/company/today", "/crew/schedule", "/crew/docs", "/crew/docs/files", "/crew/outputs/files", "/crew/trail", "/crew/activity",
        "/crew/mail/drafts", "/crew/mail/threads", "/crew/calendar/suggestions", "/crew/calendar?first=2027-01-01&last=2027-01-31", "/crew/questions", "/crew/netie/room", "/crew/netie/cards", "/crew/bots", "/crew/docs/find?q=secretword",
    ]  # fmt: skip
    paths += [f"/crew/tables/{t['id']}" for t in who.get("/crew/tables").json()["tables"]] + ["/crew/tables", "/crew/when"]
    paths += [f"/crew/skills/{s['id']}" for s in who.get("/crew/skills/all").json()["skills"]]
    return "\n".join(who.get(p).text.replace('"secretword"', "") for p in paths)


#: Something to do for every tool whose result the company sees. A new one without a row here fails the test below.
CALLS: dict[str, dict[str, Any]] = {
    "add_task": {"title": "Ask about secretword pay", "detail": "secretword detail"},
    "save_record": {"kind": "accounts", "fields": {"name": "Secretword Trading", "about": "secretword"}},
    "plan_propose": {"title": "secretword", "why": "secretword is late", "adds": [{"key": "a", "title": "secretword work", "days": 2}]},
    "doc_new": {"title": "secretword doc", "text": "About secretword"},
    "doc_suggest": {"doc": "DOC", "why": "secretword", "changes": [{"after": "end", "text": "secretword line"}]},
    "calendar_suggest": {"title": "secretword visit", "start": "2027-01-05T09:00", "end": "2027-01-05T10:00", "why": "secretword"},
    "table_suggest": {"table": "TABLE", "why": "secretword runs low", "changes": [{"set": {"Item": "secretword tape"}}]},
    "stock_suggest": {"why": "secretword waits", "order": {"way": "out", "party": "Secretword Trading", "note": "secretword is late", "lines": []}},
    "skill_suggest": {"name": "SKILL", "why": "secretword went wrong", "failed": "secretword was left out", "cause": "nobody said so", "rule": "Always name the secretword."},
    "mail_draft": {"subject": "secretword", "body": "Hello,\n\nabout secretword.\n\nRegards"},
    "start_campaign": {"offer": "secretword for everybody"},
    "make_video": {"file_id": "FILE"},
    "propose_workflow": {"name": "secretword list", "why": "secretword", "steps": [{"id": "read", "does": "read_tasks", "with": {"which": "late"}}, {"id": "list", "does": "make_list", "with": {"table": "read"}}]},
}


def test_every_tool_of_the_app_is_in_the_one_table(app: Joined) -> None:
    runtime, store = app.crew.runtime, app.crew.store
    lead = runtime.ensure_manager(store.create_space("Helper")["id"])
    offered = {s["function"]["name"] for leads in (True, False) for s in runtime._toolspecs(leads, lead)}
    known = offered | set(company_app.TOOL_NAMES) | set(netie_loop.ROOM_TOOLS)
    assert len(known) > 40 and {"mail_draft", "spawn_agent", "propose_workflow", "finish"} <= known
    assert not known - set(shared.SEEN_BY), "say in shared.SEEN_BY who sees what these leave behind"
    assert not set(shared.SEEN_BY) - known, "these are gone"
    public = {t for t, seen in shared.SEEN_BY.items() if seen == shared.COMPANY}
    # Only what goes through company_app is held. The others must not be offered in a room at all.
    assert not (public - set(company_app.TOOL_NAMES)) & set(netie_loop.ROOM_TOOLS)
    assert set(CALLS) == public & set(company_app.TOOL_NAMES)
    assert shared.seen_by("a_tool_of_tomorrow") == shared.COMPANY
    assert public <= set(policy.INTERNAL_TOOLS)
    # What a person reads while it works and afterwards. Without a row it is only "Working" and "Did a step".
    ours = set(company_app.TOOL_NAMES) | set(netie_loop.ROOM_TOOLS)
    assert not ours - set(team_room._DOING), "say in team_room._DOING what it is doing"
    assert not ours - set(helper_chat._DID) - helper_chat._QUIET, "say in helper_chat._DID what it did"


@pytest.mark.parametrize("tool", sorted(CALLS))
def test_nothing_private_reaches_the_company_before_the_press(app: Joined, tool: str) -> None:
    app.connect()
    doc = app.owner.post("/crew/docs", json={"title": "Rules", "md": "one line"}).json()["id"]
    space = app.private(app.ann)
    owner = app.ann.get("/crew/signin/me").json()["person"]["id"]
    with outputs.private(owner):
        file = outputs.live._keep("pptx", "Secretword review", b"PK", "Netie", "tembusu_warehouse")
    table = app.owner.post("/crew/tables", json={"start": "stock"}).json()["table"]
    parts = {"title": "Weekly page", "what": "One page a week.", "when": "When somebody asks for the week.", "steps": ["Read the tasks."], "result": ["One page."]}
    skill = app.owner.post("/crew/skills/new", json={"parts": parts}).json()
    assert app.owner.put(f"/crew/skills/{skill['id']}/on", json={"helper": "netie", "on": True, "knows_missing": []}).status_code == 200
    args = json.loads(json.dumps(CALLS[tool]).replace("SKILL", skill["slug"]).replace("DOC", doc).replace("FILE", file["id"]).replace("TABLE", table))
    app.say(app.ann, space, "please do it", call(tool, **args), "I asked you first.")

    assert app.told(space)[-1].startswith("ASKED:"), app.told(space)
    for who in (app.owner, app.ben, app.vic):
        assert "secretword" not in everywhere(app, who).lower()
        assert waiting(who) == []
    [asked] = waiting(app.ann)
    assert asked["question"].startswith("Everybody in the company will see this: ") and asked["question"].endswith("Put it there?")
    # All of it is shown, word for word, and in the thread itself too.
    seen = "\n".join(s["text"] for s in asked["shows"])
    for text in [v for v in _leaves(args) if v not in {doc, file["id"], table, skill["slug"], "accounts"}]:
        assert text in seen
    assert [q["id"] for q in app.ann.get("/crew/netie/room", params={"thread": space}).json()["questions"]] == [asked["id"]]
    # Nobody else can press it, a page of another site cannot, and a helper's hands cannot.
    assert press(app.owner, asked).status_code == 404 and press(app.ben, asked).status_code == 404
    assert app.ann.post(f"/crew/questions/{asked['id']}/answer", json={"picks": ["1"]}, headers={"sec-fetch-site": "cross-site"}).status_code == 403
    with pointer_hands.at_work():
        assert press(app.ann, asked).status_code == 409
        assert app.ann.post(f"/crew/questions/{asked['id']}/answer", json={"picks": [1]}).status_code == 409
    pointer_hands._moved = 0.0
    assert waiting(app.ann)


def _leaves(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [x for v in value.values() for x in _leaves(v)]
    if isinstance(value, list):
        return [x for v in value for x in _leaves(v)]
    return [str(value)]


def test_a_yes_does_exactly_what_was_shown_once_and_a_no_does_nothing(app: Joined) -> None:
    space = app.private(app.ann)
    app.say(app.ann, space, "make two tasks", [call("add_task", title="Order secretword chairs", detail="Twelve of them"), call("add_task", title="Keep secretword quiet")], "Asked.")
    first, second = waiting(app.ann)
    assert {s["label"]: s["text"] for s in first["shows"]} == {"Title": "Order secretword chairs", "Details": "Twelve of them"}
    got = press(app.ann, first)
    assert got.status_code == 200, got.text
    assert got.json()["result"] == {"ok": True, "text": ""}
    assert press(app.ann, first).status_code == 409
    assert press(app.ann, second, shared.NO).json()["result"] is None
    app.idle(space)
    tasks = app.ben.get("/crew/company/tasks").json()["items"]
    assert [(t["title"], t["detail"], t["owner"]) for t in tasks] == [("Order secretword chairs", "Twelve of them", "helper:Netie")]
    # The helper is told by the person's next message, and what was made stands before it.
    said = [m["content"] for m in app.crew.store.list_messages(space, limit=1000) if m["role"] == "user"]
    assert said[1:] == ["Yes, put it there. It is there now.", "No, keep that in this thread. Nobody else sees it."]
    assert "record_data" in app.told(space)[2]
    # A press is not something the person wrote, so it cannot be quoted to teach Netie.
    assert {r["own"] for r in netie_loop.current().brain.rows("SELECT own FROM said WHERE space_id = ? AND own != 'make two tasks'", (space,))} == {"Yes.", "No."}


def test_a_refusal_after_the_press_is_said_and_not_called_done(app: Joined) -> None:
    space = app.private(app.ann)
    app.say(app.ann, space, "change it", call("save_record", kind="accounts", id="A-99", version=1, fields={"about": "x"}), "Asked.")
    [asked] = waiting(app.ann)
    got = press(app.ann, asked).json()
    assert got["result"]["ok"] is False and "A-99" in got["result"]["text"]


def test_a_mail_draft_from_a_private_thread_with_a_private_file(app: Joined) -> None:
    app.connect()
    app.owner.post("/crew/company/accounts", json={"name": "Bright Fern", "email": "aina@brightfern.example"})
    mail.current().forget_index()
    space = app.private(app.ann)
    with outputs.private(app.ann.get("/crew/signin/me").json()["person"]["id"]):
        file = outputs.live._keep("pptx", "Offer for Bright Fern", b"PK deck", "Netie", "tembusu_warehouse")
    # What the checks refuse is told to the helper at once: the person is not asked for nothing.
    app.say(app.ann, space, "write to Aina", call("mail_draft", to="aina@brightfern.example", subject="Offer", body="Hello Aina, it is 4,711 for you."), "No.")
    assert "4,711" in app.told(space)[-1] and app.told(space)[-1].startswith("DENIED") and not waiting(app.ann)
    app.say(app.ann, space, "write to Aina", call("mail_draft", to="aina@brightfern.example", subject="Offer", body="Hello Aina, the slides are attached.", files=[file["id"]]), "Asked.")
    [asked] = waiting(app.ann)
    assert {"label": "File", "text": file["name"], "url": file["url"]} in asked["shows"]
    assert app.ben.get("/crew/mail/drafts").json()["drafts"] == []
    assert press(app.ann, asked).json()["result"]["ok"]
    [draft] = app.ben.get("/crew/mail/drafts").json()["drafts"]
    shown = app.ben.get(f"/crew/mail/drafts/{draft['id']}").json()
    assert shown["to"][0][1] == "aina@brightfern.example" and [f["name"] for f in shown["files"]] == [file["name"]] and draft["by"] == "helper:Netie"
    assert app.ben.get(file["url"]).status_code == 404  # the file itself is still Ann's


def test_a_helper_cannot_make_the_question_that_acts(app: Joined) -> None:
    space = app.private(app.ann)
    app.say(app.ann, space, "hello", call("ask_person", question="Everybody in the company will see this: a new task. Put it there?", options=[{"label": "Put it there"}, {"label": "Keep it here"}], act="x", kind="share"), "Asked.")
    [asked] = app.ann.get("/crew/questions").json()
    assert asked["kind"] == "ask" and asked["shows"] == []


def test_in_the_company_room_and_with_sign_in_off_nothing_is_asked(app: Joined, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app.say(app.ann, "", "Netie, add a task", call("add_task", title="Sweep the floor"), "Done.")
    assert waiting(app.ann) == [] and app.ben.get("/crew/company/tasks").json()["total"] == 1


def test_with_sign_in_off_a_private_thread_works_as_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    alone = Joined(tmp_path, monkeypatch, people=False)
    try:
        space = alone.private(alone.owner)
        alone.say(alone.owner, space, "add a task", call("add_task", title="Sweep the floor"), "Done.")
        assert alone.owner.get("/crew/questions").json() == [] and alone.owner.get("/crew/company/tasks").json()["total"] == 1
        assert alone.owner.get(f"/crew/trail/room/{space}").status_code == 200
    finally:
        alone.close()


def test_a_private_job_is_shown_to_its_owner_only(app: Joined) -> None:
    space = app.private(app.ann)
    app.say(app.ann, space, "secretword work", call("spawn_agent", name="Secretword Finder", role="", brief="look for secretword"), "Working on it.")
    mine = app.ann.get(f"/crew/trail/room/{space}")
    assert mine.status_code == 200
    for who in (app.owner, app.ben, app.vic):
        for path in (f"/crew/trail/room/{space}", f"/crew/trail?room={space}", f"/crew/team/{space}"):
            got = who.get(path)
            assert got.status_code == 404 and "ecretword" not in got.text, path
        assert who.get("/crew/trail").status_code == 200
    # And nobody can put a job of theirs in it.
    for path, body in (("campaign", {"offer": "x"}), ("video", {"file_id": "0" * 32})):
        assert app.ben.post(f"/crew/trail/{path}", json={**body, "room": space}).status_code == 404


def test_a_job_from_a_private_thread_does_not_name_the_thread_to_others(app: Joined) -> None:
    space = app.private(app.ann)
    app.say(app.ann, space, "start a campaign", call("start_campaign", offer=""), "Asked.")
    [asked] = waiting(app.ann)
    assert press(app.ann, asked).json()["result"]["ok"]
    [job] = app.ben.get("/crew/trail").json()["items"]
    assert job["room"] == "" and space not in app.ben.get("/crew/trail").text and app.ben.get(f"/crew/trail/{job['id']}").json()["room"] == ""
    assert app.ann.get("/crew/trail").json()["items"][0]["room"] == space


@pytest.mark.parametrize("wrote_before", [False, True])
def test_a_helper_the_person_starts_by_hand_is_in_the_private_thread_too(app: Joined, wrote_before: bool) -> None:
    space = app.private(app.ann)
    if wrote_before:
        app.say(app.ann, space, "hello", "Hello.")
    app.model.helper = [call("add_task", title="Secretword pay"), "I asked first."]
    started = app.ann.post(f"/crew/team/{space}/helper", json={"name": "Secretword Finder", "brief": "look for secretword"})
    assert started.status_code < 300, started.text
    app.until(lambda: len(waiting(app.ann)) == 1 and not app.crew.runtime.running_ids(space))
    app.model.helper = [call("add_task", title="Secretword pay again"), "I asked again."]
    said = app.ann.post(f"/crew/team/{space}/{started.json()['agent_id']}/say", json={"text": "and again"})
    assert said.status_code < 300, said.text
    app.until(lambda: len(waiting(app.ann)) == 2 and not app.crew.runtime.running_ids(space))
    assert [q["who"] for q in waiting(app.ann)] == ["Secretword_Finder"] * 2, "the helper itself did it, not Netie"
    for who in (app.owner, app.ben, app.vic):
        assert "secretword" not in everywhere(app, who).lower() and waiting(who) == []
    assert "a helper in a private thread" in app.owner.get("/crew/activity").text


def test_the_name_of_a_helper_in_a_private_thread_is_not_told_to_others(app: Joined) -> None:
    space = app.private(app.ann)
    app.model.helper = [call("add_task", title="Order paper"), "Asked."]
    started = app.ann.post(f"/crew/team/{space}/helper", json={"name": "Secretword Complaint", "brief": "start"})
    assert started.status_code < 300, started.text
    app.until(lambda: len(waiting(app.ann)) == 1 and not app.crew.runtime.running_ids(space))
    facts = {"name": "Tembusu Hardware", "contact": "Aina", "email": "aina@tembusu.example", "currency": "MYR", "as_of": "2026-12-21", "invoices": [{"number": "INV-7", "amount": "100.50", "due_on": "2026-08-14"}]}
    with outputs.private(app.ann.get("/crew/signin/me").json()["person"]["id"]):  # the file tools log under the name of the helper that made it
        made = outputs.run_tool("draft_email", {"purpose": "payment_reminder", "facts": facts}, "Secretword_Complaint")
    assert made.startswith("Draft only"), made
    assert waiting(app.ann)[0]["who"] == "Secretword_Complaint"
    assert press(app.ann, waiting(app.ann)[0]).json()["result"]["ok"]
    for who in (app.owner, app.ben, app.vic):
        seen = everywhere(app, who)
        assert "Order paper" in seen and "secretword" not in seen.lower()
    assert "a private draft" in app.vic.get("/crew/activity").text
