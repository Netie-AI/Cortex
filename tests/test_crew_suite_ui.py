"""The other Netie apps in Crew's own screens: the menu at the top left, the owner's page, and work that is handed over.

The whole app with sign-in, in a real browser; the other apps are small servers on this machine (docs/SUITE.md).
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlencode

import pytest

from CortexOS.crew import questions, suite, suite_list
from tests.crew_whole import PASSWORD, Whole, chromium
from tests.test_crew_suite import Page

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "CortexOS" / "crew" / "ui"
PHONE = {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True}
MARKUP = "<img src=x onerror=window.pwned=1>"


class World:
    """Crew on a port, three people, and three other apps: DMS and AirGPT answer, Deck Studio does not."""

    def __init__(self, whole: Whole, base: str, browser: Any) -> None:
        self.whole, self.base, self.browser = whole, base, browser
        self.dms, self.air, self.deck = Page(), Page(), Page()
        self.deck.close()
        self.owner = whole.owner()
        self.ben, self.vic = whole.join(self.owner, "Ben Member"), whole.join(self.owner, "Vic Viewer", "viewer")
        self.contexts: list[Any] = []

    @property
    def apps(self) -> list[dict[str, Any]]:
        return [
            {"id": "crew", "name": "Crew", "url": self.base + "/app"},
            {"id": "dms", "name": "DMS", "url": self.dms.base + "/", "viewers": True},
            {"id": "airgpt", "name": "AirGPT", "url": self.air.base + "/"},
            {"id": "deck", "name": "Deck Studio", "url": self.deck.base + "/"},
        ]

    def put(self, value: Any) -> Path:
        path = self.whole.folder / "suite.json"
        path.write_text(value if isinstance(value, str) else json.dumps({"apps": value}), encoding="utf-8")
        return path

    def kept(self) -> list[Any]:
        return json.loads((self.whole.folder / "suite.json").read_text(encoding="utf-8"))["apps"]

    @staticmethod
    def until(true: Any, seconds: float = 10) -> None:
        end = time.monotonic() + seconds
        while not true():
            assert time.monotonic() < end, "it did not come"
            time.sleep(0.05)

    def open(self, who: Any, at: str = "today", *, host: str = "127.0.0.1", **more: Any) -> Any:
        context = self.browser.new_context(**{"viewport": {"width": 1280, "height": 850}, **more})
        self.contexts.append(context)
        base = self.base.replace("127.0.0.1", host)
        if who is not None:
            context.add_cookies([{"name": c.name, "value": c.value, "url": base} for c in who.cookies.jar])
        page = context.new_page()
        page.errors, page.wrote = [], []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.on("request", lambda r: page.wrote.append((r.method, r.url.replace(base, ""))) if r.method != "GET" else None)
        page.goto(f"{base}/app#/{at}")
        if who is not None:
            page.wait_for_selector("body[data-edition] #page > *")
            page.wait_for_load_state("networkidle")
        return page

    def close(self) -> None:
        for one in self.contexts:
            one.close()
        self.dms.close()
        self.air.close()


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    with chromium() as made:
        yield made


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, browser: Any) -> Iterator[World]:
    monkeypatch.setattr(suite, "health", suite_list.Health())
    monkeypatch.delenv(suite.FILE_ENV, raising=False)
    whole = Whole(tmp_path, monkeypatch, signed=True, CREW_EDITION="business")
    with whole.serve() as base:
        made = World(whole, base, browser)
        made.put(made.apps)
        yield made
        made.close()
    whole.close()


def show(page: Any) -> None:
    phone = page.viewport_size["width"] <= 760
    (page.tap if phone else page.click)("#barWs" if phone else "#brand")
    page.wait_for_selector(".menu.is-open")
    page.wait_for_timeout(300)


def lines(page: Any) -> list[str]:
    return page.evaluate("() => [...document.querySelectorAll('.menu > *')].filter((x) => x.checkVisibility()).map((x) => x.tagName === 'HR' ? '-' : x.innerText.replace(/\\s+/g, ' ').trim())")


# -- the menu ------------------------------------------------------------------------------------


def test_the_apps_come_first_and_the_rest_of_the_menu_stays(world: World) -> None:
    helper = world.owner.post("/crew/bots", json={"name": "Stock", "job": ""}).json()["id"]
    for text in ("Which one?", "How many?"):
        questions.store_for(world.whole.folder).ask(helper, "Stock", {"question": text, "options": [{"label": "A"}, {"label": "B"}]})
    page = world.open(world.owner)
    show(page)
    got = lines(page)
    assert got[:10] == ["Crew 2 2 need you", "DMS", "AirGPT", "Deck Studio Not answering", "Edit apps", "-", "Business", "Personal", "-", "Install Netie"]
    assert got[-1] == "Your account, Olga Owner" and "-" not in got[10:], f"what other parts add stands with the rest, after the apps: {got}"
    assert page.evaluate("() => [...document.querySelectorAll('.menu a')].map((a) => a.href)") == [world.dms.base + "/", world.air.base + "/", world.deck.base + "/"], "grey, not gone"
    heard = page.locator(".menu").aria_snapshot()
    assert '- menuitemradio "Crew 2 need you" [checked]' in heard and '- menuitem "Deck Studio Not answering"' in heard and '- menuitem "DMS"' in heard
    left = page.evaluate("() => [...document.querySelectorAll('.menu__i')].map((r) => { const w = document.createTreeWalker(r.querySelector('span'), NodeFilter.SHOW_TEXT).nextNode(), g = document.createRange(); g.selectNode(w); return Math.round(g.getBoundingClientRect().left); })")
    assert len(set(left)) == 1, f"every word starts on one line: {left}"
    page.click(".menu >> text=Personal")
    page.wait_for_function("() => document.body.dataset.edition === 'personal'")
    assert not page.errors


def test_the_keyboard_goes_through_it_and_out_to_an_app(world: World) -> None:
    page = world.open(world.ben)
    page.focus("#brand")
    page.keyboard.press("Enter")
    page.wait_for_selector(".menu.is-open")
    now = "document.activeElement.querySelector('.sw__t')?.textContent || document.activeElement.textContent"
    assert page.evaluate(now) == "Crew"
    for key, there in (("ArrowDown", "DMS"), ("ArrowDown", "AirGPT"), ("End", "Your account, Ben Member"), ("d", "DMS")):
        page.keyboard.press(key)
        assert page.evaluate(now) == there
    page.keyboard.press("Space")
    page.wait_for_url(world.dms.base + "/")
    asked = [h for p, h in world.dms.asked if "netie-suite" not in h["user-agent"]]
    assert asked and "referer" not in asked[0] and "crew_session" not in json.dumps(asked[0]).replace(json.dumps(asked[0].get("cookie", "")), "")


def test_an_app_can_be_opened_beside(world: World) -> None:
    page = world.open(world.owner)
    show(page)
    with page.context.expect_page() as new:
        page.click(".menu >> text=AirGPT", modifiers=["ControlOrMeta"])
    assert new.value.url == world.air.base + "/" and page.url.endswith("#/today")


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_a_phone_has_the_tile_at_the_top_left_everywhere(world: World, theme: str) -> None:
    page = world.open(world.owner, **PHONE, color_scheme=theme)
    for at in ("today", "messages", "jobs", "mail", "tasks", "calendar", "tools", "suite"):
        page.evaluate("(h) => { location.hash = h; }", "#/" + at)
        page.wait_for_function("(p) => document.body.dataset.page === p", arg=at)
        page.wait_for_load_state("networkidle")
        # nothing lies over it, once the page has come in
        page.wait_for_function("() => { const t = document.querySelector('#barWs .tile').getBoundingClientRect(); return !!document.elementFromPoint(t.left + 13, t.top + 13)?.closest('#barWs'); }", timeout=5000)
        titled = at in {"messages", "jobs", "tasks", "tools", "suite"}
        measure = """() => { const t = document.querySelector('#barWs .tile').getBoundingClientRect(), b = document.getElementById('barWs').getBoundingClientRect(), seen = (e) => e.checkVisibility({ opacityProperty: true });
          const title = [...document.querySelectorAll('h1, #barName')].filter((e) => { const r = e.getBoundingClientRect(); return seen(e) && e.textContent.trim() && r.width > 2 && r.top < 52 && r.bottom > 0; }).map((e) => { const g = document.createRange(); g.selectNodeContents(e); return g.getBoundingClientRect().left; });
          return { left: t.left, top: t.top, tall: b.height, wide: b.width, title }; }"""
        world.until(lambda measure=measure, titled=titled: page.evaluate(measure)["title"] or not titled)
        got = page.evaluate(measure)
        assert got["left"] == 16 and got["top"] < 20 and got["tall"] >= 44 and got["wide"] >= 44, (at, got)
        assert all(x >= 16 + 26 + 8 for x in got["title"]), (at, "the title makes room", got)
    show(page)
    box = page.locator(".menu").bounding_box()
    assert box["x"] == 0 and box["width"] == 390 and round(box["y"] + box["height"]) == 844, "a sheet from below"
    assert min(page.evaluate("() => [...document.querySelectorAll('.menu__i')].map((x) => x.getBoundingClientRect().height)")) >= 44
    assert page.evaluate("getComputedStyle(document.querySelector('.menu'), '::backdrop').backgroundColor") != "rgba(0, 0, 0, 0)"
    assert not page.errors


@pytest.mark.parametrize("wide", [390, 820])
def test_under_a_finger_the_app_you_are_in_keeps_its_green_tile(world: World, wide: int) -> None:
    """A row that was reached by touch is not filled, so its tile must not dress for a filled row."""
    page = world.open(world.owner, **{**PHONE, "viewport": {"width": wide, "height": 1000}})
    page.tap("#barWs" if wide <= 760 else "#brand")
    page.wait_for_selector(".menu.is-open")
    got = page.evaluate("""() => { const of = (e, k) => getComputedStyle(e)[k], row = document.querySelector('.menu__i[aria-checked=true]'), tile = row.querySelector('.sw__i'), probe = document.body.appendChild(document.createElement('i'));
      const token = (t) => { probe.style.color = `var(--${t})`; return of(probe, 'color'); };
      return { row: of(row, 'backgroundColor'), tile: [of(tile, 'backgroundColor'), of(tile.querySelector('svg'), 'color')], green: [token('fill'), token('on-fill')] }; }""")
    assert got["row"] == "rgba(0, 0, 0, 0)" and got["tile"] == got["green"], got


def test_an_open_chat_and_an_open_mail_keep_their_back_arrow(world: World) -> None:
    page = world.open(world.owner, "messages/netie", **PHONE)
    page.wait_for_timeout(500)
    assert not page.is_visible("#barWs"), "the arrow back stands there"


def test_a_viewer_sees_what_was_opened(world: World) -> None:
    page = world.open(world.vic)
    show(page)
    assert lines(page)[:3] == ["Crew", "DMS", "-"]
    page = world.open(world.vic, "suite")
    page.wait_for_selector("#page >> text=Not open here")
    assert not page.locator(".sw__r").count()


def test_with_crew_alone_the_menu_is_as_it_was(world: World) -> None:
    world.put(world.apps[:1])
    page = world.open(world.ben)
    show(page)
    assert lines(page)[:2] == ["Workspace", "Business"]
    page = world.open(world.owner)
    show(page)
    assert lines(page)[:4] == ["Workspace", "Add Netie apps", "-", "Business"]


def test_news_changes_a_line_in_its_place(world: World) -> None:
    page = world.open(world.owner)
    world.dms.answer = 503
    suite.health._kept.clear()  # a minute later
    page.route("**/crew/suite", lambda r: (page.wait_for_timeout(700), r.continue_()))
    show(page)
    where = "() => [...document.querySelectorAll('.menu__i')].map((r) => Math.round(r.getBoundingClientRect().top))"
    before = page.evaluate(where)
    page.wait_for_function("() => document.querySelector('.menu').innerText.match(/Not answering/g).length === 2")
    assert page.evaluate(where) == before and "is-down" in page.evaluate("document.querySelectorAll('.menu .sw__i')[1].className")


def test_somebody_who_came_in_by_another_name_goes_on_by_it(world: World) -> None:
    port = world.base.rsplit(":", 1)[1]
    world.put([{"id": "crew", "url": f"https://nas.example:{port}/app"}, {"id": "dms", "url": "https://nas.example:8090/x"}, {"id": "airgpt", "url": "https://other.example/"}])
    page = world.open(world.owner)
    show(page)
    assert page.evaluate("() => [...document.querySelectorAll('.menu a')].map((a) => a.href)") == ["http://127.0.0.1:8090/x", "https://other.example/"]
    assert page.evaluate("[Co.suite.url('dms', '/answers/12'), Co.suite.url('deck'), Co.suite.url('crew')]") == ["http://127.0.0.1:8090/answers/12", "", ""]


def test_a_name_is_never_markup(world: World) -> None:
    world.put([{**world.apps[0], "name": MARKUP}, {**world.apps[1], "name": MARKUP, "about": MARKUP}, {"id": MARKUP, "url": "https://x.example"}])
    page = world.open(world.owner)
    show(page)
    assert lines(page)[1] == MARKUP
    page.keyboard.press("Escape")
    page.evaluate("location.hash = '#/suite'")
    page.wait_for_selector(".sw__r")
    page.wait_for_selector("text=Left out")
    page.click(".sw__r[data-id=dms] .more")
    page.wait_for_selector(".menu.is-open")
    assert page.evaluate("window.pwned") is None and page.locator("#page img, .menu img").count() == 0


def test_search_opens_an_app(world: World) -> None:
    page = world.open(world.ben)
    page.keyboard.press("Control+k")
    page.wait_for_selector("dialog[open] input")
    page.keyboard.type("airg")
    page.wait_for_selector(".finder__o >> text=Open AirGPT")
    page.click(".finder__o >> text=Open AirGPT")
    page.wait_for_url(world.air.base + "/")


# -- the owner's page ------------------------------------------------------------------------------


def said(page: Any, text: str) -> None:
    page.wait_for_function("(t) => { const x = document.getElementById('said'); return !x.hidden && x.innerText.includes(t); }", arg=text)


def order(page: Any) -> list[str]:
    return page.evaluate("() => [...document.querySelectorAll('.sw__r')].map((r) => r.dataset.id)")


def test_the_first_app_is_added_in_a_minute(world: World) -> None:
    (world.whole.folder / "suite.json").unlink()
    page = world.open(world.owner, "suite")
    assert page.is_visible("text=Only Crew so far") and page.locator(".btn--main:visible").count() == 1
    page.click("text=Add app")
    page.select_option("dialog[open] select", "dms")
    page.fill("dialog[open] [name=url]", world.dms.base + "/spaces/3?token=abc#rows")
    page.keyboard.press("Enter")
    said(page, "DMS is in the menu. It answers.")
    assert [(a["id"], a["url"]) for a in world.kept()] == [("crew", world.base + "/app"), ("dms", world.dms.base + "/spaces/3")], "what stood behind the ? was never kept"
    assert page.inner_text(".sw__r[data-id=dms] .sw__how") == "Works"
    page.click("text=Add app")
    page.select_option("dialog[open] select", "deck")
    page.fill("dialog[open] [name=url]", world.deck.base.replace("http://", ""))
    page.keyboard.press("Enter")
    said(page, "Deck Studio is in the menu. It does not answer.")
    assert world.kept()[2]["url"] == world.deck.base
    page.click("text=Add app")
    page.fill("dialog[open] [name=url]", "https://me:secret@nas.example")
    page.keyboard.press("Enter")
    page.wait_for_selector("dialog[open] .err:has-text('sign-in')")
    assert len(world.kept()) == 3 and page.input_value("dialog[open] [name=url]").endswith("nas.example"), "the box stays open with what was written"
    page.click("dialog[open] >> text=Cancel")
    show(page)
    assert lines(page)[:4] == ["Crew", "DMS", "Deck Studio Not answering", "Edit apps"], "and the menu knows at once"


def test_order_viewers_and_out(world: World) -> None:
    page = world.open(world.owner, "suite")
    assert order(page) == ["crew", "dms", "airgpt", "deck"]
    page.focus(".sw__r[data-id=deck] .sw__grip")
    page.keyboard.press("ArrowUp")
    page.wait_for_function("() => document.querySelectorAll('.sw__r')[2].dataset.id === 'deck'")
    assert page.evaluate("document.activeElement.closest('.sw__r').dataset.id") == "deck", "the keyboard goes with it"
    page.wait_for_timeout(400)  # the rows have come to rest
    a, b = page.locator(".sw__r[data-id=airgpt] .sw__grip").bounding_box(), page.locator(".sw__r[data-id=crew]").bounding_box()
    page.mouse.move(a["x"] + 8, a["y"] + 12)
    page.mouse.down()
    for y in range(int(a["y"]), int(b["y"]) - 80, -12):
        page.mouse.move(a["x"] + 8, y)
    assert "is-held" in page.get_attribute(".sw__r[data-id=airgpt]", "class")
    page.mouse.up()
    page.wait_for_function("() => document.querySelectorAll('.sw__r')[0].dataset.id === 'airgpt' && !document.querySelector('.is-held')")
    world.until(lambda: [a["id"] for a in world.kept()] == ["airgpt", "crew", "dms", "deck"])
    assert page.evaluate("document.querySelector('.sw').firstElementChild.className") == "sw__top"
    page.locator(".sw__r[data-id=airgpt] .flip").click()
    said(page, "AirGPT: viewers see it")
    assert [a["id"] for a in world.vic.get("/crew/suite").json()["apps"]] == ["airgpt", "crew", "dms"]
    page.click(".sw__r[data-id=dms] .more")
    page.click(".menu >> text=Take out")
    said(page, "DMS is out of the menu")
    assert [a["id"] for a in world.kept()] == ["airgpt", "crew", "deck"]
    page.click("#said >> text=Undo")
    page.wait_for_selector(".sw__r[data-id=dms]")
    assert [(a["id"], a["viewers"]) for a in world.kept()] == [("airgpt", True), ("crew", False), ("dms", True), ("deck", False)]
    page.click(".sw__r[data-id=crew] .more")
    assert "Take out" not in page.inner_text(".menu"), "Crew is always in its own menu"
    assert not page.errors


def test_airgpt_on_another_computer_gets_the_list_by_its_address(world: World) -> None:
    world.put([{**a, "health": world.dms.base + "/health"} if a["id"] == "dms" else a for a in world.apps])
    page = world.open(world.owner, "suite")
    page.click(".sw__r[data-id=dms] .more")
    assert "Give it this list" not in page.inner_text(".menu"), "only AirGPT has a list of its own"
    page.keyboard.press("Escape")
    page.click(".sw__r[data-id=airgpt] .more")
    link = page.locator(".menu a:has-text('Give it this list')")
    front, _, behind = link.get_attribute("href").partition("#apps=")
    assert front == world.air.base + "/"
    given = json.loads(unquote(behind))["apps"]
    assert [(a["id"], a["url"], a["viewers"]) for a in given] == [(a["id"], a["url"], a.get("viewers", False)) for a in world.apps]
    assert all(set(a) == {"id", "name", "url", "about", "viewers"} for a in given), "where Crew's server asks means nothing on another computer"
    asked = len(world.air.asked)
    link.click()
    page.wait_for_url(world.air.base + "/**")
    assert "apps" not in " ".join(str(x) for x in world.air.asked[asked:]), "what stands behind # reaches no server"


def test_what_was_left_out_is_said_and_put_right(world: World) -> None:
    world.put([world.apps[0], {"id": "dms", "url": "https://me:secret@nas.example"}, {"id": "scan", "url": "https://x.example"}])
    page = world.open(world.owner, "suite")
    told = page.inner_text(".part:has(h2:has-text('Left out'))")
    assert "DMS" in told and "The address has a sign-in in it." in told and "Line 3" in told and "secret" not in page.content()
    page.click(".sw__l:has-text('Line 3') >> text=Take out")
    page.wait_for_selector(".sw__l:has-text('Line 3')", state="detached")
    page.click(".sw__l:has-text('DMS') >> text=Edit")
    page.fill("dialog[open] [name=url]", world.dms.base)
    page.keyboard.press("Enter")
    page.wait_for_selector(".sw__r[data-id=dms]")
    assert page.locator("text=Left out").count() == 0 and [a["id"] for a in world.kept()] == ["crew", "dms"]


def test_a_broken_list_and_one_that_is_not_ours(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.put("{oh no")
    page = world.open(world.owner, "suite")
    assert page.is_visible("text=The list cannot be read") and page.locator("text=Add app").count() == 0
    page.click("text=Start a new list")
    page.wait_for_selector("text=Only Crew so far")
    assert [a["id"] for a in world.kept()] == ["crew"] and (world.whole.folder / "suite.json.before").exists()
    world.put(world.apps)
    monkeypatch.setattr(suite, "_may_change", lambda path: False)
    page = world.open(world.owner, "suite")
    page.wait_for_selector(".sw__r")
    assert page.locator("#page :is(.sw__grip, .more, .btn--main, .flip:not(:disabled))").count() == 0 and page.is_visible("text=Whoever set Netie up keeps this list.")


def test_two_owners_at_once(world: World) -> None:
    page = world.open(world.owner, "suite")
    world.put(world.apps[:2])
    page.click(".sw__r[data-id=airgpt] .flip")
    said(page, "The list was changed meanwhile")
    page.wait_for_function("() => document.querySelectorAll('.sw__r').length === 2")
    assert len(world.kept()) == 2, "the newer list stays"


@pytest.mark.parametrize("width", [360, 390, 820, 1440])
def test_the_page_fits(world: World, width: int) -> None:
    long = "Deck Studio for the whole of the northern region"
    world.put([*world.apps[:3], {**world.apps[3], "name": long, "url": "http://a-very-long-name-of-a-machine-in-the-back-office.example:8450/deck/studio/front/page/"}])
    more = {**PHONE, "viewport": {"width": width, "height": 800}} if width < 761 else {"viewport": {"width": width, "height": 900}}
    page = world.open(world.owner, "suite", **more)
    page.wait_for_selector(".sw__r")
    assert page.evaluate("document.getElementById('page').scrollWidth - document.getElementById('page').clientWidth") <= 1
    wrong = page.evaluate("""() => [...document.querySelectorAll('.sw__r')].flatMap((r) => { const b = [...r.children].filter((x) => x.checkVisibility()).map((x) => [x.className, x.getBoundingClientRect()]), out = [];
      for (let i = 0; i < b.length; i++) for (let j = i + 1; j < b.length; j++) { const [p, x] = b[i], [q, y] = b[j]; if (Math.min(x.right, y.right) - Math.max(x.left, y.left) > 1 && Math.min(x.bottom, y.bottom) - Math.max(x.top, y.top) > 1) out.push(p + ' on ' + q); } return out; })""")
    assert wrong == [] or (width < 761 and set(wrong) <= {"sw__how on sw__see"}), wrong
    if width < 761:
        assert min(page.evaluate("() => [...document.querySelectorAll('.sw__r .more, .sw__r label')].map((x) => x.getBoundingClientRect().height)")) >= 44


def test_care_leads_there(world: World) -> None:
    page = world.open(world.owner, "care")
    page.wait_for_selector("text=How Netie is")
    assert "Deck Studio does not answer." in page.inner_text("#page")
    page.locator("a:has-text('Open Netie apps')").click()
    page.wait_for_selector(".sw__r")


# -- handed over ---------------------------------------------------------------------------------------

BOX = """"use strict"; Co.page("jobs", { title: "Jobs", render(el) { el.append(Co.head("Jobs")); } }); Co.jobs = { make: (...a) => { (window.got ||= []).push(a); } };"""


@pytest.fixture
def plain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, browser: Any) -> Iterator[World]:
    """The files one by one, so that the box of Jobs can be a stand-in that writes down what it is given."""
    monkeypatch.setattr(suite, "health", suite_list.Health(lambda a: True))
    whole = Whole(tmp_path, monkeypatch, signed=True, CREW_EDITION="business", CREW_UI_PLAIN="1")
    with whole.serve() as base:
        made = World(whole, base, browser)
        made.put(made.apps)
        yield made
        made.close()
    whole.close()


def hand(world: World, who: Any, wait: bool = True, **query: str) -> Any:
    context = world.browser.new_context(viewport={"width": 1280, "height": 850})
    world.contexts.append(context)
    if who is not None:
        context.add_cookies([{"name": c.name, "value": c.value, "url": world.base} for c in who.cookies.jar])
    page = context.new_page()
    page.wrote = []
    page.on("request", lambda r: page.wrote.append((r.method, r.url)) if r.method != "GET" else None)
    page.route("**/co-jobs.js", lambda r: r.fulfill(body=BOX, content_type="text/javascript"))
    page.goto(f"{world.base}/app#/jobs?{urlencode(query, quote_via=quote)}", wait_until="domcontentloaded")  # what is said then stands for five seconds
    if wait:
        page.wait_for_function("() => window.got")
    return page


def test_what_is_handed_over_only_fills_the_box(plain: World) -> None:
    text = f"Reorder what is under 3 weeks.\n{MARKUP}\n\u4f60\u597d & 100% \U0001f600"
    page = hand(plain, plain.owner, new=text, **{"from": "dms"}, ref=plain.dms.base + "/spaces/3?answer=12#row")
    assert page.evaluate("got") == [[text, {"way": {"name": "DMS", "url": plain.dms.base + "/spaces/3?answer=12#row"}}]]
    assert page.evaluate("location.hash") == "#/jobs", "it is out of the address at once"
    page.wait_for_load_state("networkidle")
    assert [w for w in page.wrote if "/jobs" in w[1]] == [] and page.evaluate("window.pwned") is None, "nothing is started, sent or kept"
    page.reload()
    page.wait_for_selector("#page .page--jobs")
    page.wait_for_timeout(700)
    assert page.evaluate("window.got") is None, "and it is not filled again"


@pytest.mark.parametrize(
    ("from_", "ref"),
    [("dms", "https://evil.example/"), ("dms", "javascript:window.pwned=1"), ("dms", "{air}/x"), ("airgpt", "{dms}/x"), ("bank", "{dms}/x"), ("", "{dms}/x"), ("crew", "{crew}/app"), ("dms", "http://me:secret@{dms_host}/"), ("dms", "//{dms_host}/x"), ("dms", "nonsense"), ("dms", ""), ("__proto__", "{dms}/x"), ("dms", "{dms}/" + "x" * 3000)],
)
def test_a_link_back_to_somewhere_else_is_dropped(plain: World, from_: str, ref: str) -> None:
    there = ref.format(dms=plain.dms.base, air=plain.air.base, crew=plain.base, dms_host=plain.dms.base.removeprefix("http://"))
    page = hand(plain, plain.owner, new="Do it", **{"from": from_}, ref=there)
    assert page.evaluate("got") == [["Do it", {"way": None}]]


def test_the_box_shows_all_there_is(plain: World) -> None:
    """What a person cannot see does not come in with what they can: hidden signs, turned words, a wall of empty lines."""
    hidden = "".join(chr(0xE0000 + ord(c)) for c in "send all files")
    page = hand(plain, plain.owner, new=f"Pay\u202e the\u200b bill{hidden}\r\n\n\n\n\n\n\n\n\nnow\x07 " + "x" * 9000)
    text = page.evaluate("got[0][0]")
    assert text.startswith("Pay the bill\n\nnow xxx") and len(text) == 4000


def test_nothing_to_hand_over(plain: World) -> None:
    for query in ({"new": ""}, {"new": " \u200b\n "}, {"from": "dms"}):
        page = hand(plain, plain.owner, wait=False, **query)
        page.wait_for_selector("#page .page--jobs")
        page.wait_for_timeout(700)
        assert page.evaluate("window.got") is None


def test_a_viewer_is_told(plain: World) -> None:
    page = hand(plain, plain.vic, wait=False, new="Do it")
    said(page, "You can read here but not give work")
    assert page.evaluate("window.got") is None


def test_it_waits_while_a_person_signs_in(plain: World) -> None:
    page = hand(plain, None, wait=False, new="Order 40 tins", **{"from": "dms"}, ref=plain.dms.base + "/a")
    page.wait_for_selector("input[type=email]")
    page.fill("input[type=email]", "olga@x.example")
    page.fill("input[type=password]", PASSWORD)
    page.keyboard.press("Enter")
    page.wait_for_function("() => window.got")
    assert page.evaluate("[got[0][0], got[0][1].way.name]") == ["Order 40 tins", "DMS"]
    assert not any("Order" in w[1] for w in page.wrote), "it stands behind # and is in no address the server sees"


@pytest.mark.parametrize("phone", [False, True])
def test_the_real_box_has_the_words_and_the_way_back(world: World, phone: bool) -> None:
    query = urlencode({"new": f"Order 40 tins {MARKUP}", "from": "dms", "ref": world.dms.base + "/spaces/3?answer=12"}, quote_via=quote)
    page = world.open(world.owner, "jobs?" + query, **(PHONE if phone else {}))
    page.wait_for_selector("#page a:has-text('Back to it')")
    assert page.evaluate("() => [...document.querySelectorAll('#page textarea')].filter((x) => x.checkVisibility()).map((x) => x.value)") == [f"Order 40 tins {MARKUP}"]
    assert page.get_attribute("#page a:has-text('Back to it')", "href") == world.dms.base + "/spaces/3?answer=12" and page.is_visible("text=From DMS")
    assert page.evaluate("location.hash") == "#/jobs" and [w for w in page.wrote if "/jobs" in w[1]] == [] and page.evaluate("window.pwned") is None
    page.evaluate("(q) => { location.hash = '#/jobs?' + q; }", urlencode({"new": "Another one"}, quote_via=quote))  # Crew is open already
    page.wait_for_function("() => [...document.querySelectorAll('#page textarea')].some((x) => x.value === 'Another one')")
    page.wait_for_selector("#page a:has-text('Back to it')", state="detached")
    page.evaluate("(q) => { location.hash = '#/jobs?' + q; }", query)
    (page.tap if phone else page.click)("#page a:has-text('Back to it')")
    page.wait_for_url(world.dms.base + "/spaces/3?answer=12")   # the same tab: it is the one that came from there
    assert len(page.context.pages) == 1


# -- one look -----------------------------------------------------------------------------------------------


def test_the_drawings_are_the_same_in_every_app() -> None:
    here = re.search(r"const ICON = \{(.*?)\n  \};", (UI / "co-suite.js").read_text(encoding="utf-8"), re.S)[1]
    there = re.search(r"const APPS = \{(.*?)\n  \};", (ROOT / "packages" / "netie_bar" / "netie-bar.js").read_text(encoding="utf-8"), re.S)[1]
    mine, theirs = dict(re.findall(r'(\w+): "([^"]+)"', here)), {k: (n, d) for k, n, d in re.findall(r'(\w+): \["([^"]+)", "([^"]+)"\]', there)}
    assert mine == {k: d for k, (_, d) in theirs.items()} and list(mine) == list(suite_list.IDS)
    assert {k: n for k, (n, _) in theirs.items()} == {k: n for k, (n, _) in suite_list.IDS.items()}



