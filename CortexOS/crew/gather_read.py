"""Open a file a company sends and get its tables and text. Nothing in it is run.

Every file is treated as hostile. It is recognised by its first bytes, not only
its name. Zip members are read in memory and never written under their own name.
XML with a DOCTYPE is refused, so no entity is ever expanded. SQLite is opened
read-only and only stored tables are read. Formulas give their saved value.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import sqlite3
import tempfile
import time as clock
import zipfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import PurePosixPath
from typing import Any
from xml.etree import ElementTree
from xml.parsers import expat

from CortexOS.crew import gather_clean

MAX_ROWS = 200_000
MAX_CELLS = 2_000_000
MAX_UNZIPPED = 150 * 1024 * 1024
MAX_RATIO = 200  # a member that grows more than this, past 10 MB, is a zip bomb
MAX_PARTS = 300
MAX_DEPTH = 2
MAX_TABLES = 60
MAX_TEXT = 2_000_000
MAX_LETTERS = 60_000_000  # in all cells: one long text used a million times is a bomb too
SQLITE_SECONDS = 20.0

TEXT_KINDS = {".txt": "txt", ".md": "txt", ".log": "txt"}
SUFFIX_KINDS = {
    ".csv": "csv", ".tsv": "csv", ".xlsx": "xlsx", ".xlsm": "xlsx", ".json": "json", ".jsonl": "json",
    ".eml": "eml", ".mbox": "mbox", ".html": "html", ".htm": "html", ".pdf": "pdf", ".docx": "docx",
    ".zip": "zip", ".db": "sqlite", ".sqlite": "sqlite", ".sqlite3": "sqlite", **TEXT_KINDS,
}


class ReadError(ValueError):
    """One plain sentence for the person: why this file could not be read."""


@dataclass
class Sheet:
    name: str
    rows: list[list[Any]]
    has_header: bool = False
    derived: bool = False
    aside: list[tuple[str, str]] = field(default_factory=list)  # (reason, text) of lines that are no rows
    good: list[str] = field(default_factory=list)  # checks that came out right
    bad: list[str] = field(default_factory=list)


@dataclass
class Read:
    kind: str
    sheets: list[Sheet] = field(default_factory=list)
    text: str = ""
    problems: list[str] = field(default_factory=list)
    children: list[tuple[str, bytes]] = field(default_factory=list)


class Budget:
    """One allowance for an upload and everything packed inside it."""

    def __init__(self) -> None:
        self.bytes = MAX_UNZIPPED
        self.parts = MAX_PARTS
        self.cells = MAX_CELLS
        self.letters = MAX_LETTERS

    def spend(self, size: int) -> None:
        self.bytes -= size
        self.parts -= 1
        if self.bytes < 0:
            raise ReadError(f"This file opens to more than {MAX_UNZIPPED // (1024 * 1024)} MB, so it was not read.")
        if self.parts < 0:
            raise ReadError(f"This file has more than {MAX_PARTS} parts inside, so it was not read.")

    def row(self, cells: Sequence[Any], row: int) -> None:
        self.cells -= len(cells) + 1
        self.letters -= sum(len(c) for c in cells if isinstance(c, str | bytes))
        if self.cells < 0 or self.letters < 0 or row > MAX_ROWS:
            raise ReadError(f"This is too long to read. The limit is {MAX_ROWS:,} rows. Send a smaller part.")


# -- which kind ---------------------------------------------------------------


def kind_of(name: str, data: bytes) -> str:
    suffix = PurePosixPath(name.lower()).suffix
    if data.startswith(b"SQLite format 3\0"):
        return "sqlite"
    if data[:1024].lstrip().startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise ReadError("This is an old Office file. Save it as .xlsx or .docx and add it again.")
    if data.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as pack:
                names = set(pack.namelist())
        except (zipfile.BadZipFile, ValueError, OSError, NotImplementedError) as exc:
            raise ReadError("This file is damaged and could not be opened.") from exc
        if "xl/workbook.xml" in names:
            return "xlsx"
        return "docx" if "word/document.xml" in names else "zip"
    kind = SUFFIX_KINDS.get(suffix)
    if kind in {"xlsx", "docx", "zip", "sqlite", "pdf"}:
        raise ReadError(f"The name ends in {suffix}, but the file is not a real {suffix} file.")
    if kind is None:
        raise ReadError(f"Files of this kind ({suffix or 'no ending'}) cannot be read yet.")
    return kind


def read(name: str, data: bytes, budget: Budget | None = None) -> Read:
    """Tables, text and packed files. Raises ``ReadError`` with one plain sentence."""
    if not data.strip():
        raise ReadError("This file is empty.")
    budget = budget or Budget()
    kind = kind_of(name, data)
    reader = {
        "csv": _csv, "txt": _txt, "json": _json, "xlsx": _xlsx, "docx": _docx, "sqlite": _sqlite,
        "eml": _eml, "mbox": _mbox, "html": _html, "zip": _zip, "pdf": _pdf,
    }[kind]
    out = Read(kind)
    try:
        reader(name, data, out, budget)
    except ReadError:
        raise
    except (RecursionError, MemoryError) as exc:
        raise ReadError("This file is nested too deeply or is too large to read.") from exc
    except Exception as exc:  # noqa: BLE001 - a damaged or hostile file fails in many ways
        raise ReadError(f"This {kind} file is damaged and could not be read.") from exc
    if len(out.text) > MAX_TEXT:
        out.problems.append(f"Only the first {MAX_TEXT:,} letters of the text are kept for search.")
        out.text = out.text[:MAX_TEXT]
    if len(out.sheets) > MAX_TABLES:
        left = ", ".join(s.name for s in out.sheets[MAX_TABLES:][:5])
        out.problems.append(f"{len(out.sheets) - MAX_TABLES} tables past the first {MAX_TABLES} were not read: {left}.")
        out.sheets = out.sheets[:MAX_TABLES]
    return out


def stem(name: str) -> str:
    return PurePosixPath(name).stem or "file"


def decode(data: bytes, problems: list[str]) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    zeros = data[:2000].count(0)
    if zeros:
        half = data[1:2000:2].count(0), data[0:2000:2].count(0)
        if zeros > 0.3 * len(data[:2000]) and min(half) == 0:
            return data.decode("utf-16-le" if half[0] else "utf-16-be", "replace")
        raise ReadError("This is not a text file, so it could not be read.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        text = data.decode("gb18030")
        chinese = len(re.findall("[\u4e00-\u9fff]", text))
        if chinese >= 4 and chinese > 0.5 * sum(1 for c in text if ord(c) > 127):
            problems.append("The letters are in an older Chinese encoding (GB18030). Check that the names look right.")
            return text
    except UnicodeDecodeError:
        pass
    problems.append("The letters are in an older Windows encoding (cp1252). Check that names with accents look right.")
    return data.decode("cp1252", "replace")


# -- csv and text -------------------------------------------------------------


def _delimiter(text: str) -> str:
    lines = [line for line in text.splitlines()[:200] if line.strip()][:40]
    best, score = ",", 0.0
    for mark in ",;\t|":
        counts = [len(next(csv.reader([line], delimiter=mark), [])) - 1 for line in lines]
        used = [c for c in counts if c]
        if not used:
            continue
        common = max(set(used), key=used.count)
        # The mark that gives the same number of columns on most lines wins.
        points = used.count(common) / len(lines) + min(common, 20) / 1000
        if points > score:
            best, score = mark, points
    return best


def _csv(name: str, data: bytes, out: Read, budget: Budget) -> None:
    text = decode(data, out.problems)
    first, _, rest = text.partition("\n")
    said = re.fullmatch(r"sep=(.)\s*", first)  # Excel writes this line for itself
    if said:
        text = rest
    mark = said[1] if said else "\t" if name.lower().endswith(".tsv") else _delimiter(text)

    def parse(**how: Any) -> list[list[Any]]:
        rows: list[list[Any]] = []
        for row in csv.reader(io.StringIO(text, newline=""), delimiter=mark, **how):
            budget.row(row, len(rows))
            rows.append(list(row))
        return rows

    try:
        rows = parse(strict=True)
    except csv.Error as exc:
        budget.cells, budget.letters = max(budget.cells, MAX_CELLS // 2), max(budget.letters, MAX_LETTERS // 2)
        if "unexpected end" in str(exc) or "field larger" in str(exc):
            # One open quote would swallow every row after it without a word.
            out.problems.append("A quote mark is opened and never closed, so each line was read as one row. Check the rows.")
            rows = parse(quoting=csv.QUOTE_NONE)
        else:
            out.problems.append("Some quote marks are in odd places. Check the text in this file.")
            rows = parse()
    out.sheets.append(Sheet(stem(name), rows))


def _txt(name: str, data: bytes, out: Read, budget: Budget) -> None:
    out.text = decode(data, out.problems)
    _invoices(out, name)


PDF_PAGE = "pdf_page"


def _pdf(name: str, data: bytes, out: Read, budget: Budget) -> None:
    from CortexOS.crew.gather_pdf import PdfProblem, tables, words

    try:
        out.text, problems = words(data)
    except PdfProblem as exc:
        raise ReadError(str(exc)) from None
    out.problems += problems
    _invoices(out, name)
    try:
        got = tables(data)
    except PdfProblem:
        out.problems.append("The tables in this PDF could not be read as rows. The words are kept as text to search.")
        return
    for t in got["tables"]:
        sheet = Sheet(stem(name), [[*t["columns"], PDF_PAGE]], has_header=True, good=t["good"], bad=t["bad"])
        for n, (row, page) in enumerate(zip(t["rows"], t["pages"], strict=True)):
            budget.row([*row, page], n)
            sheet.rows.append([*row, page])
        sheet.aside = [("total row", f"page {p}: {x}") for p, x in t["foot"]] + [("not a row", f"page {p}: {x}") for p, x in t["loose"]]
        if t["loose"]:
            sheet.bad.append(f"{len(t['loose'])} lines inside a table are not rows and were left out: {t['loose'][0][1][:60]!r}.")
        out.sheets.append(sheet)
    if got["unclear"]:
        where = ", ".join(map(str, got["unclear"][:10]))
        out.problems.append(
            f"Page {where}: there may be a table whose columns are not clear. It is kept as text to search, not as rows. "
            "Send the Excel for exact rows."
        )
    if got["stopped"]:
        out.problems.append(f"Reading tables took too long. Rows were taken from the first {got['pages']} pages only.")


# -- json ---------------------------------------------------------------------


def _json(name: str, data: bytes, out: Read, budget: Budget) -> None:
    text = decode(data, out.problems)
    twice: list[str] = []

    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        found: dict[str, Any] = {}
        for key, value in items:
            if key in found:
                twice.append(key)
            found[key] = value
        return found

    def load(raw: str) -> Any:
        # Numbers stay as written, so no digit is lost. NaN is not a number.
        return json.loads(raw, parse_float=str, parse_int=str, parse_constant=lambda _c: None, object_pairs_hook=pairs)

    try:
        top = load(text)
    except json.JSONDecodeError as exc:
        lines = [line for line in text.splitlines() if line.strip()]
        try:
            if len(lines) < 2:
                raise ValueError from exc
            top = [load(line) for line in lines]
        except ValueError:
            raise ReadError(f"This JSON file is broken near line {exc.lineno}, so it was not read.") from exc
    if twice:
        out.problems.append(f"The same field is written twice in one record ({twice[0]!r}). The last one is used.")
    tables: dict[str, list[dict[str, Any]]] = {}
    base = stem(name)
    if isinstance(top, list):
        _records(base, top, tables, out)
    elif isinstance(top, dict):
        found = {k: v for k, v in top.items() if isinstance(v, list) and any(isinstance(x, dict) for x in v)}
        for key, value in found.items():
            _records(key if key.lower() not in {"data", "items", "results", "records", "rows"} else base, value, tables, out)
        rest = {k: v for k, v in top.items() if k not in found}
        if not found:
            _records(base, [top], tables, out)
        elif rest:
            out.text = json.dumps(rest, ensure_ascii=False)[:MAX_TEXT]
            out.problems.append(f"Fields outside the lists are kept as text only: {', '.join(list(rest)[:5])}.")
    for table, records in tables.items():
        columns = list(dict.fromkeys(k for r in records for k in r))
        rows: list[list[Any]] = [columns]
        for n, record in enumerate(records):
            rows.append([record.get(c) for c in columns])
            budget.row(rows[-1], n)
        out.sheets.append(Sheet(table, rows, has_header=True))
    if not tables and not out.text:
        raise ReadError("This JSON file has no list of records in it.")


def _records(name: str, items: list[Any], tables: dict[str, list[dict[str, Any]]], out: Read) -> None:
    records = tables.setdefault(name, [])
    odd = 0
    for item in items:
        if not isinstance(item, dict):
            odd += 1
            continue
        flat: dict[str, Any] = {}
        inner: list[tuple[str, list[Any]]] = []
        _flatten("", item, flat, inner)
        records.append(flat)
        key = next((k for k in flat if gather_clean.is_id(k)), next(iter(flat), None))
        for child, rows in inner:
            tied = [{f"{name}_{key}": flat.get(key) if key else None, **r} if isinstance(r, dict) else r for r in rows]
            _records(f"{name}_{child}", tied, tables, out)
    if odd:
        out.problems.append(f"{name}: {odd} items are not records and were not read.")


def _flatten(prefix: str, item: dict[str, Any], flat: dict[str, Any], inner: list[tuple[str, list[Any]]]) -> None:
    for key, value in item.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            _flatten(f"{name}_", value, flat, inner)
        elif isinstance(value, list) and any(isinstance(v, dict) for v in value):
            inner.append((name, value))
        elif isinstance(value, list):
            flat[name] = "; ".join(gather_clean.plain(v) for v in value if not isinstance(v, list))
        else:
            flat[name] = value


# -- zip, and the Office files that are zips ----------------------------------


def _member(pack: zipfile.ZipFile, info: zipfile.ZipInfo, budget: Budget) -> bytes:
    if info.flag_bits & 1:
        raise ReadError("This file is locked with a password. Remove the password and add it again.")
    if info.file_size > 10 * 1024 * 1024 and info.file_size > MAX_RATIO * max(info.compress_size, 1):
        raise ReadError("This file opens to a far larger size than it should, so it was not read.")
    budget.spend(info.file_size)
    with pack.open(info) as src:
        data = src.read(info.file_size + 1)  # the size in the list is a claim, so it is also the limit
    if len(data) > info.file_size:
        raise ReadError("This file opens to a larger size than it says, so it was not read.")
    return data


class _Stop(Exception):
    pass


def _no_doctype(data: bytes) -> None:
    """Refuse a DOCTYPE. It must come before the first element, so the check stops there."""
    parser = expat.ParserCreate()

    def doctype(*_a: Any) -> None:
        raise ReadError("This file holds XML instructions that a normal Office file never has, so it was not read.")

    def element(*_a: Any) -> None:
        raise _Stop

    parser.StartDoctypeDeclHandler = doctype
    parser.StartElementHandler = element
    try:
        parser.Parse(data, True)
    except _Stop:
        return
    except expat.ExpatError as exc:
        raise ReadError("A part of this file is damaged and could not be read.") from exc


def _safe_pack(data: bytes, budget: Budget) -> dict[str, bytes]:
    """All parts of an Office file, checked before any Office code sees them."""
    parts: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(data)) as pack:
        for info in pack.infolist():
            if info.is_dir():
                continue
            if info.filename in parts:
                raise ReadError("This file has two parts with one name, so it was not read.")
            raw = _member(pack, info, budget)
            parts[info.filename] = raw
            if info.filename.lower().endswith((".xml", ".rels", ".vml")):
                _no_doctype(raw)
    return parts


def _xlsx(name: str, data: bytes, out: Read, budget: Budget) -> None:
    from openpyxl import load_workbook

    parts = _safe_pack(data, budget)
    if any(p.lower().endswith("vbaproject.bin") for p in parts):
        out.problems.append("This workbook has macros. They were not run.")
    values = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
    formulas = load_workbook(io.BytesIO(data), read_only=True, data_only=False, keep_links=False)
    base = stem(name)
    try:
        for sheet in values.worksheets:
            sheet.reset_dimensions()  # some programs save a wrong size, and rows go missing
            source = formulas[sheet.title]
            source.reset_dimensions()
            rows: list[list[Any]] = []
            unsaved: list[str] = []
            pairs = zip(sheet.iter_rows(values_only=True), source.iter_rows(values_only=True), strict=False)
            for n, (row, raw) in enumerate(pairs, 1):
                budget.row(row, n)
                for k, (seen, made) in enumerate(zip(row, raw, strict=False)):
                    if seen is None and made is not None and (not isinstance(made, str) or made.startswith("=")):
                        unsaved.append(f"row {n} column {k + 1}")
                rows.append(list(row))
            if not any(c not in (None, "") for r in rows for c in r) and not unsaved:
                continue
            title = base if re.fullmatch(r"(?i)sheet ?\d*", sheet.title.strip()) else sheet.title
            if unsaved:
                out.problems.append(
                    f"{sheet.title}: {len(unsaved)} {'formula has' if len(unsaved) == 1 else 'formulas have'} no saved result ({', '.join(unsaved[:3])}), left "
                    "blank, not 0. Open the file in Excel, save it, and add it again."
                )
            if sheet.sheet_state != "visible":
                out.problems.append(f"{sheet.title}: this sheet is hidden in the workbook. It was read too.")
            out.sheets.append(Sheet(title, rows))
    finally:
        values.close()
        formulas.close()
    if not out.sheets:
        raise ReadError("This Excel file has no data in it.")


# Taken out by an edit, moved away, or a second copy of the same shape for old programs.
_DOCX_SKIP = {"del", "moveFrom", "Fallback", "pPr", "tblPr", "tblGrid", "tcPr", "sectPr"}
_DOCX_MARKS = {"tab": "\t", "br": "\n", "cr": "\n", "noBreakHyphen": "-"}
_DOCX_BESIDE = re.compile(r"word/(?:header|footer|footnotes|endnotes)\d*\.xml")


def _local(node: Any) -> str:
    """The name without its address: Word writes one of two addresses, by how the file was saved."""
    return str(node.tag).rsplit("}", 1)[-1]


def _attr(node: Any, name: str) -> str:
    return next((str(v) for k, v in node.attrib.items() if k.rsplit("}", 1)[-1] == name), "")


def _down(node: Any, *path: str) -> Any:
    for name in path:
        node = next((c for c in node if _local(c) == name), None) if node is not None else None
    return node


class _Word:
    """Text and tables of a Word file, in reading order."""

    def __init__(self, budget: Budget) -> None:
        self.budget = budget
        self.tables: list[list[list[str]]] = []

    def blocks(self, node: Any) -> list[str]:
        lines: list[str] = []
        for child in node:
            name = _local(child)
            if name == "p":
                boxes: list[Any] = []
                lines += self._words(child, boxes).split("\n")
                for box in boxes:  # a text box hangs inside a paragraph and has paragraphs of its own
                    lines += self.blocks(box)
            elif name == "tbl":
                lines += self._table(child)
            elif name not in _DOCX_SKIP:
                lines += self.blocks(child)
        return lines

    def _words(self, node: Any, boxes: list[Any]) -> str:
        out = []
        for child in node:
            name = _local(child)
            if name == "t":
                out.append(child.text or "")
            elif name == "txbxContent":
                boxes.append(child)
            elif name in _DOCX_MARKS:
                out.append(_DOCX_MARKS[name])
            elif name not in _DOCX_SKIP and not (name == "r" and self._hidden(child)):
                out.append(self._words(child, boxes))
        return "".join(out)

    @staticmethod
    def _hidden(run: Any) -> bool:
        off = _down(run, "rPr", "vanish")
        return off is not None and _attr(off, "val") not in {"0", "false", "off"}

    def _parts(self, node: Any, wanted: str) -> Iterator[Any]:
        """Rows of a table or cells of a row, also inside a form field or a marked insertion."""
        for child in node:
            name = _local(child)
            if name == wanted:
                yield child
            elif name in {"sdt", "sdtContent", "ins", "customXml", "moveTo"}:
                yield from self._parts(child, wanted)

    def _table(self, table: Any) -> list[str]:
        spot = len(self.tables)
        self.tables.append([])  # so a table inside a cell comes after this one
        rows: list[list[str]] = []
        lines: list[str] = []
        for tr in self._parts(table, "tr"):
            how = _down(tr, "trPr")
            if how is not None and _down(how, "del") is not None:
                continue
            row = [""] * self._count(_down(how, "gridBefore"), 0)
            seen: list[str] = []
            for tc in self._parts(tr, "tc"):
                props = _down(tc, "tcPr")
                merge = _down(props, "vMerge")
                text = "\n".join(x for x in self.blocks(tc) if x.strip())
                if merge is not None and _attr(merge, "val") != "restart":
                    # One cell drawn over several rows is true for each of them.
                    text = rows[-1][len(row)] if rows and len(row) < len(rows[-1]) else ""
                else:
                    seen.append(text.replace("\n", " "))
                row += [text, *[""] * (self._count(_down(props, "gridSpan"), 1) - 1)]
            self.budget.row(row, len(rows))
            rows.append(row)
            lines.append("\t".join(x for x in seen if x))
        self.tables[spot] = rows
        return lines

    @staticmethod
    def _count(node: Any, usual: int) -> int:
        raw = _attr(node, "val") if node is not None else ""
        return min(int(raw), 60) if re.fullmatch(r"\d{1,4}", raw) else usual


def _docx(name: str, data: bytes, out: Read, budget: Budget) -> None:
    parts = _safe_pack(data, budget)
    word = _Word(budget)
    names = ["word/document.xml", *sorted(p for p in parts if _DOCX_BESIDE.fullmatch(p))]
    text: list[str] = []
    for part in names:
        text += word.blocks(ElementTree.fromstring(parts[part]))  # noqa: S314 - DOCTYPE refused
    out.text = "\n".join(text)
    k = 0
    for rows in word.tables:
        if len(rows) > 1 and max(map(len, rows)) > 1:
            k += 1
            out.sheets.append(Sheet(stem(name) if k == 1 else f"{stem(name)}_{k}", [list(r) for r in rows]))
    _invoices(out, name)


def _zip(_name: str, data: bytes, out: Read, budget: Budget) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as pack:
        for info in pack.infolist():
            path = info.filename.replace("\\", "/")
            if info.is_dir():
                continue
            base = path.rsplit("/", 1)[-1]
            if path.startswith("__MACOSX/") or base in {".DS_Store", "Thumbs.db", "desktop.ini"}:
                out.problems.append(f"{base[:80]}: a system file, not read.")
                continue
            if path.startswith("/") or ".." in path.split("/") or re.match(r"[A-Za-z]:", path):
                out.problems.append(f"{base[:80]}: its name points outside the zip, so it was not read.")
                continue
            try:
                out.children.append((base, _member(pack, info, budget)))
            except (zipfile.BadZipFile, NotImplementedError, OSError, EOFError):
                out.problems.append(f"{base[:80]}: damaged inside the zip, not read.")
            except ReadError as exc:
                if budget.bytes < 0 or budget.parts < 0:
                    raise
                out.problems.append(f"{base[:80]}: {exc}")
    if not out.children and not out.problems:
        raise ReadError("This zip file is empty.")


# -- sqlite -------------------------------------------------------------------

_SQL_OK = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ}
_SQL_FUNCTIONS = {"typeof", "count", "coalesce", "length", "lower", "upper", "round", "abs", "trim", "substr", "ifnull"}


def _sql_guard(action: int, _a: str | None, b: str | None, _db: str | None, _t: str | None) -> int:
    if action in _SQL_OK or (action == sqlite3.SQLITE_FUNCTION and (b or "").lower() in _SQL_FUNCTIONS):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def open_sqlite(path: str, seconds: float = SQLITE_SECONDS) -> sqlite3.Connection:
    """Read-only, no extensions, no functions a stranger's schema could call, and a time limit."""
    conn = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
    if hasattr(conn, "enable_load_extension"):
        conn.enable_load_extension(False)
    conn.execute("PRAGMA trusted_schema=OFF")
    conn.execute("PRAGMA query_only=ON")
    conn.execute("PRAGMA cell_size_check=ON")
    conn.execute("PRAGMA mmap_size=0")
    conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 5_000_000)
    conn.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
    conn.text_factory = lambda raw: raw.decode("utf-8", "replace")
    conn.set_authorizer(_sql_guard)
    end = clock.monotonic() + seconds
    conn.set_progress_handler(lambda: int(clock.monotonic() > end), 1000)
    return conn


