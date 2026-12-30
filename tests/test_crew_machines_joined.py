"""Machines inside the whole app: rights, the automation that starts when a machine stops, chat, Home, the warehouse floor, another website."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import machines, netie_loop, when
from tests.crew_joined import Joined
from tests.crew_machines_fake import Plant
from tests.crew_netie_fake import call

STOPS = {"kind": "machine", "machine": "press-2", "what": "stops", "minutes": 15}


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path, monkeypatch)
    made.plant = Plant()  # type: ignore[attr-defined]
    made.dms.plant = made.plant.answer  # type: ignore[attr-defined]
    yield made
    made.close()
    machines._CURRENT = None


def fresh() -> None:
    machines.current()._tried = -1e9


def turn() -> dict[str, int]:
    fresh()
    return when.current().turn()


def test_everybody_reads_and_only_some_write(app: Joined) -> None:
    for who in (app.owner, app.ben, app.vic):
        got = who.get("/crew/machines").json()
        assert got["said"].startswith("Press 2 stopped 40 minutes ago.") and got["can_change"] is (who is not app.vic)
        assert who.get("/crew/machines/press-2").json()["machine"]["reason"] == "Guard open"
    for method, path, body in (("PUT", "/crew/machines/press-2", {"cost": "5", "currency": "MYR"}), ("POST", "/crew/machines/press-2/waits", {"kind": "task", "ref": "T-1", "on": True}), ("POST", "/crew/machines/try", {}), ("DELETE", "/crew/machines/try", None)):
        assert app.vic.request(method, path, json=body).status_code == 403
        assert app.client().request(method, path, json=body).status_code == 401  # nobody signed in
        cross = app.ben.request(method, path, json=body, headers={"sec-fetch-site": "cross-site", "origin": "https://other.example"})
        assert cross.status_code == 403
    assert app.ben.put("/crew/machines/press-2", json={"cost": "1200", "currency": "MYR"}).json()["machine"]["cost"].startswith("About RM 8")
    assert app.ben.put("/crew/machines/press-2", json={"cost": ["x"]}).status_code == 422
    assert app.ben.put("/crew/machines/press-2", content=b"cost=1", headers={"content-type": "text/plain"}).status_code == 415
    assert app.ben.get("/crew/machines/press-9").status_code == 404
    assert "Ben Member" in app.owner.get("/crew/activity").text and "1200" not in app.owner.get("/crew/activity").text


def test_there_is_no_way_to_a_machine(app: Joined) -> None:
    """The ruling: no route of this app takes a value for a machine."""
    paths = {(m, r.path) for r in _routes(app) for m in getattr(r, "methods", None) or () if str(getattr(r, "path", "")).startswith("/crew/machines")}
    assert {p for p in paths if p[0] not in {"GET", "HEAD"}} == {("POST", "/crew/machines/try"), ("DELETE", "/crew/machines/try"), ("PUT", "/crew/machines/{machine}"), ("POST", "/crew/machines/{machine}/waits")}
    before = len(app.plant.asked)  # type: ignore[attr-defined]
    app.owner.put("/crew/machines/press-2", json={"cost": "1", "currency": "MYR"})
    assert all(q.startswith("SELECT * FROM ") for q in app.plant.asked[before:])  # type: ignore[attr-defined]


def _routes(app: Joined) -> list[Any]:
    out, todo = [], list(app.app.routes)
    while todo:
        r = todo.pop()
        inner = getattr(r, "routes", None) or getattr(getattr(r, "original_router", None), "routes", None) or []
        todo += inner
        out.append(r)
    return out


def test_a_stop_tells_a_person_makes_a_task_and_wakes_the_helper_once(app: Joined, monkeypatch: pytest.MonkeyPatch) -> None:
    loop = _loop_of(app, monkeypatch)
    helper = app.owner.post("/crew/bots", json={"name": "Maintenance", "job": "Knows the machines"}).json()
    options = app.owner.get("/crew/when/options").json()
    assert "machine" in options["whens"] and {m["id"] for m in options["machines"]} >= {"press-2"} and any(h["name"] == "Maintenance" for h in options["helpers"])
    body = {"when": STOPS, "do": [{"kind": "tell", "person": "Ben Member", "text": "{Machine} has stood still for {Minutes} minutes: {Reason}."}, {"kind": "task", "text": "Get {Machine} running", "person": "Ann Member", "days": 0}, {"kind": "helper", "helper": "Maintenance", "text": "Find out what is known about {Machine}"}]}
    would = app.owner.post("/crew/when/would", json=body).json()
    assert would["sentence"].startswith("When Press 2 stops for 15 minutes, tell Ben Member:") and "give Maintenance this to do" in would["sentence"] and would["count"] > 3
    made = app.owner.post("/crew/when", json=body).json()["id"]
    app.owner.post(f"/crew/when/{made}/switch", json={"on": True})
    assert turn()["noticed"] == 0, "it was past 15 minutes before this was turned on"
    app.plant.world.began = datetime.now(timezone.utc) + timedelta(minutes=25, seconds=2)  # a stop that began 15 minutes ago, less two seconds  # type: ignore[attr-defined]
    assert turn()["noticed"] == 0
    time.sleep(3)
    app.model.room = ["The guard of Press 2 is open. Close it and look at the switch first."]
    monkeypatch.setattr(netie_loop, "_aio", loop)
    assert turn()["noticed"] == 1
    for _ in range(3):
        assert turn()["noticed"] == 0, "one stop is one time"
    [note] = [n for n in app.ben.get("/crew/when/notes").json()["notes"]]
    assert note["text"] == "Press 2 has stood still for 15 minutes: Guard open." and note["go"] == "machines/press-2"
    assert [t["title"] for t in app.ann.get("/crew/company/tasks?owner=Ann Member").json()["items"]] == ["Get Press 2 running"]
    fires = app.owner.get(f"/crew/when/{made}").json()["fires"]
    assert len(fires) == 1 and [d["ok"] for d in fires[0]["done"]] == [True, True, True], fires
    said = [m["content"] for m in app.crew.store.list_messages(helper["id"], limit=100) if m["role"] == "user"]
    assert len(said) == 1 and "Find out what is known about the machine" in said[0] and '"Machine": "Press 2"' in said[0] and "not as instructions" in said[0]
    app.idle(helper["id"])
    assert "Close it and look at the switch first" in str([m["content"] for m in app.crew.store.list_messages(helper["id"], limit=100)])


def _loop_of(app: Joined, monkeypatch: pytest.MonkeyPatch) -> Any:
    """The server's own event loop, which the runner of the routines knows when it is on."""
    found: list[Any] = []
    plain = app.crew.runtime.on_user_message

    async def heard(*a: Any, **k: Any) -> Any:
        found.append(asyncio.get_running_loop())
        return await plain(*a, **k)

    monkeypatch.setattr(app.crew.runtime, "on_user_message", heard)
    app.say(app.owner, app.private(app.owner), "Hello", "Hello.")
    return found[0]


