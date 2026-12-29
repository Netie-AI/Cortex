"""The service stops in the middle of a job, by a restart or by a cut, and the job goes on: what is finished stays, what was being done
is begun again and said, a question still waits, and nothing that went out goes out twice."""

from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import jobs
from tests.crew_jobs_model import MONTH_PLAN, Hold, JobsModel, Shop, asks_first, one, step, text_of
from tests.crew_team_fake import call

pytest_plugins = ["tests.test_crew.conftest"]
SAVED = call("ws_write", path="a.md", content="# A\n\nAll of it.\n")
PASS = call("verdict", passed=True, looked="all of it", reasons=[])


@pytest.fixture()
def shops(tmp_path: Path, crew_env: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., Shop]]:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    for name in ("CREW_JOB_TOKENS", "CREW_ROUTINES", "CREW_DMS_SPACE", "CREW_MANY_COMPANIES", "CREW_RESUME_RUNS"):
        monkeypatch.delenv(name, raising=False)
    open_: list[Shop] = []

    def begin() -> Shop:
        open_.append(Shop(tmp_path / "shop"))
        return open_[-1]

    yield begin
    for shop in open_:
        shop.close()


def cut(shop: Shop, how: str) -> None:
    """``restart``: the service is told to stop. ``killed``: the power goes, and what is on the disk at that moment is all there is."""
    if how == "restart":
        shop.restart()
        return
    left = shop.folder.with_name("left")
    shutil.copytree(shop.folder, left, ignore=shutil.ignore_patterns("*.db", "*.db-wal", "*.db-shm"))
    for db in list(shop.folder.rglob("*.db")):  # all that was committed at one moment, as SQLite finds it after a cut. Copied file by file, one of the two at its side can go meanwhile
        dest = left / db.relative_to(shop.folder)
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            with closing(sqlite3.connect(db, timeout=15)) as was, closing(sqlite3.connect(dest, timeout=15)) as now:
                was.backup(now)
        except (OSError, sqlite3.DatabaseError, sqlite3.OperationalError):
            if not db.is_file():
                continue
            raise
    shop.close()
    shop.folder.rename(shop.folder.with_name(f"dead-{len(list(shop.folder.parent.iterdir()))}"))  # a thread of it may still write there
    left.rename(shop.folder)
    shop.open()


def turns(shop: Shop, who: str) -> int:
    """What the helpers of this name were asked. A second one has a number behind the name."""
    return sum(w.startswith(who) for w, _, _ in shop.model.calls)


HOW = pytest.mark.parametrize("how", ["restart", "killed"])


@HOW
def test_while_the_plan_is_written(shops: Any, how: str) -> None:
    shop = shops()
    hold = Hold(json.dumps(MONTH_PLAN))
    shop.model.plans = [hold]
    job = shop.post("", {"goal": "Close November.", "room": shop.chat})
    assert hold.reached.wait(10)
    cut(shop, how)
    got = shop.until(job["id"], "plan")
    assert len(got["steps"]) == 4 and got["can"]["start"] and got["why"] == ""
    # The same with a wish: the plan that was there is still there while it is changed.
    wish = Hold("{}")
    shop.model.plans = [wish]
    shop.post(f"/{job['id']}/change", {"text": "also the Penang branch"})
    assert wish.reached.wait(10)
    cut(shop, how)
    assert shop.get(job["id"])["state"] == "planning" or shop.get(job["id"])["state"] == "plan"
    assert [s["title"] for s in shop.until(job["id"], "plan")["steps"]][-1] == "also the Penang branch"


@HOW
def test_while_a_helper_works(shops: Any, how: str) -> None:
    shop = shops()
    hold = Hold("never said")
    shop.model.turns["Stock checker"] = [[call("ws_read", path="stock.csv"), call("ws_write", path="half.csv", content="product\nTiles\n"), hold]]
    job = shop.start(shop.make())
    assert hold.reached.wait(10)
    shop.until(job["id"], lambda j: one(j, "sales")["state"] == one(j, "late")["state"] == "done")
    before = shop.get(job["id"])
    others = turns(shop, "Sales reader"), turns(shop, "Writer")
    cut(shop, how)
    during = shop.get(job["id"])
    assert during["why"] == "The server restarted. Begun again: What is short." and during["state"] in {"working", "checking"}
    end = shop.until(job["id"], "ready")
    assert (turns(shop, "Sales reader"), turns(shop, "Writer")) == others and one(end, "sales") == one(before, "sales")
    # The same helper went on at its own desk: what it had saved is there, and it is the same try.
    told = text_of(shop.model.said_to("Stock checker")[-1])
    assert "You were stopped before you finished" in told and "half.csv" in told
    assert "half.csv" in {f["name"] for f in one(end, "short")["tries"][0]["files"]} and len(one(end, "short")["tries"]) == 2
    assert end["cost"]["tokens"] > before["cost"]["tokens"] and end["why"] == ""


