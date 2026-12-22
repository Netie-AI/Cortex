"""Read one mail from its bytes: who, when, the words, the files, and a page that is safe to show.

Nothing here connects to anything. A mail is written by a stranger, so:

* a broken header, letter set or part gives what can be read and a note, never an exception;
* HTML is rebuilt from a closed list of tags, attributes and style rules. What is not on the list
  is gone: scripts, forms, frames, outside style sheets, ``url()``, anything placed on top of other things;
* an outside picture is a gap until the person asks for it, and a one-dot picture is never fetched;
* a link keeps its number, not its target. The page of that number shows the real address first;
* words the reader cannot see (no size, no contrast, ``display:none``) are left out of the text too,
  so a helper never reads something the person did not see.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import html
import re
import struct
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import timezone
from email import message_from_bytes
from email.message import Message
from email.policy import compat32
from email.utils import getaddresses, parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlsplit

MAX_PARTS = 300
MAX_DEPTH = 25
MAX_HTML = 2_000_000
MAX_TEXT = 200_000
MAX_TAG_DEPTH = 120
MAX_LINKS = 500
MAX_INLINE = 3 * 1024 * 1024
PICTURES = {"image/png", "image/jpeg", "image/gif", "image/webp"}

ADDRESS = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+")
_BIDI = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\ufeff]")
_WORD = re.compile(r"=\?([^?\s]{1,40})\?([bBqQ])\?([^?]*)\?=")
_CODECS = {
    "gb2312": "gb18030", "gbk": "gb18030", "x-gbk": "gb18030", "cp936": "gb18030", "gb_2312-80": "gb18030", "euc-cn": "gb18030",
    "big5": "big5hkscs", "big5-hkscs": "big5hkscs", "cp950": "big5hkscs", "x-x-big5": "big5hkscs",
    "ks_c_5601-1987": "cp949", "euc-kr": "cp949", "shift_jis": "cp932", "unicode-1-1-utf-7": "utf-7", "utf8": "utf-8",
}  # fmt: skip
#: Declared far more often than it is true.
_LOOSE = {"", "us-ascii", "ascii", "iso-8859-1", "latin1", "latin-1", "windows-1252", "cp1252", "unknown-8bit", "x-unknown", "default"}
#: The commonest signs in each kind of Chinese. Read with the wrong table, a text has almost none of them.
_COMMON = set("\u7684\u4e00\u662f\u4e0d\u4e86\u4eba\u6211\u5728\u6709\u4ed6\u8fd9\u4e2d\u5927\u6765\u4e0a\u4eec\u5230\u8bf4\u65f6\u8981\u5c31\u51fa\u4f1a\u53ef\u4e5f\u4f60\u5bf9\u751f\u80fd\u800c\u5b50\u90a3\u5f97\u4e8e\u7740\u4e0b\u81ea\u4e4b\u5e74\u8fc7\u53d1\u540e\u8bf7\u8c22\u60a8\u597d\u8d27\u5355\u4ef7\u6570\u91cf\u8ba2\u6b3e\u4ed8\u516c\u53f8" "\u9019\u70ba\u500b\u5011\u8aaa\u6642\u6703\u5c0d\u904e\u767c\u5f8c\u8acb\u8b1d\u8ca8\u55ae\u50f9\u6578\u8a02\u570b")


def guess(data: bytes) -> tuple[str, str]:
    """``(text, codec)`` for bytes that do not say, or say wrongly, which letters they hold."""
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    best, found = 0.0, ("", "")
    for codec in ("gb18030", "big5hkscs"):
        try:
            text = data.decode(codec)
        except UnicodeDecodeError:
            continue
        far = [c for c in text if ord(c) > 127]
        score = sum(c in _COMMON for c in far) / max(1, len(far))
        if score > best:
            best, found = score, (text, codec)
    if best >= 0.08:
        return found
    return data.decode("cp1252", "replace"), "cp1252"


def letters(data: bytes, charset: str) -> str:
    name = charset.strip().strip("\"'").lower()
    if name not in _LOOSE:
        codec = _CODECS.get(name, name)
        try:
            return data.decode(codec)
        except (LookupError, ValueError):
            pass
        text, _ = guess(data)
        if "\ufffd" not in text and codec not in {"gb18030", "big5hkscs"}:
            return text
        try:
            return data.decode(codec, "replace")
        except (LookupError, ValueError):
            return text
    return guess(data)[0]


def line(value: Any, limit: int = 400) -> str:
    """One line with nothing hidden in it: no control letters, no letters that turn the writing round."""
    text = " ".join(_CONTROL.sub(" ", _BIDI.sub("", str(value or ""))).split())
    text = text.encode("utf-8", "replace").decode("utf-8")
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def lines(value: str, limit: int = MAX_TEXT) -> str:
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL.sub(" ", _BIDI.sub("", text)).encode("utf-8", "replace").decode("utf-8")
    text = "\n".join(re.sub(r"[ \t\u00a0]+$", "", x) for x in text.split("\n"))
    text = re.sub(r"\n{4,}", "\n\n\n", text).strip("\n")
    return text if len(text) <= limit else text[:limit] + "\n(The rest is not shown here.)"


def words(raw: Any) -> str:
    """A header with its coded words read. Neighbours in the same letters are joined first: a sign can be cut in two."""
    text = str(raw or "")
    if any("\udc80" <= c <= "\udcff" for c in text):
        text = guess(text.encode("utf-8", "surrogateescape"))[0]
    out: list[str] = []
    held, held_in, at = b"", "", 0
    for m in _WORD.finditer(text):
        between = text[at : m.start()]
        charset = m[1].split("*")[0].lower()
        try:
            data = (
                base64.b64decode(re.sub(r"[^A-Za-z0-9+/]", "", m[3]) + "===")
                if m[2] in "bB"
                else binascii.a2b_qp(m[3].replace("_", " ").encode("ascii", "replace"), header=False)
            )
        except (binascii.Error, ValueError):
            data = m[3].encode("utf-8", "replace")
        if held_in and between.strip() == "" and charset == held_in:
            held += data
        else:
            if held_in:
                out.append(letters(held, held_in))
                between = "" if between.strip() == "" else between
            out.append(between)
            held, held_in = data, charset
        at = m.end()
    if held_in:
        out.append(letters(held, held_in))
    out.append(text[at:])
    return line("".join(out), 2000)


@dataclass
class File:
    n: str
    name: str
    type: str
    size: int
    cid: str = ""
    inline: bool = False


@dataclass
class Mail:
    mid: str = ""
    refs: list[str] = field(default_factory=list)
    subject: str = ""
    sender: tuple[str, str] = ("", "")
    reply_to: list[tuple[str, str]] = field(default_factory=list)
    to: list[tuple[str, str]] = field(default_factory=list)
    cc: list[tuple[str, str]] = field(default_factory=list)
    at: str = ""
    text: str = ""
    #: What this person wrote, without the older mail under it.
    new: str = ""
    html: str = ""
    files: list[File] = field(default_factory=list)
    bulk: bool = False
    auto: bool = False
    problems: list[str] = field(default_factory=list)
    #: The lines mail servers added: ``received`` and ``authentication-results``, the topmost first.
    trace: dict[str, list[str]] = field(default_factory=dict)
    #: What the person's own mail server said was wrong with the sender. Filled in by ``mail.py``, which knows the server.
    auth: str = ""


def _people(values: list[str]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for value in values:
        if any("\udc80" <= c <= "\udcff" for c in value):
            value = guess(value.encode("utf-8", "surrogateescape"))[0]
        value = " ".join(value.split())
        try:
            found = [(n, a) for n, a in getaddresses([value]) if a]
        except (ValueError, TypeError, IndexError):
            found = []
        if not found:  # a form the standard reader refuses: take what is clearly an address
            found = [("", a) for a in ADDRESS.findall(value)] or [(value, "")]
        for name, address in found:
            address = line(address, 254)
            out.append((words(name).strip("\"' ")[:200], address if ADDRESS.fullmatch(address) else ""))
    return [p for p in out if any(p)][:300]


def _when(value: str) -> str:
    try:
        at = parsedate_to_datetime(line(value, 200))
        at = at.replace(tzinfo=timezone.utc) if at.tzinfo is None else at.astimezone(timezone.utc)
        return at.isoformat(timespec="seconds") if 1990 <= at.year <= 2100 else ""
    except (ValueError, TypeError, IndexError, OverflowError):
        return ""


def ids(value: str) -> list[str]:
    return [m.strip()[:300] for m in re.findall(r"<([^<>\s]{1,400})>", str(value or ""))]


def _heads(msg: Message) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for name, value in msg.raw_items():
        out.setdefault(str(name).lower(), []).append(str(value))
    return out


def _leaves(msg: Message, depth: int = 0) -> Iterator[Message]:
    kind = msg.get_content_type()
    payload = msg.get_payload()
    if msg.is_multipart() and kind != "message/rfc822" and isinstance(payload, list) and depth < MAX_DEPTH:
        for part in payload:
            if isinstance(part, Message):
                yield from _leaves(part, depth + 1)
    else:
        yield msg


def _filename(part: Message) -> str:
    try:
        name = part.get_filename() or ""
    except Exception:  # noqa: BLE001 - a broken name is no name
        name = ""
    name = words(name).replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", name).strip(". ")
    return name[-150:]


def _payload(part: Message) -> bytes:
    if part.get_content_type() == "message/rfc822":
        inner = part.get_payload()
        return inner[0].as_bytes() if isinstance(inner, list) and inner and isinstance(inner[0], Message) else b""
    try:
        data = part.get_payload(decode=True)
    except Exception:  # noqa: BLE001 - e.g. a uuencoded part cut in half
        data = b""
    return data if isinstance(data, bytes) else b""


def _parts(raw: bytes) -> tuple[Message, list[tuple[str, Message, bytes]], bool]:
    msg = message_from_bytes(raw, policy=compat32)
    out: list[tuple[str, Message, bytes]] = []
    for n, part in enumerate(_leaves(msg)):
        if n >= MAX_PARTS:
            return msg, out, True
        out.append((str(n), part, _payload(part)))
    return msg, out, False


def _charset(part: Message) -> str:
    try:
        return str(part.get_param("charset") or "")
    except Exception:  # noqa: BLE001
        return ""


def _is_words(part: Message) -> bool:
    kind = part.get_content_type()
    if kind not in {"text/plain", "text/html"}:
        return False
    return part.get_content_disposition() != "attachment" and not _filename(part)


_ENDINGS = {"text/calendar": "invite.ics", "message/rfc822": "mail.eml", "application/pdf": "file.pdf", "image/png": "picture.png",
            "image/jpeg": "picture.jpg", "image/gif": "picture.gif", "text/csv": "file.csv", "message/delivery-status": "report.txt"}  # fmt: skip


def read(raw: bytes, *, whole: bool = True) -> Mail:
    """Everything the list, the thread and the rules need. ``whole`` is False when only the first part was read."""
    msg, parts, more = _parts(raw)
    head = _heads(msg)

    def first(name: str) -> str:
        return head.get(name, [""])[0]

    out = Mail(subject=words(first("subject")), at=_when(first("date")))
    out.mid = (ids(first("message-id")) or [""])[0]
    out.refs = list(dict.fromkeys([*ids(" ".join(head.get("references", [])))[-40:], *ids(first("in-reply-to"))[:3]]))
    out.sender = (_people(head.get("from", [])[:1]) or _people(head.get("sender", [])[:1]) or [("", "")])[0]
    out.reply_to = _people(head.get("reply-to", []))[:10]
    out.to, out.cc = _people(head.get("to", [])), _people(head.get("cc", []))
    out.bulk = bool(head.get("list-unsubscribe") or head.get("list-id")) or first("precedence").strip().lower() in {"bulk", "list", "junk"}
    out.auto = first("auto-submitted").strip().lower() not in {"", "no"} or bool(head.get("x-autoreply") or head.get("x-auto-response-suppress") and not out.bulk and head.get("x-failed-recipients"))
    out.trace = {k: [line(v, 2000) for v in head.get(k, [])[:6]] for k in ("received", "authentication-results")}
    plain: list[str] = []
    rich: list[str] = []
    for n, part, data in parts:
        kind = part.get_content_type()
        if _is_words(part):
            (rich if kind == "text/html" else plain).append(letters(data, _charset(part)))
            continue
        name = _filename(part)
        cid = (ids(str(part.get("content-id") or "")) or [""])[0]
        if kind.lower() in {"application/ms-tnef", "application/vnd.ms-tnef"} or name.lower() == "winmail.dat":
            inside = tnef(data)
            for k, (inner, blob) in enumerate(inside):
                out.files.append(File(f"{n}.{k}", inner, "application/octet-stream", len(blob)))
            out.problems.append(
                f"Outlook packed {len(inside)} of these files into one (winmail.dat). They were taken out of it."
                if inside
                else "Part of this mail is in a form only Outlook can open (winmail.dat). Ask them to send it again as plain or HTML mail."
            )
            if not inside:
                out.files.append(File(n, name or "winmail.dat", kind, len(data)))
            continue
        inline = bool(cid) and kind in PICTURES and part.get_content_disposition() != "attachment"
        out.files.append(File(n, name or _ENDINGS.get(kind, "file"), kind, len(data), cid, inline))
    out.html = "\n<hr>\n".join(r for r in rich if r.strip())[:MAX_HTML]
    if out.html:
        shown = clean_html(out.html)
        out.text, out.new = lines(shown.text), lines(shown.new)
        if shown.hidden:
            out.problems.append("Some words in this mail were hidden from the reader. They were left out.")
    if not out.text.strip() and plain:
        out.html = "" if not out.text.strip() and not rich_only_pictures(out) else out.html
        out.text = lines("\n\n".join(plain))
        out.new = split_quote(out.text)[0]
    if not whole:
        out.problems.append("This mail is very big. Only its first part was read, so files at its end are not listed.")
    if more:
        out.problems.append("This mail has too many parts. The first 300 were read.")
    if not out.at:
        out.problems.append("The date in this mail could not be read.")
    if msg.defects and any("Boundary" in type(d).__name__ or "Multipart" in type(d).__name__ for d in msg.defects) and whole:
        out.problems.append("This mail is damaged. What could be read is shown.")
    return out


def rich_only_pictures(mail: Mail) -> bool:
    return bool(re.search(r"<img\b", mail.html, re.I))


def file_bytes(raw: bytes, n: str) -> tuple[str, str, bytes] | None:
    """``(name, type, bytes)`` of one file in the mail."""
    outer, _, inner = str(n).partition(".")
    for at, part, data in _parts(raw)[1]:
        if at != outer:
            continue
        if inner:
            found = tnef(data)
            return (found[int(inner)][0], "application/octet-stream", found[int(inner)][1]) if inner.isdigit() and int(inner) < len(found) else None
        kind = part.get_content_type()
        return (_filename(part) or _ENDINGS.get(kind, "file"), kind, data)
    return None


def tnef(data: bytes) -> list[tuple[str, bytes]]:
    """The files inside a ``winmail.dat``: a list of marked blocks, of which three matter."""
    if len(data) < 6 or struct.unpack_from("<I", data)[0] != 0x223E9F78:
        return []
    out: list[tuple[str, bytes]] = []
    at, name, long_name, body = 6, "", "", b""

    def keep() -> None:
        if body:
            out.append((line(long_name or name or f"file {len(out) + 1}", 150).replace("/", "_").replace("\\", "_"), body))

    while at + 9 <= len(data) and len(out) < 100:
        mark, size = struct.unpack_from("<II", data, at + 1)
        block = data[at + 9 : at + 9 + size]
        if len(block) < size:
            break
        kind = mark & 0xFFFF
        if kind == 0x9002:  # a new file starts
            keep()
            name, long_name, body = "", "", b""
        elif kind == 0x8010:
            name = guess(block.split(b"\0")[0])[0]
        elif kind == 0x800F:
            body = block
        elif kind == 0x9005:  # its properties. 0x3707 is the long name, as wide or as plain letters
            for tag, codec in ((b"\x1f\x00\x07\x37", "utf-16-le"), (b"\x1e\x00\x07\x37", "")):
                i = block.find(tag)
                if i >= 0 and i + 12 <= len(block):
                    length = struct.unpack_from("<I", block, i + 8)[0]
                    piece = block[i + 12 : i + 12 + min(length, 1000)]
                    long_name = piece.decode(codec, "replace").split("\0")[0] if codec else guess(piece.split(b"\0")[0])[0]
                    break
        at += 9 + size + 2
    keep()
    return out


def split_mbox(data: bytes) -> list[bytes]:
    starts = [m.start() for m in re.finditer(rb"(?:\A|(?<=\n\n)|(?<=\n\r\n))From [^\r\n]*\r?\n", data)]
    parts = [data[a:b].split(b"\n", 1)[1] for a, b in zip(starts, [*starts[1:], len(data)], strict=True)]
    return [re.sub(rb"(?m)^>(>*From )", rb"\1", p) for p in parts]


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


# -- the older mail under a reply ---------------------------------------------------------------

_MARKS = [
    re.compile(r"^[ \t]*-{2,}\s*(?:Original Message|Forwarded message|Mesej Asal|Pesan Asli|\u539f\u59cb\u90ae\u4ef6|\u539f\u59cb\u4fe1\u4ef6|\u539f\u59cb\u90f5\u4ef6|\u8f6c\u53d1\u90ae\u4ef6\u4fe1\u606f)\s*-{2,}", re.I | re.M),
    re.compile(r"^[ \t]*(?:On|Pada)\b[^\n]{4,200}(?:\n[^\n]{0,120})?\b(?:wrote|menulis|tulis)\s*:[ \t]*$", re.I | re.M),
    re.compile(r"^[ \t]*[^\n]{0,160}(?:\u5199\u9053|\u5beb\u9053)\s*[:\uff1a][ \t]*$", re.M),
    re.compile(r"^[ \t]*(?:From|Dari)\s*:[^\n]+\n(?:[^\n]{0,200}\n){0,2}[ \t]*(?:Sent|Date|Dihantar|Tarikh|To)\s*:", re.I | re.M),
    re.compile(r"^[ \t]*(?:\u53d1\u4ef6\u4eba|\u5bc4\u4ef6\u8005)\s*[:\uff1a][^\n]*\n", re.M),
    re.compile(r"^_{20,}[ \t]*$", re.M),
]


def split_quote(text: str) -> tuple[str, str]:
    """``(new, older)``. Words written between quoted lines count as new."""
    cut = min((m.start() for p in _MARKS if (m := p.search(text))), default=len(text))
    new, old = text[:cut], text[cut:]
    below = old.split("\n")[1:]
    if any(x.lstrip().startswith(">") for x in below):
        answers = [x for x in below if x.strip() and not x.lstrip().startswith(">")]
        if answers and not any(p.search("\n".join(answers)) for p in _MARKS):
            new = new + "\n" + "\n".join(x for x in below if not x.lstrip().startswith(">"))
    new = "\n".join(x for x in new.split("\n") if not x.lstrip().startswith(">"))
    return new.strip(), old.strip() if new.strip() else text


# -- HTML ------------------------------------------------------------------------------------------

_BLOCK = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "dl", "dt", "dd", "blockquote", "pre", "table", "tr", "center", "hr", "address", "section", "article", "header", "footer", "main"}
_KEEP = {"p", "div", "span", "b", "strong", "i", "em", "u", "s", "sub", "sup", "small", "big", "font", "center", "h1", "h2", "h3", "h4", "h5", "h6",
         "ul", "ol", "li", "dl", "dt", "dd", "blockquote", "pre", "code", "table", "thead", "tbody", "tfoot", "tr", "td", "th", "caption"}  # fmt: skip
_VOID = {"br", "hr", "img", "wbr", "input", "meta", "link", "base", "col", "source", "track", "area", "embed", "param", "keygen"}
#: These go with everything inside them.
_DROP = {"script", "style", "head", "title", "noscript", "template", "iframe", "frame", "frameset", "noframes", "object", "applet", "svg", "math", "audio",
         "video", "canvas", "select", "textarea", "button", "datalist", "dialog", "map", "xmp", "plaintext", "listing", "noembed", "portal", "slot"}  # fmt: skip
_NUMBER = re.compile(r"\d{1,4}(?:\.\d+)?%?")
_COLOR = re.compile(r"#[0-9a-f]{3,8}|[a-z]{3,20}|rgba?\([\d\s.,%/]{5,40}\)|hsla?\([\d\s.,%/a-z]{5,40}\)", re.I)
_VALUE = re.compile(r"[\w\s#%.,+-]{1,120}")
_ATTRS = {
    "width": _NUMBER, "height": _NUMBER, "border": re.compile(r"\d{1,2}"), "cellpadding": re.compile(r"\d{1,2}"), "cellspacing": re.compile(r"\d{1,2}"),
    "colspan": re.compile(r"\d{1,2}"), "rowspan": re.compile(r"\d{1,3}"), "align": re.compile(r"left|right|center|justify", re.I),
    "valign": re.compile(r"top|middle|bottom|baseline", re.I), "bgcolor": _COLOR, "color": _COLOR, "size": re.compile(r"[+-]?[1-7]"),
    "dir": re.compile(r"ltr|rtl|auto", re.I), "start": re.compile(r"\d{1,5}"),
}  # fmt: skip
_STYLES = {
    "color", "background-color", "background", "font-size", "font-weight", "font-style", "text-align", "text-decoration", "line-height", "vertical-align",
    "letter-spacing", "white-space", "width", "max-width", "min-width", "border-collapse", "border-spacing", "border-radius", "list-style-type", "text-transform",
}  # fmt: skip
_BOXES = re.compile(r"(?:padding|margin|border)(?:-(?:top|right|bottom|left))?(?:-(?:width|style|color))?")
_LOOKS = {"color", "background-color", "background", "font-size", "line-height", "letter-spacing", "white-space"}
_NAMED = {"white": (255, 255, 255), "black": (0, 0, 0), "red": (255, 0, 0), "transparent": None, "snow": (255, 250, 250), "ivory": (255, 255, 240), "whitesmoke": (245, 245, 245)}
_QUOTES = re.compile(r"\b(?:gmail_quote|yahoo_quoted|moz-cite-prefix|protonmail_quote|zmail_extra|OutlookMessageHeader)\b")
_QUOTE_IDS = re.compile(r"(?:x_)*(?:divRplyFwdMsg|appendonsend|isForwardContent|isReplyContent|mail-editor-reference-message-container)")


@dataclass
class Clean:
    html: str = ""
    text: str = ""
    new: str = ""
    links: list[str] = field(default_factory=list)
    pictures: int = 0
    trackers: int = 0
    hidden: bool = False
    #: No own colours or tables: shown in the app's own letters, also in the dark.
    simple: bool = True


def styles(raw: str) -> dict[str, str]:
    """The style rules that are left after everything clever is dropped."""
    out: dict[str, str] = {}
    if "/*" in raw or "\\" in raw or "@" in raw or len(raw) > 20_000:
        return out
    for rule in raw.split(";")[:80]:
        name, _, value = rule.partition(":")
        name, value = name.strip().lower(), re.sub(r"!\s*important", "", value, flags=re.I).strip()
        if name in {"display", "visibility", "opacity", "max-height", "height", "mso-hide", "overflow", "text-indent", "position", "left", "top"}:
            out["?" + name] = value.lower()[:60]  # looked at to find hidden words, never written out
            continue
        if name not in _STYLES and not _BOXES.fullmatch(name):
            continue
        if name == "background":
            found = re.match(rf"(?:{_COLOR.pattern})(?![\w(-])", value, re.I)
            name, value = "background-color", found[0] if found else ""
        plain = _VALUE.fullmatch(value) or (name.endswith("color") or name.startswith("border")) and re.fullmatch(r"[\w\s#%.,+-]*(?:rgba?|hsla?)\([\d\s.,%/a-z]+\)[\w\s]*", value, re.I)
        if not value or not plain:
            continue
        if name.startswith("margin") and "-" in value:
            continue
        out[name] = value
    return out


def _rgb(value: str) -> tuple[int, int, int] | None:
    text = value.strip().lower()
    if text in _NAMED:
        return _NAMED[text]
    if found := re.fullmatch(r"#([0-9a-f]{3})[0-9a-f]?|#([0-9a-f]{6})(?:[0-9a-f]{2})?", text):
        code = found[2] or "".join(c * 2 for c in found[1])
        return int(code[:2], 16), int(code[2:4], 16), int(code[4:6], 16)
    if found := re.fullmatch(r"rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+).*\)", text):
        return min(int(found[1]), 255), min(int(found[2]), 255), min(int(found[3]), 255)
    return None


def _size(value: str) -> float | None:
    found = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(px|pt|em|rem|%)?", value.strip().lower())
    if not found:
        return None
    return float(found[1]) * {"em": 14, "rem": 14, "%": 0.14, "pt": 1.33}.get(found[2] or "px", 1)


def _unseen(rules: dict[str, str], attrs: dict[str, str]) -> bool:
    if "hidden" in attrs or rules.get("?display", "").startswith("none") or rules.get("?visibility") in {"hidden", "collapse"} or rules.get("?mso-hide") == "all":
        return True
    try:
        if "?opacity" in rules and float(rules["?opacity"].rstrip("%")) <= 0.1:
            return True
    except ValueError:
        pass
    size = _size(rules.get("font-size", ""))
    if size is not None and size <= 2:
        return True
    if any((_size(rules.get(k, "")) == 0) for k in ("?max-height", "?height")) and rules.get("?overflow") == "hidden":
        return True
    far = [_size(rules.get(k, "")) for k in ("?text-indent", "?left", "?top")]
    return any(v is not None and v <= -200 for v in far)


class _Cleaner(HTMLParser):
    def __init__(self, simple: bool, cids: dict[str, str], pictures: bool) -> None:
        super().__init__(convert_charrefs=True)
        self.out = Clean(simple=simple)
        self.made: list[str] = []
        self.said: list[str] = []
        self.fresh: list[str] = []
        self.cids, self.load = cids, pictures
        # (tag as written, closing text, dropped with its content, paper colour, ink colour, in quote)
        self.stack: list[tuple[str, str, bool, Any, Any, bool]] = []
        self.link: tuple[int, int, str] | None = None

    # .. what is on now

    def _now(self) -> tuple[bool, Any, Any, bool]:
        if not self.stack:
            return False, (255, 255, 255), (0, 0, 0), False
        _, _, gone, paper, ink, quote = self.stack[-1]
        return gone, paper, ink, quote

    def _say(self, text: str) -> None:
        self.said.append(text)
        if not self._now()[3]:
            self.fresh.append(text)

    # .. the parser's calls

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._start(tag, attrs, tag in _VOID)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._start(tag, attrs, True if tag in _VOID or tag in _DROP else False)

    def _start(self, tag: str, given: list[tuple[str, str | None]], void: bool) -> None:
        if tag == "body":  # a head that was never closed must not swallow the mail
            while self.stack:
                self._pop()
        gone, paper, ink, quote = self._now()
        attrs = {k: (v or "") for k, v in given}
        if len(self.stack) >= MAX_TAG_DEPTH and not void:
            return
        if gone or tag in _DROP:
            if not void:
                self.stack.append((tag, "", True, paper, ink, quote))
            return
        rules = styles(attrs.get("style", ""))
        if tag == "body":
            rules = {k: v for k, v in rules.items() if k in {"background-color", "color"}}
        if attrs.get("bgcolor") and _COLOR.fullmatch(attrs["bgcolor"].strip()):
            rules.setdefault("background-color", attrs["bgcolor"].strip())
        if attrs.get("color") and _COLOR.fullmatch(attrs["color"].strip()):
            rules.setdefault("color", attrs["color"].strip())
        if _unseen(rules, attrs):
            if not void:
                self.stack.append((tag, "", True, paper, ink, quote))
            elif tag == "img" and re.match(r"\s*https?:", attrs.get("src", ""), re.I):
                self.out.trackers += 1
            return
        paper = _rgb(rules.get("background-color", "")) or paper
        ink = _rgb(rules.get("color", "")) or ink
        if tag in _BLOCK:
            self._say("\n")
        if tag == "br":
            self.made.append("<br>")
            self._say("\n")
            return
        if tag == "hr":
            self.made.append("<hr>")
            return
        if tag == "img":
            self._picture(attrs)
            return
        if void:
            return
        starts = not quote and (
            bool(_QUOTES.search(attrs.get("class", "")) or _QUOTE_IDS.fullmatch(attrs.get("id", "")))
            or (tag == "blockquote" and attrs.get("type", "").lower() == "cite")
        )
        close = ""
        if starts:
            self.made.append('<details class="n-old"><summary>Earlier messages</summary>')
            close, quote = "</details>", True
        if tag == "a":
            self.stack.append((tag, self._link(attrs, rules) + close, False, paper, ink, quote))
            return
        if tag in {"td", "th"}:
            self._say("  ")
        if tag == "li":
            self._say("- ")
        if tag in _KEEP or tag in _BLOCK or tag in {"strike", "del", "ins"}:
            name = tag if tag in _KEEP else "s" if tag in {"strike", "del"} else "u" if tag == "ins" else "div"
            if self.out.simple and name == "font":
                name = "span"
            self.made.append(f"<{name}{self._attributes(name, attrs, rules)}>")
            close = f"</{name}>" + close
        elif tag == "body" and not self.out.simple and rules:
            self.made.append(f"<div{self._attributes('div', {}, rules)}>")
            close = "</div>" + close
        self.stack.append((tag, close, False, paper, ink, quote))

    def _attributes(self, tag: str, attrs: dict[str, str], rules: dict[str, str]) -> str:
        out = []
        for name, value in attrs.items():
            rule = _ATTRS.get(name)
            if rule is None or not rule.fullmatch(value.strip()):
                continue
            if self.out.simple and name in {"bgcolor", "color", "size", "width", "height"}:
                continue
            out.append(f' {name}="{html.escape(value.strip())}"')
        kept = [f"{k}:{v}" for k, v in rules.items() if not k.startswith("?") and not (self.out.simple and k in _LOOKS)]
        if kept:
            out.append(f' style="{html.escape(";".join(kept))}"')
        return "".join(out)

    def _picture(self, attrs: dict[str, str]) -> None:
        src, alt = attrs.get("src", "").strip(), line(attrs.get("alt", ""), 120)
        wide, high = _size(attrs.get("width", "")), _size(attrs.get("height", ""))
        rules = styles(attrs.get("style", ""))
        wide = _size(rules.get("width", "")) if rules.get("width") else wide
        dot = any(v is not None and v <= 2 for v in (wide, high))
        size = "".join(f' {k}="{attrs[k].strip()}"' for k in ("width", "height") if _NUMBER.fullmatch(attrs.get(k, "").strip()))
        if re.match(r"cid:", src, re.I) and src[4:].strip("<>") in self.cids:
            self.made.append(f'<img src="{self.cids[src[4:].strip("<>")]}" alt="{html.escape(alt)}"{size}>')
        elif found := re.match(r"data:(image/(?:png|jpeg|gif|webp));base64,([A-Za-z0-9+/=\s]+)$", src, re.I):
            if len(found[2]) < MAX_INLINE:
                self.made.append(f'<img src="data:{found[1].lower()};base64,{"".join(found[2].split())}" alt="{html.escape(alt)}"{size}>')
        elif re.match(r"https?:", src, re.I):
            if dot:
                self.out.trackers += 1
                return
            self.out.pictures += 1
            if self.load and src.lower().startswith("https:"):
                self.made.append(f'<img src="{html.escape(src)}" alt="{html.escape(alt)}"{size} referrerpolicy="no-referrer">')
            else:
                self.made.append(f'<span class="n-pic">{html.escape(alt or "Picture")}</span>')
        if alt:
            self._say(alt)

    def _link(self, attrs: dict[str, str], rules: dict[str, str]) -> str:
        target = "".join(attrs.get("href", "").split())
        host = ""
        try:
            parts = urlsplit(target)
            host = (parts.hostname or "") if parts.scheme.lower() in {"http", "https"} else ""
        except ValueError:
            pass
        if not host or len(self.out.links) >= MAX_LINKS or len(target) > 4000:
            to = target[7:200] if target.lower().startswith("mailto:") else ""
            self.made.append(f'<span class="n-a" title="{html.escape(to)}">' if to else "<span>")
            return "</span>"
        self.out.links.append(target)
        n = len(self.out.links) - 1
        self.link = (n, len(self.said), host)
        self.made.append(f'<a href="link/{n}" target="_blank" rel="noopener noreferrer nofollow" title="{html.escape(host)}"{self._attributes("a", {}, rules)}>')
        return "</a>"

    def handle_endtag(self, tag: str) -> None:
        at = next((i for i in range(len(self.stack) - 1, -1, -1) if self.stack[i][0] == tag), -1)
        if at < 0 or tag in _VOID:
            return
        while len(self.stack) > at:
            self._pop()

    def _pop(self) -> None:
        tag, close, gone, *_ = self.stack[-1]
        if tag == "a" and close.startswith("</a>") and self.link is not None:
            _, start, host = self.link
            said = "".join(self.said[start:]).strip()
            shown = re.match(r"(?:https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,})(?:[/:?#]|$)", said, re.I)
            self.made.append(close)
            if shown and not _same_site(shown[1], host):
                self.made.append(f'<small class="n-warn"> goes to {html.escape(host)}</small>')
                self._say(f" (goes to {host})")
            self.link = None
        else:
            self.made.append(close)
        self.stack.pop()
        if tag in _BLOCK and not gone:
            self._say("\n")

    def handle_data(self, data: str) -> None:
        gone, paper, ink, _ = self._now()
        if gone:
            if data.strip() and self.stack and not any(s[0] in _DROP for s in self.stack):
                self.out.hidden = True
            return
        data = _CONTROL.sub(" ", _BIDI.sub("", data))
        if data.strip() and paper and ink and sum(abs(a - b) for a, b in zip(paper, ink, strict=True)) < 40:
            self.out.hidden = True
            return
        self.made.append(html.escape(data, quote=False))
        keep = any(s[0] == "pre" for s in self.stack)
        self._say(data if keep else re.sub(r"\s+", " ", data))


def _same_site(a: str, b: str) -> bool:
    a, b = a.lower().removeprefix("www."), b.lower().removeprefix("www.")
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def _tidy(pieces: list[str]) -> str:
    text = "".join(pieces)
    text = "\n".join(re.sub(r"[ \t\u00a0]{2,}", "  ", x).strip() for x in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def clean_html(raw: str, *, cids: dict[str, str] | None = None, pictures: bool = False) -> Clean:
    raw = raw[:MAX_HTML]
    rich = bool(re.search(r"\bbgcolor\s*=|background(?:-color)?\s*:\s*(?!\s*(?:white|#fff(?:fff)?|transparent|none|inherit|initial)\b)|<table[^>]+(?:width|cellpadding)", raw, re.I))
    cleaner = _Cleaner(not rich, cids or {}, pictures)
    try:
        cleaner.feed(raw)
        cleaner.close()
    except (AssertionError, ValueError, RecursionError):  # what was read so far is kept
        pass
    while cleaner.stack:
        cleaner._pop()
    out = cleaner.out
    out.html, out.text = "".join(cleaner.made), _tidy(cleaner.said)
    fresh, _ = split_quote(_tidy(cleaner.fresh))
    out.new = fresh or split_quote(out.text)[0]
    return out


#: For the frame's own page. No script, no form, no frame, no plug-in, no outside style or picture.
def policy(pictures: bool = False) -> str:
    return (
        "default-src 'none'; style-src 'unsafe-inline'; img-src data:" + (" https:" if pictures else "")
        + "; form-action 'none'; base-uri 'none'; frame-ancestors 'self'; "
        "sandbox allow-same-origin allow-popups allow-popups-to-escape-sandbox"
    )


_PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="referrer" content="no-referrer"><meta name="viewport" content="width=device-width"><style>
:root { color-scheme: %(scheme)s; } html { overflow-x: auto; overflow-y: hidden; }
body { margin: 0; padding: %(pad)s; font: 14.5px/1.6 "Segoe UI Variable Text", "Segoe UI", system-ui, -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif; color: %(ink)s; background: %(paper)s; overflow-wrap: anywhere; }
.n-body > :first-child { margin-top: 0; } .n-body > :last-child { margin-bottom: 0; } p { margin: 0 0 12px; } img { max-width: 100%%; height: auto; } table { max-width: 100%%; } td, th { overflow-wrap: break-word; } pre { white-space: pre-wrap; }
a, .n-a { color: %(link)s; text-underline-offset: 3px; } blockquote { margin: 0 0 12px; padding-left: 12px; border-left: 2px solid #8fa39c66; }
.n-pic { display: inline-block; padding: 3px 9px; border: 1px dashed #8fa39c; border-radius: 5px; color: #5b6d67; font: 12px/1.5 system-ui, sans-serif; background: #8fa39c18; }
.n-warn { color: #a02a2a; background: #f9e6e4; border-radius: 3px; padding: 0 4px; font: 600 12px/1.5 system-ui, sans-serif; }
.n-old { margin: 12px 0 0; } .n-old > summary { width: fit-content; padding: 2px 9px; border-radius: 6px; background: #8fa39c26; font-size: 12.5px; cursor: pointer; list-style: none; } .n-old > summary::-webkit-details-marker { display: none; } .n-old[open] > summary { margin-bottom: 10px; }
%(dark)s
</style></head><body><div class="n-body">%(body)s</div></body></html>"""


def page(clean: Clean) -> str:
    """The whole page for the frame. A plain mail wears the app's colours; a designed one stays on white paper."""
    plain = clean.simple
    return _PAGE % {
        "scheme": "light dark" if plain else "light", "pad": "0" if plain else "14px 16px", "ink": "#10201c", "paper": "transparent" if plain else "#fff", "link": "#0d6b5c",
        "dark": "@media (prefers-color-scheme: dark) { body { color: #e6efec; } a, .n-a { color: #5cc9b2; } .n-pic { color: #9fb2ac; } }" if plain else "",
        "body": clean.html,
    }  # fmt: skip


def inline_pictures(raw: bytes) -> dict[str, str]:
    """Pictures that came inside the mail, ready for the frame. They ask nobody for anything."""
    out: dict[str, str] = {}
    room = MAX_INLINE * 3
    for _, part, data in _parts(raw)[1]:
        cid = (ids(str(part.get("content-id") or "")) or [""])[0]
        kind = part.get_content_type()
        if cid and kind in PICTURES and 0 < len(data) <= min(MAX_INLINE, room):
            room -= len(data)
            out[cid] = f"data:{kind};base64,{base64.b64encode(data).decode()}"
    return out
