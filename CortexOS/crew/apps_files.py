"""What somebody drops in to be shipped as it is: a folder, a zip or one page. Read with care, kept by what is in it.

A name out of an archive is never a path on this computer: every file is kept under the hash of its bytes, and its name is
only an entry in a list (``apps.Apps``). So a name that climbs out of the folder, a link, a name that Windows gives to a
device and two names that differ in one capital letter cannot do harm. They are left out all the same and named, because on
another computer they would.
"""

from __future__ import annotations

import io
import json
import re
import stat
import struct
import unicodedata
import zipfile
import zlib
from collections.abc import Iterable, Iterator

from CortexOS.crew import secret_mask
from CortexOS.crew.outputs_figures import clean

MB = 1024 * 1024
MOST_SENT = 60 * MB
MOST_WHOLE = 80 * MB  # opened
MOST_ONE = 25 * MB
MOST_FILES = 2000
MOST_NAME = 200
MOST_DEEP = 12

TYPES = {
    "html": "text/html; charset=utf-8", "htm": "text/html; charset=utf-8", "css": "text/css; charset=utf-8", "js": "text/javascript; charset=utf-8", "mjs": "text/javascript; charset=utf-8",
    "json": "application/json; charset=utf-8", "webmanifest": "application/manifest+json; charset=utf-8", "txt": "text/plain; charset=utf-8", "md": "text/plain; charset=utf-8", "csv": "text/csv; charset=utf-8", "xml": "text/xml; charset=utf-8",
    "svg": "image/svg+xml", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp", "avif": "image/avif", "ico": "image/x-icon", "bmp": "image/bmp",
    "woff": "font/woff", "woff2": "font/woff2", "ttf": "font/ttf", "otf": "font/otf", "mp3": "audio/mpeg", "m4a": "audio/mp4", "wav": "audio/wav", "ogg": "audio/ogg", "mp4": "video/mp4", "webm": "video/webm", "wasm": "application/wasm", "pdf": "application/pdf",
}  # fmt: skip
WORDS = frozenset("html htm css js mjs json webmanifest txt md csv xml svg".split())
#: The bytes such a file begins with. A picture that is a page inside is no picture.
_BEGINS = {"png": (b"\x89PNG",), "jpg": (b"\xff\xd8",), "jpeg": (b"\xff\xd8",), "gif": (b"GIF8",), "webp": (b"RIFF",), "bmp": (b"BM",), "woff": (b"wOFF",), "woff2": (b"wOF2",), "pdf": (b"%PDF",), "wasm": (b"\0asm",), "ico": (b"\0\0\1\0",)}
_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", re.I)
_NOT_OURS = re.compile(r"(?:^|/)(?:__MACOSX|node_modules|\.[^/]+|Thumbs\.db|desktop\.ini)(?:/|$)", re.I)
_HOMES = ("", "dist/", "build/", "out/", "public/", "www/", "site/", "docs/")


class FileError(ValueError):
    def __init__(self, text: str, code: int = 422) -> None:
        super().__init__(text)
        self.code = code


def place(name: str) -> tuple[str, str]:
    """(the name as it is listed, why it is left out)."""
    raw = unicodedata.normalize("NFC", str(name)).replace("\\", "/")
    parts = [p for p in raw.split("/") if p not in {"", "."}]
    path = "/".join(parts)
    if any(unicodedata.category(c) in {"Cc", "Cs", "Cf"} for c in raw) or not parts:
        return clean(raw, 120), "Its name cannot be read"
    if raw.startswith("/") or re.match(r"[A-Za-z]:", raw) or ".." in parts:
        return clean(raw, 120), "Its name points outside the folder"
    if any(_DEVICE.fullmatch(p) or p != p.rstrip(" .") or re.search(r'[<>:"|?*]', p) for p in parts):
        return clean(raw, 120), "Windows cannot keep a file with this name"
    if len(path) > MOST_NAME or len(parts) > MOST_DEEP:
        return clean(raw, 120), "Its name is too long or too deep"
    return path, ""


def _zipped(data: bytes) -> Iterator[tuple[str, bytes | None, str]]:
    """Every file of an archive: name, bytes, or why not. What the archive says about sizes is not believed."""
    end = data.rfind(b"PK\x05\x06", max(0, len(data) - 66_000))
    if end < 0 or len(data) < end + 22:
        raise FileError("This archive cannot be opened. It may be damaged.")
    count, size = struct.unpack("<HI", data[end + 10 : end + 16])
    if size > 4 * MB or count == 0xFFFF:  # its list alone would fill the memory
        raise FileError(f"This archive holds more than {MOST_FILES:,} files. Drop only the finished page.")
    whole = 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as pack:
            for info in pack.infolist():
                if info.is_dir():
                    continue
                if stat.S_ISLNK(info.external_attr >> 16):
                    yield info.orig_filename, None, "It is a link to something else"
                    continue
                if info.flag_bits & 1:
                    yield info.orig_filename, None, "It is locked with a password"
                    continue
                if place(info.orig_filename)[1] or _NOT_OURS.search(info.orig_filename):  # not opened at all
                    yield info.orig_filename, b"", ""
                    continue
                with pack.open(info) as src:
                    raw = src.read(MOST_ONE + 1)
                whole += len(raw)
                if whole > MOST_WHOLE:
                    raise FileError(f"This archive is larger than {MOST_WHOLE // MB} MB when it is opened.", 413)
                yield info.orig_filename, raw, ""
    except (zipfile.BadZipFile, zlib.error, OSError, RuntimeError, NotImplementedError, EOFError, UnicodeError) as exc:
        raise FileError("This archive cannot be opened. It may be damaged.") from exc


