"""My laptop in a real browser, with the real link program behind it. Skipped where there is no Chromium."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import laptop, pointer_hands
from tests.crew_laptop_dev import link, past_day
from tests.test_crew_docs_ui import browser  # noqa: F401 - fixture
from tests.test_crew_laptop_whole import ME, Server, one, server, until, why  # noqa: F401 - fixture

OVER = """[...document.querySelectorAll('#page *')].filter((e) => { const r = e.getBoundingClientRect(); return r.width && r.right > innerWidth + 1; }).map((e) => e.className).slice(0, 5)"""
SMALL = """[...document.querySelectorAll('#page *')].filter((e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 12).map((e) => e.className + e.textContent.slice(0, 20))"""


@pytest.fixture()
def tab(browser: Any, server: Server) -> Iterator[Any]:  # noqa: F811
    context = browser.new_context(viewport={"width": 1366, "height": 650}, accept_downloads=True)
    page = context.new_page()
    page.wrong, page.away = [], []
    page.on("pageerror", lambda e: page.wrong.append(str(e)))
    page.on("request", lambda r: None if r.url.startswith(server.base) else page.away.append(r.url))
    yield page
    context.close()
    assert page.wrong == [] and page.away == []


def test_the_whole_page(tab: Any, server: Server, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setattr(pointer_hands, "QUIET_S", 0.0)
    tab.goto(f"{server.base}/app#/laptop")
    tab.wait_for_selector(".lp-steps")
    with tab.expect_download() as got:
        tab.click("a:has-text('Connect-Netie.cmd')")
    assert got.value.suggested_filename == "Connect-Netie.cmd" and f'SERVER = "{server.base}"' in Path(got.value.path()).read_text()
    tab.click("text=Show me a code")
    assert len(tab.inner_text(".lp-code__t")) == 11
    child = link(server.made, server.base, tmp_path / "l", "--pace", "0.6", "--lead", "1.5")
    try:
        # The page goes on by itself once the laptop is there.
        tab.wait_for_selector("text=On. Nobody is using it", timeout=15_000)
        assert tab.inner_text(".lp-prog").split("\n")[0] == "Excel"
        tab.click("text=See what a helper sees")
        tab.wait_for_selector(".lp-seen")
        assert "Stock count.xlsx" in tab.inner_text(".lp-seen") and "Family" not in tab.inner_text("#page") and "4 more open" in tab.inner_text(".lp-seen")
        # Try it, and stop it from the page.
        tab.click("text=Try it with Notepad")
        tab.wait_for_selector("#coBox[open] >> text=Open Notepad and type")
        tab.click("text=Yes, do this")
        tab.click(".lp-stop")
        tab.wait_for_selector(".lp-today .mark:has-text('Not started')", timeout=10_000)
        assert child.acts() == []
        tab.click("text=Try it with Notepad")
        tab.click("text=Yes, do this")
        tab.wait_for_selector(".lp-today .mark:has-text('Done')", timeout=15_000)
        assert child.acts() == ["start notepad Hello from Netie. This laptop is linked."]
        # One more program is a question at the laptop.
        tab.click("text=Ask for one more")
        tab.click(".lp-chips >> text=Word")
        child.shows("May helpers see and use Word?")
        tab.wait_for_selector("text=Say yes to Word on the laptop")
        child.type("yes")
        tab.wait_for_selector(".lp-prog >> text=Word", timeout=8_000)
        tab.click("[aria-label='Take away Word']")
        tab.wait_for_selector(".lp-prog >> text=Word", state="detached", timeout=8_000)
        # Off, and what the page says when the laptop goes to sleep.
        tab.click(".flip")
        tab.wait_for_selector("text=Switched off")
        tab.click(".flip")
        tab.wait_for_selector("text=On. Nobody is using it")
        child.end()
        tab.wait_for_selector("text=Off or asleep", timeout=20_000)
        assert "links by itself" in tab.inner_text(".lp-calm")
        tab.click("[aria-label^='Actions for']")
        tab.click(".menu >> text=Un-pair")
        tab.click("dialog >> text=Un-pair >> nth=-1")
        tab.wait_for_selector(".lp-steps")
    finally:
        child.end()


@pytest.mark.parametrize(("width", "height"), [(390, 844), (1366, 650), (1920, 1080)])
def test_nothing_is_cut_off(tab: Any, server: Server, tmp_path: Path, width: int, height: int) -> None:  # noqa: F811
    tab.set_viewport_size({"width": width, "height": height})
    tab.goto(f"{server.base}/app#/laptop")
    tab.wait_for_selector(".lp-steps")
    assert tab.evaluate(OVER) == [] and tab.evaluate(SMALL) == []
    child = link(server.made, server.base, tmp_path / "l")
    try:
        until(lambda: not why())
        laptop.current().rename(one()["id"], ME, "<img src=x onerror=alert(1)>" + "W" * 20)
        past_day(laptop.current(), one()["id"], 5000)
        with laptop.current()._db(write=True) as db:
            db.execute("UPDATE jobs SET place = ? WHERE kind = 'see'", ("Quarter" * 25 + " <b>x</b>",))
        tab.wait_for_selector(".lp-today", timeout=15_000)
        tab.click("text=/^Show \\d+ more/")
        tab.click(".lp-today summary >> nth=0")
        assert tab.evaluate(OVER) == [] and tab.evaluate(SMALL) == [] and tab.locator("#page img, #page .lp-today b b").count() == 0
        assert "5,000" not in tab.inner_text("#page") and "These are the last 200" in tab.inner_text("#page")
    finally:
        child.end()
