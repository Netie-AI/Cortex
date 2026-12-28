"""Jobs, as a person has them: say it, see the plan, press Start, watch, answer, look, accept. Everything over the real routes, with
the real runtime, store and files. Only the AI model is a script (``crew_jobs_model.py``)."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import jobs_plan, jobs_run, pointer_hands
from CortexOS.crew.llm import LLMError
from CortexOS.crew.workspace import workspace_for
from tests.crew_jobs_fake import wrong
from tests.crew_jobs_model import (
    LINES,
    MONTH,
    MONTH_PLAN,
    RACE_GOAL,
    Hold,
    Shop,
    after,
    asks_first,
    one,
    step,
    text_of,
)
from tests.crew_team_fake import call

pytest_plugins = ["tests.test_crew.conftest"]


@pytest.fixture()
def shop(tmp_path: Path, crew_env: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[Shop]:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    for name in ("CREW_JOB_TOKENS", "CREW_ROUTINES", "CREW_DMS_SPACE", "CREW_MANY_COMPANIES"):
        monkeypatch.delenv(name, raising=False)
    # Ten seconds after a helper moved the mouse every press of a person is refused. That is one clock for the whole process, so a test
    # that came right after such a one was refused too: 409, press again in 1 second.
    monkeypatch.setattr(pointer_hands, "_moved", 0.0)
    here = Shop(tmp_path)
    yield here
    here.close()


def fits(job: dict[str, Any], *, card: bool = False) -> None:
    """Field for field what docs/JOBS.md says, by the check that the board session wrote."""
    assert wrong(job, card=card) == []


# -- the plan ------------------------------------------------------------------------------------


def test_a_goal_becomes_a_plan_that_waits_for_start(shop: Shop) -> None:
    said = shop.post("", {"goal": MONTH, "mode": "team", "files": [], "room": shop.chat, "about": "", "start": False})
    assert said["state"] == "planning" and said["now"] == "Office Manager is writing the plan" and said["can"]["stop"]
    job = shop.until(said["id"], "plan")
    fits(job)
    assert job["title"] == "Close November for the shop" and job["goal"] == MONTH
    assert [(s["key"], s["wave"], s["needs"], s["state"]) for s in job["steps"]] == [("short", 0, [], "waiting"), ("sales", 0, [], "waiting"), ("late", 0, [], "waiting"), ("page", 1, ["short", "sales", "late"], "waiting")]
    assert job["can"] == {"edit": True, "start": True, "stop": True, "notes": False, "accept": False}
    # The files of the chat that the plan names came along, as copies.
    assert sorted(f["path"] for f in job["given"]) == ["given/late.csv", "given/sales.csv", "given/stock.csv"]
    # Nobody has begun: only the plan was asked for, and the room has no helper in it.
    assert [who for who, _, _ in shop.model.calls] == ["plan"]
    assert [a["name"] for a in shop.crew.store.list_agents(job["room"])] == ["Manager"]
    time.sleep(0.3)
    assert shop.get(job["id"])["state"] == "plan" and [who for who, _, _ in shop.model.calls] == ["plan"]


def test_start_now_is_refused_and_a_goal_needs_words(shop: Shop) -> None:
    assert "plan is shown first" in shop.post("", {"goal": MONTH, "start": True}, 422)["detail"]
    assert shop.post("", {"goal": "   "}, 422)["detail"] == "Say what needs doing."
    assert "4,000" in shop.post("", {"goal": "x" * 4001}, 422)["detail"]
    assert shop.post("", {"goal": "x", "mode": "all"}, 422)["detail"] == "A job is done by a team, or as a race."
    assert shop.post("", {"goal": "x", "room": "nowhere"}, 404)["detail"] == "There is no chat with that id."
    assert shop.get()["jobs"] == []


def test_the_model_sees_the_columns_of_the_files_and_the_helpers_there_are(shop: Shop) -> None:
    shop.make()
    told = json.loads(shop.model.said_to("plan")[0][-1]["content"])
    assert {"name": "stock.csv", "columns": ["product", "on_hand", "reorder_at"], "rows": 3} in told["files that are there"]
    assert {"name": "Stock checker", "does": "Watches the stock and says what runs out."} in told["helpers"]
    assert told["goal"] == MONTH and told["today"]


def test_a_person_changes_the_plan_by_hand(shop: Shop) -> None:
    job = shop.make()
    steps = [{k: s[k] for k in ("key", "title", "brief", "who", "needs", "out")} for s in job["steps"] if s["key"] != "late"]
    steps[0]["title"] = "What we must order"
    steps.append({"title": "The Penang branch", "brief": "The same for Penang.", "needs": ["short"]})
    new = shop.http.put(f"/crew/jobs/{job['id']}/steps", json={"seal": job["seal"], "steps": steps})
    assert new.status_code == 200, new.text
    got = new.json()
    fits(got)
    # What was left out is made up, and nobody waits for the step that was taken out.
    assert [(s["key"], s["needs"], s["wave"]) for s in got["steps"]] == [("short", [], 0), ("sales", [], 0), ("page", ["short", "sales"], 1), ("the-penang-branch", ["short"], 1)]
    added = got["steps"][3]
    assert added["who"]["name"] == "Helper 4" and added["out"] == "the-penang-branch.md" and got["seal"] != job["seal"]
    # The page that still shows the old plan can neither change nor start it.
    assert shop.http.put(f"/crew/jobs/{job['id']}/steps", json={"seal": job["seal"], "steps": steps}).status_code == 409
    assert shop.post(f"/{job['id']}/start", {"seal": job["seal"]}, 409)["detail"] == "The plan was changed meanwhile. Look at it again."
    assert shop.get(job["id"])["state"] == "plan"


def test_a_plan_that_breaks_a_rule_is_refused_with_every_reason(shop: Shop) -> None:
    job = shop.make()

    def put(steps: Any) -> dict[str, Any]:
        res = shop.http.put(f"/crew/jobs/{job['id']}/steps", json={"seal": job["seal"], "steps": steps})
        assert res.status_code == 422, res.text
        return res.json()["detail"]

    a, b = step("a", "One", "Ann", "a.md", "Do one.", ["b"]), step("b", "Two", "Ben", "b.md", "Do two.", ["a"])
    assert put([a, b])["reasons"] == ["These steps wait for each other in a circle: One, Two."]
    assert put([]) == {"message": "A plan has at least one step.", "reasons": ["A plan has at least one step."]}
    assert "at most 6 steps" in put([step(f"s{n}", f"Step {n}", "Ann", f"{n}.md", "Do it.") for n in range(7)])["message"]
    both = put([step("a", "One", "Ann", "same.md", "Do it."), step("b", "Two", "Ben", "SAME.md", "Do it."), step("c", "", "Ben", "c.md", ""), step("d", "Four", "Ben", "stock.csv", "Read stock.csv and sort it.")])["reasons"]
    assert any("Two steps make" in r for r in both) and any("needs a title and a brief" in r for r in both) and any('"stock.csv" is the name of a file that is there already' in r for r in both)
    assert shop.get(job["id"])["seal"] == job["seal"]


def test_the_plan_changed_in_words_waits_for_start_again(shop: Shop) -> None:
    job = shop.make()
    assert shop.post(f"/{job['id']}/change", {"text": "also the Penang branch"})["state"] == "planning"
    got = shop.until(job["id"], "plan")
    assert [s["title"] for s in got["steps"]][-1] == "also the Penang branch" and got["seal"] != job["seal"]
    assert shop.post(f"/{job['id']}/start", {"seal": job["seal"]}, 409)
    # A wish that no plan came of leaves the plan as it was, and says so.
    shop.model.plans = ["I would rather not.", "No."]
    shop.post(f"/{job['id']}/change", {"text": "make it nicer"})
    same = shop.until(job["id"], "plan")
    assert same["seal"] == got["seal"] and same["steps"] == got["steps"] and same["why"] == jobs_plan.NOT_CHANGED
    assert shop.post(f"/{job['id']}/change", {"text": " "}, 422)


# -- the work ----------------------------------------------------------------------------------------


def test_three_steps_run_side_by_side_and_the_last_waits_for_them(shop: Shop) -> None:
    holds = {name: Hold(call("ws_read", path="stock.csv")) for name in ("Stock checker", "Sales reader", "Writer")}
    for name, hold in holds.items():
        shop.model.turns[name] = [[hold, call("ws_write", path={"Stock checker": "to-order.csv", "Sales reader": "sales-by-month.csv", "Writer": "reminders.md"}[name], content="name,n\nTiles,60\n"), "Done, 60."]]
    job = shop.start(shop.make())
    assert all(h.reached.wait(10) for h in holds.values())  # all three at the same moment
    seen = shop.get(job["id"])
    fits(seen)
    assert seen["state"] == "working" and [s["state"] for s in seen["steps"]] == ["working", "working", "working", "waiting"]
    assert seen["progress"] == {"done": 0, "all": 4} and seen["started_at"] and not seen["ended_at"]
    holds["Stock checker"].go()
    shop.until(job["id"], lambda j: one(j, "short")["state"] == "done")
    assert one(shop.get(job["id"]), "page")["state"] == "waiting" and not shop.model.said_to("Office Manager")
    for h in holds.values():
        h.go()
    end = shop.until(job["id"], "ready")
    fits(end)
    assert shop.model.most_at_once >= 3 and end["progress"] == {"done": 4, "all": 4} and end["ended_at"]
    brief = text_of(shop.model.said_to("Office Manager")[0])
    assert "Read: to-order.csv, sales-by-month.csv, reminders.md" in brief and "to-order.csv (What is short)" in brief


def test_the_whole_job_from_the_goal_to_the_result(shop: Shop) -> None:
    job = shop.run()
    fits(job)
    assert job["result"]["words"].startswith("November is on one page: sales reached RM 30,000")
    assert [f["name"] for f in job["result"]["files"]] == ["one-page.md"]
    assert job["result"]["check"]["state"] == "passed" and job["result"]["check"]["by"]["name"] == "Checker"
    assert job["can"] == {"edit": False, "start": False, "stop": False, "notes": True, "accept": True}
    assert job["cost"]["tokens"] > 1000 and job["now"] == "" and job["why"] == ""
    page = shop.look(job, job["result"]["files"][0]["path"]).json()
    assert page["kind"] == "text" and "**RM 30,000**" in page["text"]
    # The steps say what each helper did, in plain words and never with the name of a tool.
    did = one(job, "short")["did"]
    assert {"Reading stock.csv", "Writing to-order.csv"} <= {d["text"] for d in did} and "ws_" not in json.dumps(job)


def test_a_file_that_the_last_words_name_comes_with_the_result(shop: Shop) -> None:
    """On 27 Dec 2026 the words said "the 34-customer table is `customers-owing.csv`", and it was not there: another step had worked from it."""
    shop.model.ends = ["November is on one page. Order what stands in to-order.csv, not in old-to-order.csv. sales-by-month.csv2 is no file."]
    job = shop.run()
    assert [f["name"] for f in job["result"]["files"]] == ["one-page.md", "to-order.csv"]
    last = next(text_of(m) for m in reversed(shop.model.said_to("checker")) if "answer.md" in text_of(m))
    result, sources = (after(label, last) for label in ("The result is ", "The sources: "))
    assert "one-page.md" in result and "to-order.csv" in result and "to-order.csv" not in sources and "sales-by-month.csv" in sources and "stock.csv" in sources
    shop.post(f"/{job['id']}/accept")
    assert {"one-page.md", "to-order.csv"} <= {p.name for p in workspace_for(shop.crew.settings.data_dir, shop.chat).root.iterdir()}


def after_another(*names: list[str]) -> list[dict[str, Any]]:
    return [{"key": str(n), "needs": [str(n - 1)][: n], "files": [{"name": f} for f in files], "ended_at": None, "wave": n} for n, files in enumerate(names)]


@pytest.mark.parametrize(
    ("words", "there"),
    [("Open `a b.csv`.", True), ("打开a b.csv看清单", True), ("A b.csv has it all", True), ("out/a b.csv", True), ("./a b.csv.", True), ("a b.csv.md", False), ("a b.csv, then", True), ("a b.csv2", False), ("aa b.csv", False), ("the-a b.csv", False), ("", False)],
)
def test_a_file_is_named_by_its_whole_name(words: str, there: bool) -> None:
    steps = after_another(["a b.csv"], ["page.md"])
    assert [f["name"] for f in jobs_run.result_files(steps, words)] == ["page.md", *(["a b.csv"] if there else [])]


@pytest.mark.parametrize(
    ("words", "named"),
    [("The table is `all customers.csv`.", ["all customers.csv"]), ("表格是客户表.csv。", ["客户表.csv"]), ("表.csv和客户表.csv", ["表.csv", "客户表.csv"]), ("All customers.csv and customers.csv", ["all customers.csv", "customers.csv"])],
)
def test_a_name_inside_a_longer_name_is_not_named(words: str, named: list[str]) -> None:
    """The words sent the person to "all customers.csv", and customers.csv, which the job had only worked with, came along."""
    steps = after_another(["all customers.csv", "customers.csv", "表.csv", "客户表.csv"], ["page.md"])
    assert sorted(f["name"] for f in jobs_run.result_files(steps, words)) == sorted(["page.md", *named])


def test_the_name_of_a_file_that_came_with_the_job_is_no_file_of_a_step() -> None:
    words, steps = "I compared it with your price list.csv.", after_another(["list.csv"], ["page.md"])
    assert [f["name"] for f in jobs_run.result_files(steps, words, [{"name": "price list.csv"}])] == ["page.md"]


def test_of_two_files_with_one_name_the_newer_one_comes(shop: Shop) -> None:
    """A step took a list out and the next one corrected it, under the same name. The person got the wrong list as owing.csv, and the right one
    as "owing 2.csv"."""
    m = shop.model
    m.plans = [{"title": "Who owes us", "steps": [
        step("list", "Take the list out", "Ann", "owing.csv", "Write who owes us. Done when each customer has a row."),
        step("fix", "Correct the list", "Ben", "what-changed.md", "Correct the list you got and say what you changed. Done when both are right.", ["list"]),
        step("page", "Write it on one page", "Cem", "page.md", "Put it on one page. Done when it can be read in a minute.", ["fix"]),
    ]}]  # fmt: skip
    good = "who,owed\nSeri,10\n"
    m.turns = {
        "Ann": [[call("ws_write", path="owing.csv", content="who,owed\nSeri,999\n"), "Seri owes RM 999."]] * 2,
        "Ben": [[call("ws_write", path="owing.csv", content=good), call("ws_write", path="what-changed.md", content="Seri owes 10, not 999.\n"), "Seri owes 10. The list is corrected."]] * 2,
        "Cem": [[call("ws_write", path="page.md", content="# Page\n\nSeri owes RM 10.\n"), "The page is ready."]] * 2,
        "checker": [[lambda _msgs: [call("ws_read", path=p) for p in ("owing.csv", "what-changed.md", "page.md", "answer.md")], call("verdict", passed=True, looked="all of it")] for _ in range(9)],
    }
    m.ends = ["The page is page.md, and the table is `owing.csv`."] * 3
    job = shop.run("who owes us")
    assert [f["path"] for f in job["result"]["files"]] == ["page/1/page.md", "fix/1/owing.csv"]
    shop.post(f"/{job['id']}/accept")
    chat = workspace_for(shop.crew.settings.data_dir, shop.chat).root
    assert {p.name: p.read_text("utf-8") for p in chat.glob("owing*")} == {"owing.csv": good}


def test_a_checker_cannot_save_a_table_either(shop: Shop) -> None:
    sent = call("table_calc", sql="SELECT * FROM to_order", save_as="to-order.csv")
    shop.model.turns["checker"] = [[call("ws_read", path="to-order.csv"), sent, call("verdict", passed=True, looked="3 products")] for _ in range(3)]
    job = shop.run()
    offered = {who: json.dumps([s for w, _, how in shop.model.calls if w == who for s in how["tools"]]) for who in ("checker", "Stock checker")}
    assert "save_as" in offered["Stock checker"] and "table_calc" in offered["checker"] and "save_as" not in offered["checker"]
    seen = "\n".join(text_of(m) for m in shop.model.said_to("checker"))
    assert "(wrote " not in seen and "save_as" in seen and "NOT RUN" not in seen and one(job, "short")["state"] == "done"


def test_sent_back_goes_to_the_same_helper_with_the_reasons_and_the_first_try_stays(shop: Shop) -> None:
    job = shop.run()
    short = one(job, "short")
    first, second = short["tries"]
    assert first["check"]["state"] == "sent_back" and first["check"]["reasons"] == ["Grout has 31 and its level is 40, and it is not in the list."]
    assert second["check"]["state"] == "passed" and short["picked"] == 2 and first["who"] == second["who"]
    again = text_of(shop.model.said_to("Stock checker")[-1])
    assert "Your result was checked and came back" in again and "Grout has 31" in again and "Read stock.csv. List every product" in again
    # The same helper: it still has what it did before in front of it.
    assert "wrote to-order.csv" in again
    before, now = (shop.look(job, t["files"][0]["path"]).json() for t in (first, second))
    assert [r[0] for r in before["rows"]] == ["Tiles", "Spacers"] and [r[0] for r in now["rows"]] == ["Tiles", "Grout", "Spacers"]


def test_the_checker_sees_the_brief_the_result_and_the_sources_and_no_word_of_the_maker(shop: Shop) -> None:
    shop.model.turns["Stock checker"] = [[call("ws_write", path="to-order.csv", content="product,short\nTiles,60\nGrout,31,40,9\n"), "SECRET REASONING: I guessed the 60 from memory."]]
    shop.run()
    seen = [text_of(m) for m in shop.model.said_to("checker") if "to-order.csv" in text_of(m) and "answer.md" not in text_of(m)]
    assert seen and not any("SECRET REASONING" in t for t in seen)
    assert any("Read stock.csv. List every product" in t and "The sources: sources/" in t and "Tiles,140,200" in t for t in seen)
    tools = {s["function"]["name"] for who, _, how in shop.model.calls if who == "checker" for s in how["tools"]}
    assert "verdict" in tools and {"ws_read", "table_calc"} <= tools
    assert not tools & {"ws_write", "ws_edit", "web_fetch", "save_record", "add_task", "mail_draft", "ask_person", "plan_job", "start_campaign", "make_deck"}


def test_the_checker_of_a_part_judges_that_part_and_the_last_one_the_whole(shop: Shop) -> None:
    """One found every row right and sent it back, because the other parts of the job "exist nowhere in the result"."""
    from CortexOS.crew import jobs_check

    job = shop.run()
    briefs = [next(str(m["content"]) for m in turn if str(m["content"]).startswith("[brief")) for turn in shop.model.said_to("checker")]
    for n, one_ in enumerate(MONTH_PLAN["steps"], 1):
        told = next(b for b in briefs if one_["brief"][:40] in b and "This is part" in b)
        others = [s["title"] for s in MONTH_PLAN["steps"] if s is not one_]
        assert f"This is part {n} of 4 of a job. Judge it by what was asked for above, and by nothing else." in told
        assert all(title in told.split("are made by others and are not missing here:")[1] for title in others)
        assert told.index("Judge it by what was asked for above") < told.index(MONTH)  # the goal comes last, and as what it is for
    whole = next(b for b in briefs if "answer.md" in b)
    assert MONTH in whole and "This is part" not in whole and job["state"] == "ready"
    # A step that is the whole job has no other parts, and the judge of a race is told the same as a checker.
    assert jobs_check.part_of("All of it", ["Only one"], 0) == []
    part = jobs_check.part_of("All of it", ["One", "Two"], 1)
    assert "This is part 2 of 2 of a job." in jobs_check.judge_brief("Write it.", {1: ["1/a.md"], 2: ["2/a.md"]}, [], part) and "not missing here: One." in part[2]


def test_when_it_does_not_get_better_a_person_looks_and_their_yes_counts(shop: Shop) -> None:
    job = shop.run("New prices for 2027. I am not sure about all of them.", lambda j: [s["state"] for s in j["steps"]].count("needs_you") == 2)
    fits(job)
    read = one(job, "read")
    assert [t["check"]["state"] for t in read["tries"]] == ["sent_back", "unsure"]  # the same reason twice: a third try would not help
    assert read["state"] == "needs_you" and read["why"] == "Seven rows have no source, so their figures are a guess."
    assert one(job, "page")["state"] == "waiting" and one(job, "page")["why"] == "Waits for Read what is there, which needs you."
    # One reason that two steps have is said once.
    assert job["why"] == "Seven rows have no source, so their figures are a guess."
    assert shop.get("next")["kind"] == "unsure"
    shop.model.verdicts = [call("verdict", passed=True, looked="all of it", reasons=[]) for _ in range(4)]
    shop.post(f"/{job['id']}/steps/read/pass")
    shop.post(f"/{job['id']}/steps/work/pass")
    end = shop.until(job["id"], "ready")
    assert one(end, "read")["state"] == "done" and one(end, "read")["why"] == "You passed it." and one(end, "read")["picked"] == 2
    assert shop.post(f"/{job['id']}/steps/read/pass", code=409)["detail"] == "There is nothing open here."


def test_one_step_that_breaks_off_does_not_take_the_others_with_it(shop: Shop) -> None:
    shop.model.turns["Stock checker"] = [[LLMError("503 the model is gone")]]
    job = shop.run(ok="failed")
    fits(job)
    assert [(s["key"], s["state"]) for s in job["steps"]] == [("short", "failed"), ("sales", "done"), ("late", "done"), ("page", "waiting")]
    assert one(job, "short")["why"] == "The AI service is busy." and job["why"] == "What is short: The AI service is busy." and job["ended_at"]
    assert one(job, "page")["why"] == "Waits for What is short, which did not finish."
    # Again is a new helper, from the beginning. Those that are done are not done again.
    calls = len(shop.model.said_to("Sales reader"))
    shop.post(f"/{job['id']}/steps/short/again")
    end = shop.until(job["id"], "ready")
    assert one(end, "short")["state"] == "done" and len(shop.model.said_to("Sales reader")) == calls
    helpers = {t["agent"] for t in shop.jobs.db.tries(job["id"])["short"]}
    assert len(helpers) == 2


def test_stop_one_step_and_the_whole_job(shop: Shop) -> None:
    hold, late = Hold("too late"), Hold("too late")
    shop.model.turns = {"Stock checker": [[hold]], "Writer": [[late]]}
    job = shop.start(shop.make())
    assert hold.reached.wait(10) and late.reached.wait(10)
    got = shop.post(f"/{job['id']}/steps/short/stop")
    assert (one(got, "short")["state"], one(got, "short")["why"]) == ("stopped", "You stopped it.")
    shop.until(job["id"], lambda j: one(j, "sales")["state"] == "done")
    assert shop.get(job["id"])["state"] == "working"
    assert shop.post(f"/{job['id']}/steps/short/stop", code=409)
    whole = shop.post(f"/{job['id']}/stop")
    fits(whole)
    assert whole["state"] == "stopped" and one(whole, "late")["state"] == "stopped" and one(whole, "sales")["state"] == "done" and one(whole, "sales")["files"]
    assert whole["can"]["start"] and not whole["can"]["stop"] and whole["asks"] == []
    hold.go()
    late.go()
    time.sleep(0.3)
    assert shop.get(job["id"])["state"] == "stopped" and not shop.crew.runtime._space_run.get(job["room"])
    # The same Start goes on from there: what was done stays done.
    calls = len(shop.model.said_to("Sales reader"))
    end = shop.start(whole, "ready")
    assert len(shop.model.said_to("Sales reader")) == calls and end["progress"] == {"done": 4, "all": 4}


def test_words_to_a_helper_reach_it_at_work_and_make_it_go_on_when_it_is_done(shop: Shop) -> None:
    hold = Hold(call("ws_read", path="late.csv"))
    shop.model.turns["Writer"] = [[hold, call("ws_write", path="reminders.md", content="# Reminders\n\nHarbour Lane\n"), "Written."]]
    job = shop.start(shop.make())
    assert hold.reached.wait(10)
    shop.post(f"/{job['id']}/steps/late/tell", {"text": "Only Harbour Lane, please."})
    hold.go()
    end = shop.until(job["id"], "ready")
    assert any("Only Harbour Lane, please." in text_of(m) for m in shop.model.said_to("Writer"))
    # Whoever checks it knows what the person said, because it counts more than the brief.
    checks = [text_of(m) for m in shop.model.said_to("checker") if "reminders.md" in text_of(m) and "answer.md" not in text_of(m)]
    assert any("The person said since" in t and "Only Harbour Lane, please." in t for t in checks)
    assert {"at", "text", "bad"} == set(one(end, "late")["did"][0]) and any(d["text"] == "You said: Only Harbour Lane, please." for d in one(end, "late")["did"])
    # After the end the same box is a comment: the step runs again with it, and so does what rests on it.
    shop.post(f"/{job['id']}/steps/late/tell", {"text": "And a word of thanks."})
    more = shop.until(job["id"], "ready")
    assert len(one(more, "late")["tries"]) == 2 and one(more, "late")["notes"][0]["text"] == "And a word of thanks." and one(more, "late")["notes"][0]["done"]
    assert len(one(more, "page")["tries"]) == 2 and len(one(more, "sales")["tries"]) == 1
    assert shop.post(f"/{job['id']}/steps/late/tell", {"text": ""}, 422) and shop.post(f"/{job['id']}/steps/nope/tell", {"text": "x"}, 404)


# -- a race -----------------------------------------------------------------------------------------------


def test_a_race_has_three_ways_one_is_picked_with_a_reason_and_the_person_picks_another(shop: Shop) -> None:
    plan = shop.make(RACE_GOAL, mode="race")
    assert len(plan["steps"]) == 1 and plan["mode"] == "race"
    job = shop.start(plan, "ready")
    fits(job)
    line = job["steps"][0]
    assert [t["who"]["name"] for t in line["tries"]] == ["Quick", "Careful", "Clear"] and line["picked"] == 2
    assert line["who"]["name"] == "Careful" and line["why"] == "It says what happens in the shop, and it works in all three languages."
    assert job["result"]["words"] == LINES["Careful"] and job["result"]["check"]["state"] == "passed"
    assert [t["check"] is None for t in line["tries"]] == [True, False, True]  # a tick is earned: only the picked one was checked
    # Each was told its own way, and whoever picked was not told who made what.
    briefs = [text_of(shop.model.said_to(n)[0]) for n in ("Quick", "Careful", "Clear")]
    assert len({b.split("Your way of working: ")[1].split("\n")[0] for b in briefs}) == 3
    judged = text_of(shop.model.said_to("judge")[-1])
    assert "1: 1/line.md" in judged and not any(n in judged for n in ("Quick", "Careful", "Clear"))
    got = shop.post(f"/{job['id']}/steps/{line['key']}/pick", {"n": 3})
    end = shop.until(job["id"], "ready")
    assert got["steps"][0]["picked"] == 3 and end["result"]["words"] == LINES["Clear"] and end["steps"][0]["who"]["name"] == "Clear" and end["steps"][0]["why"] == "You picked this one."
    assert shop.post(f"/{job['id']}/steps/{line['key']}/pick", {"n": 9}, 422)["detail"] == "There is no such version."


def test_when_nobody_judges_the_person_picks(shop: Shop) -> None:
    shop.model.picks = ["I like the second one best.", "Number two."]
    job = shop.run(RACE_GOAL, "needs_you", mode="race")
    assert job["steps"][0]["why"] == "The judge did not pick one. Compare them and pick yourself." and len(job["steps"][0]["tries"]) == 3
    key = job["steps"][0]["key"]
    assert shop.post(f"/{job['id']}/steps/{key}/pass", code=409)["detail"] == "Pick one of them first."
    shop.post(f"/{job['id']}/steps/{key}/pick", {"n": 1})
    assert shop.until(job["id"], "ready")["result"]["words"] == LINES["Quick"]


def test_an_earlier_version_can_be_picked_and_what_rests_on_it_runs_again(shop: Shop) -> None:
    job = shop.run()
    shop.post(f"/{job['id']}/steps/short/pick", {"n": 1})
    end = shop.until(job["id"], "ready")
    assert one(end, "short")["picked"] == 1 and one(end, "short")["files"][0]["path"] == "short/1/to-order.csv"
    assert len(one(end, "page")["tries"]) == 2 and len(one(end, "sales")["tries"]) == 1
    assert "What you work from has changed since" in text_of(shop.model.said_to("Office Manager")[-1])


# -- the result -----------------------------------------------------------------------------------------------


def test_comments_run_only_their_steps_and_what_rests_on_them(shop: Shop) -> None:
    job = shop.run()
    path = one(job, "sales")["files"][0]["path"]
    got = shop.post(f"/{job['id']}/notes", {"notes": [{"step": "sales", "file": path, "where": "row 3", "text": "Say it in RM."}, {"step": "sales", "file": "", "where": "", "text": "Round to full RM."}]})
    fits(got)
    assert got["state"] == "working" and got["result"] is None and one(got, "page")["state"] == "waiting"
    end = shop.until(job["id"], "ready")
    fits(end)
    assert [len(one(end, k)["tries"]) for k in ("short", "sales", "late", "page")] == [2, 2, 1, 2]
    told = text_of(shop.model.said_to("Sales reader")[-1])
    assert "The person says" in told and "row 3: Say it in RM." in told and "- Round to full RM." in told
    assert [(n["text"], n["done"], n["by"]) for n in one(end, "sales")["notes"]] == [("Say it in RM.", True, {"id": "person", "name": "person"}), ("Round to full RM.", True, {"id": "person", "name": "person"})]
    for bad, code in ([], 422), ([{"step": "sales", "text": ""}], 422), ([{"step": "nope", "text": "x"}], 404):
        shop.post(f"/{job['id']}/notes", {"notes": bad}, code)


def test_a_comment_on_the_words_of_the_whole_writes_only_those_again(shop: Shop) -> None:
    job = shop.run()
    helpers = len([1 for who, _, _ in shop.model.calls if who not in {"plan", "end", "checker"}])
    shop.model.ends = ["Order three products now. Nothing was sent."]
    shop.post(f"/{job['id']}/notes", {"notes": [{"step": "", "text": "Shorter, please."}]})
    end = shop.until(job["id"], "ready")
    assert end["result"]["words"] == "Order three products now. Nothing was sent."
    assert len([1 for who, _, _ in shop.model.calls if who not in {"plan", "end", "checker"}]) == helpers
    told = json.loads(shop.model.said_to("end")[-1][-1]["content"])
    assert told["what has to change in them"] == ["Shorter, please."] and told["your last words"].startswith("November is on one page")


def test_accept_ends_it_puts_the_files_into_the_chat_and_a_comment_opens_it_again(shop: Shop) -> None:
    from CortexOS.crew.workspace import workspace_for

    chat = workspace_for(shop.crew.settings.data_dir, shop.chat)
    chat.write("one-page.md", "mine, from before")
    job = shop.run()
    done = shop.post(f"/{job['id']}/accept")
    fits(done)
    assert done["state"] == "done" and done["can"] == {"edit": False, "start": False, "stop": False, "notes": True, "accept": False}
    assert (chat.root / "one-page.md").read_text() == "mine, from before" and "RM 30,000" in (chat.root / "one-page 2.md").read_text()
    assert not (shop.folder / "spaces" / job["room"] / "desks").exists() and shop.look(job, "page/1/one-page.md").status_code == 200
    assert shop.post(f"/{job['id']}/accept", code=409)["detail"] == "The job has moved on meanwhile."
    shop.post(f"/{job['id']}/notes", {"notes": [{"step": "page", "text": "Put the late payers first."}]})
    assert shop.until(job["id"], "ready")["can"]["accept"]


def test_a_job_that_the_last_check_is_not_sure_about_waits_for_the_person(shop: Shop) -> None:
    ok, no = call("verdict", passed=True, looked="the rows", reasons=[]), call("verdict", passed=False, looked="the whole", reasons=["It does not say who pays late."])
    shop.model.verdicts = [ok, ok, ok, ok, no, no]
    job = shop.run(ok="needs_you")
    fits(job)
    assert job["result"]["check"]["state"] == "unsure" and job["why"] == "It does not say who pays late." and job["can"]["accept"] and job["asks"] == []
    assert len(shop.model.said_to("end")) == 2  # once more with the reasons, and then a person looks
    assert "It does not say who pays late." in text_of(shop.model.said_to("end")[-1])
    assert shop.post(f"/{job['id']}/accept")["state"] == "done"


# -- questions and approvals ---------------------------------------------------------------------------------------


def test_a_question_stands_on_the_job_and_is_answered_where_questions_are(shop: Shop) -> None:
    job = shop.run("Reply to the open customer questions. If you do not know something, ask me.", "needs_you", room="")
    job = shop.until(job["id"], lambda j: len(j["asks"]) == 1 and one(j, "work")["state"] == "done")
    fits(job)
    ask = job["asks"][0]
    assert (ask["kind"], ask["step"], ask["card"]["who"], ask["card"]["question"]) == ("question", "read", "Sales reader", "Which price list counts for Harbour Lane?")
    # The same card is in the list of all questions, with the way to the job.
    listed = [q for q in shop.http.get("/crew/questions").json() if q["id"] == ask["card"]["id"]]
    assert [q["go"] for q in listed] == [f"jobs/{job['id']}"] and shop.get("next") == {"ref": f"job/{job['id']}", "title": job["title"], "kind": "question", "open": f"jobs/{job['id']}"}
    res = shop.http.post(f"/crew/questions/{ask['card']['id']}/answer", json={"picks": ["2"]})
    assert res.status_code == 200 and res.json()["told"] and res.json()["problem"] == ""
    end = shop.until(job["id"], "ready")
    told = text_of(shop.model.said_to("Sales reader")[-1])
    assert 'My answer to "Which price list counts for Harbour Lane?": The new one' in told
    assert len(one(end, "read")["tries"]) == 1 and end["asks"] == []
    assert "The new one" in text_of(next(m for m in shop.model.said_to("checker") if "what-is-there.md" in text_of(m)))


def test_an_approval_stands_on_the_job_and_a_yes_lets_the_helper_go_on(shop: Shop) -> None:
    asks_first(shop.crew)
    page = call("web_fetch", url="https://port.example/tariff-2027")
    shop.model.turns["Stock checker"] = [[page, call("ws_write", path="worked-out.csv", content="thing,where\nnothing,the page was not opened\n"), "The page could not be opened."]]
    job = shop.run("What the port charges in 2027. Look up the tariff.", "needs_you")
    job = shop.until(job["id"], lambda j: len(j["asks"]) == 2)
    fits(job)
    assert {(a["kind"], a["step"], a["card"]["title"]) for a in job["asks"]} == {("approval", "read", "Sales reader wants to open this web page"), ("approval", "work", "Stock checker wants to open this web page")}
    for ask in job["asks"]:
        assert shop.http.post(f"/crew/confirms/{ask['card']['id']}", json={"approved": ask["step"] == "read"}).status_code == 200
    end = shop.until(job["id"], "ready")
    assert [d["bad"] for d in one(end, "read")["did"] if d["text"].startswith("Opening")] == [False]
    assert [d["bad"] for d in one(end, "work")["did"] if d["text"].startswith("Opening")] == [True]


def test_at_the_limit_of_tokens_the_whole_job_asks_and_a_no_stops_it_where_it_is(shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_JOB_TOKENS", "9000")
    job = shop.run(ok="needs_you")
    ask = job["asks"][0]
    assert (ask["kind"], ask["step"], ask["card"]["kind"]) == ("approval", "", "budget")
    shop.http.post(f"/crew/confirms/{ask['card']['id']}", json={"approved": False})
    got = shop.until(job["id"], "stopped")
    assert got["why"] == "It reached its limit of tokens, and you stopped it there. What was made is kept." and got["can"]["start"]
    assert not [s for s in got["steps"] if s["state"] in {"working", "checking", "failed"}]
    monkeypatch.setenv("CREW_JOB_TOKENS", "0")
    assert shop.start(got, "ready")["progress"] == {"done": 4, "all": 4}
