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


@pytest.mark.parametrize("there", [False, True], ids=["on the way", "arrived"])
def test_what_another_app_handed_over_does_not_fetch_back_whoever_left(app: Joined, browser: Any, there: bool) -> None:  # noqa: F811
    """Until the next page is read the last one still stands there, so that it stands there says nothing about where the person is."""
    seen = Seen(app, browser, app.owner)
    slow = Slow(seen.page, "/crew/suite")
    page = seen.go("#/jobs?new=Write%20the%20offer", ".jb-box")
    slow.asked()
    if there:
        leave(page)
        slow.go()
    else:
        tasks = Slow(page, "/company/tasks")
        page.evaluate("location.hash = '#/tasks'")
        slow.free = True
        for r in slow.held:
            r.continue_()
        page.wait_for_timeout(700)
        tasks.go()
    page.wait_for_selector(".page--tasks", timeout=3000)
    assert page.evaluate("location.hash") == "#/tasks"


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


def test_what_was_made_after_one_left_waits_for_a_press(app: Joined, browser: Any) -> None:  # noqa: F811
    """A press that makes a table, a doc or a page opens it. It also took whoever had gone on meanwhile away from where they were."""
    page = Seen(app, browser, app.owner).go("#/tables", ".tb-start")
    slow = Slow(page, "/crew/tables", "POST")
    page.click(".tb-start:has-text('Vehicles')")
    slow.asked()
    leave(page)
    slow.go()
    assert page.evaluate("location.hash") == "#/tasks" and "That is ready" in page.inner_text("#said")
    page.click("#said button:text-is('Open')")
    page.wait_for_selector(".page--tables [role=grid]")
    assert page.evaluate("location.hash").startswith("#/tables/")


def test_a_dialog_that_comes_after_one_left_waits_for_a_press(app: Joined, browser: Any) -> None:  # noqa: F811
    """It stood over the next page, with nothing to say what it was about there."""
    page = Seen(app, browser, app.owner).go("#/apps", ".ap-use button")
    slow = Slow(page, "/apps/sources")
    page.click(".ap-use button:has-text('Choose tables or figures')")
    slow.asked()
    leave(page)
    slow.go()
    assert page.locator("dialog[open]").count() == 0 and "Ready: What it may use" in page.inner_text("#said")
    page.click("#said button:text-is('Open')")
    page.wait_for_selector("dialog[open] >> text=What it may use")

    page.keyboard.press("Escape")
    page.evaluate("location.hash = '#/apps'")
    page.click(".ap-use button:has-text('Choose tables or figures')")  # whoever stays gets it without being asked
    page.wait_for_selector("dialog[open] >> text=What it may use")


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


# -- words that somebody is writing -------------------------------------------------------------------------------


def test_the_next_task_can_be_written_while_the_first_is_saved(app: Joined, browser: Any) -> None:  # noqa: F811
    """The box was emptied when the answer came, together with what had been written into it by then."""
    page = Seen(app, browser, app.owner).go("#/tasks", ".page--tasks")
    slow = Slow(page, "/crew/company/tasks", "POST")
    page.fill("#quick", "Order the lamps")
    page.press("#quick", "Enter")
    slow.asked()
    assert page.input_value("#quick") == ""
    page.locator("#quick").press_sequentially("Pay the electrician tomor")
    slow.go()
    page.wait_for_selector("#page >> text=Order the lamps")
    page.wait_for_timeout(600)
    assert page.input_value("#quick") == "Pay the electrician tomor"
    page.locator("#quick").press_sequentially("row")
    page.locator(".when-chip:visible").wait_for()


def test_a_task_that_was_not_saved_is_in_its_box_again(app: Joined, browser: Any) -> None:  # noqa: F811
    page = Seen(app, browser, app.owner).go("#/tasks", ".page--tasks")
    page.route("**/crew/company/tasks", lambda r: r.fulfill(status=503, json={"detail": "Not now."}) if r.request.method == "POST" else r.continue_())
    page.fill("#quick", "Order the lamps")
    page.press("#quick", "Enter")
    page.wait_for_selector("text=Not now.")
    assert page.input_value("#quick") == "Order the lamps"


def test_half_a_note_stays_when_the_page_is_drawn_again(app: Joined, browser: Any) -> None:  # noqa: F811
    """Ticking a task on the same page drew it anew, and the note that was not added yet was gone."""
    customer = company.live.create("accounts", {"name": "Kasturi Trading"}, "Olga")
    company.live.create("tasks", {"title": "Send the offer", "account_id": customer["id"]}, "Olga")
    page = Seen(app, browser, app.owner).go("#/customers/" + customer["id"], "[data-k=note]")
    page.fill("[data-k=note]", "They want to pay in")
    page.locator("#page .dotbtn").first.click()
    page.wait_for_timeout(1200)
    assert page.input_value("[data-k=note]") == "They want to pay in"
    page.locator("[data-k=note]").press_sequentially(" March")
    page.get_by_role("button", name="Add note").click()
    page.wait_for_selector(".story >> text=They want to pay in March")
    assert page.input_value("[data-k=note]") == ""


