"""What has to hold on every page, tried on every page.

It opens when it is the first one: read again, kept as a bookmark, or sent to a colleague as a link. The code of most pages is fetched only
when they are opened (``co-lazy.js``), and whoever came from another page often had it already.

And a press on it counts, also when the page is drawn again while the button is held, because a colleague or a helper changed something.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from tests.crew_whole import Whole, chromium


@pytest.fixture(scope="module")
def page(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    patch = pytest.MonkeyPatch()
    whole = Whole(tmp_path_factory.mktemp("first"), patch, CREW_EDITION="factory")
    with whole.serve() as base, chromium() as browser:
        assert whole.client().post("/crew/factory", json={}).status_code == 201
        window = browser.new_context(viewport={"width": 1366, "height": 860}, reduced_motion="reduce")
        window.set_default_timeout(8000)
        made = window.new_page()
        made.base = base
        yield made
    whole.close()
    patch.undo()


def test_every_page_opens_when_it_is_the_first(page: Any) -> None:
    page.goto(f"{page.base}/app#/tools")
    page.wait_for_selector(".page--tools")
    linked = page.evaluate("[...document.querySelectorAll('#rail a, #page a')].map((a) => a.getAttribute('href') || '').filter((x) => x.startsWith('#/')).map((x) => x.slice(2))")
    names = dict.fromkeys([*linked, *page.evaluate("Object.keys(Co.pages)")])
    names.pop("thing")  # the page of one record: without a record there is none
    assert len(names) > 35 and "constructor" in names, names
    lost = []
    for name in names:
        page.goto("about:blank")
        page.goto(f"{page.base}/app#/{name}")
        page.wait_for_selector("body[data-page=helpers], #page .page__in")  # some lead on to another one, such as Netie to its chat
        if page.locator("#page [data-lost]").count():
            lost.append((name, page.locator("#page").inner_text()))
    assert not lost, lost


def test_an_address_that_is_no_page_leads_to_one(page: Any) -> None:
    """``toString`` and ``constructor`` are in every object of JavaScript, so a plain one says that there is such a page."""
    for name in ("toString", "valueOf", "hasOwnProperty", "nothing-of-that-name"):
        page.goto("about:blank")
        page.goto(f"{page.base}/app#/{name}")
        page.wait_for_selector("body[data-page]")
        page.wait_for_timeout(300)
        assert page.locator("#page [data-lost]").count() == 0 and "is not a function" not in page.locator("body").inner_text(), name


@pytest.mark.parametrize("late", [0, 260], ids=["at once", "the answers were on their way"])
def test_a_press_counts_when_the_page_is_drawn_again_meanwhile(page: Any, late: int) -> None:
    """Between pressing and letting go lies a tenth of a second. A page that was drawn again just then took the button away, and nothing happened."""
    page.goto("about:blank")
    page.goto(f"{page.base}/app#/tools")
    page.wait_for_selector(".page--tools")
    page.evaluate("(() => { const f = window.fetch; window.late = 0; window.fetch = async (u, o) => { const r = await f(u, o); if (window.late) await new Promise((x) => setTimeout(x, window.late)); return r; }; })()")
    page.evaluate("addEventListener('click', (e) => { window.hit = e.target.closest?.('button, a')?.textContent ?? 'nothing'; e.preventDefault(); e.stopPropagation(); }, true)")
    lost, tried = [], 0
    for name in ("today", "tasks", "tasks?view=board", "customers", "deals", "calendar", "messages", "jobs", "stock", "machines", "docs", "docs/files", "skills", "tables", "flows", "apps", "activity", "web", "check", "plan", "bills", "trail"):
        page.evaluate("(to) => { location.hash = '#/' + to; }", name)
        page.wait_for_timeout(700)
        spot = page.evaluate("""() => { const all = [...document.querySelectorAll('#page button, #page a[href]')].filter((e) => { const r = e.getBoundingClientRect(); return r.width > 20 && r.height > 14 && r.top > 0 && r.bottom < innerHeight && !e.disabled && document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)?.closest('button, a') === e; });
          const b = all[1] || all[0]; if (!b) return null; const r = b.getBoundingClientRect(); window.hit = ''; return [r.x + r.width / 2, r.y + r.height / 2, b.textContent]; }""")
        if not spot:
            continue
        tried += 1
        page.mouse.move(spot[0], spot[1])
        if not late:
            page.mouse.down()
        page.evaluate("(late) => { window.late = late; Co.refresh(); }", late)
        page.wait_for_timeout(120)
        if late:
            page.mouse.down()
        page.wait_for_timeout(500)
        page.mouse.up()
        page.wait_for_timeout(60)
        if page.evaluate("window.hit") != spot[2]:
            lost.append((name, spot[2], page.evaluate("window.hit")))
        page.evaluate("window.late = 0")
    assert tried > 15 and not lost, lost
