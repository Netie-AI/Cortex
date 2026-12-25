"""One old file to words, with every secret and ID number covered, in a process of its own.

``Reader`` is what the rest of Crew uses. It keeps one child running (``python -I past_read.py``), hands it one file at
a time and gets back documents: a title, a date and parts, each part with the name a person would use for the place
("slide 4", "page 2", "under Prices"). The child has a memory limit and a time limit, so a file that is built to
fill the memory or to run for ever costs that file and nothing else, and the app stays quick while thousands are read.

Nothing here writes to the disk. What leaves the child is covered already (``cover``), also names and folders, so what
the parent can keep never held the secret. The readers are ``gather_read``'s; only what they do not give is here: page
and slide numbers, headings, and a whole chat as one document.

``cover`` goes further than ``secret_mask``, because an old file holds what nobody would type today: it also covers
identity and passport numbers, and a card number in any spelling. Bank accounts, phone and invoice numbers stay.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import struct
import subprocess
import sys
import threading
import unicodedata
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from datetime import date
from pathlib import Path
from typing import Any, BinaryIO

if __name__ == "__main__":  # the child: this folder has names like ``queue``, so it must not be on the path
    _here = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != _here]
    sys.path.insert(0, str(_here.parents[1]))

from CortexOS.crew import gather_clean, gather_read, import_chats, secret_mask
from CortexOS.crew.gather_read import ReadError

MAX_FILE = 40 * 1024 * 1024  # one file that is read in one piece
MAX_LETTERS = 2_000_000
MAX_PAGES = 400
PART = 1400  # letters in one part, more or less: what a person reads at a glance
TIME_S = 90.0
MEMORY = 1_500_000_000
SKETCH = 48

ID = "ID number"
#: What each kind is called in a sentence.
KINDS = {secret_mask.KEY: "keys", secret_mask.PASSWORD: "passwords", "code": "codes", secret_mask.CARD: "card numbers", ID: "ID numbers"}
HEAD = "\x02"  # in front of a line that is a heading, until the parts are made

# -- covering ---------------------------------------------------------------------------------------

_ODD_SPACE = re.compile("[\u00a0\u2000-\u200a\u202f\u205f\u3000]")
_NO_WIDTH = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
_WIDE = {
    **{0xFF10 + n: str(n) for n in range(10)}, **{0xFF21 + n: chr(65 + n) for n in range(26)}, **{0xFF41 + n: chr(97 + n) for n in range(26)},
    0xFF0D: "-", 0xFF1A: ":", 0xFF1D: "=",
}  # fmt: skip
_DASH = re.compile("(?<=\\w)[\u2010-\u2015\u2212\u2043\ufe63](?=\\w)")
#: Words before a number that say it is something else.
_OTHER = re.compile(
    r"(?:inv(?:oice)?|invois|order|pesanan|p\.?o\.?|s\.?o\.?|quote|quotation|ref(?:erence)?|rujukan|receipt|resit|acc(?:oun)?t|a/c|akaun|iban|tel|phone|mobile|hp|fax|whatsapp|ssm|sst|gst|vat|uen|"
    r"tracking|awb|consignment|parcel|serial|s/n|imei|batch|lot|sku|barcode|ean|part|model|\u8ba2\u5355|\u53d1\u7968|\u8d26\u53f7|\u7535\u8bdd|\u5355\u53f7)[\s.#:/_\-\w\uff1a]{0,16}$",
    re.I,
)
_ID_WORD = (
    r"(?:(?<![A-Za-z])(?:i\.?c\.?|n\.?r\.?i\.?c\.?|my ?kad|fin|nik|ktp|aadhaar|hkid|identity|identification|kad pengenalan|passport|pasport|paspor|driving licen[cs]e|social security|ssn|birth cert\w*|sijil lahir)(?![A-Za-z])|"
    r"\u8eab\u4efd\u8bc1|\u8eab\u4efd\u8b49|\u62a4\u7167|\u8b77\u7167)"
)
_AFTER_ID = re.compile(
    _ID_WORD + r"(?:\s*(?:card|number|no\.?|nombor|num|id|\u53f7\u7801|\u865f\u78bc|\u53f7))*\s*(?:is|ialah|adalah|\u662f|[:=#(\-])?[\s(]*"
    r"(?P<it>[A-Z]{0,2}\d(?:[ -]?\d){4,18}[A-Z]?|[A-Z]\d{7}[A-Z])(?!\w)", re.I)  # fmt: skip
_MY = re.compile(r"(?<![\w-])(\d{2})(\d{2})(\d{2})([ -]?)(\d{2})\4(\d{4})(?!\w|-\d|\.\d)")
_SG = re.compile(r"(?<![A-Za-z0-9])[STFGM]\d{7}[A-Z](?![A-Za-z0-9])", re.I)
_CN = re.compile(r"(?<!\d)\d{6}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?![\dA-Za-z])")
_FIXED = re.compile(r"(?<![\w-])(?:(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}|\d-\d{4}-\d{5}-\d{2}-\d|[A-Z]{1,2}\d{6}\([0-9A]\))(?![\w-])")
_CARDLIKE = re.compile(r"(?<![\w.+/])\d(?:[ .\-_/]{0,2}\r?\n?[ .\-_/]{0,2}\d){12,18}(?![\w/]|\.\d)")
_CARD_WORD = re.compile(r"(?:card|kad|visa|master ?card|amex|debit|credit|\u5361\u53f7|\u4fe1\u7528\u5361)[^\n]{0,24}$", re.I)
_PLACE = {*range(1, 69), 71, 72, *range(74, 80), *range(82, 94), 98, 99}

_SECRET_HEAD = re.compile(
    r"(?:(?:new|old|temp|user|login|admin|wi-?fi|email|e-mail|system|app|my|the|our|bank|api|secret|access|private|door|alarm|safe|gate|sim|atm)[\s_-]*){0,3}"
    r"(?:pass\s?-?(?:word|code|phrase)|passwd|pwd|pw|kata\s?laluan|kata\s?sandi|pin(?:\s?(?:no\.?|number|code))?|(?:api|secret|access|private)[\s_-]?key|token|cvv2?|cvc|otp|\u5bc6\u7801|\u5bc6\u78bc|\u53e3\u4ee4)s?\s*:?",
    re.I,
)
_ID_HEAD = re.compile(rf"(?:[\w' ]{{0,20}}\s)?{_ID_WORD}[\w\s./()#-]{{0,20}}:?", re.I)
_CARD_HEAD = re.compile(r"(?:[\w' ]{0,20}\s)?(?:(?:credit|debit|bank)\s?card|card|kad kredit|\u5361\u53f7)\s?(?:no\.?|number|num|nombor)?\s*:?", re.I)
_NOT_ONE = re.compile(r"(?:-+|n/?a|nil|none|no|yes|required|optional|text|string|see .*|ask .*|\[hidden: .*\])", re.I)


def plain_forms(text: str) -> str:
    """The same words in their plain spelling: no hidden letters, wide digits or odd spaces that would let a number by."""
    if text.isascii():
        return text
    return _DASH.sub("-", _NO_WIDTH.sub("", _ODD_SPACE.sub(" ", text)).translate(_WIDE))


def _day(y: str, m: str, d: str) -> bool:
    try:
        date(2000 + int(y), int(m), int(d))
    except ValueError:
        return False
    return True


def _a_card(raw: str, before: str) -> bool:
    digits = re.sub(r"\D", "", raw)
    if len(set(digits)) < 2 or not secret_mask._brand_fits(digits):
        return False
    if not secret_mask._luhn(digits):
        return bool(_CARD_WORD.search(before))  # mistyped, and said to be one
    in_groups = bool(re.fullmatch(r"\d{4}\D+\d{4}\D+\d{4}\D+\d{1,7}|\d{4}\D+\d{6}\D+\d{4,5}", raw))
    return in_groups or not _OTHER.search(before)


def shut(what: str) -> str:
    return f"[hidden: a{'n' if what == ID else ''} {what}]"


def cover(text: str) -> tuple[str, Counter[str]]:
    """The text with keys, passwords, codes, card and identity numbers covered, and how many of each kind."""
    found: Counter[str] = Counter()
    if not text:
        return text, found
    text = plain_forms(text)

    def before(m: re.Match[str]) -> str:
        return m.string[max(0, m.start() - 40) : m.start()].split("\n")[-1]

    def hide(what: str, ok: Callable[[re.Match[str]], bool], group: int | str = 0) -> Callable[[re.Match[str]], str]:
        def put(m: re.Match[str]) -> str:
            if not ok(m):
                return m[0]
            found[what] += 1
            return m[0][: m.start(group) - m.start()] + shut(what) + m[0][m.end(group) - m.start() :]

        return put

    def named(m: re.Match[str]) -> bool:
        return not _OTHER.search(before(m))

    text = _CARDLIKE.sub(hide(secret_mask.CARD, lambda m: _a_card(m[0], before(m))), text)
    text = _AFTER_ID.sub(hide(ID, lambda _m: True, "it"), text)
    text = _MY.sub(hide(ID, lambda m: _day(m[1], m[2], m[3]) and int(m[5]) in _PLACE and (bool(m[4]) or named(m))), text)
    for shape in (_CN, _SG, _FIXED):
        text = shape.sub(hide(ID, named), text)
    done = secret_mask.mask(text)
    found.update(done.found)
    return done.text, found


def _heading(cell: str) -> str:
    """What a cell promises for the cells under or beside it: a password, an ID number, a card number, or nothing."""
    cell = cell.strip()
    if not cell or len(cell) > 48:
        return ""
    return secret_mask.PASSWORD if _SECRET_HEAD.fullmatch(cell) else ID if _ID_HEAD.fullmatch(cell) else secret_mask.CARD if _CARD_HEAD.fullmatch(cell) else ""


def _fits(what: str, cell: str) -> bool:
    cell = cell.strip()
    digits = sum(c.isdigit() for c in cell)
    if not cell or _NOT_ONE.fullmatch(cell) or _heading(cell):
        return False
    return digits >= 5 if what == ID else digits >= 12 if what == secret_mask.CARD else len(cell) <= 200


def _names_only(row: list[str], least: int = 3) -> bool:
    """A row of headings: some short names and no digit."""
    cells = [c.strip() for c in row if c.strip()]
    return len(cells) >= least and all(len(c) <= 40 and not re.search(r"\d", c) for c in cells)


def cover_rows(rows: list[list[str]]) -> tuple[list[list[str]], Counter[str], dict[str, str]]:
    """A table with what stands under "Password" or beside "IC no" covered, also when the cell alone says nothing.

    Gives the values with their kind too, so that the same table written as lines can be covered with them.
    """
    found: Counter[str] = Counter()
    values: dict[str, str] = {}
    columns: dict[int, str] = {}
    out: list[list[str]] = []
    for row in rows:
        row = [plain_forms(c) for c in row]
        heads = {i: k for i, c in enumerate(row) if (k := _heading(c))}
        if heads and (_names_only(row) or len([c for c in row if c.strip()]) == len(heads)):
            columns = dict(heads)
            out.append(row)
            continue
        new, left, before = list(row), "", sum(found.values())
        for i, cell in enumerate(row):
            if not cell.strip():
                continue
            what = columns.get(i, "") or left
            left = heads.get(i, "")
            if what and not left and _fits(what, cell):
                new[i] = shut(what)
                found[what] += 1
                if len(cell.strip()) >= 4:
                    values[cell.strip()] = what
        # "Name | Password" with nothing beside it to cover is the head of two columns. So may a first row of two names
        # be: "Password | Remarks" and "Password | sunflower" look alike, and then one word too many is covered.
        if heads and (sum(found.values()) == before or (not any(any(c.strip() for c in r) for r in out) and _names_only(row, 2))):
            columns = dict(heads)
        out.append(new)
    return out, found, values


def _without(text: str, values: dict[str, str]) -> str:
    for value in sorted(values, key=len, reverse=True):
        text = text.replace(value, shut(values[value]))
    return text


# -- parts --------------------------------------------------------------------------------------------

Part = dict[str, str]
_ENDS = re.compile("[.!?\u3002\uff01\uff1f]\\s?")


def _cut(text: str, most: int = PART) -> Iterator[str]:
    """Pieces of about ``most`` letters, cut where a line or a sentence ends."""
    while len(text) > most * 1.3:
        at = text.rfind("\n", most // 2, most) + 1 or max((m.end() for m in _ENDS.finditer(text[:most]) if m.end() > most // 2), default=0) or text.rfind(" ", most // 2, most) + 1 or most
        yield text[:at]
        text = text[at:]
    yield text


def _named_pieces(label: str, text: str, **more: str) -> list[Part]:
    return [{"label": label + (f", piece {k + 1}" if k else ""), "text": x.strip("\n"), **more} for k, x in enumerate(_cut(text)) if x.strip()]


def _parts(lines: Iterable[str], place: str = "line") -> list[Part]:
    """Lines to parts. A part starts at a heading; without one it is named after the number of its first line."""
    out: list[Part] = []
    head, first = "", 1
    held: list[str] = []

    def end() -> None:
        body = "\n".join(held)
        if not body.strip():
            return
        if head:
            out.extend(_named_pieces(f'under "{head[:80]}"', body))
            return
        at = first
        for piece in _cut(body):
            if piece.strip():
                lead = len(piece) - len(piece.lstrip("\n"))
                out.append({"label": f"{place} {at + lead}", "text": piece.strip("\n")})
            at += piece.count("\n")

    for n, line in enumerate(lines, 1):
        if HEAD in line:
            end()
            head, first = " ".join(line.replace(HEAD, " ").split()), n
            held = [head]
        else:
            if not held:
                first = n
            held.append(line)
    end()
    return out


def _sheet(name: str, rows: list[list[Any]]) -> tuple[list[Part], Counter[str]]:
    said, found, _values = cover_rows([[gather_clean.plain(c) for c in r] for r in rows])
    lines = [(n, " | ".join(x for c in r if (x := " ".join(c.split())))) for n, r in enumerate(said, 1)]
    lines = [(n, x) for n, x in lines if x]
    out: list[Part] = []
    held: list[str] = []
    first, size, top = 1, 0, lines[0][1][:300] if lines else ""
    for n, line in lines:
        if held and size + len(line) > PART:
            out.append({"label": f'sheet "{name}", row {first}', "text": "\n".join(held)})
            held, first, size = [top], n, len(top)  # the headings go with every piece
        elif not held:
            first = n
        held.append(line)
        size += len(line)
    if held:
        out.append({"label": f'sheet "{name}", row {first}', "text": "\n".join(held)})
    return out, found


# -- the kinds of file ----------------------------------------------------------------------------------

LINKS = {".lnk", ".url", ".webloc", ".desktop", ".gdoc", ".gsheet", ".gslides", ".gform", ".gdraw", ".gmap", ".website"}
PICTURES = {".png", ".jpg", ".jpeg", ".gif", ".heic", ".webp", ".bmp", ".tif", ".tiff", ".svg", ".psd", ".ico", ".ai", ".raw", ".cr2"}
SOUNDS = {".mp3", ".m4a", ".wav", ".mp4", ".mov", ".avi", ".mkv", ".webm", ".aac", ".flac", ".ogg", ".wmv"}
PROGRAMS = {".exe", ".dll", ".msi", ".bat", ".cmd", ".ps1", ".sh", ".app", ".dmg", ".apk", ".jar", ".scr", ".com", ".vbs"}
SYSTEM = {".ds_store", "thumbs.db", "desktop.ini", ".localized", ".gitignore"}
LOCKED = "This file is locked with a password. Save a copy without it and bring that."
_OFFICE = {".docx", ".xlsx", ".pptx", ".xlsm", ".pptm", ".docm"}
_PACKS = {".pages", ".numbers", ".key", ".odt", ".ods", ".odp", ".epub"}


def not_worth_reading(path: str) -> tuple[str, str]:
    """(``system`` or ``unread``, why), from the name alone, or two empty texts."""
    base = path.rsplit("/", 1)[-1]
    low, suffix = base.lower(), Path(base).suffix.lower()
    if low in SYSTEM or "/__MACOSX/" in "/" + path or base.startswith("._"):
        return "system", "A file of the computer itself, not yours."
    if base.startswith("~$"):
        return "system", "A leftover of an open Office file. The real one has the same name without ~$."
    if suffix in LINKS:
        return "unread", "This is only a link to a file that lives somewhere else. Bring the file itself."
    if suffix in PICTURES:
        return "unread", "A picture. Words in pictures are not read."
    if suffix in SOUNDS:
        return "unread", "Sound or video. It is not read."
    if suffix in PROGRAMS:
        return "unread", "A program. It was not opened."
    return "", ""


def _core(parts: dict[str, bytes]) -> str:
    found = re.search(rb"<dcterms:modified[^>]*>([^<]{4,40})<", parts.get("docProps/core.xml", b""))
    return import_chats.when(found[1].decode("ascii", "replace")) if found else ""


class _Word(gather_read._Word):
    """The same reader, that also says which paragraphs are headings and covers a table by its own headings."""

    def __init__(self, budget: gather_read.Budget) -> None:
        super().__init__(budget)
        self.found: Counter[str] = Counter()

    def _words(self, node: Any, boxes: list[Any]) -> str:
        said = super()._words(node, boxes)
        if gather_read._local(node) != "p" or not said.strip() or len(said) > 200:
            return said
        style = gather_read._down(node, "pPr", "pStyle")
        named = gather_read._attr(style, "val") if style is not None else ""
        return HEAD + said if re.match(r"(?i)heading|title|berschrift|tajuk|judul|[1-4]$", named) else said

    def _table(self, table: Any) -> list[str]:
        spot = len(self.tables)
        lines = super()._table(table)
        _rows, found, values = cover_rows(self.tables[spot])
        self.found.update(found)
        values = {v.replace("\n", " "): k for v, k in values.items()}
        return [_without(x, values).replace(HEAD, "").replace("\t", " | ") for x in lines]


def _docx(_name: str, data: bytes, budget: gather_read.Budget) -> dict[str, Any]:
    parts = gather_read._safe_pack(data, budget)
    word = _Word(budget)
    text: list[str] = []
    for part in ["word/document.xml", *sorted(p for p in parts if gather_read._DOCX_BESIDE.fullmatch(p))]:
        text += word.blocks(gather_read.ElementTree.fromstring(parts[part]))  # noqa: S314 - a DOCTYPE was refused
    return {"kind": "Word", "at": _core(parts), "parts": _parts(text, "paragraph"), "found": word.found}


def _pptx(_name: str, data: bytes, budget: gather_read.Budget) -> dict[str, Any]:
    parts = gather_read._safe_pack(data, budget)
    out: list[Part] = []
    for folder, label in (("slides/slide", "slide"), ("notesSlides/notesSlide", "notes of slide")):
        numbers = sorted(int(m[1]) for p in parts if (m := re.fullmatch(rf"ppt/{folder}(\d+)\.xml", p)))
        for n in numbers:
            tree = gather_read.ElementTree.fromstring(parts[f"ppt/{folder}{n}.xml"])  # noqa: S314 - a DOCTYPE was refused
            lines = ["".join(t.text or "" for t in p.iter() if gather_read._local(t) == "t") for p in tree.iter() if gather_read._local(p) == "p"]
            body = "\n".join(x for x in lines if x.strip())
            if not re.fullmatch(r"\d{0,4}", body):
                out += _named_pieces(f"{label} {n}", body)
    return {"kind": "PowerPoint", "at": _core(parts), "parts": out}


def _pdf(_name: str, data: bytes, _budget: gather_read.Budget) -> dict[str, Any]:
    """As ``gather_pdf`` reads it, page by page, so that a page can be named. We are in a child with limits already."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        raise ReadError(LOCKED)
    out: list[Part] = []
    notes: list[str] = []
    empty = total = 0
    for n, page in enumerate(reader.pages, 1):
        if n > MAX_PAGES or total > MAX_LETTERS:
            notes.append(f"Only the first {n - 1} of {len(reader.pages)} pages were read.")
            break
        text = (page.extract_text() or "").encode("utf-8", "replace").decode("utf-8")
        total += len(text)
        empty += not text.strip()
        out += _named_pieces(f"page {n}", text)
    if not out:
        raise ReadError("This PDF is a picture of pages, with no words in it.")
    if empty:
        notes.append(f"{empty} pages are pictures, so nothing was read from them.")
    about: Any = reader.metadata or {}
    at = re.match(r"D:(\d{4})(\d\d)(\d\d)", str(about.get("/ModDate") or about.get("/CreationDate") or ""))
    return {"kind": "PDF", "at": f"{at[1]}-{at[2]}-{at[3]}" if at else "", "parts": out, "notes": notes}


