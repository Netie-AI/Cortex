"""Looking at a file in place, and reading it into clean text.

A file is never shown as a page of ours. A picture, a sound or a video is given back by what its first bytes say it
is, a PDF page is drawn into a picture here, and everything else goes to the page as words and rows.

Word, Excel, PowerPoint, text, CSV and mail are read by Crew itself. PDF, pictures and recordings go to DropConvert
when ``CREW_CONVERT_URL`` and ``CREW_CONVERT_TOKEN_FILE`` are set. Office files are not sent there on purpose:
DropConvert covers up email addresses and long numbers in them, which would change what a company's own file says.
"""

from __future__ import annotations

import html
import io
import json
import logging
import os
import re
import threading
import time
import uuid
import zipfile
import zlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from typing import Any
from urllib import error, request
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree

from CortexOS.crew import activity, docs_text, gather_read

log = logging.getLogger(__name__)

MAX_TEXT = 2_000_000  # letters of clean text that are kept
MAX_SHOWN = 200_000  # letters sent to the page at once
MAX_ROWS, MAX_COLUMNS, MAX_SHEETS = 200, 30, 10
MAX_PAGES = 200  # pages of a PDF that are drawn
MAX_PIXELS = 80_000_000
MAX_OPENED = 300 * 1024 * 1024
CONVERT_S = 600
MEDIA_ENDINGS = {
    ".mp3": "audio", ".wav": "audio", ".m4a": "audio", ".ogg": "audio", ".opus": "audio", ".flac": "audio", ".aac": "audio", ".amr": "audio",
    ".mp4": "video", ".mov": "video", ".webm": "video", ".m4v": "video", ".mkv": "video", ".avi": "video", ".3gp": "video",
}  # fmt: skip
_PDF_LOCK = threading.Lock()  # pdfium is not safe on two threads


class Unreadable(ValueError):
    """One plain sentence for the person."""


# -- what a file is ----------------------------------------------------------


def raw_type(head: bytes) -> str:
    """The media type of a file that may be given to the page as it is, from its first bytes. Empty for all others."""
    for start, kind in (
        (b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"GIF87a", "image/gif"), (b"GIF89a", "image/gif"),
        (b"ID3", "audio/mpeg"), (b"\xff\xfb", "audio/mpeg"), (b"\xff\xf3", "audio/mpeg"), (b"OggS", "audio/ogg"), (b"fLaC", "audio/flac"),
        (b"\x1aE\xdf\xa3", "video/webm"),
    ):  # fmt: skip
        if head.startswith(start):
            return kind
    if head[:4] == b"RIFF":
        return {b"WEBP": "image/webp", b"WAVE": "audio/wav"}.get(head[8:12], "")
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in {b"heic", b"heix", b"hevc", b"mif1", b"msf1", b"avif"}:
            return ""
        return "audio/mp4" if brand.startswith(b"M4A") else "video/mp4"
    return ""


def kind_of(name: str, path: Path) -> str:
    """pdf, image, audio, video, word, slides, table, mail, text, page or other."""
    suffix = PurePosixPath(name.lower()).suffix
    with path.open("rb") as src:
        head = src.read(1024)
    media = raw_type(head[:16])
    if media:
        return "audio" if suffix == ".m4a" else media.split("/")[0]
    if head.lstrip().startswith(b"%PDF-"):
        return "pdf"
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        try:
            with zipfile.ZipFile(path) as pack:
                names = set(pack.namelist())
        except (zipfile.BadZipFile, ValueError, OSError, NotImplementedError):
            return "other"
        if "ppt/presentation.xml" in names:
            return "slides"
        return "word" if "word/document.xml" in names else "table" if "xl/workbook.xml" in names else "other"
    if suffix in {".csv", ".tsv"}:
        return "table"
    if suffix in {".eml", ".mbox"}:
        return "mail"
    if suffix in {".html", ".htm", ".xhtml"}:
        return "page"
    if suffix in MEDIA_ENDINGS:
        return MEDIA_ENDINGS[suffix]
    if b"\0" in head and not head.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "other"
    return "text"