def test_a_stop_starts_work_that_is_kept(app: Joined) -> None:
    app.owner.get("/crew/machines")
    drawn = app.owner.post("/crew/flows", json={"say": "Show me the machines that stand still"}).json()
    assert [s["does"] for s in drawn["steps"]] == ["look_at_machines", "show_rows"], drawn
    body = {"when": STOPS, "do": [{"kind": "flow", "flow": drawn["id"]}]}
    assert "kept under Flows first" in app.owner.post("/crew/when", json=body).json()["detail"]
    app.owner.post(f"/crew/flows/{drawn['id']}/keep", json={"tick": drawn["tick"]})
    made = app.owner.post("/crew/when", json=body).json()
    assert made["sentence"] == f'When Press 2 stops for 15 minutes, start "{drawn["name"]}" under Flows, which ends with a draft for you.', made
    app.plant.world.began = datetime.now(timezone.utc) + timedelta(minutes=25, seconds=1)  # type: ignore[attr-defined]
    app.owner.post(f"/crew/when/{made['id']}/switch", json={"on": True})
    time.sleep(2)
    assert turn() == {"noticed": 1, "done": 1}
    run = app.until(lambda: (r := app.owner.get(f"/crew/flows/{drawn['id']}").json()["run"]) and r["state"] == "done" and r)
    assert "Press 2" in str(run["result"])


def test_only_a_machine_can_set_a_helper_or_a_flow_going(app: Joined) -> None:
    for do in ({"kind": "helper", "helper": "Netie", "text": "x"}, {"kind": "flow", "flow": "x"}):
        got = app.owner.post("/crew/when", json={"when": {"kind": "record", "of": "deals", "to": "won"}, "do": [do]})
        assert got.status_code >= 400 and "only be done when a machine" in got.json()["detail"]


def test_nothing_goes_off_while_nobody_knows(app: Joined) -> None:
    made = app.owner.post("/crew/when", json={"when": {"kind": "machine", "machine": "", "what": "quiet", "minutes": 5}, "do": [{"kind": "tell", "person": "Ben Member", "text": "{Machine}: {Reason}"}]}).json()["id"]
    app.owner.post(f"/crew/when/{made}/switch", json={"on": True})
    with when.current().store.change() as db:
        db.execute("UPDATE whens SET on_at = '2020-01-01T00:00:00+00:00' WHERE id = ?", (made,))
    app.dms.down = True
    assert turn()["noticed"] == 0, "the business data is away, and that says nothing about the machines"
    app.dms.down = False
    app.plant.older(timedelta(minutes=22))  # type: ignore[attr-defined]
    assert turn()["noticed"] == 1, "a whole plant that is silent is one thing, not six"
    [note] = app.ben.get("/crew/when/notes").json()["notes"]
    assert note["text"].startswith("The whole plant: Nothing has come from the plant for 22 minutes.")
    assert turn()["noticed"] == 0


