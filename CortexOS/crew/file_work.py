"""The heavy part of the file tools, in a process of its own: ``python file_work.py < job``. ``file_tools`` writes the job.

A PDF or a picture can be built to run for ever or fill the memory, and a thread cannot be stopped. So everything that
opens one happens in a child with a time limit, and a memory limit where the system has one.

In and out alike: one line of JSON, then the files one after the other (``sizes`` in the line says how long each is). A
sentence in ``error`` is for the person. PDFs by pypdf (BSD) and pypdfium2 (BSD, Apache), pictures by Pillow.
"""

from __future__ import annotations

import io
import json
import math
import re
import struct
import sys
import zlib
from collections.abc import Callable, Iterable
from typing import Any

MEMORY = 2_500_000_000
MAX_PAGES = 600
MAX_PIXELS = 60_000_000
A4 = (595.0, 842.0)
JPEG = b"\xff\xd8\xff"
LOCKED = "This PDF is locked with a password. Type the password to make a copy without it."
NO_CHANGES = "This PDF may be read but not changed: whoever made it locked that with a password. Use Open with its password first."
DAMAGED = "This file is damaged or too heavy, so nothing was made from it."


class Wrong(Exception):
    """One plain sentence for the person."""


# -- opening ---------------------------------------------------------------------


def _pdfium(data: bytes, password: str = "") -> Any:
    import pypdfium2

    try:
        return pypdfium2.PdfDocument(data, password=password or None)
    except pypdfium2.PdfiumError as exc:
        if "password" in str(exc).lower():
            raise Wrong("That is not the password of this PDF." if password else LOCKED) from None
        raise Wrong("This PDF is damaged, so nothing was made from it.") from None


def _is_pdf(data: bytes) -> bool:
    return data[:1024].lstrip().startswith(b"%PDF-")