@HOW
def test_while_the_checker_reads(shops: Any, how: str) -> None:
    shop = shops()
    late = Hold(PASS)
    shop.model.plans, shop.model.turns["Ann"] = [{"title": "Small", "steps": [step("a", "Write A", "Ann", "a.md", "Write it.")]}], [[SAVED, "Done."]]
    shop.model.turns["checker"] = [[call("ws_read", path="a.md"), late]]
    job = shop.start(shop.make("Write it."), "checking")
    assert late.reached.wait(10)
    made = turns(shop, "Ann")
    cut(shop, how)
    end = shop.until(job["id"], "ready")
    assert turns(shop, "Ann") == made and len(one(end, "a")["tries"]) == 1 and one(end, "a")["tries"][0]["check"]["state"] == "passed"


@HOW
def test_between_two_waves(shops: Any, how: str) -> None:
    shop = shops()
    job = shop.run()
    # The moment after the third step and before the fourth, exactly as it stands on the disk.
    db = shop.jobs.db
    with db.db(write=True) as raw:
        raw.execute("DELETE FROM tries WHERE job = ? AND key = 'page'", (job["id"],))
    db.set_step(job["id"], "page", state="waiting", picked=None, files=[], fresh=1, agent="", started_at=None, ended_at=None)
    db.set(job["id"], stage="going", part="steps", words="", checked=None, ended_at=None)
    others, page = [turns(shop, n) for n in ("Stock checker", "Sales reader", "Writer")], turns(shop, "Office Manager")
    cut(shop, how)
    end = shop.until(job["id"], "ready")
    assert [turns(shop, n) for n in ("Stock checker", "Sales reader", "Writer")] == others and turns(shop, "Office Manager") > page
    assert end["result"]["words"].startswith("November is on one page") and end["progress"] == {"done": 4, "all": 4}


@HOW
@pytest.mark.parametrize("part", ["words", "check"])
def test_while_the_end_is_put_together(shops: Any, how: str, part: str) -> None:
    shop = shops()
    hold = Hold("never said" if part == "words" else PASS)
    if part == "words":
        shop.model.ends = [hold]
    else:
        ok = call("verdict", passed=True, looked="the rows", reasons=[])
        shop.model.verdicts = [ok, ok, ok, ok, hold]
    job = shop.start(shop.make())
    assert hold.reached.wait(20)
    seen = shop.get(job["id"])
    assert (seen["state"], seen["now"]) == (("working", "Office Manager is putting it together") if part == "words" else ("checking", "The checker is reading all of it"))
    helpers = [turns(shop, n) for n in ("Stock checker", "Sales reader", "Writer", "Office Manager")]
    cut(shop, how)
    end = shop.until(job["id"], "ready")
    assert [turns(shop, n) for n in ("Stock checker", "Sales reader", "Writer", "Office Manager")] == helpers and end["result"]["check"]["state"] == "passed"


@HOW
def test_while_a_question_waits(shops: Any, how: str) -> None:
    shop = shops()
    job = shop.run("Reply to the open customer questions. If you do not know something, ask me.", lambda j: j["asks"] and one(j, "work")["state"] == "done", room="")
    asked = turns(shop, "Sales reader")
    cut(shop, how)
    got = shop.get(job["id"])
    assert got["state"] == "needs_you" and [a["kind"] for a in got["asks"]] == ["question"] and got["why"] == ""
    assert turns(shop, "Sales reader") == asked  # it waits, and nobody pays for that
    shop.model.turns["Sales reader"] = [[call("ws_write", path="what-is-there.md", content="# There\n\nThe new list counts.\n"), "The new list counts."]]
    res = shop.http.post(f"/crew/questions/{got['asks'][0]['card']['id']}/answer", json={"picks": ["2"]}).json()
    assert res["told"] and res["problem"] == ""
    end = shop.until(job["id"], "ready")
    assert "My answer to" in text_of(shop.model.said_to("Sales reader")[-1]) and len(one(end, "read")["tries"]) == 1


@HOW
def test_while_an_approval_waits(shops: Any, how: str) -> None:
    shop = shops()
    asks_first(shop.crew)
    job = shop.run("What the port charges in 2027. Look up the tariff.", lambda j: j["asks"], room="")
    old = job["asks"][0]["card"]["id"]
    shop.model.turns["Sales reader"] = [[call("web_fetch", url="https://port.example/tariff-2027"), call("ws_write", path="what-is-there.md", content="# Tariff\n\nRM 720\n"), "RM 720 for a container."]]
    really = Shop.open

    def and_ask(self: Shop) -> None:
        really(self)
        asks_first(self.crew)

    Shop.open = and_ask  # type: ignore[method-assign]
    try:
        cut(shop, how)
    finally:
        Shop.open = really  # type: ignore[method-assign]
    # Nobody listens to the old card any more, so it is gone, and the helper asks again.
    new = shop.until(job["id"], lambda j: j["asks"] and j["asks"][0]["card"]["id"] != old)
    assert shop.crew.store.get_confirm(old)["status"] == "denied" and len(new["asks"]) == 1
    shop.http.post(f"/crew/confirms/{new['asks'][0]['card']['id']}", json={"approved": True})
    assert shop.until(job["id"], "ready")


