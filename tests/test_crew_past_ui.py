"""The two pages in a real browser: from the drop to the yes, a line and its source, and nothing cut off with 0, 5 and many things.

Skipped where there is no Chromium.
"""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from CortexOS.crew import find_index, past_work
from tests.crew_past_dev import bring, many, sample, seed, zipped
from tests.test_crew_docs_ui import browser  # noqa: F401 - fixture
from tests.test_crew_past import made  # noqa: F401 - fixture

OVER = """[...document.querySelectorAll('#page *')].filter((e) => { const r = e.getBoundingClientRect(); return r.width && r.right > innerWidth + 1 && !e.closest('.scroll, .pw-vers, .pw-axis'); }).map((e) => e.className + ' ' + Math.round(e.getBoundingClientRect().right)).slice(0, 5)"""


@pytest.fixture()
def base(made: Any) -> Iterator[str]:  # noqa: F811
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(made, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(5)


@pytest.fixture()
def tab(browser: Any, base: str) -> Iterator[Any]:  # noqa: F811
    context = browser.new_context(viewport={"width": 1366, "height": 900})
    page = context.new_page()
    page.wrong, page.asked, page.base = [], [], base
    page.on("pageerror", lambda e: page.wrong.append(str(e)))
    page.on("request", lambda r: page.asked.append(r.url))
    yield page
    context.close()
    assert page.wrong == []


def test_from_the_drop_to_the_yes(tab: Any, tmp_path: Path) -> None:
    folder = tmp_path / "from here" / "Old laptop"
    for path, data, _at in sample():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_bytes(data)
    tab.goto(f"{tab.base}/app#/past")
    with tab.expect_file_chooser() as chooser:
        tab.click("text=Choose a folder")
    chooser.value.set_files(str(folder))
    tab.wait_for_selector("[data-k=keep]", timeout=60_000)
    look = tab.inner_text(".pw-look")
    for words in ("This is what you brought", "Nothing is kept yet", "2 ID numbers and 1 password covered."):
        assert words in look, look
    assert past_work.current().folders("person")["documents"] == 0
    tab.click("[data-k=trayunread]")
    tab.wait_for_selector("text=locked with a password")
    # The page is loaded again: the look is still there, because this page kept its key.
    tab.reload()
    tab.wait_for_selector("[data-k=keep]", timeout=30_000)
    tab.click('label:has-text("Old laptop/Office") input')
    assert "Keep 9 documents?" in tab.inner_text(".pw-yes")
    tab.click("[data-k=keep]")
    tab.wait_for_selector(".pw-shelf", timeout=30_000)
    assert past_work.current().wait(30)
    tab.reload()
    tab.wait_for_selector(".pw-shelf")
    assert "Only you" in tab.inner_text(".pw-shelf") and past_work.current().folders("person")["documents"] == 9
    assert tab.evaluate("sessionStorage.length + localStorage.length - (localStorage.getItem('netie:away') ? 1 : 0)") <= 1
    # No name of a file was ever in an address.
    assert not [u for u in tab.asked if "/looks" in u and ("Payroll" in u or "Northgate" in u or "laptop" in u)]
    # Finding and sharing.
    tab.fill("#pwq", "proposal for frozen storage")
    tab.wait_for_selector(".pw-yesline")
    assert "Proposal for Northgate v2" in tab.inner_text(".pw-yesline")
    tab.goto(f"{tab.base}/app#/past/in/Old%20laptop%2FCustomers")
    tab.click("text=Share with the company")
    assert "Everybody in the company will be able to find and read these 4 documents" in tab.inner_text("dialog[open]")
    tab.click("dialog[open] .btn--main")
    tab.wait_for_selector("text=Everybody here can read it")


def test_no_throws_it_all_away(tab: Any, tmp_path: Path) -> None:
    file = tmp_path / "pack.zip"
    file.write_bytes(zipped({"a.txt": "hello there"}))
    tab.goto(f"{tab.base}/app#/past")
    with tab.expect_file_chooser() as chooser:
        tab.click("text=Choose files or a zip")
    chooser.value.set_files(str(file))
    tab.wait_for_selector("[data-k=keep]", timeout=30_000)
    tab.click(".pw-yes >> text=Throw away")
    tab.wait_for_selector(".pw-empty")
    assert past_work.current().folders("person")["waiting"] is None


@pytest.mark.parametrize("late", ["the list", "how far it is"])
def test_what_is_thrown_away_while_an_answer_is_on_its_way(tab: Any, tmp_path: Path, late: str) -> None:
    """On a slow line the answer came to a look that was gone, and the page broke off with an error of its own."""
    file = tmp_path / "pack.zip"
    file.write_bytes(zipped({"a.txt": "hello there"}))
    tab.goto(f"{tab.base}/app#/past")
    tab.evaluate("""(late) => { const f = window.fetch, wait = (n) => new Promise((r) => setTimeout(r, n)); window.held = 0; let gone;
        const thrown = new Promise((r) => { gone = r; });  // what waits here goes on when the look is thrown away
        window.fetch = async (u, o) => { const at = new URL(u, location).pathname, how = o?.method || 'GET';
          if (how === 'DELETE') { const got = await f(u, o); gone(); await wait(900); return got; }
          if (how === 'GET' && at.includes('/past/looks/') && at.endsWith('/list') === (late === 'the list') && !window.held++) { if (late === 'the list') { const got = await f(u, o); await thrown; return got; } await thrown; }
          return f(u, o); }; }""", late)
    with tab.expect_file_chooser() as chooser:
        tab.click("text=Choose files or a zip")
    chooser.value.set_files(str(file))
    while not tab.evaluate("window.held"):
        tab.wait_for_timeout(20)
    tab.click(".pw-look >> text=/hrow away/")
    tab.wait_for_selector(".pw-empty")  # and nothing is wrong on the page: the fixture looks
    assert past_work.current().folders("person")["waiting"] is None and tab.locator(".pw-look").count() == 0


def test_a_line_shows_its_words_and_a_person_changes_two_and_says_yes(tab: Any) -> None:
    bring(sample())
    for folder in ("Direction", "Customers"):
        past_work.current().share(folder, True, "person", "person")
    tab.goto(f"{tab.base}/app#/north-star")
    tab.click("text=Let Netie draft it")
    tab.wait_for_selector(".ns-clash")
    assert tab.is_disabled("[data-k=yes]")  # two sources do not agree: a person chooses first
    tab.click('.ns-clash__o button:has-text("55")')
    tab.wait_for_selector(".ns-clash", state="detached")
    tab.focus(".ns-goal .ns-line__b >> nth=0")
    tab.keyboard.press("Enter")
    note = tab.inner_text(".ns-src")
    assert "Grow sales to RM 250,000 a month by the end of" in note and "Where we want to be, under \"Goals\"" in note and "the words are there" in note
    tab.click("[data-k=addnot]")
    tab.fill(".ns-edit textarea", "We do not deliver on Sundays.")
    tab.keyboard.press("Enter")
    tab.wait_for_selector("text=We do not deliver on Sundays.")
    tab.click("[data-k=yes]")
    tab.wait_for_selector(".ns-week")
    assert "G1" in tab.inner_text(".ns-goals") and tab.query_selector(".pw-yes") is None
    # The link in the note opens the document at the very words.
    tab.click(".ns-goal .ns-line__b >> nth=0") if not tab.query_selector(".ns-src") else None
    tab.click(".ns-src a")
    tab.wait_for_selector(".pw-part.is-here mark")
    assert tab.inner_text(".pw-part.is-here mark").startswith("Grow sales to RM 250,000")


@pytest.mark.parametrize("things", [0, 5, 600])
def test_nothing_is_cut_off_at_any_width(browser: Any, base: str, made: Any, things: int) -> None:  # noqa: F811
    if things == 5:
        bring(sample()[:5])
    elif things:
        bring(many(things), seconds=300)
        seed(made.state.crew)
    pages = ["past", "past?q=proposal", "past/archive", "north-star", "north-star?whose=mine", *(["past/in/Archive", "past/in/Customers"] if things > 5 else [])]
    for width in (390, 1366, 1920):
        context = browser.new_context(viewport={"width": width, "height": 900}, has_touch=width == 390)
        page = context.new_page()
        wrong: list[str] = []
        page.on("pageerror", lambda e, wrong=wrong: wrong.append(str(e)))
        for name in pages:
            page.goto(f"{base}/app#/{name}")
            page.reload()
            page.wait_for_selector("#page .page__in :is(h1, h2)")
            page.wait_for_timeout(250)
            assert page.evaluate(OVER) == [], (width, name)
            assert page.evaluate("document.getElementById('page').scrollWidth - document.getElementById('page').clientWidth") <= 0, (width, name)
        assert wrong == []
        context.close()
    find_index.current().wait()


def test_a_stopped_job_stands_on_home(tab: Any, made: Any) -> None:  # noqa: F811
    from tests.crew_past_dev import stopped_job

    stopped_job(made.state.crew)
    tab.goto(f"{tab.base}/app#/today")
    tab.wait_for_selector("text=Send the stock count")
    assert "Stopped, waiting for you since" in tab.inner_text("#page") and "It asked 3 times and nobody answered" in tab.inner_text("#page")


def test_the_title_stands_on_the_line_of_every_page_and_a_finger_finds_the_folder_menu(browser: Any, base: str, made: Any) -> None:  # noqa: F811
    """Crew issue #11: on a laptop Past work had no title you could see, and its question was set as large as one; on a phone the
    menu of a folder was 28 px."""
    bring(sample()[:5])
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    page.goto(f"{base}/app#/past")
    page.wait_for_selector(".pw-shelf")
    title = page.evaluate("(() => { const e = document.querySelector('.ds-top h1'), c = getComputedStyle(e), r = e.getBoundingClientRect(); return [e.textContent, c.fontSize, r.width > 1]; })()")
    assert title == ["Past work", "20px", True]
    assert page.evaluate("getComputedStyle(document.querySelector('.pw-ask label')).fontSize") == "14px", "one heading on a page: the title"
    context.close()
    context = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    page = context.new_page()
    page.goto(f"{base}/app#/past")
    page.wait_for_selector(".pw-shelf")
    sizes = page.evaluate("[...document.querySelectorAll('.pw-shelf .more')].map((b) => { const r = b.getBoundingClientRect(); return Math.min(r.width, r.height); })")
    assert sizes and min(sizes) >= 44, sizes
    context.close()
