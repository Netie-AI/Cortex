"""What a store keeper found wrong in the warehouse. Every date and figure here is worked out by hand."""

from __future__ import annotations

import csv
import io
from datetime import timedelta
from typing import Any

import pytest

from CortexOS.crew import stock, stock_ask, stock_files
from CortexOS.crew.stock import Stock, StockError
from tests.test_crew_stock import (  # noqa: F401  the same small warehouse, on 22 December
    ME,
    TODAY,
    W,
    _past,
    store,
)


def rice(s: Stock) -> tuple[W, str]:
    """79 bags, and 14 picked on each of the last 56 days: 784 in 8 weeks, 98 a week."""
    w = W(s)
    w.oil = s.keep_item({"name": "Jasmine rice 10 kg", "unit": "bag"}, ME)
    lot = s.lot_of(w.oil)
    _past(w, w.oil, lot, "A-01-1-1", 784 + 79, 100, "received")
    for d in range(1, 57):
        _past(w, w.oil, lot, "A-01-1-1", 14, d)
    return w, lot


def order(w: W, item: str, qty: float, days: int | None, way: str = "out", party: str = "Selat (made up)") -> str:
    due = "" if days is None else (TODAY + timedelta(days=days)).isoformat()
    return w.s.new_order({"way": way, "party": party, "due": due, "lines": [{"item": item, "qty": qty}]}, ME, w.key())["order"]


def ask(s: Stock, q: str) -> dict[str, Any]:
    return stock_ask.answer(s, q)


# -- 1. when it runs out ---------------------------------------------------------------


def test_orders_already_taken_are_counted_down_first(store: Stock) -> None:  # noqa: F811
    w, _ = rice(store)
    assert store.read().runs[w.oil].on == TODAY + timedelta(days=5)  # 79 / 14 = 5.6 days: 27 December
    order(w, w.oil, 60, 1)
    # 23 Dec: 60 go (more than the day's 14), 19 left. 24 Dec: 14, 5 left. 25 Dec: not enough, so it is gone on 24 December.
    assert store.read().runs[w.oil].on == TODAY + timedelta(days=2)
    say = ask(store, "when does the jasmine rice run out")["say"]
    assert say.startswith("Jasmine rice 10 kg runs out about 24 December, at 98 a week, from the last 8 weeks, with 60 going out tomorrow."), say


def test_an_order_is_part_of_the_picking_and_not_added_to_it(store: Stock) -> None:  # noqa: F811
    w, _ = rice(store)
    order(w, w.oil, 5, 2)  # less than the 14 of that day
    assert store.read().runs[w.oil].on == TODAY + timedelta(days=5)


def test_a_delivery_on_order_comes_in_on_its_day(store: Stock) -> None:  # noqa: F811
    w, _ = rice(store)
    order(w, w.oil, 60, 1)
    order(w, w.oil, 70, 3, "in", "Kinta (made up)")
    # 5 are left on the evening of 24 Dec. 25 Dec: 70 come, 75. Then 14 a day: 61, 47, 33, 19, 5 on 29 December, gone that day.
    how = store.read().runs[w.oil]
    assert how.on == TODAY + timedelta(days=7)
    assert how.why == "98 a week, from the last 8 weeks, with 60 going out tomorrow, and 70 coming in on 25 December"


def test_a_date_needs_history_or_an_order(store: Stock) -> None:  # noqa: F811
    w = W(store)
    w.bring("A-01-1-1", 50)
    assert store.read().runs[w.oil].on is None
    order(w, w.oil, 60, 1)
    how = store.read().runs[w.oil]
    assert (how.on, how.why) == (TODAY + timedelta(days=1), "with 60 going out tomorrow")
    assert ask(store, "when does the oil run out")["say"] == "Oil 5 L runs out about 23 December, with 60 going out tomorrow."
    never = store.keep_item({"name": "Salt"}, ME)
    assert store.read().runs[never].on is None


# -- 2. asking about an order ----------------------------------------------------------


