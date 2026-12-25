"""An answer that comes late, in a real browser: whoever went to another page meanwhile stays there. Skipped without Chromium.

On 25 Dec 2026 the page Check wrote its own address over the one of Flows, because its first thing came after the person had left. A
reload then opened the wrong page, and so did the back button.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import company
from tests.crew_joined import Joined
from tests.test_crew_joined_ui import Seen, browser  # noqa: F401


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path, monkeypatch)
    company.live.create("tasks", {"title": "Call the hotel", "due_on": "2020-01-01"}, "Olga")
    yield made
    made.close()


class Slow:
    """Holds the answer to one question until ``go``."""

    def __init__(self, page: Any, words: str, method: str = "GET") -> None:
        self.page, self.held, self.free, self.method = page, [], False, method
        page.route(lambda url: words in url.replace("%2F", "/"), self.take)

    def take(self, route: Any) -> None:
        if self.free or route.request.method != self.method:
            route.continue_()
        elif "/crew/pack" in route.request.url:  # several questions in one packet: refused, so that each is asked by itself and only this one waits
            route.fulfill(status=503, body="")
        else:
            self.held.append(route)

    def asked(self) -> None:
        for _ in range(100):
            if self.held:
                return
            self.page.wait_for_timeout(50)
        raise AssertionError("it was never asked")

    def go(self) -> None:
        self.free = True
        for r in self.held:
            r.continue_()
        self.page.wait_for_timeout(900)


def leave(page: Any) -> None:
    page.evaluate("location.hash = '#/tasks'")
    page.wait_for_selector(".page--tasks")


def test_check_does_not_write_its_address_over_another_page(app: Joined, browser: Any) -> None:  # noqa: F811
    page = Seen(app, browser, app.owner).go("#/today", ".q li[data-id]")
    slow = Slow(page, "/check/one")
    page.evaluate("location.hash = '#/check'")
    slow.asked()
    leave(page)
    slow.go()
    assert page.evaluate("location.hash") == "#/tasks"
    page.go_back()
    page.wait_for_selector(".page--check")  # and the way back leads to where one was


def test_a_flow_that_is_drawn_after_one_left_is_told_and_opens_with_a_press(app: Joined, browser: Any) -> None:  # noqa: F811
    page = Seen(app, browser, app.owner).go("#/flows", ".page--flows textarea")
    slow = Slow(page, "/crew/flows", "POST")
    page.fill(".page--flows textarea", "Every Friday, look at late jobs, and show me")
    page.click(".page--flows .btn--main")
    slow.asked()
    leave(page)
    slow.go()
    assert page.evaluate("location.hash") == "#/tasks" and "is drawn" in page.inner_text("#said")
    page.click("#said >> text=Open")
    page.wait_for_selector(".page--flows .fw-card")
    assert page.evaluate("location.hash").startswith("#/flows/")


def test_the_page_of_flows_stands_before_the_ready_made_ones_come(app: Joined, browser: Any) -> None:  # noqa: F811
    """They are worked out from the business data. The whole page waited for them, seconds of grey bars."""
    seen = Seen(app, browser, app.owner)
    page = seen.go("#/today", ".q li[data-id]")
    slow = Slow(page, "/flows/ready")
    page.evaluate("location.hash = '#/flows'")
    page.wait_for_selector(".page--flows textarea")
    slow.asked()
    top = page.locator(".page--flows textarea").bounding_box()
    assert page.locator(".page--flows .fw-row").count() == 0
    slow.go()
    page.wait_for_selector(".page--flows .fw-row >> text=Take it")
    assert page.locator(".page--flows textarea").bounding_box() == top and seen.wrong == [], "nothing moves away for them"


def test_whoever_stays_is_taken_to_what_came_of_it(app: Joined, browser: Any) -> None:  # noqa: F811
    page = Seen(app, browser, app.owner).go("#/flows", ".page--flows textarea")
    page.fill(".page--flows textarea", "Every Friday, look at late jobs, and show me")
    page.click(".page--flows .btn--main")
    page.wait_for_selector(".page--flows .fw-card")
    assert page.evaluate("location.hash").startswith("#/flows/")


def test_a_panel_that_stays_open_is_filled_again_and_keeps_half_a_sentence(app: Joined, browser: Any) -> None:  # noqa: F811
    """It learns a moment after the page that others work here too, and is made anew for the own chat. It stayed empty then."""
    app.say(app.owner, "me", "Which customers pay late?", "Kasturi pays late.")
    page = Seen(app, browser, app.owner).go("#/tasks", ".page--tasks")
    page.keyboard.press("Control+j")
    page.wait_for_selector("#dock >> text=Kasturi pays late.")
    slow = Slow(page, "/netie/dock")
    page.reload()
    page.fill("#dock textarea", "And who pays")
    slow.asked()
    slow.go()
    page.wait_for_selector("#dock >> text=Kasturi pays late.")
    assert page.input_value("#dock textarea") == "And who pays"