def _sqlite(_name: str, data: bytes, out: Read, budget: Budget) -> None:
    if data[18:20] == b"\x02\x02":
        out.problems.append(
            "This database was copied while it was in use, so its newest rows may be missing. "
            "Close the program that uses it, copy it again, and add the new copy."
        )
    with tempfile.TemporaryDirectory(prefix="crew-gather-") as folder:
        path = os.path.join(folder, "upload.db")  # our name, never the uploaded one
        with open(path, "wb") as dst:
            dst.write(data)
        conn = open_sqlite(path)
        try:
            listed = conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY rowid").fetchall()
            special = tuple(f"{t}_" for k, t, sql in listed if k == "table" and re.match(r"\s*CREATE\s+VIRTUAL", str(sql or ""), re.I))
            for kind, table, sql in listed:
                if kind == "view":
                    out.problems.append(f"{table}: a saved query, not a table. It was not read.")
                if kind != "table" or str(table).lower().startswith("sqlite_"):
                    continue
                if special and str(table).startswith(special):
                    continue  # the inner parts of a special table, which is named in its own line
                if not re.match(r"\s*CREATE\s+TABLE\b", str(sql or ""), re.I):
                    out.problems.append(f"{table}: a special kind of table. It was not read.")
                    continue
                try:
                    out.sheets.append(_sql_table(conn, str(table), out, budget))
                except sqlite3.Error as exc:
                    slow = "interrupted" in str(exc)
                    out.problems.append(f"{table}: {'took too long to read' if slow else 'could not be read'}, so it was left out.")
        finally:
            conn.close()
    if not out.sheets and not out.problems:
        raise ReadError("This database has no tables in it.")


