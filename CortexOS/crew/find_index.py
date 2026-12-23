"""One search over everything the company has here. Standard library SQLite FTS5, in ``find.db``.

    find_index.add(kind, id, title, text, where, who_may_see)   # again with the same kind and id replaces it
    find_index.remove(kind, id)
    find_index.search("words", person_id)

``where`` is the place in words ("Message in Stock Helper"), ``go`` the page that opens it.
``who_may_see`` is ``None`` for everybody in the company, or the ids of the people who may see it;
an empty list is nobody. A search always says who asks, and gets nothing else.

Chinese, Japanese and Korean are kept letter by letter, so one or two characters are found, and
a word of several only where its letters stand together. For Malay a word is also looked up by its
root: "penghantaran" finds "hantar" and "dihantar". That is by rule, so it can add a weak match at the
end of the list; it never takes a match away.

Beside the words the index keeps which things a text names (``named``): the marks, ids and addresses in it, and what a
record belongs to (``of``). ``links.py`` reads "what links here" from it, with the same rules for who may see a hit.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
import time
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from CortexOS.crew import links_text, secret_mask

log = logging.getLogger(__name__)

MAX_TEXT = 400_000
MAX_QUERY = 200
MAX_WORDS = 12
MAX_NAMED = 2000  # things one text may name
LOOK_AT = 250  # the best by words alone; the finer order is worked out over these
_CJK = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff\U00020000-\U0003134f"
_ONE = re.compile(f"([{_CJK}])")
_PIECE = re.compile(rf"[{_CJK}]+|[^\W_{_CJK}]+")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    n INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, id TEXT NOT NULL, title TEXT NOT NULL,
    body TEXT NOT NULL, place TEXT NOT NULL, go TEXT NOT NULL, at TEXT NOT NULL, UNIQUE (kind, id)
);
-- apart from the text, so that who may see a hit is known without reading it
CREATE TABLE IF NOT EXISTS may (n INTEGER PRIMARY KEY, kind TEXT NOT NULL, who TEXT NOT NULL);
CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(
    title, body, roots, tokenize = 'porter unicode61 remove_diacritics 2', prefix = '1 2 3'
);
CREATE TABLE IF NOT EXISTS followed (name TEXT PRIMARY KEY, cursor TEXT NOT NULL);
-- what an item names. how: "said" in its words, "of" when the record itself belongs to that thing
CREATE TABLE IF NOT EXISTS named (ref TEXT NOT NULL, n INTEGER NOT NULL, how TEXT NOT NULL, PRIMARY KEY (ref, n)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS named_by ON named (n);
CREATE INDEX IF NOT EXISTS may_kind ON may (kind, n);
"""


# -- words -------------------------------------------------------------------


def _fold(text: str) -> str:
    """The same text letter for letter, without case, accents or wide forms. Its length stays."""
    out = []
    for c in text:
        if c.isascii():
            out.append(c.lower())
            continue
        got = unicodedata.normalize("NFKD", c)
        got = "".join(x for x in got if not unicodedata.combining(x)).casefold() if not _ONE.match(c) else c
        out.append(got if len(got) == 1 else c)
    return "".join(out)


def _apart(text: str) -> str:
    return _ONE.sub(r" \1 ", unicodedata.normalize("NFKC", text))


_FRONT = [
    ("menge", ""), ("meng", "k"), ("meny", "s"), ("men", "t"), ("mem", "p"), ("me", ""),
    ("penge", ""), ("peng", "k"), ("peny", "s"), ("pen", "t"), ("pem", "p"), ("per", ""), ("pe", ""),
    ("diper", ""), ("di", ""), ("ber", ""), ("be", ""), ("ter", ""), ("ke", ""), ("se", ""),
]  # fmt: skip


def roots(word: str) -> set[str]:
    """What a Malay word may come from, by its affixes. No dictionary, so some are not words."""
    if len(word) < 5 or not word.isascii() or not word.isalpha():
        return set()
    ends = {word}
    for tail in ("nya", "lah", "kah", "ku", "mu"):
        if word.endswith(tail) and len(word) - len(tail) >= 4:
            ends.add(word[: -len(tail)])
    for tail in ("kan", "an", "i"):
        ends |= {w[: -len(tail)] for w in list(ends) if w.endswith(tail) and len(w) - len(tail) >= 4}
    out = set(ends)
    for w in ends:
        for front, lost in _FRONT:
            rest = w[len(front) :]
            if not w.startswith(front) or len(rest) < 3:
                continue
            if len(rest) >= 4:
                out.add(rest)
            if lost and rest[0] in "aeiou" and len(rest) >= 3:
                out.add(lost + rest)
    return out - {word}


