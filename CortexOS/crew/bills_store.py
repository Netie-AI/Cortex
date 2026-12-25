"""Saved checks: which files, what a person put right, what was found, and what was said to it.

A check is kept with the files of the company (``docs.db``) and holds what was read of each file, so it opens at once, a picture is
read only once, and a file that is deleted later takes nothing away from it. Everything found is worked out again from that whenever
a file is added or something is put right; the answers of people stay with what they were given to. When the money of a finding changes
after somebody answered it, the finding is open again.

A check that uses somebody's private file is theirs alone, and so is all that is made from it.

Two people may work on one check. A change takes its turn (``_turn``), reads what is asked once it is its turn, and is written in one go with
the files and the findings that belong to it, so a program that is stopped in between leaves the check as it was. Answers do not wait for that.
Files are read before the turn begins, and other checks never wait. The list of checks reads one short line for each (``head``), and the
findings are kept in pieces, so that a page takes only those it shows.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypeVar
from weakref import WeakValueDictionary

from CortexOS.crew import (
    activity,
    ask_store,
    bills_work,
    day,
    file_read,
    file_scan,
    gather_clean,
    origin,
    sqlite_columns,
)
from CortexOS.crew import bills_lines as bl
from CortexOS.crew import bills_make as make
from CortexOS.crew import bills_match as bm
from CortexOS.crew.bills_work import BILLS, CHUNK, ORIGIN
from CortexOS.crew.docs_files import Files
from CortexOS.crew.docs_text import DocError
from CortexOS.crew.netie_brain import Person

MOST_FILES = 60
PAGE = 200  #: findings that the page gets at once
FEW = 200  #: with more findings than this in the messages, the messages are made when somebody asks for them
LETTERS = 20
EXAMPLES = Path(__file__).with_name("bills_example")
FOR_ORIGIN = ("Parts list.xlsx", "Supplier invoices 2026.xlsx", "Products and costs.xlsx")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS checks (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, who TEXT NOT NULL, at TEXT NOT NULL, changed_at TEXT NOT NULL, private_to TEXT NOT NULL,
    example INTEGER NOT NULL, asked TEXT NOT NULL, ticks TEXT NOT NULL, seen TEXT NOT NULL, result BLOB NOT NULL, gone_at TEXT
);
CREATE TABLE IF NOT EXISTS check_files (check_id TEXT NOT NULL, n INTEGER NOT NULL, file_id TEXT NOT NULL, name TEXT NOT NULL, body BLOB NOT NULL, PRIMARY KEY (check_id, file_id));
CREATE TABLE IF NOT EXISTS check_found (check_id TEXT NOT NULL, n INTEGER NOT NULL, body BLOB NOT NULL, PRIMARY KEY (check_id, n));
"""
_turns: WeakValueDictionary[tuple[str, str], _Turn] = WeakValueDictionary()
_guard = threading.Lock()


class _Turn:
    """One change of one check at a time."""

    def __init__(self) -> None:
        self.lock = threading.RLock()


_ID = re.compile(r"[0-9a-f]{12}")
#: file id -> (name, what was read or the same as it is kept, whose it is alone)
Reads = Callable[[str], tuple[str, file_read.FileText | bytes, str]]
Got = Sequence[tuple[str, str, bytes, str]]


def words_of(value: Any, most: int, what: str = "This") -> str:
    if value is None:
        return ""
    if not isinstance(value, str | int | float) or isinstance(value, bool):
        raise DocError(f"{what} has to be words or a number.", 422)
    text = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(value)).split())
    if len(text) > most:
        raise DocError(f"{what} is too long. Keep it under {most} letters.", 422)
    return text


def number_of(value: Any, what: str) -> str:
    text = words_of(value, 30, what)
    if not text:
        return ""
    got = bl.decimal(text)
    if got is None or abs(got) > 10**13:
        raise DocError(f"{what} has to be a number, such as 1250.50.", 422)
    return bl.plain(got)


def day_of(value: Any, what: str) -> str:
    text = words_of(value, 30, what)
    if not text:
        return ""
    found = gather_clean.day(text)
    when = found.value(True) if found else None
    if when is None:
        raise DocError(f"{what} has to be a day, such as 31/12/2026.", 422)
    return when.date().isoformat()


