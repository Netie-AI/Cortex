"""One page of a scan, or a photo, as a picture for the page: ``python ask_picture.py kind page < file``.

A person compares what was read with what stands on the paper, so the paper has to be there. A picture can be built to
fill the memory, so it is drawn in a child with a time limit, and what comes out is a fresh JPEG without the place and
the time a phone writes into its photos. Nothing leaves the computer.
"""

from __future__ import annotations

import subprocess
import sys
import threading
from collections import OrderedDict

TIME_S = 40
SIDE = 1700
MAX_PIXELS = 40_000_000
_kept: OrderedDict[tuple[str, int], bytes] = OrderedDict()
_lock = threading.Lock()
_two = threading.Semaphore(2)


def draw(key: str, kind: str, data: bytes, page: int) -> bytes:
    """The JPEG, or nothing when the page cannot be drawn. ``page`` counts from 1."""
    with _lock:
        if (key, page) in _kept:
            return _kept[key, page]
    with _two:
        try:
            done = subprocess.run([sys.executable, "-I", __file__, "pdf" if kind == "pdf" else "image", str(int(page))], input=data, capture_output=True, timeout=TIME_S, check=False)  # noqa: S603 - this file, with this Python, no shell
        except subprocess.TimeoutExpired:
            return b""
    out = done.stdout if done.stdout.startswith(b"\xff\xd8\xff") else b""
    if out:
        with _lock:
            _kept[key, page] = out
            while len(_kept) > 24:
                _kept.popitem(last=False)
    return out


def _child(kind: str, page: int) -> bytes:
    import io

    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    data = sys.stdin.buffer.read()
    if kind == "pdf":
        import pypdfium2

        sheet = pypdfium2.PdfDocument(data)[page - 1]
        picture = sheet.render(scale=min(4.0, SIDE / max(sheet.get_size()))).to_pil()
    else:
        picture = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
        picture.thumbnail((SIDE, SIDE))
    out = io.BytesIO()
    picture.convert("RGB").save(out, "JPEG", quality=84)
    return out.getvalue()


if __name__ == "__main__":
    sys.stdout.buffer.write(_child(sys.argv[1], int(sys.argv[2])))