def _no_bomb(path: Path) -> None:
    """Refused before anything opens it: a packed file that grows far past its size, or a picture of absurd size."""
    with path.open("rb") as src:
        head = src.read(16)
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        try:
            with zipfile.ZipFile(path) as pack:
                parts = pack.infolist()
        except (zipfile.BadZipFile, ValueError, OSError, NotImplementedError) as exc:
            raise Unreadable("This file is damaged and could not be opened.") from exc
        if sum(i.file_size for i in parts) > MAX_OPENED or any(
            i.file_size > 10 * 1024 * 1024 and i.file_size > gather_read.MAX_RATIO * max(i.compress_size, 1) for i in parts
        ):
            raise Unreadable("This file opens to a far larger size than it should, so it was not read.")
    elif raw_type(head).startswith("image/"):
        from PIL import Image

        try:
            with Image.open(path) as picture:
                wide, high = picture.size
        except Image.DecompressionBombError as exc:
            raise Unreadable("This picture is too large to read.") from exc
        except (OSError, ValueError, SyntaxError):
            return  # a damaged picture: the converter says so
        if wide * high > MAX_PIXELS:
            raise Unreadable("This picture is too large to read.")


# -- reading it here ---------------------------------------------------------


def _lines_kept(text: str) -> str:
    """Every line on its own, for words whose lines mean something: a receipt, a mail."""
    return "\n\n".join(x.strip() for x in text.split("\n") if x.strip())


def _cell(value: Any) -> str:
    text = " ".join(str(value if value is not None else "").split())
    return text.removesuffix(" 00:00:00").replace("|", "\\|")


def md_table(rows: list[list[Any]]) -> str:
    rows = [[_cell(c) for c in r] for r in rows if any(c not in (None, "") for c in r)]
    if not rows:
        return ""
    wide = max(map(len, rows))
    rows = [r + [""] * (wide - len(r)) for r in rows]
    lines = ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join([lines[0], "|" + " --- |" * wide, *lines[1:]])


class _Word(gather_read._Word):
    """The same walk through a Word file, with headings marked and each table where it stands."""

    def blocks(self, node: Any) -> list[str]:
        out: list[str] = []
        for child in node:
            name = gather_read._local(child)
            if name == "p":
                boxes: list[Any] = []
                words = self._words(child, boxes)
                style = gather_read._down(child, "pPr", "pStyle")
                named = gather_read._attr(style, "val").lower() if style is not None else ""
                level = re.fullmatch(r"heading ?([1-6])", named)
                mark = "#" * min(int(level[1]), 3) + " " if level else "# " if named == "title" else ""
                if not mark and gather_read._down(child, "pPr", "numPr") is not None:
                    mark = "- "
                if words.strip():
                    out.append(mark + words.replace("\n", " "))
                for box in boxes:
                    out += self.blocks(box)
            elif name == "tbl":
                spot = len(self.tables)
                self._table(child)
                out.append(md_table(self.tables[spot]))
                del self.tables[spot:]
            elif name not in gather_read._DOCX_SKIP:
                out += self.blocks(child)
        return out


def _docx(data: bytes) -> str:
    budget = gather_read.Budget()
    parts = gather_read._safe_pack(data, budget)
    root = ElementTree.fromstring(parts["word/document.xml"])  # noqa: S314 - DOCTYPE refused
    return "\n\n".join(x for x in _Word(budget).blocks(root) if x)


def _pptx(data: bytes) -> str:
    """Slide by slide: the words of each box, and each table as rows."""
    parts = gather_read._safe_pack(data, gather_read.Budget())
    slides = sorted((int(m[1]), n) for n in parts if (m := re.fullmatch(r"ppt/slides/slide(\d+)\.xml", n)))
    out: list[str] = []
    local = gather_read._local
    for k, (_, part) in enumerate(slides, 1):
        out.append(f"## Slide {k}")

        def words(node: Any) -> str:
            return "".join(x.text or "" for x in node.iter() if local(x) == "t").strip()

        def walk(node: Any) -> None:
            for child in node:
                if local(child) == "tbl":
                    out.append(md_table([[words(c) for c in r if local(c) == "tc"] for r in child if local(r) == "tr"]))
                elif local(child) == "p":
                    if said := words(child):
                        out.append(said)
                else:
                    walk(child)

        walk(ElementTree.fromstring(parts[part]))  # noqa: S314 - DOCTYPE refused
    return "\n\n".join(x for x in out if x)


