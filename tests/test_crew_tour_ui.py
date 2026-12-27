"""Crew onboarding intro and the in-app tour, in a real browser. Skipped without Chromium."""

from __future__ import annotations

from typing import Any

import pytest

from tests.crew_company_fake import UI
from tests.test_crew_shell import base, browser  # noqa: F401 - fixtures

STAGES = (
    "Chat & Helpers",
    "Jobs & Runs",
    "Approvals & Audit Trail",
)
FAKE = (
    "Sales is reading November figures",
    "Collector saved 3 price lists",
    "Press 2 has been still 4 h",
    "Logged: Customer Follow-up asked",
    "Now:",
)


def test_the_page_names_the_tour_files() -> None:
    page = (UI / "app.html").read_text(encoding="utf-8")
    assert 'src="/co-tour.js"' in page
    assert (UI / "co-tour.js").is_file() and (UI / "co-tour.css").is_file()
    js = (UI / "co-tour.js").read_text(encoding="utf-8")
    assert 'href = "/co-tour.css"' in js
    assert "prefers-reduced-motion" in (UI / "co-tour.css").read_text(encoding="utf-8")
    assert 'localStorage.getItem(KEY)' in js and "CrewTour" in js
    assert "Interactive walkthrough preview" in js
    assert "not a live feed" in js
    assert "function placeHelp" in js and "function syncHelp" in js and "helpWide" in js
    for title in STAGES:
        assert title in js
    for fake in FAKE:
        assert fake not in js


def assert_help(page: Any, width: int) -> None:
    if width >= 761:
        assert page.locator("#rail #tourHelp").is_visible()
        assert "How Crew works" in page.locator("#rail #tourHelp").inner_text()
        assert page.locator("#bar #tourHelp").count() == 0
    else:  # the bar of a phone has no room for it: there it lay on "6 to review" and on "The whole list"
        assert page.locator("#tourHelp").count() == 0
        page.click("#barWs")
        entry = page.get_by_role("menuitem", name="How Crew works")
        entry.wait_for()
        assert entry.evaluate("(e) => e.offsetHeight") >= 44  # the menu grows while it opens, and a box on the screen grows with it
        page.keyboard.press("Escape")
        page.wait_for_selector("[role=menu]", state="detached")


def replay(page: Any, width: int) -> None:
    if width >= 761:
        page.click("#tourHelp")
    else:
        page.click("#barWs")
        page.get_by_role("menuitem", name="How Crew works").click()


def open_(browser: Any, base: str, width: int, **more: Any) -> Any:  # noqa: F811
    ctx = browser.new_context(
        viewport={"width": width, "height": 844 if width < 761 else 900},
        reduced_motion="reduce",
        **more,
    )
    ctx.route("**/co-netie.js", lambda r: r.fulfill(body="", content_type="text/javascript"))
    page = ctx.new_page()
    page.goto(f"{base}/app#/today")
    page.wait_for_selector("#tourHelp" if width >= 761 else "#barWs")
    page.wait_for_function("() => !!globalThis.CrewTour && document.body.dataset.page === 'today'")
    assert_help(page, width)
    return page


def stages_on(page: Any) -> list[str]:
    return page.locator("#coIntro h3").all_inner_texts()


@pytest.mark.parametrize("width", [1280, 390])
def test_the_intro_renders_dismisses_and_replays(browser: Any, base: str, width: int) -> None:  # noqa: F811
    page = open_(browser, base, width, has_touch=width < 761, is_mobile=width < 761)
    assert page.locator("#coIntro").count() == 0
    page.evaluate("() => CrewTour.intro()")
    page.wait_for_selector("#coIntro")
    page.wait_for_selector('link[href="/co-tour.css"]', state="attached")
    assert stages_on(page) == list(STAGES)
    assert page.inner_text("#coIntroTitle") == "Interactive walkthrough preview"
    assert "not a live feed" in page.inner_text("#coIntroLive")
    assert "Now:" not in page.inner_text("#coIntro")
    for fake in FAKE:
        assert fake not in page.inner_text("#coIntro")
    assert page.locator("#coIntro .co-intro__face").count() == 3
    assert page.locator("#coIntro .co-intro__bar").count() == 1
    assert page.locator("#coIntro .co-intro__ask").count() == 1
    page.get_by_role("button", name="Skip").click()
    page.wait_for_selector("#coIntro", state="detached")
    assert page.evaluate("() => localStorage.getItem('netie:tour')") == "skipped"
    replay(page, width)
    page.wait_for_selector("#coIntro")
    assert stages_on(page) == list(STAGES)
    page.keyboard.press("Escape")
    page.wait_for_selector("#coIntro", state="detached")
    page.context.close()


@pytest.mark.parametrize("width", [1280, 390, 340])
def test_the_close_button_stands_beside_the_title(browser: Any, base: str, width: int) -> None:  # noqa: F811
    page = open_(browser, base, width, has_touch=width < 761, is_mobile=width < 761)
    page.evaluate("() => CrewTour.intro()")
    page.wait_for_selector("#coIntro")
    assert page.evaluate("""() => {
      const words = document.createRange(), x = document.querySelector('.co-intro__x').getBoundingClientRect();
      words.selectNodeContents(document.querySelector('.co-intro__top'));
      return [...words.getClientRects()].every((t) => t.right <= x.left || t.bottom <= x.top || t.left >= x.right || t.top >= x.bottom);
    }"""), "on a phone it stood on the last letter"
    page.context.close()