class _Html(gather_read._Page):
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        super().handle_starttag(tag, attrs)
        if tag in {"h1", "h2", "h3", "h4"} and not self.mute:
            self.text.append(HEAD)


def _html(_name: str, data: bytes, budget: gather_read.Budget) -> dict[str, Any]:
    page = _Html(budget)
    page.feed(gather_read.decode(data, []))
    page.close()
    while page.stack:
        page.handle_endtag("table")
    text = gather_read._lines("".join(page.text))
    found: Counter[str] = Counter()
    for _title, rows in page.tables:
        _rows, more, values = cover_rows(rows)
        found.update(more)
        text = _without(text, values)
    if not text.replace(HEAD, "").strip():
        raise ReadError("This page has no words in it. It may be built by a script in the browser.")
    return {"kind": "Web page", "at": "", "parts": _parts(text.splitlines()), "found": found}


def _text(name: str, data: bytes) -> dict[str, Any]:
    notes: list[str] = []
    text = gather_read.decode(data, notes)
    chat = import_chats.cursor_conversation(text) if name.lower().endswith(".jsonl") else import_chats.markdown_conversation(text)
    if chat:
        return _chat(chat, name)
    lines = [HEAD + m[1] if (m := re.match(r"#{1,4}\s+(.+?)\s*#*$", x)) else x for x in text.splitlines()]
    return {"kind": "Text", "at": "", "parts": _parts(lines), "notes": notes}


