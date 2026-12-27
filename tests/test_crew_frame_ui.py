"""The frame of Crew in a real browser: Home with what runs, Search as the one place, Next, the menu, a phone, phone messages.

Each test looks at what the person sees: the words on the page, the rows, where a press lands. The jobs part of the server is
given by routes in the browser (``tests/crew_frame_dev.py``), in the shapes of docs/JOBS.md; everything else is the made-up
company of ``tests/crew_company_fake.py``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import pytest

from tests.crew_frame_dev import DONE, READY, RUNNING, ago, at, chrome, company, install, job, step

UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"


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
    with company() as url:
        yield url


@pytest.fixture()
def opened(browser: Any, base: str) -> Iterator[Any]:
    made: list[Any] = []
    more = ExitStack()

    def go(at_: str = "today", size: tuple[int, int] = (1440, 900), wait: str = ".brief", mode: str = "full", **routes: Any) -> Any:
        url = base if mode == "full" else more.enter_context(company(mode))
        phone = size[0] < 800
        ctx = browser.new_context(viewport={"width": size[0], "height": size[1]}, reduced_motion="reduce", has_touch=phone, is_mobile=size[0] < 500, bypass_csp=True)
        made.append(ctx)
        install(ctx, **routes)
        page = ctx.new_page()
        page.faults = []
        page.on("pageerror", lambda e: page.faults.append(str(e)))
        page.goto(f"{url}/app#/{at_}")
        page.wait_for_selector(wait)
        return page

    yield go
    for ctx in made:
        for page in ctx.pages:
            assert page.faults == [], page.faults
        ctx.close()
    more.close()


def hash_(page: Any) -> str:
    return str(page.evaluate("location.hash"))


# ---- Home ----

def test_home_shows_one_line_for_each_running_job_above_the_list(opened: Any) -> None:
    fresh = [{**j, "started_at": ago(m)} for j, m in zip(RUNNING, (14, 63), strict=True)]  # theirs are from when the file was read: minutes ago in a whole run
    page = opened(jobs=[*fresh, READY, DONE])
    page.wait_for_selector(".runs .run")
    runs = page.locator(".runs .run")
    assert runs.count() == 2
    first = runs.nth(0).inner_text()
    assert "Chase the overdue invoices" in first and "Stock checker is reading stock.csv" in first and re.search(r"\b1[4-9] min\b", first), first  # 14 when the server began
    assert "1 h 3 min" in runs.nth(1).inner_text() or "1 h 4 min" in runs.nth(1).inner_text()
    assert runs.nth(0).locator(".run__steps i").count() == 3
    assert runs.nth(0).locator(".run__steps").get_attribute("aria-label") == "1 of 3 steps done"
    assert page.locator(".runs .run__all").inner_text() == "All jobs"
    # what runs stands above the list, and nothing else stands between the head and it
    assert page.evaluate("document.querySelector('.runs').previousElementSibling.matches('.brief')")
    assert page.evaluate("document.querySelector('.runs').getBoundingClientRect().bottom <= document.querySelector('.home__q').getBoundingClientRect().top")
    # a finished job is in the list as Ready; one that was accepted is nowhere
    page.wait_for_selector('.q__g >> text="Ready"')
    row = page.locator('.q__b:has-text("Who to call this week")')
    assert row.locator("small").inner_text() == "Ready"
    assert "Old report" not in page.inner_text("#page")
    runs.nth(0).click()
    page.wait_for_function("location.hash === '#/jobs/j1'")


def test_home_shows_at_most_three_running_and_none_when_nothing_runs(opened: Any) -> None:
    many = [job(f"r{i}", f"Running job {i}", "working", f"Step {i} is working", 5 + i, [step("a", "One", "working", "Maker")]) for i in range(5)]
    page = opened(jobs=many)
    page.wait_for_selector(".runs .run")
    assert page.locator(".runs .run").count() == 3
    assert page.locator(".runs .run__all").inner_text() == "All jobs (5)"
    quiet = opened(jobs=[READY, DONE])
    quiet.wait_for_selector('.q__b:has-text("Who to call this week")')
    assert quiet.locator(".runs").count() == 0


def test_all_clear_has_one_box_that_opens_jobs_with_the_words(opened: Any) -> None:
    page = opened(jobs=[], work=0, quiet=True)
    page.wait_for_selector(".home__say")
    assert page.inner_text(".brief h1") == "All clear"
    assert page.locator(".home--clear .home__m > *").count() == 1, page.inner_text(".home--clear")
    assert page.locator(".figs, .since, .home__q").count() == 0
    page.fill(".home__say input", "Find who has not paid since October")
    page.keyboard.press("Enter")
    page.wait_for_selector("[data-k=jb-goal]")
    page.wait_for_function("document.querySelector('[data-k=jb-goal]').value === 'Find who has not paid since October'")


def test_the_name_of_a_column_becomes_words(opened: Any) -> None:
    page = opened()
    said = page.evaluate("() => ['price_rm', 'customer_id', 'url', 'order.date', 'What an id is', ''].map(Co.sentence)")
    assert said == ["Price RM", "Customer ID", "URL", "Order date", "What an id is", ""]


def test_home_with_sixty_things_keeps_them_all_counted(opened: Any) -> None:
    page = opened(jobs=[], work=60, quiet=True)
    page.wait_for_selector(".q__b")
    assert page.inner_text(".brief h1") == "60 to review"
    assert page.locator(".q__b").count() == 60


def test_all_clear_is_not_said_while_a_part_could_not_be_read(opened: Any) -> None:
    """Nothing waits, and Jobs did not answer: "All clear" was all it said, although a job may well wait for a yes."""
    page = opened(jobs=[], work=0, quiet=True, wait=".brief h1")
    assert page.inner_text(".brief h1") == "All clear"
    page.context.route(at("/crew/jobs"), lambda r: r.fulfill(status=500, body='{"detail": "broken"}', content_type="application/json"))
    page.evaluate("Co.refresh()")
    page.wait_for_selector(".home__lost")
    assert page.inner_text(".home__lost") == "Jobs: this part could not be shown just now. Everything else is here."
    assert page.inner_text(".brief h1") == "Nothing else waits"


# ---- Search ----

def test_new_job_from_search_by_keyboard_only(opened: Any) -> None:
    page = opened(jobs=[*RUNNING])
    page.keyboard.press("Control+k")
    page.wait_for_selector("#finder[open] input")
    page.keyboard.type("chase cold storage invoices")
    first = page.locator("#finder .finder__o").first
    assert first.inner_text().startswith("New job: chase cold storage invoices")
    texts = page.locator("#finder .finder__o").all_inner_texts()
    assert any(t.startswith("Ask Netie: chase cold storage invoices") for t in texts)
    page.keyboard.press("Enter")  # at once: Enter waits for the records, and nothing fits better
    page.wait_for_selector("[data-k=jb-goal]")
    page.wait_for_function("document.querySelector('[data-k=jb-goal]').value === 'chase cold storage invoices'")


def test_records_that_come_late_do_not_move_the_line_somebody_went_to(opened: Any) -> None:
    """The records go in above "New task", and the arrow stayed at the second line: another one by then."""
    page = opened(jobs=[])
    page.evaluate("() => { const f = window.fetch; window.fetch = async (u, o) => { if (String(u).includes('/company/accounts')) await new Promise((r) => setTimeout(r, 500)); return f(u, o); }; }")
    page.keyboard.press("Control+k")
    page.wait_for_selector("#finder[open] input")
    page.keyboard.type("harb")
    on = "document.querySelector('#finder [aria-selected=true]').textContent"
    page.keyboard.press("ArrowDown")
    assert page.evaluate(on).startswith("New task: harb")
    page.wait_for_selector("#finder .finder__o >> text=Harbour Lane Dental")
    assert page.evaluate(on).startswith("New task: harb")
    assert page.get_attribute("#finder input", "aria-activedescendant") == page.locator("#finder [aria-selected=true]").get_attribute("id")


def test_the_search_does_not_say_nothing_when_it_could_not_look(opened: Any) -> None:
    """ "Nothing is called ... yet" stood there also when the records were not read at all."""
    page = opened(jobs=[])
    page.keyboard.press("Control+k")
    page.wait_for_selector("#finder[open] input")
    page.keyboard.type("zzyx")
    page.wait_for_selector("#finder .finder__note >> text=Nothing is called \"zzyx\" yet.")
    page.context.route(at("/crew/company/accounts"), lambda r: r.fulfill(status=500, body='{"detail": "broken"}', content_type="application/json"))
    page.keyboard.type("w")
    page.wait_for_selector("#finder .finder__note >> text=Some of your records could not be read just now.")


# ---- what was typed ----
def test_a_form_shut_by_mistake_can_be_gone_on_with(opened: Any) -> None:
    """Esc in a form threw away what stood in it, and nothing brought it back."""
    page = opened("tasks", wait=".page--tasks .head")
    page.click(".page--tasks .head button:text-is('New task')")
    page.wait_for_selector("#coBox[open]")
    page.keyboard.press("Escape")  # nothing was typed, so there is nothing to say
    page.wait_for_selector("#coBox:not([open])", state="attached")
    page.wait_for_timeout(200)
    assert page.locator("#said").is_hidden()
    page.click(".page--tasks .head button:text-is('New task')")
    page.wait_for_selector("#coBox[open]")
    page.keyboard.type("Call the lift company about the noise")
    page.keyboard.press("Escape")
    page.wait_for_selector("#said >> text=Not saved")
    page.evaluate("location.hash = '#/customers'")  # also from another page
    page.wait_for_selector(".page--customers")
    page.click("#said button:text-is('Go on writing')")
    page.wait_for_selector("#coBox[open]")
    assert page.locator("#coBox [name=title]").input_value() == "Call the lift company about the noise"
    page.click("#coBox button[type=submit]")
    page.wait_for_selector("#coBox:not([open])", state="attached")
    page.wait_for_timeout(200)
    assert "Not saved" not in page.locator("#said").inner_text()  # it was
    page.evaluate("location.hash = '#/tasks'")
    page.wait_for_selector(".page--tasks >> text=Call the lift company about the noise")


def test_a_press_beside_a_sheet_does_not_throw_away_what_was_typed(opened: Any) -> None:
    page = opened()
    page.evaluate("Look.sheet({ title: 'Try', body: Co.h('textarea', { 'aria-label': 'Words' }) })")
    page.mouse.click(10, 10)
    page.wait_for_selector("dialog[aria-label=Try][open]", state="detached")  # nothing in it: a press beside it shuts it
    page.evaluate("Look.sheet({ title: 'Try', body: Co.h('textarea', { 'aria-label': 'Words' }) })")
    page.locator("dialog[aria-label=Try][open] textarea").click()
    page.keyboard.type("Half a thought")
    page.mouse.click(10, 10)
    page.wait_for_timeout(300)
    assert page.locator("dialog[aria-label=Try][open] textarea").input_value() == "Half a thought"
    page.keyboard.press("Escape")
    page.wait_for_selector("dialog[aria-label=Try][open]", state="detached")


def test_the_first_results_stand_within_100_ms_of_the_key(opened: Any) -> None:
    page = opened(jobs=[])
    page.keyboard.press("Control+k")
    page.wait_for_selector("#finder[open] input")
    # The results are put in the list by the key's own handler, before the browser paints again: the time is that handler's,
    # five keys, the slowest counted. (Frame times of a headless browser on a shared machine are not a measure of the app.)
    took = page.evaluate("""() => { const input = document.querySelector('#finder input'), all = [];
        for (const q of ['c', 'cu', 'cus', 'cust', 'cus']) { const t0 = performance.now(); input.value = q; input.dispatchEvent(new Event('input', { bubbles: true }));
          const o = document.querySelector('#finder .finder__o'); all.push(o && o.textContent.toLowerCase().includes(q) ? performance.now() - t0 : 9999); }
        return Math.max(...all); }""")
    assert took < 100, took
    assert "New task" in " ".join(page.locator("#finder .finder__o").all_inner_texts()) or page.locator("#finder .finder__o").count() > 1


def test_a_name_that_fits_comes_before_new_job_and_what_was_used_last_comes_first(opened: Any) -> None:
    page = opened(jobs=[])
    page.keyboard.press("Control+k")
    page.keyboard.type("harbour")
    page.keyboard.press("Enter")
    page.wait_for_selector("h1 >> text=Harbour Lane Dental")
    page.keyboard.press("Control+k")
    page.wait_for_selector("#finder .finder__g")
    assert page.locator("#finder .finder__g").first.inner_text() == "Used lately"
    assert "Harbour Lane Dental" in page.locator("#finder .finder__o").first.inner_text()
    page.reload()
    page.wait_for_selector("h1 >> text=Harbour Lane Dental")
    page.keyboard.press("Control+k")
    page.wait_for_selector("#finder .finder__o")
    assert "Harbour Lane Dental" in page.locator("#finder .finder__o").first.inner_text()  # kept in this browser


def test_search_opens_from_the_glass_on_a_phone_and_rows_take_a_thumb(opened: Any) -> None:
    page = opened(size=(390, 844), wait="#page .page__in", jobs=[])
    page.tap("#barFind")
    page.wait_for_selector("#finder[open] .finder__o")
    page.keyboard.type("invoice")
    page.wait_for_selector("#finder .finder__o >> text=New job: invoice")
    heights = page.evaluate("[...document.querySelectorAll('#finder .finder__o')].map((o) => o.getBoundingClientRect().height)")
    assert min(heights) >= 44, heights
    box = page.evaluate("(() => { const r = document.getElementById('finder').getBoundingClientRect(); return [r.left, r.right]; })()")
    assert box[0] >= 0 and box[1] <= 390


# ---- Next ----

QUESTION = {"id": "q1", "space_id": "b1", "who": "Sales Analyst", "question": "Which month goes first?", "options": [{"id": "1", "label": "November"}, {"id": "2", "label": "October"}], "state": "open", "kind": "choose", "asked_at": "2026-12-24T09:00:00+00:00", "shows": [], "many": False, "other": False}


def test_next_after_an_answer_is_offered_and_never_opened_by_itself(browser: Any, base: str) -> None:
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce", bypass_csp=True)
    install(ctx, jobs=[READY], nxt={"ref": "job/j3", "title": "Who to call this week", "kind": "job", "open": "jobs/j3"})
    state = {"open": True}
    ctx.route(at("/crew/questions"), lambda r: r.fulfill(body=json.dumps([QUESTION] if state["open"] else []), content_type="application/json"))

    def answer(r: Any) -> None:
        state["open"] = False
        r.fulfill(body=json.dumps({**QUESTION, "state": "answered", "picks": ["1"], "words": "", "told": True, "answered_by": "person"}), content_type="application/json")

    ctx.route(at("/crew/questions/q1/answer"), answer)
    page = ctx.new_page()
    faults: list[str] = []
    page.on("pageerror", lambda e: faults.append(str(e)))
    page.goto(base + "/app#/today")
    page.wait_for_selector('.q__b:has-text("Which month goes first?")')
    page.click('.q__b:has-text("Which month goes first?")')
    page.click('.pre .choice:has-text("November")')
    page.wait_for_selector("#said >> text=Next: Who to call this week")
    page.wait_for_timeout(400)
    assert hash_(page) == "#/today"  # offered, not opened
    page.click("#said button:has-text('Open')")
    page.wait_for_function("location.hash === '#/jobs/j3'")
    assert faults == []
    ctx.close()


def test_n_and_the_next_button_go_to_the_next_thing_and_fall_back_to_home(opened: Any) -> None:
    page = opened(jobs=[READY], nxt={"ref": "job/j3", "title": "Who to call this week", "kind": "job", "open": "jobs/j3"})
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("n")
    page.wait_for_function("location.hash === '#/jobs/j3'")
    assert page.locator("#coBox[open]").count() == 0  # N is Next now, not a new task
    # a job has the button at the top
    page.wait_for_selector("#barNext")  # it comes with the page, a moment after the address
    # without the server's answer: the first of Home's list
    old = opened(jobs=[], work=6, quiet=True)
    old.wait_for_selector(".q__b")
    old.click(".brief__next")
    old.wait_for_function("location.hash !== '#/today'")
    assert hash_(old) == "#/tasks"


# ---- the menu ----

def test_the_menu_is_made_narrow_and_wide_and_remembers_it(opened: Any) -> None:
    page = opened(jobs=[])
    names = page.evaluate("[...document.querySelectorAll('#rail a')].filter((a) => a.checkVisibility()).map((a) => a.querySelector('span').textContent.trim())")
    assert names[:5] == ["Home", "Chat", "Jobs", "Mail", "Tasks"] and names[-1] == "More", names
    wide = page.evaluate("document.getElementById('rail').getBoundingClientRect().width")
    page.click("#railFold")
    page.wait_for_function("document.getElementById('rail').getBoundingClientRect().width < 80")
    assert page.evaluate("[...document.querySelectorAll('#rail a span')].every((s) => !s.checkVisibility())")
    assert page.get_attribute("#railFold", "aria-pressed") == "true"
    assert page.get_attribute('#rail a[data-page="jobs"]', "title") == "Jobs"
    page.reload()
    page.wait_for_selector(".brief")
    assert page.evaluate("document.getElementById('rail').getBoundingClientRect().width") < 80
    page.evaluate("document.activeElement.blur()")
    page.keyboard.press("[")
    page.wait_for_function(f"document.getElementById('rail').getBoundingClientRect().width >= {wide - 1}")


@pytest.mark.parametrize(("edition", "tabs"), [("business", ["Home", "Chat", "Jobs", "Mail", "More"]), ("personal", ["Chat", "Today", "Jobs", "Tasks", "More"])])
def test_a_phone_has_five_tabs(opened: Any, edition: str, tabs: list[str]) -> None:
    page = opened(size=(390, 844), wait="#page .page__in, .chat", jobs=[], edition=edition)
    page.wait_for_function("document.body.dataset.edition")
    got = page.evaluate("[...document.querySelectorAll('#rail a')].filter((a) => a.checkVisibility()).map((a) => a.querySelector('span').textContent.trim())")
    assert got == tabs, got
    sizes = page.evaluate("[...document.querySelectorAll('#rail a')].filter((a) => a.checkVisibility()).map((a) => [a.getBoundingClientRect().width, a.getBoundingClientRect().height])")
    assert all(w >= 44 and h >= 44 for w, h in sizes), sizes


def test_more_has_four_groups_and_search_on_top(opened: Any) -> None:
    page = opened("tools", wait=".tools", jobs=[])
    assert page.locator("#page .tools__g h2").all_inner_texts() == ["Work", "Business", "Files", "Settings"]
    assert page.evaluate("document.querySelector('#page .tools__find').getBoundingClientRect().top < document.querySelector('#page .tools__g').getBoundingClientRect().top")
    page.fill("#page .tools__find", "warehouse")
    assert page.locator("#page .tool:not([hidden])").all_inner_texts()[0].startswith("Warehouse")


# ---- a phone ----

AUDIT = """() => {
  const seen = (e) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true }) && e.getClientRects().length;
  const out = [], W = innerWidth;
  if (document.documentElement.scrollWidth > W + 1) out.push('window ' + document.documentElement.scrollWidth);
  const page = document.getElementById('page'); if (seen(page) && page.scrollWidth > page.clientWidth + 1) out.push('page ' + page.scrollWidth);
  for (const e of document.querySelectorAll('#rail a, #bar button, #bar a, #page button, #page a[href], #page input')) {
    if (!seen(e) || e.closest('[hidden], p, .md, td, .since') || getComputedStyle(e).display === 'inline') continue;
    const r = e.getBoundingClientRect(); if (r.width < 3 || r.bottom < 0 || r.top > innerHeight) continue;
    if (r.height < 43.5) out.push('small ' + Math.round(r.width) + 'x' + Math.round(r.height) + ' ' + (e.getAttribute('aria-label') || e.textContent).trim().slice(0, 30));
  }
  return out;
}"""


@pytest.mark.parametrize("at_", ["today", "tools", "first"])
def test_no_sideways_scroll_at_360_and_44_px_targets(opened: Any, at_: str) -> None:
    if at_ == "first":
        page = opened("today", size=(360, 740), wait=".first1", mode="empty", jobs=[], quiet=True, fresh=True)
    else:
        page = opened(at_, size=(360, 740), wait="#page .page__in", jobs=[*RUNNING, READY])
    page.wait_for_timeout(500)
    assert page.evaluate(AUDIT) == []


def test_a_tab_pressed_twice_goes_to_its_top_and_a_page_keeps_its_place(opened: Any) -> None:
    page = opened(size=(390, 844), wait=".q__b", jobs=[], work=60, quiet=True)
    page.evaluate("document.getElementById('page').scrollTop = 1200")
    page.wait_for_timeout(100)
    page.tap('#rail a[data-page="jobs"]')
    page.wait_for_selector(".page--jobs")
    page.tap('#rail a[data-page="today"]')
    page.wait_for_selector(".page--today .q__b")
    page.wait_for_function("document.getElementById('page').scrollTop > 1000")
    page.tap('#rail a[data-page="today"]')
    page.wait_for_function("document.getElementById('page').scrollTop === 0")


SWIPE = """([x0, y0, x1, y1]) => {
  const at = (x, y) => new Touch({ identifier: 1, target: document.getElementById('page'), clientX: x, clientY: y });
  const send = (type, x, y) => document.getElementById('page').dispatchEvent(new TouchEvent(type, { bubbles: true, cancelable: true, touches: type === 'touchend' ? [] : [at(x, y)], changedTouches: [at(x, y)] }));
  send('touchstart', x0, y0); for (let i = 1; i <= 6; i++) send('touchmove', x0 + (x1 - x0) * i / 6, y0 + (y1 - y0) * i / 6); send('touchend', x1, y1);
}"""


@pytest.mark.only_chromium("a page cannot make a Touch in WebKit")
def test_a_swipe_from_the_left_edge_goes_back_and_a_pull_reads_the_page_again(opened: Any) -> None:
    page = opened(size=(390, 844), wait=".q__b", jobs=[], work=6, quiet=True)
    page.tap('#rail a[data-page="jobs"]')
    page.wait_for_selector(".page--jobs")
    page.evaluate(SWIPE, [4, 400, 200, 410])
    page.wait_for_function("location.hash === '#/today'")
    page.wait_for_selector(".page--today .q__b")
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url) if "/crew/company/today" in r.url else None)
    page.evaluate(SWIPE, [200, 200, 205, 420])
    page.wait_for_timeout(600)
    assert asked, "a pull at the top reads Home again"


def test_the_tab_bar_steps_aside_for_the_keyboard_and_stays_off_the_home_bar(opened: Any) -> None:
    page = opened(size=(390, 844), wait="#page .page__in", jobs=[], work=0, quiet=True)
    assert page.evaluate("getComputedStyle(document.getElementById('rail')).paddingBottom") is not None
    css = (UI / "co-menu.css").read_text(encoding="utf-8")
    assert "env(safe-area-inset-bottom)" in css and "env(safe-area-inset-top)" in css and "env(safe-area-inset-left)" in css
    page.tap(".home__say input")
    page.wait_for_function("!document.getElementById('rail').checkVisibility()")


def test_a_press_answers_at_once(opened: Any) -> None:
    page = opened(size=(390, 844), wait="#page .page__in", jobs=[])
    css = (UI / "co-menu.css").read_text(encoding="utf-8")
    assert "touch-action: manipulation" in css
    assert page.evaluate("getComputedStyle(document.querySelector('#rail a')).touchAction") == "manipulation"
    # Everything of ours that runs on a press (pointer down, up, click) is done within 50 ms, so the pressed look, which is
    # CSS with no fade on a touch screen, is painted on the next frame. Frame times of a headless browser on a shared machine
    # are not a measure of the app, so the work itself is timed, five times, the slowest counted.
    took = page.evaluate("""() => { const a = document.querySelector('#rail a[data-page="tasks"]') || document.querySelector('#rail a[data-page="jobs"]'), all = [];
        for (let i = 0; i < 5; i++) { const t0 = performance.now(), o = { bubbles: true, cancelable: true, pointerType: 'touch', isPrimary: true };
          a.dispatchEvent(new PointerEvent('pointerdown', o)); a.dispatchEvent(new PointerEvent('pointerup', o)); a.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true })); all.push(performance.now() - t0); }
        return Math.max(...all); }""")
    assert took < 50, took
    assert "transition-duration: 0s" in css and ":active" in css
    page.wait_for_function("() => document.body.dataset.page !== 'today'")


# ---- the first minute ----

def test_a_press_while_a_page_moves_in_counts(browser: Any, base: str) -> None:
    """For a third of a second after every change of page the browser gives a press to nobody. Whoever knows where the button is was not heard."""
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, bypass_csp=True)  # with movement, as most people have it
    install(ctx)
    # The movement to Tasks takes ten seconds here, so a slow machine presses in the middle of it too. It is not cut short after 900 ms.
    ctx.add_init_script("const later = setTimeout; window.setTimeout = (f, ms, ...more) => later(f, ms === 900 ? 60000 : ms, ...more)")
    page = ctx.new_page()
    page.goto(f"{base}/app#/today")
    page.wait_for_selector(".brief")
    go = "([to, long]) => { document.documentElement.style.setProperty('--t-page', long); location.hash = to; }"

    def press(what: str, let_go: str = "") -> None:
        """Opens Tasks, and presses before it stands still."""
        page.evaluate(go, ["#/today", "1ms"])
        page.wait_for_selector("#page .page--today")
        page.wait_for_function("document.documentElement.dataset.go === undefined")
        page.evaluate(go, ["#/tasks", "10s"])
        page.wait_for_selector("#page .page--tasks")
        spot = [page.locator(sel).first.bounding_box() for sel in (what, let_go or what)]
        for _ in range(50):  # Chromium hears no press on the page from the moment on that it moves. An engine that does has nothing to wait for
            if page.evaluate("document.elementFromPoint(400, 400) === document.documentElement"):
                break
            page.wait_for_timeout(30)
        page.mouse.move(spot[0]["x"] + 9, spot[0]["y"] + spot[0]["height"] / 2)
        page.mouse.down()
        page.mouse.move(spot[1]["x"] + 9, spot[1]["y"] + spot[1]["height"] / 2)
        page.mouse.up()

    press("#page [aria-label='Add a task'], #page [placeholder='Add a task']")
    page.keyboard.type("Order the boxes")
    assert page.evaluate("document.activeElement.value") == "Order the boxes"
    press("#page a:text-is('Board')")
    page.wait_for_function("location.hash.includes('board')")
    press("#page a:text-is('Board')", "#page a:text-is('List')")  # let go on another one: nothing was pressed
    page.wait_for_timeout(300)
    assert "board" not in hash_(page) and "list" not in hash_(page)
    ctx.close()


def test_the_first_question_covers_nothing_and_three_steps_can_be_skipped(opened: Any) -> None:
    page = opened(wait=".first1__ask", mode="empty", jobs=[], quiet=True, fresh=True, ask=True)
    assert page.locator(".remind, .ask-ws").count() == 0  # no card over the page
    assert page.evaluate("getComputedStyle(document.querySelector('.first1__ask')).position") == "static"
    page.click("text=Use for a company")
    page.wait_for_selector(".first1__s")
    assert page.locator(".first1__s h2").all_inner_texts() == ["Name", "One file or example", "First job"]
    for _ in range(3):
        page.locator(".first1__s:not(.is-done) button:has-text('Skip')").first.click()
    page.wait_for_selector(".home__say")
    assert page.inner_text(".brief h1") == "All clear"


def test_the_first_job_goes_to_its_plan_or_says_why_not(opened: Any) -> None:
    page = opened(wait=".first1__s", mode="empty", jobs=[], quiet=True, fresh=True)
    page.click(".first1__s[data-step='job'] button:has-text('Run it')")
    page.wait_for_selector(".first1__plan >> text=Jobs cannot run in this copy yet.")
    planned = job("f1", "Which machine stood still longest", "plan", "", 0, [step("a", "Read the machine log", "waiting", "Floor watcher"), step("b", "Work out the cost", "waiting", "Costing")])
    other = opened(wait=".first1__s", mode="empty", jobs=[], quiet=True, fresh=True)
    other.context.route(at("/crew/jobs"), lambda r: r.fulfill(body=json.dumps(planned), content_type="application/json") if r.request.method == "POST" else r.fallback())
    other.context.route(at("/crew/jobs/f1"), lambda r: r.fulfill(body=json.dumps(planned), content_type="application/json"))
    other.click(".first1__s[data-step='job'] button:has-text('Run it')")
    other.wait_for_selector("text=Read the machine log")  # on its own page: the plan, who does what, and Start
    text = other.inner_text("#page")
    assert hash_(other) == "#/jobs/f1" and "Floor watcher" in text and "Costing" in text and "Start" in text


# ---- phone messages ----

def test_a_phone_message_carries_no_words_of_the_company(browser: Any) -> None:
    page = browser.new_page()
    shown = page.evaluate("""(src) => {
        const on = {}, shown = [];
        const scope = { addEventListener: (k, f) => { on[k] = f; }, skipWaiting() {}, clients: { claim() {}, matchAll: async () => [], openWindow: async () => null },
          registration: { showNotification: (title, opts) => { shown.push([title, opts]); return Promise.resolve(); } } };
        new Function('self', 'addEventListener', 'skipWaiting', 'clients', 'registration', src)(scope, scope.addEventListener, scope.skipWaiting, scope.clients, scope.registration);
        const secret = { title: 'Harbour Lane Dental owes RM 41,200', body: 'Invoice INV-1086 to Kedai Kopi', tag: 'acme' };
        on.push({ data: { json: () => secret, text: () => JSON.stringify(secret) }, waitUntil: (p) => p });
        on.push({ data: null, waitUntil: (p) => p });
        return shown;
    }""", (UI / "sw.js").read_text(encoding="utf-8"))
    page.close()
    assert len(shown) == 2
    for title, opts in shown:
        assert title == "Netie needs you"
        assert "body" not in opts or not opts["body"]
        dumped = json.dumps(opts)
        for word in ("Harbour", "41,200", "INV-1086", "Kedai", "acme"):
            assert word not in dumped and word not in title


def test_phone_messages_are_offered_only_when_the_server_has_them(opened: Any) -> None:
    page = opened(jobs=[])
    page.click("#brand")
    page.wait_for_selector(".menu")
    assert "Phone messages" not in page.inner_text(".menu")
