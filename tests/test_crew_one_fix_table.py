"""Figures a tester found wrong or missing: accounting signs, rows left out of a total, group totals, ageing, a week of stops.

Every expected figure is worked out by hand in a comment beside it.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from CortexOS.crew import access, tables_files, tables_routes, tables_store
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.tables_store import Store
from tests.test_crew_machines import NOON, Here, here  # noqa: F401  the plant behind a stand-in
from tests.test_crew_tables import ME, store  # noqa: F401  one company's tables

# 1200.00 - 450.00 + 800.00 - 100.00 + 2000.00 = 3450.00
BALANCES = 'Invoice,Balance\nINV-1,"RM 1,200.00"\nINV-2,450.00 CR\nINV-3,800.00\nINV-4,-100.00\nINV-5,"2,000.00"\n'


@pytest.fixture()
def client(store: Store, monkeypatch: pytest.MonkeyPatch) -> TestClient:  # noqa: F811
    app = FastAPI()
    app.include_router(tables_routes.build_tables_router(SimpleNamespace(settings=SimpleNamespace(data_dir=store.root))))
    monkeypatch.setattr(tables_routes, "person", lambda: Person("p1", "Aina", "owner"))
    return TestClient(app)


def bring(client: TestClient, text: str) -> tuple[str, dict[str, Any], dict[str, dict[str, Any]]]:
    """(table id, what the preview said, columns by name)"""
    looked = client.post("/crew/tables/look", params={"filename": "debtors.csv"}, content=text.encode()).json()
    sheet = looked["sheets"][0]
    made = client.post("/crew/tables/bring", json={"look": looked["look"], "sheet": 0, "columns": sheet["columns"], "name": "Debtors"}).json()
    meta = client.get(f"/crew/tables/{made['table']}").json()
    return made["table"], sheet, {c["name"]: c for c in meta["meta"]["columns"]}


def cells(client: TestClient, table: str, column: str) -> list[Any]:
    rows = sorted(client.get(f"/crew/tables/{table}").json()["rows"], key=lambda r: r["p"])
    return [r["c"].get(column) for r in rows]


def test_accounting_signs_are_read(client: TestClient) -> None:
    table, sheet, cols = bring(client, BALANCES)
    balance = next(c for c in sheet["columns"] if c["name"] == "Balance")
    assert balance["type"] == "money" and balance["unread_count"] == 0
    assert "CR is read as minus" in balance["signs"]
    got = cells(client, table, cols["Balance"]["id"])
    assert got == ["1200.00", "-450.00", "800.00", "-100.00", "2000.00"]
    assert sum(map(Decimal, got)) == Decimal("3450.00")


@pytest.mark.parametrize(("typed", "kept"), [
    ("450.00 CR", "-450.00"), ("CR 450.00", "-450.00"), ("RM 450.00 Cr", "-450.00"), ("450.00CR", "-450.00"),
    ("450.00 DR", "450.00"), ("DR 450.00", "450.00"), ("450.00-", "-450.00"), ("(450.00)", "-450.00"),
])  # fmt: skip
def test_each_way_of_writing_a_sign(typed: str, kept: str) -> None:
    assert tables_store.read_number(typed, "MYR") == kept


@pytest.mark.parametrize("typed", ["-450.00 CR", "(450.00) DR", "CR 450.00 DR", "CRATE", "CR"])
def test_two_signs_or_no_number_is_not_guessed(typed: str) -> None:
    with pytest.raises(tables_store.Unread):
        tables_store.read_number(typed, "MYR")


# 100 + 200 + 300 + 400 = 1000 read; "see file" is the one value that cannot be read
ODD = "Customer,Balance\nAli,100.00\nBee,200.00\nAli,see file\nCat,300.00\nBee,400.00\n"


def export(client: TestClient, table: str, kind: str, **more: Any) -> bytes:
    got = client.post(f"/crew/tables/{table}/export", json={"format": kind, **more})
    assert got.status_code == 200, got.text
    return got.content


def test_an_unread_value_is_named_beside_the_total_in_both_exports(client: TestClient) -> None:
    table, _, cols = bring(client, ODD)
    assert cols["Balance"]["unread"] == cols["Balance (as in the file)"]["id"]
    total = {cols["Balance"]["id"]: "sum"}
    text = export(client, table, "csv", totals=total).decode("utf-8-sig")
    assert "see file" in text
    block = list(csv.reader(io.StringIO(text.split(tables_files.TOTALS_MARK)[1].strip())))
    assert block[0] == ["", "Rows", "Sum of Balance (MYR)", "Balance not counted"]
    assert block[1] == ["Total", "5", "1000.00", "1 row not counted"]
    book = load_workbook(io.BytesIO(export(client, table, "xlsx", totals=total)))
    row = [c.value for c in book["Totals"][2]]
    assert row == ["Total", 5, 1000, "1 row not counted"] and isinstance(row[2], (int, float))


def test_a_saved_csv_with_totals_comes_back_without_them(client: TestClient) -> None:
    table, _, cols = bring(client, ODD)
    saved = export(client, table, "csv", totals={cols["Balance"]["id"]: "sum"})
    looked = client.post("/crew/tables/look", params={"filename": "again.csv"}, content=saved).json()
    assert looked["sheets"][0]["rows"] == 5


# Ali: 100 (+1 not counted). Bee: 200 + 400 = 600. Cat: 300. All 1000.
def test_group_totals_go_into_both_exports_in_the_order_given(client: TestClient) -> None:
    table, _, cols = bring(client, ODD)
    rows = [r["i"] for r in sorted(client.get(f"/crew/tables/{table}").json()["rows"], key=lambda r: r["p"])]
    groups = [{"name": "Bee", "rows": [rows[1], rows[4]]}, {"name": "Cat", "rows": [rows[3]]}, {"name": "Ali", "rows": [rows[0], rows[2]]}]
    more = {"totals": {cols["Balance"]["id"]: "sum"}, "groups": groups, "by": "Customer"}
    block = list(csv.reader(io.StringIO(export(client, table, "csv", **more).decode("utf-8-sig").split(tables_files.TOTALS_MARK)[1].strip())))
    assert block == [
        ["Customer", "Rows", "Sum of Balance (MYR)", "Balance not counted"],
        ["Bee", "2", "600.00", ""], ["Cat", "1", "300.00", ""], ["Ali", "2", "100.00", "1 row not counted"], ["Total", "5", "1000.00", "1 row not counted"],
    ]  # fmt: skip
    sheet = load_workbook(io.BytesIO(export(client, table, "xlsx", **more)))["Totals"]
    assert [[c.value for c in r][:3] for r in sheet.iter_rows(min_row=2)] == [["Bee", 2, 600], ["Cat", 1, 300], ["Ali", 2, 100], ["Total", 5, 1000]]


def test_a_view_keeps_the_order_of_its_groups(client: TestClient) -> None:
    table, _, cols = bring(client, ODD)
    view = client.get(f"/crew/tables/{table}").json()["meta"]["views"][0]
    order = {"col": cols["Balance"]["id"], "down": True}
    client.patch(f"/crew/tables/{table}/views/{view['id']}", json={**view, "group": cols["Customer"]["id"], "group_sort": order})
    assert client.get(f"/crew/tables/{table}").json()["meta"]["views"][0]["group_sort"] == order


# Counted from 25 Dec 2026. Days late = 25 Dec minus the due date.
AGED = (
    "Invoice,Customer,Invoice date,Due date,Balance\n"
    "1,Ali,2026-08-01,2026-09-01,500.00\n"  # 115 days: over 90
    "2,Ali,2026-12-01,2026-12-31,100.00\n"  # not due
    "3,Bee,2026-10-01,2026-10-26,900.00\n"  # 60 days: 31 to 60
    "4,Bee,2026-10-01,2026-10-25,50.00\n"  # 61 days: 61 to 90
    "5,Cat,2026-12-01,2026-12-25,70.00\n"  # due today: not due
    "6,Cat,2026-11-01,2026-11-25,30.00\n"  # 30 days: 1 to 30
    "7,Ali,2026-09-01,2026-09-26,20.00 CR\n"  # 90 days: 61 to 90, a credit
    "8,Dan,2026-12-01,,40.00\n"  # no due date
    "9,Dan,2026-12-01,2026-12-01,ask boss\n"  # not read
)


def test_who_owes_how_much_and_how_late(client: TestClient) -> None:
    table, _, _ = bring(client, AGED)
    got = client.get(f"/crew/tables/{table}/aged", params={"on": "2026-12-25"}).json()
    assert got["on"] == "2026-12-25"
    assert [c["name"] for c in got["choices"]["due"]] == ["Invoice date", "Due date"]
    assert got["buckets"] == ["Not due", "1 to 30 days", "31 to 60 days", "61 to 90 days", "Over 90 days", "No due date"]
    assert [(r["name"], r["figures"], r["total"]) for r in got["rows"]] == [
        ("Ali", ["100.00", "0.00", "0.00", "-20.00", "500.00", "0.00"], "580.00"),
        ("Bee", ["0.00", "0.00", "900.00", "50.00", "0.00", "0.00"], "950.00"),
        ("Cat", ["70.00", "30.00", "0.00", "0.00", "0.00", "0.00"], "100.00"),
        ("Dan", ["0.00", "0.00", "0.00", "0.00", "0.00", "40.00"], "40.00"),
    ]  # fmt: skip
    # 580 + 950 + 100 + 40 = 1670, the same as the plain sum of the column
    assert got["total"]["total"] == "1670.00" and got["total"]["figures"] == ["170.00", "30.00", "900.00", "30.00", "500.00", "40.00"]
    assert got["note"] == "1 row not counted" and got["rows"][3]["note"] == "1 row not counted"
    plain = client.get(f"/crew/tables/{table}").json()
    balance = next(c["id"] for c in plain["meta"]["columns"] if c["name"] == "Balance")
    assert sum(Decimal(r["c"].get(balance, "0")) for r in plain["rows"]) == Decimal("1670.00")
    sheet = load_workbook(io.BytesIO(client.get(f"/crew/tables/{table}/aged", params={"on": "2026-12-25", "format": "xlsx"}).content)).active
    assert [c.value for c in sheet[sheet.max_row]][:8] == ["Total", 170, 30, 900, 30, 500, 40, 1670]
    text = client.get(f"/crew/tables/{table}/aged", params={"on": "2026-12-25", "format": "csv"}).content.decode("utf-8-sig")
    assert "Total,170.00,30.00,900.00,30.00,500.00,40.00,1670.00,1 row not counted" in text


# Eve owes 95 for 1 to 30 days. Bee owes 800 for 31 to 60 and has a credit of 100 in 61 to 90: Bee still comes first.
def test_a_credit_does_not_push_an_old_debt_down(client: TestClient) -> None:
    text = "Customer,Due date,Balance\nEve,2026-12-01,95.00\nBee,2026-10-26,800.00\nBee,2026-10-25,100.00 CR\n"
    table, _, _ = bring(client, text)
    got = client.get(f"/crew/tables/{table}/aged", params={"on": "2026-12-25"}).json()
    assert [(r["name"], r["total"]) for r in got["rows"]] == [("Bee", "700.00"), ("Eve", "95.00")]


def test_the_columns_of_the_aged_view_can_be_changed(client: TestClient) -> None:
    table, _, cols = bring(client, AGED)
    got = client.get(f"/crew/tables/{table}/aged", params={"on": "2026-12-25", "due": cols["Invoice date"]["id"]}).json()
    assert got["due"] == cols["Invoice date"]["id"] and got["total"]["total"] == "1670.00"
    assert client.get(f"/crew/tables/{table}/aged", params={"due": cols["Balance"]["id"]}).status_code == 422


# -- a week of stops ----------------------------------------------------------------------

# 6 days of the week in seconds; with today they make 25,350 s = 7 h 02 min 30 s. At RM 1,200 an hour: 25,350 / 3600 * 1200 = 8,450.
WEEK = [1350, 3600, 3600, 3600, 4200, 4500, 4500]


def a_week(here: Here) -> None:  # noqa: F811
    def change(view: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if view != "machine_days":
            return rows
        out = [r for r in rows if r["machine_id"] == "press-2"]
        for n, r in enumerate(out):
            r.update(stopped_s=WEEK[n] if n < 7 else 9999, day=(NOON.date() - timedelta(days=n)).isoformat())
        return out

    here.plant.change = change


def test_the_week_in_hours_and_money(here: Here) -> None:  # noqa: F811
    a_week(here)
    here.view()
    week = here.store.one("press-2")["week"]
    assert (week["from"], week["to"], week["lasted"]) == ("2026-12-17", "2026-12-23", "7 h 02 min")
    assert "cost" not in week  # nobody said what an hour costs
    here.store.keep("press-2", {"cost": "1200", "currency": "MYR"}, "Olga")
    week = here.store.one("press-2")["week"]
    assert week["cost"] == "About RM 8,450 at RM 1,200 an hour."
    one = {"week": week}
    closed = json.loads(access.rewrite(False, False, "/crew/machines/press-2", "application/json", json.dumps(one).encode()))
    assert "cost" not in closed["week"] and "RM" not in json.dumps(closed) and closed["week"]["lasted"] == "7 h 02 min"


def test_all_stops_are_there_for_the_asking(here: Here) -> None:  # noqa: F811
    def change(view: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if view != "machine_stops":
            return rows
        first = [r for r in rows if r["machine_id"] == "press-2"][0]
        return [{**first, "stopped_at": (NOON - timedelta(hours=n + 1)).isoformat()} for n in range(51)]

    here.plant.change = change
    here.view()
    short, whole = here.store.one("press-2"), here.store.one("press-2", all_stops=True)
    assert (len(short["stops"]), short["stops_total"], len(whole["stops"])) == (40, 51, 51)