def _chat(chat: dict[str, Any], name: str) -> dict[str, Any]:
    out: list[Part] = []
    asked = False
    for turn in chat["turns"]:
        mine, text = turn["role"] == "user", turn["content"]
        who = "you" if mine else f"the file {turn.get('name', '')[:60]}" if turn["role"] == "file" else "the answer"
        if asked and len(text) <= 80 and len(text.split()) <= 3:  # "what is the wifi password?" and then only the password
            hidden = secret_mask.mask("password: " + text)
            text = hidden.text.removeprefix("password: ") if hidden.found else text
        asked = bool(re.search(r"pass(?:word|code)|\bpin\b|kata ?laluan|\u5bc6\u7801", turn["content"][-240:], re.I))
        on = turn["at"][:10]
        said_on = f", {date.fromisoformat(on).day} {date.fromisoformat(on):%B %Y}" if on else ""
        # A file somebody added to a chat is words of others until somebody says so; only "me" is the person's own word.
        out += _named_pieces(who + said_on, text, by="me" if mine else "file" if turn["role"] == "file" else "ai", on=on)
    first = next((p["text"] for p in out if p["by"] == "me"), "")
    title = " ".join((chat["title"] or first).split())[:120] or gather_read.stem(name)
    return {"kind": f"{chat['from']} chat", "title": title, "at": chat["at"] or next((t["at"] for t in reversed(chat["turns"]) if t["at"]), ""), "parts": out}