@pytest.mark.parametrize("width", [1280, 390])
def test_the_tour_steps_through_real_controls(browser: Any, base: str, width: int) -> None:  # noqa: F811
    page = open_(browser, base, width, has_touch=width < 761, is_mobile=width < 761)
    page.evaluate("() => CrewTour.intro()")
    page.wait_for_selector("#coIntro")
    page.get_by_role("button", name="Show me around").click()
    page.wait_for_selector("#coTour")
    assert page.locator("#coIntro").count() == 0
    tip = page.locator(".co-tour__tip")
    assert "Open your agents" in tip.inner_text()
    assert page.locator("#rail a[data-page=messages]").count() == 1
    page.wait_for_function("""() => {
      const box = (s) => document.querySelector(s).getBoundingClientRect(), spot = box('.co-tour__spot'), tip = box('.co-tour__tip'), at = box('#rail a[data-page=messages]');
      return spot.width > 40 && Math.abs(spot.left + spot.width / 2 - at.left - at.width / 2) < 2 && (tip.bottom <= spot.top || tip.top >= spot.bottom);
    }""")  # what it points at is not under its own words
    tip.get_by_role("button", name="Next").click()
    page.wait_for_function("() => document.querySelector('.co-tour__tip h2')?.textContent === 'Switch and open an agent'")
    page.wait_for_selector(".ms-list, .ms-who, .page--messages")
    page.keyboard.press("ArrowLeft")
    page.wait_for_function("() => document.querySelector('.co-tour__tip h2')?.textContent === 'Open your agents'")
    page.keyboard.press("ArrowRight")
    page.wait_for_function("() => document.querySelector('.co-tour__tip h2')?.textContent === 'Switch and open an agent'")
    tip.get_by_role("button", name="Next").click()
    page.wait_for_function("() => document.querySelector('.co-tour__tip h2')?.textContent === 'Jobs and operations'")
    assert page.locator("#rail a[data-page=jobs]").count() == 1
    tip.get_by_role("button", name="Next").click()
    page.wait_for_function("() => document.querySelector('.co-tour__tip h2')?.textContent === 'Run or inspect a job'")
    tip.get_by_role("button", name="Next").click()
    page.wait_for_function("() => document.querySelector('.co-tour__tip h2')?.textContent === 'Approvals that need you'")
    assert page.locator("#barNext, .brief__next, .brief__check").count() >= 1
    tip.get_by_role("button", name="Back").click()
    page.wait_for_function("() => document.querySelector('.co-tour__tip h2')?.textContent === 'Run or inspect a job'")
    tip.get_by_role("button", name="Skip").click()
    page.wait_for_selector("#coTour", state="detached")
    assert page.evaluate("() => localStorage.getItem('netie:tour')") == "seen"
    page.context.close()


def test_the_tour_finishes_on_the_help_control(browser: Any, base: str) -> None:  # noqa: F811
    page = open_(browser, base, 1280)
    page.evaluate("() => CrewTour.tour()")
    page.wait_for_selector("#coTour")
    tip = page.locator(".co-tour__tip")
    titles = (
        "Open your agents",
        "Switch and open an agent",
        "Jobs and operations",
        "Run or inspect a job",
        "Approvals that need you",
        "Audit trail",
        "Replay this guide",
    )
    for i, title in enumerate(titles):
        page.wait_for_function("t => document.querySelector('.co-tour__tip h2')?.textContent === t", arg=title)
        if i < len(titles) - 1:
            tip.get_by_role("button", name="Next").click()
    assert page.locator("#tourHelp").is_visible()
    tip.get_by_role("button", name="Done").click()
    page.wait_for_selector("#coTour", state="detached")
    page.context.close()


def test_enter_on_skip_closes_the_tour(browser: Any, base: str) -> None:  # noqa: F811
    page = open_(browser, base, 1280)
    page.evaluate("() => CrewTour.tour()")
    page.wait_for_selector("#coTour")
    tip = page.locator(".co-tour__tip")
    skip = tip.get_by_role("button", name="Skip")
    skip.focus()
    page.keyboard.press("Enter")
    page.wait_for_selector("#coTour", state="detached")
    assert page.evaluate("() => localStorage.getItem('netie:tour')") == "seen"
    page.context.close()


def test_escape_during_the_tour_persists_skipped(browser: Any, base: str) -> None:  # noqa: F811
    page = open_(browser, base, 1280)
    page.evaluate("() => CrewTour.tour()")
    page.wait_for_selector("#coTour")
    page.keyboard.press("Escape")
    page.wait_for_selector("#coTour", state="detached")
    assert page.evaluate("() => localStorage.getItem('netie:tour')") == "skipped"
    page.context.close()


def test_how_crew_works_follows_the_window_across_760(browser: Any, base: str) -> None:  # noqa: F811
    page = open_(browser, base, 1280)
    assert page.evaluate("""() => {
      const el = document.getElementById('tourHelp'), parent = el.parentNode; let n = 0;
      const mo = new MutationObserver(() => { n += 1; });
      mo.observe(parent, { childList: true, subtree: true });
      window.dispatchEvent(new Event('resize'));
      mo.disconnect();
      return n === 0 && el.parentNode === parent;
    }"""), "resize must not reparent when the width did not cross 760"
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_function("() => !document.querySelector('#tourHelp')")
    assert_help(page, 390)
    page.set_viewport_size({"width": 1280, "height": 900})
    page.wait_for_function("() => !!document.querySelector('#rail #tourHelp')")
    assert_help(page, 1280)
    page.context.close()

    phone = open_(browser, base, 390, has_touch=True, is_mobile=True)
    phone.set_viewport_size({"width": 1280, "height": 900})
    phone.wait_for_function("() => !!document.querySelector('#rail #tourHelp')")
    assert_help(phone, 1280)
    phone.set_viewport_size({"width": 390, "height": 844})
    phone.wait_for_function("() => !document.querySelector('#tourHelp')")
    assert_help(phone, 390)
    phone.context.close()