def _sql_table(conn: sqlite3.Connection, table: str, out: Read, budget: Budget) -> Sheet:
    quoted = table.replace('"', '""')
    cursor = conn.execute(f'SELECT * FROM "{quoted}"')  # noqa: S608 - quoted name, SELECT only by the guard
    rows: list[list[Any]] = [[d[0] for d in cursor.description]]
    blobs = 0
    for n, row in enumerate(cursor):
        budget.row(row, n)
        blobs += sum(isinstance(c, bytes) for c in row)
        rows.append([None if isinstance(c, bytes) else c for c in row])
    if blobs:
        out.problems.append(f"{table}: {blobs} cells hold a picture or other binary data and are left blank.")
    return Sheet(table, rows, has_header=True)


# -- html ---------------------------------------------------------------------


class _Page(HTMLParser):
    _BREAK = {"p", "br", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section", "article", "td", "th"}

    def __init__(self, budget: Budget) -> None:
        super().__init__(convert_charrefs=True)
        self.budget = budget
        self.text: list[str] = []
        self.tables: list[tuple[str, list[list[str]]]] = []
        self.stack: list[dict[str, Any]] = []
        self.mute = 0
        self.heading: list[str] | None = None
        self.last_heading = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "template", "noscript"}:
            self.mute += 1
        if tag in self._BREAK:
            self.text.append("\n")
        if tag in {"h1", "h2", "h3", "h4", "caption"}:
            self.heading = []
        if tag == "table" and len(self.stack) < 20:
            self.stack.append({"title": self.last_heading, "rows": [], "cell": None, "span": {}, "col": 0})
        if not self.stack:
            return
        top = self.stack[-1]
        if tag == "tr":
            self._end_cell()
            top["rows"].append([])
            top["col"] = 0
        elif tag in {"td", "th"}:
            self._end_cell()
            got = dict(attrs)
            top["cell"] = []
            top["size"] = (self._size(got.get("colspan")), self._size(got.get("rowspan")))

    @staticmethod
    def _size(raw: str | None) -> int:
        return min(max(int(raw), 1), 50) if raw and re.fullmatch(r"\d{1,9}", raw.strip()) else 1

    def _end_cell(self) -> None:
        top = self.stack[-1]
        if top["cell"] is None:
            return
        value = " ".join("".join(top["cell"]).split())
        top["cell"] = None
        if not top["rows"]:
            top["rows"].append([])
        row, r = top["rows"][-1], len(top["rows"]) - 1
        self._fill(row, r, top["span"])
        across, down = top["size"]
        self.budget.row([value] * down + [""] * (across - 1) * down, r)
        for k in range(across):
            for below in range(1, down):
                top["span"][(r + below, len(row))] = value
            row.append(value if k == 0 else "")

    @staticmethod
    def _fill(row: list[str], r: int, span: dict[tuple[int, int], str]) -> None:
        while (r, len(row)) in span:
            row.append(span.pop((r, len(row))))

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "template", "noscript"}:
            self.mute = max(0, self.mute - 1)
        if tag in {"h1", "h2", "h3", "h4", "caption"} and self.heading is not None:
            self.last_heading = " ".join("".join(self.heading).split())[:60]
            if tag == "caption" and self.stack:
                self.stack[-1]["title"] = self.last_heading
            self.heading = None
        if not self.stack:
            return
        if tag in {"td", "th", "tr", "table"}:
            self._end_cell()
            top = self.stack[-1]
            if tag == "tr" and top["rows"]:
                self._fill(top["rows"][-1], len(top["rows"]) - 1, top["span"])
        if tag == "table":
            done = self.stack.pop()
            self.tables.append((done["title"], [r for r in done["rows"] if r]))

    def handle_data(self, data: str) -> None:
        if self.mute:
            return
        self.text.append(data)
        if self.heading is not None:
            self.heading.append(data)
        if self.stack and self.stack[-1]["cell"] is not None:
            self.stack[-1]["cell"].append(data)


