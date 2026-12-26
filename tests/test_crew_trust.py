"""A viewer sees no money and no activity log, on any route. Every GET route is walked, so a new one is covered by itself.

A figure that exists nowhere else is planted in every place money can live, then looked for in every answer.
"""

from __future__ import annotations

import itertools
import json
import re
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import access, activity, company_app, signin
from tests.test_crew_signin import env, join, make, me, owner_of, walk  # noqa: F401  (env is a fixture)

#: The planted figure, in the ways it can be written.
NEEDLES = (b"918273.55", b"918,273.55", b"918273")
FIGURE = "918273.55"
WORDS = "Axis owes RM 918,273.55"
#: A plain whole number cannot be told from any other by its shape, so only closing the part keeps it in.
PLAIN = "Axis owes 918273"
LOG_MARK = "zz-planted-log-line"


class Dms(BaseHTTPRequestHandler):
    def log_message(self, *_a: Any) -> None:
        pass

    def _say(self) -> None:
        tile = {"id": "owed", "group": "money", "kind": "table", "title": "Money owed", "question": "q", "status": "ok",
                "currency": "MYR", "columns": ["customer", "owed"], "rows": [{"customer": "Axis", "owed": FIGURE}], "row_count": 1}
        data = json.dumps({"space_id": "s", "tables": 1, "insights": None, "actions": [], "tiles": [tile]}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = _say

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("content-length") or 0))
        self._say()


class World:
    app: Any
    owner: TestClient
    ids: dict[str, list[str]]


