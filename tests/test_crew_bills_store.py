"""Saved checks of Match bills under pressure: two people at once, a program that is stopped halfway, and a year of lines."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import ask_store, bills_make, bills_store, bills_work, file_read
from CortexOS.crew.bills_store import BILLS as KIND
from CortexOS.crew.bills_store import Checks
from CortexOS.crew.docs_files import Files
from CortexOS.crew.docs_store import DocsStore
from CortexOS.crew.docs_text import DocError
from CortexOS.crew.netie_brain import Person
from tests.crew_bills_make import BILLS, CAME, ORDERS

BEN, ANN = Person("ben", "Ben", "member"), Person("ann", "Ann", "member")
MANY = 24


class House:
    """A company folder with files, as the page Files keeps them."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.data = folder, dict[str, str]()
        self.wait: Callable[[str], None] = lambda _id: None
        self.open()

    def open(self) -> None:
        """As after a start of the program."""
        self.checks = Checks(Files(DocsStore(self.folder)))

    def reads(self, file_id: str) -> tuple[str, file_read.FileText, str]:
        self.wait(file_id)
        return file_id, file_read.read(file_id, self.data[file_id].encode()), ""

    def new(self, **files: str) -> str:
        self.data |= {f"{k}.csv": v for k, v in files.items()}
        return self.checks.new(KIND, [f"{k}.csv" for k in files], BEN, self.reads, title="Bills")

    def row(self, check_id: str) -> sqlite3.Row:
        with self.checks.db() as db:
            return db.execute("SELECT * FROM checks WHERE id = ?", (check_id,)).fetchone()  # type: ignore[no-any-return]


@pytest.fixture
def house(tmp_path: Path) -> Iterator[House]:
    yield House(tmp_path)


def dear(n: int = MANY, start: int = 0) -> tuple[str, str]:
    """Orders at 1.00 and invoices at 1.10, ten of each item: 1.00 too much on every line."""
    orders = ORDERS + "".join(f"PO-1,S One,I-{i},Part {i},10,pc,1.00,RM\n" for i in range(start, start + n))
    return orders, BILLS + "".join(f"K-{i},1/12/2026,PO-1,S One,I-{i},Part {i},10,pc,1.10,11.00,RM\n" for i in range(start, start + n))


def both(*jobs: Callable[[], Any]) -> list[Any]:
    with ThreadPoolExecutor(len(jobs)) as pool:
        return [f.result() for f in [pool.submit(j) for j in jobs]]


# -- two people at once ---------------------------------------------------------------------------


def test_two_people_answer_at_once_and_no_answer_is_lost(house: House) -> None:
    orders, bills = dear()
    c = house.new(orders=orders, bills=bills)
    ids = [f["id"] for f in house.checks.view(c, "ben")["findings"]]
    assert len(ids) == MANY

    def say(me: Person, mine: list[str]) -> None:
        for i in mine:
            house.checks.tick(c, [i], "ignore", f"fine for {me.name}", me)

    both(lambda: say(BEN, ids[::2]), lambda: say(ANN, ids[1::2]))
    seen = house.checks.view(c, "ben")
    assert [f["tick"]["who"] for f in seen["findings"] if f["id"] in ids[::2]] == ["Ben"] * 12 and sum(f["tick"].get("who") == "Ann" for f in seen["findings"]) == 12
    assert seen["totals"] == [] and house.checks.listing("ann")[0]["totals"] == [] and seen["open"] == 0


def test_two_people_put_lines_right_at_once_and_an_answer_during_the_work_stays(house: House, monkeypatch: pytest.MonkeyPatch) -> None:
    orders, bills = dear(12)
    c = house.new(orders=orders, bills=bills)
    view = house.checks.view(c, "ben")
    doc = next(d["id"] for d in view["docs"] if d["kind"] == "invoice")
    slow = bills_work.run

    def run(do: str, job: Any, bodies: Any) -> Any:
        time.sleep(0.02)  # the work takes a while, and somebody answers meanwhile
        return slow(do, job, bodies)

    monkeypatch.setattr(bills_work, "run", run)

    def right(me: Person, rows: range) -> None:
        for n in rows:
            house.checks.fix(c, {"doc": doc, "cells": {str(n): {"price": "1.00", "amount": "10.00"}}}, me)

    last = next(f["id"] for f in view["findings"] if f["item"] == "I-11")
    both(lambda: right(BEN, range(2, 7)), lambda: right(ANN, range(7, 12)), lambda: [time.sleep(0.05), house.checks.tick(c, [last], "agreed", "", ANN)], lambda: [house.checks.view(c, "ann") for _ in range(30)])
    seen = house.checks.view(c, "ben")
    assert [(f["money"], f["tick"].get("state")) for f in seen["findings"]] == [("1.00", None), ("1.00", "agreed")], "ten of twelve lines were put right by the two"
    assert sum(1 for x in house.checks.lines(c, doc, 0, "ben")["rows"] if x["yours"]) == 10