def _reader(data: bytes) -> Any:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        book = PdfReader(io.BytesIO(data))
        if book.is_encrypted:
            raise Wrong(NO_CHANGES if book.decrypt("") else LOCKED)
        n = len(book.pages)
    except (PyPdfError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise Wrong("This PDF is damaged, so nothing was made from it.") from None
    if not n:
        raise Wrong("This PDF has no pages.")
    if n > MAX_PAGES:
        raise Wrong(f"This PDF has {n} pages. The limit is {MAX_PAGES}. Split it first.")
    return book


def _picture(data: bytes) -> Any:
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        got = Image.open(io.BytesIO(data))
        if got.width * got.height > MAX_PIXELS:
            raise Wrong("This picture is too large to work with.")
        got.load()
        return got
    except Wrong:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise Wrong("This picture is too large to work with.") from None
    except (OSError, ValueError, SyntaxError, struct.error, zlib.error):
        raise Wrong("This picture is damaged, so nothing was made from it.") from None


def _upright(picture: Any) -> Any:
    """A phone writes beside the picture which way is up. Here it is turned that way for good."""
    from PIL import ImageOps

    return ImageOps.exif_transpose(picture)


def _flat(picture: Any) -> Any:
    """Colours a JPG can hold. What was see-through is white."""
    from PIL import Image

    if picture.mode in {"RGBA", "LA", "PA"} or "transparency" in picture.info:
        rgba = picture.convert("RGBA")
        white = Image.new("RGB", rgba.size, "white")
        white.paste(rgba, mask=rgba.getchannel("A"))
        return white
    if picture.mode.startswith("I;16") or picture.mode in {"I", "F"}:
        raise Wrong("This kind of picture (16 bits for each point) cannot be changed here.")
    return picture if picture.mode in {"L", "RGB"} else picture.convert("RGB")


def _jpg(picture: Any, quality: int) -> bytes:
    out = io.BytesIO()
    icc = picture.info.get("icc_profile")
    flat = _flat(picture)
    flat.save(out, "JPEG", quality=quality, optimize=True, **({"icc_profile": icc} if icc and flat.mode == picture.mode else {}))
    return out.getvalue()


# -- what lies beside a picture: where it was taken, with which phone, when -----------


def _orientation(data: bytes) -> int:
    from PIL import Image

    try:
        return int(Image.open(io.BytesIO(data)).getexif().get(0x0112, 1) or 1)
    except (OSError, ValueError, SyntaxError, TypeError, struct.error):
        return 1


def _bare_jpg(data: bytes, keep_turn: bool = True) -> bytes:
    """The same picture, point for point, without the notes in it. Only which way is up is written again."""
    turn = _orientation(data) if keep_turn else 1
    out, at = [b"\xff\xd8"], 2
    if turn != 1:
        exif = b"Exif\0\0MM\0*\0\0\0\x08\0\x01\x01\x12\0\x03\0\0\0\x01" + struct.pack(">HH", turn, 0) + b"\0\0\0\0"
        out.append(b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif)
    while at + 4 <= len(data):
        if data[at] != 0xFF:
            raise Wrong("This picture is damaged, so nothing was made from it.")
        mark = data[at + 1]
        if mark == 0xFF:
            at += 1
            continue
        if mark == 0xDA:  # the picture itself. What stands after its end is left behind too
            end = _end_of_scan(data, at)
            out.append(data[at:end])
            break
        size = struct.unpack(">H", data[at + 2 : at + 4])[0]
        part = data[at : at + 2 + size]
        colours = mark == 0xE2 and part[4:15] == b"ICC_PROFILE"
        if not (0xE0 <= mark <= 0xEF or mark == 0xFE) or mark in {0xE0, 0xEE} or colours:
            out.append(part)
        at += 2 + size
    return b"".join(out)


def _end_of_scan(data: bytes, at: int) -> int:
    """After the last part of this one picture. Some phones hang a second picture behind it."""
    i = at + 2
    while (i := data.find(b"\xff", i)) >= 0 and i + 1 < len(data):
        if data[i + 1] == 0xD9:
            return i + 2
        i += 2 if data[i + 1] == 0 or 0xD0 <= data[i + 1] <= 0xD7 else 1
    return len(data)


def _bare_png(data: bytes) -> bytes:
    out, at = [data[:8]], 8
    while at + 12 <= len(data):
        size = struct.unpack(">I", data[at : at + 4])[0]
        kind, part = data[at + 4 : at + 8], data[at : at + 12 + size]
        if kind not in {b"eXIf", b"tEXt", b"iTXt", b"zTXt", b"tIME"}:
            out.append(part)
        at += 12 + size
        if kind == b"IEND":
            break
    return b"".join(out)


def _bare_webp(data: bytes) -> bytes:
    out, at = [], 12
    while at + 8 <= len(data):
        kind, size = data[at : at + 4], struct.unpack("<I", data[at + 4 : at + 8])[0]
        part = data[at : at + 8 + size + size % 2]
        if kind == b"VP8X":
            part = part[:8] + bytes([part[8] & ~0x0C]) + part[9:]
        if kind not in {b"EXIF", b"XMP "}:
            out.append(part)
        at += len(part) if part else 8
    body = b"WEBP" + b"".join(out)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _bare(data: bytes, kind: str) -> bytes:
    if kind == "webp" and _orientation(data) != 1:  # it has no other place for which way is up
        out = io.BytesIO()
        _upright(_picture(data)).save(out, "WEBP", quality=92)
        return out.getvalue()
    if kind == "png" and _orientation(data) != 1:
        out = io.BytesIO()
        turned = _upright(_picture(data))
        turned.info.clear()
        turned.save(out, "PNG", optimize=True)
        return out.getvalue()
    return {"jpg": _bare_jpg, "png": _bare_png, "webp": _bare_webp}[kind](data)


def _kind(data: bytes) -> str:
    if data.startswith(JPEG):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    return "webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else ""


# -- drawing on a page -------------------------------------------------------------


def _box(page: Any) -> tuple[float, float, float, float]:
    b = page.cropbox
    return float(b.left), float(b.bottom), float(b.right), float(b.top)


def _view(page: Any) -> tuple[float, float, str]:
    """(width, height) as a person sees the page, and what turns that into the page's own places."""
    x0, y0, x1, y1 = _box(page)
    turn = int(page.get("/Rotate", 0) or 0) % 360
    m = {0: (1, 0, 0, 1, x0, y0), 90: (0, 1, -1, 0, x1, y0), 180: (-1, 0, 0, -1, x1, y1), 270: (0, -1, 1, 0, x0, y1)}.get(turn, (1, 0, 0, 1, x0, y0))
    w, h = x1 - x0, y1 - y0
    return (*((h, w) if turn in {90, 270} else (w, h)), " ".join(f"{v:.3f}" for v in m) + " cm")  # type: ignore[return-value]


def _inherited(page: Any, key: str) -> Any:
    node, k = page, 0
    while node is not None and k < 50:
        if key in node:
            return node[key].get_object()
        node = node["/Parent"].get_object() if "/Parent" in node else None
        k += 1
    return None


def _draw_over(writer: Any, page: Any, content: bytes, parts: dict[str, dict[str, Any]]) -> None:
    """Puts ``content`` over what is on the page. What was there is shut in ``q Q``, so it cannot move the new."""
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject

    def stream(raw: bytes) -> Any:
        made = DecodedStreamObject()
        made.set_data(raw)
        return writer._add_object(made.flate_encode())

    was = _inherited(page, "/Resources") or DictionaryObject()
    mine = DictionaryObject(was)
    for group, named in parts.items():
        inner = DictionaryObject((was.get(group) or DictionaryObject()).get_object())
        for name, thing in named.items():
            inner[NameObject(name)] = thing
        mine[NameObject(group)] = inner
    page[NameObject("/Resources")] = mine
    old = page.get("/Contents")
    there = old.get_object() if old is not None else None
    olds = list(there) if isinstance(there, ArrayObject) else [page.raw_get("/Contents")] if there is not None and "/Contents" in page else []
    _w, _h, turn = _view(page)
    page[NameObject("/Contents")] = ArrayObject([stream(b"q\n"), *olds, stream(b"\nQ\nq\n" + turn.encode() + b"\n" + content + b"\nQ\n")])


def _font(name: str) -> Any:
    from pypdf.generic import DictionaryObject, NameObject

    return DictionaryObject({NameObject(k): NameObject(v) for k, v in {"/Type": "/Font", "/Subtype": "/Type1", "/BaseFont": f"/{name}", "/Encoding": "/WinAnsiEncoding"}.items()})


#: How wide the letters of Helvetica Bold are, from the space to the tilde.
_BOLD = [
    278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278, *[556] * 10, 333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611,
    333, 278, 333, 584, 556, 333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584,
]  # fmt: skip


def _wide(text: str) -> float:
    return sum(_BOLD[ord(c) - 32] if 32 <= ord(c) <= 126 else 611 for c in text) / 1000


def _said(text: str) -> bytes:
    raw = text.encode("cp1252", "strict")
    return b"(" + re.sub(rb"([()\\])", rb"\\\1", raw) + b")"


def _image(writer: Any, data: bytes, size: tuple[int, int], how: str, colours: str, mask: Any = None, decode: Any = None) -> Any:
    from pypdf.generic import ArrayObject, NameObject, NumberObject, StreamObject

    made = StreamObject()
    made._data = data
    for k, v in {"/Type": "/XObject", "/Subtype": "/Image", "/ColorSpace": colours, "/Filter": how}.items():
        made[NameObject(k)] = NameObject(v)
    for k, n in {"/Width": size[0], "/Height": size[1], "/BitsPerComponent": 8}.items():
        made[NameObject(k)] = NumberObject(n)
    if decode:
        made[NameObject("/Decode")] = ArrayObject([NumberObject(n) for n in decode])
    if mask is not None:
        made[NameObject("/SMask")] = mask
    return writer._add_object(made)


def _picture_page(writer: Any, data: bytes) -> tuple[Any, tuple[float, float, float, float]]:
    """A picture on an A4 page, lying or standing as the picture does. A JPG goes in as it is, so nothing of it is lost."""
    from pypdf.generic import NameObject

    turn = _orientation(data)
    got = _picture(data)
    if data.startswith(JPEG) and got.mode in {"L", "RGB"} and turn in {1, 3, 6, 8}:
        size, raw, how = got.size, _bare_jpg(data, keep_turn=False), "/DCTDecode"
        colours = "/DeviceGray" if got.mode == "L" else "/DeviceRGB"
    else:
        turn, flat = 1, _flat(_upright(got))
        size, colours = flat.size, "/DeviceGray" if flat.mode == "L" else "/DeviceRGB"
        raw, how = zlib.compress(flat.tobytes(), 9), "/FlateDecode"
        if len(raw) > 1_500_000:
            raw, how = _jpg(flat, 88), "/DCTDecode"
    w, h = size if turn in {1, 3} else size[::-1]
    page_w, page_h = A4 if h >= w else A4[::-1]
    scale = min((page_w - 36) / w, (page_h - 36) / h)
    w, h = w * scale, h * scale
    x, y = (page_w - w) / 2, (page_h - h) / 2
    m = {1: (w, 0, 0, h, x, y), 3: (-w, 0, 0, -h, x + w, y + h), 6: (0, -h, w, 0, x, y + h), 8: (0, h, -w, 0, x + w, y)}[turn]
    page = writer.add_blank_page(page_w, page_h)
    _draw_over(writer, page, (" ".join(f"{v:.3f}" for v in m) + " cm /NtPic Do").encode(), {"/XObject": {"/NtPic": _image(writer, raw, size, how, colours)}})
    page[NameObject("/Rotate")] = __import__("pypdf").generic.NumberObject(0)
    return page, (x / page_w, 1 - (y + h) / page_h, (x + w) / page_w, 1 - y / page_h)


def _save(writer: Any) -> bytes:
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


# -- the jobs ------------------------------------------------------------------------


def about(files: list[bytes], _o: dict[str, Any]) -> dict[str, Any]:
    """How many pages, and how large each is as a person sees it."""
    data = files[0]
    if _is_pdf(data):
        try:
            book = _pdfium(data)
        except ImportError:  # joining and splitting do not need it
            pages = _reader(data).pages
            return {"kind": "pdf", "pages": len(pages), "sizes": [[round(v, 1) for v in _view(p)[:2]] for p in pages]}
        sizes = [book.get_page_size(i) for i in range(min(len(book), MAX_PAGES))]
        return {"kind": "pdf", "pages": len(book), "sizes": [[round(w, 1), round(h, 1)] for w, h in sizes]}
    got = _picture(data)
    w, h = got.size if _orientation(data) < 5 else got.size[::-1]
    gps = bool(got.getexif().get_ifd(0x8825))
    return {"kind": (got.format or "").lower(), "pages": 1, "sizes": [[w, h]], "place": gps, "frames": getattr(got, "n_frames", 1)}


def _drawn(book: Any, i: int, side: float = 0, dpi: float = 0, most: float = 3400) -> Any:
    page = book[i]
    w, h = page.get_size()
    scale = dpi / 72 if dpi else side / max(w, h, 1)
    scale = min(scale, most / max(w, h, 1))
    return page.render(scale=max(scale, 0.02), may_draw_forms=True).to_pil().convert("RGB")


def _with_forms(data: bytes) -> Any:
    book = _pdfium(data)
    book.init_forms()  # what somebody typed into a form is drawn too
    return book


def render(files: list[bytes], o: dict[str, Any]) -> list[bytes]:
    """Pictures of the named pages, for looking at."""
    data, side = files[0], int(o["side"])
    if not _is_pdf(data):
        got = _upright(_picture(data))
        got.thumbnail((side, side))
        return [_jpg(got, 82)]
    book = _with_forms(data)
    out = []
    for n in o["pages"]:
        if not 1 <= n <= len(book):
            raise Wrong(f"There is no page {n}. The last one is {len(book)}.")
        out.append(_jpg(_drawn(book, n - 1, side), 82))
    return out


def arrange(files: list[bytes], o: dict[str, Any]) -> list[bytes]:
    """``plan``: (file, page, turn) for each page of the new PDF, in order. Pictures are files of one page."""
    from pypdf import PdfWriter

    books = [_reader(f) if _is_pdf(f) else f for f in files]
    writer = PdfWriter()
    for which, n, turn in o["plan"]:
        book = books[which]
        if isinstance(book, bytes):
            page = _picture_page(writer, book)[0]
        else:
            if not 1 <= n <= len(book.pages):
                raise Wrong(f"There is no page {n}. The last one is {len(book.pages)}.")
            page = writer.add_page(book.pages[n - 1])
        if turn % 360:
            page.rotate(turn)
    _only_these(writer)
    return [_save(writer)]


def _only_these(writer: Any) -> None:
    """A link from one page to another can carry the other along unseen. A page that was taken out must be gone from the file."""
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NullObject

    kept = {p.indirect_reference.idnum for p in writer.pages}
    for page in writer.pages:
        notes = page.get("/Annots")
        if notes is None:
            continue
        stay = ArrayObject()
        for ref in notes.get_object():
            note = ref.get_object()
            if not isinstance(note, DictionaryObject):
                continue
            to = note.get("/Dest") or (note.get("/A") or {}).get("/D") if note.get("/Subtype") == "/Link" else None
            to = to.get_object() if hasattr(to, "get_object") else to
            if to is not None and not (isinstance(to, ArrayObject) and to and getattr(to.raw_get(0) if hasattr(to, "raw_get") else to[0], "idnum", 0) in kept):
                continue
            stay.append(ref)
        page[NameObject("/Annots")] = stay
    for i, thing in enumerate(writer._objects):
        if isinstance(thing, DictionaryObject) and thing.get("/Type") == "/Page" and i + 1 not in kept:
            writer._objects[i] = NullObject()
    writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)


