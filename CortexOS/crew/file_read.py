"""Read any file a person gives, page by page: words, tables, and what could not be read.

One reader for Ask, Files and the helpers. The tables are the ones ``gather`` makes (same rules, same
list of what was left out), so a total is the same wherever it is asked. New here are three things:
the words keep their page, a page that is a picture is read by ``file_scan``, and PowerPoint and
pictures are read too. A file is known by what it holds, not by its name. Nothing in it is run.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from CortexOS.crew import (
    docs_find,
    file_scan,
    gather,
    gather_clean,
    gather_pdf,
    gather_pdf_tables,
    gather_read,
)

PICTURES = {b"\x89PNG\r\n\x1a\n": "png", b"\xff\xd8\xff": "jpg", b"BM": "bmp", b"II*\x00": "tif", b"MM\x00*": "tif", b"GIF8": "gif"}
CHUNK = 1800  # letters in a piece of a file that has no pages


@dataclass
class Page:
    n: int
    text: str
    label: str
    how: str = "text"  # or "scan": read from a picture
    unsure: list[str] = field(default_factory=list)


@dataclass
class FileText:
    name: str
    kind: str
    pages: list[Page] = field(default_factory=list)
    tables: list[gather_clean.Table] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    children: list[tuple[str, bytes]] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n\n".join(p.text for p in self.pages if p.text.strip())


def picture_kind(data: bytes) -> str:
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return next((kind for start, kind in PICTURES.items() if data.startswith(start)), "")


def read(name: str, data: bytes, *, keep_repeats: bool = False) -> FileText:
    """``keep_repeats``: rows that repeat another row exactly stay and are counted; else they are left out where a number shows that they are the same.
    Raises ``gather_read.ReadError`` with one plain sentence when nothing can be taken from it."""
    if not data.strip():
        raise gather_read.ReadError("This file is empty.")
    kind = picture_kind(data)
    if kind:
        return _picture(name, kind, data, keep_repeats)
    if data[:1024].lstrip().startswith(b"%PDF-"):
        return _pdf(name, data, keep_repeats)
    if data[:4] == b"PK\x03\x04" and _is_slides(data):
        return _slides(name, data)
    read_, tables, problems = gather.tables_of(name, data, gather_read.Budget(), {}, keep_repeats=keep_repeats)
    if read_ is None:
        raise gather_read.ReadError(problems[0])
    out = FileText(name, read_.kind, [], tables, problems, read_.children)
    out.pages = _pieces(read_.text)
    return out


def _pieces(text: str) -> list[Page]:
    """A Word file or a letter has no pages of its own: it is parted at blank lines, so a source can be shown."""
    pieces: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        while len(para) > 2 * CHUNK:  # one endless paragraph
            cut = para.rfind(" ", CHUNK, 2 * CHUNK)
            cut = cut if cut > 0 else 2 * CHUNK
            pieces, para = [*pieces, para[:cut]], para[cut:].lstrip()
        if pieces and len(pieces[-1]) + len(para) < CHUNK:
            pieces[-1] += "\n\n" + para
        else:
            pieces.append(para)
    pieces = [p for p in pieces if p.strip()]
    return [Page(n, p, f"part {n}" if len(pieces) > 1 else "") for n, p in enumerate(pieces, 1)]


def _picture(name: str, kind: str, data: bytes, keep_repeats: bool = False) -> FileText:
    try:
        got = file_scan.image(data)
    except file_scan.ScanProblem as exc:
        raise gather_read.ReadError(str(exc)) from None
    out = FileText(name, "picture")
    suffix = PurePosixPath(name.lower()).suffix.lstrip(".")
    if suffix not in {kind, "jpeg", "tiff", ""}:
        out.problems.append(f"The name ends in .{suffix}, but this is a {kind.upper()} picture. It was read as a picture.")
    _take_scan(out, got, keep_repeats)
    if not out.pages or not out.pages[0].text:
        raise gather_read.ReadError("No words were found in this picture.")
    return out


def _pdf(name: str, data: bytes, keep_repeats: bool = False) -> FileText:
    try:
        pages, problems = gather_pdf.pages(data)
    except gather_pdf.PdfProblem as exc:
        raise gather_read.ReadError(str(exc)) from None
    out = FileText(name, "pdf", [Page(n, t, f"page {n}") for n, t in enumerate(pages, 1)], [], problems)
    if any(t.strip() for t in pages):
        read_, out.tables, more = gather.tables_of(name, data, gather_read.Budget(), {}, keep_repeats=keep_repeats)
        out.problems += [p for p in more if "are pictures, so nothing was read" not in p] if read_ else more
    blank = [p.n for p in out.pages if not p.text.strip()]
    if blank:
        try:
            _take_scan(out, file_scan.pdf(data, blank), keep_repeats)
            if len(blank) > file_scan.MAX_PAGES:
                out.problems.append(f"{len(blank)} pages are pictures. The first {file_scan.MAX_PAGES} of them were read.")
        except file_scan.ScanProblem as exc:
            if len(blank) == len(pages):
                raise gather_read.ReadError(str(exc)) from None
            out.problems.append(f"{len(blank)} of {len(pages)} pages are pictures. {exc}")
    if not out.text:
        raise gather_read.ReadError("No words were found in this PDF.")
    return out


def _take_scan(out: FileText, got: dict[str, object], keep_repeats: bool = False) -> None:
    """The words of the pictures, and their tables found by the same rules as those of other PDFs."""
    scanned = got["pages"]
    assert isinstance(scanned, list)
    by_n = {p.n: p for p in out.pages}
    for raw in scanned:
        page = by_n.get(raw["n"])
        if page is None:
            page = Page(raw["n"], "", f"page {raw['n']}" if out.kind == "pdf" else "")
            out.pages.append(page)
        page.text, page.how, page.unsure = raw["text"], "scan", raw["unsure"]
    pages = [
        gather_pdf_tables.Page(raw["n"], [
            gather_pdf_tables.Word(w["x0"], w["x1"], w["y1"], 0.8 * (w["y1"] - w["y0"]), w["text"], "scan") for line in file_scan._lines(file_scan.level(raw["words"])) for w in _level(line)
        ], [], [])
        for raw in scanned
    ]
    try:
        found = gather_pdf_tables.tables(gather_pdf_tables.Reader(gather_clean.money, gather_clean.day), pages, lambda: True)
    except Exception:  # noqa: BLE001 - a crooked photo can trip a rule meant for print; its words are kept
        found = {"tables": [], "unclear": [p.number for p in pages]}
    for t in found["tables"]:
        rows = [[*t["columns"], gather_read.PDF_PAGE]] + [[*r, p] for r, p in zip(t["rows"], t["pages"], strict=True)]
        table = gather_clean.clean(rows, gather_clean.slug(gather_read.stem(out.name), "table"), has_header=True, keep_repeats=keep_repeats)
        table.problems += [*t["bad"], "Read from a picture. Check the figures against it before you use them."]
        out.tables.append(table)
    if any(p.how == "scan" for p in out.pages):
        n = sum(len(p.unsure) for p in out.pages)
        out.problems.append("Read from a picture of the page" + (f": {n} pieces are not certain and are marked to check." if n else "."))


def _level(line: list[dict[str, object]]) -> list[dict[str, object]]:
    """All pieces of one line stand on one height. In a photo they do not, and the rules for tables need it."""
    low = max(float(w["y1"]) for w in line)  # type: ignore[arg-type]
    tall = sorted(float(w["y1"]) - float(w["y0"]) for w in line)[len(line) // 2]  # type: ignore[arg-type]
    return [{**w, "y1": low, "y0": low - tall} for w in line]


def _is_slides(data: bytes) -> bool:
    import io

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as pack:
            return "ppt/presentation.xml" in pack.namelist()
    except (zipfile.BadZipFile, ValueError, OSError, NotImplementedError):
        return False


def _slides(name: str, data: bytes) -> FileText:
    words, why = docs_find.slides_in(data)
    if why:
        raise gather_read.ReadError(why)
    out = FileText(name, "slides", [Page(n, t, f"slide {n}") for n, t in enumerate(words, 1)])
    if not out.text:
        raise gather_read.ReadError("The slides hold no words, only pictures.")
    blank = [str(p.n) for p in out.pages if not p.text.strip()]
    if blank:
        out.problems.append(f"Slide {', '.join(blank[:10])}: no words, only pictures. Nothing was read from them.")
    return out
