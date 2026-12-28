"""Crew look, second pass (crew issue #11), in a real browser: Customers, Deals, Numbers, Set up, Activity and Care.

What a picky customer saw on a phone (390 x 844) and a laptop (1440 x 900), light and dark, and what is now held:
one green button on a page at most, short labels that start with a verb, the source of the four figures said once,
44 px targets on a phone, and Care's summaries a finger can press. The made-up company (tests.crew_company_fake)
serves the company pages; Care is the real server with its router, the way the joiner adds it.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.crew_company_fake import serve
from tests.test_crew_shell import base, browser  # noqa: F401 - fixtures

GREEN = "[...document.querySelectorAll('#page .btn--main')].filter((b) => b.checkVisibility()).map((b) => b.innerText.trim() || b.getAttribute('aria-label'))"
SMALL = """(sel) => [...document.querySelectorAll(sel)].filter((e) => e.checkVisibility()).map((e) => [e.innerText.trim().slice(0, 30), Math.round(e.getBoundingClientRect().height)]).filter(([, h]) => h < 44)"""


def window(browser: Any, base: str, width: int, at: str, wait: str) -> Any:  # noqa: F811
    phone = width < 761
    ctx = browser.new_context(viewport={"width": width, "height": 844 if phone else 900}, reduced_motion="reduce", has_touch=phone, is_mobile=phone)
    ctx.route("**/co-netie.js", lambda r: r.fulfill(body="", content_type="text/javascript"))
    page = ctx.new_page()
    page.faults = []
    page.on("pageerror", lambda e: page.faults.append(str(e)))
    page.goto(f"{base}/app#/{at}")
    page.wait_for_selector(wait)
    page.wait_for_timeout(300)
    return page


def to(page: Any, at: str, wait: str) -> None:
    page.evaluate("(h) => { location.hash = '#/' + h; }", at)
    page.wait_for_selector(wait)
    page.wait_for_timeout(300)


@pytest.fixture()
def empty() -> Iterator[str]:
    server = serve(mode="empty")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("width", [390, 1440])
def test_one_green_button_on_each_company_page(browser: Any, base: str, width: int) -> None:  # noqa: F811
    # Before: Customers showed New customer and the Open of the customer beside it, both green.
    page = window(browser, base, width, "customers", ".people")
    seen = {}
    for at, wait in (("customers", ".people"), ("customers/A-1", ".one"), ("deals", "text=open deals worth"), ("numbers", ".fig"), ("setup", ".stepper"), ("setup/s1", ".stepper"), ("activity", ".one")):
        to(page, at, wait)
        seen[at] = page.evaluate(GREEN)
    assert all(len(g) <= 1 for g in seen.values()), seen
    assert page.faults == []
    page.context.close()


@pytest.mark.parametrize("width", [390, 1440])
def test_one_green_button_when_a_page_is_empty(browser: Any, empty: str, width: int) -> None:  # noqa: F811
    # Before: an empty Deals page showed New deal and Add your first deal, both green. (The made-up server keeps its
    # company on the class, so the empty one runs without the full one beside it.)
    page = window(browser, empty, width, "deals", "text=No deals yet")
    for at, wait in (("deals", "text=No deals yet"), ("customers", "text=No customers yet"), ("numbers", "text=No numbers yet")):
        to(page, at, wait)
        assert len(page.evaluate(GREEN)) <= 1, (at, page.evaluate(GREEN))
    page.context.close()


def test_short_labels_that_start_with_a_verb(browser: Any, base: str) -> None:  # noqa: F811
    page = window(browser, base, 1440, "customers", ".people")
    heads = lambda: page.evaluate("[...document.querySelectorAll('#page .head .btn, #page .acts .btn')].filter((b) => b.checkVisibility()).map((b) => b.innerText.trim())")  # noqa: E731
    assert "Import" in heads() and "Bring in from your files" not in heads(), heads()
    to(page, "customers/A-1", ".one")
    assert {"Ask Netie", "Draft email", "Edit"} <= set(heads()), heads()
    assert all(len(t.split()) <= 3 for t in heads()), heads()
    to(page, "activity", ".page--activity .head .btn")
    assert "Check log" in heads()
    assert page.inner_text("#page .head .lead") == "Private messages and file contents are never written here.", "the privacy line stays whole"
    to(page, "setup", ".stepper")
    assert page.inner_text("#page .head .lead").startswith("6 steps"), page.inner_text("#page .head .lead")
    assert page.evaluate("document.querySelector('#page .stepper .quick').getBoundingClientRect().width") <= 560, "the name field is not a 600 px bar"
    page.context.close()


def test_numbers_says_where_the_four_figures_are_from_once(browser: Any, base: str) -> None:  # noqa: F811
    for width in (390, 1440):
        page = window(browser, base, width, "numbers", ".fig")
        lines = page.evaluate("[...document.querySelectorAll('#page .figs .origin')].filter((e) => e.checkVisibility()).map((e) => e.innerText)")
        assert len(lines) == 1 and lines[0].startswith("From "), lines  # before: the same line under each of the four
        assert page.locator("#page .fig").count() == 4
        page.context.close()


def test_phone_targets_are_44_px(browser: Any, base: str) -> None:  # noqa: F811
    page = window(browser, base, 390, "customers/A-1", ".one")
    assert page.evaluate(SMALL, "#page .facts a, #page details > summary") == []  # before: tel and mail links 19 px, "1 won or lost" 24 px
    to(page, "numbers", ".fig")
    assert page.evaluate(SMALL, "#page details > summary, #page .plainlist a") == []
    to(page, "setup", ".stepper")
    assert page.evaluate(SMALL, "#page .stepper p a") == []
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll('#page *')].every((e) => e.getBoundingClientRect().right <= innerWidth + 1 || getComputedStyle(e.parentElement).overflowX !== 'visible')")
    to(page, "setup/s1", "text=customers.csv")
    assert page.evaluate(SMALL, "#page details > summary") == []  # before: See the skipped rows and three more at 24 px
    page.context.close()


def test_care_summaries_and_guide_are_44_px_on_a_phone(browser: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    from CortexOS.crew import care_faults, care_routes
    from tests.crew_whole import Whole

    app = Whole(tmp_path, monkeypatch)
    if not any(getattr(r, "path", "") == "/crew/care" for r in app.app.routes):
        app.app.include_router(care_routes.build_care_router(app.app.state.crew))
        app.app.add_middleware(care_faults.FaultCatcher)
    try:
        with app.serve() as at:
            page = window(browser, at, 390, "care", ".care-check")
            assert page.locator(".care-more summary").count() >= 1
            assert page.evaluate(SMALL, ".care-more summary, .page--care .plainlist .plain") == []  # before: 21 px
            assert page.faults == []
            page.context.close()
    finally:
        app.close()
        care_faults._store = None
