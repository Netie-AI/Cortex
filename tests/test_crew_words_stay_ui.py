"""What somebody has begun to write stays in its box, while they look something up on another page or put the app away. What was sent does not come back."""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest

from tests.crew_whole import Whole, chromium

WORDS = "Every Friday, look at the late jobs"


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[SimpleNamespace]:
    patch = pytest.MonkeyPatch()
    whole = Whole(tmp_path_factory.mktemp("words"), patch, CREW_EDITION="factory")
    with whole.serve() as base, chromium() as browser:
        one = whole.client()
        assert one.post("/crew/factory", json={}).status_code == 201  # so that there is something to draw a picture of
        customer = one.post("/crew/company/accounts", json={"name": "Lim and Sons", "status": "customer"}).json()["id"]
        yield SimpleNamespace(base=base, browser=browser, customer=customer)
    whole.close()
    patch.undo()


@pytest.fixture
def page(world: SimpleNamespace) -> Iterator[Any]:
    window = world.browser.new_context(viewport={"width": 1366, "height": 860}, reduced_motion="reduce")
    window.set_default_timeout(8000)
    made, wrong = window.new_page(), []
    made.on("pageerror", lambda e: wrong.append(str(e)))
    yield made
    window.close()
    assert not wrong, wrong


def at(page: Any, where: str) -> None:
    page.evaluate(f"location.hash = '#/{where}'")
    page.wait_for_selector(f".page--{where.split('/')[0]}")


@pytest.mark.parametrize(("where", "box"), [("flows", "fw-say"), ("constructor", "fw-say"), ("skills", "sk-say"), ("tasks", "quick"), ("customers/{}", "note")])
def test_words_half_written_are_there_again(world: SimpleNamespace, page: Any, where: str, box: str) -> None:
    where = where.format(world.customer)
    page.goto(f"{world.base}/app#/{where}")
    box = f"#page [data-k='{box}']"
    page.click(box)
    page.keyboard.type(WORDS)
    at(page, "tools")
    at(page, where)
    assert page.input_value(box) == WORDS
    page.wait_for_timeout(500)
    page.reload()  # the phone had shut the app meanwhile
    assert page.input_value(box) == WORDS
    page.fill(box, "")
    at(page, "tools")
    at(page, where)
    assert page.input_value(box) == ""


def test_what_was_sent_does_not_come_back(world: SimpleNamespace, page: Any) -> None:
    page.goto(f"{world.base}/app#/customers/{world.customer}")
    page.click("#page [data-k=note]")
    page.keyboard.type("They called about the gate")
    page.click("button:text-is('Add note')")
    page.wait_for_selector(".story >> text=They called about the gate")
    at(page, "tasks")
    page.click("#page [data-k=quick]")
    page.keyboard.type("Call them back")
    page.keyboard.press("Enter")
    page.wait_for_selector("#page >> text=Call them back")
    at(page, "tools")
    at(page, "tasks")
    assert page.input_value("#page [data-k=quick]") == ""
    at(page, f"customers/{world.customer}")
    assert page.input_value("#page [data-k=note]") == ""