def _json(name: str, data: bytes, budget: gather_read.Budget) -> list[dict[str, Any]]:
    try:
        top = json.loads(gather_read.decode(data, []))
    except ValueError:
        top = None
    inner = top.get("conversations") if isinstance(top, dict) else None
    rows = top if isinstance(top, list) else inner if isinstance(inner, list) else [top]
    chats = [c for r in rows if (c := import_chats.conversation(r))]
    if chats:
        return [_chat(c, name) if c["turns"] else {"kind": f"{c['from']} chat", "title": c["title"], "parts": [], "why": "There are no words in this chat."} for c in chats]
    if name.rsplit("/", 1)[-1].lower() in {"users.json", "user.json"}:
        raise ReadError("About the account itself, such as your phone number. It is not read.")
    if isinstance(top, list) and any(isinstance(r, dict) and isinstance(r.get("docs"), list) for r in top):  # what somebody gave a Claude project to read
        docs = [(r, d) for r in top if isinstance(r, dict) for d in r.get("docs") or [] if isinstance(d, dict) and str(d.get("content") or "").strip()]
        return [
            {"kind": "Claude project", "title": str(d.get("filename") or r.get("name") or "file")[:120], "at": import_chats.when(d.get("created_at") or r.get("updated_at")),
             "parts": _parts(str(d["content"]).splitlines()), "under": str(r.get("name") or "Project")[:80]}
            for r, d in docs
        ]  # fmt: skip
    return [_tables(name, data, budget)]