def split(files: list[bytes], o: dict[str, Any]) -> list[bytes]:
    from pypdf import PdfWriter

    book, out = _reader(files[0]), []
    for a, b in o["ranges"]:
        if not 1 <= a <= b <= len(book.pages):
            raise Wrong(f"There is no page {b if a >= 1 else a}. The last one is {len(book.pages)}.")
        writer = PdfWriter()
        for n in range(a, b + 1):
            writer.add_page(book.pages[n - 1])
        _only_these(writer)
        out.append(_save(writer))
    return out


def _all_of(data: bytes) -> Any:
    """The whole PDF to write on, with its bookmarks and forms."""
    from pypdf import PdfWriter

    return PdfWriter(clone_from=_reader(data))


def numbers(files: list[bytes], o: dict[str, Any]) -> list[bytes]:
    writer = _all_of(files[0])
    pages, first, font = list(writer.pages), int(o["first"]), writer._add_object(_font("Helvetica-Bold"))
    skip = 1 if o["skip"] else 0
    last = first + len(pages) - skip - 1
    if last < first:
        raise Wrong("There is only one page, and the first page gets no number.")
    for i, page in enumerate(pages[skip:]):
        w, h, _ = _view(page)
        text = f"{first + i} / {last}" if o["of"] else str(first + i)
        size, wide = 9, _wide(text) * 9
        x = {"left": 36.0, "middle": (w - wide) / 2, "right": w - 36 - wide}[o["side"]]
        y = 20.0 if o["place"] == "foot" else h - 28
        back = f"1 1 1 rg {x - 4:.2f} {y - 3.5:.2f} {wide + 8:.2f} {size + 5} re f"  # it can be read on a photo too
        _draw_over(writer, page, f"{back} BT /NtNum {size} Tf .15 g {x:.2f} {y:.2f} Td ".encode() + _said(text) + b" Tj ET", {"/Font": {"/NtNum": font}})
    return [_save(writer)]


