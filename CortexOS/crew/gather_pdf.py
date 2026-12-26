"""Words and tables from a PDF, in a process of its own: ``python gather_pdf.py [tables|pages] < file.pdf``.

A PDF can be built to run for ever or fill the memory, and a thread cannot be stopped.
So the reading happens in a child with a time limit, and a memory limit where the
system has one. A scan has no words in it: that is said, never guessed.
Tables are looked for in a second child, so a page that is too heavy for it costs the
rows and not the words.
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

MAX_PAGES = 300
MAX_LETTERS = 3_000_000
TIME_S = 60
TABLES_S = 60
TABLES_STOP_S = 40  # stop at a page end after this long and give what was read
MEMORY = 1_500_000_000


class PdfProblem(Exception):
    """One plain sentence for the person."""


def words(data: bytes, time_s: float = TIME_S) -> tuple[str, list[str]]:
    """(text, problems). Raises ``PdfProblem`` when nothing could be read."""
    got = _ask(data, time_s)
    return got["text"], got["problems"]


def pages(data: bytes, time_s: float = TIME_S) -> tuple[list[str], list[str]]:
    """The words page by page. A page that is a picture is an empty text, and a PDF of only pictures is no error here."""
    got = _ask(data, time_s, "pages")
    return got["pages"], got["problems"]


def tables(data: bytes, time_s: float = TABLES_S) -> dict[str, Any]:
    """What ``gather_pdf_tables.tables`` found. Raises ``PdfProblem``; the words are not touched by that."""
    return _ask(data, time_s, "tables")


def _ask(data: bytes, time_s: float, *what: str) -> dict[str, Any]:
    try:
        done = subprocess.run(  # noqa: S603 - this file, with this Python, no shell
            [sys.executable, "-I", __file__, *what], input=data, capture_output=True, timeout=time_s, check=False
        )
    except subprocess.TimeoutExpired:
        raise PdfProblem("This PDF took too long to read, so nothing was taken from it.") from None
    try:
        got: dict[str, Any] = json.loads(done.stdout)
    except ValueError:
        raise PdfProblem("This PDF is damaged or too heavy, so nothing was taken from it.") from None
    if got.get("error"):
        raise PdfProblem(got["error"])
    return got


def _limits() -> None:
    import logging

    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    except (ImportError, ValueError, OSError):
        pass  # Windows has no such limit; the time limit still holds
    logging.disable(logging.CRITICAL)


def _beside(name: str) -> Any:
    """A file next to this one. The folder is not put on the path: it has names like ``queue``."""
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path

    spec = spec_from_file_location(f"_crew_{name}", Path(__file__).with_name(f"{name}.py"))
    assert spec is not None and spec.loader is not None
    module = sys.modules[spec.name] = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tables() -> dict[str, Any]:
    import time

    _limits()
    end = time.monotonic() + TABLES_STOP_S
    find, clean = _beside("gather_pdf_tables"), _beside("gather_clean")
    reader = find.Reader(clean.money, clean.day)
    got: dict[str, Any] = find.tables(reader, find.pages_of(sys.stdin.buffer.read(), MAX_PAGES), lambda: time.monotonic() < end)
    return got


def _child(by_page: bool = False) -> dict[str, object]:
    import io

    _limits()
    try:
        from pypdf import PdfReader
    except ImportError:
        return {"error": "PDF files cannot be read on this computer yet. Send the Excel, CSV or text version."}
    reader = PdfReader(io.BytesIO(sys.stdin.buffer.read()))
    if reader.is_encrypted and not reader.decrypt(""):
        return {"error": "This PDF is locked with a password. Save a copy without it and add that."}
    total = len(reader.pages)
    problems, parts, empty, size = [], [], 0, 0
    for n, page in enumerate(reader.pages):
        if n >= MAX_PAGES or size > MAX_LETTERS:
            problems.append(f"Only the first {n} of {total} pages were read.")
            break
        text = (page.extract_text() or "").encode("utf-8", "replace").decode("utf-8")
        size += len(text)
        empty += not text.strip()
        parts.append(text)
    if by_page:
        return {"pages": parts, "problems": problems}
    if empty and empty == len(parts):
        return {"error": "This PDF is a picture of a page, with no words in it. Send the original file or type the figures in."}
    if empty:
        problems.append(f"{empty} of {total} pages are pictures, so nothing was read from them.")
    return {"text": "\n".join(parts), "problems": problems}


if __name__ == "__main__":
    try:
        answer = _tables() if sys.argv[1:] == ["tables"] else _child(sys.argv[1:] == ["pages"])
    except Exception:  # any damage inside the file ends here, as a sentence
        answer = {"error": "This PDF is damaged, so nothing was taken from it."}
    sys.stdout.write(json.dumps(answer))