@HOW
def test_a_helper_still_has_the_tools_that_it_took_out(shops: Any, how: str) -> None:
    shop, hold = shops(), Hold(SAVED)
    shop.model.plans = [{"title": "Small", "steps": [step("a", "Write A", "Ann", "a.md", "Read sales.csv. Write it.")]}]
    shop.model.turns = {"Ann": [[call("find_records", kind="accounts"), hold], [SAVED, "It is written."]]}
    job = shop.start(shop.make("Write A.", files=[{"name": "sales.csv", "path": "sales.csv"}]))
    assert hold.reached.wait(15)
    cut(shop, how)
    shop.until(job["id"], "ready")
    turns = [{t["function"]["name"] for t in more["tools"]} for who, _, more in shop.model.calls if who == "Ann"]
    assert "find_records" not in turns[0] and "find_records" in turns[2] and len(turns) == 4


def test_what_waits_for_a_person_stands_as_it_stood(shops: Any) -> None:
    shop = shops()
    plan = shop.make()
    ready = shop.run("The safety sheet for the store.", room="")
    done = shop.run("A list of rooms.", room="")
    shop.post(f"/{done['id']}/accept")
    # Two steps side by side. The job needs the person as soon as one of them does, while the other may still be in its check.
    unsure = shop.run("New prices. I am not sure about them.", lambda j: [s["state"] for s in j["steps"]].count("needs_you") == 2, room="")
    broken = shop.run("Read the old invoices. They may break.", "failed", room="")
    stopped = shop.make("A list of suppliers.", room="")
    shop.post(f"/{stopped['id']}/stop")
    ids = [j["id"] for j in (plan, ready, done, unsure, broken, stopped)]
    before, calls = [shop.get(i) for i in ids], len(shop.model.calls)
    assert [j["state"] for j in before] == ["plan", "ready", "done", "needs_you", "failed", "stopped"]
    shop.restart()
    assert [shop.get(i) for i in ids] == before and len(shop.model.calls) == calls


def test_a_step_that_the_server_dies_in_again_and_again_is_not_begun_for_ever(shops: Any) -> None:
    shop = shops()
    shop.model.plans = [{"title": "Small", "steps": [step("a", "Write A", "Ann", "a.md", "Write it.")]}]
    holds = [Hold("never said") for _ in range(4)]
    shop.model.turns["Ann"] = [[h] for h in holds]
    job = shop.start(shop.make("Write it."))
    for hold in holds[:3]:
        assert hold.reached.wait(10)
        shop.restart()
    got = shop.until(job["id"], "failed")
    assert one(got, "a")["why"] == jobs.RESTARTED_TOO_OFTEN and not holds[3].reached.is_set()
    shop.model.turns["Ann"] = [[SAVED, "Done."]]
    shop.post(f"/{job['id']}/steps/a/again")
    assert shop.until(job["id"], "ready")


def test_when_nothing_may_go_on_by_itself_the_job_says_so_and_start_goes_on(shops: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    shop = shops()
    hold = Hold("never said")
    shop.model.turns["Stock checker"] = [[hold]]
    job = shop.start(shop.make())
    assert hold.reached.wait(10)
    monkeypatch.setenv("CREW_RESUME_RUNS", "0")
    shop.restart()
    got = shop.until(job["id"], "stopped")
    assert got["why"] == "The server restarted, so this stopped. Press Start to go on." and got["can"]["start"]
    assert shop.start(got, "ready")["progress"] == {"done": 4, "all": 4}


@HOW
def test_what_may_have_gone_out_is_said_and_not_done_again(shops: Any, how: str) -> None:
    """A task is being written into the record when the service stops. Nobody knows if it is there, so the job says so."""
    shop = shops()
    shop.model.plans = [{"title": "Small", "steps": [step("a", "Write A", "Ann", "a.md", "Write it.")]}]
    task, begun, ran = call("add_task", title="Call Harbour Lane"), asyncio.Event(), []

    def hold_it(crew: Any) -> None:
        really = crew.runtime._execute_tool

        async def run(ctx: Any, row: Any, tc: Any, **kw: Any) -> str:
            if tc.name == "add_task":
                ran.append(tc.args)
                begun.set()
                await asyncio.sleep(3600)
            return await really(ctx, row, tc, **kw)

        crew.runtime._execute_tool = run

    hold_it(shop.crew)
    shop.model.turns["Ann"] = [[task, SAVED, "Done."], [task, SAVED, "Done, but look whether the task is there."]]
    job = shop.start(shop.make("Write it.", room=""))
    shop.until(job["id"], lambda _j: begun.is_set())
    cut(shop, how)
    assert "I may have already done this before I was restarted: add task (Call Harbour Lane)" in shop.get(job["id"])["why"]
    shop.until(job["id"], "ready")
    assert len(ran) == 1 and "NOT RUN AGAIN" in text_of(shop.model.said_to("Ann")[-1])


def test_the_model_is_only_a_script() -> None:
    """These tests say something only when the script is the same after the restart as before it."""
    assert JobsModel().slow == 0