_COLOURS = {"red": (0.72, 0.11, 0.11), "green": (0.07, 0.42, 0.25), "blue": (0.09, 0.28, 0.62), "gray": (0.35, 0.38, 0.4)}


def stamp(files: list[bytes], o: dict[str, Any]) -> list[bytes]:
    """Words in a frame over the pages: PAID, COPY. It lies on the page as words, so it can be found and printed sharp."""
    from pypdf.generic import DictionaryObject, FloatObject, NameObject

    writer, text, rgb = _all_of(files[0]), o["text"], _COLOURS[o["colour"]]
    try:
        _said(text)
        drawn = None
    except UnicodeEncodeError:
        drawn = _lettering(text, rgb)
        mask = _image(writer, zlib.compress(drawn.getchannel("A").tobytes(), 9), drawn.size, "/FlateDecode", "/DeviceGray")
        whole = _image(writer, zlib.compress(drawn.convert("RGB").tobytes(), 9), drawn.size, "/FlateDecode", "/DeviceRGB", mask)
    font, big = writer._add_object(_font("Helvetica-Bold")), o["place"] == "middle"
    light = DictionaryObject({NameObject("/Type"): NameObject("/ExtGState"), NameObject("/ca"): FloatObject(0.32 if big else 0.9), NameObject("/CA"): FloatObject(0.32 if big else 0.9)})
    light = writer._add_object(light)
    for i, page in enumerate(writer.pages):
        if o["pages"] == "first" and i:
            break
        w, h, _ = _view(page)
        wide = drawn.width / drawn.height * 1.0 if drawn is not None else _wide(text)
        room = min(0.8 * math.hypot(w, h) * 0.8, 520) if big else min(170.0, w * 0.4)
        size = min(room / wide, 90 if big else 24)
        tw, pad = wide * size, size * 0.35
        box_w, box_h = tw + 2 * pad, size * (1.0 if drawn is None else 1.0) + 2 * pad * 0.7
        turn = math.atan2(h, w) if big else 0.0
        if big:
            turn = min(turn, math.radians(50))
            cx, cy = w / 2, h / 2
        else:
            cx = w - 30 - box_w / 2 if o["place"] == "top right" else 30 + box_w / 2 if o["place"] == "top left" else w / 2
            cy = h - 30 - box_h / 2 if o["place"].startswith("top") else 48 + box_h / 2
        c, s = math.cos(turn), math.sin(turn)
        at = f"{c:.4f} {s:.4f} {-s:.4f} {c:.4f} {cx:.2f} {cy:.2f} cm"
        colour = " ".join(f"{v:.2f}" for v in rgb)
        frame = f"{max(size * 0.07, 1.2):.2f} w {colour} RG {-box_w / 2:.2f} {-box_h / 2:.2f} {box_w:.2f} {box_h:.2f} re S"
        if drawn is None:
            words = f"BT /NtStamp {size:.2f} Tf {colour} rg {-tw / 2:.2f} {-size * 0.36:.2f} Td ".encode() + _said(text) + b" Tj ET"
            parts: dict[str, dict[str, Any]] = {"/Font": {"/NtStamp": font}}
        else:
            words = f"q {tw:.2f} 0 0 {size:.2f} {-tw / 2:.2f} {-size / 2:.2f} cm /NtStampPic Do Q".encode()
            parts = {"/XObject": {"/NtStampPic": whole}}
        _draw_over(writer, page, f"/NtLight gs {at} {frame} ".encode() + words, {**parts, "/ExtGState": {"/NtLight": light}})
    return [_save(writer)]