def _tables(name: str, data: bytes, budget: gather_read.Budget) -> dict[str, Any]:
    got = gather_read.read(name, data, budget)
    out: list[Part] = []
    found: Counter[str] = Counter()
    for sheet in got.sheets:
        parts, more = _sheet(sheet.name, sheet.rows)
        out += parts
        found.update(more)
    if got.text:
        out += _parts(got.text.splitlines())
    at = ""
    if got.kind == "xlsx":
        with zipfile.ZipFile(io.BytesIO(data)) as pack:
            if "docProps/core.xml" in pack.namelist() and pack.getinfo("docProps/core.xml").file_size < 100_000:
                at = _core({"docProps/core.xml": pack.read("docProps/core.xml")})
    return {"kind": "Excel" if got.kind == "xlsx" else "Table", "at": at, "parts": out, "found": found, "notes": got.problems}


def _mail(name: str, data: bytes, budget: gather_read.Budget, depth: int) -> list[dict[str, Any]]:
    got = gather_read.read(name, data, budget)
    row = got.sheets[0].rows[1] if got.sheets and len(got.sheets[0].rows) == 2 else ["", "", "", "", ""]
    at = row[0].isoformat() if hasattr(row[0], "isoformat") else ""
    out = [{"kind": "Mail", "title": (str(row[3]) or gather_read.stem(name))[:120], "at": at, "parts": _parts(got.text.splitlines()), "notes": got.problems}]
    for child, raw in got.children:
        if not_worth_reading(child)[0] or depth >= 1:
            continue
        try:
            out += [{**d, "inside": child} for d in read(child, raw, budget, depth + 1)]
        except ReadError as exc:
            out.append({"kind": "File", "inside": child, "parts": [], "why": str(exc)})
    return out


