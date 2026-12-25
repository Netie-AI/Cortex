"""The shell in a real browser: keys, menus, the dock, many rows at once, drag, the logo, and what stays text."""

from __future__ import annotations

import io
import os
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.crew_company_fake import UI, serve
from tests.crew_contrast import pairs

HOSTILE = "<img src=x onerror=\"window.broken=1\"><script>window.broken=1</script>"
PAGES = ["today", "netie", "customers", "customers/A-4", "deals", "plan", "tasks", "tasks?view=board", "numbers", "setup/s1", "activity", "care", "helpers/b2"]


def test_every_text_colour_is_readable_on_every_ground_and_on_glass() -> None:
    low = [f"{got:.2f} {theme}: {words} on {ground}" for theme, words, ground, got in pairs() if got < 4.5]
    assert low == []


def chrome() -> str | None:
    found = [os.environ.get("CREW_TEST_CHROME", ""), "/usr/bin/google-chrome", *map(str, Path("/opt/pw-browsers").glob("chromium-*/chrome-linux64/chrome"))]
    return next((p for p in found if p and Path(p).is_file()), None)


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    api = pytest.importorskip("playwright.sync_api")
    path = chrome()
    if path is None:
        pytest.skip("no Chrome here")
    with api.sync_playwright() as p:
        got = p.chromium.launch(executable_path=path, args=["--no-proxy-server"])
        yield got
        got.close()


@pytest.fixture()
def base() -> Iterator[str]:
    server = serve()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture()
def tab(browser: Any, base: str) -> Iterator[Any]:
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    # The shell on its own: Netie's part has its own server and tests, and takes the dock when it loads.
    ctx.route("**/co-netie.js", lambda r: r.fulfill(body="", content_type="text/javascript"))
    page = ctx.new_page()
    page.faults = []
    page.on("pageerror", lambda e: page.faults.append(str(e)))
    page.goto(base + "/app#/today")
    page.wait_for_selector(".brief")
    yield page
    assert page.faults == []
    ctx.close()


def go(tab: Any, to: str, wait: str) -> None:
    tab.evaluate("h => { location.hash = '#/' + h; }", to)
    tab.wait_for_selector(wait)


def test_the_logo_is_the_same_as_the_icon_file(tab: Any) -> None:
    image = pytest.importorskip("PIL.Image")
    tab.evaluate("() => { const d = document.createElement('div'); d.id = 'lab'; d.style = 'position:fixed;left:0;top:0;z-index:99'; d.append(Look.face('still', { size: 512 })); document.body.append(d); }")
    seen = image.open(io.BytesIO(tab.locator("#lab .tile").screenshot())).convert("RGB")
    want = image.open(UI / "art" / "icon-512.png").convert("RGB")
    assert seen.size == want.size == (512, 512)
    apart = sum(max(abs(a - b) for a, b in zip(p, q, strict=True)) > 60 for p, q in zip(seen.getdata(), want.getdata(), strict=True))
    assert apart / 512**2 < 0.001  # only the soft edge of the letter may differ
    assert tab.evaluate("getComputedStyle(document.querySelector('#lab .tile__dot')).scale + getComputedStyle(document.querySelector('#lab .tile__dot')).transform").endswith("matrix(0, 0, 0, 0, 0, 0)")


def test_the_dock_takes_what_a_part_gives_it(tab: Any) -> None:
    tab.keyboard.press("Control+j")
    tab.wait_for_selector("#dock >> text=Sales Analyst")
    tab.evaluate("""() => { window.told = []; Look.dock.mount((root, dock) => { const t = document.createElement('textarea'); t.id = 'mine'; root.append(t);
        return { context: (c) => told.push([c.page, c.name]), opened: () => told.push('opened'), closed: () => told.push('closed'), ask: (x) => { t.value = x; } }; }); }""")
    assert tab.is_visible("#mine") and "Sales Analyst" not in tab.inner_text("#dock")
    go(tab, "customers/A-1", ".one")
    assert ["customers", "Kedai Kopi Seri Pagi"] in tab.evaluate("told")
    tab.focus("#mine")
    tab.keyboard.press("Escape")
    tab.wait_for_selector("#dock", state="hidden")
    assert tab.evaluate("[told.at(-1), document.activeElement.id, Look.dock.isOpen]") == ["closed", "page", False]
    tab.click("#page .head .acts button:has-text('Ask Netie')")
    assert tab.input_value("#mine") == "About Kedai Kopi Seri Pagi: "