#: Where the systems keep a font that has Chinese letters.
_FONTS = (
    "C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf", "/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/STHeiti Medium.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc", "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
)  # fmt: skip


def _lettering(text: str, rgb: tuple[float, float, float]) -> Any:
    from PIL import Image, ImageDraw, ImageFont

    for path in _FONTS:
        try:
            font = ImageFont.truetype(path, 160)
        except OSError:
            continue
        a, b, c, d = font.getbbox(text)
        made = Image.new("RGBA", (int(c - a), int(d - b)), tuple(int(v * 255) for v in rgb) + (0,))  # type: ignore[arg-type]
        ImageDraw.Draw(made).text((-a, -b), text, font=font, fill=tuple(int(v * 255) for v in rgb) + (255,))
        return made
    raise Wrong("This computer has no font for these letters. Write the stamp in English letters.")


def smaller(files: list[bytes], o: dict[str, Any]) -> list[bytes]:
    """The pictures inside are made smaller and saved again as JPG. Words and lines stay as sharp as they were."""
    from pypdf.generic import NameObject, NumberObject, StreamObject

    data = files[0]
    writer = _all_of(data)
    for thing in list(writer._objects):
        if not isinstance(thing, StreamObject) or thing.get("/Subtype") != "/Image" or thing.get("/ImageMask") or thing.get("/BitsPerComponent") != 8:
            continue
        raw = thing._data
        w, h = int(thing.get("/Width", 0)), int(thing.get("/Height", 0))
        if len(raw) < 20_000 or w * h > MAX_PIXELS or w * h == 0 or "/Mask" in thing or "/Decode" in thing:
            continue
        got = _inner_picture(thing, w, h)
        if got is None:
            continue
        got.thumbnail((o["side"], o["side"]))
        out = io.BytesIO()
        got.save(out, "JPEG", quality=o["quality"], optimize=True)
        if out.tell() > 0.9 * len(raw):
            continue
        thing._data = out.getvalue()
        thing[NameObject("/Filter")] = NameObject("/DCTDecode")
        thing[NameObject("/Width")], thing[NameObject("/Height")] = NumberObject(got.width), NumberObject(got.height)
        thing[NameObject("/ColorSpace")] = NameObject("/DeviceGray" if got.mode == "L" else "/DeviceRGB")
        for k in ("/DecodeParms", "/Length"):
            if k in thing:
                del thing[k]
        if hasattr(thing, "decoded_self"):
            thing.decoded_self = None
    for page in writer.pages:
        page.compress_content_streams()
    writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
    made = _save(writer)
    if len(made) > 0.93 * len(data):
        raise Wrong("This PDF is as small as it gets here. There is no large picture in it to make smaller.")
    return [made]