def read(name: str, data: bytes, budget: gather_read.Budget | None = None, depth: int = 0) -> list[dict[str, Any]]:
    """The documents in one file, not covered yet. ``[{"zip": True}]`` for a zip, which the parent opens itself."""
    budget = budget or gather_read.Budget()
    if not data.strip(b"\0 \r\n\t"):
        raise ReadError("This file is empty.")
    suffix = Path(name).suffix.lower()
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        if suffix in _OFFICE or "EncryptedPackage".encode("utf-16-le") in data:
            raise ReadError(LOCKED)
        raise ReadError(f"An old Office file ({suffix or 'no ending'}). Save it as .docx, .xlsx or .pptx and bring it again.")
    if data.startswith(b"{\\rtf"):
        raise ReadError("Rich text (.rtf) cannot be read yet. Save it as Word or PDF and bring it again.")
    try:
        if data.startswith((b"PK\x03\x04", b"PK\x05\x06")):
            with zipfile.ZipFile(io.BytesIO(data)) as pack:
                names = set(pack.namelist())
            if "word/document.xml" in names:
                return [_docx(name, data, budget)]
            if "ppt/presentation.xml" in names:
                return [_pptx(name, data, budget)]
            if "xl/workbook.xml" in names:
                return [_tables(name, data, budget)]
            if "mimetype" in names or "[Content_Types].xml" in names or suffix in _PACKS:
                raise ReadError(f"Files of this kind ({suffix or 'no ending'}) cannot be read yet. Save it as Word, Excel, PowerPoint or PDF.")
            if depth:
                raise ReadError("A zip inside a mail. Bring the zip itself.")
            return [{"zip": True}]
        if data[:1024].lstrip().startswith(b"%PDF-"):
            return [_pdf(name, data, budget)]
        if data.startswith(b"SQLite format 3\0") or suffix in {".db", ".sqlite", ".sqlite3"}:
            raise ReadError("A database. Bring it in under Set up, where its tables become figures.")
        kind = gather_read.kind_of(name, data)
        if kind in {"eml", "mbox"}:
            return _mail(name, data, budget, depth)
        if kind == "html":
            return [_html(name, data, budget)]
        if kind == "txt" or (suffix == ".jsonl" and import_chats._cursor_jsonl(gather_read.decode(data, []))):
            return [_text(name, data)]
        return _json(name, data, budget) if kind == "json" else [_tables(name, data, budget)]
    except ReadError:
        raise
    except (RecursionError, MemoryError) as exc:
        raise ReadError("This file is nested too deeply or is too large to read.") from exc
    except Exception as exc:  # noqa: BLE001 - a damaged or hostile file fails in many ways
        raise ReadError("This file is damaged and could not be read.") from exc


