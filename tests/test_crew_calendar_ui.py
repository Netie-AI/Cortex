"""The calendar in a real browser: by hand, by keyboard, on a phone, with nothing and with thousands of events.

Skipped where there is no Chromium. The clock of the store stands at Wednesday 6 January 2027, 11:20 in Kuala Lumpur.
"""

from __future__ import annotations

import re
import socket
import threading
import time
from collections.abc import Iterator
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from CortexOS.crew import (
    activity,
    calendar_store,
    company,
    docs_routes,
    docs_store,
    find_index,
    outputs,
)
from CortexOS.crew.netie_brain import Person
from tests.crew_calendar_dev import PEOPLE, app, seed

ME = Person("person", "person")
AT = int(datetime(2027, 1, 6, 3, 20, tzinfo=timezone.utc).timestamp())
SIZES = [(390, 844), (820, 1180), (1366, 768), (1920, 1080)]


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
def serve(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> Iterator[Any]:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    for module, name in ((company, "_store"), (activity, "_log"), (docs_store, "_CURRENT"), (find_index, "_CURRENT"), (outputs, "_CURRENT"), (calendar_store, "_CURRENT"), (docs_routes, "_KIT")):
        monkeypatch.setattr(module, name, None)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    made = app(tmp_path, people=getattr(request, "param", False))
    calendar_store.current().clock = lambda: float(AT)
    server = uvicorn.Server(uvicorn.Config(made, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    made.state.base = f"http://127.0.0.1:{port}"
    yield made
    server.should_exit = True
    thread.join(5)
    find_index.current().close()
    company.default_store().close()


class Page:
    """One person's browser with the calendar open."""

    def __init__(self, browser: Any, base: str, to: str = "calendar?view=week", *, who: str = "", size: tuple[int, int] = (1366, 900), wait: str = ".cl-main > *", **more: Any) -> None:
        self.base = base
        self.context = browser.new_context(viewport={"width": size[0], "height": size[1]}, timezone_id="Asia/Kuala_Lumpur", reduced_motion="reduce", **more)
        if who:
            self.context.add_cookies([{"name": "who", "value": who, "url": base}])
        self.page = self.context.new_page()
        self.wrong: list[str] = []
        self.page.on("pageerror", lambda e: self.wrong.append(str(e)))
        self.keys = self.page.keyboard
        self.page.goto(f"{base}/app#/{to}")
        self.page.wait_for_selector(wait)
        self.page.wait_for_timeout(350)

    def ask(self, js: str) -> Any:
        return self.page.evaluate(js)

    def until(self, what: Any, want: Any = True, seconds: float = 8) -> None:
        end = time.monotonic() + seconds
        while (got := what()) != want:
            assert time.monotonic() < end, (got, want, self.wrong)
            time.sleep(0.05)

    def slip(self, text: str, n: int = 0) -> Any:
        return self.page.locator(".cl-main .cl-ev", has_text=text).nth(n)

    def spot(self, day: str, at: str) -> tuple[float, float]:
        """Where one time of one day is on the screen, brought into view first."""
        n = (date.fromisoformat(day) - date(1970, 1, 1)).days
        minutes = int(at[:2]) * 60 + int(at[3:])
        x, y = self.ask(f"""(() => {{ const c = document.querySelector('.cl-col[data-day="{n}"]'), s = document.querySelector('.cl-scroll'), top = {minutes} / 60 * 48;
            if (top < s.scrollTop + 40 || top > s.scrollTop + s.clientHeight - 160) s.scrollTop = Math.max(0, top - 200); const r = c.getBoundingClientRect(); return [r.left + 14, r.top + top + 1]; }})()""")
        return x, y

    def drag(self, start: tuple[float, float], end: tuple[float, float], *, drop: bool = True) -> None:
        mouse = self.page.mouse
        mouse.move(*start)
        mouse.down()
        mouse.move((start[0] + end[0]) / 2, (start[1] + end[1]) / 2, steps=4)
        mouse.move(*end, steps=4)
        if drop:
            mouse.up()

    def close(self) -> None:
        assert not self.wrong, self.wrong
        self.context.close()


def kept(title: str, me: str = "person", first: str = "2026-12-01", last: str = "2027-03-31") -> list[str]:
    """What the server has under this name: start and end."""
    got = calendar_store.current().between(date.fromisoformat(first), date.fromisoformat(last), calendar_store.HOME, me)["items"]
    return [f"{i['start']} {i['end']}" for i in got if i["title"] == title]


def add(title: str, start: str, end: str, **more: Any) -> str:
    return calendar_store.current().new({"title": title, "start": start, "end": end, **more}, ME)["id"]


def test_draw_move_stretch_and_undo_by_hand(browser: Any, serve: Any) -> None:
    seed()
    p = Page(browser, serve.state.base)
    p.drag(p.spot("2027-01-08", "14:00"), p.spot("2027-01-08", "15:30"))
    p.page.wait_for_selector(".cl-card .cl-name")
    p.keys.type("Fetch the panels")
    p.keys.press("Enter")
    p.until(lambda: kept("Fetch the panels"), ["2027-01-08T14:00 2027-01-08T15:30"])
    p.page.wait_for_selector(".cl-ev:has-text('Fetch the panels')")
    # to another day and time, held by its middle
    x, y = p.spot("2027-01-08", "14:30")
    p.drag((x + 10, y), (p.spot("2027-01-06", "14:30")[0] + 10, y - 96))
    p.until(lambda: kept("Fetch the panels"), ["2027-01-06T12:00 2027-01-06T13:30"])
    # longer, by its lower edge
    p.page.wait_for_timeout(300)
    x, y = p.spot("2027-01-06", "13:30")
    p.drag((x + 10, y - 6), (x + 10, y + 42))
    p.until(lambda: kept("Fetch the panels"), ["2027-01-06T12:00 2027-01-06T14:30"])
    # let go of it with Escape: nothing happened
    p.page.wait_for_timeout(300)
    x, y = p.spot("2027-01-06", "13:00")
    p.drag((x + 10, y), (x + 200, y + 90), drop=False)
    assert p.page.locator(".cl-ev.is-ghost").count() == 1
    p.keys.press("Escape")
    p.page.mouse.up()
    assert p.page.locator(".cl-ev.is-ghost").count() == 0 and kept("Fetch the panels") == ["2027-01-06T12:00 2027-01-06T14:30"]
    # undo, step by step, to before it was there, and again
    p.page.locator("body").press("Control+z")
    p.until(lambda: kept("Fetch the panels"), ["2027-01-06T12:00 2027-01-06T13:30"])
    p.page.wait_for_timeout(250)
    p.keys.press("Control+z")
    p.until(lambda: kept("Fetch the panels"), ["2027-01-08T14:00 2027-01-08T15:30"])
    p.page.wait_for_timeout(250)
    p.keys.press("Control+z")
    p.until(lambda: kept("Fetch the panels"), [])
    p.page.wait_for_timeout(250)
    p.keys.press("Control+Shift+z")
    p.until(lambda: kept("Fetch the panels"), ["2027-01-08T14:00 2027-01-08T15:30"])
    p.close()


def test_a_second_change_is_made_on_the_first_also_on_a_slow_line(browser: Any, serve: Any) -> None:
    """Moved, and made longer before the answer came: the second was refused as a change by somebody else, and the slip went back. And
    Ctrl Z right after a press took back the change before it."""
    add("Racks", "2027-01-06T10:00", "2027-01-06T11:00")
    p = Page(browser, serve.state.base)
    p.page.evaluate("() => { const f = window.fetch; window.fetch = async (u, o) => { if (String(u).includes('/crew/calendar')) await new Promise((r) => setTimeout(r, 400)); return f(u, o); }; }")
    x, y = p.spot("2027-01-06", "10:30")
    p.drag((x + 10, y), (x + 10, p.spot("2027-01-06", "12:30")[1]))
    x, y = p.spot("2027-01-06", "13:00")
    p.drag((x + 10, y - 6), (x + 10, y + 30))
    at = "[...document.querySelectorAll('.cl-ev')].find((e) => e.textContent.includes('Racks')).getAttribute('aria-label')"
    assert "12:00 to 13:45" in p.ask(at)
    p.until(lambda: kept("Racks"), ["2027-01-06T12:00 2027-01-06T13:00"])
    seen, end = set(), time.monotonic() + 3
    while time.monotonic() < end:
        seen.add(p.ask(at))
        p.page.wait_for_timeout(40)
    assert kept("Racks") == ["2027-01-06T12:00 2027-01-06T13:45"]
    assert all("12:00 to 13:45" in one for one in seen), seen  # it stood where she put it all the time
    p.page.locator("body").press("Control+z")
    p.page.locator("body").press("Control+z")
    p.until(lambda: kept("Racks"), ["2027-01-06T10:00 2027-01-06T11:00"])
    p.until(lambda: "10:00 to 11:00" in p.ask(at))
    p.page.wait_for_timeout(900)
    p.slip("Racks").focus()
    p.keys.press("Shift+ArrowDown")
    p.keys.press("Control+z")
    p.page.wait_for_timeout(1500)
    assert kept("Racks") == ["2027-01-06T10:00 2027-01-06T11:00"] and "Somebody" not in p.page.locator("#said").inner_text()
    p.close()


def test_the_same_with_the_keyboard_alone(browser: Any, serve: Any) -> None:
    add("Floor check", "2027-01-05T10:00", "2027-01-05T11:00")
    add("Racks", "2027-01-07T15:00", "2027-01-07T16:00")
    p = Page(browser, serve.state.base)
    p.slip("Floor check").focus()
    p.keys.press("ArrowDown")
    assert "Racks" in p.ask("document.activeElement.textContent")
    p.keys.press("ArrowUp")
    before = calendar_store.current().state()["seq"]
    for k in ("Shift+ArrowRight", "Shift+ArrowDown", "Shift+ArrowDown", "Alt+ArrowDown"):
        p.keys.press(k)
    assert "Wednesday 6 January, 10:30 to 11:45" in p.ask("document.querySelector('.cl-main ~ .sr, .page--calendar > .sr').textContent")
    p.until(lambda: kept("Floor check"), ["2027-01-06T10:30 2027-01-06T11:45"])
    assert calendar_store.current().state()["seq"] == before + 1  # four presses, one change
    p.until(lambda: "Floor check" in p.ask("document.activeElement.textContent"))
    p.keys.press("Enter")
    p.page.wait_for_selector(".cl-card h2")
    assert "10:30 to 11:45" in p.page.locator(".cl-card").inner_text()
    p.keys.press("Escape")
    p.until(lambda: "Floor check" in p.ask("document.activeElement.textContent"))
    p.keys.press("Delete")
    p.until(lambda: kept("Floor check"), [])
    p.page.wait_for_timeout(250)
    p.keys.press("Control+z")
    p.until(lambda: kept("Floor check"), ["2027-01-06T10:30 2027-01-06T11:45"])
    # views, days and a new one, with no mouse
    p.ask("document.activeElement.blur()")
    for key, view in (("m", "month"), ("l", "list"), ("d", "day"), ("w", "week")):
        p.keys.press(key)
        p.until(lambda: p.ask("document.querySelector('.cl-main').dataset.view"), view)
    p.keys.press("ArrowRight")
    p.until(lambda: p.page.locator(".cl-top h1").inner_text(), "11 to 17 Jan 2027")
    p.keys.press("t")
    p.until(lambda: p.page.locator(".cl-top h1").inner_text(), "4 to 10 Jan 2027")
    p.keys.press("n")
    p.page.wait_for_selector(".cl-form")
    p.keys.type("By keyboard")
    p.keys.press("Enter")
    p.until(lambda: kept("By keyboard"), ["2027-01-06T12:00 2027-01-06T13:00"])
    p.close()


def test_one_of_a_repeating_event_is_moved_after_a_question(browser: Any, serve: Any) -> None:
    add("Stand-up", "2027-01-04T09:00", "2027-01-04T09:45", repeat={"every": "day", "count": 5})
    p = Page(browser, serve.state.base)
    x, y = p.spot("2027-01-06", "09:15")
    p.drag((x + 10, y), (x + 10, y + 96))
    p.page.wait_for_selector(".menu")
    p.keys.press("Escape")  # changed their mind: it goes back
    p.until(lambda: "09:00 to 09:45" in (p.slip("Stand-up", 2).get_attribute("aria-label") or ""))
    assert len(set(k[10:] for k in kept("Stand-up"))) == 5 and all("T09:00" in k for k in kept("Stand-up"))
    p.page.wait_for_timeout(200)
    x, y = p.spot("2027-01-06", "09:15")
    p.drag((x + 10, y), (x + 10, y + 96))
    p.page.locator(".menu__i", has_text="Only this one").click()
    p.until(lambda: [k[:16] for k in kept("Stand-up")], ["2027-01-04T09:00", "2027-01-05T09:00", "2027-01-06T11:00", "2027-01-07T09:00", "2027-01-08T09:00"])
    p.close()


def test_the_month_moves_days_and_shows_what_did_not_fit(browser: Any, serve: Any) -> None:
    add("Fair", "2027-01-12", "2027-01-13", all_day=True)
    for n in range(12):
        add(f"Job {n}", f"2027-01-20T{8 + n // 2:02d}:{30 * (n % 2):02d}", f"2027-01-20T{8 + n // 2:02d}:{30 * (n % 2) + 20:02d}")
    p = Page(browser, serve.state.base, "calendar?view=month")
    a, cell = p.slip("Fair").bounding_box(), p.page.locator('.cl-cell[data-day="20844"]').bounding_box()  # 26 January
    p.drag((a["x"] + 20, a["y"] + 8), (cell["x"] + 20, cell["y"] + 60))
    p.until(lambda: kept("Fair"), ["2027-01-26 2027-01-27"])
    p.page.wait_for_timeout(300)
    a = p.slip("Fair").bounding_box()
    p.drag((a["x"] + a["width"] - 3, a["y"] + 10), (a["x"] + a["width"] * 1.45, a["y"] + 10))
    p.until(lambda: kept("Fair"), ["2027-01-26 2027-01-28"])
    more = p.page.locator(".cl-more")
    shown = p.page.locator(".cl-ev", has_text="Job ").count()
    assert more.inner_text() == f"{12 - shown} more"
    more.click()
    assert p.page.locator(".menu__i", has_text="Job ").count() == 12
    p.close()


def test_a_file_is_shown_before_it_comes_in(browser: Any, serve: Any, tmp_path: Path) -> None:
    raw = "BEGIN:VCALENDAR\r\n" + "".join(f"BEGIN:VEVENT\r\nUID:f{n}\r\nSUMMARY:<img src=x onerror=boom()> {n}\r\nDTSTART:2027010{n}T010000Z\r\nDTEND:2027010{n}T020000Z\r\nEND:VEVENT\r\n" for n in range(5, 8)) + "BEGIN:VEVENT\r\nUID:bad\r\nSUMMARY:Broken\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    path = tmp_path / "theirs.ics"
    path.write_text(raw, encoding="utf-8")
    p = Page(browser, serve.state.base)
    assert "Press a time to add the first event" in p.page.locator(".cl-hello").inner_text()
    for turn in (1, 2):
        with p.page.expect_file_chooser() as chosen:
            if turn == 1:
                p.page.locator(".cl-hello .btn", has_text="Bring in").click()
            else:
                p.page.locator("[aria-label='More for the calendar']").click()
                p.page.locator(".menu__i", has_text="Bring in").click()
        chosen.value.set_files(str(path))
        box = p.page.locator("dialog[open]")
        box.wait_for()
        if turn == 1:
            assert "3 are new" in box.inner_text() and "1 cannot come in" in box.inner_text() and not kept("Broken")
            box.locator(".btn--main").click()
            p.until(lambda: p.page.locator(".cl-main .cl-ev").count(), 3)
            assert p.page.locator(".cl-main img").count() == 0
        else:
            assert "Nothing new in this file" in box.inner_text() and "3 are here already" in box.inner_text()
            box.locator(".btn--main").click()
    p.page.wait_for_timeout(300)
    p.keys.press("Control+z")  # the whole file in one step
    p.until(lambda: p.page.locator(".cl-main .cl-ev").count(), 0)
    p.close()


def test_a_page_is_made_opened_and_booked_and_said_yes_to(browser: Any, serve: Any) -> None:
    add("Secret talks", "2027-01-07T09:00", "2027-01-07T12:00", private=True)
    p = Page(browser, serve.state.base, "calendar/pages/new", wait=".cl-pf")
    p.page.fill("#pgtitle", "Site visit")
    p.page.fill("#pgcontact", "+60 3-5555 0100")
    p.until(lambda: "free times" in p.page.locator(".cl-try").inner_text())
    assert "12:00" in p.page.locator(".cl-try section", has_text="Thu 7 Jan").inner_text() and "09:00" not in p.page.locator(".cl-try section", has_text="Thu 7 Jan").inner_text()
    p.page.locator(".cl-pf button[type=submit]").click()
    p.page.locator(".cl-pages .flip").wait_for()
    assert p.page.locator(".cl-link").count() == 0  # it is closed until somebody opens it
    p.page.locator(".cl-pages .flip").click()
    link = p.page.locator(".cl-link input").input_value()
    out = browser.new_context(viewport={"width": 390, "height": 844}, java_script_enabled=False, reduced_motion="reduce")
    v = out.new_page()
    v.goto(link)
    v.locator(".bk-grid a", has_text="7").first.click()
    assert v.locator(".bk-t").first.inner_text() == "12:00 pm" and "Secret" not in v.content()
    v.get_by_role("link", name="2:30 pm", exact=True).click()
    v.fill("#name", "Siti Aminah")
    v.locator("button[type=submit]").click()
    assert "email address or a phone number" in v.locator("#email-e").inner_text() and v.input_value("#name") == "Siti Aminah"
    v.fill("#phone", "+60 12-555 0144")
    v.locator("button[type=submit]").click()
    assert "We have your request" in v.locator("h1").inner_text() and v.evaluate("document.documentElement.scrollWidth <= innerWidth")
    with v.expect_download() as got:
        v.locator("a.btn").click()
    assert "SUMMARY:Site visit" in Path(got.value.path()).read_text(encoding="utf-8")
    p.page.goto(p.base + "/app#/calendar?view=week")
    ask = p.page.locator(".cl-side .cl-ask")
    ask.wait_for()
    assert "Siti Aminah" in ask.inner_text() and "+60 12-555 0144" in ask.inner_text()
    ask.locator(".btn--main").click()
    p.until(lambda: company.default_store().find("accounts")["total"], 1)
    v.reload()
    assert "You are booked" in v.locator("h1").inner_text()
    p.until(lambda: p.page.locator(".cl-ask").count(), 0)
    # and beside the customer, one press from here
    p.page.goto(p.base + "/app#/customers/A-1")
    p.page.locator(".cl-of .cl-row").click()
    p.page.locator(".cl-card h2", has_text="Siti Aminah: Site visit").wait_for()
    out.close()
    p.close()


@pytest.mark.parametrize("serve", [True], indirect=True)
def test_what_is_private_is_busy_on_the_page_of_another(browser: Any, serve: Any) -> None:
    store, ann = calendar_store.current(), Person("p-ann", "Ann Lee", "owner")
    store.new({"title": "Quarrel with the partner", "start": "2027-01-07T10:00", "end": "2027-01-07T12:00", "place": "Quarrel Street", "private": True}, ann)
    for who, sees in (("ann", True), ("ben", False), ("vic", False)):
        for view in ("day&day=2027-01-07", "week", "month", "list"):
            p = Page(browser, serve.state.base, f"calendar?view={view}", who=who)
            slip = p.page.locator(".cl-main :is(.cl-ev, .cl-row)").first
            slip.wait_for()
            assert ("uarrel" in p.page.content()) is sees, (who, view)
            if view == "week":
                slip.click()
                p.page.locator(".cl-card h2").wait_for()
                p.page.wait_for_timeout(250)
                assert ("uarrel" in p.page.content()) is sees and (p.page.locator(".cl-card .btn", has_text="Change").count() == 1) is sees
            assert (p.page.locator("[aria-label='New event']").count() == 1) is (who != "vic")
            p.close()


def _over(p: Page) -> list[Any]:
    """Slips of one day that lie over each other, and anything that sticks out of the window."""
    return p.ask("""(() => { const bad = []; if (document.documentElement.scrollWidth > innerWidth) bad.push('page wider than the window'); const page = document.getElementById('page'); if (page.scrollWidth > page.clientWidth) bad.push('the page scrolls sideways');
      for (const c of document.querySelectorAll('.cl-col, .cl-week, .cl-lane')) { const all = [...c.querySelectorAll(':scope > :is(.cl-ev, .cl-spill, .cl-mark, .cl-more, .cl-marks)')].map((e) => [e, e.getBoundingClientRect()]).filter(([, r]) => r.width);
        for (let i = 0; i < all.length; i++) for (let k = i + 1; k < all.length; k++) { const a = all[i][1], b = all[k][1]; if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 2 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 2) bad.push([all[i][0].textContent, all[k][0].textContent]); } }
      const w = innerWidth; for (const e of document.querySelectorAll('.cl-top *, .cl-strip *, .cl-main *')) { const r = e.getBoundingClientRect(); if (r.width && (r.right > w + 1 || r.left < -1) && getComputedStyle(e).position !== 'absolute' && !e.closest('.sr')) bad.push('out: ' + e.className); }
      for (const b of document.querySelectorAll('.cl-top button, .cl-top a')) { const r = b.getBoundingClientRect(); if (r.width && b.scrollWidth > b.clientWidth + 1 && !b.closest('.sr')) bad.push('cut: ' + b.textContent); } return bad.slice(0, 8); })()""")


@pytest.mark.parametrize("many", [0, 5, 5000])
def test_nothing_lies_over_anything_at_any_size(browser: Any, serve: Any, many: int) -> None:
    if many:
        seed(many if many > 5 else 0)
    for size in SIZES:
        for dark in (False, True) if many == 5000 else (False,):
            p = Page(browser, serve.state.base, size=size, color_scheme="dark" if dark else "light", has_touch=size[0] < 500)
            for view in ("day", "week", "month", "list"):
                p.page.locator(f".cl-views [data-v={view}]").click()
                p.until(lambda p=p: p.ask("document.querySelector('.cl-main').dataset.view"), view)
                p.page.wait_for_timeout(120)
                assert _over(p) == [], (size, dark, view)
            for to in ("calendar/pages", "calendar/pages/new"):
                p.page.goto(f"{p.base}/app#/{to}")
                p.page.locator(".cl-top h1", has_text=re.compile("booking page", re.I)).wait_for()
                p.page.wait_for_timeout(300)
                wide = p.ask("[document.documentElement.scrollWidth - innerWidth, document.getElementById('page').scrollWidth - document.getElementById('page').clientWidth]")
                assert max(wide) <= 0, (size, to, wide)
            p.close()


def test_five_thousand_events_stay_quick(browser: Any, serve: Any) -> None:
    seed(5000)
    p = Page(browser, serve.state.base)
    for view in ("month", "week", "list", "day"):
        took = p.ask(f"""(async () => {{ const t = performance.now(); document.querySelector('.cl-views [data-v={view}]').click(); while (document.querySelector('.cl-main').dataset.view !== '{view}') await new Promise(requestAnimationFrame); return performance.now() - t; }})()""")
        assert took < 2500, (view, took)
    p.page.locator(".cl-views [data-v=month]").click()
    p.page.wait_for_timeout(500)
    took = p.ask("(async () => { const h = document.querySelector('.cl-top h1'), was = h.textContent, t = performance.now(); document.querySelector('[aria-label=After]').click(); while (h.textContent === was) await new Promise(requestAnimationFrame); return performance.now() - t; })()")
    assert took < 1500, took
    assert p.ask("document.querySelectorAll('.cl-main *').length") < 3000
    p.close()


def test_on_a_phone_a_finger_scrolls_and_a_long_press_moves(browser: Any, serve: Any) -> None:
    add("Deliver", "2027-01-06T12:00", "2027-01-06T13:00")
    p = Page(browser, serve.state.base, "calendar?view=day", size=(390, 844), has_touch=True, is_mobile=True)
    cdp = p.context.new_cdp_session(p.page)
    x, y = p.spot("2027-01-06", "12:20")

    def touch(kind: str, x: float = 0, y: float = 0) -> None:
        cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [] if kind == "touchEnd" else [{"x": x, "y": y}]})

    was = p.ask("document.querySelector('.cl-scroll').scrollTop")
    touch("touchStart", x + 60, y)
    for n in range(1, 8):
        touch("touchMove", x + 60, y - 18 * n)
    touch("touchEnd")
    p.page.wait_for_timeout(300)
    assert p.ask("document.querySelector('.cl-scroll').scrollTop") > was + 40 and kept("Deliver") == ["2027-01-06T12:00 2027-01-06T13:00"]
    x, y = p.spot("2027-01-06", "12:20")
    touch("touchStart", x + 60, y)
    p.page.wait_for_timeout(450)
    for n in range(1, 7):
        touch("touchMove", x + 60, y + 16 * n)
    touch("touchEnd")
    p.until(lambda: kept("Deliver"), ["2027-01-06T14:00 2027-01-06T15:00"])
    p.close()


def test_somebody_elses_change_and_a_new_booking_come_in_by_themselves(browser: Any, serve: Any) -> None:
    p = Page(browser, serve.state.base)
    add("From next door", "2027-01-08T10:00", "2027-01-08T11:00")
    p.until(lambda: p.slip("From next door").count(), 1, seconds=20)
    p.close()


@pytest.mark.parametrize("serve", [True], indirect=True)
def test_a_name_made_of_markup_stays_text(browser: Any, serve: Any) -> None:
    evil = "<img src=x onerror=boom()>"
    calendar_store.current().new({"title": evil, "start": "2027-01-06T10:00", "end": "2027-01-06T12:00", "place": evil, "note": evil, "who": [{"name": evil}]}, Person("p-ann", "Ann Lee", "owner"))
    p = Page(browser, serve.state.base, who="ben")
    for view in ("month", "list", "day", "week"):
        p.page.locator(f".cl-views [data-v={view}]").click()
        p.page.wait_for_timeout(200)
        assert p.page.locator(".cl-main img").count() == 0
    p.slip(evil).click()
    p.page.locator(".cl-card .btn", has_text="Change").click()
    p.page.locator(".cl-form").wait_for()
    assert p.page.locator(".cl-card img, .cl-form img").count() == 0 and p.page.locator(".cl-f__title").input_value() == evil
    assert len(PEOPLE) == p.page.locator(".cl-f__who .cl-chip").count() - 1
    p.close()


@pytest.mark.parametrize("name", ["Alpha Foods", "Northgate"])
def test_enter_takes_the_customer_that_was_typed(browser: Any, serve: Any, name: str) -> None:
    """Typed, and Enter at once: it took the first line of the list of the letters before, which is another customer."""
    for one in ("Alpha Foods", "Northgate"):
        company.default_store().create("accounts", {"name": one}, "person")
    p = Page(browser, serve.state.base)
    p.page.evaluate("() => { const f = window.fetch; window.fetch = async (u, o) => { if (String(u).includes('/calendar/about')) await new Promise((r) => setTimeout(r, 300)); return f(u, o); }; }")
    p.page.locator("[aria-label='New event']").click()
    form = p.page.locator(".cl-form")
    form.locator(".cl-f__title").fill("Visit")
    form.locator("[role=combobox]").focus()
    form.locator(".cl-pick li", has_text="Alpha Foods").wait_for()
    p.page.keyboard.type(name[:5].lower())
    p.page.keyboard.press("Enter")
    form.locator("[aria-label^='Take out ']").wait_for()
    assert form.locator("[aria-label^='Take out ']").get_attribute("aria-label") == f"Take out {name}"
    p.close()


def test_a_late_list_keeps_the_customer_somebody_went_to(browser: Any, serve: Any) -> None:
    """The arrow was on the third name, the answer for the last letter came, and the first name was chosen again."""
    for one in ("Alpha North", "Beta Tools", "Gamma Thai", "Northgate"):
        company.default_store().create("accounts", {"name": one}, "person")
    p = Page(browser, serve.state.base)
    p.page.locator("[aria-label='New event']").click()
    form = p.page.locator(".cl-form")
    form.locator(".cl-f__title").fill("Visit")
    form.locator("[role=combobox]").focus()
    p.page.keyboard.type("t")
    form.locator(".cl-pick li", has_text="Gamma Thai").wait_for()
    p.page.wait_for_timeout(400)
    p.page.evaluate("() => { const f = window.fetch; window.fetch = async (u, o) => { if (String(u).includes('/calendar/about')) await new Promise((r) => setTimeout(r, 400)); return f(u, o); }; }")
    there = p.page.locator(".cl-pick li").all_inner_texts()
    p.page.keyboard.type("h")
    for _ in range(next(i for i, x in enumerate(there) if "Gamma Thai" in x)):
        p.page.keyboard.press("ArrowDown")
    form.locator(".cl-pick li", has_text="Beta Tools").wait_for(state="detached")
    assert "Gamma Thai" in form.locator(".cl-pick [aria-selected=true]").inner_text()
    p.page.keyboard.press("Enter")
    form.locator("[aria-label='Take out Gamma Thai']").wait_for()
    p.close()


def test_enter_is_for_the_letters_that_stood_there(browser: Any, serve: Any) -> None:
    """Pressed before the list came, and then typed on: the first line of the next list went in by itself, while the person still typed."""
    company.default_store().create("accounts", {"name": "Northgate"}, "person")
    p = Page(browser, serve.state.base)
    p.page.evaluate("() => { const f = window.fetch; window.fetch = async (u, o) => { if (String(u).includes('/calendar/about')) await new Promise((r) => setTimeout(r, 300)); return f(u, o); }; }")
    p.page.locator("[aria-label='New event']").click()
    form = p.page.locator(".cl-form")
    box = form.locator("[role=combobox]")
    box.focus()
    form.locator(".cl-pick li", has_text="Northgate").wait_for()
    p.page.keyboard.type("nor")
    p.page.keyboard.press("Enter")
    p.page.keyboard.type("th")
    p.page.wait_for_timeout(900)
    assert box.input_value() == "north" and not form.locator("[aria-label^='Take out ']").count()
    p.page.keyboard.press("Enter")
    form.locator("[aria-label='Take out Northgate']").wait_for()
    p.close()


def test_the_form_keeps_what_was_chosen(browser: Any, serve: Any) -> None:
    rid = company.default_store().create("accounts", {"name": "Northgate"}, "person")["id"]
    p = Page(browser, serve.state.base)
    p.page.locator("[aria-label='New event']").click()
    form = p.page.locator(".cl-form")
    form.locator(".cl-f__title").fill("Fortnightly visit")
    form.locator("[aria-label='Day']").fill("2027-01-08")
    form.locator("[aria-label='From']").fill("15:00")
    form.locator("[aria-label='Does it repeat']").select_option("week")
    form.locator("[aria-label^='How many weeks']").fill("2")
    form.locator("[aria-label^='How many weeks']").press("Tab")
    form.locator("[aria-label='Monday']").click()
    form.locator("[aria-label='When does it end']").select_option("count")
    assert "Every 2 weeks on Monday and Friday, 10 times" in form.inner_text()
    form.locator("[role=combobox]").fill("north")
    form.locator(".cl-pick li", has_text="Northgate").click()
    form.locator("[aria-label='Where']").fill("Lot 12")
    form.locator("button[type=submit]").click()
    p.until(lambda: len(kept("Fortnightly visit")), 10 if date(2027, 3, 31) > date(2027, 1, 8) + timedelta(weeks=9) else 9)
    assert kept("Fortnightly visit")[:3] == ["2027-01-08T15:00 2027-01-08T16:00", "2027-01-18T15:00 2027-01-18T16:00", "2027-01-22T15:00 2027-01-22T16:00"]
    p.page.locator(".cl-ev", has_text="Fortnightly").first.click()
    card = p.page.locator(".cl-card")
    card.locator("a", has_text="Northgate").wait_for()
    assert "Lot 12" in card.inner_text() and re.search(r"Every 2 weeks", card.inner_text()) and calendar_store.current().about(f"accounts/{rid}", "person")
    p.close()
