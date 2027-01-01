"""From a sentence to a picture: the whole set of sentences, a stand-in model that is clumsy, and changes in words and by pressing."""

from __future__ import annotations

import json
import random
from typing import Any

import pytest

from CortexOS.crew import flow_steps, flow_words, machines, netie_work
from CortexOS.crew.flow_words import NotDrawn
from CortexOS.crew.netie_brain import BrainError, plain_key
from tests.crew_flow_set import LAST, LATER, SET, WAYS, StandIn, run, sensible, world


def ids(c: Any) -> str:
    return c.say.encode("ascii", "replace").decode()[:50]


@pytest.mark.parametrize("case", [*SET, *LATER, *LAST], ids=ids)
def test_by_the_rules_alone(case: Any) -> None:
    assert run(case, None) == ""


@pytest.mark.parametrize("way", WAYS)
def test_with_a_model_that_is_clumsy(way: str) -> None:
    """However it answers, every sentence ends in a good picture or in a refusal that says what would work."""
    assert [(ids(c), why) for c in SET if (why := run(c, StandIn(way)))] == []


def test_the_set_is_large_enough_and_holds_what_it_must() -> None:
    assert len(SET) >= 40 and sum(c.refuse for c in SET) >= 8 and sum(bool(c.note) for c in SET) >= 5
    assert sum(not c.say.isascii() for c in SET) >= 3


def test_a_wrong_answer_is_told_once_with_the_exact_fault() -> None:
    model = StandIn("a wrong column, right the second time")
    flow_words.draw("Show me the late tasks", world(), model)
    assert len(model.asked) == 2
    assert 'there is no column "profit margin". The columns are: task, what, due_on, owner, customer.' in model.asked[1]["what is wrong with it"][0]
    model = StandIn("wrong both times")
    _body, _notes, by = flow_words.draw("Show me the late tasks", world(), model)
    assert len(model.asked) == 2 and by == "rules"


def test_what_must_not_happen_is_never_put_to_a_model() -> None:
    model = StandIn("tidy answers")
    for say in ("delete old customers", "pay all suppliers", "buy 20 pallets from the supplier", "change all prices by 10%", "send it to everybody"):
        with pytest.raises(NotDrawn) as no:
            flow_words.draw(say, world(), model)
        assert no.value.offer and not model.asked
        for offer in no.value.offer:  # what is offered does work
            flow_words.draw(offer, world(), None)


def test_types_decide_what_goes_where() -> None:
    body = {"name": "x", "steps": [{"id": "a", "does": "read_figures", "with": {}}, {"id": "b", "does": "show_rows", "with": {"table": {"from": "a"}}}]}
    assert flow_words.look(body, world()) == ['In step b ("Show you the list"): "table" must be rows from a step that gives a table, and step a gives the business figures.']


@pytest.mark.parametrize("step", ["send_email", "pay_invoice", "delete_rows", "order_stock", "update_prices"])
def test_a_model_cannot_bring_in_a_step(step: str) -> None:
    answer = json.dumps({"name": "x", "steps": [{"id": "a", "does": "read_tasks"}, {"id": "b", "does": step, "with": {"table": "a"}}]})
    with pytest.raises(NotDrawn) as no:
        flow_words.draw("please do the special thing for me", world(), lambda *_: answer)
    assert "Nothing can send, pay, buy, delete or change a record." in str(no.value)


def test_no_answer_and_nonsense_fall_back_to_the_rules() -> None:
    def down(*_: Any) -> str:
        raise TimeoutError

    for ask in (down, lambda *_: "", lambda *_: "null", lambda *_: "[1,2]", lambda *_: '{"steps": "all"}', lambda *_: "{" * 3000):
        body, _, by = flow_words.draw("Show me the late tasks", world(), ask)
        assert by == "rules" and [s["does"] for s in body["steps"]] == ["read_tasks", "show_rows"]