def sent(body: bytes) -> list[tuple[str, bytes]]:
    """What the page sends in one piece: four bytes with the length of a list, the list ``[{path, size}]``, then the files."""
    try:
        size = struct.unpack(">I", body[:4])[0]
        head = json.loads(body[4 : 4 + size])
        assert size < 2 * MB and isinstance(head, list) and len(head) <= 2 * MOST_FILES
        out, at = [], 4 + size
        for f in head:
            n = f["size"]
            assert isinstance(n, int) and not isinstance(n, bool) and n >= 0 and at + n <= len(body)
            out.append((str(f["path"]), body[at : at + n]))
            at += n
        assert at == len(body)
    except (AssertionError, struct.error, ValueError, KeyError, TypeError, RecursionError) as exc:
        raise FileError("The files did not arrive whole. Drop them once more.") from exc
    return out


def take(given: Iterable[tuple[str, bytes]]) -> tuple[dict[str, bytes], list[dict[str, str]], str]:
    """(files by their name in the page, what was left out and why, the name of the page that opens first)."""
    given = list(given)
    if len(given) == 1 and given[0][1][:4] == b"PK\x03\x04":
        found: Iterable[tuple[str, bytes | None, str]] = _zipped(given[0][1])
    else:
        found = ((n, d, "") for n, d in given)
    kept: dict[str, bytes] = {}
    left: list[dict[str, str]] = []
    seen: dict[str, str] = {}
    whole = 0

    def out(name: str, why: str) -> None:
        left.append({"name": clean(name, 120), "why": why})

    for name, data, why in found:
        if len(kept) + len(left) >= 2 * MOST_FILES or len(kept) >= MOST_FILES:
            raise FileError(f"That is more than {MOST_FILES:,} files. Drop only the finished page, without the parts it was built from.")
        path, no = place(name)
        if why or no:
            out(name, why or no)
            continue
        if _NOT_OURS.search(path):
            if not re.search(r"(?:^|/)(?:__MACOSX|node_modules)/", path):
                out(path, "It belongs to a program and not to the page")
            elif not any(x["why"].startswith("Parts") for x in left):
                out(path.split("/")[0] + "/...", "Parts it was built from, not the page")
            continue
        kind = path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
        data = data or b""
        if kind not in TYPES:
            out(path, "A browser shows no file of this kind")
        elif len(data) > MOST_ONE:
            out(path, f"It is larger than {MOST_ONE // MB} MB")
        elif kind in _BEGINS and not data.startswith(_BEGINS[kind]):
            out(path, f"It is not really a {kind.upper()} file")
        elif seen.get(path.casefold(), path) != path:
            out(path, f"Its name is {seen[path.casefold()]} but for a capital letter")
        else:
            whole += len(data)
            if whole > MOST_WHOLE:
                raise FileError(f"That is more than {MOST_WHOLE // MB} MB. Make the pictures smaller.", 413)
            kept[path] = data
            seen[path.casefold()] = path
    kept, left = _home(kept, left)
    return kept, left, _first_page(kept, left)


def _home(kept: dict[str, bytes], left: list[dict[str, str]]) -> tuple[dict[str, bytes], list[dict[str, str]]]:
    """Without the folder round it: ``shop/dist/index.html`` is ``index.html``."""
    while kept and len(tops := {p.split("/")[0] for p in kept}) == 1 and all("/" in p for p in kept):
        top = tops.pop() + "/"
        kept = {p[len(top) :]: d for p, d in kept.items()}
    for home in _HOMES:
        if home and f"{home}index.html" in kept and "index.html" not in kept:
            left += [{"name": p, "why": f"It lies outside {home[:-1]}, where the finished page is"} for p in list(kept) if not p.startswith(home)][:20]
            return {p[len(home) :]: d for p, d in kept.items() if p.startswith(home)}, left
    return kept, left


def _first_page(kept: dict[str, bytes], left: list[dict[str, str]]) -> str:
    for name in ("index.html", "index.htm"):
        if name in kept:
            return name
    pages = [p for p in kept if p.lower().endswith((".html", ".htm")) and "/" not in p]
    if len(pages) == 1:
        return pages[0]
    if any(p.endswith("package.json") for p in kept):
        raise FileError("This is what a page is built from, not the page itself. Build it first, then drop the folder that comes out, often called dist or build.")
    if pages:
        raise FileError(f"There are {len(pages)} pages and none is called index.html, so nobody knows which opens first. Rename that one to index.html.")
    raise FileError("There is no page in it. Drop a folder, a zip or a file that holds an index.html.")


# -- what is in the words of the files -------------------------------------------------------------------------------------------------