def test_what_netie_was_taught_leaves_the_box(app: Joined, browser: Any) -> None:  # noqa: F811
    page = Seen(app, browser, app.owner).go("#/netie/known", "[data-k=teach]")
    page.fill("[data-k=teach]", "Ben Ooi looks after the stock")
    page.press("[data-k=teach]", "Enter")
    page.wait_for_selector(".nt-k__t >> text=Ben Ooi looks after the stock")
    page.wait_for_timeout(400)
    assert page.input_value("[data-k=teach]") == ""


# -- a page that stands before other programs have answered -------------------------------------------------------


def test_care_stands_before_its_checks(app: Joined, browser: Any) -> None:  # noqa: F811
    page = Seen(app, browser, app.owner).go("#/tasks", ".page--tasks")
    slow = Slow(page, "/care/health")
    page.evaluate("location.hash = '#/care'")
    slow.asked()
    page.wait_for_selector(".page--care >> text=Your data", timeout=4000)
    assert "Looking at every part" in page.inner_text(".page--care .head")
    slow.go()
    page.wait_for_selector(".care-check")
    assert not page.locator(".care-bones").count()


# -- who can open what is made ------------------------------------------------------------------------------------


def test_the_box_for_a_job_says_that_others_can_open_it(app: Joined, browser: Any) -> None:  # noqa: F811
    page = Seen(app, browser, app.owner).go("#/jobs?new=Write%20the%20offer", ".jb-box")
    page.wait_for_function("() => document.querySelector('.jb-box__h').textContent === 'Everybody here can open it.'")
    for task in app.owner.get("/crew/company/tasks").json()["items"]:
        assert app.owner.patch("/crew/company/tasks/" + task["id"], json={"status": "done", "version": task["version"]}).status_code == 200
    page.evaluate("location.hash = '#/today'")
    page.wait_for_selector(".home__say")
    assert "Everybody here can open a job. What you ask in your own chat with Netie stays yours." in page.inner_text("#page")
    for who in (app.ben, app.ann, app.vic):
        ident = who.get("/crew/signin/me").json()["person"]["id"]
        assert app.owner.delete(f"/crew/signin/people/{ident}").status_code == 200
    page.reload()
    page.wait_for_selector(".home__say")
    page.wait_for_timeout(500)
    assert "Everybody" not in page.inner_text("#page")


@pytest.mark.parametrize("name", ["calendar", "check", "jobs", "mail", "stock"])
def test_a_page_that_could_not_be_opened_comes_when_it_can(app: Joined, browser: Any, name: str) -> None:  # noqa: F811
    """These pages live on while their address changes. The note "No connection" in their place was taken for the page itself, was told where to
    go, and stayed. Only somebody who had been on the page before saw it, because then its code is here already."""
    app.connect()
    page = Seen(app, browser, app.owner).go(f"#/{name}", f"#page .page--{name} > *")
    page.wait_for_timeout(600)
    first = page.evaluate("(name) => document.querySelector(`#page .page--${name}`).firstElementChild.className", name)
    leave(page)
    page.route("**/crew/**", lambda r: r.abort())
    page.evaluate("(name) => { location.hash = '#/' + name; }", name)
    page.locator("#page").get_by_role("button", name="Try again").wait_for()
    page.unroute("**/crew/**")
    page.locator("#page").get_by_role("button", name="Try again").click()
    for _ in range(100):
        now = page.evaluate("(name) => document.querySelector(`#page .page--${name}`)?.firstElementChild?.className", name)
        if now == first:
            break
        page.wait_for_timeout(100)
    assert now == first, (now, page.inner_text("#page")[:200])


def test_a_list_that_comes_while_one_of_it_is_opened_does_not_take_its_strip(app: Joined, browser: Any) -> None:  # noqa: F811
    """The address changes at once, and the browser says so a moment later. A list whose answer came just between the two was drawn as if it
    were the customer: then the customer came in as "the same page again", and a phone had neither the name nor the way back at the top."""
    who = company.live.create("accounts", {"name": "Harbour Cafe"}, "Olga")["id"]
    page = Seen(app, browser, app.owner, 390).go("#/tasks", ".page--tasks")
    page.evaluate(
        """() => { const ask = window.fetch; window.fetch = async (to, how) => { const got = await ask(to, how); if (!String(to).includes('/company/accounts?') || window.free) return got;
          const words = await got.json(); return { ok: true, status: 200, headers: got.headers, json: () => new Promise((ok) => { window.free = () => ok(words); }) }; }; location.hash = '#/customers'; }"""
    )
    page.wait_for_function("() => !!window.free")
    page.wait_for_timeout(300)
    page.evaluate("(id) => { location.hash = '#/customers/' + id; free(); }", who)
    page.wait_for_selector(".page--customers h1:has-text('Harbour Cafe')")
    page.wait_for_timeout(300)
    assert (page.inner_text("#barName"), page.locator("#barBack").is_visible()) == ("Harbour Cafe", True)
