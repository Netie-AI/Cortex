"""From a figure in Crew to its question in DMS (docs/SUITE.md, "The way back to DMS"): on Numbers, on Home and under an answer of Netie.

The whole app with sign-in, in a real browser. DMS is the stand-in of the other tests, and it is in the list of apps. Only a link: Crew sends
nothing, and the person presses in DMS to ask.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from CortexOS.crew import company_app, suite, suite_list
from tests.crew_netie_fake import SGT, Clock, Dms, call
from tests.crew_whole import SPACE, Whole, chromium

PHONE = {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True}
LINK, SOME = "a.in-dms", "button.in-dms"
OCTOBER = "How much did Sinar Jaya buy in October 2026?"


def question(of: str) -> dict[str, str]:
    return {"name": of, "question": f"What is {of.lower()}?", "space": SPACE}


class World:
    def __init__(self, whole: Whole, base: str, dms: Dms, browser: Any) -> None:
        self.whole, self.base, self.dms, self.browser = whole, base, dms, browser
        self.owner, self.contexts = whole.owner(), []
        self.list()

    def list(self, *, dms: bool = True, viewers: bool = False) -> None:
        apps = [{"id": "crew", "url": self.base + "/app"}, {"id": "deck", "url": "http://127.0.0.1:9/"}]
        apps += [{"id": "dms", "url": self.dms.base + "/", "viewers": viewers}] if dms else []
        (self.whole.folder / "suite.json").write_text(json.dumps({"apps": apps}), encoding="utf-8")

    def open(self, at: str, who: Any = None, *, host: str = "127.0.0.1", before: Any = None, **more: Any) -> Any:
        context, base = self.browser.new_context(**{"viewport": {"width": 1440, "height": 900}, **more}), self.base.replace("127.0.0.1", host)
        self.contexts.append(context)
        context.add_cookies([{"name": c.name, "value": c.value, "url": base} for c in (who or self.owner).cookies.jar])
        page = context.new_page()
        page.wrong, page.sent = [], []
        page.on("pageerror", lambda e: page.wrong.append(str(e)))
        page.on("request", lambda r: page.sent.append(r.url) if r.method != "GET" and "/crew/bells/" not in r.url else None)  # what the page listens to is no message
        if before:
            before(page)
        page.goto(f"{base}/app#/{at}")
        page.wait_for_selector("body[data-edition] #page > *")
        return page

    def talk(self, *steps: Any, thread: str = "") -> tuple[str, dict[str, Any]]:
        """One question to Netie and the answer, as the page gets it."""
        thread = thread or self.owner.post("/crew/netie/threads", json={}).json()["id"]
        self.whole.model.room = list(steps)
        assert self.owner.post("/crew/netie/room", json={"text": "How are we doing?", "thread": thread}).status_code == 201
        time.sleep(0.2)
        self.whole.idle(thread)
        return thread, self.owner.get("/crew/netie/room", params={"thread": thread}).json()["messages"][-1]

    def says(self, text: str, **more: Any) -> None:
        self.dms.says = {"text": text, "badge": "l2_validated", "as_of": "2026-12-18", "rows": [{"customer": "Sinar Jaya", "sales": "41200.00"}], "sql": "SELECT 1", **more}

    def figures(self, change: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
        """Every figure as DMS sends it from now on."""
        was = self.dms.view
        self.dms.view = lambda: {**was(), "tiles": [change(t) for t in was()["tiles"]]}  # type: ignore[method-assign]
        company_app._views.kept.clear()
        self.owner.get("/crew/company/numbers")

    def close(self) -> None:
        for one in self.contexts:
            one.close()


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    with chromium() as made:
        yield made


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, browser: Any) -> Iterator[World]:
    monkeypatch.setattr(suite, "health", suite_list.Health())
    monkeypatch.delenv(suite.FILE_ENV, raising=False)
    dms = Dms(Clock(datetime.now(SGT)))
    whole = Whole(tmp_path, monkeypatch, signed=True, CREW_EDITION="business", CREW_DMS_URL=dms.base)
    with whole.serve() as base:
        made = World(whole, base, dms, browser)
        yield made
        made.close()
    whole.close()


def asks(address: str) -> dict[str, str]:
    """What DMS reads in it: apps/ui/src/lib/askLink.ts there."""
    return {k: v[0] for k, v in parse_qs(urlsplit(address).fragment).items()}


def go(page: Any, press: Any) -> str:
    """Where a press goes. Crew stays open beside it, and nothing was sent."""
    was, page.sent[:] = page.url, []
    with page.expect_popup() as new:
        press()
    there = new.value.url
    new.value.close()
    assert page.url == was and page.sent == [] and page.wrong == []
    return there


# -- the server: what an answer asked --------------------------------------------------------------


def test_an_answer_says_what_it_asked_dms(world: World) -> None:
    world.owner.get("/crew/company/numbers")
    world.says("Sinar Jaya bought for RM 41,200.00 in October 2026.")
    asked = lambda *steps: world.talk(*steps)[1]["asked"]  # noqa: E731
    assert asked(call("business_figures", figure="sales_by_month"), "Sales were RM 465,520.00.") == [question("Sales by month")]
    assert asked(call("business_figures", figure="owed, low_stock"), call("ask_business", question=OCTOBER), "Two things.") == [question("Money owed to you"), question("Reorder now"), {"name": OCTOBER, "question": OCTOBER, "space": SPACE}]
    assert asked(call("ask_business", question=OCTOBER), call("ask_business", question=OCTOBER), "Once is enough.") == [{"name": OCTOBER, "question": OCTOBER, "space": SPACE}]
    assert asked("Your [Sales by month](netie:figures/sales_by_month) went up.") == [question("Sales by month")], "a figure that the words name"
    assert len(asked(*(call("ask_business", question=f"How much in week {i}?") for i in range(8)), "A lot.")) == 6, "a menu that can be read"


def test_what_was_not_asked_is_not_made_up(world: World) -> None:
    world.owner.get("/crew/company/numbers")
    assert world.talk(call("business_figures"), "All is well.")[1]["asked"] == [], "the list of all figures says nothing about which one was used"
    assert world.talk(call("my_tasks"), "Two tasks.")[1]["asked"] == []
    thread, before = world.talk(call("business_figures", figure="owed"), "They owe you.")
    assert before["asked"] == [question("Money owed to you")] and world.talk("You are welcome.", thread=thread)[1]["asked"] == [], "the answer before it"
    assert world.talk(call("business_figures", figure="no_such_figure"), "I found nothing.")[1]["asked"] == []
    world.says("I cannot tell from this data.", abstained=True, badge="abstain")
    assert world.talk(call("ask_business", question=OCTOBER), "I could not find out.")[1]["asked"] == [], "DMS gave no answer"
    world.figures(lambda t: {k: v for k, v in t.items() if k != "question"})
    assert world.talk(call("business_figures", figure="sales_by_month"), "Sales went up.")[1]["asked"] == [], "a figure without a question"


# -- the pages ---------------------------------------------------------------------------------------


def test_on_numbers_every_figure_opens_its_question(world: World) -> None:
    page = world.open("numbers")
    page.wait_for_selector(f"#page [data-tile-id] {LINK}[href]")
    tiles = {t["id"]: t for t in world.dms.view()["tiles"]}
    shown = page.evaluate("[...document.querySelectorAll('#page [data-tile-id]')].map((e) => [e.dataset.tileId, [...e.querySelectorAll('.in-dms')].map((a) => a.href)])")
    assert [i for i, _ in shown] == ["sales_by_month", "overdue_customers", "low_stock"]
    for i, ways in shown:
        assert len(ways) == 1 and ways[0].startswith(world.dms.base + "/#ask=") and asks(ways[0]) == {"ask": tiles[i]["question"], "space": SPACE}
    # The figures at the top come from more than one question, so the person says which. Two figures of one question are one line.
    page.click(f".figs {SOME}")
    page.wait_for_selector(".menu.is-open")
    assert page.locator(".menu .menu__i").all_inner_texts() == ["Sales by month", "Money owed to you"]
    assert asks(go(page, page.get_by_role("menuitem", name="Money owed to you").click)) == {"ask": "What is money owed to you?", "space": SPACE}
    at = page.locator("[data-tile-id=low_stock] " + LINK)
    assert at.inner_text() == "Open in DMS" and at.get_attribute("aria-label") == "Open in DMS: Reorder now"
    assert asks(go(page, at.click)) == {"ask": "What is reorder now?", "space": SPACE}


def test_on_home_the_same(world: World) -> None:
    late = (datetime.now(SGT) - timedelta(days=2)).date().isoformat()
    assert world.owner.post("/crew/company/tasks", json={"title": "Call Sinar Jaya", "due_on": late}).status_code in {200, 201}
    page = world.open("today")
    page.click(f"#page .figs {SOME}")
    page.wait_for_selector(".menu.is-open")
    page.keyboard.press("ArrowDown")
    assert asks(go(page, lambda: page.keyboard.press("Enter"))) == {"ask": "What is money owed to you?", "space": SPACE}
    assert page.locator("#page .figs a.fig").count() == 3, "the figures themselves still go to Numbers"


def test_under_an_answer_of_netie(world: World) -> None:
    world.owner.get("/crew/company/numbers")
    world.says("Sinar Jaya bought for RM 41,200.00 in October 2026.")
    one, _ = world.talk(call("ask_business", question=OCTOBER), "Sinar Jaya bought for RM 41,200.00 in October 2026.")
    page = world.open("messages/" + one, **PHONE)
    link = page.locator(f"#page .nt-m--netie {LINK}[href]")
    link.wait_for()
    assert link.bounding_box()["height"] >= 44 and page.evaluate("document.documentElement.scrollWidth") == 390
    assert asks(go(page, link.tap)) == {"ask": OCTOBER, "space": SPACE}
    two, _ = world.talk(call("business_figures", figure="sales_by_month,owed"), "Sales went up, and customers owe more.")
    page = world.open("messages/" + two)
    page.click(f"#page .nt-m--netie {SOME}")
    page.wait_for_selector(".menu.is-open")
    assert page.locator(".menu .menu__i").all_inner_texts() == ["Sales by month", "Money owed to you"]
    none, _ = world.talk(call("my_tasks"), "Two tasks are late.")
    page = world.open("messages/" + none)
    page.wait_for_selector("#page .nt-m--netie")
    assert page.locator(".in-dms").count() == 0


def test_without_dms_in_the_list_there_is_nothing(world: World) -> None:
    thread, _ = world.talk(call("ask_business", question=OCTOBER), "Nothing yet.")
    world.list(dms=False)
    for at, there in (("numbers", "#page [data-tile-id=low_stock] .origin"), ("messages/" + thread, "#page .nt-m--netie")):
        page = world.open(at)
        page.wait_for_selector(there)
        page.wait_for_load_state("networkidle")
        assert [e for e in page.locator(".in-dms").all() if e.is_visible()] == []
    for there in ("calendar", "numbers"):  # the list is known by now, so there is no place kept for it either
        page.evaluate("(at) => { location.hash = '#/' + at; }", there)
        page.wait_for_selector("#page [data-tile-id=low_stock] .origin" if there == "numbers" else ".page--calendar")
    assert page.locator(".in-dms").count() == 0
    # A viewer has the apps that an owner opened to viewers.
    vic = world.whole.join(world.owner, "Vic Viewer", "viewer")
    who = vic.get("/crew/signin/me").json()["person"]["id"]
    assert world.owner.patch(f"/crew/signin/people/{who}", json={"money": True}).status_code == 200
    for viewers in (False, True):
        world.list(viewers=viewers)
        page = world.open("numbers", vic)
        page.wait_for_selector("#page [data-tile-id=low_stock] .origin")
        page.wait_for_load_state("networkidle")
        assert page.locator(f"#page [data-tile-id=low_stock] {LINK}[href]").count() == int(viewers)


def test_a_list_that_comes_late_moves_nothing(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """An app that does not answer holds the list back for two seconds. The figures do not wait for it, and stay where they are."""
    ask, came = suite._look, threading.Event()
    monkeypatch.setattr(suite, "_look", lambda apps: (came.wait(20), ask(apps))[1])
    where = "() => [...document.querySelectorAll('#page h2, #page .origin, #page .btn, #page tr')].map((e) => { const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top)]; })"
    for size in ({}, PHONE):
        came.clear()
        page = world.open("numbers", **size)
        link = page.locator(f"#page [data-tile-id=low_stock] {LINK}")
        link.wait_for(state="attached")
        page.wait_for_timeout(600)
        assert not link.is_visible() and link.get_attribute("href") is None
        was = page.evaluate(where)
        came.set()
        page.wait_for_selector(f"#page [data-tile-id=low_stock] {LINK}[href]")
        assert link.is_visible() and page.evaluate(where) == was


def test_home_keeps_the_place_of_figures_that_are_on_their_way(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    read, came = company_app._Views.get, threading.Event()
    monkeypatch.setattr(company_app._Views, "get", lambda self, *a, **k: (came.wait(20), read(self, *a, **k))[1])
    late = (datetime.now(SGT) - timedelta(days=2)).date().isoformat()
    world.owner.post("/crew/company/tasks", json={"title": "Call Sinar Jaya", "due_on": late})
    below = "() => Math.round(document.querySelector('#page .since').getBoundingClientRect().top)"
    for size in ({}, PHONE, {**PHONE, "viewport": {"width": 347, "height": 760}}):
        came.clear()
        page = world.open("today", **size)
        page.wait_for_selector("#page .figs .bone")
        page.wait_for_timeout(500)
        was = page.evaluate(below)
        assert [e for e in page.locator("#page .in-dms").all() if e.is_visible()] == [], "a way to a figure that is not there yet"
        came.set()
        page.wait_for_selector(f"#page .figs {SOME}")
        assert page.locator("#page .figs .bone").count() == 0 and page.evaluate(below) == was


def test_a_phone_the_keys_and_another_name_of_the_machine(world: World) -> None:
    page = world.open("numbers", **PHONE)
    page.wait_for_selector(f"#page [data-tile-id] {LINK}[href]")
    assert page.evaluate("[document.documentElement.scrollWidth, ...[...document.querySelectorAll('.in-dms')].filter((e) => e.getBoundingClientRect().height < 44).map((e) => e.outerHTML)]") == [390]
    page = world.open("numbers", host="localhost")
    link = page.locator("[data-tile-id=sales_by_month] " + LINK)
    page.wait_for_selector(f"[data-tile-id=sales_by_month] {LINK}[href]")
    link.focus()
    there = go(page, lambda: page.keyboard.press("Enter"))
    assert there.startswith(world.dms.base.replace("127.0.0.1", "localhost") + "/#ask=") and asks(there)["ask"] == "What is sales by month?"


def test_a_question_that_is_too_long_for_an_address_opens_dms(world: World) -> None:
    world.figures(lambda t: {**t, "question": "How much, in " + "Kuala Lumpur and " * 130 + "Ipoh?"})
    page = world.open("numbers")
    page.wait_for_selector(f"#page [data-tile-id] {LINK}[href]")
    assert page.locator("[data-tile-id=low_stock] " + LINK).get_attribute("href") == world.dms.base + "/"


def test_a_figure_without_a_question_has_no_link(world: World) -> None:
    world.figures(lambda t: {k: v for k, v in t.items() if k != "question" or t["id"] == "sales_by_month"})
    page = world.open("numbers")
    page.wait_for_selector(f"#page [data-tile-id=sales_by_month] {LINK}[href]")
    assert page.locator("#page [data-tile-id=low_stock] .in-dms").count() == 0
    assert page.locator(f"#page .figs {LINK}").get_attribute("aria-label") == "Open in DMS: Sales by month", "one question is left at the top, so it is a link and no menu"