def test_an_answer_given_while_the_check_is_worked_out_is_in_the_list_too(house: House, monkeypatch: pytest.MonkeyPatch) -> None:
    orders, bills = dear(2)
    c = house.new(orders=orders, bills=bills)
    first, run = house.checks.view(c, "ben")["findings"][0]["id"], bills_work.run

    def meanwhile(do: str, job: Any, bodies: Any) -> Any:
        made = run(do, job, bodies)
        house.checks.tick(c, [first], "ignore", "fine", ANN)
        return made

    with monkeypatch.context() as m:
        m.setattr(bills_work, "run", meanwhile)
        house.checks.set(c, {"tolerance": "0.10"}, BEN)
    assert house.checks.view(c, "ben")["totals"] == house.checks.listing("ben")[0]["totals"] == [{"currency": "MYR", "money": "1.00"}]


def test_the_same_file_added_twice_at_once_is_there_once(house: House) -> None:
    orders, bills = dear(2)
    c = house.new(orders=orders, bills=bills)
    house.data["came.csv"] = CAME + "D1,PO-1,I-0,9,pc\n"
    gate = threading.Barrier(2, timeout=20)
    house.wait = lambda _id: [gate.wait()]  # type: ignore[assignment,return-value]
    added = both(lambda: house.checks.add(c, ["came.csv"], BEN, house.reads), lambda: house.checks.add(c, ["came.csv"], ANN, house.reads))
    assert sorted(added) == [0, 1]
    assert [f["name"] for f in house.checks.view(c, "ben")["files"]] == ["orders.csv", "bills.csv", "came.csv"]


def test_a_slow_file_of_one_check_holds_nobody_up(house: House) -> None:
    """While a picture is read for one check, another check, and even this one, take answers and changes."""
    orders, bills = dear(2)
    slow, other = house.new(orders=orders, bills=bills), house.new(orders2=orders, bills2=bills)
    house.data["scan.csv"] = CAME + "D1,PO-1,I-0,9,pc\n"
    reading, go = threading.Event(), threading.Event()
    house.wait = lambda _id: [reading.set(), go.wait(20)]  # type: ignore[assignment,return-value,func-returns-value]
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(house.checks.add, slow, ["scan.csv"], BEN, house.reads)
        assert reading.wait(20)
        start = time.monotonic()
        for c in (other, slow):
            house.checks.set(c, {"tolerance": "0.50"}, ANN)
            house.checks.tick(c, [house.checks.view(c, "ann")["findings"][0]["id"]], "agreed", "", ANN)
        assert time.monotonic() - start < 10 and not job.done()
        go.set()
        assert job.result() == 1
    assert house.checks.view(slow, "ann")["settings"]["tolerance"] == "0.5" and len(house.checks.view(slow, "ann")["files"]) == 3, "what was set meanwhile is still set"


# -- stopped halfway -------------------------------------------------------------------------------


class Killed(BaseException):
    """The program was stopped here."""


@pytest.mark.parametrize("at", ["before the work", "after the work", "while it is written"])
def test_a_program_stopped_while_files_are_added_leaves_the_check_as_it_was(house: House, monkeypatch: pytest.MonkeyPatch, at: str) -> None:
    orders, bills = dear(2)
    c = house.new(orders=orders, bills=bills)
    before = house.checks.view(c, "ben")
    house.data["came.csv"] = CAME + "D1,PO-1,I-0,9,pc\n"
    with monkeypatch.context() as m:
        if at == "while it is written":
            def stop(*_a: Any, **_k: Any) -> Any:
                raise Killed

            m.setattr(Checks, "_sum_up", stop)
        else:
            run = bills_work.run

            def cut(*a: Any) -> Any:
                if at == "after the work":
                    run(*a)
                raise Killed

            m.setattr(bills_work, "run", cut)
        with pytest.raises(Killed):
            house.checks.add(c, ["came.csv"], BEN, house.reads)
    house.open()
    after = house.checks.view(c, "ben")
    assert after == before and house.checks._names(c) == ["orders.csv", "bills.csv"]
    assert house.checks.add(c, ["came.csv"], BEN, house.reads) == 1 and len(house.checks.view(c, "ben")["files"]) == 3


