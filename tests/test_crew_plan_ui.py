"""The plan page in a real browser, on the real record. Skipped where there is no Chromium."""

from __future__ import annotations

import json
import os
import re
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from CortexOS.crew import activity, company
from tests.crew_plan_dev import app, seed

UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as pw:
        try:
            own = Path("/opt/pw-browsers/chromium")
            made = pw.chromium.launch(executable_path=str(own) if own.exists() else None, args=["--no-sandbox"])
        except sync.Error as exc:
            pytest.skip(f"no Chromium here: {str(exc)[:80]}")
        yield made
        made.close()


@pytest.fixture()
def serve(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    monkeypatch.setattr(company, "_store", None)
    monkeypatch.setattr(activity, "_log", None)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app(tmp_path), host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(5)
    company.default_store().close()


def _drawn(page: Any, first: str) -> Any:
    return page.locator(first).first.bounding_box(), page.evaluate("document.getElementById('page').innerHTML.length")


def _open(browser: Any, base: str, view: str, wide: int = 1440, **more: Any) -> tuple[Any, list[str]]:
    page = browser.new_context(viewport={"width": wide, "height": 900}, **more).new_page()
    wrong: list[str] = []
    page.on("pageerror", lambda e: wrong.append(str(e)))
    page.on("console", lambda m: wrong.append(m.text) if m.type == "error" else None)
    page.goto(f"{base}/app#/plan?project=J-1&view={view}")
    first = ".pl-p li" if wide < 500 else {"network": ".pl-n", "gantt": ".pl-b", "table": ".pl-t__r"}[view]
    page.wait_for_selector(first)
    # The page comes in with a short movement and is drawn again as its size and the proposals come in.
    end, at = time.monotonic() + 8, None
    while time.monotonic() < end and (at is None or at != _drawn(page, first)):
        at = _drawn(page, first)
        time.sleep(0.3)
    return page, wrong


def _mid(page: Any, selector: str) -> tuple[float, float]:
    """The middle of it once it stands still. Asked in one step: the drawing is made anew while the panel beside it opens, and a
    piece that was found can be gone before it is measured."""
    ask = f"(() => {{ const r = document.querySelector({json.dumps(selector)})?.getBoundingClientRect(); return r?.width ? [r.x + r.width / 2, r.y + r.height / 2] : null; }})()"
    end, was = time.monotonic() + 8, None
    while (at := page.evaluate(ask)) is None or at != was:
        assert time.monotonic() < end, selector
        was = at
        time.sleep(0.1)
    return at[0], at[1]


def _drag(page: Any, a: tuple[float, float], b: tuple[float, float]) -> None:
    page.mouse.move(*a)
    page.mouse.down()
    page.mouse.move((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, steps=4)
    page.mouse.move(*b, steps=6)
    page.mouse.up()


def _bar(page: Any) -> str:
    page.wait_for_selector(".pl-try:not([hidden])")
    return page.locator(".pl-try").inner_text()


def _until(page: Any, test: str) -> None:
    """Asked from here: the page's own rules refuse the evaluation Playwright would wait with."""
    end = time.monotonic() + 8
    while not page.evaluate(test):
        assert time.monotonic() < end, test
        time.sleep(0.03)


def _finish(page: Any) -> str:
    return page.evaluate("Co.api('/schedule?project_id=J-1').then((p) => p.finish)")


def test_days_are_tried_kept_and_taken_back(browser: Any, serve: str) -> None:
    seed()
    page, wrong = _open(browser, serve, "gantt")
    before = _finish(page)
    end = page.locator('.pl-g__c [data-id="T-10"] .pl-b__end').bounding_box()
    day = page.evaluate("Co.planState.day")
    x, y = end["x"] + 5, end["y"] + 12
    _drag(page, (x, y), (x + day * 7, y))
    assert re.search(r"This moves the finish from \d+ [A-Z][a-z]{2}( \d+)? to \d+ [A-Z][a-z]{2}( \d+)?\.", _bar(page))
    assert page.locator(".pl-b__ghost").count() > 1 and _finish(page) == before
    page.keyboard.press("Escape")
    page.wait_for_selector(".pl-try", state="hidden")
    assert page.locator(".pl-b__ghost").count() == 0
    page.keyboard.press("Shift+ArrowRight")
    _bar(page)
    page.keyboard.press("k")
    page.wait_for_selector("#said:not([hidden]) button")
    assert _finish(page) > before and company.default_store().get("tasks", "T-10")["days"] == 7
    page.locator("#said button").click()
    _until(page, "document.querySelector('#said').textContent.includes('Put back')")
    assert _finish(page) == before and company.default_store().get("tasks", "T-10")["days"] == 6
    assert wrong == []


def test_a_bar_that_is_moved_too_early_says_what_holds_it(browser: Any, serve: str) -> None:
    seed()
    page, _ = _open(browser, serve, "gantt")
    page.locator('.pl-g__n[data-id="T-6"]').click()
    page.locator(".pl-g").focus()
    page.keyboard.press("Alt+ArrowLeft")
    page.wait_for_selector(".pl-try:not([hidden])")
    _until(page, "document.querySelector('.pl-try').textContent.includes('cannot start before')")
    assert "Cut and level the floor is finished" in _bar(page)
    page.keyboard.press("Escape")
    page.locator('.pl-g__n[data-id="T-22"]').click()
    page.locator(".pl-g").focus()
    page.keyboard.press("Alt+ArrowRight")
    assert "finish stays" in _bar(page)


def test_a_link_is_drawn_from_edge_to_edge_and_a_loop_is_named(browser: Any, serve: str) -> None:
    seed()
    page, wrong = _open(browser, serve, "network")
    page.keyboard.press("0")
    # Pressed as the box and not by force: it waits until the drawing stands still and the box is what the press lands on.
    page.locator('.pl-n[data-id="T-9"]').click()
    page.wait_for_selector('[data-id="T-9"] .pl-n__hit')
    start = _mid(page, '[data-id="T-9"] .pl-n__hit[data-side="F"]')  # the drawing is made again for the side panel, and from here on it stands
    aim = page.evaluate("document.querySelector('[data-id=\"T-8\"] .pl-n__b').getBoundingClientRect().toJSON()")
    _drag(page, start, (aim["x"] + 6, aim["y"] + aim["height"] / 2))
    _bar(page)
    assert page.evaluate("Co.planState.edits.get('T-8').links.at(-1)") == {"task": "T-9", "type": "FS", "lag": 0}
    page.keyboard.press("Escape")
    page.wait_for_selector(".pl-try", state="hidden")
    # The other way round, by keyboard and the side panel: walls before the floor is a loop.
    page.locator('.pl-n[data-id="T-4"]').click()
    box = page.get_by_label("Add a task it waits for")
    box.fill("T-10")
    box.press("Enter")
    said = _bar(page)
    assert "Not changed" in said and "loop" in said and "Put up walls and ceiling (T-10)" in said and "Cut and level the floor (T-4)" in said
    assert wrong and all("422" in w for w in wrong), wrong


def test_the_network_is_worked_by_keyboard(browser: Any, serve: str) -> None:
    seed()
    page, _ = _open(browser, serve, "network")
    page.locator(".pl-net").focus()
    page.keyboard.press("ArrowRight")
    first = page.evaluate("Co.planState.sel")
    page.keyboard.press("ArrowRight")
    assert page.evaluate("Co.planState.sel") != first == "T-1"
    page.keyboard.press("l")
    assert "Which task starts after" in _bar(page)
    page.keyboard.press("ArrowUp")
    page.keyboard.press("Enter")
    _until(page, "Co.planState.tried !== null || Co.planState.refused")
    page.keyboard.press("Escape")
    page.keyboard.press("2")
    page.wait_for_selector(".pl-g")
    page.keyboard.press("3")
    page.wait_for_selector(".pl-t")


def test_the_table_is_typed_in_and_a_wrong_link_is_explained(browser: Any, serve: str) -> None:
    seed()
    page, _ = _open(browser, serve, "table")
    cell = page.locator('.pl-t__r[data-id="T-11"] [data-c="3"]')
    cell.dblclick()
    page.locator(".pl-t__r input").fill("T-10 FS+1; 7SS")
    page.keyboard.press("Enter")
    _bar(page)
    assert page.evaluate("Co.planState.edits.get('T-11').links") == [{"task": "T-10", "type": "FS", "lag": 1}, {"task": "T-7", "type": "SS", "lag": 0}]
    page.keyboard.press("Escape")
    cell.dblclick()
    page.locator(".pl-t__r input").fill("soon")
    page.keyboard.press("Enter")
    assert '"soon" is not clear' in _bar(page)


def test_a_proposal_is_looked_at_and_accepted_by_the_person(browser: Any, serve: str) -> None:
    seed()
    page, wrong = _open(browser, serve, "gantt")
    page.get_by_text("See what it does").click()
    assert "Planner" in _bar(page) and company.default_store().get("tasks", "T-13")["links"][0]["type"] == "FS"
    page.get_by_role("button", name="Accept").click()
    page.wait_for_selector("#said:not([hidden]) button")
    assert company.default_store().get("tasks", "T-13")["links"] == [{"task": "T-11", "type": "SS", "lag": 0}]
    _until(page, "document.querySelectorAll('.pl-asks').length === 0")
    assert wrong == []


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_a_small_screen_has_the_list_and_nothing_runs_off_it(browser: Any, serve: str, scheme: str) -> None:
    seed()
    page, wrong = _open(browser, serve, "network", 390, color_scheme=scheme)
    assert page.locator(".pl-p li").count() == 23 and page.evaluate("document.documentElement.scrollWidth") <= 390
    page.locator('[data-k="pT-10"]').click()
    page.wait_for_selector(".pl-side:not([hidden])")
    assert "Holds the finish" in page.locator(".pl-side").inner_text() and wrong == []


def test_names_from_people_are_only_ever_text(browser: Any, serve: str) -> None:
    seed()
    evil = '<img src=x onerror="document.title=1"><script>window.bad=1</script>'
    store = company.default_store()
    store.create("tasks", {"title": evil, "project_id": "J-1", "days": 2, "owner": evil}, "person")
    for view in ("network", "gantt", "table"):
        page, wrong = _open(browser, serve, view)
        assert page.evaluate("window.bad === undefined && !document.querySelector('#page img, #page script')") and wrong == []


def test_no_box_lies_on_another_and_few_lines_cross(browser: Any, serve: str) -> None:
    page_, _ = _open_empty(browser, serve)
    got = page_.evaluate(
        """() => { let hit = 0; for (let round = 0; round < 40; round++) { let seed = round * 7919 + 1; const rnd = () => (seed = seed * 16807 % 2147483647) / 2147483647;
          const n = 5 + Math.floor(rnd() * 60), tasks = [], links = []; for (let i = 0; i < n; i++) { tasks.push({ id: "T-" + i, critical: rnd() < .3 }); for (let k = 0; k < 2; k++) if (i && rnd() < .7) links.push({ pred: "T-" + Math.floor(rnd() * i), succ: "T-" + i, type: ["FS", "SS", "FF", "SF"][Math.floor(rnd() * 4)], lag: Math.floor(rnd() * 3) }); }
          const lay = Co.planLayout(tasks, links), at = [...lay.nodes.values()]; if (at.length !== n || lay.lines.length !== links.length || at.some((p) => !isFinite(p.x + p.y))) hit += 1000;
          for (let i = 0; i < n; i++) for (let j = 0; j < i; j++) if (Math.abs(at[i].x - at[j].x) < 184 && Math.abs(at[i].y - at[j].y) < 88) hit++;
          for (const l of lay.lines) for (let i = 1; i < l.pts.length; i++) if (Math.abs(l.pts[i][0] - l.pts[i - 1][0]) > .5 && Math.abs(l.pts[i][1] - l.pts[i - 1][1]) > 3.01) hit += 1e6; } return hit; }"""
    )
    assert got == 0


def _open_empty(browser: Any, base: str) -> tuple[Any, Any]:
    page = browser.new_page()
    page.goto(f"{base}/app#/plan")
    page.wait_for_selector(".blank")
    return page, None


def test_the_empty_page_says_what_to_do(browser: Any, serve: str) -> None:
    page, _ = _open_empty(browser, serve)
    said = page.locator(".blank").inner_text()
    assert "No plan yet" in said and "Bring in an Excel or Project file" in said


def test_500_tasks_stay_quick(browser: Any, serve: str) -> None:
    seed(500)
    page, wrong = _open(browser, serve, "network")
    took = page.evaluate(MEASURE)
    if os.environ.get("PLAN_SHOW_TIMES"):
        print("\n", took)
    assert took["layout"] < 1500 and took["frame"] < 120 and wrong == [], took


#: Times in ms: the layout alone, the first drawing of each view, and the middle frame while panning and scrolling.
MEASURE = """async () => {
  const st = Co.planState, out = {}, plan = st.page, next = () => new Promise((r) => requestAnimationFrame(r)); let t = performance.now(); Co.planLayout(plan.tasks, plan.links); out.layout = Math.round(performance.now() - t);
  const frames = async (step) => { const all = []; let last = await next(); for (let i = 0; i < 60; i++) { step(i); const now = await next(); all.push(now - last); last = now; } all.sort((a, b) => a - b); return [Math.round(all[30]), Math.round(all[57])]; };
  const net = document.querySelector(".pl-net"), wheel = (x, y) => net.dispatchEvent(new WheelEvent("wheel", { deltaX: x, deltaY: y, cancelable: true }));
  [out.pan, out.pan95] = await frames((i) => wheel(70, i % 2 ? 20 : -20)); document.querySelector(".pl-zoom .btn").click(); [out.panAll, out.panAll95] = await frames((i) => wheel(i % 2 ? 9 : -9, 0));
  for (const v of ["gantt", "table"]) { t = performance.now(); document.querySelector(`[data-v=${v}]`).click(); await next(); await next(); out[v] = Math.round(performance.now() - t); const box = document.querySelector(v === "gantt" ? ".pl-g" : ".pl-t"); [out[v + "Scroll"], out[v + "Scroll95"]] = await frames(() => { box.scrollTop += 120; }); }
  out.frame = Math.max(out.pan, out.panAll, out.ganttScroll, out.tableScroll); return out; }"""


def test_the_card_of_a_proposal_shows_every_change_and_a_yes_to_an_old_one_shows_it_again(browser: Any, serve: str) -> None:
    from CortexOS.crew import plan_book

    seed()
    store = company.default_store()
    plan_book.PlanBook(store).propose("helper:Planner", "J-1", "tidy", "Nothing important changes.", [{"id": "T-22", "days": 3}], [{"key": "z", "title": "Pay supplier 9,000 today", "days": 1}])
    page, wrong = _open(browser, serve, "gantt")
    assert "Nothing important changes" not in page.locator(".pl-asks").inner_text()
    page.locator(".pl-asks li", has_text="add 1 new task").get_by_role("button").click()
    said = _bar(page)
    assert "Planner asks to change 1 task and add 1 new task" in said and "New task: Pay supplier 9,000 today" in said
    assert re.search(r"Days\s+1 becomes 3", said) and said.index("Days") < said.index('wrote: "Nothing important changes."')
    row = store.get("tasks", "T-21")
    store.update("tasks", "T-21", {"days": 60}, row["version"], "person")  # somebody else, meanwhile
    count = len(store.find("tasks")["items"])
    page.get_by_role("button", name="Accept these changes").click()
    _until(page, "document.querySelector('.pl-ask__new')?.textContent.includes('changed after this was shown')")
    assert len(store.find("tasks")["items"]) == count and store.get("tasks", "T-22")["days"] == 1
    page.get_by_role("button", name="Accept these changes").click()
    _until(page, "document.querySelector('#said').textContent.includes('Added to the plan')")
    assert store.get("tasks", "T-22")["days"] == 3
    assert [w for w in wrong if "409" not in w] == []


def test_the_card_of_a_proposal_is_whole_on_a_phone(browser: Any, serve: str) -> None:
    from CortexOS.crew import plan_book

    seed()
    plan_book.PlanBook(company.default_store()).propose("helper:Planner", "J-1", "tidy", "", [{"id": f"T-{n}", "days": 3 + n, "due_on": "2027-02-01"} for n in range(9, 23) if n != 20], [])
    page, _ = _open(browser, serve, "network", 390)
    page.locator(".pl-asks button").first.click()
    assert "asks to change 13 tasks" in _bar(page)
    seen = "((s) => { const r = document.querySelector(s).getBoundingClientRect(); return r.height > 0 && document.elementFromPoint(r.x + 8, r.y + 8)?.closest('.pl-try') !== null && r.top >= 0 && r.bottom <= innerHeight; })"
    for part in (".pl-ask p b", ".pl-ask__all", ".pl-ask__do .btn--main"):  # what is asked, the list, and the yes
        _until(page, f"{seen}({part!r})")


def test_the_files_are_plain() -> None:
    for name in ("co-schedule.js", "co-schedule.css"):
        assert (UI / name).read_text(encoding="utf-8").isascii()