# -- what can be known of a document without its words ---------------------------------------------------

_CJK = "\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af"
_WORD = re.compile(f"[{_CJK}]|[^\\W_{_CJK}]+")


def words_of(text: str) -> list[str]:
    """Lower case words; Chinese, Japanese and Korean letter by letter."""
    low = text.lower()
    if not low.isascii():
        low = "".join(c for c in unicodedata.normalize("NFKD", low) if not unicodedata.combining(c))
    return _WORD.findall(low)


def sketch(words: list[str]) -> list[int]:
    """The smallest marks of all runs of three words. Two documents share as many of them as they share words."""
    runs = {" ".join(words[i : i + 3]) for i in range(max(1, len(words) - 2))} if words else set()
    return sorted({int.from_bytes(hashlib.blake2b(r.encode(), digest_size=6).digest(), "big") for r in runs})[:SKETCH]


_CLAIM = re.compile(
    r"^[\s*\u2022-]*(?:the |our |all |standard |new )*(?P<what>[A-Za-z][A-Za-z' /-]{3,60}?)\s*(?::|=|\bis\b|\bare\b|\bcosts?\b|\bialah\b|\badalah\b)\s*(?:now |only |about |max(?:imum)? |at )*"
    r"(?P<sign>RM|MYR|S\$|SGD|US\$|USD|\$)?\s*(?P<num>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>%|per ?cent|(?:working |business |calendar )?(?:days?|hours?|weeks?|months?|years?|minutes?)|hari|jam|minggu|bulan|kg|km|pax|people|units?|pcs)?(?![\w/-]|\.\d)",
    re.I,
)
_UNTIL = re.compile(r"(?:valid|good|holds?|effective|sah)\s+(?:only\s+)?(?:until|till|to|through|sehingga|up to)\s+(?P<day>\d{4}-\d\d-\d\d|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})", re.I)
#: What every invoice, quotation and list has of its own: two of them that differ say nothing against each other.
_OWN = frozenset("total subtotal amount price quantity qty unit date page number no item sum balance deposit discount tax sst gst invoice order quote quotation row line figure version year month week day age size weight phone tel fax ref reference it this that there he she they we i you".split())
_MONTHS = {m: n for n, names in enumerate(("jan januari", "feb februari", "mar mac", "apr april", "may mei", "jun", "jul julai", "aug ogos", "sep", "oct okt", "nov", "dec dis"), 1) for m in names.split()}


def day_of(text: str) -> str:
    """``31 March 2026`` or ``2026-03-31`` as an ISO day, or empty."""
    if re.fullmatch(r"\d{4}-\d\d-\d\d", text):
        return text
    m = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]{3})[a-z]*\s+(\d{4})", text.strip())
    try:
        return date(int(m[3]), _MONTHS[m[2].lower()], int(m[1])).isoformat() if m else ""
    except (KeyError, ValueError):
        return ""


def claims(parts: list[Part]) -> list[dict[str, Any]]:
    """Short lines that give one fixed thing one number ("Delivery fee is RM 35"), and until when a paper holds.

    Read by rule, so that two papers that say different numbers for the same thing can be shown side by side.
    """
    out: list[dict[str, Any]] = []
    for n, p in enumerate(parts):
        if p.get("by") == "ai":
            continue
        for line in re.split(r"\n|(?<=[.!?])\s+", p["text"]):
            line = " ".join(line.split())
            if not 8 <= len(line) <= 260 or len(out) >= 40:
                continue
            if until := _UNTIL.search(line):
                if day := day_of(until["day"]):
                    out.append({"key": "until", "value": day, "unit": "", "part": n, "quote": line})
            m = _CLAIM.match(line)
            if not m or "|" in line[: m.end()]:
                continue
            words = [w.rstrip("s") for w in words_of(m["what"]) if w not in {"the", "our", "a", "an", "of", "for", "per", "to", "and"}]
            if len(words) < 2 or len(words) > 6 or set(words) <= _OWN or words[0] in {"we", "i", "it", "there", "this"}:
                continue
            unit = (m["unit"] or "").lower().rstrip("s").replace("per cent", "%").replace("percent", "%")
            out.append({"key": " ".join(sorted(words)), "value": m["num"].replace(",", ""), "unit": ("money" if m["sign"] else "") or unit, "part": n, "quote": line})
    return out