def _page_parts(text: str, budget: Budget) -> _Page:
    page = _Page(budget)
    page.feed(text)
    page.close()
    while page.stack:  # a table that is never closed still counts
        page.handle_endtag("table")
    return page


def _lines(text: str) -> str:
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def _html(name: str, data: bytes, out: Read, budget: Budget) -> None:
    page = _page_parts(decode(data, out.problems), budget)
    out.text = _lines("".join(page.text))
    for title, rows in page.tables:
        if len(rows) > 1 and max(map(len, rows)) > 1:
            out.sheets.append(Sheet(title or stem(name), [list(r) for r in rows]))
    if not out.sheets and not out.text:
        raise ReadError("This page has no text or tables in it. It may be built by a script in the browser.")


# -- email --------------------------------------------------------------------

EMAIL_COLUMNS = ["sent_on", "sent_by", "sent_to", "subject", "attachments"]


def _one_email(raw: bytes, out: Read, budget: Budget) -> tuple[list[Any], str]:
    msg = message_from_bytes(raw, policy=policy.default)
    assert isinstance(msg, EmailMessage)

    def head(name: str) -> str:
        try:
            return " ".join(str(msg.get(name) or "").split())[:500]
        except Exception:  # noqa: BLE001 - a broken header is blank, not a lost email
            return ""

    try:
        sent: Any = parsedate_to_datetime(head("date")).replace(tzinfo=None)
    except (ValueError, TypeError, IndexError):
        sent = ""
    names: list[str] = []
    for part in msg.walk():
        attached = part.get_content_disposition() == "attachment" or part.get_filename()
        if part.is_multipart() or not attached:
            continue
        name = str(part.get_filename() or "attachment").replace("\\", "/").rsplit("/", 1)[-1][:200]
        body = part.get_payload(decode=True)
        names.append(name)
        if isinstance(body, bytes):
            budget.spend(len(body))
            out.children.append((name, body))
    text = ""
    body_part = msg.get_body(preferencelist=("plain", "html"))
    if body_part is not None and not body_part.get_filename():
        try:
            text = str(body_part.get_content())
        except (LookupError, ValueError, AttributeError):  # an unknown letter set
            raw_body = body_part.get_payload(decode=True)
            text = decode(raw_body, out.problems) if isinstance(raw_body, bytes) and raw_body.strip() else ""
        if body_part.get_content_subtype() == "html":
            text = "".join(_page_parts(text, budget).text)
    row = [sent, head("from"), head("to"), head("subject"), "; ".join(names)]
    return row, _lines(text)