def _roots_of(text: str) -> str:
    found: set[str] = set()
    for word in {w for w in re.findall(r"[a-z]{5,24}", text.lower())}:
        found |= roots(word)
    return " ".join(sorted(found))


def _ask(query: str) -> tuple[list[str], list[str], list[str]]:
    """(one FTS5 part for each word, the same with its Malay roots, the plain words to light up). Never raw query text."""
    parts, wide, lit = [], [], []
    text = unicodedata.normalize("NFKC", query)[:MAX_QUERY]
    for quoted, chunk in re.findall(r"\"([^\"]+)\"|(\S+)", text):
        pieces = _PIECE.findall(quoted or chunk)
        if not pieces or len(parts) >= MAX_WORDS:
            continue
        flat = " ".join(" ".join(p) if _ONE.match(p) else p for p in pieces)
        last = pieces[-1]
        star = "" if quoted or _ONE.match(last) else "*"
        said = f'"{flat}"{star}'
        if star and len(flat) == 1:  # one letter is in everything: the start of a word in names, or that letter alone
            parts.append("title : " + said)
            wide.append(f'({{title}} : {said} OR "{flat}")')
            lit.append(last)
            continue
        parts.append("{title body} : " + said)
        near = roots(last.lower()) | {last.lower()} if star and len(pieces) == 1 and len(last) >= 4 and last.isascii() and last.isalpha() else ()
        wide.append(f"({said} OR " + " OR ".join(f'"{r}"' for r in sorted(near)) + ")" if near else said)
        lit += [quoted.strip()] if quoted else pieces
    return parts, wide, [_fold(w) for w in lit]


def _marks(text: str, words: list[str]) -> list[list[int]]:
    low, found = _fold(text), []
    for w in words:
        solid = bool(_ONE.match(w))
        for m in re.finditer(re.escape(w) if solid else rf"(?<![^\W_]){re.escape(w)}", low):
            found.append([m.start(), m.end()])
    out: list[list[int]] = []
    for a, b in sorted(found):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _snippet(text: str, words: list[str], size: int = 150) -> tuple[str, list[list[int]]]:
    """A piece of the text round the first place that has the most of the words."""
    hits = _marks(text[:60_000], words)
    if not hits and any(roots(w) for w in words):
        near = {r for w in words for r in roots(w)}
        hits = [[m.start(), m.end()] for m in re.finditer(r"[a-z]{4,}", _fold(text[:60_000])) if m[0] in near or roots(m[0]) & (near | set(words))][:20]
    best = max(hits, key=lambda h: (sum(h[0] <= x[0] < h[0] + size - 30 for x in hits), -h[0]), default=[0, 0])
    start = max(0, best[0] - 36)
    if start:
        cut = re.compile(r"[\s,.;:]").search(text, start, best[0])
        start = cut.end() if cut else start
    piece = text[start : start + size]
    shown = [[a - start, min(b - start, len(piece))] for a, b in hits if start <= a < start + len(piece)]
    # one letter for one letter, so the marks still fit
    piece = re.sub(r"\s", " ", piece)
    lead = "... " if start else ""
    return lead + piece + (" ..." if start + size < len(text) else ""), [[a + len(lead), b + len(lead)] for a, b in shown]


def _who(may: str | Iterable[str] | None) -> str:
    if may is None:
        return ""
    ids = [may] if isinstance(may, str) else list(may)
    if any(not isinstance(i, str) or not i or "|" in i for i in ids):
        raise ValueError("who_may_see must be None for everybody, or the ids of people")
    return "|" + "".join(i + "|" for i in ids)


#: What others wrote. A mark in it is only letters, and an id in it is seldom ours.
OUTSIDE = frozenset({"mail", "file", "Old document"})
#: No text of ours that points at something: the code of an item may well be "A-3".
SILENT = OUTSIDE | {"item"}
BUILD = 1  # goes up when everything has to be read once more, because more is kept of it