def finish(got: dict[str, Any], name: str) -> dict[str, Any]:
    """Cover everything that can hold a word, and add what the parent needs to find twins and versions."""
    found: Counter[str] = Counter(got.get("found") or {})
    out: dict[str, Any] = {"kind": got["kind"], "at": got.get("at") or "", "why": got.get("why") or ""}
    parts = [p for p in got["parts"] if p["text"].strip()]
    # The whole at once and then cut again: a number must not get by because a part ends in the middle of it.
    whole, more = cover("\n\x03".join(p["text"] for p in parts))
    pieces = whole.split("\n\x03")
    if len(pieces) != len(parts):  # it did stand across a border: then both parts are one
        parts, pieces = [{**parts[0], "label": "the whole text"}], [whole.replace("\x03", "")]
    found.update(more)
    kept, left = [], MAX_LETTERS
    for p, text in zip(parts, pieces, strict=True):
        if left > 0:
            label, more = cover(p["label"])
            found.update(more)
            kept.append({**p, "label": label, "text": text[:left]})
            left -= len(text)
    for key, value in {"title": got.get("title") or gather_read.stem(name.rsplit("/", 1)[-1]), "inside": got.get("inside") or "", "under": got.get("under") or ""}.items():
        out[key], more = cover(" ".join(str(value).split())[:200])
        found.update(more)
    words = words_of("\n".join(p["text"] for p in kept))
    if not words and not out["why"]:
        out["why"] = "There are no words in this file."
    notes = [cover(str(n))[0] for n in got.get("notes") or []][:6]
    if left <= 0:
        notes.append(f"Only the first {MAX_LETTERS:,} letters are kept.")
    return {**out, "parts": kept, "notes": notes, "hidden": dict(found), "words": len(words), "mark": hashlib.sha256(" ".join(words).encode()).hexdigest(), "sketch": sketch(words), "claims": claims(kept)}


def answer(name: str, data: bytes) -> dict[str, Any]:
    try:
        got = read(name, data)
        return {"zip": True} if got == [{"zip": True}] else {"docs": [finish(g, name) for g in got]}
    except ReadError as exc:
        return {"error": cover(str(exc))[0]}
    except (RecursionError, MemoryError):
        return {"error": "This file is nested too deeply or is too large to read."}


# -- the child, and the one who talks to it ------------------------------------------------------------------


def _give(out: BinaryIO, head: bytes, body: bytes = b"") -> None:
    out.write(struct.pack(">II", len(head), len(body)))
    out.write(head)
    out.write(body)
    out.flush()


def _take(src: BinaryIO) -> tuple[bytes, bytes] | None:
    size = src.read(8)
    if len(size) < 8:
        return None
    a, b = struct.unpack(">II", size)
    head, body = src.read(a), src.read(b)
    return (head, body) if len(head) == a and len(body) == b else None


def _child() -> None:
    import logging
    import os

    logging.disable(logging.CRITICAL)  # a library may log a piece of what it reads
    try:
        os.nice(10)
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    except (ImportError, AttributeError, ValueError, OSError):
        pass  # Windows has neither; the time limit still holds
    src, out = sys.stdin.buffer, sys.stdout.buffer
    sys.stdout = sys.stderr = io.StringIO()
    while (got := _take(src)) is not None:
        _give(out, json.dumps(answer(json.loads(got[0])["name"], got[1])).encode())


class Reader:
    """Hands files to the child, one at a time. A child that hangs or dies is replaced."""

    def __init__(self, time_s: float = TIME_S) -> None:
        self.time_s = time_s
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None

    def _start(self) -> subprocess.Popen[bytes]:
        if self._proc is None or self._proc.poll() is not None:
            self._proc = subprocess.Popen(  # noqa: S603 - this file, with this Python, no shell
                [sys.executable, "-I", __file__], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
            )
        return self._proc

    def ask(self, name: str, data: bytes) -> dict[str, Any]:
        """``{"docs": [...]}``, ``{"zip": True}`` or ``{"error": one plain sentence}``. Never raises for a bad file."""
        with self._lock:
            proc = self._start()
            assert proc.stdin is not None and proc.stdout is not None
            late = threading.Event()

            def stop() -> None:
                late.set()
                proc.kill()

            clock = threading.Timer(self.time_s, stop)
            clock.daemon = True
            clock.start()
            try:
                _give(proc.stdin, json.dumps({"name": name}).encode(), data)  # type: ignore[arg-type]
                got = _take(proc.stdout)  # type: ignore[arg-type]
            except OSError:
                got = None
            finally:
                clock.cancel()
            if got is None:
                self._drop()
                return {"error": "This file took too long to read, so it was left out." if late.is_set() else "This file is too heavy to read, so it was left out."}
            said: dict[str, Any] = json.loads(got[0])
            return said

    def _drop(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        proc.kill()
        for pipe in (proc.stdin, proc.stdout):
            try:
                if pipe:
                    pipe.close()
            except OSError:
                pass
        proc.wait(10)

    def close(self) -> None:
        with self._lock:
            self._drop()


if __name__ == "__main__":
    _child()