def short_order(store: Stock) -> W:  # noqa: F811
    w = W(store)
    w.oil = store.keep_item({"name": "Pineapple rings", "unit": "pcs"}, ME)
    w.bring("A-01-1-1", 40, item=w.oil)
    oid = order(w, w.oil, 840, 1)
    with store.change() as db:
        db.execute("UPDATE orders SET n = 118 WHERE id = ?", (oid,))
    return w


@pytest.mark.parametrize("q", ["Can I ship order 118?", "What is short for order 118?", "can I ship 118 today", "order 118", "is #118 ready", "can we send Selat's goods today?"])
def test_an_order_is_understood_however_it_is_asked(store: Stock, q: str) -> None:  # noqa: F811
    short_order(store)
    got = ask(store, q)
    assert got["say"] == "No, not all of order 118 for Selat (made up): it is short 800 pcs of Pineapple rings. Here now: 40 pcs of Pineapple rings. Nothing of Pineapple rings is on its way."
    assert [(r["qty"], r["short"]) for r in got["rows"]] == [(840, 800)]


def test_what_is_coming_and_a_yes(store: Stock) -> None:  # noqa: F811
    w = short_order(store)
    order(w, w.oil, 600, 3, "in", "Timur (made up)")
    assert ask(store, "can I ship order 118")["say"].endswith("Coming for Pineapple rings: 600 pcs from Timur (made up) due on 25 December.")
    w.bring("A-02-1-1", 800, item=w.oil)
    assert ask(store, "can I ship order 118")["say"] == "Yes, order 118 for Selat (made up) can be sent: all of it is here, 840 pcs of Pineapple rings."
    assert ask(store, "can I ship order 7")["say"] == "There is no order 7. Open customer orders: 118."


def test_not_understood_says_so_and_gives_two_questions(store: Stock) -> None:  # noqa: F811
    short_order(store)
    got = ask(store, "could you paint the blue wall")
    assert got["say"] == "I did not understand that question. You can ask, for example: \u201cCan I ship order 118?\u201d or \u201cWhat runs out this week?\u201d"
    assert len(got["try"]) == 2 and "Nobody" not in got["say"]
    assert "Nobody" not in ask(store, "order the blue thing")["say"]


def test_one_slipped_letter_is_offered(store: Stock) -> None:  # noqa: F811
    w = W(store)
    w.bring("A-01-1-1", 5, item=store.keep_item({"name": "Fresh milk 1 L"}, ME))
    got = ask(store, "where is the mlik")
    assert got["say"] == "Nothing here is called mlik. Did you mean milk?" and got["try"] == ["where is the milk"]


# -- 3. a delivery that is short -------------------------------------------------------


def test_a_short_delivery_is_kept_and_can_be_sent_to_the_supplier(store: Stock) -> None:  # noqa: F811
    w = W(store)
    oid = order(w, w.oil, 180, 0, "in", "Kinta (made up)")
    line = store.one("SELECT id FROM lines WHERE order_id = ?", (oid,))["id"]
    got = w.do({"kind": "received", "item": w.oil, "to": "Dock", "qty": 177, "line": line, "why": "Two dented, one missing"})
    assert got["notes"] == ["Oil 5 L: 3 tins short from Kinta (made up). It is kept under Orders."]
    (row,) = store.view()["shorts"]
    assert (row["ordered"], row["came"], row["short"], row["supplier"], row["note"], row["since"]) == (180, 177, 3, "Kinta (made up)", "Two dented, one missing", "")
    assert row["say"] == "3 tins short: 180 tins ordered, 177 came, on 22 December."
    assert row["text"] == "To Kinta (made up)\nOur order 1, delivery of 22 December 2026:\n- Oil 5 L (OIL): ordered 180 tins, came 177, 3 tins short\nNote: Two dented, one missing\nPlease tell us when the rest is coming."
    store.change_order(oid, {"version": 1, "closed": True}, ME)  # nobody waits for the rest
    view = store.view()
    assert view["orders"] == [] and view["shorts"][0]["since"] == "Nobody waits for the rest."
    name, data = stock_files.out(store, "short")
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    assert name == "Short deliveries 2026-12-22.csv" and rows[1] == ["Kinta (made up)", "1", "OIL", "Oil 5 L", "180", "177", "3", "tin", "2026-12-22", "", "Two dented, one missing"]


