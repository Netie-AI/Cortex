"""The factory demo's made-up data: the planted supplier bill is found and only it, and the stores agree with the plant."""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import billing, billing_sample, machines_sample, stock, stock_sample
from tests.crew_joined import Joined


def checked(folder: Path, *, faults: bool) -> dict[str, Any]:
    book = billing.Book(folder, "billing-try.db")
    for name, data in billing_sample.make_factory(1, faults=faults)["files"]:
        book.add_file(name, data)
    state = book.state()
    book.confirm({"names": state["asks"], "side": "pay", "basis": {k: g["guess"] for g in state["basis"] for k in g["keys"]}})
    return billing.view(book.state(), "")["result"]


def test_exactly_the_planted_guard_bill_does_not_match(tmp_path: Path) -> None:
    planted = billing_sample.make_factory(1)["key"]
    assert [(k["check"], k["bucket"], k["site"]) for k in planted] == [(13, "back", "KILANG PELITA")]
    found = checked(tmp_path, faults=True)
    assert [(f["site"], f["status"], Decimal(f["money"])) for f in found["findings"]] == [("KILANG PELITA", "sure", planted[0]["amount"])]
    assert f"RM {planted[0]['amount']:,.2f}" in found["headline"]


def test_the_same_factory_with_honest_bills_has_nothing_to_ask_back(tmp_path: Path) -> None:
    found = checked(tmp_path, faults=False)
    assert found["findings"] == [] and Decimal(found["totals"]["back"]) == 0


def test_the_stores_wait_for_the_same_orders_as_the_made_up_plant(tmp_path: Path) -> None:
    store = stock.Stock(tmp_path, "stock-try.db")
    stock_sample.fill_factory(store)
    got = store.view()
    assert got["made_up"] and got["name"] == "Pelita Metal Parts (made up)"
    orders = {o["n"]: o for o in got["orders"]}
    for machine, (said, _days) in machines_sample.WAITS.items():
        assert any(said == f"Order {o['n']} for {o['party']}" for o in orders.values()), machine
    for _machine, (said, days) in machines_sample.WAITS.items():
        order = orders[int(said.split()[1])]
        assert (store.today().fromisoformat(order["due"]) - store.today()).days == days
    short = {got["items"][line["item"]]["code"]: line["short"] for line in orders[118]["lines"] if line["short"]}
    assert short == {"BRK-250": 220}
    on_shelf = {i["code"]: i["there"] for i in got["items"].values()}
    assert on_shelf == {code: left for _name, code, _unit, _aisle, _week, left, _lead, _supplier in stock_sample.PARTS}  # no pick took more than was there
    assert all(party.endswith("(made up)") for _n, _way, party, *_ in stock_sample.FACTORY_ORDERS)
    assert all(s.endswith("(made up)") for s in (stock_sample.FACTORY, stock_sample.STEEL, stock_sample.COAT, stock_sample.SPARES))


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path, monkeypatch, people=False)
    yield made
    made.close()
    stock._CURRENT = None


def test_the_routes_give_the_factory_only_when_asked_for_it(app: Joined) -> None:
    assert app.owner.post("/crew/stock/try", json={"world": "factory"}).status_code == 201
    assert app.owner.get("/crew/stock").json()["name"] == "Pelita Metal Parts (made up)"
    assert app.owner.delete("/crew/stock/try").status_code == 200
    assert app.owner.post("/crew/stock/try", json={}).status_code == 201
    assert app.owner.get("/crew/stock").json()["name"] == "Tembusu Food Supply (made up)"
    got = app.owner.post("/crew/billing/try", json={"kind": "factory"}).json()
    assert got["made_up"] and got["result"]["side"] == "pay" and [f["site"] for f in got["result"]["findings"]] == ["KILANG PELITA"]
