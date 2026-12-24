"""The everyday tools for files. Bytes in, bytes out: nothing here keeps a file, and the one that came in is never changed.

What opens a PDF or a picture happens in ``file_work``, a child process with a time limit. What was read comes from
``file_read``. Here are the checks before and after, the copies as text and as Excel, and the covered copy.

A covered PDF is made of pictures of its pages with black boxes painted in, so no words can lie under a box. When it is done the
pictures are read again, and a copy in which something chosen can still be read is not given out.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
import sys
import threading
import unicodedata
import zipfile
from collections import Counter, OrderedDict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path, PurePosixPath
from typing import Any

from CortexOS.crew import day, file_private, file_read, file_scan, gather_clean, gather_read

TIME_S = 120
LONG_S = 280  # a covered copy of many pages
MAX_IN = 90 * 1024 * 1024
MAX_PARTS = 40  # files in one job
FEW = 20  # more results than this come in one zip
MAX_RANGES = 600
MOST_LOOKS = 300_000_000  # cells times things to cover
MD_ROWS = 2000
CHECKED = file_scan.MAX_PAGES

_busy = threading.Semaphore(2)


class ToolError(ValueError):
    """One plain sentence for the person."""


@dataclass
class Made:
    name: str
    data: bytes
    note: str = ""


def _work(do: str, files: Sequence[bytes], time_s: float = TIME_S, **options: Any) -> tuple[dict[str, Any], list[bytes]]:
    if not files or any(not f for f in files):
        raise ToolError("This file is empty.")
    if sum(map(len, files)) > MAX_IN:
        raise ToolError(f"These files are too big together. The limit is {MAX_IN // 1048576} MB.")
    head = json.dumps({"do": do, "with": options, "sizes": [len(f) for f in files]}).encode() + b"\n"
    child = str(Path(__file__).with_name("file_work.py"))
    with _busy:
        try:
            done = subprocess.run(  # noqa: S603 - this file, with this Python, no shell
                [sys.executable, "-I", child], input=b"".join([head, *files]), capture_output=True, timeout=time_s, check=False
            )
        except subprocess.TimeoutExpired:
            raise ToolError("This file took too long, so nothing was made from it.") from None
    line, _, rest = done.stdout.partition(b"\n")
    try:
        got = json.loads(line)
    except ValueError:
        raise ToolError("This file is damaged or too heavy, so nothing was made from it.") from None
    if got.get("error"):
        raise ToolError(got["error"])
    made, at = [], 0
    for size in got["sizes"]:
        made.append(rest[at : at + size])
        at += size
    return got.get("answer") or {}, made


# -- small checks --------------------------------------------------------------------


def is_pdf(data: bytes) -> bool:
    return data[:1024].lstrip().startswith(b"%PDF-")


def kind_of(name: str, data: bytes) -> str:
    """pdf, picture, sheet, words, slides, mail, page, data, zip, film, sound or other: which tools fit."""
    suffix = PurePosixPath(name.lower()).suffix.lstrip(".")
    if is_pdf(data):
        return "pdf"
    if file_read.picture_kind(data) or data[4:12] in {b"ftypheic", b"ftypheix", b"ftypmif1", b"ftyphevc"}:
        return "picture"
    return kind_by_name(name) if not data[:4] == b"PK\x03\x04" or suffix in _BY_NAME else "zip"


_BY_NAME = {
    s: kind
    for kind, suffixes in {
        "pdf": "pdf", "picture": "jpg jpeg png webp gif bmp tif tiff heic heif", "sheet": "xlsx xlsm xls csv tsv", "words": "docx doc txt md log rtf", "slides": "pptx pptm ppsx ppt",
        "mail": "eml mbox msg", "page": "html htm", "data": "json jsonl db sqlite sqlite3", "zip": "zip", "film": "mp4 mov webm mkv avi m4v", "sound": "mp3 m4a wav ogg aac flac amr",
    }.items()
    for s in suffixes.split()
}  # fmt: skip


def kind_by_name(name: str) -> str:
    return _BY_NAME.get(PurePosixPath(name.lower()).suffix.lstrip("."), "other")


def _need(data: bytes, what: str) -> None:
    if not data:
        raise ToolError("This file is empty.")
    if what == "pdf" and not is_pdf(data):
        kind = file_read.picture_kind(data)
        raise ToolError(f"This is a {kind.upper()} picture and not a PDF. Make a PDF of it first." if kind else "This tool is for PDF files.")
    if what == "picture" and not file_read.picture_kind(data):
        raise ToolError(HEIC if data[4:8] == b"ftyp" else "This tool is for pictures.")


HEIC = "This is an iPhone HEIC picture, which cannot be opened here. On the iPhone choose Settings, Camera, Formats, Most Compatible, or send it as JPG."


def stem(name: str) -> str:
    return PurePosixPath(name).stem.strip() or "file"


def _choice(options: dict[str, Any], key: str, allowed: Iterable[Any], usual: Any) -> Any:
    got = options.get(key, usual)
    if got not in tuple(allowed):
        raise ToolError(f"Choose one of the choices for {key!r}.")
    return got


def ranges(text: Any, pages: int) -> list[tuple[int, int]]:
    """``1-3, 5, 8-`` as pairs. A page that is not there is said, not left out."""
    out = []
    for part in re.split(r"[,;\s\uff0c\u3001]+", re.sub(r"\s*[-\u2013\u2014]\s*", "-", str(text or "").strip())):
        if not part:
            continue
        m = re.fullmatch(r"(\d{1,5})?(-)?(\d{1,5})?", part)
        if m is None or not (m[1] or m[3]):
            raise ToolError(f"Write the pages like 1-3, 5, 8-. This part is not clear: {part[:20]}")
        a = int(m[1] or 1)
        b = int(m[3]) if m[3] else pages if m[2] else a
        if not 1 <= a <= b:
            raise ToolError(f"Write the pages like 1-3, 5, 8-. This part is not clear: {part[:20]}")
        if b > pages:
            raise ToolError(f"There is no page {b}. The last one is {pages}.")
        out.append((a, b))
    if not out:
        raise ToolError("Write which pages, like 1-3, 5, 8-.")
    if len(out) > MAX_RANGES:
        raise ToolError("That is too many parts at once.")
    return out


def pages_of(text: Any, pages: int) -> list[int]:
    return [n for a, b in ranges(text, pages) for n in range(a, b + 1)][:MAX_RANGES]


def _packed(made: list[Made], name: str) -> list[Made]:
    if len(made) <= FEW:
        return made
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as pack:
        for one in made:
            pack.writestr(one.name, one.data)
    return [Made(f"{name}.zip", out.getvalue(), f"{len(made)} files in one zip.")]


# -- PDFs --------------------------------------------------------------------------------


def about(data: bytes) -> dict[str, Any]:
    if not is_pdf(data):
        _need(data, "picture")
    return _work("about", [data])[0]


def render(data: bytes, pages: Sequence[int], side: int) -> list[bytes]:
    return _work("render", [data], pages=list(pages), side=side)[1]


def arrange(files: Sequence[bytes], plan: Sequence[Sequence[int]]) -> bytes:
    """``plan``: (which file, its page, turned by) for each page of the new PDF. Joins, takes out, reorders and turns; pictures may be among the files."""
    if not plan:
        raise ToolError("Keep at least one page.")
    if len(plan) > 2 * MAX_RANGES:
        raise ToolError(f"That is too many pages at once. The limit is {2 * MAX_RANGES}.")
    if len(files) > MAX_PARTS:
        raise ToolError(f"That is too many files at once. The limit is {MAX_PARTS}.")
    clean = []
    for which, page, turn in plan:
        if not (0 <= int(which) < len(files)) or int(turn) % 90:
            raise ToolError("That page is not in these files.")
        clean.append([int(which), int(page), int(turn) % 360])
    for f in files:
        if not is_pdf(f):
            if not file_read.picture_kind(f):
                raise ToolError(HEIC if f[4:8] == b"ftyp" else "Only PDF files and pictures can be joined. Make a PDF of the others first, in the program they come from.")
    return _work("arrange", files, plan=clean)[1][0]


def join(files: Sequence[bytes]) -> bytes:
    plan = [(i, n, 0) for i, f in enumerate(files) for n in range(1, (about(f)["pages"] if is_pdf(f) else 1) + 1)]
    return arrange(files, plan)


def split(name: str, data: bytes, options: dict[str, Any]) -> list[Made]:
    _need(data, "pdf")
    total = about(data)["pages"]
    if total < 2:
        raise ToolError("This PDF has only one page.")
    parts = [(n, n) for n in range(1, total + 1)] if options.get("every") else ranges(options.get("pages"), total)
    made = _work("split", [data], ranges=parts)[1]
    out = [Made(f"{stem(name)}, page {a}.pdf" if a == b else f"{stem(name)}, pages {a}-{b}.pdf", d) for (a, b), d in zip(parts, made, strict=True)]
    return _packed(out, f"{stem(name)}, {len(out)} parts")


def numbers(name: str, data: bytes, options: dict[str, Any]) -> Made:
    _need(data, "pdf")
    try:
        first = int(options.get("first") or 1)
    except (TypeError, ValueError):
        raise ToolError("The first number must be a number.") from None
    if not 0 <= first <= 99999:
        raise ToolError("The first number must be between 0 and 99999.")
    with_ = {"first": first, "of": bool(options.get("of")), "skip": bool(options.get("skip")), "side": _choice(options, "side", ("left", "middle", "right"), "middle"), "place": _choice(options, "place", ("foot", "top"), "foot")}
    return Made(f"{stem(name)} numbered.pdf", _work("numbers", [data], **with_)[1][0])


def stamp(name: str, data: bytes, options: dict[str, Any]) -> Made:
    _need(data, "pdf")
    text = " ".join(str(options.get("text") or "").split())
    if not text or len(text) > 40:
        raise ToolError("Write the words of the stamp, 40 letters at most.")
    with_ = {
        "text": text, "colour": _choice(options, "colour", ("red", "green", "blue", "gray"), "red"), "pages": _choice(options, "pages", ("all", "first"), "all"),
        "place": _choice(options, "place", ("middle", "top right", "top left", "foot"), "top right"),
    }  # fmt: skip
    return Made(f"{stem(name)} {_file_words(text)}.pdf", _work("stamp", [data], **with_)[1][0])


def _file_words(text: str) -> str:
    return re.sub(r"[^\w .-]+", " ", text).strip()[:30] or "stamped"


def smaller(name: str, data: bytes, options: dict[str, Any]) -> Made:
    """A PDF or a picture that takes less room."""
    if not is_pdf(data):
        return picture(name, data, {**options, "do": "smaller"})
    size = _choice(options, "size", ("mail", "print"), "mail")
    made = _work("smaller", [data], **({"side": 1500, "quality": 62} if size == "mail" else {"side": 2400, "quality": 78}))[1][0]
    return Made(f"{stem(name)} smaller.pdf", made, f"{_size(len(data))} before, {_size(len(made))} now.")


def _size(n: int) -> str:
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(1, round(n / 1024))} KB"


def pictures(name: str, data: bytes, options: dict[str, Any]) -> list[Made]:
    _need(data, "pdf")
    total, to = about(data)["pages"], _choice(options, "to", ("jpg", "png"), "jpg")
    pages = pages_of(options["pages"], total) if options.get("pages") else list(range(1, total + 1))
    if len(pages) > 200:
        raise ToolError("That is too many pages at once. The limit is 200.")
    made = _work("pictures", [data], LONG_S, pages=pages, to=to, dpi=_choice(options, "dpi", (110, 200, 300), 200))[1]
    return _packed([Made(f"{stem(name)}, page {n}.{to}", d) for n, d in zip(pages, made, strict=True)], f"{stem(name)}, {len(made)} pictures")


def unlock(name: str, data: bytes, options: dict[str, Any]) -> Made:
    """A copy that opens without the password. The password is used once and is written nowhere."""
    _need(data, "pdf")
    password = options.get("password")
    if not isinstance(password, str) or not password or len(password) > 200:
        raise ToolError("Type the password of this PDF.")
    return Made(f"{stem(name)} unlocked.pdf", _work("unlock", [data], password=password)[1][0], "This copy opens without a password.")


def searchable(name: str, data: bytes) -> Made:
    """The same pages with the words that were read laid over them unseen, so they can be found and copied."""
    if is_pdf(data):
        got = _work("letters", [data])[0]["pages"]
        blank = [n for n, p in enumerate(got, 1) if not p["text"].strip()]
        if not blank:
            raise ToolError("Every page of this PDF has words in it already.")
    else:
        _need(data, "picture")
        blank = [1]
    pages = _scan(data, blank)
    words = {str(p["n"]): [[w["x0"] / p["width"], w["y0"] / p["height"], w["x1"] / p["width"], w["y1"] / p["height"], w["text"]] for w in p["words"]] for p in pages}
    if not any(words.values()):
        raise ToolError("No words were found on these pages.")
    note = "The words were read from pictures of the pages, so a letter can be wrong."
    if len(blank) > CHECKED:
        note += f" {len(blank)} pages are pictures. The first {CHECKED} of them were read."
    return Made(f"{stem(name)} searchable.pdf", _work("search", [data], words=words)[1][0], note)


_scans: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
_scans_lock = threading.Lock()


def _scan(data: bytes, pages: Sequence[int]) -> list[dict[str, Any]]:
    """Pages read as pictures. The last few answers are kept: covering asks for the same pages twice."""
    if not pages:
        return []
    key = hashlib.sha256(data).hexdigest() + str(sorted(pages))
    with _scans_lock:
        if key in _scans:
            _scans.move_to_end(key)
            return _scans[key]
    try:
        got = file_scan.pdf(data, pages) if is_pdf(data) else file_scan.image(data)
    except file_scan.ScanProblem as exc:
        raise ToolError(str(exc)) from None
    with _scans_lock:
        _scans[key] = got["pages"]
        while len(_scans) > 6:
            _scans.popitem(last=False)
    return list(got["pages"])


# -- pictures --------------------------------------------------------------------------------


def picture(name: str, data: bytes, options: dict[str, Any]) -> Made:
    """``do``: smaller, turn or convert."""
    _need(data, "picture")
    was = file_read.picture_kind(data)
    do = _choice(options, "do", ("smaller", "turn", "convert"), "smaller")
    keep = was if was in {"jpg", "png", "webp"} else "jpg"
    if do == "convert":
        to = _choice(options, "to", ("jpg", "png", "webp"), "jpg")
        if to == was:
            raise ToolError(f"This picture is a {to.upper()} already.")
        made = _work("picture", [data], to=to, turn=0, side=0, quality=92)[1][0]
        return Made(f"{stem(name)}.{to}", made, "Only the first picture of it was taken." if about(data).get("frames", 1) > 1 else "")
    if do == "turn":
        turn = _choice(options, "turn", (90, 180, 270), 90)
        return Made(f"{stem(name)} turned.{keep}", _work("picture", [data], to=keep, turn=turn, side=0, quality=95)[1][0])
    side = _choice(options, "side", (800, 1600, 2400), 1600)
    made = _work("picture", [data], to=keep, turn=0, side=side, quality=80)[1][0]
    if len(made) > 0.93 * len(data):
        raise ToolError("This picture is as small as it gets in this size." + (" Change it to JPG to make it smaller still." if keep == "png" else " Choose a smaller size."))
    return Made(f"{stem(name)} smaller.{keep}", made, f"{_size(len(data))} before, {_size(len(made))} now.")


def bare(name: str, data: bytes) -> Made:
    """The same picture without where, when and with what it was taken."""
    _need(data, "picture")
    made = _work("bare", [data])[1][0]
    return Made(f"{stem(name)} without location.{file_read.picture_kind(made)}", made, "Where, when and with which phone it was taken is not in this copy.")


# -- the words and the tables ---------------------------------------------------------------------


def tables_in(read: file_read.FileText) -> list[gather_clean.Table]:
    """The tables a person means. What was only put together out of the words of one letter or one invoice is no table to them."""
    return [t for t in read.tables if t.columns and t.rows and not (t.derived and len(t.rows) < 2)]


def notes_of(table: gather_clean.Table) -> list[str]:
    """What to know about one table, without its inner name in front: it stands under that table."""
    return [p[:1].upper() + p[1:] for p in (re.sub(rf"^{re.escape(table.name)}[,:] ", "", p) for p in table.problems)]


def problems_of(read: file_read.FileText) -> list[str]:
    """What to know about the reading. A line about a table that is not shown would only puzzle."""
    gone = {t.name for t in read.tables} - {t.name for t in tables_in(read)}
    return [p for p in read.problems if not ("invoices_found" in gone and re.match(r"Invoice .{1,60} is named in ", p))]


def sheet_of(table: gather_clean.Table) -> tuple[list[str], list[str], list[list[str]], list[str]]:
    """(headings, kinds, rows, pages). The page a row stood on is told once, and is a column only when there are several."""
    if gather_read.PDF_PAGE not in table.columns:
        return table.labels, table.types, table.rows, []
    at = table.columns.index(gather_read.PDF_PAGE)
    pages = sorted({r[at] for r in table.rows if r[at]}, key=lambda p: (len(p), p))
    if len(pages) > 1:
        return [*table.labels[:at], "Page", *table.labels[at + 1 :]], table.types, table.rows, pages
    cut = lambda row: [*row[:at], *row[at + 1 :]]  # noqa: E731
    return cut(table.labels), cut(table.types), [cut(r) for r in table.rows], pages


def _today() -> str:
    return day.today().isoformat()


def text_copy(read: file_read.FileText, cover: file_private.Cover | None = None) -> bytes:
    """Everything that was read, as Markdown: each page under its number, then the tables, and first of all what was not read."""
    out = [f"# {read.name}", "", f"Copy made on {_today()} from the file {read.name}."]
    if told := problems_of(read):
        out += ["", "To know:", *(f"- {p}" for p in told)]
    for page in read.pages:
        if not page.text.strip():
            out += ["", f"## {(page.label or 'Page').capitalize()}", "", "(No words were read on this page.)"]
            continue
        if page.label:
            out += ["", f"## {page.label.capitalize()}"]
        if page.unsure:
            out += ["", "Read from a picture. Check these pieces: " + "; ".join(page.unsure[:40])]
        out += ["", page.text.strip()]
    for table in tables_in(read):
        heads, _types, rows, pages = sheet_of(table)
        out += ["", f"## Table {table.name}" + (f", page {', '.join(pages[:12])}" if pages else ""), ""]
        out += [_md_row(heads), "|" + " --- |" * len(heads), *(_md_row(r) for r in rows[:MD_ROWS])]
        if len(rows) > MD_ROWS:
            out += ["", f"These are the first {MD_ROWS:,} of {len(rows):,} rows. All of them are in the Excel copy."]
        if table.problems:
            out += ["", *(f"- {p}" for p in notes_of(table))]
    if read.children:
        out += ["", "Files inside: " + ", ".join(n for n, _ in read.children[:100])]
    text = "\n".join(out) + "\n"
    return (cover.text(text) if cover else text).encode()


def _md_row(cells: Sequence[str]) -> str:
    return "| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in cells) + " |"


def _squeezed(text: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff.]", "", unicodedata.normalize("NFKC", text).lower())


def unsure_in(read: file_read.FileText) -> set[str]:
    return {_squeezed(u) for p in read.pages for u in p.unsure} - {""}


_NUMBER = re.compile(r"-?(?:0|[1-9]\d{0,14})(?:\.\d{1,10})?")
_DAY = re.compile(r"\d{4}-\d\d-\d\d")
_NOT_IN_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_QUIET = re.compile(r"[^\W\d_][^\x00-\x1f]*|\d[\w .,/()-]*")  # starts with a letter or a digit, so Excel sees nothing but words


class _Book:
    """A new workbook in which words are words: nothing in a file can become a formula here."""

    def __init__(self, cover: file_private.Cover | None) -> None:
        from openpyxl import Workbook
        from openpyxl.cell import WriteOnlyCell
        from openpyxl.styles import Font, PatternFill

        self.new, self.bold, self.yellow = WriteOnlyCell, Font(bold=True), PatternFill("solid", start_color="FFFBE3A8")
        self.book, self.cover, self.names = Workbook(write_only=True), cover, set[str]()

    def sheet(self, name: str) -> tuple[Any, str]:
        base = re.sub(r"[\\/*?:\[\]']", " ", self.cover.text(name) if self.cover else name).strip()[:31] or "Table"
        title, k = base, 2
        while title.casefold() in self.names:
            title, k = f"{base[:28]} {k}", k + 1
        self.names.add(title.casefold())
        return self.book.create_sheet(title), title

    def cell(self, sheet: Any, value: Any, *, kind: str = "text", bold: bool = False, places: int = 0, check: bool = False) -> Any:
        if value in (None, ""):
            return None
        if kind == "text" and not (bold or check or self.cover) and isinstance(value, str) and _QUIET.fullmatch(value) and len(value) < 30000:
            return value  # most cells of a long table: no dress, so it is quick
        form = "General"
        text = value if isinstance(value, str) else str(value)
        if self.cover and (covered := self.cover.text(text)) != text:
            value, kind = covered, "text"
        elif isinstance(value, datetime) or (isinstance(value, date) and not isinstance(value, datetime)):
            form = "yyyy-mm-dd" if not isinstance(value, datetime) or value.time() == time() else "yyyy-mm-dd hh:mm"
        elif isinstance(value, str) and kind == "number" and _NUMBER.fullmatch(value) and len(re.sub(r"\D", "", value)) <= 15:
            value = float(value) if "." in value else int(value)
            if not (places or bold or check):
                return value
            form = "#,##0." + "0" * places if places else "General"
        elif isinstance(value, str) and kind == "date" and _DAY.fullmatch(value):
            try:
                value, form = datetime.fromisoformat(value), "yyyy-mm-dd"
            except ValueError:
                pass
        if isinstance(value, str):
            value = value[1:] if re.match(r"'[=+@-]", value) else value  # the mark that keeps a CSV harmless; here the cell itself is words
            value = _NOT_IN_XML.sub("", value)[:32767]
        elif not isinstance(value, int | float | datetime | date | time | bool):
            value = str(value)
        cell = self.new(sheet, value=value)
        if isinstance(value, str):
            cell.data_type = "s"  # openpyxl would read a leading "=" as a formula
            cell.quotePrefix = value[:1] in "=+-@\t"
        cell.number_format = form
        if bold:
            cell.font = self.bold
        if check:
            cell.fill = self.yellow
        return cell

    def done(self) -> bytes:
        out = io.BytesIO()
        self.book.save(out)
        return out.getvalue()


def _widths(sheet: Any, heads: Sequence[str], rows: Sequence[Sequence[Any]]) -> None:
    from openpyxl.utils import get_column_letter

    def wide(v: Any) -> int:
        return sum(2 if ord(c) >= 0x2E80 else 1 for c in str("" if v is None else v)[:80])

    for i, head in enumerate(heads, 1):
        sheet.column_dimensions[get_column_letter(i)].width = min(60, max(9, 2 + max([wide(head), *(wide(r[i - 1]) for r in rows[:200] if i <= len(r))])))


def tables_book(read: file_read.FileText, cover: file_private.Cover | None = None) -> bytes:
    """A sheet for each table, and first the sheet "From": which file and page, what was done to it, and what was left out and why."""
    tables = tables_in(read)
    if not tables:
        raise ToolError("No table was found in this file. The text copy holds all the words that were read.")
    book, check = _Book(cover), unsure_in(read)
    front, _ = book.sheet("From")
    front.column_dimensions["A"].width, front.column_dimensions["B"].width, front.column_dimensions["C"].width = 26, 16, 90
    lines: list[tuple[Any, ...]] = [("File", "", read.name), ("Read on", "", _today()), *(("To know", "", p) for p in problems_of(read)), ()]
    for table in tables:
        heads, types, rows, pages = sheet_of(table)
        sheet, title = book.sheet(re.sub(r"_+", " ", table.name))
        lines.append((title, "Rows", len(rows)))
        if pages:
            lines.append(("", "From page", ", ".join(pages[:60])))
        lines += [("", "Done to it", r) for r in table.rules] + [("", "To know", p) for p in notes_of(table)]
        lines += [("", "Left out", f"row {s['row']}, {s['reason']}" + (f": {s['text']}" if s.get("text") else "")) for s in table.skipped[:200]]
        if len(table.skipped) > 200:
            lines.append(("", "Left out", f"and {len(table.skipped) - 200:,} more rows like these"))
        lines.append(())
        sheet.freeze_panes = "A2"
        _widths(sheet, heads, rows)
        places = [min(4, max((len(r[i].partition(".")[2]) for r in rows[:2000]), default=0)) if types[i] == "number" else 0 for i in range(len(heads))]
        sheet.append([book.cell(sheet, h or " ", bold=True) for h in heads])
        for row in rows:
            sheet.append([book.cell(sheet, v, kind=types[i], places=places[i], check=bool(check) and _squeezed(v) in check) for i, v in enumerate(row)])
    if check:
        lines.append(("Yellow cells", "", "The picture was not clear there. Check these against it."))
    for line in lines:
        front.append([book.cell(front, v, kind="number" if isinstance(v, int) else "text", bold=i == 0) for i, v in enumerate(line)])
    return book.done()


def _grid(name: str, data: bytes, cover: file_private.Cover) -> bytes:
    """An Excel or CSV file again, cell by cell with its values only: no notes, no hidden parts, no formulas."""
    try:
        got = gather_read.read(name, data)
    except gather_read.ReadError as exc:
        raise ToolError(str(exc)) from None
    book = _Book(cover)
    for one in got.sheets:
        sheet, _ = book.sheet(one.name)
        _widths(sheet, [""] * max(map(len, one.rows), default=0), one.rows)
        for row in one.rows:
            sheet.append([book.cell(sheet, v) for v in row])
    return book.done()


# -- the covered copy -----------------------------------------------------------------------------


@dataclass
class _Run:
    """Words in a row with the place of each letter, as shares of the page. ``whole`` is the box of the piece each letter was read in."""

    text: str
    places: list[list[float] | None]
    whole: list[list[float] | None] = field(default_factory=list)


def _runs_of(scan: dict[str, Any]) -> list[_Run]:
    """What was read from a picture, line by line. Where a letter stands inside its piece is worked out from how wide letters are."""
    out, w, h = [], float(scan["width"]), float(scan["height"])
    for line in file_scan._lines(scan["words"]):
        run = _Run("", [])
        for n, piece in enumerate(line):
            if n:
                tall = max(line[n - 1]["y1"] - line[n - 1]["y0"], 1.0)
                gap = "  " if piece["x0"] - line[n - 1]["x1"] > 0.9 * tall else " "
                run.text, run.places, run.whole = run.text + gap, [*run.places, *[None] * len(gap)], [*run.whole, *[None] * len(gap)]
            weights = [2.0 if ord(c) >= 0x2E80 else 1.0 for c in piece["text"]]
            step, at = (piece["x1"] - piece["x0"]) / max(sum(weights), 1), piece["x0"]
            y0, y1 = piece["y0"] / h, piece["y1"] / h
            box = [piece["x0"] / w, y0, piece["x1"] / w, y1]
            for c, weight in zip(piece["text"], weights, strict=True):
                run.text += c
                run.places.append([(at - 1.1 * step) / w, y0, (at + (weight + 1.1) * step) / w, y1])
                run.whole.append(box)
                at += weight * step
        out.append(run)
    return out


def _layers(data: bytes) -> tuple[list[list[_Run]], list[str]]:
    """(for each page its words with their places, what to tell). A page with a picture or a form on it is read as a picture as well."""
    told: list[str] = []
    if not is_pdf(data):
        return [_runs_of(p) for p in _scan(data, [1])], told
    pages = _work("letters", [data])[0]["pages"]
    layers = [[_Run(p["text"], p["places"])] if p["text"].strip() else [] for p in pages]
    look = [n for n, p in enumerate(pages, 1) if p["hides"] or not p["text"].strip()]
    if look:
        try:
            for got in _scan(data, look[:CHECKED]):
                layers[got["n"] - 1] += _runs_of(got)
            if len(look) > CHECKED:
                told.append(f"{len(look)} pages hold pictures. The words in the first {CHECKED} of them were read, not those in the others.")
        except ToolError as exc:
            if not any(layers):
                raise
            told.append(f"Pictures on the pages were not looked into. {exc}")
    return layers, told


def private_in(read: file_read.FileText, data: bytes, people: Iterable[str] = ()) -> tuple[list[dict[str, Any]], list[str]]:
    """What points to one person in this file, each thing once: ``{kind, text, says, places, where, tick}``, and what to tell."""
    tables = tables_in(read)
    everything = " ".join([read.text, read.name, *(c for t in tables for r in t.rows for c in r)]).casefold()
    everything += " ".join(everything.split())
    layers, told = _layers(data) if is_pdf(data) or file_read.picture_kind(data) else ([], [])
    everything += " ".join(run.text for runs in layers for run in runs).casefold()
    people = [p for p in people if p.split() and p.split()[0].casefold() in everything]
    found: OrderedDict[str, dict[str, Any]] = OrderedDict()

    def add(kind: str, text: str, where: str, times: int = 1) -> None:
        text = " ".join(text.split())
        one = found.setdefault(file_private.same(kind, text), {"kind": kind, "text": text, "says": file_private.SAYS[kind], "places": 0, "where": [], "tick": kind != "name"})
        one["places"] += times
        if where and where not in one["where"] and len(one["where"]) < 12:
            one["where"].append(where)

    if layers:
        for n, runs in enumerate(layers, 1):
            seen = [f for run in runs for f in file_private.find(run.text, people=people)]
            for f in seen:
                add(f.kind, f.text, f"page {n}" if len(layers) > 1 else "")
    else:
        for page in read.pages:
            for f in file_private.find(page.text, people=people):
                add(f.kind, f.text, page.label)
    for table in tables:
        heads, _types, rows, _pages = sheet_of(table)
        for i, head in enumerate(heads):
            for value, times in Counter(r[i] for r in rows if len(r[i]) > 1).items():
                for f in file_private.find(value, head, people):
                    if file_private.same(f.kind, " ".join(f.text.split())) not in found or not layers:
                        add(f.kind, f.text, table.name, times)
    for f in file_private.find(stem(read.name), people=people):
        add(f.kind, f.text, "the name of the file")
    order = list(file_private.SAYS)
    return sorted(found.values(), key=lambda o: order.index(o["kind"])), told


def _picks(raw: Any, also: Any) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for one in raw or []:
        kind, text = (one.get("kind"), one.get("text")) if isinstance(one, dict) else (None, None)
        if kind not in file_private.SAYS or not isinstance(text, str) or not 1 < len(text.strip()) <= 200:
            raise ToolError("Choose what to cover from the list.")
        out.append((str(kind), text))
    for text in re.split(r"[\n;]+", str(also or "")):
        if len(text.strip()) == 1:
            raise ToolError("One letter alone cannot be covered. Write the whole word.")
        if text.strip():
            out.append(("word", text.strip()[:200]))
    if not out:
        raise ToolError("Choose at least one thing to cover.")
    if len(out) > 20_000:
        raise ToolError("That is too much to cover at once.")
    return out


def covered(read: file_read.FileText, data: bytes, options: dict[str, Any]) -> Made:
    """``picks``: what to cover, from ``private_in``; ``also``: more words, one on a line; ``to``: same, text or tables."""
    cover = file_private.Cover(_picks(options.get("picks"), options.get("also")))
    kind = kind_of(read.name, data)
    if sum(len(t.rows) * len(t.columns) for t in tables_in(read)) * len(cover.rules) > MOST_LOOKS:
        raise ToolError("That is too much to cover at once in so long a file. Send a smaller part of it.")
    to = _choice(options, "to", ("same", "text", "tables"), "same")
    name = " ".join(cover.text(stem(read.name)).replace("[", "").replace("]", "").split()) + " covered"
    cover.count = 0
    if to == "text" or (to == "same" and kind not in {"pdf", "picture", "sheet"}):
        made = Made(f"{name}.md", text_copy(read, cover))
    elif to == "tables":
        made = Made(f"{name}.xlsx", tables_book(read, cover))
    elif kind == "sheet":
        made = Made(f"{name}.xlsx", _grid(read.name, data, cover))
    else:
        return _covered_pages(name, data, cover)
    if not cover.count:
        raise ToolError("None of what you chose stands in this file, so no copy was made.")
    made.note = f"{cover.count:,} {'place' if cover.count == 1 else 'places'} covered."
    if read.children:
        made.note += " The files inside it are not in this copy."
    return made


def _covered_pages(name: str, data: bytes, cover: file_private.Cover) -> Made:
    layers, told = _layers(data)
    boxes = [[b for run in runs for b in _boxes(run, cover)] for runs in layers]
    count = sum(map(len, boxes))
    if not count:
        raise ToolError("None of what you chose could be found on the pages, so no copy was made.")
    ending = "pdf" if is_pdf(data) else "png" if file_read.picture_kind(data) == "png" else "jpg"
    read_back = file_scan.ready()
    for turn in range(3):
        made = _work("black", [data], LONG_S, boxes=boxes, to=ending)[1][0]
        if not read_back:
            break
        left: dict[int, list[list[float]]] = {}
        try:
            for page in _scan(made, list(range(1, min(len(layers), CHECKED) + 1))):
                more = [b for run in _runs_of(page) for b in _boxes(run, cover, whole=True)]
                if more:
                    left[page["n"] - 1] = more
        except ToolError as exc:
            raise ToolError(f"The finished copy could not be read again to check it, so it was thrown away. {exc}") from None
        if not left:
            break
        if turn == 2:
            raise ToolError(f"On page {min(left) + 1} something you chose can still be read, so the copy was thrown away. Make a covered text copy instead.")
        for n, more in left.items():
            boxes[n] += more
    note = f"{count:,} {'place' if count == 1 else 'places'} covered. The pages are pictures now, so nothing lies under the black."
    if not read_back:
        note += " It was not read again to check it, because pictures cannot be read on this computer. Look through it before you send it."
    elif len(layers) > CHECKED:
        note += f" The first {CHECKED} pages were read again to check them. Look through the others before you send it."
    else:
        note += " It was read again, and nothing you chose was found."
    return Made(f"{name}.{ending}", made, " ".join([note, *told]))


def _boxes(run: _Run, cover: file_private.Cover, whole: bool = False) -> list[list[float]]:
    """A black box for each line that a covered piece takes up, a little larger than the letters."""
    out = []
    places = run.whole if whole else run.places
    for a, b, _says in cover.spans(run.text):
        now: list[float] | None = None
        for place in places[a:b]:
            if place is None:
                continue
            x0, y0, x1, y1 = place
            if now and y0 < now[3] and y1 > now[1]:
                now = [min(now[0], x0), min(now[1], y0), max(now[2], x1), max(now[3], y1)]
                continue
            if now:
                out.append(now)
            now = [x0, y0, x1, y1]
        if now:
            out.append(now)
    return [[max(0.0, x0 - 0.003), max(0.0, y0 - 0.22 * (y1 - y0)), min(1.0, x1 + 0.003), min(1.0, y1 + 0.22 * (y1 - y0))] for x0, y0, x1, y1 in out]


def take_out(read: file_read.FileText) -> list[Made]:
    """The files packed inside a zip or hanging on a mail."""
    if not read.children:
        raise ToolError("There are no files inside this one.")
    return [Made(n, d) for n, d in read.children[: gather_read.MAX_PARTS] if d]


def for_helper(name: str, data: bytes, most: int) -> tuple[dict[str, bytes], list[str]]:
    """({name: bytes} of copies that can be read as text, what to tell). A long text is parted at a page, because a helper opens files up to ``most`` bytes."""
    import csv

    base = stem(name)
    try:
        read = file_read.read(name, data)
    except gather_read.ReadError as exc:
        return {}, [str(exc)]
    out: dict[str, bytes] = {}
    parts: list[bytes] = [b""]
    for line in text_copy(file_read.FileText(read.name, read.kind, read.pages, [], read.problems, read.children)).splitlines(keepends=True):
        if parts[-1] and len(parts[-1]) + len(line) > most or (line.startswith(b"## ") and len(parts[-1]) > 0.8 * most):
            parts.append(b"")
        while len(line) > most:
            cut = len(line[:most].decode("utf-8", "ignore").encode())
            parts[-1], line = line[:cut], line[cut:]
            parts.append(b"")
        parts[-1] += line
    if read.text.strip() or not tables_in(read):
        for n, part in enumerate(parts, 1):
            out[f"{base}_text{'' if n == 1 else f' {n}'}.md"] = part
    for n, table in enumerate(tables_in(read), 1):
        heads, _types, rows, _pages = sheet_of(table)
        buf = io.StringIO()
        csv.writer(buf, lineterminator="\n").writerows([heads, *rows])
        out[f"{base}_table{'' if n == 1 else f' {n}'}.csv"] = buf.getvalue().encode()
    told = [p for p in problems_of(read) if p != "Read from a picture of the page."]
    if read.children:
        told.append(f"The files inside it were not read: {', '.join(n for n, _ in read.children[:8])}. Add them one by one.")
    return out, told