_INSIDE = re.compile(
    r"(?:https?:|wss?:)?//(?:localhost|127\.\d+\.\d+\.\d+|0\.0\.0\.0|\[::1\]|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(?:1[6-9]|2\d|3[01])\.\d+\.\d+|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d+\.\d+|169\.254\.\d+\.\d+|[\w-]+(?:\.[\w-]+)*\.(?:local|lan|internal|home\.arpa|ts\.net))(?![\w.-])"
    r"|\b[A-Za-z]:\\+Users\\+[^\\\s\"']+|(?<![\w/.:])/(?:home|Users|root|mnt/user)/[\w.-]+/",
    re.I,
)
_OUTSIDE = [
    re.compile(r"<(?:script|img|iframe|source|video|audio|embed|object|input)\b[^>]*?\b(?:src|data)\s*=\s*[\"']?((?:https?:)?//[^\s\"'>]+)", re.I),
    re.compile(r"<link\b(?=[^>]*\brel\s*=\s*[\"']?(?:stylesheet|icon|preload|preconnect|dns-prefetch|modulepreload|prefetch|manifest))[^>]*?\bhref\s*=\s*[\"']?((?:https?:)?//[^\s\"'>]+)", re.I),
    re.compile(r"(?:url\(\s*[\"']?|@import\s+[\"'])((?:https?:)?//[^\s\"')]+)", re.I),
    re.compile(r"\b(?:fetch|import|WebSocket|EventSource|sendBeacon|importScripts)\s*\(\s*[\"'`]((?:https?:|wss?:)?//[^\s\"'`]+)", re.I),
    re.compile(r"\bfrom\s*[\"']((?:https?:)//[^\s\"']+)", re.I),
]
#: A picture or a letter shape written into the page, and the seal of a file: long runs that are no keys.
_BLOBS = re.compile(r"data:[\w/+.;=-]{0,80},[A-Za-z0-9+/=%_-]{40,}|\bsha(?:256|384|512)-[A-Za-z0-9+/=]{40,}")
_GIVEN = re.compile(r"\b(?P<word>pass(?:word|wd)?|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret|private[_-]?key)[\"']?\s*[:=]\s*[\"'`](?P<it>[^\s\"'`<>{}$]{8,200})[\"'`]", re.I)
_LINE = re.compile(r"\b(?:webkit)?RTCPeerConnection\b")
_TAGS = re.compile(r"<(script|style)\b.*?</\1\s*>|<[^>]*>", re.I | re.S)


def _where(path: str, text: str, at: int) -> str:
    return f"{path}, line {text.count(chr(10), 0, at) + 1}"


def look(files: Iterable[tuple[str, bytes]]) -> dict[str, list[dict[str, str]]]:
    """What stands in the files that must not go out: ``secret``, ``inside`` (addresses), ``outside`` (asked from elsewhere), ``line`` (a way round the lock)."""
    out: dict[str, list[dict[str, str]]] = {"secret": [], "inside": [], "outside": [], "line": []}

    def add(kind: str, what: str, where: str) -> None:
        if len(out[kind]) < 20 and not any(x["what"] == what and x["where"].split(",")[0] == where.split(",")[0] for x in out[kind]):
            out[kind].append({"what": what, "where": where})

    for path, data in files:
        kind = path.rsplit(".", 1)[-1].lower()
        if kind not in WORDS:
            continue
        text = _BLOBS.sub(lambda m: " " * len(m[0]), data.decode("utf-8", "replace"))
        for pattern in (secret_mask._KEY_SHAPES, secret_mask._IN_ADDRESS):
            for m in pattern.finditer(text):
                add("secret", "something that looks like a key" if pattern is secret_mask._KEY_SHAPES else "a sign-in inside an address", _where(path, text, m.start()))
        for m in _GIVEN.finditer(text):
            if len({"a" if c.islower() else "A" if c.isupper() else "1" if c.isdigit() else "-" for c in m["it"]}) > 1 and re.search(r"\d", m["it"]):
                add("secret", f"something that looks like a {'password' if m['word'].lower().startswith(('pass', 'pwd')) else 'key'}", _where(path, text, m.start("it")))
        if kind in {"html", "htm", "txt", "md", "csv"}:  # words that people read
            shown = _TAGS.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), text) if kind in {"html", "htm"} else text
            for n, line in enumerate(shown.splitlines(), 1):
                for what in secret_mask.mask(line[:20_000]).found if line.strip() else ():
                    add("secret", f"something that looks like a {what}", f"{path}, line {n}")
        for m in _INSIDE.finditer(text):
            add("inside", clean(m[0], 80), _where(path, text, m.start()))
        for pattern in _OUTSIDE:
            for m in pattern.finditer(text):
                add("outside", host(m[1]), _where(path, text, m.start(1)))
        if m2 := _LINE.search(text):
            add("line", "a direct line to other computers (RTCPeerConnection)", _where(path, text, m2.start()))
    return out


def host(address: str) -> str:
    found = re.match(r"(?:[a-z]+:)?//([^/?#\s]+)", address, re.I)
    return clean(found[1] if found else address, 80).lower()