def here(name: str, path: Path, kind: str) -> tuple[str, list[str]]:
    """(clean text, what was left out), read by Crew itself. ``Unreadable`` with one plain sentence."""
    _no_bomb(path)
    data = path.read_bytes()
    notes: list[str] = []
    try:
        if kind == "word":
            text = _docx(data)
        elif kind == "slides":
            text = _pptx(data)
        elif kind == "text":
            text = gather_read.decode(data, notes)
        elif kind in {"table", "mail", "page", "pdf"}:
            if kind == "mail" and name.lower().endswith(".eml"):
                head, body = gather_read._one_email(data, gather_read.Read("eml"), gather_read.Budget())
                text = "\n\n".join([f"# {head[3] or name}", f"From: {head[1]}", f"To: {head[2]}", _lines_kept(body), f"Attached: {head[4]}" if head[4] else ""])
            else:
                got = gather_read.read(name if kind != "table" or name.lower().endswith((".csv", ".tsv", ".xlsx", ".xlsm")) else name + ".xlsx", data)
                notes += got.problems
                tables = []
                for sheet in got.sheets:
                    rows = [r[:-1] for r in sheet.rows] if kind == "pdf" else sheet.rows  # the last column is our page number
                    tables += ([f"## {sheet.name}"] if len(got.sheets) > 1 else []) + [md_table(rows)]
                text = "\n\n".join([got.text if kind != "table" else "", *tables])
        else:
            raise Unreadable("This kind of file cannot be read here.")
    except gather_read.ReadError as exc:
        raise Unreadable(str(exc)) from None
    except Unreadable:
        raise
    except Exception as exc:  # noqa: BLE001 - a damaged or hostile file fails in many ways
        raise Unreadable("This file is damaged and could not be read.") from exc
    if not text.strip():
        raise Unreadable("No words were found in this file.")
    return text.strip(), notes


# -- DropConvert -------------------------------------------------------------


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *_a: Any, **_k: Any) -> None:
        return None


_health: tuple[float, str, str] = (0.0, "", "")


def _settings() -> tuple[str, str]:
    """(address, token). Empty when not set up. Only an address on this computer: files do not leave it."""
    base = os.environ.get("CREW_CONVERT_URL", "").strip().rstrip("/")
    where = urlsplit(base)
    if where.scheme != "http" or where.hostname not in {"127.0.0.1", "localhost", "::1"}:
        return "", ""
    try:
        token = Path(os.environ.get("CREW_CONVERT_TOKEN_FILE", "")).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return "", ""
    return (base, token) if token else ("", "")


def _call(path: str, data: bytes | None = None, token: str = "", timeout: float = 3) -> bytes:
    base, _ = _settings()
    headers = {"Host": "127.0.0.1", **({"X-DropConvert-Token": token} if token else {})}
    if data is not None:
        headers["Content-Type"] = "application/octet-stream"
    ask = request.Request(base + path, data=data, headers=headers)  # noqa: S310 - checked in _settings
    with request.build_opener(request.ProxyHandler({}), _NoRedirect()).open(ask, timeout=timeout) as got:
        return got.read(20 * 1024 * 1024)


def converter() -> str:
    """ok, off (not set up) or down (set up, no answer). Asked at most every few seconds."""
    global _health
    base, _ = _settings()
    if not base:
        return "off"
    at, said, asked = _health
    if asked == base and time.monotonic() - at < 5:
        return said
    try:
        said = "ok" if json.loads(_call("/api/health")).get("ok") else "down"
    except (OSError, ValueError, AttributeError):
        said = "down"
    _health = (time.monotonic(), said, base)
    return said


OFF = "The converter is not set up in this copy."
DOWN = "The converter is not answering."
_FAILED = re.compile(r"PDF converter failed|Text conversion failed|Transcription failed|OCR failed|crash:|full convert skipped", re.I)


def converted(name: str, data: bytes) -> tuple[str, list[str]]:
    """(clean text, warnings) from DropConvert."""
    _, token = _settings()
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).lstrip("~.$") or "file"
    try:
        got = json.loads(_call(f"/api/convert?name={quote(safe)}&wait=1", data, token, CONVERT_S))
        text, warnings = str(got["markdown"]), [str(w) for w in got.get("warnings") or []]
    except error.HTTPError as exc:
        raise Unreadable("The converter refused this file." if exc.code != 401 else "The converter did not accept our key.") from exc
    except TimeoutError as exc:
        raise Unreadable("The converter took too long with this file.") from exc
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Unreadable(DOWN) from exc
    nothing = "_No text could be extracted from this file._" in text or text.startswith("<!-- dropconvert:pending")
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"(?m)^> \*\*(Warning|Error):\*\*.*$", "", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "[picture]", text)
    lines = text.strip().split("\n")
    if lines and lines[0] == f"# {safe}":
        lines = lines[1:]
    text = html.unescape("\n".join(lines).strip())
    head, found, read = text.partition("## Text found in images (OCR)")
    if found:  # each line that was read off a picture stays its own line
        text = head + "## Words found in pictures\n\n" + _lines_kept(read)
    if nothing or not text or (not got.get("ok", True) and any(_FAILED.search(w) for w in warnings)):
        said = f" The converter said: {warnings[0][:200]}" if warnings else ""
        if "ModuleNotFoundError" in said:
            said = " This copy of the converter cannot turn recordings into words."
        raise Unreadable("No words could be taken from this file." + said)
    return text, warnings


