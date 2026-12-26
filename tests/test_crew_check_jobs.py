"""Jobs on the page that checks one by one: a plan before its start, a result, what the checker could not settle, what broke off.

The whole app runs with sign-in and the real engine, and each job here was made and run by it. Only the AI model is a script
(``tests/crew_jobs_model.py``): words in a goal such as "not sure" or "break" make something happen.
``python -m tests.crew_check_rules job`` takes each rule out and shows that a test here fails without it."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import check, company
from tests import crew_whole
from tests.crew_check_dev import look, press, said
from tests.crew_jobs_model import MONTH, RACE_GOAL, Hold, JobsModel, asks_first, office, step
from tests.crew_team_fake import call

FILES = [{"name": n, "path": n} for n in ("sales.csv", "stock.csv", "late.csv")]


class Shop:
    """A small shop with an owner, a member and a viewer. The viewer may see amounts, or jobs are closed for them."""

    model: JobsModel

    def __init__(self, folder: Path, patch: pytest.MonkeyPatch) -> None:
        patch.setattr(crew_whole, "Model", lambda: JobsModel(0.0))
        self.whole = crew_whole.Whole(folder, patch, signed=True, CREW_JOB_TOKENS="", CREW_EDITION="business")
        self.app, self.crew, self.model = self.whole.app, self.whole.crew, self.whole.model  # type: ignore[assignment]
        asks_first(self.crew)
        self.chat = office(self.crew)
        self._served = self.whole.serve()
        self.base = self._served.__enter__()
        self.owner = self.whole.owner()
        assert self.owner.post("/crew/signin/before").status_code == 200  # the chats from before sign-in are everybody's
        self.ben, self.vic = self.whole.join(self.owner, "Ben Member"), self.whole.join(self.owner, "Vic Viewer", "viewer")
        self.right(money=True, activity=True)

    def right(self, **what: bool) -> None:
        """What the viewer may see beside their role."""
        who = self.vic.get("/crew/signin/me").json()["person"]["id"]
        assert self.owner.patch(f"/crew/signin/people/{who}", json=what).status_code == 200

    def job(self, job: str, who: Any = None) -> dict[str, Any]:
        got = (who or self.owner).get(f"/crew/jobs/{job}")
        assert got.status_code == 200, got.text
        return dict(got.json())

    def until(self, job: str, *states: str) -> dict[str, Any]:
        end = time.monotonic() + 30
        while (got := self.job(job))["state"] not in states:
            assert time.monotonic() < end, f"it stayed at {got['state']}: {got['why']}"
            time.sleep(0.02)
        return got

    def plan(self, goal: str, **more: Any) -> dict[str, Any]:
        made = self.owner.post("/crew/jobs", json={"goal": goal, "mode": "team", "files": [], "room": "", "about": "", **more})
        assert made.status_code == 200, made.text
        return self.until(made.json()["id"], "plan")

    def run(self, goal: str, *states: str, **more: Any) -> dict[str, Any]:
        job = self.plan(goal, **more)
        assert self.owner.post(f"/crew/jobs/{job['id']}/start", json={"seal": job["seal"]}).status_code == 200
        return self.until(job["id"], *states)

    def look(self, job: dict[str, Any], who: Any = None) -> dict[str, Any]:
        return look(who or self.owner, f"job/{job['id']}")

    def close(self) -> None:
        self._served.__exit__(None, None, None)
        self.whole.close()


@pytest.fixture(scope="module")
def shop(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Shop]:
    with pytest.MonkeyPatch.context() as patch:
        made = Shop(tmp_path_factory.mktemp("shop"), patch)
        yield made
        made.close()


def piece(seen: dict[str, Any], form: str) -> dict[str, Any]:
    """This part of what is shown, or nothing: also of a job that does not wait."""
    return next((p for p in seen.get("result", []) if p["form"] == form), {})


# -- a result ------------------------------------------------------------------------------------------------


def test_a_result_shows_what_was_asked_what_came_out_how_it_was_checked_and_who_did_it(shop: Shop) -> None:
    job = shop.run(MONTH, "ready", files=FILES, room=shop.chat)
    seen = shop.look(job)
    assert seen["state"] == "waiting" and seen["say"] == job["title"] and seen["job"] == "ready" and seen["open"] == f"jobs/{job['id']}"
    assert piece(seen, "asked") == {"form": "asked", "text": MONTH, "files": ["sales.csv", "stock.csv", "late.csv"]}
    assert piece(seen, "text")["text"] == job["result"]["words"] and piece(seen, "text")["md"]
    assert piece(seen, "files")["files"] == job["result"]["files"] and piece(seen, "files")["room"] == job["room"]
    assert piece(seen, "checked")["looked"] == job["result"]["check"]["looked"] != ""
    assert piece(seen, "checked")["back"] == 1 and "Grout" in piece(seen, "checked")["last"], "the list was sent back once, and that is said"
    assert [w["name"] for w in seen["team"]] == ["Stock checker", "Sales reader", "Writer", "Office Manager"] and all(w["face"] for w in seen["team"])
    assert [s["text"] for s in seen["steps"]] == [s["title"] for s in job["steps"]] and [s["read"][0]["text"] for s in seen["steps"]] == [w["name"] for w in seen["team"]]
    assert seen["asked"]["who"] == "Olga Owner" and seen["yes"]["text"] == "Accept" and seen["no"] is None and seen["page"] == "Open the job"
    assert any("Office Manager" in w for w in seen["yes"]["will"]) and any("Nothing is sent" in w for w in seen["yes"]["will"])
    assert shop.owner.get("/crew/check/still", params={"ref": seen["ref"], "seal": seen["seal"]}).json()["same"]


def test_a_yes_is_the_press_of_the_job_page_and_it_is_written_down(shop: Shop) -> None:
    seen = shop.look(job := shop.run("The safety sheet for the store", "ready"))
    assert (got := press(shop.owner, seen)).status_code == 200 and got.json()["state"] == "done"
    kept = said(shop.owner, seen, "yes", got)
    assert kept.status_code == 201 and not kept.json()["back"]
    assert "comment" in shop.owner.get(f"/crew/check/said/{kept.json()['id']}/back").json()["why"]
    over = shop.look(job)
    assert over["state"] == "over" and over["over"].startswith("This was accepted")
    assert press(shop.ben, seen).status_code == 409, "somebody else pressed first"


def test_a_result_that_was_made_again_does_not_take_the_yes_for_the_one_before(shop: Shop) -> None:
    """The second one has the same words and files of the same size: what was looked at is still not what is there."""
    old = shop.look(job := shop.run("What stands on the shelves", "ready"))
    shop.model.turns["Writer"] = [[hold := Hold(call("ws_write", path=job["steps"][-1]["files"][0]["name"], content="x" * job["steps"][-1]["files"][0]["size"])), "One page is written down."]]
    assert shop.ben.post(f"/crew/jobs/{job['id']}/notes", json={"notes": [{"step": "page", "file": "", "where": "", "text": "Once more, please"}]}).status_code == 200
    assert hold.reached.wait(20)
    late = press(shop.owner, old)
    assert late.status_code == 409 and late.headers["x-crew-why"] == "over" and shop.look(job)["over"] == "It is being worked on."
    hold.go()
    now = shop.until(job["id"], "ready")
    assert [f["size"] for f in now["result"]["files"]] == [f["size"] for f in job["result"]["files"]] and now["result"]["words"] == job["result"]["words"]
    late = press(shop.owner, old)
    assert late.status_code == 409 and late.json()["detail"] == check.CHANGED and shop.job(job["id"])["state"] == "ready"
    assert press(shop.owner, shop.look(job)).status_code == 200


def test_a_race_shows_the_one_that_was_picked_and_says_how_many_tried(shop: Shop) -> None:
    old = shop.look(job := shop.run(RACE_GOAL, "ready", mode="race"))
    step = job["steps"][0]
    best = next(t for t in step["tries"] if t["n"] == step["picked"])
    assert piece(old, "race") == {"form": "race", "tried": 3, "who": best["who"]["name"], "why": step["why"]} and piece(old, "text")["text"] == best["words"]
    assert [w["name"] for w in old["team"]] == [best["who"]["name"]] and piece(old, "files")["files"] == best["files"]
    other = next(t for t in step["tries"] if t["n"] != step["picked"])
    assert shop.ben.post(f"/crew/jobs/{job['id']}/steps/{step['key']}/pick", json={"n": other["n"]}).status_code == 200
    shop.until(job["id"], "ready")
    assert press(shop.owner, old).status_code == 409 and shop.job(job["id"])["state"] == "ready"
    assert piece(shop.look(job), "race")["who"] == other["who"]["name"] and piece(shop.look(job), "text")["text"] == other["words"]


# -- what the checker could not settle ----------------------------------------------------------------------------


def test_each_thing_the_checker_is_not_sure_about_is_one_press_and_the_whole_comes_last(shop: Shop) -> None:
    job = shop.run("New prices, not sure about any of them", "needs_you")
    end = time.monotonic() + 20
    while sum(s["state"] == "needs_you" for s in shop.job(job["id"])["steps"]) < 2 and time.monotonic() < end:
        time.sleep(0.02)
    first = shop.look(job)
    odd = piece(first, "odd")
    assert first["job"] == "needs_you" and odd["step"] == "Read what is there" and len(odd["reasons"]) == 2 and odd["looked"] and odd["by"]["name"] == "Checker"
    assert first["yes"]["text"] == "It is fine" and first["yes"]["call"]["path"].endswith("/steps/read/pass") and first["yes"]["again"], "one more waits behind it"
    assert first["no"]["text"] == "Send back" and first["no"]["call"]["path"].endswith("/steps/read/again") and first["page"] == "Open the job"
    assert [w["name"] for w in first["team"]] == ["Sales reader"] and piece(first, "files")["files"] and piece(first, "text")["text"]
    assert press(shop.owner, first).status_code == 200
    second = shop.look(job)
    assert piece(second, "odd")["step"] == "Work it out" and not second["yes"].get("again")
    late = press(shop.ben, first)
    assert late.status_code == 409 and late.json()["detail"] == check.CHANGED, "the press was for the other step"
    assert press(shop.owner, second).status_code == 200 and said(shop.owner, second, "yes").status_code == 201
    while piece(third := shop.look(job), "odd").get("step") != "Write it on one page":
        assert time.monotonic() < end + 20, third
        time.sleep(0.02)
    assert press(shop.owner, third).status_code == 200
    while shop.look(job)["state"] != "waiting":
        assert time.monotonic() < end + 40
        time.sleep(0.02)
    whole = shop.look(job)
    assert piece(whole, "odd")["step"] == "" and whole["yes"]["text"] == "It is fine" and whole["yes"]["call"]["path"] == f"/jobs/{job['id']}/accept"
    assert [n["text"] for n in whole["no"]["call"]["body"]["notes"]] == [" ".join(piece(whole, "odd")["reasons"])]
    got = press(shop.owner, whole, "no")
    assert got.status_code == 200 and said(shop.owner, whole, "changed", got).status_code == 201 and not got.json()["result"]
    assert shop.until(job["id"], "needs_you")["result"], "it was put together once more, and the checker is still not sure"


def test_a_job_that_was_stopped_waits_for_nobody_whatever_the_checker_said(shop: Shop) -> None:
    old = shop.look(job := shop.run("What the van costs, not sure at all", "needs_you"))
    assert shop.ben.post(f"/crew/jobs/{job['id']}/stop").status_code == 200
    assert shop.look(job)["over"].startswith("This was stopped") and "What was made is kept." in shop.look(job)["over"]
    late = press(shop.owner, old)
    assert late.status_code == 409 and shop.job(job["id"])["state"] == "stopped"


SAME, OTHER = ["One line has no source."] * 2, ["The date is missing.", "The name is wrong.", "One line has no source."]


def wrong(reason: str) -> Any:
    return call("verdict", passed=False, looked="each line", reasons=[reason])


def twice(shop: Shop, goal: str, reasons: list[str] = SAME) -> dict[str, Any]:
    """One step that comes back for the same reason twice. A third go at it would help nobody, so a person is asked. With another reason
    each time it is asked after the third."""
    shop.model.plans += ["no plan", "still none"]  # so it is one step
    shop.model.verdicts = [wrong(r) for r in reasons]
    return shop.run(goal, "needs_you")


def with_line(who: Any, seen: dict[str, Any], words: str) -> Any:
    """Send back, with a line. It goes to the route that the look names for it."""
    line = seen["no"]["line"]
    text = json.dumps(line["body"]).replace('"text": ""', f'"text": {json.dumps(words)}')
    return who.request(line["method"], "/crew" + line["path"], json=json.loads(text), headers={"x-crew-shown": f"no {seen['ref']} {seen['seal']}"})


def heard(shop: Shop, who: str = "") -> list[str]:
    """What the helper that spoke last was told, each time it got something to do. A new helper has one brief, one that goes on has them all."""
    last = [m for w, m, _ in shop.model.calls if w not in {"plan", "end", "checker", "judge", "lead"} and who in {"", w}][-1]
    return [str(m["content"]) for m in last if str(m.get("content") or "").startswith("[brief")]


@pytest.mark.parametrize("reasons", [SAME, OTHER], ids=["the same twice", "another each time"])
def test_what_is_sent_back_runs_again_with_the_press_of_the_job_page(shop: Shop, reasons: list[str]) -> None:
    seen = shop.look(job := twice(shop, "One line for the sign at the door, please", reasons))
    odd = piece(seen, "odd")
    assert odd["reasons"] == ["One line has no source."] and odd["step"] == "", "one step is the whole job, so it is not named"
    assert odd["tried"] == len(reasons) == len(job["steps"][0]["tries"]), "it says how often it was tried"
    got = press(shop.owner, seen, "no")
    assert got.status_code == 200 and said(shop.owner, seen, "changed", got).status_code == 201
    now = shop.until(job["id"], "ready")
    assert len(now["steps"][0]["tries"]) == len(reasons) + 1 and piece(shop.look(job), "checked")["back"] == len(reasons) - 1
    assert len(heard(shop)) == 1, "without a line a new helper begins"


def test_a_line_that_goes_back_with_it_is_heard_by_the_one_who_did_it(shop: Shop) -> None:
    seen = shop.look(job := twice(shop, "One line for the shop window, please"))
    assert seen["no"]["hint"] and "your line" in seen["no"]["will"][0]
    other = {**seen, "no": {**seen["no"], "line": {**seen["no"]["line"], "path": seen["no"]["line"]["path"].replace("/tell", "/stop")}}}
    assert with_line(shop.owner, other, "Leave it out.").status_code == 409, "only what the look names"
    got = with_line(shop.owner, seen, "Leave the second line out.")
    assert got.status_code == 200 and said(shop.owner, seen, "changed", got, words="Leave the second line out.").status_code == 201
    now = shop.until(job["id"], "ready")
    briefs = heard(shop)
    assert len(briefs) == 3 and "The person says:" in briefs[-1] and "Leave the second line out." in briefs[-1], "it goes on where it was"
    assert len(now["steps"][0]["tries"]) == 3 and with_line(shop.owner, seen, "Once more.").status_code == 409


def test_a_line_reaches_a_step_in_doubt_while_others_work(shop: Shop) -> None:
    shop.model.plans = [{"title": "Two signs", "steps": [step("a", "The sign at the door", "Ann", "door.md", "Write it."), step("b", "The sign at the till", "Bea", "till.md", "Write it.")]}]
    shop.model.turns = {"Bea": [[hold := Hold(call("ws_write", path="till.md", content="Pay here.")), "Done."]]}
    shop.model.verdicts = [wrong(r) for r in SAME]
    job = shop.run("Two signs, please", "needs_you")
    seen = shop.look(job)
    assert piece(seen, "odd")["step"] == "The sign at the door" and shop.job(job["id"])["steps"][1]["state"] == "working"
    try:
        got = with_line(shop.owner, seen, "Write closed on Sunday.")
        assert got.status_code == 200, got.text
    finally:
        hold.go()
    now = shop.until(job["id"], "ready")
    assert [len(s["tries"]) for s in now["steps"]] == [3, 1] and "Write closed on Sunday." in heard(shop, "Ann")[-1]


def test_the_whole_goes_back_with_what_was_found_and_with_a_line(shop: Shop) -> None:
    job = shop.run("The end of the week, not sure whether it fits", "needs_you")
    end = time.monotonic() + 40
    while (seen := shop.look(job)).get("no") is None or not seen["no"]["call"]["path"].endswith("/notes"):
        if seen["state"] == "waiting":
            press(shop.owner, seen)
        assert time.monotonic() < end, seen
        time.sleep(0.02)
    found = " ".join(piece(seen, "odd")["reasons"])
    assert piece(seen, "odd")["tried"] == 0 and [n["text"] for n in seen["no"]["call"]["body"]["notes"]] == [found]
    assert [n["text"] for n in seen["no"]["line"]["body"]["notes"]] == [found, ""]
    assert with_line(shop.owner, seen, "Leave out the prices.").status_code == 200
    shop.until(job["id"], "needs_you", "ready")
    told = [m[-1]["content"] for m in shop.model.said_to("end")][-1]
    assert found in told and "Leave out the prices." in told


# -- what broke off -----------------------------------------------------------------------------------------------


def test_what_broke_off_says_why_once_and_all_of_it_runs_again_with_one_press(shop: Shop) -> None:
    job = shop.run("Read the old invoices. They may break.", "failed")
    bad = [s for s in job["steps"] if s["state"] == "failed"]
    seen = shop.look(job)
    assert len(bad) == 2 and seen["job"] == "failed" and seen["page"] == "Open the job" and seen["no"] is None
    assert piece(seen, "broke")["lines"] == [{"text": bad[0]["why"], "of": "Read what is there and Work it out"}]
    assert seen["yes"]["text"] == "Try again" and seen["yes"]["call"]["path"] == f"/jobs/{job['id']}/again"
    assert press(shop.owner, seen).status_code == 200
    now = shop.until(job["id"], "failed")
    assert [len(s["tries"]) for s in now["steps"][:2]] == [len(s["tries"]) + 1 for s in job["steps"][:2]]
    assert shop.owner.post(f"/crew/jobs/{shop.plan('Nothing broke here')['id']}/again").status_code == 409


# -- a plan ------------------------------------------------------------------------------------------------------


def test_a_plan_shows_its_steps_and_who_does_them_and_starts_only_as_it_was_shown(shop: Shop) -> None:
    job = shop.plan("Compare tile prices with three suppliers")
    old = shop.look(job)
    assert old["job"] == "plan" and old["say"] == job["title"] and old["yes"]["text"] == "Start" and old["page"] == "Change the plan" and old["no"] is None
    assert [(s["title"], s["who"]["name"], s["wave"]) for s in piece(old, "plan")["steps"]] == [(s["title"], s["who"]["name"], s["wave"]) for s in job["steps"]]
    assert any("without your yes" in w for w in old["yes"]["will"])
    steps = [{**{k: s[k] for k in ("key", "title", "brief", "who", "needs", "out")}} for s in job["steps"]]
    steps[0]["title"] = "Read the three offers"
    assert shop.ben.put(f"/crew/jobs/{job['id']}/steps", json={"seal": job["seal"], "steps": steps}).status_code == 200
    late = press(shop.owner, old)
    assert late.status_code == 409 and late.json()["detail"] == check.CHANGED and shop.job(job["id"])["state"] == "plan"
    new = shop.look(job)
    assert piece(new, "plan")["steps"][0]["title"] == "Read the three offers"
    shop.model.turns["Sales reader"] = [[hold := Hold("Later.")]]
    got = press(shop.owner, new)
    assert got.status_code == 200 and shop.job(job["id"])["state"] == "working" and shop.look(job)["over"] == "It is being worked on."
    kept = said(shop.owner, new, "yes", got).json()
    assert kept["back"]
    back = shop.owner.get(f"/crew/check/said/{kept['id']}/back").json()["call"]
    assert back["path"] == f"/jobs/{job['id']}/stop" and shop.owner.post("/crew" + back["path"], json=back["body"]).status_code == 200
    assert shop.job(job["id"])["state"] == "stopped" and shop.look(job)["over"].startswith("This was stopped")
    assert "does not run" in shop.owner.get(f"/crew/check/said/{kept['id']}/back").json()["why"]
    hold.go()


def test_a_plan_in_the_making_and_one_that_was_not_split_say_so(shop: Shop) -> None:
    shop.model.plans.append("no plan at all")
    shop.model.plans.append("still none")
    job = shop.plan("One thing only")
    assert len(job["steps"]) == 1 and job["why"] and shop.look(job)["changed"] == [] and piece(shop.look(job), "plan")["note"] == job["why"]


# -- nothing twice ----------------------------------------------------------------------------------------------


def test_a_question_and_a_yes_of_a_job_stand_by_themselves(shop: Shop) -> None:
    job = shop.run("Reply to the open questions. If you do not know something, ask me.", "needs_you")
    seen = shop.look(job)
    assert seen["state"] == "over" and "by itself" in seen["over"]
    ref = f"question/{job['asks'][0]['card']['id']}"
    asked = look(shop.owner, ref)
    assert asked["state"] == "waiting" and asked["open"] == f"jobs/{job['id']}", "the question leads to its job"
    other = shop.run("What the port charges. Look up the tariff.", "needs_you")
    assert shop.look(other)["state"] == "over"
    yes = look(shop.owner, f"approval/{other['asks'][0]['card']['id']}")
    assert yes["state"] == "waiting" and yes["open"] == f"jobs/{other['id']}"


def test_a_job_never_goes_together_with_others(shop: Shop) -> None:
    job = shop.run("The opening hours for the door", "ready")
    task = company.live.create("tasks", {"title": "Call Mei", "due_on": "2020-01-01"}, "Olga")
    got = shop.owner.get("/crew/check/together", params={"refs": f"job/{job['id']},task/{task['id']}"}).json()["items"]
    assert [bool(i["why"]) for i in got] == [True, False]


def test_what_is_no_job_of_ours_and_strange_names_are_not_here(shop: Shop) -> None:
    for ref in ("job/nothing", "job/0000", "job/a/b", "job/" + "a" * 64):
        assert look(shop.owner, ref) == {"ref": ref, "state": "over", "over": check.NOT_HERE}


# -- the rights are those of /crew/jobs ------------------------------------------------------------------------------


def test_a_private_job_is_not_there_for_anybody_else(shop: Shop) -> None:
    thread = shop.owner.post("/crew/netie/threads", json={}).json()["id"]
    plan = shop.plan("Who earns too much in the shop", room=thread)
    assert plan["private"] and shop.look(plan)["state"] == "waiting"
    seen = shop.look(plan)
    for who in (shop.ben, shop.vic):
        assert who.get(f"/crew/jobs/{plan['id']}").status_code == 404
        assert shop.look(plan, who) == {"ref": seen["ref"], "state": "over", "over": check.NOT_HERE}
        assert not who.get("/crew/check/still", params={"ref": seen["ref"], "seal": seen["seal"]}).json()["same"]
        assert "earns" not in who.get("/crew/check/together", params={"refs": seen["ref"]}).text
    got = press(shop.ben, seen)
    assert got.status_code == 409 and got.json()["detail"] == check.NOT_HERE and shop.job(plan["id"])["state"] == "plan"


def test_a_viewer_reads_and_presses_nothing(shop: Shop) -> None:
    ready, plan = shop.run("A list of the keys", "ready"), shop.plan("A list of the doors")
    for job, page in ((ready, "Open the job"), (plan, "Open the job")):
        got = shop.look(job, shop.vic)
        assert got["state"] == "waiting" and got["yes"] is None and got["no"] is None and got["cannot"] and got["page"] == page
        assert press(shop.vic, shop.look(job)).status_code == 403
    assert [shop.job(j["id"])["state"] for j in (ready, plan)] == ["ready", "plan"]


def test_who_may_not_see_amounts_gets_nothing_of_a_job(shop: Shop) -> None:
    job = shop.run("A list of the lamps", "ready")
    shop.right(money=False)
    try:
        assert shop.vic.get("/crew/jobs").json()["jobs"] == [] and shop.vic.get(f"/crew/jobs/{job['id']}").status_code == 403
        for path, asks in (("/crew/check/one", {"ref": f"job/{job['id']}"}), ("/crew/check/together", {"refs": f"job/{job['id']}"})):
            got = shop.vic.get(path, params=asks)
            assert got.status_code == 403 and "lamps" not in got.text
    finally:
        shop.right(money=True)


def test_nothing_in_a_look_moves_while_nothing_changes(shop: Shop) -> None:
    """The page asks every few seconds whether it is still the same."""
    for job in (shop.run("A page about the van", "ready"), shop.plan("A page about the roof"), shop.run("What we sell, not sure", "needs_you"), shop.run("The bills may break", "failed")):
        a = shop.look(job)
        time.sleep(1.1)
        b = shop.look(job)
        assert a["state"] == "waiting" and a["seal"] == b["seal"], a["job"]
        assert "None" not in json.dumps([a["say"], a["yes"]["will"], a["result"]])