def test_keep_columns_that_are_not_names_do_not_break_look() -> None:
    """A fuzz body can set columns to a number, or put a number in the list. look() answers; it does not raise."""
    w = world()
    for asked in (5, -3, True, None, ["Plate", 2], "Plate, Driver"):
        body = flow_words.tidy({"name": "Vans", "steps": [{"id": "s1", "does": "read_table", "with": {"name": "Vehicles"}}, {"id": "s2", "does": "keep_columns", "with": {"table": "s1", "columns": asked}}, {"id": "s3", "does": "show_rows", "with": {"table": "s2"}}]})
        wrong = flow_words.look(body, w)
        assert isinstance(wrong, list)
        cols = flow_words.columns(body, w)
        assert cols["s1"] == ["Vehicle", "Plate", "Driver", "State", "Permit runs out", "Costs this year"]
    assert plain_key(5) == "5" and plain_key(None) == ""
    assert netie_work.find_column(["Plate", "Driver"], 2) is None


def test_a_thousand_strange_answers_never_break_it() -> None:
    """Whatever a model sends, it is a checked workflow or a plain refusal."""
    flow_steps.register()
    machines.register()  # later parts add steps; the fuzz list must not depend on which test ran first
    rng = random.Random(4)
    does = [*netie_work.ACTIONS, "send_email", "", None, 7, "READ TASKS", "read-tasks"]
    inputs = ["table", "figures", "talk", "from", "name", "by", "days", "is", "column", "columns", "with", "first", "second", "about", "which", "question"]

    def value(deep: int = 0) -> Any:
        pick = rng.randrange(11)
        return ["s1", {"from": "s1"}, {"from": "s9"}, 5, -3, None, True, ["a", 2], "x" * 400, {"a": value(deep + 1)} if deep < 3 else 1, "Vehicles"][pick]

    good = 0
    for _ in range(1500):
        raw = {"name": value(), "at": rng.choice(["", "25:00", "8:15", 9, None]), "days": rng.choice([[], "mon", ["Monday", "xyz"], 3, None]), "steps": [{"id": rng.choice(["s1", "s2", None, 3]), "does": rng.choice(does), "with": {rng.choice(inputs): value() for _ in range(rng.randrange(4))} if rng.random() < 0.9 else value()} for _ in range(rng.randrange(12))]}
        body = flow_words.tidy(raw)
        if not flow_words.look(body, world()):
            good += 1
            made = netie_work.check_workflow(body)
            assert len(made["steps"]) <= flow_words.MOST_STEPS and made["steps"][-1]["does"] in netie_work.MAKES
            json.dumps(made)
    assert good > 20


def test_the_time_that_was_said_is_kept_when_the_model_leaves_it_out() -> None:
    answer = json.dumps({"name": "Late", "steps": [{"id": "a", "does": "read_tasks", "with": {"which": "late"}}, {"id": "b", "does": "show_rows", "with": {"table": "a"}}]})
    body, notes, _ = flow_words.draw("Every Friday show me the late jobs", world(), lambda *_: answer)
    assert (body["at"], body["days"]) == ("08:00", ["fri"]) and notes == ["You did not say a time, so it is 08:00."]
    back = json.loads(answer) | {"at": "09:00", "days": ["mon"]}
    body, _, _ = flow_words.draw("show me the late jobs", world(), lambda *_: json.dumps(back))
    assert (body["at"], body["days"]) == ("", [])


def test_once_a_month_is_said_and_not_guessed() -> None:
    body, notes, _ = flow_words.draw("Every month make the slides", world(), None)
    assert body["at"] == "" and "Once a month is not possible yet" in notes[0]


def test_what_nobody_brought_in_is_said() -> None:
    bare = flow_words.World(can=lambda does: "no" if does in {"ask_data", "read_table", "look_at_stock", "research", "write_film"} else "")
    for say, word in (("Every Monday, list who owes us money", "invoices"), ("show me what runs low in the stock", "stock")):
        with pytest.raises(NotDrawn, match=word):
            flow_words.draw(say, bare, None)
    assert len(flow_words.ready_made(bare)) >= 5
    assert len(flow_words.ready_made(world())) >= 8


