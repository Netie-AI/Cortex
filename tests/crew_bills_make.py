"""Small made-up files for the tests of Match bills, read by the real reader."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from CortexOS.crew import bills_lines, bills_match, file_read
from tests import crew_files_make as make

ORDERS = "PO No,Supplier,Item code,Description,Qty,Unit,Unit price,Currency\n"
CAME = "DO No,PO No,Item code,Qty received,Unit\n"
BILLS = "Invoice No,Invoice date,PO No,Supplier,Item code,Description,Qty,Unit,Unit price,Amount,Currency\n"


def docs(files: Mapping[str, str | bytes], fixes: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    out = []
    for name, data in files.items():
        out += bills_lines.documents(name, name, file_read.read(name, data.encode() if isinstance(data, str) else data), fixes)
    return out


def check(files: Mapping[str, str | bytes], fixes: Mapping[str, Any] | None = None, **settings: Any) -> dict[str, Any]:
    return bills_match.run(docs(files, fixes), settings)


def found(got: Mapping[str, Any]) -> list[tuple[str, str, str]]:
    """(what, money, currency) of each finding."""
    return [(f["kind"], f["money"], f["currency"]) for f in got["findings"]]


def stake(got: Mapping[str, Any]) -> dict[str, str]:
    return {c: str(m) for c, m in bills_match.at_stake(got["findings"]).items()}


def paper(title: str, facts: list[str], rows: list[str], sums: list[str]) -> bytes:
    """A PDF with one line of words under the other, as a small supplier prints it."""
    return make.pdf([[*facts[:1], title, *facts[1:], "Item code Description Qty Unit Unit price Amount", *rows, *sums]], size=11)
