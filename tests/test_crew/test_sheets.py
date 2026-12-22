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
        "Nov_Sales.csv": 'customer,date,amount\n"Pelangi, Sdn Bhd",2026-11-03,1200.5\nTembusu,2026-11-04,300\n',
        "Nov_Stock_Nov.csv": "item,7\n",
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
        assert made["made"] == ["Nov_Sales.csv", "Nov_Stock_Nov.csv"]
        ws = workspace_for(settings.data_dir, bot)
        assert "1500.5" in table_calc.run(ws, "SELECT SUM(amount) FROM nov_sales")
        bad = web.post(f"/crew/bots/{bot}/files?name=bad.xlsx", content=io.BytesIO(b"no").read()).json()
        assert bad["made"] == [] and "could not be opened" in bad["note"]


# -- sheet copies and the person's own files -------------------------------


@pytest.fixture()
def web(crew_env: None, settings):
    with TestClient(create_app(settings)) as client:
        bot = client.post("/crew/bots", json={"name": "Sales"}).json()["id"]
        root = workspace_for(settings.data_dir, bot).root

        def put(name: str, content: bytes) -> dict:
            return client.post(f"/crew/bots/{bot}/files", params={"name": name}, content=content).json()

        yield put, root


def _xlsx(**tabs: int) -> bytes:
    book = Workbook()
    book.remove(book.active)
    for title, value in tabs.items():
        sheet = book.create_sheet(title)
        sheet.append(["n"])
        sheet.append([value])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _files(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): p.read_text() for p in root.rglob("*.csv")}


def test_a_new_workbook_takes_its_old_sheets_away(web) -> None:
    put, root = web
    assert put("a.xlsx", _xlsx(Jan=1, Feb=2)) | {"size": 0} == {
        "path": "a.xlsx", "size": 0, "made": ["a_Jan.csv", "a_Feb.csv"], "note": "",
    }
    assert put("b.xlsx", _xlsx(Jan=9))["note"] == ""
    again = put("a.xlsx", _xlsx(Feb=3, Mar=4))
    assert again["made"] == ["a_Feb.csv", "a_Mar.csv"] and again["note"] == "Old sheet copies removed: a_Jan.csv."
    assert _files(root) == {"a_Feb.csv": "n\n3\n", "a_Mar.csv": "n\n4\n", "b_Jan.csv": "n\n9\n"}
    bad = put("a.xlsx", b"no")
    assert bad["made"] == [] and "could not be opened" in bad["note"] and "a_Mar.csv" in bad["note"]
    assert set(_files(root)) == {"b_Jan.csv"}


def test_a_file_the_person_made_is_never_written_over_or_removed(web) -> None:
    put, root = web
    put("a_Jan.csv", b"mine\n")
    first = put("a.xlsx", _xlsx(Jan=1))
    assert first["made"] == ["a_Jan 2.csv"] and "saved as a_Jan 2.csv" in first["note"]
    assert put("a.xlsx", _xlsx(Jan=2))["made"] == ["a_Jan 2.csv"]
    assert _files(root) == {"a_Jan.csv": "mine\n", "a_Jan 2.csv": "n\n2\n"}
    # Uploading under the copy's name makes that name the person's too, even with the same words.
    put("a_Jan 2.csv", b"n\n2\n")
    assert put("a.xlsx", _xlsx(Jan=3))["made"] == ["a_Jan 3.csv"]
    assert _files(root)["a_Jan 2.csv"] == "n\n2\n"


def test_a_copy_somebody_changed_is_kept_and_said(web) -> None:
    put, root = web
    put("a.xlsx", _xlsx(Jan=1))
    (root / "a_Jan.csv").write_text("n\n1\nmy note\n")
    out = put("a.xlsx", _xlsx(Jan=2))
    assert out["made"] == ["a_Jan 2.csv"] and "a_Jan.csv was changed after it was made" in out["note"]
    assert "my note" in _files(root)["a_Jan.csv"]


def test_two_workbooks_with_one_sheet_name_do_not_share_a_copy(web) -> None:
    put, root = web
    put("a.xlsx", _xlsx(Jan=1))
    assert put("a.xlsm", _xlsx(Jan=5))["made"] == ["a_Jan 2.csv"]
    assert _files(root)["a_Jan.csv"] == "n\n1\n"
