"""The pages of Jobs on the real engine: only the AI model is a script (``tests/crew_jobs_model.py``).

``test_crew_jobs_ui.py`` looks at every corner of the pages with jobs that are made up. Here a person goes the whole way on
what is really there: a goal, a plan, helpers that open and save files, a checker, a question, a yes, comments, the end.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from CortexOS.crew.llm import LLMError
from tests import crew_whole
from tests.crew_jobs_fake import wrong
from tests.crew_jobs_model import Hold, JobsModel, asks_first, office
from tests.crew_team_fake import call
from tests.test_crew_jobs_ui import (  # noqa: F401 - browser is a fixture
    PHONE,
    Screen,
    browser,
    words,
)

pytest.importorskip("playwright.sync_api")


class Real(crew_whole.Whole):
    """The whole app without sign-in, with the helpers of a small shop."""

    model: JobsModel

    def __init__(self, folder: Path, patch: pytest.MonkeyPatch) -> None:
        patch.setattr(crew_whole, "Model", lambda: JobsModel(0.0))
        super().__init__(folder, patch, CREW_JOB_TOKENS="", CREW_EDITION="business")
        asks_first(self.app.state.crew)
        self.chat = office(self.app.state.crew)
        self.jobs, self.made = None, SimpleNamespace()
        self._served = self.serve()
        self.base = self._served.__enter__()
        self.owner = self.client()  # type: ignore[assignment]

    def ask(self, path: str = "", json: Any = None) -> Any:
        res = self.owner.get(f"/crew/jobs{path}") if json is None else self.owner.post(f"/crew/jobs{path}", json=json)
        assert res.status_code == 200, res.text
        return res.json()

    def until(self, job: str, *states: str) -> dict[str, Any]:
        end = time.monotonic() + 20
        while time.monotonic() < end:
            got: dict[str, Any] = self.ask(f"/{job}")
            if got["state"] in states:
                assert wrong(got) == []
                return got
            time.sleep(0.02)
        raise AssertionError(f"it stayed at {got['state']}: {got['why']}")

    def plan(self, goal: str, **more: Any) -> dict[str, Any]:
        made = self.ask(json={"goal": goal, "mode": "team", "files": [], "room": "", "about": "", "start": False, **more})
        return self.until(made["id"], "plan")

    def run(self, goal: str, *states: str, **more: Any) -> dict[str, Any]:
        job = self.plan(goal, **more)
        self.ask(f"/{job['id']}/start", {"seal": job["seal"]})
        return self.until(job["id"], *states)

    def stop(self) -> None:
        self._served.__exit__(None, None, None)
        self.close()


@pytest.fixture(scope="module")
def real(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Real]:
    with pytest.MonkeyPatch.context() as patch:
        made = Real(tmp_path_factory.mktemp("real"), patch)
        yield made
        made.stop()


@pytest.fixture
def open_(real: Real, browser: Any) -> Iterator[Callable[..., Screen]]:  # noqa: F811
    made: list[Screen] = []

    def one(**more: Any) -> Screen:
        made.append(Screen(real, browser, who=SimpleNamespace(cookies=SimpleNamespace(jar=[])), **more))  # type: ignore[arg-type]
        made[-1].window.set_default_timeout(20000)
        return made[-1]

    yield one
    for s in made:
        s.window.close()
    assert not [w for s in made if not s.may_fail for w in s.wrong]


def test_a_goal_goes_from_the_box_to_the_yes(real: Real, open_: Any) -> None:
    s = open_(size=PHONE)
    page = s.go("jobs", ".jb-box")
    page.fill('[data-k="jb-goal"]', "Write down what we know about the new shop")
    page.set_input_files('.jb-box input[type="file"]', [{"name": "shop.csv", "mimeType": "text/csv", "buffer": b"what,when\nkeys,Monday\npaint,Friday\n"}])
    page.tap(".jb-box .btn--main")
    page.wait_for_selector(".jb-st__t")
    job = page.evaluate("location.hash").split("/")[2]
    assert s.texts(".jb-st__t") == ["Read what is there", "Work it out", "Write it on one page"] and real.ask(f"/{job}")["state"] == "plan"
    # one step by hand, one in words
    page.tap("text=Write it on one page")
    page.fill('[data-k="ed-title"]', "One page for Mei")
    page.tap('[data-k="ed-done"]')
    page.wait_for_selector(".jb-st__t:has-text('One page for Mei')")
    page.fill('[data-k="jb-change"]', "Also ask the Penang branch")
    page.press('[data-k="jb-change"]', "Enter")
    s.until("() => document.querySelectorAll('.jb-st').length === 4 && !document.querySelector('.jb-start').disabled")
    assert "Also ask the Penang branch" in s.texts(".jb-st__t") and real.ask(f"/{job}")["state"] == "plan"
    page.tap(".jb-start")
    page.wait_for_selector('.jb-foot[data-mode="accept"]')
    got = real.until(job, "ready")
    assert [x["state"] for x in got["steps"]] == ["done"] * 4 and page.locator('.jb-row[data-st="done"]').count() == 4
    page.wait_for_selector(".jb-text h3:has-text('One page')")  # the file that came out, big enough to judge
    assert "Checked" in page.inner_text(".jb-seen") and "Nothing was sent, and nothing was ordered." in page.inner_text(".jb-words")
    page.tap(".jb-row[data-key='work'] .jb-row__t")
    page.wait_for_selector(".jb-panel:not([hidden]) .jb-did li")
    assert "shop.csv" in page.inner_text(".jb-did"), "what the helper did is told in words"
    page.tap("#barBack")
    page.tap('[data-k="jb-yes"]')
    page.wait_for_selector('.jb-foot[data-mode="then"]')
    assert real.ask(f"/{job}")["state"] == "done"


def test_a_comment_runs_only_the_step_it_is_about(real: Real, open_: Any) -> None:
    job = real.run("A page about our opening hours", "ready")
    before = [x["ended_at"] for x in job["steps"][:2]]
    s = open_()
    page = s.go(f"jobs/{job['id']}", ".jb-text p")
    page.click(".jb-text p >> nth=0")
    page.click('[data-k="jb-say"]:has-text("Comment here")')
    page.keyboard.type("Say Sunday too")
    page.keyboard.press("Enter")
    page.click('[data-k="jb-send"]')
    page.wait_for_selector(".jb-told:has-text('Sent. 1 step runs again, the rest stays.')")
    page.wait_for_selector('.jb-foot[data-mode="accept"]')
    page.wait_for_selector(".jb-text:has-text('Changed:')")  # the new file stands there by itself
    after = real.until(job["id"], "ready")
    assert [len(x["tries"]) for x in after["steps"]] == [1, 1, 2] and [x["ended_at"] for x in after["steps"][:2]] == before
    assert after["steps"][2]["notes"][0]["done"]
    page.click(".jb-row[data-key='page'] .jb-row__t")
    page.wait_for_selector(".jb-said:has-text('Say Sunday too')")
    assert "Version 1" in page.inner_text(".jb-past") and "Use this one" in page.inner_text(".jb-past")


def press(real: Real, page: Any, job: str, button: str) -> int:
    """Presses this until nothing of the job waits for it any more. How often it was pressed."""
    end, times = time.monotonic() + 30, 0
    while time.monotonic() < end and real.ask(f"/{job}")["state"] not in {"ready", "done"}:
        if page.locator(button).count():
            times += 1
            with page.expect_response(lambda r: r.request.method == "POST"):
                page.click(f"{button} >> nth=0")
        page.wait_for_timeout(250)
    return times


def test_a_question_and_a_yes(real: Real, open_: Any) -> None:
    job = real.run("Answer the open questions, and ask me when you do not know", "needs_you")
    s = open_()
    page = s.go(f"jobs/{job['id']}", ".jb-ask .choice")
    assert "Which price list counts for Harbour Lane?" in page.inner_text(".jb-ask") and page.inner_text(".jb-lead").startswith("Needs you")
    assert press(real, page, job["id"], ".jb-ask .choice") >= 1
    page.wait_for_selector('.jb-foot[data-mode="accept"]')
    job = real.run("What the port charges. Look up the tariff", "needs_you")
    page = s.go(f"jobs/{job['id']}", ".jb-ask .btn")
    assert words(s.texts(".jb-ask__w")) == ["Sales reader Read what is there"], "one thing is asked once, with who asks and for which step"
    assert "wants to open this web page" in page.inner_text(".jb-ask") and "https://port.example/tariff-2027" in page.inner_text(".jb-ask")
    assert page.locator(".btn--main:visible").all_inner_texts() == ["Allow"]
    assert press(real, page, job["id"], ".jb-ask button:text-is('Allow')") == 1
    page.wait_for_selector('.jb-foot[data-mode="accept"]')


def test_two_helpers_that_each_need_a_yes_are_both_shown(real: Real, open_: Any) -> None:
    """Two pages are two things to allow. Nobody waits for a yes that is not on the page."""
    for who, out, url in (("Sales reader", "what-is-there.md", "https://port.example/klang"), ("Stock checker", "worked-out.csv", "https://port.example/penang")):
        real.model.turns[who] = [[call("web_fetch", url=url), call("ws_write", path=out, content="port,what\nboth,read\n"), "It is written down."]]
    job = real.run("What two ports charge", "needs_you")
    end = time.monotonic() + 15
    while time.monotonic() < end and len(real.ask(f"/{job['id']}")["asks"]) < 2:
        time.sleep(0.05)
    s = open_()
    page = s.go(f"jobs/{job['id']}", ".jb-ask .btn")
    assert words(s.texts(".jb-ask__w")) == ["Sales reader Read what is there", "Stock checker Work it out"]
    assert ["klang" in x or "penang" in x for x in s.texts(".jb-ask")] == [True, True] and page.locator(".btn--main:visible").all_inner_texts() == ["Allow"], "one of them is green"
    assert press(real, page, job["id"], ".jb-ask button:text-is('Allow')") == 2
    page.wait_for_selector('.jb-foot[data-mode="accept"]')


def test_what_the_checker_doubts_is_settled(real: Real, open_: Any) -> None:
    job = real.run("New prices. I am not sure about them", "needs_you")
    end = time.monotonic() + 10
    while time.monotonic() < end and sum(x["state"] == "needs_you" for x in real.ask(f"/{job['id']}")["steps"]) < 2:
        time.sleep(0.05)
    s = open_()
    page = s.go(f"jobs/{job['id']}", ".jb-odd")
    assert words(s.texts(".jb-odd__s")) == ["Read what is there what-is-there.md", "Work it out worked-out.csv"]
    page.click(".jb-odd__s button:has-text('worked-out.csv')")
    page.wait_for_selector(".jb-table th:has-text('Where it stands')")
    assert press(real, page, job["id"], ".jb-odd button:has-text('It is fine')") >= 3
    assert page.locator(".jb-odd").count() == 0


def test_what_broke_off_is_tried_again_and_a_stopped_job_goes_on(real: Real, open_: Any) -> None:
    real.model.turns = {"Sales reader": [[LLMError("503 the model is gone")]]}
    job = real.run("A list of all shelves", "failed")
    s = open_()
    page = s.go("jobs")
    page.click(f'[data-k="do{job["id"]}"]:has-text("Try again")')
    real.until(job["id"], "ready")
    # stopped in the middle, by hand
    hold = Hold("Reading it.")
    real.model.turns = {"Sales reader": [[hold]]}
    job = real.plan("A list of all doors")
    page = s.go(f"jobs/{job['id']}", ".jb-start:not([disabled])")
    page.click(".jb-start")
    assert hold.reached.wait(10)
    page.click(".jb-head .btn:has-text('Stop')")
    page.wait_for_selector('[data-k="jb-again"]:has-text("Go on")')
    assert real.ask(f"/{job['id']}")["state"] == "stopped"
    hold.go()
    page.click('[data-k="jb-again"]')
    page.wait_for_selector('.jb-foot[data-mode="accept"]')
    real.until(job["id"], "ready")


def test_a_race_ends_with_one_and_another_can_be_used(real: Real, open_: Any) -> None:
    s = open_()
    page = s.go("jobs", ".jb-box")
    page.fill('[data-k="jb-goal"]', "One line for the shop window")
    page.click('.jb-seg button[value="race"]')
    page.click(".jb-box .btn--main")
    page.wait_for_selector(".jb-start:not([disabled])")
    assert "A few try it, each its own way. The best is picked." in page.inner_text(".jb-st") and page.locator(".jb-add").count() == 0
    page.click(".jb-start")
    page.wait_for_selector(".jb-try.is-picked")
    page.wait_for_selector('.jb-foot[data-mode="accept"]')
    names = page.locator(".jb-try header b").all_inner_texts()
    assert names == ["Quick", "Careful", "Clear"] and page.inner_text(".jb-race__w").startswith("Careful was picked. It says what happens in the shop")
    page.click('[data-k="use1"]')
    page.wait_for_selector(".jb-try:first-child.is-picked")
    page.wait_for_selector(".jb-text:has-text('Floors that stay. Prices that do too.')")


def test_a_plan_somebody_else_changed_and_one_that_is_refused(real: Real, open_: Any) -> None:
    job = real.plan("Compare three phone plans")
    s = open_()
    s.may_fail = True
    page = s.go(f"jobs/{job['id']}", ".jb-start:not([disabled])")
    page.evaluate("() => { window.EventSource = class { addEventListener() {} close() {} }; }")
    page.click("text=Write it on one page")
    page.fill('[data-k="ed-out"]', "what-is-there.md")  # the file of another step
    page.click('[data-k="ed-done"]')
    page.wait_for_selector(".jb-st--open .err:not(:empty)")
    assert page.inner_text(".jb-st--open .err") == 'Two steps make "what-is-there.md". Each step makes a file of its own.'
    page.keyboard.press("Escape")
    page.wait_for_selector(".jb-st__t:has-text('Write it on one page')")
    steps = [{**{k: x[k] for k in ("key", "title", "brief", "who", "needs", "out")}, "title": "Changed by Mei" if x["key"] == "page" else x["title"]} for x in job["steps"]]
    assert real.owner.put(f"/crew/jobs/{job['id']}/steps", json={"seal": job["seal"], "steps": steps}).status_code == 200
    page.click(".jb-start")
    page.wait_for_selector(".jb-st__t:has-text('Changed by Mei')")
    assert real.ask(f"/{job['id']}")["state"] in {"plan", "working", "checking", "ready"}
