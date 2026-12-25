"""Nothing hangs. A stop can get lost: in Python 3.11 ``asyncio.wait_for`` gives its result and forgets that it was cancelled, when both
come at the same moment. Here it always does, so no test needs luck. And a job that stands still for whatever reason goes on by itself."""

from __future__ import annotations

import asyncio
import time
import weakref
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.crew_jobs_model import Hold, Shop, asks_first, step
from tests.crew_team_fake import call

pytest_plugins = ["tests.test_crew.conftest"]
SAVED = call("ws_write", path="a.md", content="# A\n\nAll of it.\n")
SMALL = {"title": "Small", "steps": [step("a", "Write A", "Ann", "a.md", "Write it.")]}


@pytest.fixture()
def shop(tmp_path: Path, crew_env: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[Shop]:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    for name in ("CREW_JOB_TOKENS", "CREW_ROUTINES", "CREW_DMS_SPACE", "CREW_MANY_COMPANIES"):
        monkeypatch.delenv(name, raising=False)
    here = Shop(tmp_path)
    yield here
    here.close()


@pytest.fixture()
def forgetful(monkeypatch: pytest.MonkeyPatch) -> None:
    """``asyncio.wait_for`` as Python 3.11 has it on a bad day: the first cancel of every task that waits in it is lost."""
    lost: weakref.WeakSet[asyncio.Task[Any]] = weakref.WeakSet()

    async def wait_for(aw: Any, timeout: float | None = None) -> Any:
        inner, me = asyncio.ensure_future(aw), asyncio.current_task()
        try:
            done, _ = await asyncio.wait({inner}, timeout=timeout)
        except asyncio.CancelledError:
            inner.cancel()
            if me is None or me in lost:
                raise
            lost.add(me)
            me.uncancel()
            raise TimeoutError from None  # nobody would know that it was told to stop
        if not done:
            inner.cancel()
            raise TimeoutError
        return inner.result()

    monkeypatch.setattr(asyncio, "wait_for", wait_for)


def on_loop(shop: Shop, do: Any) -> Any:
    """Done by the server itself, in one go."""
    return shop.http.portal.call(do)


def over(job: dict[str, Any]) -> bool:
    return job["state"] in {"ready", "needs_you", "failed", "stopped"}


def free(shop: Shop, job: dict[str, Any], seconds: float = 5) -> bool:
    """Whether nobody holds the room of this job any more."""
    end = time.monotonic() + seconds
    while shop.crew.runtime._space_run.get(job["room"]):
        if time.monotonic() > end:
            return False
        time.sleep(0.02)
    return True


def test_a_stop_that_gets_lost_does_not_keep_the_room(shop: Shop, forgetful: None) -> None:
    job = shop.make()
    assert free(shop, job), "the run that wrote the plan is still there"
    assert [r["status"] for r in shop.crew.store.list_runs(job["room"])] == ["done"]
    assert shop.start(job, "ready")["progress"] == {"done": 4, "all": 4}
    assert free(shop, job) and {r["status"] for r in shop.crew.store.list_runs(job["room"])} == {"done"}


def test_who_does_not_hear_a_stop_is_told_again_and_nobody_waits_for_ever(caplog: pytest.LogCaptureFixture) -> None:
    from CortexOS.crew.runtime import end_tasks

    told: list[str] = []

    async def deaf(name: str, times: int) -> None:
        """Hears a stop only after it was told so many times before."""
        while True:
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                told.append(name)
                if told.count(name) > times or name in done:
                    raise

    async def broken() -> None:
        raise ValueError("of no interest any more")

    done: set[str] = set()

    async def all_of_it() -> None:
        some = [asyncio.create_task(x) for x in (deaf("good", 0), deaf("hard", 2), broken())]
        await asyncio.sleep(0)
        assert await end_tasks([*some, *some]) is False and all(t.done() for t in some)
        assert (told.count("good"), told.count("hard")) == (1, 3)
        never = asyncio.create_task(deaf("never", 1000))
        await asyncio.sleep(0)
        assert await end_tasks([never], within=1.5) is False and not never.done()
        assert "1 task(s) did not end" in caplog.text
        # Whoever waits for them can be stopped too. They are still all told, and then it is said.
        last = asyncio.create_task(deaf("last", 1))
        await asyncio.sleep(0)
        waits = asyncio.create_task(end_tasks([last]))
        await asyncio.sleep(0.1)
        waits.cancel()
        assert await waits is True and last.done()
        done.add("never")

    asyncio.run(all_of_it())


def test_start_does_not_wait_for_a_run_that_is_still_ending(shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    """The run that wrote the plan takes its time to put its things away, for as long as this test needs."""
    from CortexOS.crew import runtime

    really, slow, busy = runtime.end_tasks, [True], []

    async def end_tasks(tasks: Any, **how: Any) -> bool:
        told = await really(tasks, **how)
        while slow[0]:
            busy.append(1)
            await asyncio.sleep(0.01)
        return told

    monkeypatch.setattr(runtime, "end_tasks", end_tasks)
    shop.model.plans, hold = [SMALL], Hold(SAVED)
    shop.model.turns = {"Ann": [[hold, "A is written."]]}
    try:
        job = shop.make("Write A.")
        assert busy and len(shop.crew.store.list_runs(job["room"])) == 1
        shop.post(f"/{job['id']}/start", {"seal": job["seal"]})
        assert hold.reached.wait(5), "nobody began the step"
        assert [r["status"] for r in shop.crew.store.list_runs(job["room"])] == ["running", "running"]
    finally:
        slow[0] = False
        hold.go()
    got = shop.until(job["id"], "ready")
    assert free(shop, job) and {r["status"] for r in shop.crew.store.list_runs(job["room"])} == {"done"}
    counted = shop.jobs.db.job(job["id"])["tokens"]
    assert got["cost"]["tokens"] == counted == sum(r["stats"]["prompt_tokens"] + r["stats"]["completion_tokens"] for r in shop.crew.store.list_runs(job["room"]))


def test_stop_and_start_at_the_same_moment_leave_nobody_waiting(shop: Shop) -> None:
    shop.model.plans, hold = [SMALL], Hold(SAVED)
    shop.model.turns = {"Ann": [[hold, "A is written."], [SAVED, "A is written."]]}
    job = shop.make("Write A.")
    shop.post(f"/{job['id']}/start", {"seal": job["seal"]})
    assert hold.reached.wait(5)

    def both() -> None:  # one after the other, with nothing of the loop in between
        from CortexOS.crew.netie_brain import Person

        me = Person("owner", "Owner")
        shop.jobs.stop(shop.jobs.db.job(job["id"]), me)
        shop.jobs.start(shop.jobs.db.job(job["id"]), me, job["seal"])

    on_loop(shop, both)
    got = shop.until(job["id"], "ready")
    assert got["steps"][0]["state"] == "done" and [t["state"] for t in shop.jobs.db.tries(job["id"])["a"]] == ["done"]


@pytest.fixture()
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whoever looks after the jobs looks all the time, and loses patience soon."""
    from CortexOS.crew import jobs

    monkeypatch.setattr(jobs, "WATCH_S", 0.05)
    monkeypatch.setattr(jobs, "STILL_S", 0.6)


@pytest.mark.parametrize("how", ["lost", "gone", "deaf"])
def test_a_job_that_stands_still_goes_on_by_itself(quick: None, shop: Shop, how: str) -> None:
    """``lost``: nobody knows of the run any more. ``gone``: it ended and did not say so. ``deaf``: it is there, and nobody in it reads
    what the helpers report."""
    shop.model.plans, hold = [SMALL], Hold(SAVED)
    shop.model.turns = {"Ann": [[hold, "A is written."], [SAVED, "A is written."]]}
    job = shop.make("Write A.")
    shop.post(f"/{job['id']}/start", {"seal": job["seal"]})
    assert hold.reached.wait(5)
    run = shop.jobs.runs[job["id"]]

    def hurt() -> None:
        if how == "lost":
            del shop.jobs.runs[job["id"]]
        elif how == "gone":
            shop.crew.runtime._runs[run.number].led = None
            shop.crew.runtime.cancel_run(run.number)
        else:
            run.aside[0].cancel()
            hold.go()

    on_loop(shop, hurt)
    got = shop.until(job["id"], "ready", seconds=15)
    assert got["steps"][0]["state"] == "done" and shop.jobs.runs.get(job["id"]) is not run
    assert len(shop.jobs.db.tries(job["id"])["a"]) == 1  # the same helper went on with the same try
    assert shop.jobs.db.step(job["id"], "a")["restarts"] == 1 and got["cost"]["tokens"] >= 4 * 760


def test_a_job_that_stands_still_again_and_again_is_stopped_and_says_so(quick: None, shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import jobs

    shop.model.plans = [SMALL]
    job = shop.make("Write A.")
    begun: list[str] = []
    with monkeypatch.context() as broken:
        broken.setattr(shop.crew.runtime, "start_led", lambda room, led, run_id="": begun.append(room) or "no such run")
        shop.post(f"/{job['id']}/start", {"seal": job["seal"]})
        got = shop.until(job["id"], "stopped", seconds=15)
    assert got["why"] == jobs.STOOD_STILL and got["can"]["start"] and len(begun) == 1 + jobs.MOST_RESTARTS
    shop.post(f"/{job['id']}/start", {"seal": job["seal"]})
    assert shop.until(job["id"], "ready")["why"] == ""


def test_what_waits_for_a_person_is_left_alone(quick: None, shop: Shop) -> None:
    """A question, an approval and a job at rest stand as long as the person likes."""
    asks_first(shop.crew)
    shop.model.plans = [{"title": "Three", "steps": [step("a", "Ask", "Ann", "a.md", "Ask."), step("b", "Open a page", "Ben", "b.md", "Open it."), step("c", "Break", "Cleo", "c.md", "Break.")]}]
    from CortexOS.crew.llm import LLMError

    shop.model.turns = {
        "Ann": [[call("ask_person", question="Which one?", options=[{"label": "This"}, {"label": "That"}]), "I asked."], [SAVED, "A is written."]],
        "Ben": [[call("web_fetch", url="https://port.example/"), call("ws_write", path="b.md", content="# B\n\nAll.\n"), "B is written."]],
        "Cleo": [[LLMError("503 the model is gone")]],
    }  # fmt: skip
    job = shop.make("Three things.")
    shop.start(job, "needs_you")
    run = shop.jobs.runs[job["id"]]
    end = time.monotonic() + 10
    while len(shop.get(job["id"])["asks"]) < 2 and time.monotonic() < end:
        time.sleep(0.05)
    time.sleep(1.5)
    got = shop.get(job["id"])
    assert sorted(a["kind"] for a in got["asks"]) == ["approval", "question"]
    assert shop.jobs.runs[job["id"]] is run and {s["key"]: s["state"] for s in got["steps"]}["c"] == "failed"
    assert {s["restarts"] for s in shop.jobs.db.steps(job["id"])} == {0}


def test_a_step_whose_source_is_made_again_while_it_works_begins_again_with_it(shop: Shop) -> None:
    """The helper that was put aside for it is the same that goes on afterwards."""
    shop.model.plans = [{"title": "Two", "steps": [step("a", "Write A", "Ann", "a.md", "Write it."), step("b", "Write B", "Ben", "b.md", "Read a.md and write B.", ["a"])]}]
    hold, b = Hold(SAVED), call("ws_write", path="b.md", content="# B\n\nAll.\n")
    shop.model.turns = {"Ann": [[SAVED, "A is written."], [SAVED, "A is written again."]], "Ben": [[hold], [b, "B is written."]]}
    job = shop.make("Write A, then B.")
    shop.post(f"/{job['id']}/start", {"seal": job["seal"]})
    assert hold.reached.wait(10)
    shop.post(f"/{job['id']}/steps/a/again")
    got = shop.until(job["id"], over)
    assert {s["key"]: (s["state"], s["why"]) for s in got["steps"]} == {"a": ("done", ""), "b": ("done", "")}
    assert "a.md" in str(shop.model.said_to("Ben")[-1])


def test_a_late_report_is_not_the_answer_to_the_next_brief(shop: Shop) -> None:
    """It was stopped, and what it still sends belongs to the work before that."""
    shop.model.plans, hold = [SMALL], Hold(SAVED)
    shop.model.turns = {"Ann": [["Nothing yet."], [hold, "A is written."]]}
    job = shop.make("Write A.")
    shop.post(f"/{job['id']}/start", {"seal": job["seal"]})
    assert hold.reached.wait(10)  # sent back once: its first answer had no file
    run = shop.jobs.runs[job["id"]]
    ann = shop.jobs.db.step(job["id"], "a")["agent"]
    from CortexOS.crew import a2a

    def late() -> None:
        row, ctx = shop.crew.store.get_agent(ann), run.ctx
        shop.crew.runtime._deliver_a2a(ctx, row, "Manager", "An old word.", kind=a2a.REPORT)

    before = shop.get(job["id"])["steps"][0]["tries"]
    on_loop(shop, lambda: run.drop("a"))
    on_loop(shop, late)
    on_loop(shop, lambda: shop.jobs.db.set_step(job["id"], "a", state="waiting"))
    on_loop(shop, run.nudge.set)
    hold.go()
    got = shop.until(job["id"], over)
    assert got["state"] == "ready" and len(before) == 2 and "An old word." not in str(got["steps"])
