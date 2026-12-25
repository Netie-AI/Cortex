"""Calendar, booking pages, tables and automations in the whole app: what only shows when they are together."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from CortexOS.crew import calendar_store, netie_loop
from tests.crew_joined import Joined
from tests.crew_netie_fake import call

HOURS = {str(day): [["09:00", "17:00"]] for day in range(7)}


@pytest.fixture()
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path, monkeypatch)
    try:
        yield made
    finally:
        made.close()


def _open_page(app: Joined) -> str:
    """A booking page with its link on. The link."""
    made = app.owner.post("/crew/calendar/pages", json={"title": "Site visit", "hours": HOURS, "notice": 0, "contact": "+60 3-5555 0100"})
    assert made.status_code == 201, made.text
    on = app.owner.post(f"/crew/calendar/pages/{made.json()['id']}/link", json={"on": True})
    assert on.status_code == 200, on.text
    return str(on.json()["link"])


def _book(app: Joined, link: str, name: str) -> httpx.Response:
    """Somebody who has no account here picks the first free time."""
    with httpx.Client(base_url=app.base, timeout=30, trust_env=False) as visitor:
        first = re.search(r"[?&;]t=(\d+)", visitor.get(f"/book/{link}").text)
        assert first, "the page shows a free time"
        return visitor.post(f"/book/{link}", data={"t": first[1], "once": "a", "name": name, "email": "mei@example.com"}, headers={"origin": app.base}, follow_redirects=False)


def test_a_booking_from_outside_reaches_the_calendar_and_sets_off_an_automation_once(app: Joined) -> None:
    link = _open_page(app)
    me = app.owner.get("/crew/when/options").json()["people"][0]
    made = app.owner.post("/crew/when", json={"name": "Booked", "when": {"kind": "booking"}, "do": [{"kind": "task", "text": "Call {Name} about {Time}", "person": me}]})
    assert made.status_code == 201, made.text
    assert app.owner.post(f"/crew/when/{made.json()['id']}/switch", json={"on": True}).status_code == 200
    got = _book(app, link, "Mei")
    assert got.status_code in (302, 303), got.text
    [asked] = app.ann.get("/crew/calendar/bookings").json()["bookings"]
    assert asked["name"] == "Mei"
    for _ in range(3):
        netie_loop.tick()
    [task] = app.owner.get("/crew/company/tasks").json()["items"]
    assert re.fullmatch(r"Call Mei about \w{3} \d+ \w{3} \d{4}, \d\d:\d\d", task["title"]), task["title"]


def test_a_visitor_sees_nothing_of_the_company(app: Joined) -> None:
    link = _open_page(app)
    with httpx.Client(base_url=app.base, timeout=30, trust_env=False) as visitor:
        assert visitor.get(f"/book/{link}").status_code == 200
        for path in ("/crew/calendar", "/crew/calendar/bookings", "/crew/tables", "/crew/when", "/crew/calendar/all.ics", f"/book/{link}/../../crew/tables"):
            assert visitor.get(path).status_code in (401, 403, 404), path


def test_a_viewer_reads_and_changes_nothing(app: Joined) -> None:
    table = app.owner.post("/crew/tables", json={"name": "Vans"}).json()["table"]
    assert app.vic.get(f"/crew/tables/{table}").status_code == 200 and app.vic.get("/crew/calendar?first=2027-01-01&last=2027-01-07").status_code == 200
    for path, body in (("tables", {"name": "x", "columns": []}), (f"tables/{table}/edit", {"cells": []}), ("when", {}), ("calendar/events", {}), ("calendar/pages", {})):
        assert app.vic.post(f"/crew/{path}", json=body).status_code == 403, path


def test_a_private_event_is_busy_for_a_helper_of_someone_else(app: Joined) -> None:
    at = {"start": "2027-01-05T10:00", "end": "2027-01-05T11:00", "tz": "Asia/Kuala_Lumpur"}
    made = app.ann.post("/crew/calendar/events", json={"title": "Secretword doctor", "private": True, **at})
    assert made.status_code == 201, made.text
    space = app.private(app.ben)
    app.say(app.ben, space, "what is on", call("calendar_read", **{"from": "2027-01-01", "to": "2027-01-08"}), "Seen.")
    said = app.told(space)[-1]
    assert "Busy" in said and "ecretword" not in said
    mine = app.private(app.ann)  # her own too: what a helper reads can end up in what it writes
    app.say(app.ann, mine, "what is on", call("calendar_read", **{"from": "2027-01-01", "to": "2027-01-08"}), "Seen.")
    assert "Busy" in app.told(mine)[-1] and "ecretword" not in app.told(mine)[-1]


def test_the_two_new_pages_are_on_the_list_of_pages_and_in_the_guide(app: Joined) -> None:
    pages: Any = app.owner.get("/app").text
    assert 'data-page="calendar"' in pages and 'data-page="tables"' in pages
    for path in ("/co-calendar.js", "/co-calendar.css", "/co-tables.js", "/co-tables.css", "/co-when.js"):
        assert app.owner.get(path).status_code == 200, path
    assert calendar_store.TOOL_NAMES <= netie_loop.ROOM_TOOLS
