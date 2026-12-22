"""Excel in, CSV out: a helper reads text, so each sheet gets a CSV copy beside the workbook.

Values only. Formulas give the value Excel last saved; a workbook another
program wrote may hold none, and that is reported instead of read as empty.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date, datetime, time
from pathlib import Path

MAX_ROWS = 200_000
MAX_CELLS = 2_000_000
MAX_UNZIPPED = 200 * 1024 * 1024


class SheetError(ValueError):
    """One plain sentence for the person."""


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time() else value.isoformat(" ")
    if isinstance(value, date | time):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return str(value)


def to_csv(path: Path) -> dict[str, str]:
    """``{csv file name: csv text}`` for every sheet that has data."""
    from openpyxl import load_workbook

    try:
        with zipfile.ZipFile(path) as pack:
            if sum(i.file_size for i in pack.infolist()) > MAX_UNZIPPED:
                raise SheetError("This workbook is too large once opened. Save the sheet you need as CSV.")
        values = load_workbook(path, read_only=True, data_only=True)
        formulas = load_workbook(path, read_only=True, data_only=False)
    except SheetError:
        raise
    except Exception as exc:  # noqa: BLE001 - a damaged workbook fails in many ways
        raise SheetError("This Excel file could not be opened. Save it again in Excel, or as CSV.") from exc
    out: dict[str, str] = {}
    cells = 0
    try:
        for sheet in values.worksheets:
            sheet.reset_dimensions()  # some programs save a wrong size, and rows go missing
            source = formulas[sheet.title]
            source.reset_dimensions()
            buf = io.StringIO()
            write = csv.writer(buf, lineterminator="\n").writerow
            blanks: list[list[str]] = []
            used = False
            pairs = zip(sheet.iter_rows(values_only=True), source.iter_rows(values_only=True), strict=False)
            for n, (row, raw) in enumerate(pairs, 1):
                cells += len(row)
                if n > MAX_ROWS or cells > MAX_CELLS:
                    raise SheetError(f"Sheet '{sheet.title}' is too long. Save the part you need as CSV.")
                for seen, made in zip(row, raw, strict=False):
                    if seen is None and isinstance(made, str) and made.startswith("="):
                        raise SheetError(
                            f"Sheet '{sheet.title}' has formulas with no saved result. "
                            "Open it in Excel, save it, and add it again."
                        )
                line = [_text(v) for v in row]
                while line and not line[-1]:
                    line.pop()
                if not line:
                    blanks.append(line)
                    continue
                if used:
                    for _ in blanks:
                        write([])
                blanks.clear()
                write(line)
                used = True
            if used:
                clean = re.sub(r"[^\w .()-]+", "_", sheet.title).strip(" .") or "Sheet"
                name = f"{path.stem} - {clean}.csv"
                k = 2
                while name in out:
                    name = f"{path.stem} - {clean} {k}.csv"
                    k += 1
                out[name] = buf.getvalue()
    finally:
        values.close()
        formulas.close()
    if not out:
        raise SheetError("This Excel file has no data in it.")
    return out
