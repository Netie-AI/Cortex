"""The first page of a file, as data the page can draw small: its own words, rows and bars.

It is a drawing from what is in the file, not a picture of how the file looks. A picture or a video is
shown itself. Nothing here runs or trusts a file: only known kinds are opened, and only a little of each.
"""

from __future__ import annotations

import html
import re
import zipfile
from email import policy as mail_policy
from email.parser import BytesParser
from pathlib import Path
from typing import Any

from CortexOS.crew import sheets, table_calc

READ = 256 * 1024
PART = 2 * 1024 * 1024
ROWS, COLUMNS, CELL, LINES, LINE = 6, 3, 40, 8, 160
#: kind of file by its first bytes: what may be shown inline, and as what
_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)
_SLIDE = re.compile(r"ppt/slides/slide(\d+)\.xml")
_CHART = re.compile(r"ppt/charts/chart[^/]*\.xml")


def media(path: Path) -> str:
    """The media type of a picture or video, from what the file holds. Empty for anything else."""
    with path.open("rb") as src:
        head = src.read(16)
    for start, kind in _MAGIC:
        if head.startswith(start):
            return kind
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[4:8] == b"ftyp":
        return "video/mp4"
    if head.startswith(b"\x1aE\xdf\xa3"):
        return "video/webm"
    return ""


def _short(value: Any, limit: int) -> str:
    text = " ".join(str(value if value is not None else "").split())
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def _part(pack: zipfile.ZipFile, name: str) -> str:
    if pack.getinfo(name).file_size > PART:
        return ""
    return pack.read(name).decode("utf-8", "replace")


def _slides(path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(path) as pack:
        names = pack.namelist()
        pages = sorted((int(m[1]), n) for n in names if (m := _SLIDE.fullmatch(n)))
        lines: list[str] = []
        if pages:
            for para in re.findall(r"<a:p\b.*?</a:p>", _part(pack, pages[0][1]), re.S):
                said = _short(html.unescape("".join(re.findall(r"<a:t(?:\s[^>]*)?>([^<]*)</a:t>", para))), LINE)
                if said:
                    lines.append(said)
        bars: list[float] = []
        for name in sorted(n for n in names if _CHART.fullmatch(n))[:1]:
            values = re.search(r"<c:val>.*?</c:val>", _part(pack, name), re.S)
            for raw in re.findall(r"<c:v>([^<]*)</c:v>", values[0]) if values else []:
                try:
                    bars.append(float(raw))
                except ValueError:
                    continue
    return {"kind": "slides", "pages": len(pages), "lines": lines[:LINES], "bars": bars[-12:]}


def _table(columns: list[str], rows: list[list[str]], more: bool = False) -> dict[str, Any]:
    return {
        "kind": "table",
        "columns": [_short(c, CELL) for c in columns[:COLUMNS]],
        "rows": [[_short(c, CELL) for c in r[:COLUMNS]] for r in rows[:ROWS]],
        "total": None if more else len(rows),
    }


def _letter(path: Path) -> dict[str, Any]:
    with path.open("rb") as src:
        mail = BytesParser(policy=mail_policy.default).parsebytes(src.read(READ))
    body = mail.get_body(("plain",))
    text = body.get_content() if body else ""
    return {"kind": "letter", "to": _short(mail["to"], 80), "subject": _short(mail["subject"], LINE), "lines": [_short(x, LINE) for x in text.splitlines() if x.strip()][:LINES]}


def peek(path: Path) -> dict[str, Any]:
    """``kind`` is slides, table, letter, text, image, video or other. It never raises for a bad file."""
    suffix = path.suffix.lower()
    try:
        shown = media(path)
        if shown:
            return {"kind": shown.split("/")[0]}
        if suffix == ".pptx":
            return _slides(path)
        if suffix in {".xlsx", ".xlsm"}:
            first = next(iter(sheets.to_csv(path).values()), "")
            return _table(*table_calc.read_csv(first))
        if suffix in table_calc.TABLE_SUFFIXES:
            with path.open("rb") as src:
                raw = src.read(READ)
            cut = path.stat().st_size > READ
            columns, rows = table_calc.read_csv(table_calc.decode(raw), suffix)
            return _table(columns, rows, cut)
        if suffix == ".eml":
            return _letter(path)
        with path.open("rb") as src:
            text = src.read(READ).decode("utf-8-sig", "ignore" if path.stat().st_size > READ else "strict")
        if "\0" in text:
            return {"kind": "other"}
        lines = [_short(re.sub(r"[*_`]{1,3}", "", x), LINE) for x in text.splitlines() if x.strip()]
        return {"kind": "text", "lines": lines[:LINES]}
    except (OSError, ValueError, KeyError, LookupError, zipfile.BadZipFile, RuntimeError, sheets.SheetError, table_calc.TableCalcError):
        return {"kind": "other"}