def clean(name: str, path: Path) -> tuple[str, list[str], str]:
    """(clean text, notes, who read it: "netie" or "converter")."""
    kind = kind_of(name, path)
    if kind in {"word", "slides", "table", "mail", "text", "page"}:
        return (*here(name, path, kind), "netie")
    _no_bomb(path)
    state = converter()
    why = OFF if state == "off" else DOWN
    if state == "ok":
        try:
            return (*converted(name, path.read_bytes()), "converter")
        except Unreadable as exc:
            why = str(exc)
    if kind == "pdf":
        text, notes = here(name, path, kind)
        return text, [f"Read by Netie itself. {why}", *notes], "netie"
    said = {"image": "A picture", "audio": "A sound recording", "video": "A video"}.get(kind, "This kind of file")
    if state == "ok":
        raise Unreadable(why)
    raise Unreadable(f"{said} can only be read by the converter. {why}")


# -- what the page shows -----------------------------------------------------


def shown_blocks(text: str, *, as_is: bool = False) -> tuple[list[dict[str, Any]], bool]:
    """Clean text as plain blocks the page draws itself, and whether some was left off. ``as_is``: not Markdown."""
    cut = len(text) > MAX_SHOWN
    if as_is:
        return [{"k": "p", "t": part} for part in re.split(r"\n[ \t]*\n", text[:MAX_SHOWN].replace("\r\n", "\n"))[:3000]], cut
    out = []
    for b in docs_text.from_md(text[:MAX_SHOWN])[:3000]:
        if b["k"] == "table":
            out.append({"k": "table", "rows": [[docs_text.plain(c) for c in r[:MAX_COLUMNS]] for r in b["rows"][:MAX_ROWS]]})
            cut = cut or len(b["rows"]) > MAX_ROWS
        else:
            out.append({"k": b["k"], "t": b.get("t", "") if b["k"] == "code" else docs_text.plain(b.get("t", ""))})
    return out, cut


def sheets(name: str, path: Path) -> list[dict[str, Any]]:
    """The first rows of each sheet of a CSV or Excel file."""
    _no_bomb(path)
    data = path.read_bytes()
    try:
        got = gather_read.read(name if PurePosixPath(name.lower()).suffix in {".csv", ".tsv", ".xlsx", ".xlsm"} else name + ".xlsx", data)
    except gather_read.ReadError as exc:
        raise Unreadable(str(exc)) from None
    return [
        {"name": s.name, "total": len(s.rows), "rows": [[_cell(c).replace("\\|", "|")[:300] for c in r[:MAX_COLUMNS]] for r in s.rows[:MAX_ROWS]]}
        for s in got.sheets[:MAX_SHEETS]
    ]


def pdf_pages(path: Path) -> int:
    """How many pages can be drawn. 0 when pages cannot be drawn here."""
    try:
        import pypdfium2
    except ImportError:
        return 0
    with _PDF_LOCK:
        try:
            with pypdfium2.PdfDocument(path) as doc:
                return min(len(doc), MAX_PAGES)
        except (pypdfium2.PdfiumError, OSError, ValueError):
            return 0


def pdf_page(path: Path, n: int) -> bytes:
    import pypdfium2

    with _PDF_LOCK:
        try:
            with pypdfium2.PdfDocument(path) as doc:
                if not 1 <= n <= min(len(doc), MAX_PAGES):
                    raise Unreadable("There is no such page.")
                page = doc[n - 1]
                wide, high = page.get_size()
                scale = min(1400 / max(wide, 1), 2200 / max(high, 1), 3)
                out = io.BytesIO()
                page.render(scale=scale).to_pil().save(out, "PNG")
                return out.getvalue()
        except (pypdfium2.PdfiumError, OSError, ValueError) as exc:
            if isinstance(exc, Unreadable):
                raise
            raise Unreadable("This page could not be drawn.") from exc


def rows_workbook(text: str, called: str = "Table") -> bytes:
    """The tables in clean text as an Excel file, one sheet each, every cell as words (never a formula)."""
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    tables = [b["rows"] for b in docs_text.from_md(text[:MAX_SHOWN * 5]) if b["k"] == "table"][:MAX_SHEETS]
    if not tables:
        raise Unreadable("There is no table in this file.")
    book = Workbook()
    book.remove(book.active)
    for n, rows in enumerate(tables, 1):
        title = re.sub(r"[\[\]:*?/\\]", " ", called)[:24].strip() or "Table"
        sheet = book.create_sheet(title if len(tables) == 1 else f"{title} {n}")
        for y, row in enumerate(rows[:20_000], 1):
            for x, value in enumerate(row[:100], 1):
                sheet.cell(y, x, ILLEGAL_CHARACTERS_RE.sub("", docs_text.plain(value))).data_type = "s"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