def _eml(name: str, data: bytes, out: Read, budget: Budget) -> None:
    _emails([data], name, out, budget)


def _mbox(name: str, data: bytes, out: Read, budget: Budget) -> None:
    starts = [m.start() for m in re.finditer(rb"(?:\A|(?<=\n\n)|(?<=\n\r\n))From [^\r\n]*\r?\n", data)]
    if not starts:
        raise ReadError("This is not a mailbox file.")
    parts = [data[a:b].split(b"\n", 1)[1] for a, b in zip(starts, [*starts[1:], len(data)], strict=True)]
    _emails(parts, name, out, budget)


def _emails(messages: list[bytes], name: str, out: Read, budget: Budget) -> None:
    rows: list[list[Any]] = [list(EMAIL_COLUMNS)]
    texts: list[str] = []
    found: list[dict[str, str]] = []
    for n, raw in enumerate(messages):
        row, body = _one_email(raw, out, budget)
        budget.row([*row, body], n)
        rows.append(row)
        texts.append(f"From: {row[1]}\nTo: {row[2]}\nDate: {gather_clean.plain(row[0])}\nSubject: {row[3]}\n\n{body}")
        where = name if len(messages) == 1 else f"{name} message {n + 1}"
        found += find_invoices(f"{row[3]}\n{body}", where, sent_by=row[1], sent_to=row[2])
    if not any(rows[1][1:4]) and len(messages) == 1 and not rows[1][0]:
        raise ReadError("This file has no email in it.")
    out.sheets.append(Sheet("emails", rows, has_header=True, derived=True))
    out.text = "\n\n".join(texts)
    _add_invoices(out, found)


