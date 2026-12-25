"""A checker or a judge that says it in words and forgets its tool is told once, where all it has read still stands. Its words are never a
verdict. And a step that ends with something code can see to be wrong puts it right in the same way, before it costs a new try."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import jobs_run
from tests.crew_jobs_model import RACE_GOAL, Shop, one, step
from tests.crew_team_fake import call

pytest_plugins = ["tests.test_crew.conftest"]
SAVED = call("ws_write", path="a.md", content="# A\n\nAll of it.\n")
SMALL = {"title": "Small", "steps": [step("a", "Write A", "Ann", "a.md", "Write it.")]}
READ, PASS = call("ws_read", path="a.md"), call("verdict", passed=True, looked="All of it", reasons=[])


@pytest.fixture()
def shop(tmp_path: Path, crew_env: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[Shop]:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    for name in ("CREW_JOB_TOKENS", "CREW_ROUTINES", "CREW_DMS_SPACE", "CREW_MANY_COMPANIES"):
        monkeypatch.delenv(name, raising=False)
    here = Shop(tmp_path)
    yield here
    here.close()


def small(shop: Shop, *checks: list[Any], ann: list[Any] | None = None) -> dict[str, Any]:
    shop.model.plans, shop.model.turns = [SMALL], {"Ann": [ann or [SAVED, "A is written."]], "checker": list(checks)}
    return shop.run("Write A.", lambda j: j["state"] in {"ready", "needs_you", "failed"})


def asked(shop: Shop, who: str) -> list[tuple[list[dict[str, Any]], dict[str, Any]]]:
    return [(m, how) for name, m, how in shop.model.calls if name == who]


def helpers(shop: Shop, job: dict[str, Any], part: str) -> list[str]:
    return [a["name"] for a in shop.crew.store.list_agents(job["room"]) if a["capability"] == f"job:{part}"]


def test_a_checker_that_answers_in_words_is_told_once_to_use_its_tool(shop: Shop) -> None:
    job = small(shop, [READ, "The result checks out.", PASS])
    assert job["state"] == "ready" and one(job, "a")["tries"][0]["check"]["state"] == "passed"
    read, words, told = asked(shop, "checker")  # one more call, no second checker, and nothing is read again
    assert helpers(shop, job, "check") == ["Checker"]
    assert {t["function"]["name"] for t in words[1]["tools"]} > {"ws_read", "verdict"} and "tool" not in words[1]
    assert [t["function"]["name"] for t in told[1]["tools"]] == ["verdict"] and told[1]["tool"] == "verdict"
    # The same conversation: all that it had read, then its words, then the one thing that was still missing.
    assert told[0][: len(words[0])] == words[0] and told[0][-2] == {"role": "assistant", "content": "The result checks out."}
    assert "verdict" in told[0][-1]["content"] and told[0][-1]["role"] == "user" and len(told[0]) == len(words[0]) + 2


def test_what_it_said_in_words_can_be_no_and_goes_back_as_one(shop: Shop) -> None:
    shop.model.turns = {}
    job = small(shop, [READ, "There is no date in it.", call("verdict", passed=False, looked="All of it", reasons=["There is no date in it."])], [READ, PASS])
    tries = one(job, "a")["tries"]
    assert [t["check"]["state"] for t in tries] == ["sent_back", "passed"] and tries[0]["check"]["reasons"] == ["There is no date in it."]


def test_a_provider_that_cannot_be_told_which_tool_is_asked_in_words_only(shop: Shop) -> None:
    shop.model.cannot_force = True
    job = small(shop, [READ, "The result checks out.", PASS])
    assert job["state"] == "ready" and helpers(shop, job, "check") == ["Checker"]
    *_, forced, plain = asked(shop, "checker")
    assert forced[1]["tool"] == "verdict" and "tool" not in plain[1] and plain[0] == forced[0] and [t["function"]["name"] for t in plain[1]["tools"]] == ["verdict"]


@pytest.mark.parametrize("words", ["It checks out.", '{"passed": true, "looked": "all of it", "reasons": []}', 'verdict(passed=True, looked="all of it")', "", "PASSED"])
def test_words_are_never_a_verdict(shop: Shop, words: str) -> None:
    job = small(shop, *[[READ, *[words] * 6]] * 2)
    assert (job["state"], job["why"]) == ("needs_you", jobs_run.NOT_CHECKED) and one(job, "a")["tries"][0]["check"]["state"] == "unsure"
    assert helpers(shop, job, "check") == ["Checker", "Checker_2"]  # told once each, and then it is a person's turn
    assert sum(how.get("tool") == "verdict" for _, how in asked(shop, "checker")) >= 2 and len(asked(shop, "checker")) <= 10


def test_a_checker_that_looked_at_nothing_is_sent_to_look_first(shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jobs_run, "OPEN_ALL", 0)  # as with a result that is too big to lie open
    job = small(shop, ["I am sure it is fine.", READ, PASS])
    assert job["state"] == "ready" and helpers(shop, job, "check") == ["Checker"]
    first, told, last = asked(shop, "checker")
    assert "tool" not in told[1] and {t["function"]["name"] for t in told[1]["tools"]} == {t["function"]["name"] for t in first[1]["tools"]}
    assert "open" in told[0][-1]["content"].lower() and last[0][-1]["role"] == "tool"


def test_a_judge_that_answers_in_words_is_told_once_too(shop: Shop) -> None:
    reads = [call("ws_read", path=f"{n}/line.md") for n in (1, 2, 3)]
    shop.model.turns = {"judge": [[reads, "The second one is the best.", call("pick_best", n=2, why="It fits all three languages.")]]}
    job = shop.run(RACE_GOAL, mode="race")
    line = job["steps"][0]
    assert line["picked"] == 2 and line["why"] == "It fits all three languages." and helpers(shop, job, "judge") == ["Judge"]
    assert [t["function"]["name"] for t in asked(shop, "judge")[-1][1]["tools"]] == ["pick_best"] and asked(shop, "judge")[-1][1]["tool"] == "pick_best"


def test_a_judge_that_never_uses_its_tool_leaves_it_to_the_person(shop: Shop) -> None:
    reads = [call("ws_read", path=f"{n}/line.md") for n in (1, 2, 3)]
    shop.model.turns = {"judge": [[reads, "The second one.", "I said the second one."]] * 2}
    job = shop.run(RACE_GOAL, "needs_you", mode="race")
    assert job["why"] == jobs_run.NO_PICK and job["steps"][0]["picked"] is None and helpers(shop, job, "judge") == ["Judge", "Judge_2"]


def test_the_model_call_names_the_tool_the_way_the_provider_wants_it(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    from types import SimpleNamespace

    from CortexOS.crew import llm

    sent: list[dict[str, Any]] = []

    async def acompletion(**kwargs: Any) -> Any:
        sent.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="x", tool_calls=[]), finish_reason="stop")], usage=None)

    monkeypatch.setattr(llm, "call_path", lambda model: llm.PATH_DIRECT)
    monkeypatch.setattr(llm, "_litellm", lambda: SimpleNamespace(acompletion=acompletion, completion_cost=lambda **_: 0.0))
    spec = {"type": "function", "function": {"name": "verdict", "parameters": {}}}
    asyncio.run(llm.chat("test/x", [], tools=[spec], tool="verdict"))
    asyncio.run(llm.chat("test/x", [], tools=[spec]))
    assert sent[0]["tool_choice"] == {"type": "function", "function": {"name": "verdict"}} and "tool_choice" not in sent[1]


# -- a step that code can see to be wrong --------------------------------------------------------------------------

LATE = "customer,days,owed\nHarbour Lane,31,18450\nSunrise Clinic,12,7320\nTembusu,9,2210\n"
TABLE = {"title": "Late", "steps": [step("a", "Who pays late", "Ann", "late.csv", "List who pays late.")]}


def late(shop: Shop, *ann: list[Any]) -> dict[str, Any]:
    shop.model.plans, shop.model.turns = [TABLE], {"Ann": list(ann)}
    return shop.run("Who pays late?", lambda j: j["state"] in {"ready", "needs_you", "failed"})


def test_a_figure_that_no_file_has_is_put_right_in_one_more_turn_and_not_in_a_new_try(shop: Shop) -> None:
    table = call("ws_write", path="late.csv", content=LATE)
    job = late(shop, [table, "Three customers owe 61,300 together.", "Three customers owe 27,980 together."])
    tries = one(job, "a")["tries"]
    assert job["state"] == "ready" and [t["words"] for t in tries] == ["Three customers owe 27,980 together."]
    turns = asked(shop, "Ann")
    assert len(turns) == 3 and "61,300 is in the words and in no file." in turns[-1][0][-1]["content"]
    assert len(turns[-1][1]["tools"]) == len(turns[0][1]["tools"])  # it may have to change the file, so it keeps its tools
    assert len(asked(shop, "checker")) == 1 and tries[0]["check"]["state"] == "passed"  # and nobody checked the wrong one


def test_a_file_that_is_not_there_is_asked_for_before_the_step_ends(shop: Shop) -> None:
    job = late(shop, ["It is all done.", call("ws_write", path="late.csv", content=LATE), "Three customers pay late."])
    assert job["state"] == "ready" and len(one(job, "a")["tries"]) == 1
    assert "late.csv was not saved." in asked(shop, "Ann")[1][0][-1]["content"]


def test_it_is_told_once_and_then_it_is_a_new_try(shop: Shop) -> None:
    table = call("ws_write", path="late.csv", content=LATE)
    job = late(shop, [table, "They owe 61,300.", "They really owe 61,300."], ["They owe 27,980."])
    tries = one(job, "a")["tries"]
    assert [(t["words"], t["check"]["state"]) for t in tries] == [("They really owe 61,300.", "sent_back"), ("They owe 27,980.", "passed")]
    assert tries[0]["check"]["reasons"] == ["61,300 is in the words and in no file."]


def test_when_the_first_look_breaks_the_helper_does_not(shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import jobs_check

    really, broke = jobs_check.look, []

    def look(*args: Any, **how: Any) -> Any:
        if not broke:
            broke.append(1)
            raise OSError("the disk")
        return really(*args, **how)

    monkeypatch.setattr(jobs_check, "look", look)
    job = late(shop, [call("ws_write", path="late.csv", content=LATE), "Three customers pay late."])
    assert broke and job["state"] == "ready" and len(one(job, "a")["tries"]) == 1


def test_a_helper_that_asked_the_person_only_rests(shop: Shop) -> None:
    question = call("ask_person", question="Which month?", options=[{"label": "November"}, {"label": "December"}])
    shop.model.plans, shop.model.turns = [TABLE], {"Ann": [[question, "I asked which month.", "It is November, so I am done.", call("ws_write", path="late.csv", content=LATE), "Three customers pay late."]]}
    job = shop.run("Who pays late?", "needs_you")
    assert job["asks"][0]["kind"] == "question" and len(asked(shop, "Ann")) == 2
    card = job["asks"][0]["card"]
    assert shop.http.post(f"/crew/questions/{card['id']}/answer", json={"picks": [card["options"][0]["id"]]}).status_code == 200
    assert len(one(shop.until(job["id"], "ready"), "a")["tries"]) == 1
    assert "late.csv was not saved." in asked(shop, "Ann")[3][0][-1]["content"]  # with the answer it is as it is for everybody


def test_what_follows_from_a_table_at_a_glance_may_be_said(tmp_path: Path) -> None:
    from CortexOS.crew.jobs_check import look

    path = tmp_path / "late.csv"
    path.write_text("customer,kind,owed\nHarbour Lane,shop,18450\nSunrise Clinic,clinic,7320\nTembusu,shop,2210\n", encoding="utf-8")
    fine = ("18,450 and 7,320 are 25,770.", "All of it is 27,980.", "The two shops owe 20,660.", "Harbour Lane owes 11,130 more than Sunrise Clinic.", "It is 28k in all.")
    assert [look({"late.csv": path}, said).wrong for said in fine] == [[]] * len(fine)
    assert look({"late.csv": path}, "They owe 25,771 and 31,000.").wrong == ["25,771 is in the words and in no file.", "31,000 is in the words and in no file."]
    # In a long table two figures come to nearly anything, so there it has to stand in a file.
    path.write_text("n,owed\n" + "".join(f"{n},{1000 + 37 * n}\n" for n in range(40)), encoding="utf-8")
    assert look({"late.csv": path}, "Two of them owe 2,111 together.").wrong == ["2,111 is in the words and in no file."]