# -- changes in words ---------------------------------------------------------------------


def drawn(say: str) -> dict[str, Any]:
    return flow_words.draw(say, world(), None)[0]


LINES = "Every Friday, look at late jobs, write one line to each customer, and show me"


@pytest.mark.parametrize(("say", "words", "has", "when"), [
    (LINES, "ask me first", ["read_tasks", "ask_person", "write_lines"], ("08:00", ["fri"])),
    (LINES, "only the first 5", ["read_tasks", "top_rows", "write_lines"], ("08:00", ["fri"])),
    (LINES, "every monday and thursday at 9:30", ["read_tasks", "write_lines"], ("09:30", ["mon", "thu"])),
    (LINES, "also make an excel list", ["read_tasks", "write_lines", "make_list", "put_together"], ("08:00", ["fri"])),
    (LINES, "make a list instead", ["read_tasks", "make_list"], ("08:00", ["fri"])),
    (LINES, "wait until monday before you write", ["read_tasks", "wait_day", "write_lines"], ("08:00", ["fri"])),
    (LINES, "only when i ask", ["read_tasks", "write_lines"], ("", [])),
    (LINES, "tanya saya dulu", ["read_tasks", "ask_person", "write_lines"], ("08:00", ["fri"])),
    ("make slides for the meeting", "with what the team said in the room", ["read_figures", "read_room", "make_slides"], ("", [])),
    ("late jobs in excel and also slides", "with what the team said in the room", ["read_tasks", "make_list", "read_figures", "read_room", "make_slides", "put_together"], ("", [])),
    ("late jobs in excel and also a short summary", "without the summary", ["read_tasks", "make_list"], ("", [])),
    ("Look at the late jobs, let me choose, then write one line to each customer", "do not ask me", ["read_tasks", "write_lines"], ("", [])),
])  # fmt: skip
def test_a_change_in_words(say: str, words: str, has: list[str], when: tuple[str, list[str]]) -> None:
    new, _ = flow_words.change(drawn(say), words, world(), None)
    assert sorted(s["does"] for s in new["steps"]) == sorted(has) and (new["at"], new["days"]) == when
    assert netie_work.check_workflow(json.loads(json.dumps(new))) == new


def test_a_change_that_must_not_be() -> None:
    with pytest.raises(NotDrawn, match="Nothing is sent"):
        flow_words.change(drawn(LINES), "and send it to everybody", world(), None)
    with pytest.raises(NotDrawn, match="does not delete"):
        flow_words.change(drawn(LINES), "then delete the customers", world(), None)
    with pytest.raises(NotDrawn, match="did not understand"):
        flow_words.change(drawn(LINES), "make it nicer", world(), None)
    with pytest.raises(BrainError, match="already"):
        flow_words.change(drawn(LINES), "every friday at 8:00", world(), None)


def test_a_change_the_rules_do_not_know_goes_to_the_model_and_is_checked() -> None:
    was = drawn("Show me the late tasks")
    good = {**was, "steps": [was["steps"][0], {"id": "k", "does": "keep_rows", "with": {"table": "s1", "column": "owner", "is": "Mei"}}, {"id": "e", "does": "show_rows", "with": {"table": "k"}}]}
    new, _ = flow_words.change(was, "Mei is the one I care about", world(), lambda *_: json.dumps(good))
    assert [s["does"] for s in new["steps"]] == ["read_tasks", "keep_rows", "show_rows"]
    bad = {**was, "steps": [*was["steps"], {"id": "x", "does": "send_email", "with": {}}]}
    with pytest.raises(NotDrawn, match="did not work out"):
        flow_words.change(was, "Mei is the one I care about", world(), lambda *_: json.dumps(bad))


# -- by pressing a card ------------------------------------------------------------------------


