"""Words from a PDF, in a process of its own: ``python gather_pdf.py < file.pdf``.

A PDF can be built to run for ever or fill the memory, and a thread cannot be stopped.
So the reading happens in a child with a time limit, and a memory limit where the
system has one. A scan has no words in it: that is said, never guessed.
"""

from __future__ import annotations

import json
import subprocess
import sys

MAX_PAGES = 300
MAX_LETTERS = 3_000_000
TIME_S = 60
MEMORY = 1_500_000_000


class PdfProblem(Exception):
    """One plain sentence for the person."""


def words(data: bytes, time_s: float = TIME_S) -> tuple[str, list[str]]:
    """(text, problems). Raises ``PdfProblem`` when nothing could be read."""
    try:
        done = subprocess.run(  # noqa: S603 - this file, with this Python, no shell
            [sys.executable, "-I", __file__], input=data, capture_output=True, timeout=time_s, check=False
        )
    except subprocess.TimeoutExpired:
        raise PdfProblem("This PDF took too long to read, so nothing was taken from it.") from None
    try:
        got = json.loads(done.stdout)
    except ValueError:
        raise PdfProblem("This PDF is damaged or too heavy, so nothing was taken from it.") from None
    if got.get("error"):
        raise PdfProblem(got["error"])
    return got["text"], got["problems"]


def _child() -> dict[str, object]:
    import io
    import logging

    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    except (ImportError, ValueError, OSError):
        pass  # Windows has no such limit; the time limit still holds
    logging.disable(logging.CRITICAL)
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
    if empty and empty == len(parts):
        return {"error": "This PDF is a picture of a page, with no words in it. Send the original file or type the figures in."}
    if empty:
        problems.append(f"{empty} of {total} pages are pictures, so nothing was read from them.")
    return {"text": "\n".join(parts), "problems": problems}


if __name__ == "__main__":
    try:
        answer = _child()
    except Exception:  # any damage inside the file ends here, as a sentence
        answer = {"error": "This PDF is damaged, so nothing was taken from it."}
    sys.stdout.write(json.dumps(answer))
