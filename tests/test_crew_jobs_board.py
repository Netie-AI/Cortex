"""The board: all that is in flight in one list, quick with 200 jobs too, the next thing that needs a person, and the files of a job over the
very routes the pages use."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.crew_jobs_fake import wrong
from tests.crew_jobs_model import MONTH_PLAN, SALES, STOCK, Shop, step, text_of
from tests.crew_team_fake import call, spawn

pytest_plugins = ["tests.test_crew.conftest"]
SAVED = call("ws_write", path="a.md", content="# A\n\nAll of it.\n")


@pytest.fixture()
def shop(tmp_path: Path, crew_env: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[Shop]:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    for name in ("CREW_JOB_TOKENS", "CREW_ROUTINES", "CREW_DMS_SPACE", "CREW_MANY_COMPANIES"):
        monkeypatch.delenv(name, raising=False)
    here = Shop(tmp_path)
    yield here
    here.close()


def test_two_hundred_jobs_are_there_in_a_tenth_of_a_second(shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    """With their steps, tries, checks and all their helpers did: what stands on the disk after some months of work."""
    from CortexOS.crew.netie_brain import Person

    monkeypatch.setattr("CortexOS.crew.jobs.WATCH_S", 3600.0)  # 40 of them are said to run and nobody runs them: the watch would begin them while they are read
    jobs, me, stages = shop.jobs, Person("person", "person"), ["done", "going", "ready", "stopped", "plan"]
    good = {"state": "passed", "by": {"id": "x", "name": "Checker"}, "looked": "3 figures, 1 file", "reasons": [], "at": "2026-12-25T01:00:00+00:00"}
    for n in range(200):
        job = jobs.make(me, goal=f"Goal number {n}", title=f"Job {n}", steps=[dict(s) for s in MONTH_PLAN["steps"]], chat=shop.chat, helper="Office Manager")
        for s in jobs.db.steps(job["id"]) if stages[n % 5] != "plan" else []:
            for k in range(2):
                agent = shop.crew.store.upsert_agent(job["room"], f"{s['key']}{k}")["id"]
                one = jobs.db.open_try(job["id"], s["key"], s["who"], agent)
                for _ in range(8):
                    shop.crew.store.add_message(job["room"], "tool", "x" * 500, agent_id=agent, meta={"tool": "ws_read", "args": {"path": "stock.csv"}})
                jobs.db.set_try(job["id"], s["key"], one, state="done", words="w" * 300, checked=good)
            jobs.db.set_step(job["id"], s["key"], state="done", picked=2)
        if stages[n % 5] != "plan":
            jobs.db.set(job["id"], stage=stages[n % 5], words="It is done.", checked=good)
    took = []
    for _ in range(15):  # other work on this machine can only make it slower, so the best one counts
        began = time.perf_counter()
        got = jobs.board.listing(me)
        took.append(time.perf_counter() - began)
    assert len(got["jobs"]) == 200 and sum(got["counts"].values()) == 200 and min(took) < 0.1, sorted(took)[:3]
    seen = shop.get()
    assert [j["id"] for j in seen["jobs"]] == [j["id"] for j in got["jobs"]] and not [w for j in seen["jobs"] for w in wrong(j, card=True)]
    assert {s["did_total"] for j in seen["jobs"] if j["state"] != "plan" for s in j["steps"]} == {16}


def test_campaigns_videos_and_teams_stand_on_the_same_board(shop: Shop) -> None:
    from CortexOS.crew import trail

    trails = trail.current()
    campaign = trails.open("campaign", "November was our best month", "Olga", [("figures", "Get the figures", "dms"), ("message", "Pick the message", "crew"), ("slides", "Make the slides", "deck")], room="")
    trails.move(campaign, "figures", "done")
    trails.move(campaign, "message", "needs_you", note="Pick one of three")
    video = trails.open("video", "The shop in twenty seconds", "Olga", [("video", "Make the video", "video")], room="")
    trails.move(video, "video", "failed", note="The recorder is not there")
    trails.open("deck", "Only slides", "Olga", [("slides", "Make the slides", "deck")], room="")  # one thing that one helper made is no job

    shop.model.lead = [[spawn("Reader", "Read sales.csv.\nSave: read.md", "read.md"), spawn("Counter", "Read stock.csv.\nSave: count.md", "count.md")], call("wait_for_replies"), "Both are back."]
    shop.model.turns = {"Reader": [["I have read it."]], "Counter": [["I have counted it."]]}
    said = shop.http.post(f"/crew/bots/{shop.chat}/chat", json={"text": "Look at both files"})
    said = said if said.status_code != 405 else shop.http.post(f"/crew/spaces/{shop.chat}/messages", json={"text": "Look at both files"})
    assert said.status_code < 300, said.text
    end = time.monotonic() + 20
    while not [j for j in shop.get()["jobs"] if j["kind"] == "team" and j["state"] == "done"]:
        assert time.monotonic() < end, shop.get()
        time.sleep(0.05)
    job = shop.make("A job of our own")

    seen = shop.get()
    kinds = {j["kind"]: j for j in seen["jobs"]}
    assert sorted(kinds) == ["campaign", "job", "team", "video"] and len(seen["jobs"]) == 4
    assert not [w for j in seen["jobs"] for w in wrong(j, card=True)]
    assert (kinds["campaign"]["state"], kinds["video"]["state"], kinds["team"]["state"], kinds["job"]["state"]) == ("needs_you", "failed", "done", "plan")
    assert (kinds["campaign"]["open"], kinds["team"]["open"], kinds["job"]["open"]) == (f"trail/{campaign}", f"team/{shop.chat}", f"jobs/{job['id']}")
    assert [s["title"] for s in kinds["campaign"]["steps"]] == ["Get the figures", "Pick the message", "Make the slides"] and kinds["campaign"]["progress"] == {"done": 1, "all": 3}
    assert {s["who"]["name"] for s in kinds["team"]["steps"]} == {"Reader", "Counter"}
    assert not any(any(j["can"].values()) for j in seen["jobs"] if j["kind"] != "job")  # nothing of them can be pressed here
    assert seen["counts"] == {"plan": 1, "needs_you": 1, "failed": 1, "done": 1}
    assert [j["kind"] for j in shop.get(q="best month")["jobs"]] == ["campaign"] and [j["kind"] for j in shop.get(state="done")["jobs"]] == ["team"]
    assert {j["kind"] for j in shop.get(chat=shop.chat)["jobs"]} == {"team", "job"}
    assert shop.http.get(f"/crew/jobs/{campaign}").status_code == 404  # it has a page of its own


def test_a_team_that_was_seen_in_its_last_moment_is_done_afterwards(shop: Shop) -> None:
    """The last words are there and the run is not over yet. Whoever looked just then kept "Working", and nothing came any more to change it."""
    shop.model.lead = [[spawn("Reader", "Read sales.csv.\nSave: read.md", "read.md")], call("wait_for_replies"), "It is back."]
    shop.model.turns = {"Reader": [["I have read it."]]}
    run = shop.http.post(f"/crew/spaces/{shop.chat}/messages", json={"text": "Look at the file"}).json()["run_id"]
    store, runs, team = shop.crew.store, shop.crew.runtime._space_run, lambda: [j["state"] for j in shop.get()["jobs"] if j["kind"] == "team"]
    end = time.monotonic() + 20
    while store.get_run(run)["status"] == "running" or runs.get(shop.chat):
        assert time.monotonic() < end
        time.sleep(0.02)
    store.update_run(run, status="running")
    runs[shop.chat] = run
    assert team() == ["working"]
    del runs[shop.chat]
    assert team() != ["done"], "the run is let go a moment before that is written down"
    store.update_run(run, status="done")
    assert team() == ["done"]


def test_next_is_what_waits_longest_and_what_needs_an_answer_comes_first(shop: Shop) -> None:
    assert shop.http.get("/crew/jobs/next").json() is None
    small = lambda out: {"title": f"Small {out}", "steps": [step("a", "Write it", "Ann", out, "Write it.")]}  # noqa: E731
    shop.model.plans = [small("a.md")]
    plan = shop.make("The first plan")
    shop.model.plans, shop.model.turns = [small("a.md")], {"Ann": [[SAVED, "It is written."]]}
    ready = shop.run("One that gets ready")
    shop.model.plans, shop.model.turns = [small("a.md")], {"Ann": [[call("ask_person", question="Which one?", options=[{"label": "This"}, {"label": "That"}]), "I asked."], [SAVED, "It is written."]]}
    asks = shop.run("One that asks", "needs_you")
    got = shop.http.get("/crew/jobs/next").json()
    assert got == {"ref": f"job/{asks['id']}", "title": asks["title"], "kind": "question", "open": f"jobs/{asks['id']}"}
    card = shop.get(asks["id"])["asks"][0]["card"]
    assert shop.http.post(f"/crew/questions/{card['id']}/answer", json={"picks": [card["options"][0]["id"]]}).status_code == 200
    shop.until(asks["id"], "ready")
    assert shop.http.get("/crew/jobs/next").json()["ref"] == f"job/{ready['id']}"  # the one that waits longer
    for job in (ready, asks):
        shop.post(f"/{job['id']}/accept")
    assert shop.http.get("/crew/jobs/next").json() == {"ref": f"job/{plan['id']}", "title": plan["title"], "kind": "plan", "open": f"jobs/{plan['id']}"}
    shop.post(f"/{plan['id']}/stop")
    assert shop.http.get("/crew/jobs/next").json() is None


def test_of_two_that_wait_since_the_same_second_the_older_one_is_next(shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("CortexOS.crew.jobs_store.now", lambda: "2026-12-25T01:00:00+00:00")
    shop.model.plans = [{"title": f"Small {n}", "steps": [step("a", "Write it", "Ann", "a.md", "Write it.")]} for n in range(3)]
    made = [shop.make(f"Plan {n}") for n in range(3)]
    assert shop.http.get("/crew/jobs/next").json()["ref"] == f"job/{made[0]['id']}"


# -- the files, the way a page opens them ----------------------------------------------------------------------


def opened(shop: Shop, job: dict[str, Any], file: dict[str, Any]) -> dict[str, Any]:
    """All four ways in. Only a picture or a video can be shown as it is, so here that one says no."""
    got = {what: shop.look(job, file["path"], what) for what in ("peek", "preview", "file", "show")}
    assert {what: r.status_code for what, r in got.items()} == {"peek": 200, "preview": 200, "file": 200, "show": 415}, {what: r.text[:200] for what, r in got.items()}
    return got


def test_every_file_of_a_job_opens_on_the_routes_of_the_pages(shop: Shop) -> None:
    given = [{"name": n, "path": n} for n in ("sales.csv", "stock.csv", "late.csv")]
    job = shop.run(files=given)
    assert {f["name"] for f in job["given"]} == {"sales.csv", "stock.csv", "late.csv"}
    files = [*job["given"], *job["result"]["files"], *(f for s in job["steps"] for t in s["tries"] for f in t["files"])]
    assert len(files) == 3 + 1 + 5  # one step was sent back, so it has two
    for file in files:
        got = opened(shop, job, file)
        assert len(got["file"].content) == file["size"] and got["file"].headers["content-disposition"].count(file["name"])
    table = next(f for f in job["given"] if f["name"] == "stock.csv")
    assert opened(shop, job, table)["file"].text == STOCK and "Spacers" in opened(shop, job, table)["preview"].text
    page = job["result"]["files"][0]
    assert "November on one page" in opened(shop, job, page)["preview"].text
    # The two tries of the step that came back are two files, and each opens as it was.
    first, second = (opened(shop, job, t["files"][0])["file"].text for t in job["steps"][0]["tries"])
    assert "Grout" not in first and "Grout,31,40,9" in second


def test_a_file_that_a_helper_named_with_markup_or_a_way_out_opens_as_what_it_is(shop: Shop) -> None:
    job = shop.run(files=[{"name": "sales.csv", "path": "sales.csv"}])
    for path in ("../crew.db", "ws/../../../crew.db", "/etc/passwd", "ws/page/1/../../given/none.csv", "", "ws"):
        for what in ("peek", "preview", "file", "show"):
            got = shop.look(job, path, what)
            assert got.status_code in {400, 404, 415, 422}, (what, path, got.status_code, got.text[:100])


def test_a_file_from_files_comes_with_the_job_and_the_helper_reads_it(shop: Shop) -> None:
    """The box gives ``{name, url}`` of one of Files. It is copied, so the job still has it when the original goes."""
    kept = shop.http.post("/crew/docs/files", params={"filename": "Prices 2027.csv"}, content=SALES.encode())
    assert kept.status_code < 300, kept.text
    row = kept.json()
    shop.model.plans, shop.model.turns = [{"title": "Small", "steps": [step("a", "Read it", "Ann", "a.md", "Read Prices 2027.csv and write what is in it.")]}], {"Ann": [[SAVED, "It is written."]]}
    job = shop.run("What is in the price list?", files=[{"name": row["name"], "url": row["url"]}], room="")
    assert [f["name"] for f in job["given"]] == ["Prices 2027.csv"] and opened(shop, job, job["given"][0])["file"].text == SALES
    assert "Read: Prices 2027.csv" in text_of(shop.model.said_to("Ann")[0])
    assert shop.http.post("/crew/jobs", json={"goal": "x", "files": [{"name": "x", "url": "/crew/docs/files/" + "0" * 32}]}).status_code == 404
