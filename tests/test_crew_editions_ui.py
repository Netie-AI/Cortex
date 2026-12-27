"""One app, two editions, on a phone, a tablet and a desk: the short menu, More, the frame of a phone, a finger.

The server is the whole real one (``crew_joined``) with one of everything in it. Every name is made up.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.crew_joined import Joined
from tests.crew_links_dev import fill

sync_api = pytest.importorskip("playwright.sync_api")

SIZES = {320: (320, 640), 347: (347, 760), 390: (390, 844), 768: (768, 1000), 1280: (1280, 850)}  # 347: a phone of 1256 pixels at the size it comes with
TOUCH = (320, 347, 390, 768)


@pytest.fixture(scope="module")
def app(tmp_path_factory: pytest.TempPathFactory) -> Any:
    patch = pytest.MonkeyPatch()
    made = Joined(tmp_path_factory.mktemp("editions"), patch)
    made.made = fill(made)
    try:
        yield made
    finally:
        made.close()
        patch.undo()


@pytest.fixture(scope="module")
def browser() -> Any:
    with sync_api.sync_playwright() as p:
        try:
            made = p.chromium.launch(executable_path="/usr/bin/google-chrome")
        except Exception:
            made = p.chromium.launch()
        yield made
        made.close()


@pytest.fixture
def open_(app: Any, browser: Any) -> Any:
    made: list[Any] = []

    def go(edition: str, width: int, at: str = "", **more: Any) -> Any:
        assert app.owner.put("/crew/company/workspace", json={"edition": edition}).status_code == 200
        assert app.owner.put("/crew/company/pins", json={"pins": []}).status_code == 200
        w, h = SIZES[width]
        context = browser.new_context(viewport={"width": w, "height": h}, has_touch=width in TOUCH, is_mobile=width < 760, **more)
        made.append(context)
        context.add_cookies([{"name": c.name, "value": c.value, "url": app.base} for c in app.owner.cookies.jar])
        page = context.new_page()
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.goto(f"{app.base}/app#/{at}")
        page.wait_for_selector("body[data-edition] #page > *, body[data-edition] #chat > *")
        return page

    yield go
    for context in made:
        context.close()


def go(page: Any, hash_: str) -> None:
    page.evaluate("(h) => { location.hash = h; }", "#/" + hash_)
    page.wait_for_function("(h) => document.body.dataset.page === h.split(/[/?]/)[0]", arg=hash_)
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(350)


# What is wrong with what is on the screen now. Boxes of controls only: that is what a finger and an eye trip on.
AUDIT = """(touch) => {
  const out = [], W = innerWidth, seen = (e) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true }) && e.getClientRects().length;
  const name = (e) => `${e.tagName.toLowerCase()}.${[...e.classList].join(".")} "${(e.getAttribute("aria-label") || e.textContent || e.placeholder || "").trim().slice(0, 30)}"`;
  if (document.documentElement.scrollWidth > W + 1) out.push("sideways: the window is " + document.documentElement.scrollWidth);
  const page = document.getElementById("page"); if (seen(page) && page.scrollWidth > page.clientWidth + 1) out.push("sideways: the page is " + page.scrollWidth);
  const rail = document.getElementById("rail"), rr = rail.getBoundingClientRect();
  if (W <= 760 && seen(rail)) {
    const solid = getComputedStyle(rail).backgroundColor; if (/rgba\\(.*, *0?\\.\\d+\\)|\\/ *0?\\.\\d+\\)/.test(solid)) out.push("tab bar lets the page show through: " + solid);
    for (const box of document.querySelectorAll("#page, .side, .chat")) if (seen(box) && box.getBoundingClientRect().bottom > rr.top + 1) out.push("under the tab bar: " + name(box));
  }
  const controls = [...document.querySelectorAll("a[href], button, input, select, textarea")].filter((e) => seen(e) && !e.disabled && !e.closest("[hidden], .sr, .is-gone-ghost"));
  // A link in a text that goes on in the next line is two boxes: one box around both would lie on the words beside it.
  const boxes = controls.flatMap((e) => (getComputedStyle(e).display === "inline" ? [...e.getClientRects()] : [e.getBoundingClientRect()]).map((b) => [e, b])).filter(([, b]) => b.width > 2 && b.height > 2 && b.bottom > 0 && b.top < innerHeight && b.right > 0 && b.left < W);
  const layer = (e) => e.closest("#rail, #bar, .said, .picked, dialog, #dock") || document.body;
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    const [a, x] = boxes[i], [b, y] = boxes[j]; if (a === b || a.contains(b) || b.contains(a) || layer(a) !== layer(b)) continue;
    const w = Math.min(x.right, y.right) - Math.max(x.left, y.left), h = Math.min(x.bottom, y.bottom) - Math.max(x.top, y.top);
    if (w > 4 && h > 4 && w * h > 0.3 * Math.min(x.width * x.height, y.width * y.height)) out.push(`overlap: ${name(a)} on ${name(b)}`);
  }
  // Some pages write their own title into the row of the bar. What stands there must not lie under the icons of the bar, nor be cut.
  if (W <= 760 && page && seen(page)) {
    const icons = [...document.querySelectorAll("#bar > :not(.bar__name)")].filter(seen), row = document.getElementById("bar").getBoundingClientRect(); let own = false;
    for (const e of page.querySelectorAll("h1, a[href], button, .ck-count b")) {
      if (!seen(e)) continue;
      const box = e.getBoundingClientRect(), text = document.createRange(); text.selectNodeContents(e);
      const t = e.matches("h1") ? text.getBoundingClientRect() : box, right = Math.min(t.right, box.right);
      if (t.height < 6 || box.width < 6 || t.top >= row.bottom - 6 || t.bottom <= row.top + 6) continue;
      own = true; if (e.matches("h1") && e.scrollWidth > e.clientWidth + 1) out.push("cut: " + name(e));
      for (const i of icons) { const y = i.getBoundingClientRect(); if (Math.min(right, y.right) - Math.max(t.left, y.left) > 3) out.push(`under the bar: ${name(e)} and ${name(i)}`); }
    }
    const title = document.getElementById("barName"); if (!own && seen(title) && title.scrollWidth > title.clientWidth + 1) out.push("cut: " + title.textContent);
  }
  if (touch) for (const [e, b] of boxes) {
    if (e.matches("input[type=checkbox], input[type=radio], input[type=file]") || e.closest("p, .md, td, a.ln, .chip--link, .cl-grid, .cl-body") || getComputedStyle(e).display === "inline") continue;
    const after = getComputedStyle(e, "::after"), tall = Math.max(b.height, parseFloat(after.height) || 0), wide = Math.max(b.width, parseFloat(after.width) || 0);
    if (tall < 43.5 || wide < 30) out.push(`small target ${Math.round(wide)}x${Math.round(tall)}: ${name(e)}`);
  }
  return [...new Set(out)];
}"""

# The pages that the redesign lays out. Every other page is opened and must show, without sideways scroll.
OWN = ["today", "tasks", "customers", "deals", "tools", "docs", "messages"]


def every(page: Any) -> list[str]:
    return page.evaluate("() => [...document.querySelectorAll('#rail a[data-page], #rail a[data-go]')].map((a) => a.dataset.page || a.dataset.go).filter((p) => Co.pages[p.split('/')[0]])")


def in_menu(page: Any) -> list[str]:
    return page.evaluate("() => [...document.querySelectorAll('#rail a')].filter((a) => a.checkVisibility()).map((a) => a.querySelector('span')?.textContent.trim())")


@pytest.mark.parametrize("width", list(SIZES))
@pytest.mark.parametrize("edition", ["business", "personal"])
def test_every_page_is_reachable_and_fits(open_: Any, edition: str, width: int) -> None:
    page = open_(edition, width)
    menu = in_menu(page)
    if width < 760:
        assert len(menu) == 5 and menu[-1] == "More", menu
    elif edition == "business":
        assert menu == ["Home", "Chat", "Jobs", "Mail", "Tasks", "Customers", "Warehouse", "Machines", "Numbers", "Files and docs", "More"], menu
    else:
        assert menu == ["Chat", "Today", "Jobs", "Tasks", "Calendar", "Notes", "Meetings", "Files", "More"], menu
    pages = every(page)
    assert len(pages) > 20
    go(page, "tools")
    listed = page.evaluate("() => [...document.querySelectorAll('#page .tool a')].map((a) => a.getAttribute('href').slice(2))")
    on_menu = page.evaluate("() => [...document.querySelectorAll('#rail a')].filter((a) => a.checkVisibility()).map((a) => a.getAttribute('href').slice(2))")
    assert not set(pages) - set(listed) - set(on_menu), "nothing that exists may become unreachable"
    wrong: dict[str, list[str]] = {}
    for at in [*pages, "tools", "messages/netie", *(["check", "calendar?view=month", "calendar?view=week"] if edition == "business" else [])]:
        go(page, at)
        assert page.evaluate("() => (document.querySelector('#page').innerText + (document.querySelector('.side')?.innerText || '') + (document.querySelector('.chat')?.innerText || '')).trim().length") > 10, at
        found = page.evaluate(AUDIT, width in TOUCH)
        if at.split("/")[0] not in OWN:
            found = [f for f in found if f.startswith(("sideways: the window", "under", "tab bar", "cut"))]
        if found:
            wrong[at] = found[:6]
    for at, found in wrong.items():
        print("WRONG", edition, width, at, found)
    assert not wrong, sorted(wrong)
    assert not page.errors, page.errors


def test_the_first_task_is_near_the_top_of_a_phone(open_: Any) -> None:
    page = open_("business", 390, "tasks")
    page.wait_for_selector(".r--pick")
    top = page.evaluate("document.querySelector('.r--pick').getBoundingClientRect().top - document.getElementById('bar').getBoundingClientRect().bottom")
    assert 0 < top <= 180, top
    assert not page.is_visible(".quick") and not page.is_visible(".filters")
    page.tap(".tk__filter")
    assert page.is_visible(".filters")
    page.tap("#barAdd")
    page.wait_for_selector("dialog[open] [name=title]")
    assert page.evaluate("parseFloat(getComputedStyle(document.querySelector('dialog[open] [name=title]')).fontSize)") >= 16


def finger(page: Any, selector: str, dx: int = 0, hold: int = 0) -> None:
    b = page.locator(selector).first.bounding_box()
    cdp = page.context.new_cdp_session(page)
    x, y = b["x"] + b["width"] * 0.45, b["y"] + b["height"] / 2
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    for n in range(1, 9 if dx else 1):
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x + dx * n / 8, "y": y}]})
    page.wait_for_timeout(hold or 30)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


@pytest.mark.only_chromium("a finger that moves is sent through Chromium's own tools")
def test_swipe_marks_done_and_undo_brings_it_back(app: Any, open_: Any) -> None:
    page = open_("business", 390, "tasks")
    row = f'.r--pick[data-id="{app.made.call}"]'
    page.wait_for_selector(row)
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(600)
    finger(page, row, dx=150)
    page.wait_for_selector(row, state="detached")
    assert status(app, app.made.call) == "done"
    page.wait_for_selector(".said >> text=Undo")
    page.wait_for_timeout(1100)  # headless Chrome drops a tap made within a second of a made-up swipe, on a blank page too
    page.tap(".said >> text=Undo")
    page.wait_for_selector(row)
    assert status(app, app.made.call) == "todo"
    finger(page, row, dx=30)  # too short: nothing happens and the task is not opened
    page.wait_for_timeout(400)
    assert status(app, app.made.call) == "todo" and not page.locator("dialog[open]").count()
    finger(page, row, dx=-150)
    page.wait_for_selector("[role=menu] >> text=Tomorrow")
    page.keyboard.press("Escape")
    finger(page, row, hold=700)
    page.wait_for_selector("[role=menu] >> text=Delete")
    assert not page.errors, page.errors


def status(app: Any, task: str) -> str:
    got = app.owner.get("/crew/company/tasks").json()
    rows = got if isinstance(got, list) else got.get("items", got.get("tasks"))
    return next(t for t in rows if t["id"] == task)["status"]


def test_pins_stay_after_a_reload(open_: Any) -> None:
    page = open_("business", 1280, "tools")
    pin = page.locator(".tool", has_text="Deals").locator(".tool__pin")
    pin.click()
    page.wait_for_function("() => [...document.querySelectorAll('#rail a')].some((a) => a.checkVisibility() && a.dataset.page === 'deals')")
    page.reload()
    page.wait_for_selector("#rail a[data-page=deals]")
    assert "Deals" in in_menu(page)
    page.locator(".tool", has_text="Deals").locator(".tool__pin").click()
    page.wait_for_function("() => ![...document.querySelectorAll('#rail a')].some((a) => a.checkVisibility() && a.dataset.page === 'deals')")


@pytest.mark.parametrize("width", [390, 1280])
def test_the_switcher_changes_the_edition_in_one_press(app: Any, open_: Any, width: int) -> None:
    page = open_("business", width)
    if width == 390:
        go(page, "tools")
        page.tap(".tools__ws")
    else:
        page.click("#brand")
    page.click("[role=menu] >> text=Personal")
    page.wait_for_function("() => document.body.dataset.edition === 'personal' && document.body.dataset.page === 'messages'")
    assert app.owner.get("/crew/company/workspace").json()["edition"] == "personal"
    assert "company" not in page.inner_text("body").lower(), "one person, no company words"
    assert not page.errors, page.errors


def test_the_keyboard_alone_is_enough(app: Any, open_: Any) -> None:
    page = open_("business", 1280, "today")
    page.keyboard.press("Control+k")
    page.wait_for_selector("dialog[open] input")
    page.keyboard.type("warehouse")
    page.keyboard.press("Enter")
    page.wait_for_function("() => document.body.dataset.page === 'stock'")
    page.focus("#rail a.rail__all")
    page.keyboard.press("Enter")
    page.wait_for_selector(".tool__pin")
    page.focus(".tool__pin >> nth=0")
    page.keyboard.press("Enter")
    page.wait_for_function("() => document.querySelector('.tool__pin').getAttribute('aria-pressed') === 'true'")
    page.keyboard.press("Enter")
    page.wait_for_function("() => document.querySelector('.tool__pin').getAttribute('aria-pressed') === 'false'")
    page.focus("#brand")
    page.keyboard.press("Enter")
    page.wait_for_selector("[role=menu]")
    page.keyboard.press("Escape")
    assert page.evaluate("document.activeElement.id") == "brand"
    seen = page.evaluate("getComputedStyle(document.activeElement).outlineStyle")
    assert seen != "none", "where the keyboard is must show"


def test_less_motion_means_none(open_: Any) -> None:
    page = open_("business", 390, "tasks", reduced_motion="reduce")
    page.wait_for_selector(".r--pick")
    page.tap("#rail a[data-page=today]")
    page.wait_for_timeout(40)
    assert page.evaluate("document.getAnimations().filter((a) => a.effect.getComputedTiming().duration > 1).length") == 0
    page.tap("#barAdd")
    assert page.evaluate("Math.max(...getComputedStyle(document.querySelector('.box, [role=menu]')).transitionDuration.split(',').map(parseFloat))") <= 0.001


def test_a_press_shows_at_once(open_: Any) -> None:
    page = open_("business", 1280, "tasks")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(400)
    b = page.locator("#rail a[data-page=mail]").bounding_box()
    page.mouse.move(b["x"] + 20, b["y"] + b["height"] / 2)
    page.mouse.down()
    page.wait_for_timeout(50)
    assert page.evaluate("getComputedStyle(document.querySelector('#rail a[data-page=mail]')).scale") == "0.97"
    page.mouse.up()


@pytest.mark.only_chromium("the service worker is left out in WebKit, and this waits for it")
def test_the_app_can_be_installed_and_says_so_without_a_network(app: Any, open_: Any) -> None:
    manifest = app.owner.get("/app.webmanifest").json()
    assert manifest["display"] == "standalone" and [s["name"] for s in manifest["shortcuts"]] == ["Chat", "New task", "Record"]
    assert any(i.get("purpose") == "maskable" for i in manifest["icons"])
    page = open_("personal", 1280)
    page.evaluate("navigator.serviceWorker.ready.then(() => true)")
    page.reload()
    page.context.set_offline(True)
    page.reload()
    page.wait_for_selector("text=No connection")
