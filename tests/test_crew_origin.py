"""The origin file: the same answers as the browser version, and the way there from the files of a factory."""

from __future__ import annotations

import copy
import io
import json
import math
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import bills_lines, bills_store, file_read, origin

KEPT = json.loads((Path(__file__).parent / "fixtures" / "origin_core.json").read_text(encoding="utf-8"))
DAY = "2026-12-25"


def changed(edits: list[list[Any]]) -> dict[str, Any]:
    t = copy.deepcopy(KEPT["tables"])
    for sheet, a, *rest in edits:
        if a == "add":
            t[sheet].append(rest[0])
        elif a == "empty":
            t[sheet] = t[sheet][:1]
        elif a == "gone":
            del t[sheet]
        else:
            t[sheet][a][rest[0]] = rest[1]
    return t


def known(x: Any) -> Any:
    return None if isinstance(x, float) and not math.isfinite(x) else x


def answer(tables: dict[str, Any], today: str) -> dict[str, Any]:
    data, errors = origin.load(tables)
    if errors:
        return {"errors": [[e["code"], e["sheet"], e.get("row")] for e in errors]}
    out = []
    for r in origin.evaluate(data, today):
        t = r["test"] or {}
        out.append({
            "code": r["code"], "state": r["state"], "mat": known(r["mat"]), "built": known(r["built"]), "values": [known(x["value"]) for x in r["lines"]], "rvc": t.get("rvc"), "vnm": t.get("vnm"), "ctc": t.get("ctc"), "same": t.get("same_pct"), "could": known(t.get("could")), "pass": t.get("pass"),
            "todo": [[x["code"], x.get("part", x.get("field", ""))] for x in r["todo"]], "changes": [[x["kind"], x["part"]] for x in r["changes"]],
        })  # fmt: skip
    return {"products": out}


def test_every_case_gives_what_the_browser_version_gives() -> None:
    wrong = [c["name"] for c in KEPT["cases"] if answer(changed(c["edits"]), c["today"]) != c["answer"]]
    assert wrong == [] and len(KEPT["cases"]) == 221
    states = {p["state"] for c in KEPT["cases"] for p in c["answer"].get("products", [])}
    assert states == set(origin.STATES), "the cases reach every state"
    assert {t[0] for c in KEPT["cases"] for p in c["answer"].get("products", []) for t in p["todo"]} >= set(origin.SAY) - {"nobom", "chg_source", "chg_new", "chg_gone"}


def test_the_comparison_can_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(origin, "RVC_MIN", 41)
    exactly = next(c for c in KEPT["cases"] if c["name"] == "exactly 40")
    assert answer(changed(exactly["edits"]), exactly["today"]) != exactly["answer"]


def of_files(*more: tuple[str, bytes], leave: str = "") -> list[dict[str, Any]]:
    out = []
    for name, data in [*((n, (bills_store.EXAMPLES / n).read_bytes()) for n in bills_store.FOR_ORIGIN if n != leave), *more]:
        out += bills_lines.documents(name, name, file_read.read(name, data))
    return out


def test_the_way_through_the_files_ends_in_the_same_answers() -> None:
    got = origin.run(of_files(), {}, DAY)
    want = {p["code"]: p for p in KEPT["cases"][0]["answer"]["products"]}
    assert got["errors"] == [] and got["loose"] == [] and len(got["products"]) == 7
    for p in got["products"]:
        w, t = want[p["code"]], p["test"] or {}
        assert (p["state"], t.get("rvc"), t.get("vnm"), t.get("ctc"), [[x["code"], x.get("part", "")] for x in p["todo"]]) == (w["state"], w["rvc"], w["vnm"], w["ctc"], w["todo"]), p["code"]
        assert all(x["source"]["where"].startswith("sheet invoices, row ") for x in p["lines"] if x["inv"])


def test_what_is_in_no_file_is_typed_in() -> None:
    """Without the sheet of products there is only the parts list and the invoices: everything else is asked for, and nothing is made up."""
    docs = of_files(leave="Products and costs.xlsx")
    first = origin.run(docs, {}, DAY)["products"][0]
    assert first["code"] == "TB-FAN16" and first["state"] == "papers" and first["test"] is None
    assert {t["code"] for t in first["todo"]} == {"producths", "cost", "fob", "dest", "rule"} and all(s.endswith(".") for s in first["said"])
    form = {"products": {"TB-FAN16": {"hs": "8414.51", "to": "Thailand", "labour": "6.2", "overhead": "5.1", "other": "1.8", "profit": "7.4", "fob": "62", "rule": "2026-12-01"}}}
    done = origin.run(docs, form, DAY)["products"][0]
    assert (done["state"], done["test"]["rvc"]) == ("ready", 58.87)
    dearer = origin.run(docs, {**form, "rates": {"CNY": "0.70"}}, DAY)["products"][0]
    assert dearer["test"]["vnm"] == 29.75 and "sum" in {t["code"] for t in dearer["todo"]}, "another rate, and the costs do not add up any more"
    lost = origin.run(docs, {**form, "parts": {"GRL-16": {"paper": "", "country": "CN"}}}, DAY)["products"][0]
    assert lost["lines"][2]["where"] == "China, not ASEAN"


def test_an_invoice_line_that_fits_no_part_is_shown_and_not_used_until_a_person_says_so() -> None:
    odd = ("Invoice ZZ-1.csv", b"Invoice No,Date,Supplier,Description,Qty,Unit price,Currency,Country\nZZ-1,20/12/2026,New Firm,AC motor,10,40.00,CNY,China\n")
    docs = of_files(odd)
    got = origin.run(docs, {}, DAY)
    assert [(x["say"], x["may"]) for x in got["loose"]] == [("AC motor", "MOT-16")] and got["products"][0]["test"]["rvc"] == 58.87
    told = origin.run(docs, {"same": {got["loose"][0]["line"]: "MOT-16"}, "rates": {"CNY": "0.6"}}, DAY)
    assert told["loose"] == [] and told["products"][0]["lines"][0]["value"] == 24.0, "the newest invoice counts: 40.00 at 0.60"


def test_the_excel_has_live_sums_with_their_results_and_says_who_signs() -> None:
    from openpyxl import load_workbook

    got = origin.run(of_files(), {}, DAY)
    for p in got["products"]:
        data = origin.workbook(p, got["company"], DAY, example=True)
        live, seen = load_workbook(io.BytesIO(data)), load_workbook(io.BytesIO(data), data_only=True)
        page, shown = live["Cost analysis"], seen["Cost analysis"]
        whole = " ".join(str(c) for row in shown.iter_rows(values_only=True) for c in row if c)
        assert "does not certify" in whole and "checks every figure against the original invoices and signs" in whole and "Invented example" in whole
        row = next(r for r in range(1, 40) if page.cell(r, 2).value == "FOB price")
        assert str(page.cell(row, 6).value).startswith("=SUM(F") and shown.cell(row, 6).value == p["built"], p["code"]
        materials = [shown.cell(r, 6).value or 0 for r in range(15, 15 + len(p["lines"]))]
        assert round(sum(materials), 2) == p["mat"]
        if p["test"]:
            assert seen["Origin test"]["B3"].value == pytest.approx(p["test"]["rvc"] / 100) and "does not certify" in " ".join(str(c.value) for c in seen["Origin test"]["A"])
        said = [c.value for c in seen["To do"]["A"]][1:]
        assert said == (p["said"] + p["changed"] or ["Nothing is missing."])