@pytest.fixture()
def world(env: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[World]:  # noqa: F811
    srv = HTTPServer(("127.0.0.1", 0), Dms)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env.setenv("CREW_DMS_URL", f"http://127.0.0.1:{srv.server_port}")
    env.setenv("CREW_DMS_SPACE", "space-money")
    made = make(tmp_path)
    w = World()
    w.app = made
    with TestClient(made):
        w.owner = owner_of(made)
        w.ids = plant(w.owner)
        yield w
    srv.shutdown()


def ok(r: Any) -> Any:
    assert r.status_code < 300, f"{r.request.url}: {r.status_code} {r.text[:300]}"
    return r.json()


def plant(o: TestClient) -> dict[str, list[str]]:
    account = ok(o.post("/crew/company/accounts", json={"name": "Axis", "about": WORDS}))["id"]
    deal = ok(o.post("/crew/company/deals", json={"title": WORDS, "account_id": account, "amount": FIGURE, "currency": "MYR",
                                                   "stage": "quoted", "next_on": "2026-01-02"}))["id"]
    task = ok(o.post("/crew/company/tasks", json={"title": "Collect " + WORDS, "account_id": account, "due_on": "2026-01-02"}))["id"]
    note = ok(o.post("/crew/company/notes", json={"text": WORDS, "account_id": account}))["id"]
    space = ok(o.post("/crew/spaces", json={"title": WORDS}))["id"]
    ok(o.post(f"/crew/spaces/{space}/messages", json={"text": PLAIN}))
    bot = ok(o.post("/crew/bots", json={"name": "Aina", "job": WORDS}))["id"]
    doc = ok(o.post("/crew/docs", json={"title": PLAIN}))["id"]
    table = str(ok(o.post("/crew/tables", json={"name": PLAIN}))["table"])
    event = ok(o.post("/crew/calendar/events", json={"title": WORDS, "start": "2026-01-02T10:00", "end": "2026-01-02T11:00"}))
    event_id = str(event.get("id") or event.get("event", {}).get("id"))
    file = ok(o.post("/crew/docs/files?filename=owed.txt", content=PLAIN.encode()))
    activity.record("person", LOG_MARK, WORDS)
    return {"record_id": [account, deal, task, note], "kind": ["accounts", "people", "deals", "tasks", "projects", "notes"],
            "space_id": [space, bot], "bot_id": [bot], "doc_id": [doc], "file_id": [str(file.get("id"))], "key": [str(file.get("id"))], "table_id": [table], "event_id": [event_id]}


def addresses(app: Any, ids: dict[str, list[str]]) -> Iterator[str]:
    for path in sorted({p for p, m in walk(app.routes) if m == "GET"}):
        if path in {"/crew/spaces/{space_id}/events", "/crew/trail/events", "/crew/jobs/events"}:
            continue  # a stream that never ends; refused for a viewer, see its own test
        names = re.findall(r"\{([^}:]+)[^}]*\}", path)
        choices = [ids.get(n) or ["x"] for n in names]
        for picked in itertools.product(*choices):
            address = path
            for name, value in zip(names, picked):
                address = re.sub(r"\{%s(:[^}]*)?\}" % name, value, address, count=1)
            for query in ("", "?q=Axis&limit=200", f"?space_id={ids['space_id'][0]}&kind=deals&days=30&month=2026-01"):
                yield address + query


def leaks(c: TestClient, addresses_: list[str], needles: tuple[bytes, ...] = NEEDLES) -> list[str]:
    found = []
    for address in addresses_:
        r = c.get(address)
        if any(n in r.content for n in needles):
            found.append(address)
    return found


def test_a_viewer_gets_no_money_from_any_route(world: World) -> None:
    viewer = join(world.app, world.owner, "viewer", "Ravi Nair")
    assert (me(viewer)["money"], me(viewer)["activity"]) == (False, False)
    every = list(addresses(world.app, world.ids))
    assert len(every) > 500 and "/crew/company/today" in every and "/crew/company/numbers" in every
    # The walk is not blind: an owner meets the figure in many places.
    seen = leaks(world.owner, every)
    for part in ("/crew/company/today", "/crew/company/deals", "/crew/company/numbers", "/crew/spaces/", "/crew/docs", "/crew/tables", "/crew/activity"):
        assert any(a.startswith(part) for a in seen), f"the figure is not where it was planted: {part}"
    assert leaks(viewer, every) == []
    assert leaks(viewer, every, (LOG_MARK.encode(),)) == []
    data = [a for a in every if a.startswith("/crew/")]
    assert leaks(viewer, data, (b'"amount"', b'"cost_usd"', b'"currency"')) == []
    # What is not money is still there.
    assert viewer.get("/crew/company/accounts").json()["items"][0]["name"] == "Axis"
    task = viewer.get("/crew/company/tasks").json()["items"][0]["title"]
    assert task == f"Collect Axis owes {access.HIDDEN}"
    assert viewer.get("/crew/company/today").json()["deals_no_next_step"] == []
    for closed in ("/crew/company/deals", "/crew/company/numbers", "/crew/billing", "/crew/search", "/crew/docs", "/crew/activity",
                   f"/crew/spaces/{world.ids['space_id'][0]}/events", "/crew/trail/events", "/crew/jobs/events", "/crew/company/history"):
        assert viewer.get(closed).status_code == 403, closed
    assert viewer.get("/crew/bots").json() == []


def test_the_walk_fails_without_the_closed_parts(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    viewer = join(world.app, world.owner, "viewer", "Ravi Nair")
    monkeypatch.setattr(access, "_WITHOUT_MONEY", re.compile(".*"))
    found = leaks(viewer, list(addresses(world.app, world.ids)))
    assert any(a.startswith("/crew/docs") for a in found) and any(a.startswith("/crew/spaces/") for a in found), found


def test_the_walk_fails_without_the_rewrite(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    viewer = join(world.app, world.owner, "viewer", "Ravi Nair")
    monkeypatch.setattr(access, "rewrite", lambda money, activity, path, kind, body: body)
    found = leaks(viewer, list(addresses(world.app, world.ids)))
    assert any(a.startswith("/crew/company/today") for a in found), found


def test_the_owner_switches_each_right_on_for_one_person(world: World) -> None:
    owner = world.owner
    viewer, other = join(world.app, owner, "viewer", "Ravi Nair"), join(world.app, owner, "viewer", "Mei Tan")
    ravi = me(viewer)["id"]
    ok(owner.patch(f"/crew/signin/people/{ravi}", json={"activity": True}))
    assert LOG_MARK in viewer.get("/crew/activity").text and FIGURE not in viewer.get("/crew/activity").text
    assert viewer.get("/crew/activity/cost").status_code == 403, "what the AI calls cost is money"
    assert viewer.get("/crew/company/deals").status_code == 403
    ok(owner.patch(f"/crew/signin/people/{ravi}", json={"money": True}))
    assert FIGURE in viewer.get("/crew/company/deals").text
    assert other.get("/crew/company/deals").status_code == 403
    ok(owner.patch(f"/crew/signin/people/{ravi}", json={"activity": False}))
    assert viewer.get("/crew/activity").status_code == 403
    assert all(e == [] for e in [viewer.get(f"/crew/company/accounts/{world.ids['record_id'][0]}/story").json()["events"]])
    # A new role starts from what that role usually has.
    ok(owner.patch(f"/crew/signin/people/{ravi}", json={"role": "member"}))
    assert (me(viewer)["money"], me(viewer)["activity"]) == (True, True)
    assert owner.patch(f"/crew/signin/people/{me(owner)['id']}", json={"money": False}).status_code == 409
    assert viewer.patch(f"/crew/signin/people/{ravi}", json={"money": True}).status_code == 403


def test_a_member_without_money_cannot_write_or_ask_for_it(world: World) -> None:
    member = join(world.app, world.owner, "member", "Mei Tan")
    ok(world.owner.patch(f"/crew/signin/people/{me(member)['id']}", json={"money": False}))
    assert member.post("/crew/company/deals", json={"title": "x", "amount": "1"}).status_code == 403
    assert member.post(f"/crew/spaces/{world.ids['space_id'][0]}/messages", json={"text": "how much is owed?"}).status_code == 403
    assert member.post("/crew/company/history/1/undo", json={}).status_code == 403
    made = ok(member.post("/crew/company/tasks", json={"title": "Ask for RM 918,273.55"}))
    assert made["title"] == f"Ask for {access.HIDDEN}"


def test_a_helper_working_for_a_person_without_money_is_told_nothing(env: pytest.MonkeyPatch) -> None:  # noqa: F811
    person = signin.Person("p", "Ravi", "r@example.test", "member", money=False)
    mark = signin._person.set(person)
    try:
        assert company_app.run_tool("business_figures", {}, "helper:Aina") == "DENIED: " + access.NO_MONEY
    finally:
        signin._person.reset(mark)


@pytest.mark.parametrize(
    "text",
    ["RM 918,273.55", "rm918273", "918,273", "918273.55", "S$ 12", "MYR 1,200", "1200 ringgit", "$4.5k", "USD 3 million", "RM1.2m"],
)
def test_amounts_in_words_are_covered(text: str) -> None:
    assert access._words(f"please {text} now") == f"please {access.HIDDEN} now"


@pytest.mark.parametrize("text", ["Call on 2026-12-25 at 14:00", "version 1.2.3", "25.12.2026", "Room 1204, 3 people", "Arm 12", "T-12"])
def test_dates_and_counts_are_left_alone(text: str) -> None:
    assert access._words(text) == text