# -- invoices written in text ---------------------------------------------------

INVOICE_COLUMNS = [
    "invoice_no", "invoice_date", "due_date", "customer", "amount", "currency", "sent_by", "sent_to",
    "source", "source_line",
]
_INV_NO = re.compile(r"\b(?:tax\s+)?(?:invoice|inv|invois)\b\.?\s*(?:no\b|number\b|#)?\.?\s*[:#]?\s*((?=[A-Z0-9/-]*\d)[A-Z0-9][A-Z0-9/-]{2,24})\b(?![.,]\d)", re.I)
_AMOUNT = r"(?P<cur>RM|MYR|USD|US\$|SGD|S\$|EUR|GBP)\s*(?P<num>\d[\d.,]*\d|\d)"
_AMOUNT_RE = re.compile(rf"(?<![A-Za-z]){_AMOUNT}", re.I)
_TOTAL_LINE = re.compile(rf"^(?:grand total|total due|amount due|balance due|total payable|total|jumlah)\b[^\d\n]{{0,25}}?{_AMOUNT}\s*$", re.I)
_DATE = r"(\d{4}-\d{2}-\d{2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{1,2} [A-Za-z]{3,9},? \d{4})"
_DATED = re.compile(rf"\b(?:invoice date|dated|date|tarikh)\b\s*[:\-]?\s*{_DATE}", re.I)
_DUE = re.compile(rf"\b(?:due date|payment due|due on|due by|due|before)\b\s*[:\-]?\s*{_DATE}", re.I)
_BILL_TO = re.compile(r"^(?:bill(?:ed)? to|customer|sold to|kepada)\s*[:\-]\s*(.{2,100})$", re.I)


