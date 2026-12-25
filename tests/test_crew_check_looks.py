"""Check one by one, reading: one of every kind that waits, made by the real tools, and how each is shown to whom."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest

from CortexOS.crew import (
    check,
    check_kinds,
)
from CortexOS.crew.check_routes import build_check_router
from CortexOS.crew.netie_brain import Person
from tests import crew_check_dev as dev
from tests.crew_check_dev import look, press
from tests.crew_joined import Joined


@pytest.fixture(scope="module")
def full(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    """One of every kind. Tests that only read share it."""
    with pytest.MonkeyPatch.context() as patch:
        made = Joined(tmp_path_factory.mktemp("full"), patch)
        made.ids = dev.fill(made)  # type: ignore[attr-defined]
        yield made
        made.close()


# -- one look for everything ---------------------------------------------------------------------------


def test_everything_that_waits_has_one_look_with_a_result_and_what_a_yes_does(full: Joined) -> None:
    kinds = dev.refs(full.owner)
    assert {"table", "doc", "question", "card", "event", "stock", "run", "draft", "mail", "approval", "task", "deal"} <= set(kinds)
    for kind, ref in kinds.items():
        got = look(full.owner, ref)
        assert got["state"] == "waiting" and got["say"] and "None" not in got["say"], ref
        assert got["result"] or got["beside"] or got["choices"], ref
        assert got["yes"] or got["choices"] or got["step"], ref
        assert (got["yes"] or got["choices"] or {"will": ["-"]})["will"], ref
        if kind not in {"task", "deal", "booking"}:
            assert got["numbers"] or got["steps"] or got["unknown"] or got["asked"], ref
        for x in (got["yes"], got["no"], got["change"]):
            if x:
                path = "/crew" + x["call"]["path"]
                assert any(r.matches({"type": "http", "path": path, "method": x["call"]["method"], "root_path": "", "headers": []})[0].value == 2 for r in full.app.router.routes), path
        assert full.owner.get("/crew/check/still", params={"ref": ref, "seal": got["seal"]}).json()["same"], ref
        text = json.dumps(got)
        assert "\"undefined\"" not in text and "helper:" not in got["say"]


def test_what_a_yes_does_is_the_call_the_thing_has_had_and_there_is_none_of_our_own(full: Joined) -> None:
    for ref in dev.refs(full.owner).values():
        got = look(full.owner, ref)
        for x in (got["yes"], got["no"], got["change"], got["choices"]):
            assert not x or not x["call"]["path"].startswith("/check"), ref
    ours = [(m, r.path) for r in build_check_router(full.crew).routes for m in r.methods if m != "GET" and m != "HEAD"]  # type: ignore[attr-defined]
    assert sorted(ours) == [("POST", "/crew/check/said"), ("POST", "/crew/check/said/{number}/back")]


# -- a yes is for what was shown --------------------------------------------------------------------------


def test_a_run_that_asks_something_else_now_does_not_take_the_old_answer(full: Joined) -> None:
    seen = look(full.owner, dev.refs(full.owner)["run"])
    c = seen["yes"]["call"]
    got = full.owner.post("/crew" + c["path"], json={**c["body"], "seen": c["body"]["seen"] - 1})
    assert got.status_code == 409 and "asks something else now" in got.text


def test_a_press_only_reaches_the_route_of_what_it_was_made_for(full: Joined) -> None:
    kinds = dev.refs(full.owner)
    task, event = look(full.owner, kinds["task"]), look(full.owner, kinds["event"])
    got = full.owner.post("/crew" + event["yes"]["call"]["path"], json=event["yes"]["call"]["body"], headers={"x-crew-shown": f"yes {task['ref']} {task['seal']}"})
    assert got.status_code == 409 and "belongs to something else" in got.text
    for odd in ("", "yes", "yes x y z", "maybe task/T-1 0", f"yes {task['ref']}", "yes ../../x abc", "yes " + "a" * 5000 + " b"):
        assert full.owner.post("/crew" + event["yes"]["call"]["path"], json={"yes": True}, headers={"x-crew-shown": odd}).status_code == 409, odd
    assert look(full.owner, event["ref"])["state"] == "waiting"


# -- private things stay private ----------------------------------------------------------------------------


def test_somebody_who_may_only_read_presses_nothing_and_sees_no_letters(full: Joined) -> None:
    kinds = dev.refs(full.owner)
    for kind in ("table", "doc", "event", "card", "run", "approval"):
        got = look(full.vic, kinds[kind])
        assert got["state"] == "waiting" and got["yes"] is None and got["no"] is None and got["change"] is None and got["cannot"], kind
    for kind in ("mail", "draft"):
        assert look(full.vic, kinds[kind])["over"] == check.NOT_HERE
    seen = look(full.owner, kinds["table"])
    assert press(full.vic, seen).status_code == 403
    assert all(i.get("why") for i in full.vic.get("/crew/check/together", params={"refs": f"{kinds['table']},{kinds['mail']}"}).json()["items"])


def test_a_member_is_told_that_the_yes_to_somebody_elses_step_is_not_theirs(full: Joined) -> None:
    ref = dev.refs(full.owner)["approval"]
    assert "owner" in look(full.ben, ref)["cannot"] and look(full.ben, ref)["yes"] is None and look(full.owner, ref)["yes"]


def test_what_only_an_owner_may_do_is_not_offered_to_a_member(full: Joined, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import signin

    ref = dev.refs(full.owner)["table"]
    assert look(full.ben, ref)["yes"]
    monkeypatch.setattr(signin, "OWNER_WRITES", (*signin.OWNER_WRITES, "/crew/tables"))
    got = look(full.ben, ref)
    assert got["yes"] is None and got["no"] is None and got["cannot"] == "Only an owner can answer this." and look(full.owner, ref)["yes"]
    [one] = full.ben.get("/crew/check/together", params={"refs": ref}).json()["items"]
    assert one["why"] == "There is no yes for it here."


# -- several at once ------------------------------------------------------------------------------------------


def test_nothing_that_goes_out_buys_deletes_or_touches_a_computer_goes_with_others(full: Joined) -> None:
    kinds = dev.refs(full.owner)
    got = {i["ref"].split("/")[0]: i for i in full.owner.get("/crew/check/together", params={"refs": ",".join(kinds.values())}).json()["items"]}
    may = {k for k, i in got.items() if not i["why"]}
    assert may <= {"card", "event", "table", "doc", "task", "note", "report"} and {"card", "event", "table", "doc", "task"} <= may
    for kind in ("draft", "mail", "approval", "question", "stock", "run", "deal"):
        assert got[kind]["why"], kind
    for kind in ("draft", "mail", "approval", "stock", "run"):
        assert look(full.owner, kinds[kind])["alone"], kind  # by a reason of its own, and not only because something else is missing
    assert all(i["yes"]["will"] and i["say"] and i["seal"] for i in got.values() if not i["why"])
    assert full.owner.get("/crew/check/together", params={"refs": ",".join(f"task/T-{n}" for n in range(51))}).status_code == 422


# -- what it rests on ------------------------------------------------------------------------------------------


def test_a_list_of_netie_shows_its_rows_the_query_and_that_no_model_worked_on_it(full: Joined) -> None:
    got = look(full.owner, dev.refs(full.owner)["card"])
    [n] = got["numbers"]
    assert n["sql"] == dev.SQL and n["when"] == "then" and n["rows"][0] == ["M8 bolt", "Klang", "12", "80"] and n["notes"] == []
    assert got["model"] == {"names": [], "calls": 0, "known": True} and got["steps"][-1]["text"].startswith("Read the figures again")
    assert got["say"] == "Netie has a list ready: Reorder list"


# -- what was said, and the way back ------------------------------------------------------------------------------


def test_what_went_out_or_was_answered_has_no_way_back_and_says_so(full: Joined) -> None:
    at = check.At(full.crew, Person("p", "Olga"))
    for kind in ("question", "approval", "computer", "web", "run", "card"):
        got = check_kinds.back(at, {"id": 1, "ref": f"{kind}/x", "came": {"path": "/x"}, "answer": "yes", "state": "said"})
        assert "call" not in got and got["why"].endswith(".")
    for came in ({"path": "/mail/drafts/1/../../x"}, {"path": "https://x"}, {"group": "a b"}, {"group": ["x"]}, {"change": True}, {"send": "1"}, "x", None):
        from CortexOS.crew.check_routes import _came

        assert _came(came) == {} or set(_came(came)) <= {"path"} and ".." not in str(_came(came))


# -- the hard days -----------------------------------------------------------------------------------------------------


def test_strange_names_are_answered_in_words(full: Joined) -> None:
    kinds = list(check.KINDS)
    odd = ["", "x", "table", "table/", "/x", "table/a/b/c", "task/T-99999999", "deal/D-0", "table/" + "9" * 64, "card/..", "doc/%00/x", "stock/99999999999999999999", "mail/99999999999999999999999", "run/x", "app/x", "plan/999999999999999999999", "event/-1", "note/abc", "<b>/x", "task/T-1' OR 1=1", *[f"{k}/x" for k in kinds], *[f"{k}/1/2" for k in kinds], *[f"{k}/{'a' * 64}" for k in kinds]]
    for ref in odd:
        got = full.owner.get("/crew/check/one", params={"ref": ref})
        assert got.status_code == 200 and got.json()["state"] == "over" and got.json()["over"].endswith("."), ref
        assert full.owner.get("/crew/check/still", params={"ref": ref}).status_code == 200
    assert full.owner.get("/crew/check/together", params={"refs": ",".join(odd[:20])}).status_code == 200