# -- what is kept --------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS readable (
    key TEXT PRIMARY KEY, run TEXT NOT NULL, state TEXT NOT NULL, why TEXT NOT NULL, notes TEXT NOT NULL,
    how TEXT NOT NULL, body BLOB NOT NULL, tables INTEGER NOT NULL, at TEXT NOT NULL
);
"""
_POOL = ThreadPoolExecutor(2, thread_name_prefix="readable")
_RUNNING: set[str] = set()  # runs that a thread of this program still holds
STOPPED = "Netie was restarted while this was being read."


class Readable:
    """The clean text of each file, and how far reading it has come."""

    def __init__(self, db: Callable[[], Any]) -> None:
        self.db, self.lock = db, threading.RLock()
        with db() as conn:
            conn.execute(_SCHEMA)

    def get(self, key: str) -> dict[str, Any]:
        with self.db() as conn:
            row = conn.execute("SELECT run, state, why, notes, how, tables, at FROM readable WHERE key = ?", (key,)).fetchone()
        if row is None:
            return {"state": "", "why": "", "notes": [], "how": "", "tables": 0}
        state, why = row["state"], row["why"]
        if state == "working" and row["run"] not in _RUNNING:
            state, why = "failed", STOPPED
        return {"state": state, "why": why, "notes": json.loads(row["notes"]), "how": row["how"], "tables": row["tables"]}

    def text(self, key: str) -> str:
        with self.db() as conn:
            row = conn.execute("SELECT body FROM readable WHERE key = ? AND state = 'done'", (key,)).fetchone()
        return zlib.decompress(row["body"]).decode("utf-8") if row else ""

    def mark(self) -> str:
        with self.db() as conn:
            row = conn.execute("SELECT COUNT(*) AS n, COALESCE(MAX(at), '') AS at, COALESCE(SUM(state = 'done'), 0) AS d FROM readable").fetchone()
        return f"{row['n']}:{row['at']}:{row['d']}"

    def _put(self, key: str, run: str, state: str, why: str = "", notes: list[str] | None = None, how: str = "", text: str = "", tables: int = 0) -> None:
        with self.db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO readable VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (key, run, state, why, json.dumps(notes or []), how, zlib.compress(text.encode("utf-8", "replace"), 3), tables, activity.now()),
            )

    def _mine(self, key: str, run: str) -> bool:
        with self.db() as conn:
            row = conn.execute("SELECT run FROM readable WHERE key = ?", (key,)).fetchone()
        return row is not None and row["run"] == run

    def start(self, key: str, name: str, path: Path, done: Callable[[str], None]) -> dict[str, Any]:
        """Reads in the background. A second press while one runs changes nothing."""
        with self.lock:
            now = self.get(key)
            if now["state"] in {"working", "done"}:
                return now
            run = uuid.uuid4().hex
            _RUNNING.add(run)
            self._put(key, run, "working")

        def work() -> None:
            try:
                if not self._mine(key, run):  # stopped while it waited its turn
                    return
                text, notes, how = clean(name, path)
                if len(text) > MAX_TEXT:
                    text, notes = text[:MAX_TEXT], [*notes, f"Only the first {MAX_TEXT:,} letters are kept."]
                tables = sum(1 for b in docs_text.from_md(text[: MAX_SHOWN * 5]) if b["k"] == "table")
                with self.lock:
                    if self._mine(key, run):
                        self._put(key, run, "done", notes=notes[:5], how=how, text=text, tables=tables)
                        done(text)
            except Unreadable as exc:
                self._fail(key, run, str(exc))
            except Exception:  # noqa: BLE001 - whatever happens, the page must not wait for ever
                log.exception("a file could not be read")
                self._fail(key, run, "Something went wrong while this file was read.")
            finally:
                _RUNNING.discard(run)

        _POOL.submit(work)
        return self.get(key)

    def _fail(self, key: str, run: str, why: str) -> None:
        with self.lock:
            if self._mine(key, run):
                self._put(key, run, "failed", why)

    def stop(self, key: str) -> None:
        with self.lock:
            if self.get(key)["state"] == "working":
                with self.db() as conn:
                    conn.execute("DELETE FROM readable WHERE key = ?", (key,))
