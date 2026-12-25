"""The map of what the company has: real counts, real ties, and nothing of somebody else's."""

from __future__ import annotations

import os
import sys
import types
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest

from CortexOS.crew import calendar_store, company, docs_store, flow_make, tables_store
from CortexOS.crew.flow_things import Map
from CortexOS.crew.netie_brain import ALONE, BrainError, Person
from tests import crew_flow_dev as dev

ME = Person(ALONE, ALONE)


@pytest.fixture
def firm(tmp_path: Any) -> Iterator[dict[str, Any]]:
    was = dict(os.environ)
    dev.app(tmp_path)
    yield dev.seed()
    os.environ.clear()
    os.environ.update(was)


@pytest.fixture
def bare(tmp_path: Any) -> Iterator[None]:
    was = dict(os.environ)
    for name in ("CREW_DMS_URL", "CREW_DMS_SPACE"):
        os.environ.pop(name, None)
    dev.app(tmp_path, dms=False)
    yield
    os.environ.clear()
    os.environ.update(was)


def drawn(me: Person = ME) -> tuple[dict[str, Any], dict[tuple[str, str], dict[str, Any]]]:
    got = Map(flow_make.current(), me).draw()
    return {t["id"]: t for t in got["things"]}, {(x["from"], x["to"]): x for x in got["links"]}


def test_counts_and_ties_are_what_the_stores_hold(firm: dict[str, Any]) -> None:
    things, links = drawn()
    book = company.default_store()
    for kind, name in (("accounts", "customers"), ("deals", "deals"), ("tasks", "tasks"), ("projects", "projects"), ("people", "people")):
        assert things[name]["count"] == book.find(kind, limit=1)["total"]
    tied = [t for t in book.open_tasks() if t["account_id"]]
    assert links["tasks", "customers"]["n"] == len(tied) and links["deals", "customers"]["n"] == 2
    vans = f"table:{firm['vans']}"
    assert things[vans]["name"] == "Vehicles" and things[vans]["count"] == 5 and links[vans, "customers"]["n"] == 3
    assert links[f"table:{firm['moves']}", f"table:{firm['stock']}"]["n"] == 4
    assert things["figures"]["count"] == 4 and things["work"]["count"] == 3 and things["events"]["line"] == "2 today"
    assert links["tasks", "customers"]["text"] == f"{len(tied)} of {things['tasks']['count']} tasks for a customer"


def test_a_change_is_counted_at_once(firm: dict[str, Any]) -> None:
    before = drawn()
    book = company.default_store()
    first = book._names()[0][0]
    task = book.create("tasks", {"title": "One more", "account_id": first}, "person")
    now = drawn()
    assert now[0]["tasks"]["count"] == before[0]["tasks"]["count"] + 1 and now[1]["tasks", "customers"]["n"] == before[1]["tasks", "customers"]["n"] + 1
    book.delete("tasks", task["id"], "person", version=task["version"])
    assert drawn()[1]["tasks", "customers"]["n"] == before[1]["tasks", "customers"]["n"]


def test_each_thing_can_be_looked_at(firm: dict[str, Any]) -> None:
    docs_store.current().new("About the cold store", "person", md=f"For [Northgate](netie:accounts/{company.default_store()._names()[0][0]}).")
    things, links = drawn()
    assert links["docs", "customers"]["n"] == 1
    for thing in things:
        got = Map(flow_make.current(), ME).one(thing)
        assert got["ask"] and got["do"][0]["go"] == things[thing]["go"]
        assert len(got["newest"]) <= 5 and all(n["title"] for n in got["newest"]) and bool(got["newest"]) == bool(got["count"]), thing
        for do in got["do"]:
            if "draw" in do:  # what is offered can really be drawn
                assert flow_make.current().draw(do["draw"], ME)["steps"]
    with pytest.raises(BrainError, match="not on the map"):
        Map(flow_make.current(), ME).one("table:gone")


def test_the_newest_customer_comes_first(firm: dict[str, Any]) -> None:
    company.default_store().create("accounts", {"name": "Brand new (made up)"}, "person")
    assert Map(flow_make.current(), ME).one("customers")["newest"][0]["title"] == "Brand new (made up)"


def test_somebody_elses_private_hour_is_not_counted(firm: dict[str, Any]) -> None:
    today = flow_make.current().today()
    ann = calendar_store.Person("p1", "Ann", "member")
    n = drawn(Person("p2", "Ben"))[0]["events"]["count"]
    calendar_store.current().new({"title": "Dentist", "start": f"{today + timedelta(days=1)}T10:00", "end": f"{today + timedelta(days=1)}T11:00", "private": True}, ann)
    ben, mine = Map(flow_make.current(), Person("p2", "Ben")), Map(flow_make.current(), Person("p1", "Ann"))
    assert "Dentist" not in str(ben.one("events")) and ben.things["events"]["count"] == n
    assert "Dentist" in str(mine.one("events")) and mine.things["events"]["count"] == n + 1


