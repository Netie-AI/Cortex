"""A helper of a job starts with a few tools and takes out the rest when it needs it. Nothing that it may use is out of its reach, and nothing
that it may not use comes into it. On the whole company app, because only there are all the tools."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest

from CortexOS.crew import jobs_check, jobs_run, jobs_tools
from tests.crew_jobs_model import RACE_GOAL, asks_first, text_of
from tests.crew_team_fake import call
from tests.test_crew_jobs_people import People

pytest_plugins = ["tests.test_crew.conftest"]
SAVED = call("ws_write", path="a.md", content="# A\n\nAll of it.\n")
PASS = call("verdict", passed=True, looked="All of it", reasons=[])
OWED = "customer,owed\nHarbour Lane,18450\nSunrise Clinic,7320\n"


@pytest.fixture(scope="module")
def here(tmp_path_factory: pytest.TempPathFactory) -> Iterator[People]:
    patch = pytest.MonkeyPatch()
    people = People(tmp_path_factory.mktemp("tools"), patch)
    asks_first(people.crew)
    yield people
    people.app.close()
    patch.undo()


def run(here: People, ann: list[Any], *, files: bool = True, checks: list[Any] | None = None, **more: Any) -> dict[str, Any]:
    """A job of one step by Ann, for Ben. With ``files`` there is one that it works from."""
    here.model.calls.clear()
    sent = []
    if files:
        row = here.ben.post("/crew/docs/files", params={"filename": "owed.csv"}, content=OWED.encode()).json()
        sent = [{"name": row["name"], "url": row["url"]}]
    here.model.turns = {"Ann": [ann], **({"checker": [checks]} if checks else {})}
    return here.start(here.ben, here.small(here.ben, "Who owes us", "Read owed.csv. Write who owes us." if files else "Write who owes us.", files=sent, **more), None)


def offered(here: People, who: str) -> list[set[str]]:
    """What it was offered at each turn."""
    return [{t["function"]["name"] for t in how.get("tools") or []} for name, _, how in here.model.calls if name == who]


DESK = {"ws_ls", "ws_glob", "ws_read", "ws_write", "ws_edit", "table_calc", "ask_person", "more_tools"}


def test_a_step_with_files_starts_with_its_desk_and_the_list_is_short(here: People) -> None:
    job = run(here, [SAVED, "It is written."])
    here.until(here.ben, job["id"], "ready")
    assert offered(here, "Ann") == [DESK, DESK]
    assert offered(here, "checker")[0] == {"ws_ls", "ws_glob", "ws_read", "table_calc", "more_tools", "verdict"}
    letters = {who: max(len(json.dumps(how["tools"], ensure_ascii=False)) for name, _, how in here.model.calls if name == who) for who in ("Ann", "checker")}
    assert letters["Ann"] < 6000 and letters["checker"] < 4500  # it was 32,000 and 11,600


def test_a_step_without_a_file_starts_with_the_facts_of_the_company(here: People) -> None:
    job = run(here, [SAVED, "It is written."], files=False)
    here.until(here.ben, job["id"], "ready")
    assert offered(here, "Ann")[0] == DESK | {"business_figures", "ask_business", "find_records", "read_customer"}


def test_more_tools_are_there_from_the_next_turn_on_and_work(here: People) -> None:
    job = run(here, [call("more_tools", kinds=["web", "mail"]), call("web_fetch", url="https://port.example/x"), SAVED, "It is written."])
    card = here.until(here.ben, job["id"], lambda j: bool(j["asks"]))["asks"][0]["card"]
    assert here.ben.post(f"/crew/confirms/{card['id']}", json={"approved": True}).status_code == 200
    done = here.until(here.ben, job["id"], "ready")
    first, second, *_ = offered(here, "Ann")
    assert first == DESK and {"web_fetch", "web_read", "mail_find", "mail_draft"} <= second and "calendar_read" not in second
    told = text_of(next(m for name, m, _ in here.model.calls[::-1] if name == "Ann"))
    assert "You have them now: " in told and "40 foot container, RM 720" in told
    assert [d["text"] for d in done["steps"][0]["did"]][:3] == ["Reading owed.csv", "Getting more tools", "Opening port.example"]


def test_a_tool_it_may_use_works_when_it_names_it_straight_away(here: People) -> None:
    job = run(here, [call("find_records", kind="accounts"), SAVED, "It is written."])
    here.until(here.ben, job["id"], "ready")
    first, second, *_ = offered(here, "Ann")
    assert "find_records" not in first and {"find_records", "read_customer"} <= second
    assert "does not have that tool" not in text_of(here.model.said_to("Ann")[-1])


@pytest.mark.parametrize("name", ["finish", "send_to_agent", "spawn_agent", "plan_job", "remember", "verdict", "no_such_tool"])
def test_what_no_step_may_use_does_not_come_into_reach(here: People, name: str) -> None:
    job = run(here, [call(name, name="x", message="x", summary="x"), call("more_tools", kinds=["team", "other", name]), SAVED, "It is written."])
    here.until(here.ben, job["id"], "ready")
    told = text_of(here.model.said_to("Ann")[-1])
    assert "DENIED: this helper does not have that tool" in told and "DENIED: say which kinds" in told
    assert not any(name in turn for turn in offered(here, "Ann"))


def test_what_is_switched_off_for_the_lead_is_not_even_on_the_list(here: People) -> None:
    helper = here.owner.post("/crew/bots", json={"name": "Office", "job": "Looks after the office."}).json()["id"]
    got = here.owner.put(f"/crew/bots/{helper}/uses", json={"uses": ["files", "records"]})
    assert got.status_code == 200, got.text
    job = run(here, [call("web_read", url="https://port.example/x"), call("more_tools", kinds=["web"]), SAVED, "It is written."], room=helper)
    here.until(here.ben, job["id"], "ready")
    menu = next(t for name, _, how in here.model.calls if name == "Ann" for t in how["tools"] if t["function"]["name"] == "more_tools")
    assert menu["function"]["parameters"]["properties"]["kinds"]["items"]["enum"] == ["records"]
    assert text_of(here.model.said_to("Ann")[-1]).count("DENIED") == 2


def test_the_checker_can_read_where_the_maker_looked_and_can_never_write(here: People) -> None:
    looks = [call("mail_find", words="Harbour Lane"), SAVED, "It is written."]
    tries = [call("ws_read", path="a.md"), call("ws_write", path="a.md", content="mine"), call("mail_draft", to="x@y.example", subject="x", body="x"), call("more_tools", kinds=["mail", "records"]), PASS]
    job = run(here, looks, checks=tries)
    here.until(here.ben, job["id"], "ready")
    first, *_, last = offered(here, "checker")
    assert {"mail_find", "mail_read"} <= first and not {"mail_draft", "find_records", "ws_write"} & first
    assert {"find_records", "read_customer"} <= last and not {"mail_draft", "save_record", "add_task", "ws_write", "ask_person"} & last
    assert last <= jobs_check.READS | {"more_tools", "verdict"}
    assert text_of(here.model.said_to("checker")[-1]).count("DENIED: this helper does not have that tool") == 2


def test_a_judge_reads_where_the_three_looked(here: People) -> None:
    here.model.calls.clear()
    here.model.turns = {"Quick": [[call("business_figures"), call("ws_write", path="line.md", content="Floors that stay.\n"), "Floors that stay."]]}
    here.start(here.ben, here.make(here.ben, RACE_GOAL, mode="race"))
    assert {"business_figures", "ask_business"} <= offered(here, "judge")[0] and "mail_find" not in offered(here, "judge")[0]


def test_the_same_thing_done_again_is_one_line_with_a_count(here: People) -> None:
    sums = [call("table_calc", sql=f"SELECT {n} AS n FROM owed") for n in range(4)]
    job = run(here, [*sums, SAVED, "It is written."])
    step_ = here.until(here.ben, job["id"], "ready")["steps"][0]
    assert [d["text"] for d in step_["did"]] == ["Reading owed.csv", "Working out numbers, 4 times", "Writing a.md"] and step_["did_total"] == 3
    assert {tuple(sorted(d)) for d in step_["did"]} == {("at", "bad", "text")}


def test_every_tool_of_the_app_is_in_a_kind_or_on_the_desk(here: People) -> None:
    """A new tool that is in no kind can still be taken out, by its name. Here none is: then its kind says what it is for."""
    could = {s["function"]["name"] for s in here.crew.runtime._toolspecs(False)} - jobs_run.NOT_IN_A_JOB
    assert jobs_tools.OTHER not in jobs_tools.kinds(could - jobs_tools.DESK) and len(could) > 45
    assert set(jobs_tools.kinds({"some_new_tool"})) == {jobs_tools.OTHER} and jobs_tools.take({"kinds": "other"}, {"some_new_tool"})[0] == {"some_new_tool"}
    assert jobs_tools.near({"some_new_tool"}, {"some_new_tool", "another_one"}) == {"some_new_tool"}  # and not all that is in no kind
    assert jobs_tools.spec([]) is None  # nothing left to bring, no tool for it
