"""Crew issue #11 in a real browser: the Vault and Your data, as an owner meets them on a phone and on a laptop.

The whole app (tests.crew_joined) with its made-up vault; sign-in is off, so the browser is the owner. Skipped where there
is no Chromium, and a skip counts as a failure for the issue.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from tests.crew_joined import Joined
from tests.crew_whole import chromium

GREEN = "[...document.querySelectorAll('#page .btn--main')].filter((b) => b.checkVisibility()).map((b) => b.textContent.trim())"


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Joined, Any]]:
    patch = pytest.MonkeyPatch()
    with chromium() as browser:
        app = Joined(tmp_path_factory.mktemp("look2") / "data", patch, people=False)
        yield app, browser
        app.close()
    patch.undo()


def open_(world: tuple[Joined, Any], at: str, wait: str, width: int) -> Any:
    app, browser = world
    phone = width < 761
    context = browser.new_context(viewport={"width": width, "height": 844 if phone else 900}, has_touch=phone, is_mobile=phone)
    context.route("**/co-netie.js", lambda r: r.fulfill(body="", content_type="text/javascript"))
    page = context.new_page()
    page.wrong = []
    page.on("pageerror", lambda e: page.wrong.append(str(e)))
    page.goto(f"{app.base}/app#/{at}")
    page.wait_for_selector(wait)
    page.wait_for_timeout(300)
    return page


def done(page: Any) -> None:
    assert page.wrong == []
    page.context.close()


def test_an_empty_vault_has_one_green_button_and_a_long_name_is_read_whole_on_a_phone(world: tuple[Joined, Any]) -> None:
    """Before: Add on the title line and Add the first one under it were both green, and a long name ran out in three dots."""
    app = world[0]
    page = open_(world, "vault", ".vault-shut", 1440)
    assert page.evaluate(GREEN) == ["Add the first one"]
    assert "You paste it once, it is tested, and after that only its last 4 show." in page.inner_text(".vault-shut"), "the safety words stay whole"
    done(page)
    name = "Stripe for the shop in Kuala Lumpur with a long name"
    got = app.owner.post("/crew/vault/add", json={"service": "stripe", "label": name, "fields": {"key": "sk_test_madeup_000000001234"}, "helpers": [], "untested": True})
    assert got.status_code == 200, got.text
    page = open_(world, "vault", ".vault-list", 390)
    assert page.evaluate(GREEN) == ["Add"]
    shown = page.evaluate("(() => { const b = document.querySelector('.vault-row__n b'); return [b.textContent, b.scrollWidth <= b.clientWidth + 1, getComputedStyle(b).whiteSpace]; })()")
    assert shown == [name, True, "normal"], shown
    gap = page.evaluate("document.querySelector('.page--vault .one__facts').getBoundingClientRect().top - document.querySelector('.vault-list').getBoundingClientRect().bottom")
    assert gap >= 24, gap
    done(page)


@pytest.mark.parametrize("width", [390, 1440])
def test_your_data_puts_the_one_thing_to_press_on_the_title_line(world: tuple[Joined, Any], width: int) -> None:
    """Before: Download everything stood in the fourth part, below what the AI is sent; on a laptop each fact took two lines."""
    page = open_(world, "data", ".data-page", width)
    assert page.evaluate(GREEN) == ["Download everything"]
    assert page.locator(".page__in > .head .btn--main").get_attribute("href") == "/crew/data/export"
    assert page.evaluate("document.querySelector('.page__in > .head .btn--main').getBoundingClientRect().bottom") < 200
    text = page.inner_text(".data-page")
    assert "No passwords or keys. Other people's own chats with Netie stay out." in text, "the data warning stays whole"
    if width == 1440:
        rows = page.evaluate("(() => { const dt = document.querySelector('.data-page .facts dt'), dd = dt.nextElementSibling; return Math.abs(dt.getBoundingClientRect().top - dd.getBoundingClientRect().top); })()")
        assert rows < 4, "a fact and its value stand on one line"
    else:
        summary = page.locator(".data-more summary").bounding_box()
        assert summary["height"] >= 44, summary
    done(page)