def test_right_click_and_the_keyboard_give_the_same_menu(tab: Any) -> None:
    go(tab, "tasks", ".r--pick")
    tab.click('[data-id="T-3"] .r__t', button="right", position={"x": 300, "y": 10})
    by_mouse = tab.locator(".menu .menu__i > span").all_inner_texts()
    tab.keyboard.press("Escape")
    tab.wait_for_selector(".menu", state="detached")
    tab.focus('[data-id="T-3"] .more')
    tab.keyboard.press("Enter")
    assert tab.locator(".menu .menu__i > span").all_inner_texts() == by_mouse
    assert {"Open", "Select", "Ask Netie about this", "Done", "Due tomorrow", "Delete"} <= set(by_mouse)
    tab.keyboard.press("End")
    assert tab.evaluate("document.activeElement.innerText").strip() == "Delete"
    tab.keyboard.type("doi")
    assert tab.evaluate("document.activeElement.innerText").startswith("Doing")
    tab.keyboard.press("Enter")
    tab.wait_for_selector('[data-id="T-3"] .dotbtn[data-s="doing"]')
    tab.wait_for_selector("#said >> text=T-3 moved to Doing")
    assert tab.locator(".menu").count() == 0


def test_many_tasks_at_once_with_one_undo(tab: Any) -> None:
    go(tab, "tasks", ".r--pick")
    before = tab.locator(".r--pick").count()
    tab.focus('[data-k="tT-1"]')
    tab.keyboard.press("x")
    tab.keyboard.press("ArrowDown")
    tab.keyboard.press("ArrowDown")
    tab.keyboard.press("Shift+X")
    assert tab.inner_text(".picked b") == "3 selected"
    tab.click(".picked >> text=Move to")
    tab.click(".menu >> text=Done")
    tab.wait_for_function("n => document.querySelectorAll('.r--pick').length === n", arg=before - 3)
    tab.wait_for_selector("text=3 tasks moved to Done")
    assert tab.locator(".picked").count() == 0
    tab.click("#said button")
    tab.wait_for_function("n => document.querySelectorAll('.r--pick').length === n", arg=before)


def test_a_name_is_changed_in_place_and_a_refused_change_comes_back(tab: Any, base: str) -> None:
    go(tab, "tasks", ".r--pick")
    tab.focus('[data-k="tT-3"]')
    tab.keyboard.press("e")
    tab.keyboard.press("Control+a")
    tab.keyboard.type("Order brown tape")
    tab.keyboard.press("Enter")
    tab.wait_for_selector("text=Name changed")
    assert tab.inner_text('[data-k="tT-3"]') == "Order brown tape"
    tab.evaluate("""async () => { const t = await (await fetch('/crew/company/tasks/T-3')).json(); await fetch('/crew/company/tasks/T-3', { method: 'PATCH', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ priority: 2, version: t.version }) }); }""")
    tab.click('[data-id="T-3"] .dotbtn')
    tab.wait_for_selector("text=Not saved.")
    tab.wait_for_selector('[data-id="T-3"] .mark--2')
    assert tab.get_attribute('[data-id="T-3"] .dotbtn', "data-s") == "todo"


def test_a_deal_is_dragged_and_escape_lets_go(tab: Any) -> None:
    go(tab, "deals", ".card")

    def drag(end: str) -> None:
        a, b = tab.locator('[data-id="D-3"]').bounding_box(), tab.locator('[data-lane="quoted"]').bounding_box()
        tab.mouse.move(a["x"] + 60, a["y"] + 14)
        tab.mouse.down()
        tab.mouse.move(b["x"] + 40, b["y"] + 200, steps=8)
        tab.wait_for_selector(".lane.is-over")
        tab.keyboard.press("Escape") if end == "escape" else None
        tab.mouse.up()

    drag("escape")
    assert tab.locator('[data-lane="lead"] [data-id="D-3"]').count() == 1 and not tab.is_visible("dialog[open]")
    drag("drop")
    tab.wait_for_selector('[data-lane="quoted"] [data-id="D-3"]')
    tab.wait_for_selector("text=moved to Quoted")
    assert not tab.is_visible("dialog[open]")  # letting go is not a click
    tab.focus('[data-k="dD-3"]')
    tab.keyboard.press("Shift+ArrowRight")
    tab.wait_for_selector('[data-lane="won"] [data-id="D-3"]')