def _inner_picture(thing: Any, w: int, h: int) -> Any:
    """One picture of a PDF as Pillow has it, or None for a kind that is better left alone."""
    from PIL import Image

    how = thing.get("/Filter")
    how = [how] if isinstance(how, str) else list(how or [])
    space = thing.get("/ColorSpace")
    space = space.get_object() if hasattr(space, "get_object") else space
    if isinstance(space, list):
        parts = {"/ICCBased": lambda: int(space[1].get_object().get("/N", 0))}.get(str(space[0]), lambda: 0)()
    else:
        parts = {"/DeviceRGB": 3, "/DeviceGray": 1}.get(str(space), 0)
    if parts not in {1, 3}:
        return None
    try:
        if how == ["/DCTDecode"]:
            got = Image.open(io.BytesIO(thing._data))
            got.load()
            return got if got.mode in {"L", "RGB"} and got.size == (w, h) else None
        if how == ["/FlateDecode"]:
            raw = thing.get_data()
            return Image.frombytes("L" if parts == 1 else "RGB", (w, h), raw[: w * h * parts]) if len(raw) >= w * h * parts else None
    except Exception:  # noqa: BLE001 - one odd picture is left as it is
        return None
    return None


def pictures(files: list[bytes], o: dict[str, Any]) -> list[bytes]:
    from PIL import Image  # noqa: F401 - said here when it is not there

    book, out = _with_forms(files[0]), []
    for n in o["pages"] or range(1, len(book) + 1):
        if not 1 <= n <= len(book):
            raise Wrong(f"There is no page {n}. The last one is {len(book)}.")
        got = _drawn(book, n - 1, dpi=o["dpi"], most=6000)
        if o["to"] == "png":
            buf = io.BytesIO()
            got.save(buf, "PNG", optimize=True)
            out.append(buf.getvalue())
        else:
            out.append(_jpg(got, 88))
    return out


def unlock(files: list[bytes], o: dict[str, Any]) -> list[bytes]:
    book, out = _pdfium(files[0], o["password"]), io.BytesIO()
    if b"/Encrypt" not in files[0]:
        raise Wrong("This PDF is not locked. It opens without a password.")
    book.save(out, flags=3)  # FPDF_REMOVE_SECURITY
    _reader(out.getvalue())  # it must open now
    return [out.getvalue()]


def letters(files: list[bytes], _o: dict[str, Any]) -> dict[str, Any]:
    """Each page's letters with the place of each as shares of the page, and whether words may hide in a picture or a form."""
    import ctypes

    import pypdfium2.raw as raw

    book, out = _pdfium(files[0]), []
    for i in range(min(len(book), MAX_PAGES)):
        page = book[i]
        got = page.get_textpage()
        text, places = [], []
        a, b, c, d = (ctypes.c_double() for _ in range(4))
        x, y = ctypes.c_int(), ctypes.c_int()

        def spot(px: float, py: float, page: Any = page, x: Any = x, y: Any = y) -> tuple[float, float]:
            raw.FPDF_PageToDevice(page, 0, 0, 20000, 20000, 0, px, py, x, y)  # knows about turned and cut pages
            return x.value / 20000, y.value / 20000

        for k in range(min(got.count_chars(), 60_000)):
            code = raw.FPDFText_GetUnicode(got, k)
            text.append(chr(code) if code and not 0xD800 <= code <= 0xDFFF else " ")
            if not raw.FPDFText_GetCharBox(got, k, a, b, c, d) or a.value == b.value or d.value - c.value < 0.4:  # a space has no height
                loose = raw.FS_RECTF()  # nor have the unseen letters over a scan, but they have a place
                if text[-1].isspace() or not raw.FPDFText_GetLooseCharBox(got, k, loose) or loose.left == loose.right:
                    places.append(None)
                    continue
                a.value, b.value, c.value, d.value = loose.left, loose.right, loose.bottom, loose.top
            (x0, y0), (x1, y1) = spot(a.value, d.value), spot(b.value, c.value)
            places.append([min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)])
        w, h = page.get_size()
        hides = raw.FPDFPage_GetAnnotCount(page) > 0
        for thing in page.get_objects(max_depth=4):
            if thing.type == raw.FPDF_PAGEOBJ_IMAGE:
                try:
                    p, q, r, s = thing.get_bounds()
                    hides = hides or (r - p) * (s - q) > 0.02 * w * h
                except Exception:  # noqa: BLE001 - it has no size that can be read, so it is looked at
                    hides = True
        out.append({"text": "".join(text), "places": places, "hides": bool(hides)})
    return {"pages": out}


