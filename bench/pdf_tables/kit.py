"""Ways to print an invented document to PDF, with the true rows beside it.

Needs Google Chrome, LibreOffice and reportlab (BSD). Only the person who makes the
files needs those: the PDFs and their truth are kept in the repo and tests read them.
"""

from __future__ import annotations

import io
import random
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import date, timedelta
from html import escape
from pathlib import Path
from typing import Any

Rows = list[list[str]]


@dataclass
class Doc:
    pdf: bytes
    tables: list[dict[str, Any]] = field(default_factory=list)


def truth(columns: list[str], rows: Rows) -> dict[str, Any]:
    return {"columns": columns, "rows": rows}


def rm(cents: int) -> str:
    return f"{cents / 100:,.2f}"


class Dice(random.Random):
    def day(self, start: date, within: int) -> date:
        return start + timedelta(days=self.randrange(within))


def chrome(body: str, css: str = "") -> bytes:
    page = f"<!doctype html><meta charset=utf-8><style>@page{{size:A4;margin:14mm}}body{{font:10pt Arial}}{css}</style>{body}"
    with tempfile.TemporaryDirectory() as d:
        src, out = Path(d, "x.html"), Path(d, "x.pdf")
        src.write_text(page, encoding="utf-8")
        subprocess.run(
            ["google-chrome", "--headless=new", "--no-sandbox", "--disable-gpu", f"--user-data-dir={d}/p", "--no-pdf-header-footer",
             f"--print-to-pdf={out}", src.as_uri()], check=True, capture_output=True, timeout=120)
        return out.read_bytes()


def office(name: str, data: bytes) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        src = Path(d, name)
        src.write_bytes(data)
        subprocess.run(
            [shutil.which("soffice") or "soffice", f"-env:UserInstallation=file://{d}/p", "--headless", "--convert-to", "pdf", "--outdir", d, str(src)],
            check=True, capture_output=True, timeout=180)
        return src.with_suffix(".pdf").read_bytes()


def html_table(columns: list[str], rows: Rows, right: set[int] = frozenset(), foot: list[tuple[str, str]] = (), cls: str = "") -> str:  # type: ignore[assignment]
    def cell(tag: str, i: int, text: str) -> str:
        return f"<{tag}{' class=r' if i in right else ''}>{escape(text).replace(chr(10), '<br>')}</{tag}>"

    head = "".join(cell("th", i, c) for i, c in enumerate(columns))
    body = "".join("<tr>" + "".join(cell("td", i, c) for i, c in enumerate(r)) + "</tr>" for r in rows)
    span = len(columns) - 1
    end = "".join(f"<tr class=f><td class=r colspan={span}>{escape(a)}</td><td class=r>{b}</td></tr>" for a, b in foot)
    return f"<table class='{cls}'><thead><tr>{head}</tr></thead><tbody>{body}{end}</tbody></table>"


class Paper:
    """reportlab with a pen: words at exact places, measured in points from the top left."""

    def __init__(self, wide: bool = False) -> None:
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.pdfgen.canvas import Canvas

        self.w, self.h = landscape(A4) if wide else A4
        self.buf = io.BytesIO()
        self.c = Canvas(self.buf, pagesize=(self.w, self.h), invariant=1)

    def put(self, x: float, y: float, text: str, font: str = "Helvetica", size: float = 9, align: str = "l") -> None:
        self.c.setFont(font, size)
        {"l": self.c.drawString, "r": self.c.drawRightString, "c": self.c.drawCentredString}[align](x, self.h - y, text)

    def line(self, x0: float, y0: float, x1: float, y1: float, width: float = 0.6) -> None:
        self.c.setLineWidth(width)
        self.c.line(x0, self.h - y0, x1, self.h - y1)

    def box(self, x0: float, y0: float, x1: float, y1: float, grey: float) -> None:
        self.c.setFillGray(grey)
        self.c.rect(x0, self.h - y1, x1 - x0, y1 - y0, stroke=0, fill=1)
        self.c.setFillGray(0)

    def turn(self) -> None:
        self.c.showPage()

    def done(self) -> bytes:
        self.c.save()
        return self.buf.getvalue()