def find_invoices(text: str, source: str, *, sent_by: str = "", sent_to: str = "") -> list[dict[str, str]]:
    """Invoices named by one of the patterns above, each with the line it was read from.

    An amount is taken only from the line that names the invoice, or from a
    line that starts with "Total" or "Amount due" when the text is about one
    invoice. Two different amounts mean the amount is left blank.
    """
    lines = [line.strip() for line in text.splitlines() if not line.lstrip().startswith(">")]
    named: dict[str, list[int]] = {}
    for n, line in enumerate(lines):
        for m in _INV_NO.finditer(line):
            if gather_clean.day(m[1]) is None:
                named.setdefault(m[1].upper().rstrip("-/"), []).append(n)
    out = []
    for number, at in named.items():
        alone = len(named) == 1
        own = [lines[n] for n in at if len(set(_INV_NO.findall(lines[n]))) == 1]
        spots = [(line, m) for line in own for m in _AMOUNT_RE.finditer(line)]
        if alone:
            totals = [(line, m) for line in lines if (m := _TOTAL_LINE.match(line))]
            spots = totals or spots
        amounts = {(m["cur"].upper(), m["num"]) for _, m in spots}
        read = gather_clean.money(next(iter(amounts))[1]) if len(amounts) == 1 else None
        look = lines if alone else own
        line = spots[0][0] if read else lines[at[0]]
        out.append(
            {
                "invoice_no": number,
                "invoice_date": _first(_DATED, [_DUE.sub("", x) for x in look]),
                "due_date": _first(_DUE, look),
                "customer": _first(_BILL_TO, look),
                "amount": gather_clean.plain(read.value(False)) if read else "",
                "currency": gather_clean.CURRENCY.get(next(iter(amounts))[0], next(iter(amounts))[0]) if read else "",
                "sent_by": sent_by,
                "sent_to": sent_to,
                "source": source,
                "source_line": line[:300],
            }
        )
    return out


def _first(pattern: re.Pattern[str], lines: list[str]) -> str:
    """The one value the pattern finds, or blank when lines disagree."""
    found = {m[1].strip() for line in lines if (m := pattern.search(line))}
    return found.pop() if len(found) == 1 else ""


def _invoices(out: Read, name: str) -> None:
    _add_invoices(out, find_invoices(out.text, name))


def _add_invoices(out: Read, found: list[dict[str, str]]) -> None:
    if not found:
        return
    rows: list[list[Any]] = [list(INVOICE_COLUMNS), *([f[c] for c in INVOICE_COLUMNS] for f in found)]
    out.sheets.append(Sheet("invoices_found", rows, has_header=True, derived=True))
    for f in found:
        if not f["amount"]:
            out.problems.append(f"Invoice {f['invoice_no']} is named in {f['source']}, but no single amount could be read for it.")