def black(files: list[bytes], o: dict[str, Any]) -> list[bytes]:
    """Every page as a picture with black boxes painted into it. Nothing of the old file goes along, so nothing lies under them."""
    from PIL import ImageDraw
    from pypdf import PdfWriter

    data = files[0]
    if not _is_pdf(data):
        got = _flat(_upright(_picture(data))).copy()
        _paint(ImageDraw.Draw(got), got.size, o["boxes"][0])
        got.info.clear()
        if o.get("to") == "png":
            buf = io.BytesIO()
            got.save(buf, "PNG", optimize=True)
            return [buf.getvalue()]
        return [_jpg(got, 90)]
    book, writer = _with_forms(data), PdfWriter()
    for i in range(len(book)):
        got = _drawn(book, i, dpi=170, most=3000)
        _paint(ImageDraw.Draw(got), got.size, o["boxes"][i] if i < len(o["boxes"]) else [])
        w, h = book.get_page_size(i)
        page = writer.add_blank_page(w, h)
        image = _image(writer, _jpg(got, 80), got.size, "/DCTDecode", "/DeviceRGB")
        _draw_over(writer, page, f"{w:.3f} 0 0 {h:.3f} 0 0 cm /NtPage Do".encode(), {"/XObject": {"/NtPage": image}})
    return [_save(writer)]


def _paint(draw: Any, size: tuple[int, int], boxes: Iterable[list[float]]) -> None:
    w, h = size
    for x0, y0, x1, y1 in boxes:
        draw.rectangle((math.floor(x0 * w), math.floor(y0 * h), math.ceil(x1 * w), math.ceil(y1 * h)), fill="black")


class _Unseen:
    """Letters without a shape, so that words can lie over a picture of words and be found and copied. Any language."""

    def __init__(self, writer: Any) -> None:
        self.writer = writer
        self.fonts: list[list[str]] = [[]]
        self.of: dict[str, tuple[int, int]] = {}

    @staticmethod
    def wide(c: str) -> int:
        return 1000 if ord(c) >= 0x2E80 else 500

    def line(self, text: str, x: float, y: float, w: float, h: float) -> str:
        """One piece of text, as wide as the piece in the picture."""
        size = max(h * 0.8, 1.0)
        parts, now, run = [], -1, ""
        for c in text:
            if c not in self.of:
                if len(self.fonts[-1]) >= 224:
                    self.fonts.append([])
                self.fonts[-1].append(c)
                self.of[c] = (len(self.fonts) - 1, 31 + len(self.fonts[-1]))
            font, code = self.of[c]
            if font != now:
                parts += [f"<{run}> Tj"] if run else []
                parts, run, now = [*parts, f"/NtUn{font} {size:.2f} Tf"], "", font
            run += f"{code:02x}"
        natural = sum(map(self.wide, text)) / 1000 * size
        return f"BT 3 Tr {100 * w / max(natural, 0.1):.1f} Tz 1 0 0 1 {x:.2f} {y:.2f} Tm {' '.join(parts)} <{run}> Tj ET"

    def made(self) -> dict[str, Any]:
        from pypdf.generic import (
            ArrayObject,
            DecodedStreamObject,
            DictionaryObject,
            FloatObject,
            NameObject,
            NumberObject,
        )

        out = {}
        for n, chars in enumerate(self.fonts):
            maps, shapes, names = DecodedStreamObject(), DictionaryObject(), ArrayObject([NumberObject(32)])
            rows = "\n".join(f"<{32 + i:02x}> <{c.encode('utf-16-be').hex()}>" for i, c in enumerate(chars))
            blocks = "\n".join(f"{len(b)} beginbfchar\n" + "\n".join(b) + "\nendbfchar" for b in (rows.split("\n")[i : i + 100] for i in range(0, len(chars), 100)))
            maps.set_data(
                b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /NtUn def /CMapType 2 def\n"
                b"1 begincodespacerange <00> <ff> endcodespacerange\n" + blocks.encode() + b"\nendcmap CMapName currentdict /CMap defineresource pop end end"
            )
            for wide in {self.wide(c) for c in chars}:
                shape = DecodedStreamObject()
                shape.set_data(f"{wide} 0 d0".encode())
                shapes[NameObject(f"/w{wide}")] = self.writer._add_object(shape)
            names += [NameObject(f"/w{self.wide(c)}") for c in chars]
            font = DictionaryObject({
                NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type3"),
                NameObject("/FontBBox"): ArrayObject(map(NumberObject, (0, -200, 1000, 900))), NameObject("/FontMatrix"): ArrayObject(map(FloatObject, (0.001, 0, 0, 0.001, 0, 0))),
                NameObject("/CharProcs"): shapes, NameObject("/Encoding"): DictionaryObject({NameObject("/Type"): NameObject("/Encoding"), NameObject("/Differences"): names}),
                NameObject("/FirstChar"): NumberObject(32), NameObject("/LastChar"): NumberObject(31 + len(chars)), NameObject("/Widths"): ArrayObject(NumberObject(self.wide(c)) for c in chars),
                NameObject("/ToUnicode"): self.writer._add_object(maps.flate_encode()), NameObject("/Resources"): DictionaryObject(),
            })  # fmt: skip
            out[f"/NtUn{n}"] = self.writer._add_object(font)
        return out