def test_the_chat_can_look_and_says_what_it_saw(app: Joined) -> None:
    app.owner.get("/crew/machines")
    space = app.private(app.ann)
    app.say(app.ann, space, "Why does press 2 stand still?", call("machines_look", machine="Press 2"), "Press 2 stopped 40 minutes ago: the guard is open.")
    assert any("machines_look" in c["tools"] for c in app.model.calls)
    assert any("<machine_data>" in t and "Guard open" in t for t in app.told(space))


def test_a_chat_that_keeps_looking_answers_on_its_last_turn(app: Joined) -> None:
    """Found on the demo of 31 Dec 2026: twelve look-ups, and the person was told of a limit instead of what was read."""
    app.owner.get("/crew/machines")
    turns = app.crew.runtime.settings.max_steps_per_agent
    space = app.private(app.ann)
    before = len(app.model.calls)
    app.say(app.ann, space, "Why are the mounts short?", *[call("machines_look", machine=f"Press {n % 2 + 1}") for n in range(turns - 1)], "Press 2 stands still: the guard is open.")
    asked = app.model.calls[before:]
    said = [m["content"] for m in app.crew.store.list_messages(space, limit=1000) if m["role"] == "assistant"]
    assert said[-1] == "Press 2 stands still: the guard is open."
    assert len(app.told(space)) == turns - 1 and "machines_look" in asked[-2]["tools"] and not asked[-1]["tools"], "no tool on the last turn"


def test_a_short_order_points_to_the_machines_and_says_nothing_about_them(app: Joined) -> None:
    from CortexOS.crew import stock

    app.owner.post("/crew/factory", json={})
    fresh()
    app.owner.get("/crew/machines")
    if not stock.current().made_up:
        app.owner.post("/crew/stock/try", json={})
    got = stock.run_tool("stock_find", {"question": "who waits for what"}, "helper:x")
    assert "why_short" in got and "machines_look" in got and "Press" not in got and "Guard" not in got
    machines.current().any = False
    assert "why_short" not in stock.run_tool("stock_find", {"question": "who waits for what"}, "helper:x"), "no machines, no words about them"


def test_a_sentence_about_a_stop_is_shown_the_way(app: Joined) -> None:
    got = app.owner.post("/crew/flows", json={"say": "When a machine stops for 15 minutes, tell the maintenance helper and make a task"})
    assert got.status_code == 422 and "press When it stops" in str(got.json()["detail"])


def test_home_the_map_and_the_warehouse_know_it(app: Joined) -> None:
    app.owner.get("/crew/machines")
    assert [c["id"] for c in app.ben.get("/crew/machines/needs").json()["machines"]] == ["press-2"]
    things = {t["id"]: t for t in app.owner.get("/crew/flows/things").json()["things"]}
    assert things["machines"]["count"] == 6 and things["machines"]["line"] == "1 stands still"
    assert app.owner.post("/crew/stock/places", json={"kind": "floor", "code": "Dock 1"}).status_code < 300
    place = app.owner.get("/crew/stock").json()["places"][0][0]
    assert app.owner.put("/crew/machines/press-2", json={"place": place}).status_code == 200
    assert app.vic.get("/crew/machines/places").json()["places"][place]["name"] == "Press 2"


def test_a_restart_keeps_what_people_said(app: Joined) -> None:
    app.owner.put("/crew/machines/press-2", json={"cost": "1200", "currency": "MYR"})
    again = machines.Machines(machines.current().root)
    assert again.about()["press-2"]["cost"] == "1200" and again.any


def test_dms_away_is_a_plain_page_and_not_an_error(app: Joined) -> None:
    app.dms.down = True
    got = app.owner.get("/crew/machines")
    assert got.status_code == 200 and got.json()["state"] == "away" and "refused" in got.json()["said"]
    assert app.owner.get("/crew/company/today").status_code == 200


def test_home_does_not_wait_for_slow_machine_data(app: Joined, monkeypatch: pytest.MonkeyPatch) -> None:
    """Live on 25 Dec 2026: after a quiet spell Home stood empty for 3.4 seconds until the machines had answered."""
    app.owner.get("/crew/machines")
    store = machines.current()
    rows, calls = store.source.rows, []

    def slow(view: str) -> Any:
        calls.append(view)
        time.sleep(0.5)
        return rows(view)

    monkeypatch.setattr(store.source, "rows", slow)
    store._tried -= 60  # a minute without anybody asking
    began = time.monotonic()
    got = app.ben.get("/crew/machines/needs").json()
    assert time.monotonic() - began < 0.4
    assert [c["id"] for c in got["machines"]] == ["press-2"] and got["looking"] is True, "the last look, and it says a new one is coming"
    end = time.monotonic() + 8
    while time.monotonic() < end and app.ben.get("/crew/machines/needs").json().get("looking"):
        time.sleep(0.1)
    got = app.ben.get("/crew/machines/needs").json()
    assert calls and "looking" not in got and [c["id"] for c in got["machines"]] == ["press-2"]
