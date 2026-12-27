"""Every page opens when it is the first one: read again, kept as a bookmark, or sent to a colleague as a link.

The code of most pages is fetched only when they are opened (``co-lazy.js``). Whoever came from another page often had it already, so
a page that did not find its own code was seen by nobody who tried it from the menu.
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