def search(files: list[bytes], o: dict[str, Any]) -> list[bytes]:
    """The same pages with the words that were read laid over them unseen. ``words``: page -> [x0, y0, x1, y1, text] as shares of it."""
    from pypdf import PdfWriter

    if _is_pdf(files[0]):
        writer = _all_of(files[0])
        inside = {i: (0.0, 0.0, 1.0, 1.0) for i in range(len(writer.pages))}
    else:
        writer = PdfWriter()
        inside = {0: _picture_page(writer, files[0])[1]}
    unseen, lines = _Unseen(writer), {}
    for key, words in o["words"].items():
        i = int(key) - 1
        page = writer.pages[i]
        w, h, _ = _view(page)
        a, b, c, d = inside[i]
        lines[i] = "\n".join(
            unseen.line(t, (a + x0 * (c - a)) * w, h - (b + (y1 - 0.2 * (y1 - y0)) * (d - b)) * h, (x1 - x0) * (c - a) * w, (y1 - y0) * (d - b) * h) for x0, y0, x1, y1, t in words if t.strip()
        )
    fonts = unseen.made()
    for i, content in lines.items():
        _draw_over(writer, writer.pages[i], content.encode(), {"/Font": fonts})
    return [_save(writer)]


def picture(files: list[bytes], o: dict[str, Any]) -> list[bytes]:
    """Turn, make smaller, change the kind. The notes in the picture do not go along."""
    got = _picture(files[0])
    was, to = _kind(files[0]), o["to"]
    got = _upright(got)
    icc = got.info.get("icc_profile")
    if o["turn"]:
        got = got.rotate(-o["turn"], expand=True)
    if o["side"]:
        got.thumbnail((o["side"], o["side"]))
    if to == "jpg":
        got.info = {k: v for k, v in got.info.items() if k in {"icc_profile", "transparency"}}
        return [_jpg(got, o["quality"])]
    if got.mode not in {"RGB", "RGBA", "L", "LA", "P"}:
        got = _flat(got)
    got.info = {k: v for k, v in got.info.items() if k == "transparency"}
    buf = io.BytesIO()
    more = {"icc_profile": icc} if icc and got.mode in {"RGB", "RGBA"} else {}
    if to == "png":
        got.save(buf, "PNG", optimize=True, **more)
    else:
        got.save(buf, "WEBP", **({"lossless": True} if was == "png" and not o["side"] else {"quality": o["quality"]}), **more)
    return [buf.getvalue()]


def bare(files: list[bytes], _o: dict[str, Any]) -> list[bytes]:
    kind = _kind(files[0])
    if not kind:
        raise Wrong("This works for JPG, PNG and WebP pictures. Change it to JPG first.")
    _picture(files[0])
    made = _bare(files[0], kind)
    _picture(made)
    return [made]


JOBS: dict[str, Callable[[list[bytes], dict[str, Any]], Any]] = {
    f.__name__: f for f in (about, render, arrange, split, numbers, stamp, smaller, pictures, unlock, letters, black, search, picture, bare)
}  # type: ignore[attr-defined]


def _main() -> tuple[dict[str, Any], list[bytes]]:
    import logging
    import warnings

    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    except (ImportError, ValueError, OSError):
        pass  # Windows has no such limit; the time limit still holds
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    job = json.loads(sys.stdin.buffer.readline())
    files = [sys.stdin.buffer.read(n) for n in job["sizes"]]
    try:
        got = JOBS[job["do"]](files, job["with"])
    except Wrong as exc:
        return {"error": str(exc)}, []
    except ImportError:
        return {"error": "This computer is missing a part that this tool needs."}, []
    return ({"answer": got}, []) if isinstance(got, dict) else ({}, got)


if __name__ == "__main__":
    real, sys.stdout = sys.stdout, sys.stderr  # a library that prints must not spoil the answer
    try:
        head, made = _main()
    except Exception:  # any damage inside the file ends here, as a sentence
        head, made = {"error": DAMAGED}, []
    real.buffer.write(json.dumps({**head, "sizes": [len(m) for m in made]}).encode() + b"\n")
    for one in made:
        real.buffer.write(one)