def test_the_command_bar_finds_and_does(tab: Any) -> None:
    tab.keyboard.press("Control+k")
    tab.keyboard.type("new deal 50 chairs")
    tab.wait_for_selector("text=New deal: 50 chairs")
    tab.keyboard.press("Enter")
    assert tab.input_value("#coBox input[name=title]") == "50 chairs"
    tab.keyboard.press("Escape")
    tab.wait_for_selector("#coBox", state="hidden")
    tab.keyboard.press("Control+k")
    tab.keyboard.type("harbour")
    tab.keyboard.press("Enter")  # at once: it waits for the answer instead of taking what was there before
    tab.wait_for_selector("h1 >> text=Harbour Lane Dental")
    tab.evaluate("document.activeElement.blur()")
    tab.keyboard.press("g")
    tab.keyboard.press("d")
    tab.wait_for_selector(".board")
    tab.keyboard.press("?")
    assert "Search" in tab.inner_text("dialog[open]")


def test_what_netie_has_ready_waits_for_an_answer(tab: Any) -> None:
    hero = tab.locator(".hero")
    assert "Friday business review" in hero.inner_text() and tab.evaluate("readyAnswers") == []
    hero.locator("text=Change something").click()
    tab.keyboard.type("Fewer words")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".hero >> text=Who to chase this week")
    hero.locator("text=Not this").click()
    tab.wait_for_selector(".hero", state="detached")
    assert tab.evaluate("readyAnswers") == [["r1", "change", "Fewer words"], ["r2", "not"]]


def test_names_from_people_stay_text_everywhere(tab: Any) -> None:
    tab.evaluate("""async (bad) => { const add = (k, f) => fetch('/crew/company/' + k, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(f) }).then((r) => r.json());
        const a = await add('accounts', { name: bad, about: bad }); window.bad = a.id; await add('deals', { title: bad, account_id: a.id }); await add('tasks', { title: bad, account_id: a.id, status: 'waiting', owner: 'me' });
        Look.ready([{ id: 'x', title: bad, why: bad, basis: bad, learned: bad, picture: { kind: 'rows', title: bad, columns: [bad], rows: [[bad]], note: bad } }]); Look.toast(bad); }""", HOSTILE)
    for to, wait in (("customers", ".people"), ("tasks", ".r--pick"), ("deals", ".card"), ("today", ".hero"), ("customers/" + tab.evaluate("bad"), ".one")):
        go(tab, to, wait)
        tab.wait_for_timeout(150)
        assert HOSTILE in tab.inner_text("#page") and tab.locator("#page img, #page script, #said img").count() == 0, to
    tab.click('.head [aria-haspopup="menu"]')
    assert HOSTILE in tab.inner_text(".menu") and tab.evaluate("window.broken") is None


@pytest.mark.parametrize("size", [(1440, 900), (1024, 768), (390, 844)])
def test_no_page_is_wider_than_the_window(browser: Any, base: str, size: tuple[int, int]) -> None:
    ctx = browser.new_context(viewport={"width": size[0], "height": size[1]}, reduced_motion="reduce")
    page = ctx.new_page()
    page.goto(base + "/app#/today")
    page.wait_for_selector(".brief")
    wide = []
    for to in PAGES:
        page.evaluate("h => { location.hash = '#/' + h; }", to)
        page.wait_for_timeout(350)
        over = page.evaluate("[document.documentElement.scrollWidth - innerWidth, document.getElementById('page').scrollWidth - document.getElementById('page').clientWidth]")
        if max(over) > 1:
            wide.append((to, over))
    ctx.close()
    assert wide == []


def test_less_motion_and_less_glass_are_honoured(browser: Any, base: str) -> None:
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    ctx.new_cdp_session(page).send("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}, {"name": "prefers-reduced-transparency", "value": "reduce"}]})
    page.goto(base + "/app#/today")
    page.wait_for_selector(".figs .fig__v")
    page.wait_for_timeout(200)
    page.evaluate("Look.state('thinking')")
    page.wait_for_timeout(100)
    assert page.evaluate("document.getAnimations().filter((a) => a.playState === 'running').length") == 0
    page.keyboard.press("Control+j")
    assert page.evaluate("getComputedStyle(document.getElementById('dock')).backdropFilter") == "none"
    ctx.close()