def test_only_what_fits_is_offered_and_each_offer_works() -> None:
    """For every picture of the set, every card and every offer: pressing it gives a workflow that passes the check."""
    w, seen = world(), 0
    make = {"instead": flow_words.swap, "after": flow_words.put_after, "also": flow_words.also_make}
    for case in SET:
        if case.refuse:
            continue
        body = drawn(case.say)
        for step in body["steps"]:
            got = flow_words.fitting(body, step["id"], w)
            for how, build in make.items():
                for x in got[how]:
                    assert netie_work.ACTIONS[x["does"]][2] == (netie_work.ACTIONS[step["does"]][2] if how != "also" else "draft")
                    given = {**x["with"], **{k: "A-1" if k == "customer" else next((o["value"] for f in x["fields"] if f["name"] == k for o in f.get("options", []) if o["value"]), "something") for k in x["needs"]}}
                    netie_work.check_workflow(flow_words.finished(build(body, step["id"], x["does"], given), w))
                    seen += 1
            if got["can_go"]:
                netie_work.check_workflow(flow_words.finished(flow_words.take_out(body, step["id"]), w))
            assert {f["name"] for f in got["fields"]} == {k for k, (kind, _) in flow_words.takes(step["does"]).items() if kind not in netie_work.PASSED}
    assert seen > 1000


def test_what_does_not_fit_is_refused_also_when_it_is_sent_by_hand() -> None:
    body = drawn("Show me the late tasks")
    with pytest.raises(BrainError, match="does not fit"):
        flow_words.swap(body, "s1", "read_figures", {})
    with pytest.raises(BrainError, match="does not fit"):
        flow_words.put_after(body, "s1", "write_film", {})
    with pytest.raises(BrainError, match="needs this step"):
        flow_words.take_out(body, "s1")
    with pytest.raises(BrainError, match="not there"):
        flow_words.swap(body, "s77", "read_deals", {})


def test_nine_steps_are_the_most() -> None:
    body = drawn("Show me the late tasks")
    for _ in range(7):
        body = flow_words.put_after(body, "s1", "top_rows", {"how_many": 5})
    assert len(body["steps"]) == 9 and not flow_words.look(body, world())
    assert not flow_words.fitting(body, "s1", world())["after"]
    with pytest.raises(NotDrawn, match="9 are the most"):
        flow_words.finished(flow_words.put_after(body, "s1", "top_rows", {"how_many": 5}), world())


def test_another_part_brings_a_step() -> None:
    """What the warehouse or the apps do: one call, and the step can be said, drawn, offered and checked."""
    def runs(_ctx: Any, _w: Any) -> dict[str, Any]:
        return netie_work.rows_table("Trucks", [{"truck": "Lorry 1", "day": "2026-12-24"}])

    try:
        netie_work.add_step("read_trucks", netie_work.Step("Read the trucks", {}, "table", runs, columns=("truck", "day"), picture="stock"))
        assert "read_trucks" in {x["does"] for x in flow_words.fitting(drawn("Show me the late tasks"), "s1", world())["instead"]}
        body = {"name": "Trucks", "steps": [{"id": "a", "does": "read_trucks"}, {"id": "b", "does": "show_rows", "with": {"table": "a"}}]}
        assert flow_words.finished(flow_words.tidy(body), world())["steps"][0]["does"] == "read_trucks"
        assert "read_trucks" in flow_words._menu(world())
        for name in ("send_truck", "buy_truck", "delete_rows", "x"):
            with pytest.raises(ValueError, match="cannot be a step"):
                netie_work.add_step(name, netie_work.Step("x", {}, "table", runs))
        with pytest.raises(ValueError, match="own"):
            netie_work.add_step("read_tasks", netie_work.Step("x", {}, "table", runs))
        with pytest.raises(ValueError, match="check"):
            netie_work.add_step("make_truck", netie_work.Step("x", {}, "draft", runs))
    finally:
        netie_work.ACTIONS.pop("read_trucks", None)
        netie_work.ADDED.pop("read_trucks", None)


def test_no_step_there_is_sends_or_deletes() -> None:
    flow_steps.register()
    assert not [a for a in netie_work.ACTIONS if netie_work._NEVER.search(a)]
    assert sensible(SET[0], drawn(SET[0].say), []) == ""
