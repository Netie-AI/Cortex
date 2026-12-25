"""The Constructor in a real browser: the map is calm at every size, a name is only a name, and a press becomes work that runs.

Skipped where there is no Chromium.
"""

from __future__ import annotations

import os
import socket
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
import uvicorn

from CortexOS.crew import constructor, constructor_routes, flow_make
from CortexOS.crew.netie_brain import ALONE, Person
from tests import crew_constructor_dev as dev
from tests import crew_flow_dev
from tests.crew_constructor_fake import ASKED, Company, Knows, many, trading
from tests.crew_netie_fake import SPACE
from tests.test_crew_docs_ui import browser  # noqa: F401  the one Chromium of these tests

ME = Person(ALONE, ALONE)
SIZES = {"phone": (390, 844), "laptop": (1366, 650), "wide": (1920, 1080)}


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    was = dict(os.environ)
    made, knows = dev.app(tmp_path_factory.mktemp("constructor-ui"))
    crew_flow_dev.seed()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(made, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    made.state.base, made.state.knows = f"http://127.0.0.1:{port}/app#/", knows
    yield made
    server.should_exit = True
    thread.join(5)
    constructor.maps.forget()
    os.environ.clear()
    os.environ.update(was)


@pytest.fixture
def knows(site: Any) -> Iterator[Knows]:
    site.state.knows.companies[SPACE] = trading()
    site.state.knows.ways = {"review", "names"}
    site.state.dms.down = False
    constructor.maps.forget()
    yield site.state.knows
    site.state.dms.down = False


@pytest.fixture
def page(site: Any, knows: Knows, browser: Any, request: pytest.FixtureRequest) -> Iterator[Any]:  # noqa: F811
    size, scheme = getattr(request, "param", ("laptop", "light"))
    w, h = SIZES[size]
    context = browser.new_context(viewport={"width": w, "height": h}, color_scheme=scheme, reduced_motion="reduce", has_touch=size == "phone")
    made = context.new_page()
    wrong: list[str] = []
    made.on("pageerror", lambda e: wrong.append(str(e)))
    made.go = lambda to="constructor", wait=".cr-card, .blank": (made.goto(site.state.base + to), made.wait_for_selector(wait), made.wait_for_timeout(450))

    def until(js: str) -> None:  # the page forbids eval, so this asks from outside
        end = time.monotonic() + 15
        while not made.evaluate(js):
            assert time.monotonic() < end, (js, wrong, made.inner_text("#page")[:400])
            time.sleep(0.05)

    made.until = until
    yield made
    context.close()
    assert wrong == []


#: Lines through a card or through words, cards on cards, names that are cut, words under 12 px, and what sticks out.
MEASURE = """() => {
  const out = [], box = (e) => e.getBoundingClientRect();
  for (const tray of document.querySelectorAll('.cr-tray')) {
    const cards = [...tray.querySelectorAll('.cr-card')], solid = [...cards, ...tray.querySelectorAll('.cr-alone')].map((e) => [e.textContent.slice(0, 30), box(e)]);
    for (const [i, [a, r]] of solid.entries()) for (const [b, q] of solid.slice(i + 1)) if (r.left < q.right + 5 && q.left < r.right + 5 && r.top < q.bottom + 5 && q.top < r.bottom + 5) out.push(`touch ${a} / ${b}`);
    const ink = tray.querySelector('.cr-ink'); if (ink) { const o = box(ink); for (const p of ink.querySelectorAll('path')) { const n = p.getTotalLength(); for (let k = 3; k < n - 3; k += 4) { const at = p.getPointAtLength(k), x = at.x + o.left, y = at.y + o.top; for (const [t, r] of solid) if (x > r.left + 1 && x < r.right - 1 && y > r.top - 2 && y < r.bottom + 2) { out.push(`line over ${t}`); k = n; break; } } } }
    for (const b of tray.querySelectorAll('.cr-card b')) if (b.scrollHeight > b.clientHeight + 2) out.push('cut ' + b.textContent);
    for (const c of cards) if (c.scrollHeight > c.clientHeight + 2) out.push('too small ' + c.textContent);
  }
  for (const e of document.querySelectorAll('.page--constructor *')) if ([...e.childNodes].some((n) => n.nodeType === 3 && n.data.trim())) { const r = box(e); if (parseFloat(getComputedStyle(e).fontSize) < 12) out.push('small ' + e.textContent); if (r.width && (r.right > innerWidth + 1 || r.left < -1) && !e.closest('.scroll, .fw-slides, .cr-tray')) out.push('out ' + e.textContent.slice(0, 40)); }
  return [...new Set(out)].slice(0, 8);
}"""


@pytest.mark.parametrize("page", [("phone", "light"), ("laptop", "light"), ("wide", "dark")], indirect=True)
@pytest.mark.parametrize("things", [0, 1, 5, 7, 400])
def test_the_map_is_calm(page: Any, knows: Knows, things: int) -> None:
    knows.companies[SPACE] = {0: Company, 7: trading}.get(things, lambda: many(things))()
    page.go()
    assert page.evaluate(MEASURE) == []
    if things != 1:
        page.locator(".cr-card").first.click()
        page.wait_for_selector("dialog .cr-about h2" if page.viewport_size["width"] < 1000 else ".cr-side .cr-about header")
        page.wait_for_timeout(200)
        assert page.evaluate(MEASURE) == []


def test_what_is_not_confirmed_is_apart_and_never_drawn(page: Any) -> None:
    page.go()
    drawn = page.locator(".cr-part").first.locator(".cr-card b").all_text_contents()
    assert sorted(drawn) == ["Customer", "Item", "Order", "Order line", "Stock count", "Warehouse"]
    assert page.locator(".cr-apart").get_attribute("open") is None and "Not confirmed yet (3)" in page.inner_text(".cr-apart")
    page.locator(".cr-apart summary").click()
    page.get_by_role("button", name="Supplier", exact=True).click()
    text = page.inner_text(".cr-side")
    assert "Nobody has confirmed this in DMS yet" in text and "Confirmed in DMS" not in text and "Put it to work" not in text
    assert "Return note" not in page.inner_text("#page")


def test_dms_that_cannot_say_and_dms_that_is_silent(page: Any, site: Any, knows: Knows) -> None:
    knows.ways = {"names"}
    page.go()
    text = page.inner_text("#page")
    assert "cannot say here which" in text and "Found in your data" in text and "Confirmed in DMS" not in text and "Your company" not in text
    site.state.dms.down = True
    page.get_by_role("button", name="Look again").click()
    page.wait_for_selector('.cr-notice[data-state="down"]')
    assert "DMS does not answer just now" in page.inner_text(".cr-notice") and page.locator(".cr-card", has_text="Customers").count() == 1
    page.fill(".fw-say textarea", "Show me the late jobs")
    page.keyboard.press("Enter")
    page.wait_for_selector(".fw-card")
    page.get_by_role("button", name="Try it").click()
    page.wait_for_selector(".fw-out td")


def test_the_page_stands_while_dms_is_still_asked(page: Any, knows: Knows) -> None:
    """DMS can need more than ten seconds for its first answer. What Netie keeps is there at once, and the second look has the last map."""
    held: list[Any] = []
    slow = lambda url: "/crew/constructor?" in url and "quick" not in url  # noqa: E731
    page.route(slow, lambda r: held.append(r))
    page.go(wait=".cr-wait")
    assert "DMS is being asked" in page.inner_text("#page") and "Kept in Netie" in page.inner_text("#page")
    for r in held:
        r.continue_()
    page.wait_for_selector(".cr-card >> text=Order line")
    assert not page.locator(".cr-wait").count()
    at, onto = constructor.maps.kept[SPACE]
    constructor.maps.kept[SPACE] = (at - 3600, onto)
    knows.companies[SPACE].thing("t-van", "Van", "van_id", 3)
    held.clear()
    page.evaluate("location.hash = '#/tasks'")
    page.wait_for_selector(".page--tasks")
    page.evaluate("location.hash = '#/constructor'")
    page.wait_for_selector(".cr-card >> text=Order line")
    assert not page.locator(".cr-card >> text=Van").count()
    for r in held:
        r.continue_()
    page.wait_for_selector(".cr-card >> text=Van")


def test_the_last_map_is_shown_as_old(page: Any, site: Any) -> None:
    page.go()
    site.state.dms.down = True
    page.wait_for_timeout(300)
    at, onto = constructor.maps.kept[SPACE]
    constructor.maps.kept[SPACE] = (at - 1000, onto)
    page.reload()
    page.wait_for_selector(".cr-part.is-old .cr-card")
    page.locator(".cr-card").first.click()
    text = page.inner_text(".cr-side")
    assert "As DMS said it on" in text and "Confirmed in DMS" not in text and "Put it to work" not in text and "This is how the map was on" in page.inner_text(".cr-notice")


def test_names_from_a_database_are_only_names(page: Any, knows: Knows) -> None:
    c = knows.companies[SPACE]
    for n, name in enumerate(["<img src=x onerror=document.title='owned'>", "\u202eevil", "W" * 78, "\u8ba2\u5355\u660e\u7ec6\u8868\u4e0e\u4ed3\u5e93\u51fa\u5165\u5e93\u8bb0\u5f55\u603b\u8868\u4e8c\u96f6\u4e8c\u516d\u5e74", "constructor"]):
        c.thing(f"bad{n}", name, "id", 5)
        c.link(f"badl{n}", "Order", name, "x")
        c.figure(f"badm{n}", name + " sum", "Order", "<b>1</b>", "")
    page.go()
    assert page.evaluate(MEASURE) == [] and page.locator("#page img").count() == 0 and page.title() != "owned"
    page.locator('.cr-card[data-id="bad0"]').click()
    page.get_by_role("button", name="Put it to work").click()
    page.wait_for_selector(".fw-card")
    page.get_by_role("button", name="Try it").click()
    page.wait_for_selector(".fw-out td")
    assert page.title() != "owned" and page.locator("#page img").count() == 0 and "<img" in page.inner_text(".fw-top h1")


def test_from_a_thing_to_work_that_runs(page: Any, knows: Knows) -> None:
    page.go()
    page.locator('.cr-card[data-id="t-line"]').click()
    page.locator(".cr-idea", has_text="with its Order").click()
    page.wait_for_selector(".cr-rail section h3")
    assert page.locator(".fw-card b").all_text_contents() == ["Read Order line", "Show you the list"]
    page.locator(".cr-rail li button", has_text="Sales").click()
    page.get_by_role("menuitem", name="The same for each Item").click()
    page.until("document.querySelectorAll('.fw-card').length === 5")
    page.get_by_role("button", name="Try it").click()
    page.wait_for_selector(".fw-out")
    assert "This was a try" in page.inner_text(".fw-out") and "Sales for each Item" in page.inner_text(".fw-out")
    assert {q for _, q in knows.asked[-2:]} == {"List every Order line and show its details beside its Order.", "sales for each Item?"}
    page.locator(".fw-card", has_text="Read Order line").click()
    page.wait_for_selector(".cr-rail h3:text-is('Next steps')")
    page.locator(".cr-rail li button", has_text="Keep the first rows").first.click()
    page.until("document.querySelectorAll('.fw-card').length === 6")
    page.locator(".fw-card", has_text="For each Item").or_(page.locator(".fw-card", has_text="Sales")).first.click()
    page.wait_for_selector(".fw-step .fw-yes .check")
    assert page.locator(".fw-step .fw-yes .check").bounding_box()["height"] < 24
    page.get_by_role("button", name="Keep it").click()
    page.until("!document.querySelector('.fw-top').textContent.includes('Only you see this')")


def test_a_thing_taken_away_while_the_work_is_open(page: Any, knows: Knows) -> None:
    flow = flow_make.current().new(constructor.body_for({"thing": "t-order"}, constructor.peek()), ME)
    page.go("constructor/" + flow["id"], ".fw-card")
    knows.companies[SPACE].one("t-order")["status"] = ASKED
    page.get_by_role("button", name="Run it now").click()
    page.wait_for_selector(".fw-stop")
    assert 'Nobody has confirmed "Order" in DMS yet' in page.inner_text(".fw-stop")
    constructor.maps.forget()
    page.locator(".fw-card").first.click()
    page.wait_for_selector(".fw-step select")
    page.locator(".fw-step select").first.select_option(label="Item")
    page.until("document.querySelector('.fw-card b').textContent === 'Read Item'")


def test_words_that_name_nothing_offer_what_works(page: Any) -> None:
    page.go()
    page.fill(".fw-say textarea", "list every truck")
    page.keyboard.press("Enter")
    page.wait_for_selector(".fw-offer button")
    assert 'There is no "truck" on your company\'s map' in page.inner_text(".fw-wrong")
    page.locator(".fw-offer button").first.click()
    page.wait_for_selector(".cr-bench .fw-card")


def test_a_big_map_goes_round_one_thing(page: Any, knows: Knows) -> None:
    knows.companies[SPACE] = many(400)
    page.go()
    assert "The 24 of 364 that hang together most" in page.inner_text(".cr-part")
    page.fill(".cr-find input", "part 200 of")
    page.locator(".cr-found button").first.click()
    page.wait_for_selector('.cr-card[data-id="t200"][aria-pressed="true"]')
    page.wait_for_timeout(200)
    assert page.evaluate(MEASURE) == [] and page.locator(".cr-part").first.locator(".cr-card").count() < 25
    page.get_by_role("button", name="The whole map").click()
    page.until("document.querySelector('.cr-part').textContent.includes('24 of 364')")


def test_keys_go_from_card_to_card(page: Any) -> None:
    page.go()
    page.locator('.cr-card[data-id="t-line"]').focus()
    page.keyboard.press("ArrowRight")
    assert page.evaluate("document.activeElement.dataset.id") == "t-order"
    page.keyboard.press("Enter")
    page.wait_for_selector(".cr-side header h2:text-is('Order')")
    page.keyboard.press("Escape")
    page.wait_for_selector(".cr-side h2:text-is('Press one to look closer')")
    assert page.evaluate("document.activeElement.dataset.id") == "t-order"


def test_the_old_address_of_the_map_and_what_netie_keeps(page: Any) -> None:
    page.go("flows/things")
    assert page.url.endswith("#/constructor")
    page.locator('.cr-card[data-id="customers"]').click()
    page.wait_for_selector(".cr-side a:has-text('Northgate Cold Storage')")
    assert "tasks for a customer" in page.inner_text(".cr-side")
    page.evaluate("Look.dock.open = (t) => { window.asked = t; }")
    page.locator(".cr-side").get_by_role("button", name="Ask about this").click()
    assert page.evaluate("window.asked") == "About our customers: "


@pytest.mark.parametrize("page", [("phone", "light")], indirect=True)
def test_a_phone_puts_things_on_the_canvas(page: Any) -> None:
    flow = flow_make.current().new(constructor.body_for({"thing": "t-order"}, constructor.peek()), ME)
    page.go("constructor/" + flow["id"], ".fw-card")
    assert page.evaluate(MEASURE) == []
    page.get_by_role("button", name="Add a step").click()
    page.locator("dialog .cr-rail li button", has_text="Customer").first.click()
    page.get_by_role("menuitem", name="Put it on the canvas").click()
    page.until("document.querySelectorAll('.fw-card').length === 5")


@pytest.mark.parametrize("page", [("phone", "light"), ("laptop", "dark")], indirect=True)
def test_the_title_comes_first_and_one_button_is_green(page: Any) -> None:
    """Crew issue #11: no sentence under the title and a part of the page is not as big as the page; one piece of work
    has its title level with the bar on a laptop, and on a phone the title before Add a step; one green button."""
    green = "[...document.querySelectorAll('#page .btn--main')].filter((b) => b.checkVisibility()).map((b) => b.textContent)"
    page.go()
    assert page.locator("#page .head .lead").count() == 0 and page.locator("#page .head a.btn").inner_text() == "All flows"
    assert page.evaluate("getComputedStyle(document.querySelector('.cr-part > header h2')).fontSize") == "14px"
    assert page.evaluate(green) == ["Draw it"]
    flow = flow_make.current().new(constructor.body_for({"thing": "t-order"}, constructor.peek()), ME)
    page.go("constructor/" + flow["id"], ".fw-card")
    assert page.evaluate(green) == ["Keep it"]
    if page.viewport_size["width"] < 760:
        order = page.evaluate("(() => { const t = document.querySelector('.fw-top h1'), b = [...document.querySelectorAll('.cr-more .btn')].find((x) => x.textContent === 'Add a step'); return [!!b, b && t.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? 'after' : 'before', b && Math.round(b.getBoundingClientRect().height)]; })()")
        assert order == [True, "after", 44], order
    else:
        assert page.evaluate("Math.round(document.querySelector('.fw-top h1').getBoundingClientRect().top)") < 60


def test_somebody_who_may_only_look(page: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import flow_routes

    for where in (constructor_routes, flow_routes):
        monkeypatch.setattr(where, "person", lambda: Person("v", "Vic", "viewer"))
    page.go()
    assert page.locator(".fw-say").count() == 0
    page.locator('.cr-card[data-id="t-order"]').click()
    assert page.locator(".cr-idea").count() == 0 and "Put it to work" not in page.inner_text(".cr-side")
