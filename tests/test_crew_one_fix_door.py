"""Faults a tester playing customers found: the front door, a machine operator without Money, no AI connected,
hidden deals, who a task can be given to, and buttons a Viewer is refused. Each asserts what the person gets."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import machines
from tests.crew_joined import WORDS, Joined
from tests.crew_machines_fake import Plant
from tests.test_crew_signin import (  # noqa: F401  (env is a fixture)
    env,
    join,
    make,
    me,
    owner_of,
    visitor,
)

PAGE = {"accept": "text/html"}
MONEY_FIELDS = {"amount", "currency", "price", "cost", "value", "total_amount", "money", "balance", "revenue", "salary", "rate", "owed", "debt", "paid", "worth"}


@pytest.fixture()
def app(env: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Any]:  # noqa: F811
    from fastapi.testclient import TestClient

    made = make(tmp_path)
    with TestClient(made):
        yield made


# -- the front door -------------------------------------------------------------


def test_in_customer_mode_the_plain_address_is_the_app_and_the_desk_has_its_own(env: pytest.MonkeyPatch, app: Any) -> None:  # noqa: F811
    owner = owner_of(app)
    ben, stranger = join(app, owner, "member", "Ben Ong"), visitor(app)
    assert stranger.get("/", headers=PAGE).headers["location"] == "/signin"
    assert stranger.get("/desk", headers=PAGE).headers["location"] == "/signin?to=owner"
    for who in (owner, ben):
        assert who.get("/", headers=PAGE).headers["location"] == "/app"
    desk = owner.get("/desk", headers=PAGE)
    assert desk.status_code == 200 and "operator desk" in desk.text and "signin-app.js" in desk.text
    assert ben.get("/desk", headers=PAGE).status_code == 403


def test_outside_customer_mode_the_plain_address_is_still_the_desk(env: pytest.MonkeyPatch, app: Any) -> None:  # noqa: F811
    owner = owner_of(app)
    env.delenv("CREW_AUDIENCE")
    assert "operator desk" in owner.get("/", headers=PAGE).text
    assert visitor(app).get("/", headers=PAGE).headers["location"] == "/signin?to=desk"


# -- a machine operator without Money --------------------------------------------


@pytest.fixture()
def plant(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path, monkeypatch)
    made.plant = Plant()  # type: ignore[attr-defined]
    made.dms.plant = made.plant.answer  # type: ignore[attr-defined]
    machines.current().forget()
    vic = made.vic.get("/crew/signin/me").json()["person"]["id"]
    assert made.owner.patch(f"/crew/signin/people/{vic}", json={"money": False, "activity": False}).status_code == 200
    yield made
    made.close()
    machines._CURRENT = None


def fields(node: Any) -> Iterator[tuple[str, Any]]:
    if isinstance(node, dict):
        for k, v in node.items():
            yield k, v
            yield from fields(v)
    elif isinstance(node, list):
        for x in node:
            yield from fields(x)


def filled(plant: Joined) -> None:
    ok = lambda r: r.json() if r.status_code < 300 else pytest.fail(r.text)  # noqa: E731
    deal = ok(plant.owner.post("/crew/company/deals", json={"title": "Golden Crest refit RM 17,013", "amount": "17013", "currency": "MYR", "stage": "quoted"}))["id"]
    task = ok(plant.owner.post("/crew/company/tasks", json={"title": "Change the guard, RM 420 part"}))["id"]
    ok(plant.owner.put("/crew/machines/press-2", json={"cost": "1200", "currency": "MYR"}))
    for kind, ref in (("deal", deal), ("task", task)):
        ok(plant.owner.post("/crew/machines/press-2/waits", json={"kind": kind, "ref": ref, "on": True}))


def test_a_viewer_without_money_sees_the_stop_and_no_amount(plant: Joined) -> None:
    filled(plant)
    whole = plant.vic.get("/crew/machines")
    assert whole.status_code == 200, whole.text
    press = next(c for c in whole.json()["machines"] if c["id"] == "press-2")
    assert press["headline"].startswith("Press 2 stopped") and press["since"] and press["reason"] == "Guard open"
    assert [w["kind"] for w in press["all_waits"]] == ["task"] and whole.json()["can_change"] is False
    one = plant.vic.get("/crew/machines/press-2")
    assert one.status_code == 200 and one.json()["stops"] and one.json()["machine"]["since"]
    for path in ("/crew/machines", "/crew/machines/press-2", "/crew/machines/needs", "/crew/machines/places", "/crew/machines/sensors"):
        got = plant.vic.get(path)
        assert got.status_code == 200, path
        raw = got.text
        assert not MONEY_FIELDS & {k for k, _ in fields(got.json())}, path
        for said in ("RM", "1200", "1,200", "17013", "17,013", "420", "Golden Crest"):
            assert said not in json.dumps([v for _, v in fields(got.json()) if isinstance(v, str) and not v[:4].isdigit()]), (path, said, raw)
    assert plant.vic.get("/crew/machines/choices").status_code == 403
    # the same machine still costs money for who may see it
    assert "RM" in next(c for c in plant.owner.get("/crew/machines").json()["machines"] if c["id"] == "press-2")["cost"]


def test_the_week_is_worked_out_without_a_cost_for_a_person_without_money(plant: Joined, monkeypatch: pytest.MonkeyPatch) -> None:
    """At the source, not only in the gate in front of it: the week was added later, with a cost of its own."""
    filled(plant)
    seen = plant.owner.get("/crew/machines/press-2").json()["week"]
    assert seen["stopped_s"] > 0 and "RM" in seen["cost"]
    monkeypatch.setattr(machines, "_may_see_money", lambda: False)
    week = machines.current().one("press-2")["week"]
    assert week["stopped_s"] == seen["stopped_s"] and not week.get("cost")


def test_a_reading_is_not_covered_as_if_it_were_an_amount(plant: Joined) -> None:
    def big(view: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if view == "machine_signals":
            for r in rows:
                if r.get("unit"):
                    r["value"], r["warn_above"], r["warn_below"], r["means"] = 1250, None, None, ""
        return rows

    plant.plant.change = big  # type: ignore[attr-defined]
    machines.current().forget()
    said = [s["said"] for c in plant.vic.get("/crew/machines").json()["machines"] for s in c["signals"]]
    assert any(s.startswith("1,250") for s in said), said


def test_without_money_nothing_about_a_machine_can_be_changed(plant: Joined) -> None:
    ben = plant.ben.get("/crew/signin/me").json()["person"]["id"]
    assert plant.owner.patch(f"/crew/signin/people/{ben}", json={"money": False}).status_code == 200
    assert plant.ben.get("/crew/machines").json()["can_change"] is False
    assert plant.ben.put("/crew/machines/press-2", json={"cost": "5", "currency": "MYR"}).status_code == 403
    assert plant.ben.get("/crew/machines/choices").status_code == 403


# -- no AI connected --------------------------------------------------------------


def test_without_an_ai_the_question_keeps_a_plain_line_under_it(env: pytest.MonkeyPatch, app: Any) -> None:  # noqa: F811
    env.delenv("CREW_MODEL")
    for name in list(os.environ):
        if name.endswith("_API_KEY"):
            env.delenv(name)
    owner = owner_of(app)
    asked = owner.post("/crew/netie/room", json={"text": "Netie, what did we sell?", "thread": ""})
    assert asked.status_code == 201 and asked.json()["answering"] is False
    for _again in range(2):  # also after the page is loaded again
        lines = owner.get("/crew/netie/room").json()["messages"]
        assert [m["kind"] for m in lines] == ["person", "note"], lines
        assert "No AI" in lines[1]["text"] and "Vault" in lines[1]["text"] and "ask an owner" in lines[1]["text"]
    assert owner.get("/crew/netie/room").json()["model_ok"] is False
    viewer = join(app, owner, "viewer", "Ravi Nair")
    assert viewer.get("/crew/bots/status").json()["model_ok"] is False


# -- who a task can be given to ---------------------------------------------------


def test_the_names_of_the_people_are_there_for_who_does_it(env: pytest.MonkeyPatch, app: Any) -> None:  # noqa: F811
    owner = owner_of(app)
    viewer = join(app, owner, "viewer", "Ravi Nair")
    for who in (owner, viewer):
        assert who.get("/crew/signin/names").json() == {"names": ["Jia Oh", "Ravi Nair"]}
    assert visitor(app).get("/crew/signin/names").status_code == 401


# -- in a browser -------------------------------------------------------------------


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as pw:
        own = next((p for p in ("/usr/bin/google-chrome", "/opt/pw-browsers/chromium-1243/chrome-linux64/chrome") if Path(p).exists()), None)
        try:
            made = pw.chromium.launch(executable_path=own, args=["--no-sandbox", "--no-proxy-server"])
        except sync.Error as exc:
            pytest.skip(f"no Chromium here: {str(exc)[:80]}")
        yield made
        made.close()


@pytest.fixture()
def company(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path, monkeypatch)
    made.plant = Plant()  # type: ignore[attr-defined]
    made.dms.plant = made.plant.answer  # type: ignore[attr-defined]
    machines.current().forget()
    yield made
    made.close()
    machines._CURRENT = None


def window(company: Joined, browser: Any, email: str, width: int = 1280, start: str = "/") -> Any:
    """Signed in through the door, from the plain address, as a person does it."""
    context = browser.new_context(viewport={"width": width, "height": 800})
    company.clients.append(context)
    page = context.new_page()
    page.wrong = []
    page.on("pageerror", lambda e: page.wrong.append(str(e)))
    page.goto(company.base + start)
    page.fill("input[name=email]", email)
    page.fill("input[name=password]", WORDS)
    page.click("button[type=submit]")
    page.wait_for_selector("#page h1")
    return page


def shown(page: Any, text: str) -> int:
    return page.locator(f"#page button:visible:has-text('{text}'), #page a.btn:visible:has-text('{text}')").count()


def rights(company: Joined, who: Any, **change: bool) -> None:
    person = who.get("/crew/signin/me").json()["person"]["id"]
    assert company.owner.patch(f"/crew/signin/people/{person}", json=change).status_code == 200


def fits(page: Any) -> None:
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    assert page.wrong == []


@pytest.mark.parametrize("width", [390, 1280])
def test_signing_in_at_the_plain_address_opens_the_app(company: Joined, browser: Any, width: int) -> None:
    page = window(company, browser, "olga@x.example", width)
    assert page.url.split("#")[0] == company.base + "/app"
    page.goto(company.base + "/")
    page.wait_for_selector("#page h1")
    assert page.url.split("#")[0] == company.base + "/app"
    fits(page)


def test_the_owner_still_reaches_the_desk_through_the_door(company: Joined, browser: Any) -> None:
    context = browser.new_context()
    company.clients.append(context)
    page = context.new_page()
    page.goto(company.base + "/desk")
    page.fill("input[name=email]", "olga@x.example")
    page.fill("input[name=password]", WORDS)
    page.click("button[type=submit]")
    page.wait_for_url(company.base + "/desk*")
    page.wait_for_selector("text=operator desk")


@pytest.mark.parametrize("width", [390, 1280])
def test_the_operator_opens_machines_and_sees_no_money(company: Joined, browser: Any, width: int) -> None:
    filled(company)
    rights(company, company.vic, money=False, activity=False)
    page = window(company, browser, "vic@x.example", width)
    page.goto(company.base + "/app#/machines")
    page.wait_for_selector(".mc-said")
    assert "Press 2 stopped" in page.inner_text("#page")
    page.goto(company.base + "/app#/today")
    page.wait_for_selector("#page .q__b")
    assert "Press 2 stopped" in page.inner_text("#page") and not shown(page, "Make a task")
    page.goto(company.base + "/app#/machines")
    page.wait_for_selector(".mc-said")
    assert not shown(page, "Add a sensor") and not shown(page, "Ask about the machines")
    page.goto(company.base + "/app#/machines/press-2")
    page.wait_for_selector(".mc-why")
    text = page.inner_text("#page")
    assert "Guard open" in text and "An hour costs" not in text and "RM" not in text.split() and "Golden Crest" not in text
    assert not shown(page, "Make a task") and not shown(page, "Change")
    fits(page)


@pytest.mark.parametrize("width", [390, 1280])
def test_home_says_that_no_ai_is_connected(company: Joined, browser: Any, width: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CREW_MODEL")
    for name in list(os.environ):
        if name.endswith("_API_KEY"):
            monkeypatch.delenv(name)
    company.owner.post("/crew/company/tasks", json={"title": "Sweep"})
    page = window(company, browser, "olga@x.example", width)
    page.wait_for_selector(".home__noai")
    assert "No AI is connected" in page.inner_text(".home__noai")
    assert page.locator(".home__noai a").get_attribute("href") == "#/vault"
    assert "Ready" not in page.inner_text(".counter a[href='#/messages/netie']")
    box = page.locator(".home__noai a").bounding_box()
    assert box["height"] >= 40
    fits(page)
    other = window(company, browser, "ben@x.example", width)
    other.wait_for_selector(".home__noai")
    assert "Ask an owner" in other.inner_text(".home__noai") and not other.locator(".home__noai a").count()
    other.goto(company.base + "/app#/messages/netie")
    other.fill(".nt-write textarea", "Netie, what did we sell?")
    other.click(".nt-write button[type=submit]")
    other.wait_for_selector(".nt-note")
    other.reload()
    other.wait_for_selector(".nt-note")
    assert "No AI" in other.inner_text(".nt-log")


@pytest.mark.parametrize("width", [390, 1280])
def test_hidden_deals_are_called_hidden(company: Joined, browser: Any, width: int) -> None:
    account = company.owner.post("/crew/company/accounts", json={"name": "Golden Crest"}).json()["id"]
    assert company.owner.post("/crew/company/deals", json={"title": "Refit", "account_id": account, "stage": "quoted"}).status_code < 300
    rights(company, company.ben, money=False)
    page = window(company, browser, "ben@x.example", width)
    page.goto(company.base + f"/app#/customers/{account}")
    page.wait_for_selector(f"h1[data-record='{account}']")
    text = page.inner_text("#page")
    assert "Deals are hidden for you" in text and "No open deal" not in text and "Nothing is being talked about" not in text
    assert not shown(page, "Add a deal") and shown(page, "Add a task")
    page.goto(company.base + "/app#/customers")
    page.wait_for_selector(".people")
    assert "No open deal" not in page.inner_text("#page") and not shown(page, "New deal")
    fits(page)


@pytest.mark.parametrize("width", [390, 1280])
def test_who_does_it_lists_each_person_once(company: Joined, browser: Any, width: int) -> None:
    assert company.owner.post("/crew/company/tasks", json={"title": "Sweep", "owner": "Olga Owner"}).status_code < 300
    page = window(company, browser, "olga@x.example", width)
    page.goto(company.base + "/app#/tasks")
    page.wait_for_selector("#page h1:has-text('Tasks')")
    page.click("#barAdd" if width < 500 else "#page .head button:has-text('New task')")
    page.click("#coBox summary:has-text('More')")
    options = page.locator("#coBox select[name=owner] option").all_inner_texts()
    assert options[:5] == ["Nobody yet", "You", "Ann Member", "Ben Member", "Vic Viewer"], options
    assert "Olga Owner" not in options and "Somebody else" in options[-1]
    page.fill("#coBox input[name=title]", "Mop")
    page.select_option("#coBox select[name=owner]", label=options[-1])
    page.fill("#coBox input[name=owner_name]", "Pak Ali")
    page.click("#coBox button[type=submit]")
    page.wait_for_selector("#coBox", state="hidden")
    owners = {t["title"]: t["owner"] for t in company.owner.get("/crew/company/tasks").json()["items"]}
    assert owners["Mop"] == "Pak Ali", owners
    fits(page)


@pytest.mark.parametrize("width", [390, 1280])
def test_a_viewer_is_not_offered_what_is_refused(company: Joined, browser: Any, width: int) -> None:
    page = window(company, browser, "vic@x.example", width)
    for path, wait in (("today", ".head h1"), ("customers", ".head h1"), ("tasks", ".head h1"), ("deals", ".head h1")):
        page.goto(company.base + f"/app#/{path}")
        page.reload()
        page.wait_for_selector(f"#page {wait}")
        page.wait_for_timeout(300)
        for text in ("Add a customer", "New customer", "Bring in from your files", "New task", "Add a task", "New deal", "Add your first deal", "New helper"):
            assert not shown(page, text), (path, text)
    account = company.owner.post("/crew/company/accounts", json={"name": "Golden Crest"}).json()["id"]
    page.goto(company.base + f"/app#/customers/{account}")
    page.wait_for_selector(f"h1[data-record='{account}']")
    for text in ("Add a deal", "Add a task", "Add a person", "Edit", "Draft an email", "Add note"):
        assert not shown(page, text), text
    assert not page.locator("#page button[aria-label='Change the name']:visible").count()
    fits(page)