def test_a_line_of_which_nothing_came_is_short_too_and_a_wrong_receipt_is_not(store: Stock) -> None:  # noqa: F811
    w = W(store)
    salt = store.keep_item({"name": "Salt"}, ME)
    oid = store.new_order({"way": "in", "party": "Kinta (made up)", "lines": [{"item": w.oil, "qty": 10}, {"item": salt, "qty": 4}]}, ME, w.key())["order"]
    one, two = (r["id"] for r in store.all("SELECT id FROM lines WHERE order_id = ? ORDER BY place", (oid,)))
    with pytest.raises(StockError, match="Say how many came"):
        w.do({"kind": "received", "item": salt, "to": "Dock", "qty": 0, "line": two})
    seq = w.do({"kind": "received", "item": w.oil, "to": "Dock", "qty": 10, "line": one}, {"kind": "received", "item": salt, "to": "Dock", "qty": 0, "line": two})["moves"]
    assert len(seq) == 1 and [(r["name"], r["ordered"], r["came"], r["short"]) for r in store.shorts()] == [("Salt", 4, 0, 4)]
    again = w.do({"kind": "received", "item": salt, "to": "Dock", "qty": 3, "line": two})["moves"][0]
    assert [(r["came"], r["short"]) for r in store.shorts()] == [(3, 1), (0, 4)]
    store.put_right(again, ME, w.key())
    assert [(r["came"], r["short"]) for r in store.shorts()] == [(0, 4)]


# -- 4. damaged goods ------------------------------------------------------------------


def test_damaged_goods_are_held_and_never_picked(store: Stock) -> None:  # noqa: F811
    w = W(store)
    lot = w.bring("A-01-1-1", 10)
    with pytest.raises(StockError, match="Say what is damaged"):
        w.do({"kind": "damaged", "lot": lot, "from": "A-01-1-1", "qty": 3})
    w.do({"kind": "damaged", "lot": lot, "from": "A-01-1-1", "qty": 3, "why": "Dented"})
    now = store.read()
    bad = store.one("SELECT id FROM places WHERE code = 'Damaged'")["id"]
    assert (now.on_hand[w.oil], now.damaged[w.oil], sum(store.summed().values())) == (7000, 3000, 10_000)
    assert store.moves(limit=1)["moves"][0]["kind"] == "damaged"
    assert ask(store, "where is the oil")["say"] == "7 tins of Oil 5 L, at A-01-1-1. 3 tins more are damaged and kept aside."
    order(w, w.oil, 10, 1)
    (need,) = store.read().needs
    assert (need.short, [t[0] for t in need.takes]) == (3000, [w.p["A-01-1-1"]])
    with pytest.raises(StockError, match="is damaged and cannot be picked"):
        store.write([{"kind": "picked", "lot": lot, "from": bad, "qty": 1}], ME, w.key())
    store.write([{"kind": "written off", "lot": lot, "from": bad, "qty": 3, "why": "Sent back"}], ME, w.key())
    assert store.read().damaged == {}


# -- 5. to buy, and a file from before ---------------------------------------------------


def test_to_buy_says_what_is_already_on_the_way(store: Stock) -> None:  # noqa: F811
    w = short_order(store)
    order(w, w.oil, 60, 3, "in", "Timur (made up)")
    (row,) = store.buy()
    assert row["qty"] == 740  # 840 wanted, 40 there, 60 coming
    assert row["why"].endswith("customers wait for 840; 60 pcs are already on the way, due 25 December")


def test_a_file_from_before_opens_with_nothing_lost(store: Stock) -> None:  # noqa: F811
    w = W(store)
    w.bring("A-01-1-1", 10)
    with store.change() as db:
        db.execute("DROP TABLE shorts")  # the one thing a file made before does not have
    again = stock.Stock(store.root)
    assert again.read().on_hand[w.oil] == 10_000 and again.shorts() == []
    again.close()
