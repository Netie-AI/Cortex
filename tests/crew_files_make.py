"""Real files for the tests of the page Files, made here byte by byte. Everybody in them is made up."""

from __future__ import annotations

import io
import struct
import zlib
from pathlib import Path
from typing import Any

FORM = [
    ["Delivery form DF-2026-0117", "Seng Huat Hardware Sdn Bhd", "Attn: Ms Lim Mei Ling", "Phone 012-345 6789", "Email mei.lim@senghuat.example", "IC No 900101-14-5678", "Invoice INV-0123456789 of 24/12/2026", "Total RM 1,234.50"],
    ["Terms", "Paid into Maybank account 5141 2345 6789", "Call +60 12-345 6789 before you deliver.", "Quantity 81234567 pcs"],
]  # fmt: skip


def pdf(pages: list[list[str]], *, size: int = 14, box: tuple[int, int] = (595, 842), turn: int = 0) -> bytes:
    """A plain PDF with words in it, one line under the other."""
    parts: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    kids = []
    for lines in pages:
        said = b"".join(b"BT /F1 %d Tf 60 %d Td (%s) Tj ET\n" % (size, box[1] - 70 - 2 * size * n, t.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)").encode("cp1252")) for n, t in enumerate(lines))
        parts.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(said), said))
        parts.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Rotate %d /Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (*box, turn, len(parts)))
        kids.append(b"%d 0 R" % len(parts))
    parts[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(kids), len(kids))
    out, at = b"%PDF-1.7\n", []
    for n, body in enumerate(parts, 1):
        at.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, body)
    table = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(parts) + 1) + b"".join(b"%010d 00000 n \n" % a for a in at)
    return out + b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(parts) + 1, table)


def locked(data: bytes, password: str, owner: str = "") -> bytes:
    from pypdf import PdfWriter

    writer, out = PdfWriter(clone_from=io.BytesIO(data)), io.BytesIO()
    writer.encrypt(password, owner or None, algorithm="AES-256")
    writer.write(out)
    return out.getvalue()


def drawn(lines: list[str], *, size: int = 34, wide: int = 1240, high: int = 1000) -> Any:
    from PIL import Image, ImageDraw, ImageFont

    font = next((ImageFont.truetype(p, size) for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/arial.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf") if Path(p).exists()), None) or ImageFont.load_default(size)
    paper = Image.new("RGB", (wide, high), "white")
    for n, line in enumerate(lines):
        ImageDraw.Draw(paper).text((80, 70 + n * int(size * 2)), line, font=font, fill=(20, 20, 20))
    return paper


def photo(lines: list[str], *, place: bool = False, turn: int = 1, **more: Any) -> bytes:
    """A JPG as a phone makes it: with the place it was taken when ``place``, and with which way is up."""
    from PIL import Image

    picture, exif, out = drawn(lines, **more), Image.Exif(), io.BytesIO()
    picture = picture.transpose({1: None, 3: Image.Transpose.ROTATE_180, 6: Image.Transpose.ROTATE_90, 8: Image.Transpose.ROTATE_270}[turn]) if turn != 1 else picture
    exif[0x0112] = turn
    if place:
        exif[0x010F] = "PhoneMaker"
        exif.get_ifd(0x8825).update({1: "N", 2: (3.0, 8.0, 27.0), 3: "E", 4: (101.0, 41.0, 35.0)})
    picture.save(out, "JPEG", quality=88, exif=exif.tobytes(), comment=b"taken at the warehouse gate" if place else b"")
    return out.getvalue()


def scan(pages: list[list[str]]) -> bytes:
    """A PDF whose pages are pictures of words."""
    out = io.BytesIO()
    first, *rest = [drawn(p, high=1754) for p in pages]
    first.save(out, "PDF", save_all=True, append_images=rest, resolution=150)
    return out.getvalue()


def book(rows: list[list[Any]], title: str = "Sheet1") -> bytes:
    from openpyxl import Workbook

    made, out = Workbook(), io.BytesIO()
    made.active.title = title
    for row in rows:
        made.active.append(row)
    made.save(out)
    return out.getvalue()


def everything_in(data: bytes) -> bytes:
    """All that lies in a PDF, with every packed piece opened: what somebody who looks for a covered word would search."""
    from pypdf import PdfReader
    from pypdf.generic import StreamObject

    reader, out = PdfReader(io.BytesIO(data)), [data]
    for n in range(1, int(reader.trailer["/Size"])):
        try:
            thing = reader.get_object(n)
        except Exception:  # noqa: BLE001 - a number that is not used
            continue
        out.append(repr(thing).encode())
        if isinstance(thing, StreamObject):
            out.append(thing._data)
            try:
                out.append(thing.get_data())
            except Exception:  # noqa: BLE001 - a picture has a way of packing that is not opened here
                pass
    return b"\n".join(out)


def png(size: tuple[int, int] = (40, 30), text: bytes = b"") -> bytes:
    def part(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    raw = b"".join(b"\0" + b"\x20\x90\x70" * size[0] for _ in range(size[1]))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", *size, 8, 2, 0, 0, 0)) + (part(b"tEXt", b"Comment\0" + text) if text else b"") + part(b"IDAT", zlib.compress(raw)) + part(b"IEND", b"")