#: Asked about every hit of a kind, in every company's index: a rule that must hold also before the part itself was opened.
_RULES: dict[str, Callable[[str], bool]] = {}


def rule(kind: str, may: Callable[[str], bool]) -> None:
    """``may(person)`` says if this person may find things of this kind at all."""
    _RULES[kind] = may


# -- the index -----------------------------------------------------------------

#: A source gives what is new since a cursor: (items as ``add`` takes them, ids gone as (kind, id), next cursor, more to come)
Batch = tuple[list[dict[str, Any]], list[tuple[str, str]], str, bool]
Source = Callable[[str], Batch]
#: Asked about each hit of its kind just before it is shown.
Still = Callable[[Mapping[str, Any], str], bool]


class FindIndex:
    def __init__(self, data_dir: Path) -> None:
        self.path = Path(data_dir) / "find.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock, self._reading = threading.RLock(), threading.Lock()
        self._db = self._open()
        self._db.executescript(_SCHEMA)
        if self._db.execute("PRAGMA user_version").fetchone()[0] < BUILD:  # a file from an earlier build is read again behind the pages; it finds as before until then
            self._db.executescript(f"BEGIN; DELETE FROM followed; PRAGMA user_version = {BUILD}; COMMIT;")
        self._read = self._open()
        self._sources: dict[str, Source] = {}
        self._still: dict[str, Still] = {}
        self._behind: set[str] = set()
        self._worker: threading.Thread | None = None
        self._closed = False

    def _open(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, check_same_thread=False, timeout=20, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")  # it can always be made again from the records
        db.execute("PRAGMA cache_size=-16000")
        return db

    def close(self) -> None:
        self._closed = True
        if self._worker is not None:
            self._worker.join(10)
        with self._lock, self._reading:
            self._db.close()
            self._read.close()

    @contextmanager
    def _change(self) -> Any:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    # writing

    def add(
        self, kind: str, id: str, title: str, text: str, where: str, who_may_see: str | Iterable[str] | None = None,
        *, go: str = "", at: str = "", of: Iterable[str] = (), said: Iterable[str] = (),
    ) -> None:  # fmt: skip
        """``of`` are the things it belongs to, ``said`` those it names in a way that ``text`` does not show."""
        with self._change():
            self._put(kind, id, title, text, where, who_may_see, go, at, of, said)

    def _put(self, kind: str, id: str, title: str, text: str, where: str, who_may_see: Any = None, go: str = "", at: str = "", of: Iterable[str] = (), said: Iterable[str] = ()) -> None:
        who = _who(who_may_see)
        title, text = str(title or ""), str(text or "")
        named = dict.fromkeys([*said, *(() if kind in SILENT else links_text.refs_in(f"{title}\n{text[:MAX_TEXT]}"))], "said") | dict.fromkeys(of, "of")
        if kind not in OUTSIDE:
            title, text = links_text.plain(title), links_text.plain(text)
        # What is found is shown to people and to helpers, so a file's words lie here without the secrets in them.
        title, text = secret_mask.mask(title[:500]).text, secret_mask.mask(text[:MAX_TEXT]).text
        self._drop(kind, id)
        row = self._db.execute(
            "INSERT INTO items (kind, id, title, body, place, go, at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (kind, str(id), title, text, where, go, at or datetime.now(timezone.utc).isoformat(timespec="seconds")),
        )
        self._db.execute("INSERT INTO may VALUES (?, ?, ?)", (row.lastrowid, kind, who))
        self._db.execute(
            "INSERT INTO words (rowid, title, body, roots) VALUES (?, ?, ?, ?)",
            (row.lastrowid, _apart(title), _apart(text), _roots_of(f"{title} {text}")),
        )
        self._db.executemany("INSERT OR IGNORE INTO named VALUES (?, ?, ?)", [(ref, row.lastrowid, how) for ref, how in list(named.items())[:MAX_NAMED] if links_text.split(ref)[0]])

    def _drop(self, kind: str, id: str) -> None:
        for row in self._db.execute("SELECT n FROM items WHERE kind = ? AND id = ?", (kind, str(id))).fetchall():
            self._db.execute("DELETE FROM words WHERE rowid = ?", (row["n"],))
            self._db.execute("DELETE FROM may WHERE n = ?", (row["n"],))
            self._db.execute("DELETE FROM named WHERE n = ?", (row["n"],))
            self._db.execute("DELETE FROM items WHERE n = ?", (row["n"],))

    def remove(self, kind: str, id: str) -> None:
        with self._change():
            self._drop(kind, id)

    def remove_all(self, kind: str, ids: Iterable[Any]) -> None:
        with self._change():
            for one in ids:
                self._drop(kind, str(one))

    # keeping up with parts that do not call add themselves

    def follow(self, name: str, source: Source, kind: str = "", still: Still | None = None) -> None:
        """``source`` is asked for what is new before each search. A failure is logged and tried again."""
        self._sources[name] = source
        if still:
            self._still[kind or name] = still

    def check(self, kind: str, still: Still) -> None:
        """For a part that brings its things by itself: ``still`` is asked about each hit of its kind before it is shown."""
        self._still[kind] = still

    def first_time(self, name: str, bring: Callable[[], None]) -> None:
        """``bring`` once for this index: for a part that brings its things by itself, and has to bring all of them to a new one."""
        with self._lock:
            if self._db.execute("SELECT 1 FROM followed WHERE name = ?", ("once:" + name,)).fetchone() is None:
                bring()
                self._db.execute("INSERT OR IGNORE INTO followed VALUES (?, 'once')", ("once:" + name,))

    def _step(self, name: str) -> bool:
        """One batch. True when there is more."""
        with self._lock:
            row = self._db.execute("SELECT cursor FROM followed WHERE name = ?", (name,)).fetchone()
            cursor = row["cursor"] if row else ""
            fresh, gone, after, more = self._sources[name](cursor)
            if fresh or gone or after != cursor:
                with self._change():
                    for kind, rid in gone:
                        self._drop(kind, rid)
                    for item in fresh:
                        self._put(**item)
                    self._db.execute("INSERT INTO followed VALUES (?, ?) ON CONFLICT (name) DO UPDATE SET cursor = excluded.cursor", (name, after))
        return more

    def catch_up(self) -> bool:
        """What changed since the last time. A long list goes on behind the page; False while it does."""
        for name in list(self._sources):
            if name in self._behind:
                continue
            try:
                if self._step(name):
                    self._behind.add(name)
            except Exception:  # noqa: BLE001 - one part that cannot be read must not stop the search
                log.exception("find: %s could not be read", name)
        if self._behind and (self._worker is None or not self._worker.is_alive()):
            self._worker = threading.Thread(target=self._rest, daemon=True)
            self._worker.start()
        return not self._behind

    def _rest(self) -> None:
        while self._behind and not self._closed:
            name = next(iter(self._behind))
            try:
                if not self._step(name):
                    self._behind.discard(name)
            except Exception:  # noqa: BLE001
                log.exception("find: %s could not be read", name)
                self._behind.discard(name)
            time.sleep(0.002)  # let a search or a write in between

    def wait(self, seconds: float = 60) -> None:
        self.catch_up()
        if self._worker is not None:
            self._worker.join(seconds)

    # who may see what, asked in one place

    def shows(self, row: Mapping[str, Any], person: str) -> bool:
        """Whether this person may see this item now. The index can be a moment behind the part it came from."""
        if row["kind"] in _RULES and not _RULES[row["kind"]](person):
            return False
        check = self._still.get(row["kind"])
        return not check or check(row, person)

    def rows(self, sql: str, args: Iterable[Any] = ()) -> list[dict[str, Any]]:
        """For ``links.py``: a read of the index. The one who asks filters by ``may`` and ``shows``."""
        with self._reading:
            return [dict(r) for r in self._read.execute(sql, tuple(args)).fetchall()]

    # searching

    def search(self, query: str, person: str, kinds: Iterable[str] = (), limit: int = 30) -> dict[str, Any]:
        """Hits for this person, best first. ``partly`` when not all the words were found together."""
        began = time.perf_counter()
        whole = self.catch_up()
        parts, wide, words = _ask(str(query or ""))
        out: dict[str, Any] = {"items": [], "partly": False, "still_reading": not whole, "ms": 0}
        if not parts or not isinstance(person, str) or not person or "|" in person:
            return out
        wanted, limit = tuple(kinds), min(max(int(limit), 1), 100)
        rows = self._hits(" AND ".join(parts), person, wanted)
        if len(rows) < limit and wide != parts:  # few by the word itself: look at its roots too
            seen = {r["n"] for r in rows}
            rows += [{**r, "score": r["score"] * 0.4} for r in self._hits(" AND ".join(wide), person, wanted) if r["n"] not in seen]
        if not rows and len(parts) > 1:
            rows, out["partly"] = self._hits(" OR ".join(wide), person, wanted), True
        rows = self._order(rows, words, _fold(str(query).strip()))
        for row in rows:
            if not self.shows(row, person):
                continue
            text, marks = _snippet(row["body"], words)
            out["items"].append({k: row[k] for k in ("kind", "id", "title", "place", "go", "at")} | {"title_marks": _marks(row["title"], words), "text": text, "marks": marks})
            if len(out["items"]) >= limit:
                break
        out["ms"] = round((time.perf_counter() - began) * 1000, 1)
        return out

    def _hits(self, match: str, person: str, kinds: tuple[str, ...]) -> list[dict[str, Any]]:
        only = f" AND m.kind IN ({', '.join('?' * len(kinds))})" if kinds else ""
        sql = (
            "SELECT i.*, h.score FROM (SELECT w.rowid AS n, bm25(words, 9.0, 1.0, 0.4) AS score FROM words w"
            " CROSS JOIN may m ON m.n = w.rowid WHERE words MATCH ? AND (m.who = '' OR instr(m.who, ?))" + only
            + " ORDER BY score LIMIT ?) h JOIN items i ON i.n = h.n ORDER BY h.score"
        )
        with self._reading:
            try:
                return [dict(r) for r in self._read.execute(sql, (match, f"|{person}|", *kinds, LOOK_AT)).fetchall()]
            except sqlite3.OperationalError as exc:
                log.warning("find: a search was not understood: %s", exc)
                return []

    @staticmethod
    def _order(rows: list[dict[str, Any]], words: list[str], query: str) -> list[dict[str, Any]]:
        """By words first. Then a name that is what was typed, one that starts with it, and what is newer."""
        now = datetime.now(timezone.utc)

        def score(row: Mapping[str, Any]) -> float:
            title = _fold(row["title"]).strip()
            got = -float(row["score"])
            if title == query:
                got += 40
            elif title.startswith(query):
                got += 14
            elif words and all(_marks(title, [w]) for w in words):
                got += 8
            if row["kind"] == "message":
                got *= 0.8
            try:
                at = datetime.fromisoformat(row["at"])
                days = max(0.0, (now - (at if at.tzinfo else at.replace(tzinfo=timezone.utc))).total_seconds() / 86400)
            except ValueError:
                days = 365.0
            return got * (1 + 0.25 / (1 + days / 30))

        return sorted(rows, key=score, reverse=True)


# -- the one in use --------------------------------------------------------------

_CURRENT: FindIndex | None = None


def put(index: FindIndex) -> None:
    global _CURRENT
    _CURRENT = index


def configure(data_dir: Path) -> FindIndex:
    index = _CURRENT if _CURRENT is not None and _CURRENT.path == Path(data_dir) / "find.db" and not _CURRENT._closed else FindIndex(data_dir)
    put(index)
    return index


def current() -> FindIndex:
    if _CURRENT is not None:
        return _CURRENT
    from CortexOS.crew.config import load_settings

    return configure(load_settings().data_dir)


def of(folder: Path) -> FindIndex | None:
    """The index in use when it belongs to the company in this folder. What one company has never goes in another's."""
    now = _CURRENT
    return now if now is not None and not now._closed and now.path.parent == Path(folder) else None


def add(
    kind: str, id: str, title: str, text: str, where: str, who_may_see: str | Iterable[str] | None = None,
    *, go: str = "", at: str = "", of: Iterable[str] = (), said: Iterable[str] = (),
) -> None:  # fmt: skip
    """Make one thing findable, or replace it. A search that is broken never stops the part that calls this."""
    try:
        current().add(kind, id, title, text, where, who_may_see, go=go, at=at, of=of, said=said)
    except sqlite3.Error:
        log.exception("find: %s %s was not added", kind, id)


def remove(kind: str, id: str) -> None:
    try:
        current().remove(kind, id)
    except sqlite3.Error:
        log.exception("find: %s %s was not taken out", kind, id)


def search(query: str, person: str, kinds: Iterable[str] = (), limit: int = 30) -> dict[str, Any]:
    return current().search(query, person, kinds, limit)
