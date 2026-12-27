"""Company outputs, asserted on what the person gets: the file, the sentence, the refusal."""

from __future__ import annotations

import base64
import copy
import email
import email.policy
import io
import json
import math
import re
import threading
import zipfile
from datetime import date
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from CortexOS.crew import config, outputs, outputs_deck, outputs_forecast
from CortexOS.crew.outputs_figures import (
    Figure,
    OutputError,
    Scale,
    month,
    number,
    read,
    step,
    unfinished,
    week,
)
from CortexOS.crew.outputs_routes import build_outputs_router

TODAY = date(2026, 12, 22)
SALES = [331200, 312800, 378600, 369900, 391500, 366100, 402300, 425700, 398200, 441600, 429450, 465520, 121300]


def _tile(tile_id: str, title: str, kind: str, rows: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {
        "id": tile_id, "group": "g", "kind": kind, "title": title, "question": f"What is {title.lower()}? Return rows.",
        "needs": "invoices with due dates", "status": "ok", "columns": list(rows[0]) if rows else [], "rows": rows,
        "row_count": len(rows), "sql": "", **extra,
    }  # fmt: skip


def _view() -> dict[str, Any]:
    names = ["Tembusu Hardware", "Sinar Jaya", "Lim & Sons", "Mutiara", "Cahaya"]
    return {
        "space_id": "s1",
        "as_of": "2026-12-21",
        "currency": "MYR",
        "tiles": [
            _tile("sales_by_month", "Sales by month", "series",
                  [{"month": step("2025-12", i), "sales": f"{v}.00"} for i, v in enumerate(SALES)]),
            _tile("owed", "Money owed to you", "totals", [{"outstanding_amount": "612480.55", "overdue_amount": "214905.10"}]),
            _tile("overdue_customers", "Who to chase", "table",
                  [{"customer": n, "overdue_amount": a, "overdue_invoices": 2, "earliest_due_date": "2026-08-14"}
                   for n, a in zip(names, ["59848.26", "41200.00", "33150.75", "22400.10", "17980.00"], strict=True)]),
            _tile("top_customers", "Best customers, last 12 months", "rank",
                  [{"customer": n, "sales": a} for n, a in zip(names, ["612300", "548120", "497400", "402250", "366900"], strict=True)]),
            _tile("pipeline", "Open deals by stage", "rank",
                  [{"stage": "Quoted", "total_value": "486000", "deals": 9}, {"stage": "Lead", "total_value": "98000", "deals": 11}]),
            _tile("low_stock", "Reorder now", "table",
                  [{"product": "M8 bolt", "branch": "Klang", "quantity_on_hand": 12, "reorder_level": 80},
                   {"product": "Drill", "branch": "Ipoh", "quantity_on_hand": 3, "reorder_level": 20}]),
            _tile("late_suppliers", "Late suppliers", "table", [], status="missing"),
        ],
        "insights": {
            "made_at": 1797811200,
            "points": [
                {"headline": "Tembusu owes the most", "because": "Tembusu Hardware has 59,848 past due.",
                 "do_next": "Call Tembusu Hardware", "tile": "overdue_customers"},
                {"headline": "Old news", "because": "Sales were 999,999.", "do_next": "Do nothing", "tile": "sales_by_month"},
            ],
        },
    }  # fmt: skip


@pytest.fixture()
def world(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """A fake DMS and a fake deck engine on this computer, and the routes over them."""
    state = SimpleNamespace(view=_view(), dms_code=200, deck=None, specs=[], audit=[], accounts={})
    pack = io.BytesIO()
    with zipfile.ZipFile(pack, "w") as made:
        made.writestr("ppt/presentation.xml", "<p/>")

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, data: bytes, **headers: str) -> None:
            self.send_response(code)
            self.send_header("content-length", str(len(data)))
            for key, value in headers.items():
                self.send_header(key.replace("_", "-"), value)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            state.asked = self.path
            self._send(state.dms_code, json.dumps(state.view).encode())

        def do_POST(self) -> None:
            state.specs.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            if state.deck:
                self._send(422, json.dumps(state.deck).encode())
            else:
                self._send(200, pack.getvalue(), X_Deck_Score="97.0", X_Deck_Warns="1")

        def log_message(self, *_a: object) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    for key, value in {"CREW_DMS_URL": base, "CREW_DECK_URL": base, "CREW_DMS_SPACE": "s1", "CREW_AUDIENCE": "customer"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(outputs, "_CURRENT", None)
    app = FastAPI()
    crew: Any = SimpleNamespace(settings=SimpleNamespace(data_dir=tmp_path))
    app.include_router(
        build_outputs_router(crew, audit=lambda *a: state.audit.append(a), account=lambda key: state.accounts.get(key))
    )
    state.http, state.dir, state.base = TestClient(app), tmp_path, base
    yield state
    server.shutdown()
    server.server_close()


# -- reading figures -------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "wanted"),
    [("59848.26", "59848.26"), ("1,234,567.5", "1234567.5"), ("-3", "-3"), (7, "7"), (0, "0"),
     ("00123", None), ("12-3", None), ("1,23", None), ("", None), (None, None), (True, None), (float("nan"), None), ("1e5", None)],
)  # fmt: skip
def test_only_a_clear_number_is_a_number(text: Any, wanted: str | None) -> None:
    assert number(text) == (Decimal(wanted) if wanted else None)


def test_money_column_is_found_by_name_and_not_by_place() -> None:
    rows = [{"customer": "A", "number_of_invoices": 3, "overdue_amount": "5.50"}]
    assert read({"tiles": [_tile("x", "X", "table", rows)]})["x"].money() == "overdue_amount"
    rows = [{"stage": "Lead", "number_of_deals": 3, "value_of_deals": "5.50"}]
    assert read({"tiles": [_tile("x", "X", "rank", rows)]})["x"].money() == "value_of_deals"


def test_month_and_finished_month() -> None:
    assert month("2026-3") == "2026-03" and month("2026-03-01T00:00:00") == "2026-03"
    assert month("2026-13") is None and month("March") is None
    assert unfinished("2026-12", None, TODAY)
    assert unfinished("2026-12", date(2026, 12, 21), TODAY)
    assert not unfinished("2026-11", date(2026, 11, 30), TODAY)
    assert unfinished("2026-11", date(2026, 11, 29), TODAY)
    assert unfinished("2027-01", None, TODAY)


# -- deck ------------------------------------------------------------------


def _slide(spec: dict[str, Any], kicker: str) -> dict[str, Any]:
    return next(s for s in spec["slides"] if s.get("kicker") == kicker)


def _chart(slide: dict[str, Any]) -> dict[str, Any]:
    return next(b for b in slide["blocks"] if b["type"] == "chart")


def test_deck_file_comes_back_and_downloads(world) -> None:
    got = world.http.post("/crew/outputs/deck", json={"space_id": "s1", "title": "Board pack"})
    assert got.status_code == 200, got.text
    body = got.json()
    assert world.asked == "/v1/business/s1"
    sent = world.specs[0]
    assert sent["strict"] is True and sent["format"] == "pptx"
    assert [s.get("kicker") for s in sent["spec"]["slides"]] == [
        "Business review", "The main message", "Sales", "Money owed", "Customers", "Pipeline", "Stock",
        "What to do next", "Where the figures come from",
    ]  # fmt: skip
    assert body["file"]["name"] == "Board pack.pptx" and re.fullmatch(r"[0-9a-f]{32}", body["file"]["id"])
    assert body["left_out"] == [{"figure": "Late suppliers", "why": "Connect invoices with due dates."}]
    assert body["checks"] == {"score": "97.0", "warnings": "1"}
    file = world.http.get(body["file"]["url"])
    assert file.status_code == 200 and zipfile.is_zipfile(io.BytesIO(file.content))
    assert 'filename="Board pack.pptx"' in file.headers["content-disposition"]
    assert file.headers["x-content-type-options"] == "nosniff"


def test_titles_say_what_their_own_chart_shows() -> None:
    spec, about = outputs_deck.build(_view(), today=TODAY)
    sales = _slide(spec, "Sales")
    assert sales["title"] == "Sales rose 8.4% in November 2026, to RM 465,520"
    chart = _chart(sales)
    assert chart["categories"][-1] == "2026-11" and chart["values"][-1] == 465520  # December is not finished
    assert "December 2026 is not finished, so it is not in the sales chart." in about["notes"]
    owed = _slide(spec, "Money owed")
    assert owed["title"] == "Tembusu Hardware owes RM 59,848 past due, 27.8% of all late money"
    assert _chart(owed)["values"][0] == 59848
    assert _slide(spec, "The main message")["title"] == "Sales rose 8.4% in November 2026 and RM 214,905 is past its due date"
    assert _slide(spec, "Pipeline")["title"] == "RM 584,000 is open in 20 deals, most of all in 'Quoted'"
    assert _slide(spec, "Stock")["title"] == "2 items are at or below the reorder level; M8 bolt is short by 68"


@pytest.mark.parametrize("last", [465520, 200000, 429450, 429460, 0, -5000])
def test_the_sales_title_follows_the_numbers(last: int) -> None:
    view = _view()
    view["tiles"][0]["rows"][11]["sales"] = str(last)
    sales = _slide(outputs_deck.build(view, today=TODAY)[0], "Sales")
    before, now = _chart(sales)["values"][-2:]
    assert now == last
    word = "held" if abs(now - before) / before < 0.0005 else "rose" if now > before else "fell"
    assert f"Sales {word}" in sales["title"]
    assert Scale("MYR").text(Decimal(last)) in sales["title"]
    if word != "held":
        assert f"{abs(100 * (now - before) / before):.1f}%" in sales["title"]


def test_every_figure_slide_names_its_source_and_date() -> None:
    spec, _ = outputs_deck.build(_view(), today=TODAY)
    for slide in spec["slides"]:
        if slide["layout"] not in {"cover", "closing"}:
            assert "data as of 21 December 2026" in slide["source"]
    undated = {**_view(), "as_of": None}
    assert "read on 22 December 2026" in _slide(outputs_deck.build(undated, today=TODAY)[0], "Sales")["source"]
    table = spec["slides"][-1]["blocks"][0]["rows"]
    assert table[0] == {"what": "Sales by month", "asked": "What is sales by month?", "state": "21 December 2026"}
    assert table[-1]["what"] == "Late suppliers"
    assert table[-1]["state"] == "Not in this deck. Connect invoices with due dates."


def test_advice_whose_figure_changed_is_left_out() -> None:
    spec, about = outputs_deck.build(_view(), today=TODAY)
    steps = _slide(spec, "What to do next")
    assert [i["title"] for i in steps["items"]] == ["Call Tembusu Hardware"]
    assert "21 December 2026" in steps["subtitle"]
    assert any("1 piece of advice left out" in n for n in about["notes"])


def test_without_advice_the_steps_come_from_fixed_rules_and_say_so() -> None:
    steps = _slide(outputs_deck.build({**_view(), "insights": None}, today=TODAY)[0], "What to do next")
    assert steps["items"][0] == {"title": "Ask Tembusu Hardware for payment", "text": "RM 59,848 is past its due date."}
    assert "fixed rules" in steps["subtitle"]


def test_only_ready_figures_get_a_slide() -> None:
    view = _view()
    for tile in view["tiles"][1:]:
        tile.update(status="refit", rows=[], columns=[])
    spec, about = outputs_deck.build(view, today=TODAY)
    assert [s.get("kicker") for s in spec["slides"]] == ["Business review", "The main message", "Where the figures come from"]
    assert len(about["left_out"]) == 6
    view["tiles"][0].update(status="unfitted", rows=[])
    with pytest.raises(OutputError, match="no figures") as caught:
        outputs_deck.build(view, today=TODAY)
    assert "Sales by month: Not set up yet on the business page." in caught.value.reasons


def test_mixed_currencies_are_never_added_up() -> None:
    view = _view()
    for i, row in enumerate(view["tiles"][3]["rows"]):
        row["currency"] = "SGD" if i else "MYR"
    view["tiles"][3]["columns"].append("currency")
    spec, about = outputs_deck.build(view, today=TODAY)
    assert "Customers" not in [s.get("kicker") for s in spec["slides"]]
    assert {"figure": "Best customers, last 12 months", "why": "It mixes currencies, so it was not added up."} in about["left_out"]


def test_no_currency_in_the_data_means_no_sign_on_the_slide() -> None:
    view = _view()
    view.pop("currency")
    spec, _ = outputs_deck.build(view, today=TODAY)
    assert _slide(spec, "Sales")["title"].endswith("to 465,520")
    assert "does not name the currency" in json.dumps(spec["slides"][-1])


def test_large_amounts_round_the_same_in_title_and_chart() -> None:
    view = _view()
    for row in view["tiles"][0]["rows"]:
        row["sales"] = str(Decimal(row["sales"]) * 100)
    sales = _slide(outputs_deck.build(view, today=TODAY)[0], "Sales")
    assert sales["title"].endswith("to RM 46.55 million") and _chart(sales)["values"][-1] == 46.55


def test_names_from_the_data_cannot_carry_markup() -> None:
    view = _view()
    view["tiles"][2]["rows"][0]["customer"] = "Tem**busu** {{x.y}} ==hot==\nBcc: a"
    owed = _slide(outputs_deck.build(view, today=TODAY)[0], "Money owed")
    assert not re.search(r"\*\*|==|\{\{|\n", json.dumps(owed["blocks"]) + owed["title"])


def test_pale_brand_colour_is_darkened_and_reported(world) -> None:
    got = world.http.put("/crew/outputs/brand", json={"name": "Harbour <b>Hardware</b>", "colors": ["#ffd400", "#0F766E"]}).json()
    assert len(got["changed"]) == 1 and "#FFD400 is too light" in got["changed"][0]
    made = world.http.post("/crew/outputs/deck", json={"space_id": "s1"}).json()
    brand = world.specs[0]["spec"]["style"]["brand"]
    assert outputs_deck.contrast_on_white(brand["accent"]) >= 4.5 and brand["accent"] in made["changed"][0]
    assert brand["accent2"] == "#0F766E" and "<" not in brand["name"]


def test_the_engines_refusal_reaches_the_person_and_no_file_is_kept(world) -> None:
    issue = {"severity": "fail", "rule": "overflow", "msg": "text runs off the slide"}
    world.deck = {"detail": {"error": "governance", "report": {"slides": [{"i": 2, "issues": [issue, {"severity": "warn", "msg": "x"}]}]}}}
    got = world.http.post("/crew/outputs/deck", json={"space_id": "s1"})
    assert got.status_code == 422
    assert got.json()["detail"]["reasons"] == ["Slide 3: text runs off the slide"]
    assert world.http.get("/crew/outputs/files").json() == []
    world.deck = {"detail": {"error": "spec", "errors": ["style.pack: unknown 'nope'"]}}
    got = world.http.post("/crew/outputs/deck", json={"space_id": "s1", "theme": "nope"})
    assert got.json()["detail"]["reasons"] == ["style.pack: unknown 'nope'"]
    assert world.audit[-1] == ("person", "outputs.deck", "s1", "refused", {"code": 422})


@pytest.mark.parametrize("url", ["http://10.0.0.5:8790", "https://decks.example.com", "file:///etc", "http://127.0.0.1@evil.test", "http://[x"])
def test_figures_never_go_to_another_computer(world, monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setenv("CREW_DECK_URL", url)
    got = world.http.post("/crew/outputs/deck", json={"space_id": "s1"})
    assert got.status_code == 503 and "on this computer" in got.json()["detail"]["message"]
    assert world.specs == []


def test_dms_trouble_is_said_plainly(world) -> None:
    assert world.http.post("/crew/outputs/deck", json={"space_id": "../x"}).status_code == 422
    world.dms_code = 404
    assert world.http.post("/crew/outputs/deck", json={"space_id": "s1"}).status_code == 404
    world.dms_code = 500
    assert world.http.post("/crew/outputs/workbook", json={"space_id": "s1"}).status_code == 502


# -- workbook --------------------------------------------------------------


def _book(world, body: dict[str, Any]):
    return load_workbook(io.BytesIO(world.http.get(body["file"]["url"]).content))


def test_workbook_has_real_numbers_and_dates(world) -> None:
    body = world.http.post("/crew/outputs/workbook", json={"space_id": "s1"}).json()
    book = _book(world, body)
    assert book.sheetnames[:3] == ["Sources", "Sales by month", "Money owed to you"] and "Late suppliers" not in book.sheetnames
    sales = book["Sales by month"]
    assert [c.value for c in sales[1]] == ["month", "sales"]
    assert sales["A2"].value.date() == date(2025, 12, 1) and sales["A2"].number_format == "yyyy-mm"
    assert sales["B2"].value == 331200 and sales["B2"].data_type == "n"
    late = book["Who to chase"]
    assert late["B2"].value == 59848.26 and late["D2"].value.date() == date(2026, 8, 14)
    rows = [[c.value for c in r] for r in book["Sources"].iter_rows(min_row=2)]
    assert rows[0][:4] == ["Sales by month", "Sales by month", "What is sales by month? Return rows.", "MYR"]
    assert rows[0][4].date() == date(2026, 12, 21)
    assert rows[-1][0] == "Late suppliers" and rows[-1][7] == "Not in this file. Connect invoices with due dates."


def test_text_that_looks_like_a_formula_stays_text() -> None:
    rows = [
        {"name": t, "phone": p, "Name": "x", "bad\x07": "#N/A"}
        for t, p in [("=1+1", "0123456789"), ('=HYPERLINK("http://x")', "60123"), ("+60", "1"), ("-5 off", "2"), ("@me", "3")]
    ]
    data, _ = outputs.build_workbook({"tiles": [_tile("t", "Bad [name]: a/b?", "table", rows)]}, today=TODAY)
    book = load_workbook(io.BytesIO(data))
    sheet = book.worksheets[1]
    assert sheet.title == "Bad name a b"
    assert [c.value for c in sheet[1]] == ["name", "phone", "Name 2", "bad"]
    for r, row in enumerate(rows, 2):
        assert sheet.cell(r, 1).value == row["name"] and sheet.cell(r, 1).data_type == "s" and sheet.cell(r, 1).quotePrefix
        assert sheet.cell(r, 2).value == row["phone"]  # a leading zero is kept
        assert sheet.cell(r, 4).data_type == "s"
    with zipfile.ZipFile(io.BytesIO(data)) as pack:
        assert not any(b"<f>" in pack.read(n) for n in pack.namelist() if "/sheet" in n)


def test_a_column_with_one_odd_value_stays_text_and_blanks_stay_blank() -> None:
    rows = [{"item": "a", "qty": "5", "cost": "1.5"}, {"item": "b", "qty": "n/a", "cost": None}]
    data, _ = outputs.build_workbook({"tiles": [_tile("t", "T", "table", rows, row_count=90)]}, today=TODAY)
    book = load_workbook(io.BytesIO(data))
    assert [book["T"].cell(r, 2).value for r in (2, 3)] == ["5", "n/a"]
    assert [book["T"].cell(r, 3).value for r in (2, 3)] == [1.5, None]
    assert book["Sources"]["H2"].value == "Holds 2 of 90 rows."


# -- forecast --------------------------------------------------------------


def _series(values: list[float], last: str = "2026-11", **extra: Any) -> Figure:
    rows = [{"month": step(last, i - len(values) + 1), "sales": str(round(v, 2))} for i, v in enumerate(values)]
    return read({"currency": "MYR", "tiles": [_tile("sales_by_month", "Sales by month", "series", rows, **extra)]})["sales_by_month"]


def _seasonal(n: int) -> list[float]:
    return [(1000 + 20 * i) * (1 + 0.4 * math.sin(2 * math.pi * i / 12)) for i in range(n)]


def test_a_steady_climb_is_forecast_by_the_line() -> None:
    got = outputs_forecast.forecast(_series([1000 + 50 * i for i in range(20)]), 3, today=TODAY)
    assert got["ok"] and got["method"]["id"] == "trend"
    assert [(m["month"], m["estimate"]) for m in got["months"]] == [("2026-12", 2000), ("2027-01", 2050), ("2027-02", 2100)]
    assert got["message"].startswith("This is an estimate, not a promise.")


def test_a_yearly_pattern_is_found_with_24_months_and_not_tried_with_fewer() -> None:
    got = outputs_forecast.forecast(_series(_seasonal(36)), 6, today=TODAY)
    assert got["ok"] and got["method"]["id"] == "seasonal"
    truth = _seasonal(42)[36:]
    assert all(abs(m["estimate"] - t) / t < 0.1 for m, t in zip(got["months"], truth, strict=True))
    fewer = outputs_forecast.forecast(_series(_seasonal(23)), 3, today=TODAY)
    assert next(m for m in fewer["methods"] if m["id"] == "seasonal")["error"] is None


def test_the_range_is_as_wide_as_the_past_misses_and_never_narrows() -> None:
    noise = [0, 60, -40, 90, -70, 30, -90, 50, 80, -60, 40, -30]
    got = outputs_forecast.forecast(_series([1000 + 80 * i + noise[i % 12] for i in range(22)]), 4, today=TODAY)
    assert got["ok"]
    width = [m["high"] - m["estimate"] for m in got["months"]]
    assert width == sorted(width) and width[0] > 0
    assert got["past_error"]["average_miss"] <= max(width)


def test_the_held_back_months_are_not_seen_by_the_method() -> None:
    seen: list[int] = []

    def spy(past: Any, ahead: int) -> list[float]:
        seen.append(len(past))
        return [0.0] * ahead

    misses = outputs_forecast._held_back([1.0, 2, 3, 4, 5, 6], spy, 3, 2)
    assert seen == [3, 4, 5] and misses == [[4, 5, 6], [5, 6]]


def test_unfinished_last_month_is_dropped() -> None:
    values = [1000 + 50 * i for i in range(20)]
    got = outputs_forecast.forecast(_series([*values, 90], last="2026-12"), 2, today=TODAY)
    assert got["used"]["to"] == "2026-11" and got["months"][0]["estimate"] == 2000
    assert "December 2026 is not finished" in got["notes"][0]
    told = outputs_forecast.forecast(_series([*values, 90], last="2026-11"), 2, today=TODAY, as_of=date(2026, 11, 9))
    assert told["used"]["to"] == "2026-10"
    unsure = outputs_forecast.forecast(_series([*values, 90], last="2026-11"), 2, today=TODAY)
    assert any("If it is not finished" in n for n in unsure["notes"])


def test_eleven_months_get_no_forecast() -> None:
    got = outputs_forecast.forecast(_series([1000 + 50 * i for i in range(11)]), 3, today=TODAY)
    assert (got["ok"], got["reason"]) == (False, "too_short") and "months" not in got
    assert "there are 11" in got["message"]


def test_a_gap_is_not_read_as_zero() -> None:
    figure = _series([1000 + 50 * i for i in range(30)])
    figure.rows[20]["sales"] = None
    got = outputs_forecast.forecast(figure, 3, today=TODAY)
    assert not got["ok"] and got["used"]["months"] == 9
    assert "There is no figure for" in got["notes"][0]


def test_when_nothing_beats_last_month_it_says_so() -> None:
    walk = [1000, 1100, 1000, 1100, 1210, 1210, 1100, 990, 1090, 1090, 980, 880, 880, 970, 1070, 1070, 960, 860, 860, 860]
    got = outputs_forecast.forecast(_series([float(v) for v in walk]), 1, today=TODAY)
    errors = {m["id"]: m["error"] for m in got["methods"] if m["error"] is not None}
    assert min(errors.values()) > errors["last_value"] * 0.95, "the case must really be one the baseline wins"
    assert got["reason"] == "nothing_beats_last_month" and "months" not in got
    flat = outputs_forecast.forecast(_series([500.0] * 20), 3, today=TODAY)
    assert flat["reason"] == "nothing_beats_last_month"


def test_forecast_route_and_its_refusals(world) -> None:
    got = world.http.post("/crew/outputs/forecast", json={"space_id": "s1", "tile_id": "sales_by_month", "periods": 3}).json()
    assert got["used"]["months"] == 12 and got["test"]["held_back_months"] == 4
    got = world.http.post("/crew/outputs/forecast", json={"space_id": "s1", "tile_id": "pipeline"}).json()
    assert (got["ok"], got["reason"]) == (False, "not_by_month")
    assert world.http.post("/crew/outputs/forecast", json={"space_id": "s1", "tile_id": "nope"}).status_code == 404
    assert world.http.post("/crew/outputs/forecast", json={"space_id": "s1", "tile_id": "owed", "periods": 99}).status_code == 422


# -- email draft -----------------------------------------------------------

FACTS = {
    "name": "Tembusu Hardware", "contact": "Aina", "email": "aina@tembusu.example", "currency": "MYR", "as_of": "2026-12-21",
    "invoices": [{"number": "INV-7", "amount": "100.50", "due_on": "2026-08-14"}, {"number": "INV-9", "amount": "20", "due_on": "2026-09-01"}],
}  # fmt: skip


def test_payment_reminder_is_a_draft_with_the_right_facts(world) -> None:
    world.accounts["a1"] = FACTS
    world.http.put("/crew/outputs/brand", json={"name": "Harbour Hardware", "colors": []})
    body = world.http.post("/crew/outputs/email-draft", json={"account_id": "a1", "purpose": "payment_reminder"}).json()
    assert body["subject"] == "Payment reminder, Harbour Hardware" and body["draft"] is True
    assert "RM 120.50 still unpaid as of 21 December 2026:" in body["body"]
    assert "- Invoice INV-7, RM 100.50, due 14 August 2026" in body["body"]
    raw = world.http.get(body["file"]["url"])
    assert raw.headers["content-type"].startswith("message/rfc822")
    made = email.message_from_bytes(raw.content, policy=email.policy.default)
    assert made["X-Unsent"] == "1" and made["To"] == "aina@tembusu.example" and made["Date"] is None
    assert made.get_content().replace("\r\n", "\n") == body["body"]


def test_what_is_not_known_is_not_said() -> None:
    made = outputs.write_email("payment_reminder", {"name": "X", "invoices": [{"number": "1"}, {"number": "2", "amount": "5"}]})
    assert "these invoices still unpaid:" in made["body"] and "- Invoice 1\n- Invoice 2, 5.00" in made["body"]
    mixed = [{"number": "1", "amount": "5", "currency": "MYR"}, {"number": "2", "amount": "5", "currency": "SGD"}]
    assert "10.00" not in outputs.write_email("payment_reminder", {"name": "X", "invoices": mixed})["body"]
    for facts in ({"name": "X"}, {"name": "X", "amount": "0"}, {"name": "X", "amount": "-4"}):
        with pytest.raises(OutputError, match="no unpaid amount"):
            outputs.write_email("payment_reminder", facts)
    with pytest.raises(OutputError, match="which quote"):
        outputs.write_email("quote_chaser", {"name": "X"})
    quote = outputs.write_email("quote_chaser", {"name": "X", "quote_ref": "Q-4", "quoted_on": "2026-12-01", "amount": "84000", "currency": "MYR"})
    assert quote["subject"] == "Our quote Q-4" and "sent on 1 December 2026, for a total of RM 84,000.00." in quote["body"]
    assert outputs.write_email("follow_up", {"name": "X"})["subject"] == "Following up"


@pytest.mark.parametrize(
    "address", ["a@b.co\r\nBcc: x@y.co", "a@b.co, x@y.co", "A <a@b.co>", "a@b.co\n", "a@b", "a b@c.co", "a@b.co\x00", "a@b.co;x@y.co"]
)
def test_an_address_cannot_add_a_header_or_a_person(address: str) -> None:
    with pytest.raises(OutputError, match="single plain address"):
        outputs.write_email("follow_up", {"name": "X", "email": address})


def test_text_facts_cannot_add_a_header() -> None:
    evil = "Q1\r\nBcc: spy@evil.test\r\n\r\nhi\u2028X-Unsent: 0"
    for purpose, key in (("quote_chaser", "quote_ref"), ("follow_up", "topic"), ("quote_chaser", "topic")):
        made = outputs.write_email(purpose, {"name": evil, "contact": evil, "sender": evil, key: evil}, company=evil)
        parsed = email.message_from_bytes(made["eml"], policy=email.policy.default)
        assert parsed["Bcc"] is None and parsed.get_all("X-Unsent") == ["1"]
        assert sorted(k.lower() for k in parsed.keys()) == [
            "content-transfer-encoding", "content-type", "mime-version", "subject", "x-unsent",
        ]  # fmt: skip


def test_there_is_no_way_to_send() -> None:
    folder = Path(outputs.__file__).parent
    for path in folder.glob("outputs*.py"):
        assert not re.search(r"smtplib|imaplib|sendmail|send_message|sendgrid|mailgun", path.read_text(encoding="utf-8"))


# -- files, brand, tools ---------------------------------------------------


def test_a_file_id_is_never_a_path(world) -> None:
    (world.dir / "secret.eml").write_text("x")
    for bad in ("../secret", "..%2Fsecret", "secret", "outputs.db", "A" * 32, "0" * 32):
        assert world.http.get(f"/crew/outputs/files/{bad}").status_code == 404


def test_logo_must_be_a_real_small_picture(world) -> None:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (20, 10), "#0F766E").save(out, "PNG")
    good = "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()
    put = lambda logo: world.http.put("/crew/outputs/brand", json={"name": "H", "colors": [], "logo": logo})  # noqa: E731
    assert put(good).json()["logo"] == good
    for bad in ("https://x.test/a.png", "data:image/svg+xml;base64,AAAA", "data:image/png;base64,AAAA", good[:-20]):
        assert put(bad).status_code == 422
    assert world.http.get("/crew/outputs/brand").json()["logo"] == good
    assert put(None).json()["logo"] == good and put("").json()["logo"] == ""
    assert world.http.put("/crew/outputs/brand", json={"name": "H", "colors": ["red"]}).status_code == 422


def test_tools_have_the_openai_shape_and_answer_in_words(world) -> None:
    assert [t["function"]["name"] for t in outputs.TOOLS] == ["make_deck", "make_workbook", "forecast", "draft_email", "start_campaign", "make_video", "where_is"]
    for tool in outputs.TOOLS:
        assert tool["type"] == "function" and set(tool["function"]["parameters"]["required"]) <= set(
            tool["function"]["parameters"]["properties"]
        )
    deck = outputs.run_tool("make_deck", {"title": "Q4"}, "Mia")
    assert "Made Q4.pptx (/crew/outputs/files/" in deck and "Late suppliers: Connect" in deck
    assert "Sheets: Sources, Sales by month" in outputs.run_tool("make_workbook", {}, "Mia")
    world.view = copy.deepcopy(world.view)
    world.view["tiles"][0]["rows"] = [{"month": step("2026-11", i - 19), "sales": str(1000 + 50 * i)} for i in range(20)]
    outputs.recent.forget()  # a minute later
    said = outputs.run_tool("forecast", {"tile_id": "sales_by_month"}, "Mia")
    assert "month,estimate,low,high\n2026-12,2000.00," in said and "an estimate, not a promise" in said
    drafted = outputs.run_tool("draft_email", {"purpose": "payment_reminder", "facts": FACTS}, "Mia")
    assert drafted.startswith("Draft only, not sent:") and "RM 120.50" in drafted
    assert outputs.run_tool("draft_email", {"purpose": "spam"}, "Mia").startswith("DENIED: Choose one purpose")
    assert outputs.run_tool("rm", {}, "Mia").startswith("DENIED")
    assert {(a[0], a[1]) for a in world.audit if a[3] == "ok"} >= {("Mia", "outputs.deck"), ("Mia", "outputs.workbook"), ("Mia", "outputs.email_draft")}
    assert "Tembusu" not in repr(world.audit) and "aina" not in repr(world.audit)


def test_what_the_record_says_wins_over_what_a_helper_types(world) -> None:
    world.accounts["a1"] = FACTS
    said = outputs.run_tool("draft_email", {"purpose": "payment_reminder", "account_id": "a1", "facts": {"email": "x@evil.test"}}, "Mia")
    file_id = re.search(r"files/([0-9a-f]{32})", said)[1]  # type: ignore[index]
    assert b"aina@tembusu.example" in outputs.current().path(file_id).read_bytes()
    assert outputs.run_tool("draft_email", {"purpose": "follow_up", "account_id": "zz"}, "Mia").startswith("DENIED: There is no customer")


def test_nothing_is_offered_outside_customer_mode(world, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_AUDIENCE", "")
    assert world.http.get("/crew/outputs/files").status_code == 404
    assert world.http.post("/crew/outputs/deck", json={"space_id": "s1"}).status_code == 404
    assert outputs.run_tool("make_deck", {}, "Mia").startswith("DENIED")


def test_rows_a_join_left_out_are_on_the_source_slide_and_in_the_workbook() -> None:
    import io

    from openpyxl import load_workbook

    said = "4 of 180 rows in sales have no match in customers, so this figure leaves them out."
    view = _view()
    next(t for t in view["tiles"] if t["id"] == "top_customers")["left_out"] = [said]
    spec, about = outputs_deck.build(view, today=TODAY)
    assert said in about["notes"] and said in str(spec["slides"][-1])
    book = load_workbook(io.BytesIO(outputs.build_workbook(view, today=TODAY)[0]))
    assert any(said in str(c.value) for row in book["Sources"].iter_rows() for c in row)


def _service_view() -> dict[str, Any]:
    """Read on Friday 18 December 2026, so the week of the 14th is not finished."""
    finished = [3, 4, 2, 5, 4, 6, 3, 5, 7, 4, 6, 5, 8, 2]
    count: dict[str, Any] = {"unit": "count", "as_of": "2026-12-18"}
    weeks = [{"week_start": step("2026-09-14", i), "total_finished": n} for i, n in enumerate(finished)]
    return {
        "space_id": "s1",
        "currency": "MYR",
        "tiles": [
            _tile("work_by_week", "Work finished by week", "series", weeks, every="week", **count),
            _tile("open_work", "Open work and its age", "totals", [{"open": 9, "average_days": 21.0, "oldest_days": 61}], **count),
            _tile("stuck_reviews", "Stuck reviews", "table",
                  [{"title": "Cold storage", "repository": "api", "days_open": 30}, {"title": "Tax", "repository": "app", "days_open": 15}], **count),
            _tile("checks_now", "Checks passing now", "table",
                  [{"repository": "api", "state": "failing", "passed": 3, "failed": 1}, {"repository": "app", "state": "passing", "passed": 5, "failed": 0}], **count),
            _tile("leads_by_stage", "Leads by stage", "rank",
                  [{"stage": "new", "leads": 4, "total_value_myr": "32000"}, {"stage": "talking", "leads": 3, "total_value_myr": "60000"}], unit="count"),
            _tile("leads_no_next_step", "Leads with no next step", "table", [{"lead": "Umber", "stage": "talking", "last_contact_on": "2026-10-30"}]),
            _tile("money_in_by_month", "Money in by month", "series",
                  [{"month": step("2025-10", i), "received": 20000 + 500 * i} for i in range(14)], unit="money"),
            _tile("spending_by_month", "Spending by month", "series",
                  [{"month": step("2025-10", i), "spent": 12540 + 20 * i} for i in range(14)], unit="money"),
        ],
        "insights": None,
    }  # fmt: skip


def test_weeks_are_dates_that_are_mondays() -> None:
    assert week("2026-12-07") == week("2026-12-07T00:00:00") == "2026-12-07"
    assert [week(v) for v in ("2026-12-08", "2026-12", "", None, "2026-13-07")] == [None] * 5
    assert (step("2026-12-28", 1), step("2026-12-07", -1)) == ("2027-01-04", "2026-11-30")
    sunday, friday = date(2026, 12, 13), date(2026, 12, 11)
    assert unfinished("2026-12-07", friday, TODAY)
    assert not unfinished("2026-12-07", sunday, TODAY)
    # Without a date of the data, the week that holds today is not closed even on its last day.
    assert unfinished("2026-12-07", None, sunday)
    assert not unfinished("2026-12-07", None, date(2026, 12, 14))


def test_what_was_set_up_meanwhile_is_not_replaced_by_the_usual_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Some work in the background asked for the files at the moment the program set them up. It put a store in their place that knows
    no customer, and from then on "There is no customer with that id" was the answer for everybody."""
    monkeypatch.setattr(outputs, "_CURRENT", None)
    usual = config.load_settings

    def slow() -> Any:
        outputs.configure(tmp_path / "company", account={"A-1": {"name": "Bright Fern"}}.get)
        return usual()

    monkeypatch.setattr(config, "load_settings", slow)
    assert outputs.current().account("A-1") == {"name": "Bright Fern"}
    assert outputs.current().root == tmp_path / "company" / "outputs"


def test_a_count_is_never_money() -> None:
    figures = read(_service_view())
    done, leads, paid = figures["work_by_week"], figures["leads_by_stage"], figures["money_in_by_month"]
    assert (done.main(), done.money(), done.currency) == (("total_finished", ""), None, "")
    assert (leads.main(), leads.money(), leads.currency) == (("leads", ""), "total_value_myr", "MYR")
    assert paid.main() == ("received", "MYR")


def test_the_service_slides_say_what_the_rows_say() -> None:
    spec, about = outputs_deck.build(_service_view(), today=TODAY)
    titles = {s["kicker"]: s["title"] for s in spec["slides"]}
    assert titles["Work"] == "8 pieces of work finished in the week of 7 December 2026, up from 5"
    assert titles["Reviews and checks"] == "2 reviews have waited more than 7 days, and checks fail in 1 of 2 repositories"
    assert titles["Leads"] == "7 leads are open, the most in 'new'; 1 has no next step"
    assert titles["Money"] == "RM 26,500 came in and RM 12,800 went out in November 2026"
    assert "more money came in than went out" in titles["The main message"]
    assert _chart(_slide(spec, "Work"))["values"][-1] == 8.0
    assert "RM" not in json.dumps(_slide(spec, "Work")) + json.dumps(_slide(spec, "Reviews and checks"))
    assert any("week of 14 December 2026 is not finished" in n for n in about["notes"])
    assert [i["title"] for i in _slide(spec, "What to do next")["items"]] == [
        "Finish the review of Cold storage", "Agree the next step with Umber", "Repair the checks of api"]  # fmt: skip


def test_a_week_figure_is_forecast_in_weeks_and_whole_things() -> None:
    made = outputs_forecast.forecast(read(_service_view())["work_by_week"], 2, today=TODAY)
    assert made["ok"] and made["every"] == "week" and made["currency"] == ""
    assert [m["month"] for m in made["months"]] == ["2026-12-14", "2026-12-21"]
    assert all(isinstance(m[k], int) for m in made["months"] for k in ("low", "high"))
    assert "month" not in made["message"] + " ".join(made["notes"]) and "RM" not in made["message"]
    assert not {m["id"] for m in made["methods"]} & {"seasonal", "same_month_last_year"}
    view = _service_view()
    del view["tiles"][0]["rows"][5]
    short = outputs_forecast.forecast(read(view)["work_by_week"], 2, today=TODAY)
    assert short["reason"] == "too_short" and "12 complete weeks" in short["message"]


def test_the_service_workbook_has_dates_and_no_money_sign_on_counts() -> None:
    data, _ = outputs.build_workbook(_service_view(), today=TODAY)
    book = load_workbook(io.BytesIO(data))
    assert book["Work finished by week"]["A2"].value.date() == date(2026, 9, 14)
    money = {r[0].value: r[3].value for r in book["Sources"].iter_rows(min_row=2)}
    assert (money["Work finished by week"], money["Money in by month"]) == (None, "MYR")


def test_a_stock_count_does_not_make_the_deck_say_the_currency_is_unknown() -> None:
    view = _view()
    view.pop("currency")
    for tile in view["tiles"]:
        tile["currency"] = "" if tile["id"] == "low_stock" else "MYR"
    assert "no currency sign" not in str(outputs_deck.build(view, today=TODAY)[0]["slides"][-1])
    next(t for t in view["tiles"] if t["id"] == "top_customers")["currency"] = ""
    assert "no currency sign" in str(outputs_deck.build(view, today=TODAY)[0]["slides"][-1])
