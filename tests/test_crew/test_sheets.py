"""An uploaded workbook becomes CSV a helper can calculate from."""

from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from CortexOS.crew import sheets, table_calc
from CortexOS.crew.server import create_app
from CortexOS.crew.workspace import workspace_for


def _book(path: Path, formula: bool = False) -> None:
    book = Workbook()
    first = book.active
    first.title = "Sales"
    first.append(["customer", "date", "amount"])
    first.append(["Pelangi, Sdn Bhd", datetime(2026, 11, 3), 1200.5])
    first.append(["Tembusu", datetime(2026, 11, 4), 300])
    if formula:
        first.append(["Total", None, "=SUM(C2:C3)"])
    book.create_sheet("Empty")
    book.create_sheet("Stock&Nov").append(["item", 7])
    book.save(path)


def test_each_sheet_with_data_becomes_one_csv(tmp_path: Path) -> None:
    _book(tmp_path / "Nov.xlsx")
    out = sheets.to_csv(tmp_path / "Nov.xlsx") if (tmp_path / "Nov.xlsx").exists() else {}
    assert out == {
        "Nov - Sales.csv": 'customer,date,amount\n"Pelangi, Sdn Bhd",2026-11-03,1200.5\nTembusu,2026-11-04,300\n',
        "Nov - Stock_Nov.csv": "item,7\n",
    }


def test_formula_without_a_result_is_said_not_read_as_blank(tmp_path: Path) -> None:
    _book(tmp_path / "f.xlsx", formula=True)
    with pytest.raises(sheets.SheetError, match="no saved result"):
        sheets.to_csv(tmp_path / "f.xlsx")


def test_not_a_workbook(tmp_path: Path) -> None:
    (tmp_path / "x.xlsx").write_bytes(b"hello")
    with pytest.raises(sheets.SheetError, match="could not be opened"):
        sheets.to_csv(tmp_path / "x.xlsx")


def test_upload_makes_it_ready_to_calculate(crew_env: None, settings, tmp_path: Path) -> None:
    _book(tmp_path / "Nov.xlsx")
    with TestClient(create_app(settings)) as web:
        bot = web.post("/crew/bots", json={"name": "Sales"}).json()["id"]
        raw = (tmp_path / "Nov.xlsx").read_bytes()
        made = web.post(f"/crew/bots/{bot}/files?name=Nov.xlsx", content=raw).json()
        assert made["made"] == ["Nov - Sales.csv", "Nov - Stock_Nov.csv"]
        ws = workspace_for(settings.data_dir, bot)
        assert "1500.5" in table_calc.run(ws, "SELECT SUM(amount) FROM nov_sales")
        bad = web.post(f"/crew/bots/{bot}/files?name=bad.xlsx", content=io.BytesIO(b"no").read()).json()
        assert bad["made"] == [] and "could not be opened" in bad["note"]