def test_a_check_that_was_stopped_while_it_was_made_is_not_there(house: House, monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as m:
        def stop(*_a: Any) -> Any:
            raise Killed

        m.setattr(bills_work, "run", stop)
        with pytest.raises(Killed):
            house.new(orders=dear(1)[0], bills=dear(1)[1])
    with house.checks.db() as db:
        assert [db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("checks", "check_files", "check_found")] == [0, 0, 0]


def as_before(house: House, check_id: str, extra: dict[str, str]) -> None:
    """The check as the version before kept it: all findings in one piece, no short line, and files that came in without their work."""
    r = house.row(check_id)
    whole = bills_work.unz(r["result"])
    with house.checks.db() as db:
        pieces = [bills_work.unz(p["body"]) for p in db.execute("SELECT body FROM check_found WHERE check_id = ? ORDER BY n", (check_id,))]
        old = {**whole, "findings": [{k: v for k, v in f.items() if k not in {"look", "why"}} for p in pieces for f in p]}
        db.execute("DELETE FROM check_found WHERE check_id = ?", (check_id,))
        db.execute("UPDATE checks SET result = ?, head = '', found = x'' WHERE id = ?", (bills_work.z(old), check_id))
        for n, (name, text) in enumerate(extra.items(), 10):
            db.execute("INSERT INTO check_files VALUES (?, ?, ?, ?, ?)", (check_id, n, name, name, ask_store.pack(file_read.read(name, text.encode()))))


def test_a_check_of_before_and_a_half_made_one_put_themselves_right_when_they_are_opened(house: House) -> None:
    orders, bills = dear(2)
    c = house.new(orders=orders, bills=bills)
    house.checks.tick(c, [house.checks.view(c, "ben")["findings"][0]["id"]], "ignore", "agreed by phone", BEN)
    before = house.checks.view(c, "ben")
    as_before(house, c, {})
    house.open()
    assert house.checks.listing("ann")[0]["totals"] == [{"currency": "MYR", "money": "1.00"}], "the list reads it once and then knows it"
    assert house.checks.view(c, "ben") == before
    as_before(house, c, {"came.csv": CAME + "D1,PO-1,I-0,9,pc\nD1,PO-1,I-1,10,pc\n"})
    house.open()
    after = house.checks.view(c, "ann")
    assert [f["name"] for f in after["files"]] == ["orders.csv", "bills.csv", "came.csv"]
    assert [(f["kind"], f["money"], f["new"]) for f in after["findings"] if f["kind"] == "over_delivered"] == [("over_delivered", "1.10", True)], "the file that came in was worked out, and what it brought is new"
    assert house.checks.view(c, "ben") == after and house.checks.add(c, ["came.csv"], BEN, house.reads) == 0


# -- very large ------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def large(tmp_path_factory: pytest.TempPathFactory) -> tuple[House, str]:
    house = House(tmp_path_factory.mktemp("large"))
    n = 6000
    orders = ORDERS + "".join(f"PO-{i % 300},Firm {i % 300 % 30},I-{i},Part {i},10,pc,1.00,RM\n" for i in range(n))
    bills = BILLS + "".join(f"K-{i},1/12/2026,PO-{i % 300},Firm {i % 300 % 30},I-{i},Part {i},10,pc,{'1.10,11.00' if i % 2 else '1.20,12.00'},RM\n" for i in range(n))
    with pytest.MonkeyPatch.context() as m:
        m.setattr(bills_work, "BIG", 1000)  # in a program of its own, as a big one is
        return house, house.new(orders=orders, bills=bills)


def test_a_large_check_opens_in_pages_and_all_of_it_is_there(large: tuple[House, str]) -> None:
    house, c = large
    seen = house.checks.view(c, "ben")
    assert seen["totals"] == [{"currency": "MYR", "money": "9000.00"}] and seen["open"] == 6000 and seen["all"] == 6000
    assert len(seen["findings"]) == bills_store.PAGE and len(json.dumps(seen)) < 700_000
    ids, start = [], 0
    while got := house.checks.page(c, "ben", start, "")["findings"]:
        ids += [f["id"] for f in got]
        start += len(got)
    assert len(ids) == len(set(ids)) == 6000
    assert [f["money"] for f in house.checks.page(c, "ben", 2999, "price")["findings"][:2]] == ["2.00", "1.00"], "the most money first, over all pages"
    assert house.checks.page(c, "ben", 0, "sum")["all"] == 0


def test_the_messages_of_a_large_check_come_when_asked_and_name_no_other_supplier(large: tuple[House, str]) -> None:
    house, c = large
    assert house.checks.view(c, "ben")["messages"] is None and house.checks.view(c, "ben")["letters"] == 30
    first, rest = house.checks.letters(c, "ben"), house.checks.letters(c, "ben", 20)
    assert [len(first["messages"]), len(rest["messages"]), first["all"]] == [20, 10, 30]
    m = first["messages"][0]
    assert m["count"] == 200 and m["more"] == 200 - bills_make.MOST_POINTS and "There are 100 more of these" in m["text"] and len(m["text"]) < 50_000
    assert sum(float(x["money"][0]["money"]) for x in first["messages"] + rest["messages"]) == 9000.0
    assert not any(other["supplier"] in m["text"].replace(m["supplier"], "") for other in first["messages"][1:] if not other["supplier"].startswith(m["supplier"]))


def test_the_list_of_checks_reads_no_finding(large: tuple[House, str], monkeypatch: pytest.MonkeyPatch) -> None:
    house, _ = large

    def never(_: bytes) -> Any:
        raise AssertionError("the list unpacked a check")

    monkeypatch.setattr(bills_work, "unz", never)
    assert house.checks.listing("ben")[0]["totals"] == [{"currency": "MYR", "money": "9000.00"}] and house.checks.listing("ben")[0]["open"] == 6000


def test_a_big_check_is_worked_out_apart_with_the_same_answer_and_its_troubles_are_told(house: House, monkeypatch: pytest.MonkeyPatch) -> None:
    orders, bills = dear(8)
    c = house.new(orders=orders, bills=bills)
    here = house.checks.view(c, "ben")
    monkeypatch.setattr(bills_work, "BIG", 0)
    monkeypatch.setitem(bills_work._DO, "check", None)  # not in this program
    monkeypatch.setitem(bills_work._DO, "lines", None)
    house.checks.set(c, {"tolerance": "0"}, BEN)
    apart = house.checks.view(c, "ben")
    assert {k: v for k, v in apart.items() if k != "changed_at"} == {k: v for k, v in here.items() if k != "changed_at"}
    assert house.checks.lines(c, here["docs"][1]["id"], 0, "ben")["total"] == 8
    with pytest.raises(DocError) as gone:
        house.checks.lines(c, "bills.csv|t9", 0, "ben")
    assert gone.value.code == 404 and "not in this check any more" in str(gone.value)
    monkeypatch.setattr(bills_work, "BIG_FILE", 0)
    assert ask_store.unpack(bills_work.run("read", {"name": "a.csv"}, [bills.encode()])[1][0]).tables[0].rows == file_read.read("a.csv", bills.encode()).tables[0].rows
    with pytest.raises(DocError):
        bills_work.run("read", {"name": "a.csv"}, [b"   "])


# -- what is only to look at --------------------------------------------------------------------------------


def test_what_is_not_proven_goes_into_a_message_only_when_a_person_takes_it_in(house: House) -> None:
    orders = ORDERS + "PO-1,S One,A-1,Bolt,100,pc,1.00,RM\n"
    bills = BILLS + "K-1,1/12/2026,PO-1,S One,A-1,Bolt,100,pc,1.10,110.00,RM\nR-1,1/12/2026,,Landlord Bhd,,Rent,1,lot,5000.00,5000.00,RM\n"
    c = house.new(orders=orders, bills=bills)
    seen = house.checks.view(c, "ben")
    assert seen["totals"] == [{"currency": "MYR", "money": "10.00"}] and [m["supplier"] for m in seen["messages"]] == ["S One"]
    rent = next(f for f in seen["findings"] if f["look"])
    assert rent["money"] == "5000.00" and rent["group"] == 1 and rent["why"] and (seen["open"], seen["look"]) == (1, 1)
    assert [(k["kind"], k["risk"], k["money"]) for k in seen["kinds"]] == [("price", True, "10.00"), ("not_ordered", False, "5000.00")]
    house.checks.tick(c, [rent["id"]], "agreed", "", BEN)
    taken = house.checks.view(c, "ben")
    assert taken["totals"] == [{"currency": "MYR", "money": "5010.00"}] and {m["supplier"] for m in taken["messages"]} == {"S One", "Landlord Bhd"}
    assert house.checks.listing("ben")[0]["totals"] == taken["totals"]
    house.checks.tick(c, [rent["id"]], "ignore", "our rent", BEN)
    assert house.checks.view(c, "ben")["totals"] == [{"currency": "MYR", "money": "10.00"}]