class _Moved(Exception):
    """The findings were worked out again between two looks at them."""


T = TypeVar("T")


class Checks:
    def __init__(self, files: Files) -> None:
        self.files, self.db = files, files.docs.db
        with self.db() as db:
            for one in _SCHEMA.split(";\n"):
                if one.strip():
                    db.execute(one)
            sqlite_columns.add(db, "checks", "head", "TEXT NOT NULL DEFAULT ''")  # what the list of checks shows
            sqlite_columns.add(db, "checks", "found", "BLOB NOT NULL DEFAULT x''")  # one short line for each finding

    @contextmanager
    def _turn(self, check_id: str) -> Iterator[None]:
        with _guard:
            mine = _turns.setdefault((str(self.files.docs.path), check_id), _Turn())
        with mine.lock:
            yield

    def _steady(self, check_id: str, look: Callable[[], T]) -> T:
        """Reading takes more than one step and never waits for a change. When one came in between, it is read again."""
        for _ in range(3):
            try:
                return look()
            except _Moved:
                continue
        with self._turn(check_id):
            return look()

    # -- reading

    _ABOUT = "id, kind, title, who, at, changed_at, private_to, example, gone_at, head"

    def _row(self, check_id: Any, viewer: str, *, gone: bool = False, what: str = "*") -> sqlite3.Row:
        row = None
        if _ID.fullmatch(str(check_id)):
            with self.db() as db:
                row = db.execute(f"SELECT {what} FROM checks WHERE id = ? AND private_to IN ('', ?)", (check_id, viewer)).fetchone()
        if row is None or bool(row["gone_at"]) != gone:
            raise DocError("There is no check with that address.", 404)
        return row  # type: ignore[no-any-return]

    def about(self, check_id: str, viewer: str) -> dict[str, Any]:
        return self._head(self._row(check_id, viewer, what=self._ABOUT))

    def listing(self, viewer: str) -> list[dict[str, Any]]:
        with self.db() as db:
            rows = db.execute(f"SELECT {self._ABOUT} FROM checks WHERE gone_at IS NULL AND private_to IN ('', ?) ORDER BY changed_at DESC LIMIT 200", (viewer,)).fetchall()
        return [self._head(r) for r in rows]

    def _head(self, r: sqlite3.Row) -> dict[str, Any]:
        head = json.loads(r["head"]) if r["head"] else self._old_head(r["id"])
        return {"id": r["id"], "kind": r["kind"], "title": r["title"], "who": r["who"], "at": r["at"], "changed_at": r["changed_at"], "private": bool(r["private_to"]), "example": bool(r["example"]), **{k: v for k, v in head.items() if k != "rules"}}

    def _old_head(self, check_id: str) -> dict[str, Any]:
        """A check of before the short line: it gets one now, and is worked out by the rules of today when somebody opens it."""
        with self.db() as db:
            r = db.execute("SELECT kind, result, ticks FROM checks WHERE id = ?", (check_id,)).fetchone()
            result = bills_work.unz(r["result"])
            head = {**self._sum_up(r["kind"], result, [{"look": False, **f} for f in result.get("findings", [])], json.loads(r["ticks"])), "rules": 0}
            db.execute("UPDATE checks SET head = ? WHERE id = ?", (json.dumps(head), check_id))
        return head

    @staticmethod
    def _sum_up(kind: str, result: Mapping[str, Any], found: Sequence[Mapping[str, Any]], ticks: Mapping[str, Any]) -> dict[str, Any]:
        """What the list of checks shows of one, and by which rules it was worked out."""
        out: dict[str, Any] = {"rules": bills_work.RULES, "files": [f["id"] for f in result["files"]]}
        if kind == BILLS:
            said = bills_work.ticked(ticks, found)
            left = [f for f in found if not said.get(f["id"], {}).get("state")]
            return out | {"totals": make.totals(found, said), "open": sum(1 for f in left if f["risk"]), "look": sum(1 for f in left if f["look"])}
        ready = sum(1 for p in result["products"] if p["state"] in {"ready", "valid"})
        return out | {"products": len(result["products"]), "ready": ready, "open": len(result["products"]) - ready}

    def _opened(self, check_id: str, viewer: str) -> sqlite3.Row:
        """The check to look at. One that was left half made, or that older rules worked out, is put right first."""
        r = self._row(check_id, viewer)
        if self._whole(r):
            return r
        with self._turn(check_id):
            r = self._row(check_id, viewer)
            if not self._whole(r):
                was = None
                if r["kind"] == BILLS and not r["found"] and (old := bills_work.unz(r["result"]).get("findings")) and len(self._names(check_id)) > len(json.loads(r["head"] or "{}").get("files", [])):
                    was = {f["id"]: f["money"] for f in old}  # files came in and nothing was worked out with them
                self._keep(r, json.loads(r["asked"]), was=was, touch=False)
        return self._row(check_id, viewer)

    def _names(self, check_id: str) -> list[str]:
        with self.db() as db:
            return [f["file_id"] for f in db.execute("SELECT file_id FROM check_files WHERE check_id = ? ORDER BY n", (check_id,))]

    def _whole(self, r: sqlite3.Row) -> bool:
        head = json.loads(r["head"] or "{}")
        return head.get("rules") == bills_work.RULES and head["files"] == self._names(r["id"])

    def view(self, check_id: str, viewer: str) -> dict[str, Any]:
        return self._steady(check_id, lambda: self._view(check_id, viewer))

    def _view(self, check_id: str, viewer: str) -> dict[str, Any]:
        r = self._opened(check_id, viewer)
        result, asked = bills_work.unz(r["result"]), json.loads(r["asked"])
        out = {**self._head(r), "files": result["files"], "docs": result["docs"], "settings": asked["settings"], "form": asked["form"]}
        if r["kind"] == ORIGIN:
            if result["today"] != day.today().isoformat():  # an approval may have ended since
                result = bills_work.unz(self._work(r, asked, self._bodies(check_id))[1][0])
            return {**out, **{k: result[k] for k in ("products", "errors", "missing", "loose", "company", "currencies", "today")}}
        found, ticks = self._found(r)
        if r["example"] and not any(f["name"].endswith(".jpg") for f in result["files"]):  # said, so that a shorter list of findings is no surprise
            out["not_checked"] = [*result["not_checked"], make.NO_PHOTO]
        out["to_pay"], out["pay_note"] = make.to_pay(result["suppliers"], found, ticks), make.PAY_NOTE
        in_letters = [f for f in found if make.counts(f, ticks)]
        few = len(in_letters) <= FEW
        return {
            **out, **self._page(check_id, found, ticks, 0, ""), "news": sum(1 for f in found if f.get("new")), "again": r["seen"] != "null", "kinds": make.by_kind(make.open_findings(found, ticks), ticks),
            **{k: result[k] for k in ("small", "once", "once_all", "repeats", "repeats_all", "counts", "billed", "not_checked")}, "letters": len({f["supplier"] for f in in_letters}), "messages": self._letters(check_id, result["docs"], found, ticks, 0, FEW)["messages"] if few else None,
        }  # fmt: skip

    def _found(self, r: sqlite3.Row) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
        """(a short line for each finding, the answers to them)"""
        found = bills_work.unz(r["found"])
        for n, f in enumerate(found):
            f["n"] = n
        return found, bills_work.ticked(json.loads(r["ticks"]), found)

    def _full(self, check_id: str, some: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """These findings with all that is known of them. Only the pieces that hold them are opened."""
        pieces = sorted({f["n"] // CHUNK for f in some})
        got: dict[int, list[dict[str, Any]]] = {}
        with self.db() as db:
            for n in pieces:
                row = db.execute("SELECT body FROM check_found WHERE check_id = ? AND n = ?", (check_id, n)).fetchone()
                if row is None:
                    raise _Moved
                got[n] = row["body"]
        got = {n: bills_work.unz(body) for n, body in got.items()}  # type: ignore[arg-type]
        out = []
        for f in some:
            piece = got[f["n"] // CHUNK]
            one = piece[f["n"] % CHUNK] if f["n"] % CHUNK < len(piece) else {}
            if (one.get("id"), one.get("money")) != (f["id"], f["money"]):
                raise _Moved
            out.append(one)
        return out

    def _page(self, check_id: str, found: Sequence[Mapping[str, Any]], ticks: Mapping[str, Mapping[str, Any]], start: int, kind: str) -> dict[str, Any]:
        """The findings to show: first what is in the total, then what is to look at, then the rest."""
        kinds: dict[str, int] = {}
        for f in found:
            kinds[f["kind"]] = kinds.get(f["kind"], 0) + 1
        mine = [f for f in found if not kind or (f.get("new") if kind == "new" else f["kind"] == kind)]
        group = {f["id"]: 0 if f["risk"] or make.counts(f, ticks) else 1 for f in mine}
        mine.sort(key=lambda f: group[f["id"]])
        some = mine[start : start + PAGE]
        full = [{**whole, "tick": ticks.get(f["id"], {}), "new": bool(f.get("new")), "group": group[f["id"]]} for f, whole in zip(some, self._full(check_id, some), strict=True)]
        return {"findings": full, "start": start, "all": len(mine), "wrong": sum(1 for g in group.values() if g == 0), "by": [[k, n] for k, n in sorted(kinds.items(), key=lambda x: list(bm.KINDS).index(x[0]))]}

    def page(self, check_id: str, viewer: str, start: int, kind: str) -> dict[str, Any]:
        """More findings, or those of one kind."""
        return self._steady(check_id, lambda: self._page(check_id, *self._found(self._opened(check_id, viewer)), max(0, start), kind))

    def _letters(self, check_id: str, docs: Sequence[bl.Doc], found: Sequence[Mapping[str, Any]], ticks: Mapping[str, Mapping[str, Any]], start: int, most: int, only: str | None = None) -> dict[str, Any]:
        by: dict[str, list[Mapping[str, Any]]] = {}
        for f in found:
            if make.counts(f, ticks):
                by.setdefault(f["supplier"], []).append(f)
        names = sorted((s for s in by if only is None or s == only), key=lambda s: (-len(by[s]), s))
        out = []
        for name in names[start : start + most]:
            out.append(make.letter(docs, name, self._full(check_id, by[name][: make.MOST_POINTS]), by[name], ticks))
        return {"messages": out, "start": start, "all": len(names)}

    def letters(self, check_id: str, viewer: str, start: int = 0, only: str | None = None) -> dict[str, Any]:
        def look() -> dict[str, Any]:
            r = self._opened(check_id, viewer)
            if r["kind"] != BILLS:
                return {"messages": [], "start": 0, "all": 0}
            return self._letters(check_id, bills_work.unz(r["result"])["docs"], *self._found(r), max(0, start), LETTERS, only)

        return self._steady(check_id, look)

    # -- working it out

    def _bodies(self, check_id: str, only: str = "") -> list[tuple[str, str, bytes]]:
        with self.db() as db:
            rows = db.execute("SELECT file_id, name, body FROM check_files WHERE check_id = ? ORDER BY n", (check_id,)).fetchall()
        return [(r["file_id"], r["name"], r["body"]) for r in rows if not only or r["file_id"] == only]

    @staticmethod
    def _work(r: Mapping[str, Any] | sqlite3.Row, asked: Mapping[str, Any], files: Sequence[tuple[str, str, bytes]], do: str = "check", more: Sequence[bytes] = (), **job: Any) -> tuple[dict[str, Any], list[bytes]]:
        return bills_work.run(do, {"kind": r["kind"], "files": [f[:2] for f in files], "asked": asked, "today": day.today().isoformat(), **job}, [*(f[2] for f in files), *more])

    def _keep(self, r: Mapping[str, Any] | sqlite3.Row, asked: Mapping[str, Any], *, new: Got = (), without: str = "", since: bool = False, was: Any = ..., title: str = "", touch: bool = True, first: Callable[[sqlite3.Connection], Any] | None = None) -> None:
        """Works the check out with these files and settings, and writes all of it in one go. Only in its turn.

        ``since``: what was not there before the new files is new. ``was``: the same, said by the caller. ``first``: what to write before it."""
        check_id = r["id"]
        files = [f for f in self._bodies(check_id) if f[0] != without] + [f[:3] for f in new]
        seen = json.loads(r["seen"]) if was is ... else was
        since = since and bool(r["found"])
        told, (result, found, *pieces) = self._work(r, asked, files, more=[r["found"]] if since else [], since=since, was=seen)
        whole, index, at = bills_work.unz(result), bills_work.unz(found), activity.now()
        with self.db() as db:
            if first:
                first(db)
            n = db.execute("SELECT COALESCE(MAX(n), 0) AS n FROM check_files WHERE check_id = ?", (check_id,)).fetchone()["n"]
            db.executemany("INSERT INTO check_files VALUES (?, ?, ?, ?, ?)", [(check_id, n + k, i, name, body) for k, (i, name, body, _) in enumerate(new, 1)])
            if without:
                db.execute("DELETE FROM check_files WHERE check_id = ? AND file_id = ?", (check_id, without))
            db.execute("DELETE FROM check_found WHERE check_id = ?", (check_id,))
            db.executemany("INSERT INTO check_found VALUES (?, ?, ?)", [(check_id, k, body) for k, body in enumerate(pieces)])
            now = db.execute("SELECT title, ticks, changed_at FROM checks WHERE id = ?", (check_id,)).fetchone()  # an answer may have come meanwhile
            head = self._sum_up(r["kind"], whole, index, json.loads(now["ticks"]))
            db.execute("UPDATE checks SET asked = ?, result = ?, found = ?, seen = ?, head = ?, title = ?, changed_at = ? WHERE id = ?", (json.dumps(asked, ensure_ascii=False), result, found, json.dumps(told.get("was") if since else seen), json.dumps(head), title or now["title"], at if touch else now["changed_at"], check_id))

    # -- changing

    def new(self, kind: str, file_ids: Sequence[str], me: Person, reads: Reads, *, title: str = "", example: bool = False, private_to: str = "") -> str:
        if kind not in {BILLS, ORIGIN}:
            raise DocError("Choose Match bills or Origin file.", 422)
        got = self._got(self._ids(file_ids), reads)
        mine = private_to or (me.id if any(p for *_, p in got) else "")
        check_id, now = uuid.uuid4().hex[:12], activity.now()
        asked = {"settings": {"home": "MYR", "tolerance": "0", "same": {}}, "fixes": {}, "form": {}}
        name = words_of(title, 120, "The name") or f"{'Bills' if kind == BILLS else 'Origin files'} {day.today():%-d %b %Y}"

        def begin(db: sqlite3.Connection) -> None:
            db.execute("INSERT INTO checks (id, kind, title, who, at, changed_at, private_to, example, asked, ticks, seen, result, gone_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', '{}', 'null', x'', NULL)", (check_id, kind, name, me.name, now, now, mine, int(example)))

        self._keep({"id": check_id, "kind": kind, "seen": "null", "found": b""}, asked, new=got, first=begin)
        self._told(me, "checks.new", check_id, mine)
        return check_id

    @staticmethod
    def _got(ids: Sequence[str], reads: Reads) -> Got:
        out = []
        for i in ids:
            name, read, private = reads(i)
            out.append((i, name, read if isinstance(read, bytes) else ask_store.pack(read), private))
        return out

    @staticmethod
    def _ids(file_ids: Any) -> list[str]:
        if not isinstance(file_ids, list) or not file_ids or not all(isinstance(i, str) for i in file_ids):
            raise DocError("Choose the files first: orders, deliveries and supplier invoices.", 422)
        ids = list(dict.fromkeys(file_ids))
        if len(ids) > MOST_FILES:
            raise DocError(f"That is {len(ids)} files. One check takes {MOST_FILES} at most.", 422)
        return ids

    def _told(self, me: Person, action: str, check_id: str, private_to: str) -> None:
        self.files.docs.told("Somebody" if private_to else me.name, action, "" if private_to else f"check {check_id}")

    def add(self, check_id: str, file_ids: Any, me: Person, reads: Reads) -> int:
        """New files come in and everything is held against each other again. What was not there before is marked as new. How many were new files."""
        r, ids = self._opened(check_id, me.id), self._ids(file_ids)
        if r["example"]:
            raise DocError("This is the made-up example. Start a check of your own for real files.", 422)
        have = set(self._names(check_id))
        got = self._got([i for i in ids if i not in have], reads)  # takes long for a picture, so nobody waits for it
        for _, name, _, private in got:
            if private and not r["private_to"]:
                raise DocError(f"Everybody in the company sees this check, and {name} is only yours. Start a new check for it.", 422)
        with self._turn(check_id):
            r = self._row(check_id, me.id)
            have = set(self._names(check_id))
            got = [f for f in got if f[0] not in have]  # somebody else may have added it meanwhile
            if len(have) + len(got) > MOST_FILES:
                raise DocError(f"One check takes {MOST_FILES} files at most. Start a new one for the next month.", 422)
            if not got:
                return 0
            self._keep(r, json.loads(r["asked"]), new=got, since=r["kind"] == BILLS)
        self._told(me, "checks.files", check_id, r["private_to"])
        return len(got)

    def without(self, check_id: str, file_id: str, me: Person) -> None:
        self._opened(check_id, me.id)
        with self._turn(check_id):
            r, have = self._row(check_id, me.id), self._names(check_id)
            if file_id not in have:
                return
            if len(have) < 2:
                raise DocError("Keep at least one file, or delete the check.", 422)
            self._keep(r, json.loads(r["asked"]), without=file_id)

    @contextmanager
    def _asking(self, check_id: str, me: Person, kind: str = "") -> Iterator[tuple[sqlite3.Row, dict[str, Any], dict[str, str]]]:
        """(the check, what is asked of it, {title}) to change. When it ends well, the check is worked out again and kept."""
        self._opened(check_id, me.id)
        with self._turn(check_id):
            r = self._row(check_id, me.id)
            asked, more = json.loads(r["asked"]), dict[str, str]()
            yield r, asked, more
            self._keep(r, asked, **more)  # type: ignore[arg-type]

    def fix(self, check_id: str, body: Mapping[str, Any], me: Person) -> None:
        """What a person says about one document: its kind, its columns, what stands at its head, or one cell of a line."""
        with self._asking(check_id, me) as (r, asked, _):
            doc = next((d for d in bills_work.unz(r["result"])["docs"] if d["id"] == body.get("doc")), None)
            if doc is None:
                raise DocError("That document is not in this check any more.", 404)
            fix = asked["fixes"].setdefault(doc["id"], {})
            if "kind" in body:
                if body["kind"] not in bl.KINDS:
                    raise DocError("Choose one of the kinds.", 422)
                fix["kind"] = body["kind"]
            if "columns" in body:
                got = body["columns"]
                if not isinstance(got, Mapping) or not all(k in bl.FIELDS and isinstance(v, int) and not isinstance(v, bool) and -1 <= v < len(doc["labels"]) for k, v in got.items()):
                    raise DocError("Choose the columns from the list.", 422)
                if len(used := [v for v in got.values() if v >= 0]) != len(set(used)):
                    raise DocError("One column can only be one thing.", 422)
                fix["columns"] = dict(got)
            for k, what in (("number", "The number"), ("po", "The order number"), ("supplier", "The supplier")):
                if k in body:
                    fix[k] = words_of(body[k], 120, what)
            if "date" in body:
                fix["date"] = day_of(body["date"], "The date")
            if "total" in body:
                fix["total"] = number_of(body["total"], "The total")
            if "currency" in body:
                fix["currency"] = _currency(body["currency"])
            if "cells" in body:
                for row, cells in _pairs(body["cells"], "The lines"):
                    if not re.fullmatch(r"\d{1,7}", row):
                        raise DocError("There is no such line.", 422)
                    kept = fix.setdefault("cells", {}).setdefault(row, {})
                    for k, v in _pairs(cells, "The cells"):
                        if k not in {"item", "what", "qty", "got", "unit", "price", "amount", "po", "do"}:
                            raise DocError("That cell cannot be changed here.", 422)
                        kept[k] = number_of(v, bl._LABELS[k]) if k in {"qty", "got", "price", "amount"} else words_of(v, 200, bl._LABELS[k])

    def set(self, check_id: str, body: Mapping[str, Any], me: Person) -> None:
        if set(body) == {"title"} and (title := words_of(body["title"], 120, "The name")):  # nothing has to be worked out for a name
            self._row(check_id, me.id)
            with self.db() as db:
                db.execute("UPDATE checks SET title = ?, changed_at = ? WHERE id = ?", (title, activity.now(), check_id))
            return
        with self._asking(check_id, me) as (_, asked, more):
            settings = asked["settings"]
            if "tolerance" in body:
                settings["tolerance"] = number_of(body["tolerance"], "The limit") or "0"
                if settings["tolerance"].startswith("-"):
                    raise DocError("The limit has to be 0 or more.", 422)
            if "home" in body:
                settings["home"] = _currency(body["home"]) or "MYR"
            if "title" in body:
                more["title"] = words_of(body["title"], 120, "The name")
                if not more["title"]:
                    raise DocError("Give it a name.", 422)

    def same(self, check_id: str, line: Any, key: Any, me: Person) -> None:
        """A person says what a line belongs to. An empty key takes it back."""
        with self._asking(check_id, me) as (r, asked, _):
            if not isinstance(line, str) or len(line) > 300 or not isinstance(key, str) or len(key) > 300:
                raise DocError("Choose one from the list.", 422)
            if r["kind"] == ORIGIN:
                where = asked["form"].setdefault("same", {})
            else:
                where = asked["settings"]["same"]
                if key and key not in {m for f in bills_work.unz(r["found"]) if f.get("line") == line for m in f["may"]}:
                    raise DocError("Choose one from the list.", 422)
            if key:
                where[line] = key
            else:
                where.pop(line, None)

    def tick(self, check_id: str, ids: Any, state: Any, reason: Any, me: Person) -> None:
        if state not in make.TICKS or not isinstance(ids, list) or not ids:
            raise DocError("Choose what to say to it.", 422)
        said = words_of(reason, 300, "The reason")
        if state == make.IGNORED and not said:
            raise DocError("Say in a few words why this is fine. It is kept beside it.", 422)
        self._opened(check_id, me.id)
        at = activity.now()
        with self.db() as db:  # what others said meanwhile is read and written in the same moment, so nothing of it is lost
            r = db.execute("SELECT kind, found, ticks, result, head FROM checks WHERE id = ?", (check_id,)).fetchone()
            found, ticks = bills_work.unz(r["found"]), json.loads(r["ticks"])
            money = {f["id"]: f["money"] for f in found}
            if any(i not in money for i in ids):
                raise DocError("One of these is not here any more. This is the latest.", 409)
            for i in ids:
                if state:
                    ticks[i] = {"state": state, "reason": said, "who": me.name, "at": at, "money": money[i]}
                else:
                    ticks.pop(i, None)
            head = self._sum_up(r["kind"], {"files": [{"id": i} for i in json.loads(r["head"])["files"]]}, found, ticks)
            db.execute("UPDATE checks SET ticks = ?, head = ? WHERE id = ?", (json.dumps(ticks, ensure_ascii=False), json.dumps(head), check_id))

    def form(self, check_id: str, body: Mapping[str, Any], me: Person) -> None:
        """What no file has, for the origin file. Only what is sent is changed."""
        with self._asking(check_id, me) as (r, asked, _):
            if r["kind"] != ORIGIN:
                raise DocError("This check has no such form.", 422)
            form = asked["form"]
            for k, v in _pairs(body.get("company") or {}, "The factory"):
                if k not in {"Factory", "Registration no", "Address"}:
                    raise DocError("There is no such field.", 422)
                form.setdefault("company", {})[k] = words_of(v, 300, k)
            for code, fields in _pairs(body.get("products") or {}, "The products"):
                mine = form.setdefault("products", {}).setdefault(words_of(code, 120), {})
                for k, v in _pairs(fields, "The product"):
                    if k not in origin.FORM:
                        raise DocError("There is no such field.", 422)
                    label = origin._COLUMN[k]
                    mine[k] = number_of(v, label) if k in {"labour", "overhead", "other", "profit", "fob"} else day_of(v, label) if k in {"rule", "approved_on", "until"} else words_of(v, 120, label)
            for part, fields in _pairs(body.get("parts") or {}, "The parts"):
                mine = form.setdefault("parts", {}).setdefault(words_of(part, 120), {})
                for k, v in _pairs(fields, "The part"):
                    if k not in {"hs", "country", "paper"}:
                        raise DocError("There is no such field.", 422)
                    text = words_of(v, 80, k)
                    if k == "country" and text and not (text := bl.country(text)):
                        raise DocError(f"{v} is not a country that is known here. Write it like China or CN.", 422)
                    mine[k] = text
            for currency, rate in _pairs(body.get("rates") or {}, "The rates"):
                value = number_of(rate, "The rate")
                if value.startswith("-") or value == "0":
                    raise DocError("The rate has to be more than 0.", 422)
                form.setdefault("rates", {})[_currency(currency)] = value

    def approve(self, check_id: str, code: str, on: Any, until: Any, me: Person) -> None:
        """MITI said yes. What is bought now is kept, so that a change of supplier shows later."""
        with self._asking(check_id, me) as (r, asked, _):
            product = next((p for p in bills_work.unz(r["result"]).get("products", []) if p["code"] == code), None)
            if product is None:
                raise DocError("There is no such product in this check.", 404)
            if product["state"] in {"papers", "fails", "stop"}:
                raise DocError("Only a product with nothing missing that passes can be marked as approved.", 422)
            if not (when := day_of(on, "The day of approval")) or not (end := day_of(until, "The last day")) or end <= when:
                raise DocError("Write the day of approval, and a later day until when it counts.", 422)
            form = asked["form"]
            form.setdefault("products", {}).setdefault(code, {}).update({"approved_on": when, "until": end})
            form["approved"] = [a for a in form.get("approved", []) if a[0] != code] + [[code, x["part"], x["supplier"], x["country"], x["value"]] for x in product["lines"]]

    def drop(self, check_id: str, me: Person, *, back: bool = False) -> None:
        r = self._row(check_id, me.id, gone=back)
        with self.db() as db:
            db.execute("UPDATE checks SET gone_at = ? WHERE id = ?", (None if back else activity.now(), check_id))
        self._told(me, "checks.back" if back else "checks.delete", check_id, r["private_to"])

    # -- what is made from it

    def lines(self, check_id: str, doc_id: str, start: int, viewer: str) -> dict[str, Any]:
        r = self._row(check_id, viewer)
        files = self._bodies(check_id, str(doc_id).split("|")[0] or "none")
        if not files:
            raise DocError("That document is not in this check any more.", 404)
        return self._work(r, json.loads(r["asked"]), files, "lines", doc=doc_id, start=max(0, start))[0]

    def excel(self, check_id: str, me: Person, product: str = "") -> dict[str, Any]:
        r = self._opened(check_id, me.id)
        told, (data,) = self._work(r, json.loads(r["asked"]), self._bodies(check_id), "excel", title=r["title"], example=bool(r["example"]), ticks=json.loads(r["ticks"]), product=product)
        name = r["title"] if r["kind"] == BILLS else f"Cost analysis {product}"
        name = " ".join(re.sub(r"[^\w .,()-]+", " ", name).split())[:100] or "Check"
        return self.files.add(f"{name}.xlsx", data, me.name)

    def example(self, me: Person) -> str:
        """The made-up factory. Its files are read into the check only: they never stand in the company's list of files."""
        names = [p for p in sorted(EXAMPLES.iterdir()) if p.name not in FOR_ORIGIN and (file_scan.ready() or p.suffix != ".jpg")]
        made_up = {f"example-{n}": p for n, p in enumerate(names)}
        return self.new(BILLS, list(made_up), me, lambda i: (made_up[i].name, file_read.read(made_up[i].name, made_up[i].read_bytes()), ""), title="Made-up example: bills of November", example=True)


def _pairs(value: Any, what: str) -> list[tuple[str, Any]]:
    if not isinstance(value, Mapping) or len(value) > 500 or not all(isinstance(k, str) for k in value):
        raise DocError(f"{what} did not come in the right form.", 422)
    return list(value.items())


def _currency(value: Any) -> str:
    text = words_of(value, 12, "The currency").upper()
    got = bl._CURRENCY.get(text, text)
    if got and not re.fullmatch(r"[A-Z]{3}", got):
        raise DocError("Write the currency with three letters, such as MYR or CNY.", 422)
    return got


_LIKE = re.compile(r"invois|invoice|\binv\b|\bbills?\b|发票|purchase|\bpo\b|\borders?\b|pesanan|订单|采购|deliver|\bdo\b|\bgrn\b|received|penghantaran|penerimaan|送货|收货|credit note|nota kredit|\bbom\b|parts? list|senarai bahan|物料清单", re.I)


def looks_like_one(name: str) -> bool:
    """By its name alone, to offer the job. What it is, is decided when it is read."""
    return _LIKE.search(re.sub(r"[_\-.\d]+", " ", name)) is not None and not re.search(r"^cost analysis|tables\.xlsx$", name, re.I)