def test_an_empty_company_is_calm(bare: None) -> None:
    got = Map(flow_make.current(), ME).draw()
    assert got["empty"] and not got["links"] and not got["missing"] and {t["count"] for t in got["things"]} == {0}


def test_a_part_that_cannot_be_read_is_named_and_the_rest_stands(firm: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_a: Any, **_k: Any) -> Any:
        raise tables_store.TableError("no")

    monkeypatch.setattr(tables_store.Store, "listing", broken)
    got = Map(flow_make.current(), ME).draw()
    assert got["missing"] == ["tables"] and any(t["id"] == "customers" for t in got["things"])


def test_many_tables_stand_together(firm: dict[str, Any]) -> None:
    for n in range(9):
        tables_store.current().new(f"Table {n}", "person", [{"name": "A", "type": "text"}])
    things, _ = drawn()
    assert sum(t.startswith("table:") for t in things) == 5 and things["tables"]["count"] == 7
    assert len(Map(flow_make.current(), ME).one("tables")["newest"]) == 5


def test_the_warehouse_is_on_it_when_there_is_one(firm: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    """A stand-in that gives what the warehouse part gives (``stock.current().view()`` and ``.buy()``)."""
    day = flow_make.current().today().isoformat()
    item = {"name": "Oil, 5 litre", "code": "OIL5", "there": 12, "unit": "can", "units": "cans", "supplier": "Made Up Oils", "waiting": 4, "coming": 0, "runs": {"state": "soon", "on": day}}
    view = {"items": {"i1": item}, "places": [["p1", "A-01-1", "Main", "A", 1, 1, 1, "rack"]], "lots": {"l1": ["L1", day]}, "boxes": [["p1", "l1", "i1", 12, [], 0]],
            "orders": [{"id": "o1", "way": "out", "party": "Northgate Cold Storage (made up)", "account": "A-1", "due": day, "at": day, "lines": [{"item": "i1", "left": 4, "short": 0}]}]}  # fmt: skip
    shop = types.SimpleNamespace(view=lambda: view, buy=lambda: [{"name": "Oil, 5 litre", "qty": 24, "unit": "can", "supplier": "Made Up Oils", "on": day, "why": "runs out about today"}])
    fake = types.ModuleType("CortexOS.crew.stock")
    fake.current = lambda: shop  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "CortexOS.crew.stock", fake)
    import CortexOS.crew as crew

    monkeypatch.setattr(crew, "stock", fake, raising=False)
    things, links = drawn()
    assert things["items"]["line"] == "1 runs out soon" and things["orders"]["count"] == 1 and links["orders", "customers"]["n"] == 1 and links["items", "places"]["n"] == 1
    for thing in ("items", "places", "orders"):
        assert Map(flow_make.current(), ME).one(thing)["newest"]
    flows = flow_make.current()
    for say, word in (("show me what runs out this week in the stock", "Oil, 5 litre"), ("list what to order again", "24"), ("who is waiting for stock", "Northgate"), ("what expires in the warehouse", "A-01-1")):
        f = flows.draw(say, ME)
        assert f["steps"][0]["does"] == "look_at_stock"
        assert word in str(flows.start(f["id"], ME, wait=True)["result"])


def test_five_thousand_customers_and_five_thousand_rows(firm: dict[str, Any]) -> None:
    import time

    book, store = company.default_store(), tables_store.current()
    with book._lock:
        book._db.execute("BEGIN")
        at = "2026-01-01T00:00:00+00:00"
        for n in range(5000):
            book._db.execute("INSERT INTO accounts (id, num, name, status, version, created_at, created_by, updated_at, updated_by) VALUES (?, ?, ?, 'customer', 1, ?, 'person', ?, 'person')", (f"A-{9000 + n}", 9000 + n, f"Company {n} (made up)", at, at))
        book._db.execute("COMMIT")
    big = store.new("Long", "person", [{"name": "What", "type": "text"}, {"name": "Whose", "type": "link", "to": "accounts"}])
    c = {x["name"]: x["id"] for x in store.columns(big)}
    store.edit(big, "person", adds=[{"set": {c["What"]: str(n), c["Whose"]: [f"A-{9000 + n}"]}} for n in range(5000)])
    drawn()
    began = time.perf_counter()
    things, links = drawn()
    took = time.perf_counter() - began
    assert things["customers"]["count"] == 5003 and links[f"table:{big}", "customers"]["n"] == 5000 and took < 1.5
