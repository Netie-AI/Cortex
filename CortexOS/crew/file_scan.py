"""Words from a picture of a page, in a process of its own: ``python file_scan.py image|pdf [pages] < file``.

The reading is RapidOCR (Apache-2.0) with the models that come inside its package, so nothing is
downloaded and nothing leaves the computer. It reads English, Malay and Chinese on one page. A
picture can be built to fill the memory, so it happens in a child with a time limit.

What it is not sure of is named, never hidden: ``unsure`` holds each piece it read with a low score.
Without RapidOCR installed the answer says so in one sentence, and the rest of Crew works as before.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from collections.abc import Iterable
from typing import Any

TIME_S = 240
SURE = 0.90  # under this a piece is shown as "check this"
MAX_PAGES = 40
MAX_PIXELS = 40_000_000
SIDE = 2200  # pixels on the longer side of a PDF page; small print needs this much
NOT_HERE = "Pictures of pages cannot be read on this computer yet. Send the original file or type the figures in."

_one = threading.Semaphore(1)  # it takes every core for a second or two for each page


class ScanProblem(Exception):
    """One plain sentence for the person."""


def ready() -> bool:
    from importlib.util import find_spec

    return find_spec("rapidocr") is not None and find_spec("onnxruntime") is not None


def image(data: bytes) -> dict[str, Any]:
    """``{pages: [{n, text, unsure, words}], tables, unclear}`` for one picture."""
    return _ask(data, "image")


def pdf(data: bytes, pages: Iterable[int]) -> dict[str, Any]:
    """The same for the named pages of a PDF, counted from 1."""
    wanted = sorted(set(pages))[:MAX_PAGES]
    return _ask(data, "pdf", ",".join(map(str, wanted)))


def _ask(data: bytes, *what: str) -> dict[str, Any]:
    if not ready():
        raise ScanProblem(NOT_HERE)
    with _one:
        try:
            done = subprocess.run(  # noqa: S603 - this file, with this Python, no shell
                [sys.executable, "-I", __file__, *what], input=data, capture_output=True, timeout=TIME_S, check=False
            )
        except subprocess.TimeoutExpired:
            raise ScanProblem("These pages are pictures and took too long to read, so nothing was taken from them.") from None
    try:
        got: dict[str, Any] = json.loads(done.stdout)
    except ValueError:
        raise ScanProblem("This picture is damaged or too heavy, so nothing was taken from it.") from None
    if got.get("error"):
        raise ScanProblem(got["error"])
    return got


# -- in the child ----------------------------------------------------------------


def _pictures(kind: str, data: bytes, pages: list[int]) -> Iterable[tuple[int, Any]]:
    import io

    import numpy as np
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    if kind == "image":
        picture = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))  # a phone writes which way is up
        picture.thumbnail((SIDE * 2, SIDE * 2))
        yield 1, np.asarray(picture.convert("RGB"))
        return
    import pypdfium2

    book = pypdfium2.PdfDocument(data)
    for n in pages:
        if 1 <= n <= len(book):
            page = book[n - 1]
            yield n, page.render(scale=min(4.0, SIDE / max(page.get_size()))).to_numpy()


def _tilt(boxes: list[Any]) -> float:
    """How far the paper is turned in the photo, in radians, from the long pieces of words. 0 when it lies straight."""
    import math

    slopes = []
    for a, b, _, d in boxes:
        wide, tall = math.dist(a, b), math.dist(a, d)
        if wide > 4 * tall:
            slopes.append((math.atan2(b[1] - a[1], b[0] - a[0]), wide))
    half, seen = sum(w for _, w in slopes) / 2, 0.0
    for slope, wide in sorted(slopes):
        seen += wide
        if seen >= half:
            return slope if 0.005 < abs(slope) < 0.35 else 0.0
    return 0.0


def _levelled(box: Any, tilt: float) -> list[float]:
    import math

    points = [(x * math.cos(tilt) + y * math.sin(tilt), y * math.cos(tilt) - x * math.sin(tilt)) for x, y in ((float(p[0]), float(p[1])) for p in box)]
    return [min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points), max(p[1] for p in points)]


def level(words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The pieces where they would stand if the paper lay straight. Lines and tables are found there; ``x0`` to ``y1`` stay places in the picture."""
    return [{**w, **dict(zip(("x0", "y0", "x1", "y1"), w["flat"], strict=True))} if "flat" in w else w for w in words]


def _lines(words: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Pieces that stand beside each other, top to bottom, each line from left to right."""
    lines: list[list[dict[str, Any]]] = []
    for w in sorted(words, key=lambda w: (w["y0"] + w["y1"]) / 2):
        mid, tall = (w["y0"] + w["y1"]) / 2, w["y1"] - w["y0"]
        if lines:
            last = lines[-1]
            at = sum((v["y0"] + v["y1"]) / 2 for v in last) / len(last)
            if abs(mid - at) < 0.5 * min(tall, last[-1]["y1"] - last[-1]["y0"]):
                last.append(w)
                continue
        lines.append([w])
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


def _said(line: list[dict[str, Any]]) -> str:
    """A wide gap is a new cell. Without the mark ``250`` and ``pcs 9.60`` would run together."""
    out = line[0]["text"]
    for a, b in zip(line, line[1:], strict=False):
        tall = max(a["y1"] - a["y0"], 1.0)
        out += (" | " if b["x0"] - a["x1"] > 0.9 * tall else " ") + b["text"]
    return out


def _child(kind: str, pages: list[int]) -> dict[str, Any]:
    import logging

    logging.disable(logging.CRITICAL)
    try:
        from rapidocr import RapidOCR
    except ImportError:
        return {"error": NOT_HERE}
    reader = RapidOCR()
    out: list[dict[str, Any]] = []
    for n, picture in _pictures(kind, sys.stdin.buffer.read(), pages):
        got = reader(picture)
        words = []
        tilt = _tilt(list(got.boxes)) if got.boxes is not None else 0.0
        for box, text, score in zip(got.boxes if got.boxes is not None else [], got.txts or [], got.scores or [], strict=True):
            xs, ys = [float(p[0]) for p in box], [float(p[1]) for p in box]
            if str(text).strip():
                words.append({"x0": min(xs), "x1": max(xs), "y0": min(ys), "y1": max(ys), "text": str(text).strip(), "score": round(float(score), 3), **({"flat": _levelled(box, tilt)} if tilt else {})})
        out.append({
            "n": n, "width": int(picture.shape[1]), "height": int(picture.shape[0]), "words": words,
            "text": "\n".join(_said(line) for line in _lines(level(words))),
            "unsure": [w["text"] for w in words if w["score"] < SURE],
        })
    return {"pages": out}


if __name__ == "__main__":
    real, sys.stdout = sys.stdout, sys.stderr  # a library that prints must not spoil the answer
    try:
        answer = _child(sys.argv[1], [int(x) for x in sys.argv[2].split(",") if x] if len(sys.argv) > 2 else [])
    except Exception:  # any damage inside the file ends here, as a sentence
        answer = {"error": "This picture is damaged, so nothing was taken from it."}
    real.write(json.dumps(answer))
