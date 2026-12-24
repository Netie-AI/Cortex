"""Saved checks: which files, what a person put right, what was found, and what was said to it.

A check is kept with the files of the company (``docs.db``) and holds what was read of each file, so it opens at once, a picture is
read only once, and a file that is deleted later takes nothing away from it. Everything found is worked out again from that whenever
a file is added or something is put right; the answers of people stay with what they were given to. When the money of a finding changes
after somebody answered it, the finding is open again.

A check that uses somebody's private file is theirs alone, and so is all that is made from it.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import uuid
import zlib
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from CortexOS.crew import activity, ask_store, day, file_read, gather_clean, origin
from CortexOS.crew import bills_lines as bl
from CortexOS.crew import bills_make as make
from CortexOS.crew import bills_match as bm
from CortexOS.crew.docs_files import Files
from CortexOS.crew.docs_text import DocError
from CortexOS.crew.netie_brain import Person

BILLS, ORIGIN = "bills", "origin"
MOST_FILES, MOST_LINES = 60, 250_000
EXAMPLES = Path(__file__).with_name("bills_example")
FOR_ORIGIN = ("Parts list.xlsx", "Supplier invoices 2026.xlsx", "Products and costs.xlsx")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS checks (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, who TEXT NOT NULL, at TEXT NOT NULL, changed_at TEXT NOT NULL, private_to TEXT NOT NULL,
    example INTEGER NOT NULL, asked TEXT NOT NULL, ticks TEXT NOT NULL, seen TEXT NOT NULL, result BLOB NOT NULL, gone_at TEXT
);
CREATE TABLE IF NOT EXISTS check_files (check_id TEXT NOT NULL, n INTEGER NOT NULL, file_id TEXT NOT NULL, name TEXT NOT NULL, body BLOB NOT NULL, PRIMARY KEY (check_id, file_id));
"""
_ID = re.compile(r"[0-9a-f]{12}")
#: file id -> (name, what was read, whose it is alone)
Reads = Callable[[str], tuple[str, file_read.FileText, str]]


def _z(value: Any) -> bytes:
    return zlib.compress(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace"), 3)


def _unz(value: bytes) -> Any:
    return json.loads(zlib.decompress(value))


def _finite(value: Any) -> Any:
    """An amount that is not known is nothing, and not a word that JSON does not have."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Mapping):
        return {k: _finite(v) for k, v in value.items()}
    return [_finite(v) for v in value] if isinstance(value, list | tuple) else value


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


class Checks:
    def __init__(self, files: Files) -> None:
        self.files, self.db = files, files.docs.db
        with self.db() as db:
            for one in _SCHEMA.split(";\n"):
                if one.strip():
                    db.execute(one)

    # -- reading

    def _row(self, check_id: Any, viewer: str, *, gone: bool = False) -> sqlite3.Row:
        row = None
        if _ID.fullmatch(str(check_id)):
            with self.db() as db:
                row = db.execute("SELECT * FROM checks WHERE id = ? AND private_to IN ('', ?)", (check_id, viewer)).fetchone()
        if row is None or bool(row["gone_at"]) != gone:
            raise DocError("There is no check with that address.", 404)
        return row  # type: ignore[no-any-return]

    def listing(self, viewer: str) -> list[dict[str, Any]]:
        with self.db() as db:
            rows = db.execute("SELECT * FROM checks WHERE gone_at IS NULL AND private_to IN ('', ?) ORDER BY changed_at DESC LIMIT 200", (viewer,)).fetchall()
        return [self._head(r) for r in rows]

    def _head(self, r: sqlite3.Row, result: Any = None, ticks: Any = None) -> dict[str, Any]:
        result = _unz(r["result"]) if result is None else result
        ticks = json.loads(r["ticks"]) if ticks is None else ticks
        out = {"id": r["id"], "kind": r["kind"], "title": r["title"], "who": r["who"], "at": r["at"], "changed_at": r["changed_at"], "private": bool(r["private_to"]), "example": bool(r["example"]), "files": [f["id"] for f in result["files"]]}
        if r["kind"] == BILLS:
            open_ = [f for f in result["findings"] if f["risk"] and not self._tick(ticks, f).get("state")]
            out |= {"totals": make.totals(result["findings"], self._ticks(ticks, result["findings"])), "open": len(open_)}
        else:
            out |= {"products": len(result["products"]), "ready": sum(1 for p in result["products"] if p["state"] in {"ready", "valid"}), "open": sum(1 for p in result["products"] if p["state"] not in {"ready", "valid"})}
        return out

    @staticmethod
    def _tick(ticks: Mapping[str, Any], f: Mapping[str, Any]) -> dict[str, Any]:
        """The answer to a finding, as long as its money is what it was then."""
        got = ticks.get(f["id"]) or {}
        return got if got.get("money", f["money"]) == f["money"] else {"was": got.get("state"), "reason": got.get("reason", ""), "money": got["money"]}

    def _ticks(self, ticks: Mapping[str, Any], findings: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
        return {f["id"]: got for f in findings if (got := self._tick(ticks, f))}

    def view(self, check_id: str, viewer: str) -> dict[str, Any]:
        r = self._row(check_id, viewer)
        result, asked = _unz(r["result"]), json.loads(r["asked"])
        ticks = json.loads(r["ticks"])
        out = {**self._head(r, result, ticks), "files": result["files"], "docs": result["docs"], "settings": asked["settings"], "form": asked["form"]}
        if r["kind"] == ORIGIN:
            if result["today"] != day.today().isoformat():  # an approval may have ended since
                result = self._work(ORIGIN, check_id, asked)
            return {**out, **{k: result[k] for k in ("products", "errors", "missing", "loose", "company", "currencies", "today")}}
        findings, seen = result["findings"], json.loads(r["seen"])
        ticked = self._ticks(ticks, findings)
        news = [f["id"] for f in findings if seen is not None and seen.get(f["id"]) != f["money"]]
        return {**out, "findings": [{**f, "tick": ticked.get(f["id"], {}), "new": f["id"] in set(news)} for f in findings], "news": len(news), "again": seen is not None, "kinds": make.by_kind(make.open_findings(findings, ticked)), **{k: result[k] for k in ("small", "once", "counts", "billed", "not_checked")}, "messages": make.messages(result["docs"], findings, ticked)}

    # -- working it out

    def _docs(self, check_id: str, asked: Mapping[str, Any]) -> tuple[list[dict[str, Any]], list[bl.Doc]]:
        with self.db() as db:
            rows = db.execute("SELECT * FROM check_files WHERE check_id = ? ORDER BY n", (check_id,)).fetchall()
        files, docs = [], []
        for row in rows:
            read = ask_store.unpack(row["body"])
            mine = bl.documents(row["file_id"], row["name"], read, asked["fixes"])
            docs += mine
            files.append({"id": row["file_id"], "name": row["name"], "kind": read.kind})
        if sum(len(d["lines"]) for d in docs) > MOST_LINES:
            raise DocError(f"These files hold more than {MOST_LINES:,} lines together. Take a shorter time, such as one month.", 413)
        return files, docs

    def _work(self, kind: str, check_id: str, asked: Mapping[str, Any]) -> dict[str, Any]:
        files, docs = self._docs(check_id, asked)
        found = bm.run(docs, asked["settings"]) if kind == BILLS else origin.run(docs, asked["form"], day.today().isoformat())
        return {**_finite(found), "files": files, "docs": [{**{k: v for k, v in d.items() if k not in {"lines", "said"}}, "count": len(d["lines"]), "unsure_lines": sum(1 for x in d["lines"] if x.get("unsure"))} for d in docs]}

    def _keep(self, check_id: str, kind: str, asked: Mapping[str, Any], *, seen: Any = ..., title: str = "") -> None:
        result = self._work(kind, check_id, asked)
        with self.db() as db:
            db.execute("UPDATE checks SET asked = ?, result = ?, changed_at = ? WHERE id = ?", (json.dumps(asked, ensure_ascii=False), _z(result), activity.now(), check_id))
            if seen is not ...:
                db.execute("UPDATE checks SET seen = ? WHERE id = ?", (json.dumps(seen), check_id))
            if title:
                db.execute("UPDATE checks SET title = ? WHERE id = ?", (title, check_id))

    # -- changing

    def new(self, kind: str, file_ids: Sequence[str], me: Person, reads: Reads, *, title: str = "", example: bool = False, private_to: str = "") -> str:
        if kind not in {BILLS, ORIGIN}:
            raise DocError("Choose Match bills or Origin file.", 422)
        ids = self._ids(file_ids)
        got = [(i, *reads(i)) for i in ids]
        mine = private_to or (me.id if any(p for *_, p in got) else "")
        check_id, now = uuid.uuid4().hex[:12], activity.now()
        asked = {"settings": {"home": "MYR", "tolerance": "0", "same": {}}, "fixes": {}, "form": {}}
        name = words_of(title, 120, "The name") or f"{'Bills' if kind == BILLS else 'Origin files'} {day.today():%-d %b %Y}"
        empty = {"files": [], "docs": [], "findings": [], "products": []}
        with self.db() as db:
            db.execute("INSERT INTO checks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', 'null', ?, ?)", (check_id, kind, name, me.name, now, now, mine, int(example), json.dumps(asked), _z(empty), now))
            self._put_files(db, check_id, got)
        try:
            self._keep(check_id, kind, asked)
        except BaseException:
            with self.db() as db:
                db.execute("DELETE FROM check_files WHERE check_id = ?", (check_id,))
                db.execute("DELETE FROM checks WHERE id = ?", (check_id,))
            raise
        with self.db() as db:
            db.execute("UPDATE checks SET gone_at = NULL WHERE id = ?", (check_id,))
        self._told(me, "checks.new", check_id, mine)
        return check_id

    @staticmethod
    def _ids(file_ids: Any) -> list[str]:
        if not isinstance(file_ids, list) or not file_ids or not all(isinstance(i, str) for i in file_ids):
            raise DocError("Choose the files first: orders, deliveries and supplier invoices.", 422)
        ids = list(dict.fromkeys(file_ids))
        if len(ids) > MOST_FILES:
            raise DocError(f"That is {len(ids)} files. One check takes {MOST_FILES} at most.", 422)
        return ids

    @staticmethod
    def _put_files(db: sqlite3.Connection, check_id: str, got: Sequence[tuple[str, str, file_read.FileText, str]]) -> None:
        n = db.execute("SELECT COALESCE(MAX(n), 0) AS n FROM check_files WHERE check_id = ?", (check_id,)).fetchone()["n"]
        db.executemany("INSERT INTO check_files VALUES (?, ?, ?, ?, ?)", [(check_id, n + k, i, name, ask_store.pack(read)) for k, (i, name, read, _) in enumerate(got, 1)])

    def _told(self, me: Person, action: str, check_id: str, private_to: str) -> None:
        self.files.docs.told("Somebody" if private_to else me.name, action, "" if private_to else f"check {check_id}")

    def add(self, check_id: str, file_ids: Any, me: Person, reads: Reads) -> int:
        """New files come in and everything is held against each other again. What was not there before is marked as new. How many were new files."""
        r = self._row(check_id, me.id)
        have = {f["id"] for f in _unz(r["result"])["files"]}
        ids = [i for i in self._ids(file_ids) if i not in have]
        if len(have) + len(ids) > MOST_FILES:
            raise DocError(f"One check takes {MOST_FILES} files at most. Start a new one for the next month.", 422)
        got = [(i, *reads(i)) for i in ids]
        for _, name, _, private in got:
            if private and not r["private_to"]:
                raise DocError(f"Everybody in the company sees this check, and {name} is only yours. Start a new check for it.", 422)
        if not got:
            return 0
        seen = {f["id"]: f["money"] for f in _unz(r["result"])["findings"]} if r["kind"] == BILLS else None
        with self.db() as db:
            self._put_files(db, check_id, got)
        try:
            self._keep(check_id, r["kind"], json.loads(r["asked"]), seen=seen)
        except BaseException:
            with self.db() as db:
                db.executemany("DELETE FROM check_files WHERE check_id = ? AND file_id = ?", [(check_id, i) for i in ids])
            raise
        self._told(me, "checks.files", check_id, r["private_to"])
        return len(got)

    def without(self, check_id: str, file_id: str, me: Person) -> None:
        r = self._row(check_id, me.id)
        with self.db() as db:
            if db.execute("SELECT COUNT(*) AS n FROM check_files WHERE check_id = ?", (check_id,)).fetchone()["n"] < 2:
                raise DocError("Keep at least one file, or delete the check.", 422)
            db.execute("DELETE FROM check_files WHERE check_id = ? AND file_id = ?", (check_id, file_id))
        self._keep(check_id, r["kind"], json.loads(r["asked"]))

    def fix(self, check_id: str, body: Mapping[str, Any], me: Person) -> None:
        """What a person says about one document: its kind, its columns, what stands at its head, or one cell of a line."""
        r = self._row(check_id, me.id)
        asked = json.loads(r["asked"])
        doc = next((d for d in _unz(r["result"])["docs"] if d["id"] == body.get("doc")), None)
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
        self._keep(check_id, r["kind"], asked)

    def set(self, check_id: str, body: Mapping[str, Any], me: Person) -> None:
        r = self._row(check_id, me.id)
        asked, title = json.loads(r["asked"]), ""
        settings = asked["settings"]
        if "tolerance" in body:
            settings["tolerance"] = number_of(body["tolerance"], "The limit") or "0"
            if settings["tolerance"].startswith("-"):
                raise DocError("The limit has to be 0 or more.", 422)
        if "home" in body:
            settings["home"] = _currency(body["home"]) or "MYR"
        if "title" in body:
            title = words_of(body["title"], 120, "The name")
            if not title:
                raise DocError("Give it a name.", 422)
        self._keep(check_id, r["kind"], asked, title=title)

    def same(self, check_id: str, line: Any, key: Any, me: Person) -> None:
        """A person says what a line belongs to. An empty key takes it back."""
        r = self._row(check_id, me.id)
        asked = json.loads(r["asked"])
        if not isinstance(line, str) or len(line) > 300 or not isinstance(key, str) or len(key) > 300:
            raise DocError("Choose one from the list.", 422)
        if r["kind"] == ORIGIN:
            where = asked["form"].setdefault("same", {})
        else:
            where = asked["settings"]["same"]
            if key and key not in {m["key"] for f in _unz(r["result"])["findings"] for m in f["may"] if f["line"] == line}:
                raise DocError("Choose one from the list.", 422)
        if key:
            where[line] = key
        else:
            where.pop(line, None)
        self._keep(check_id, r["kind"], asked)

    def tick(self, check_id: str, ids: Any, state: Any, reason: Any, me: Person) -> None:
        r = self._row(check_id, me.id)
        if state not in make.TICKS or not isinstance(ids, list) or not ids:
            raise DocError("Choose what to say to it.", 422)
        said = words_of(reason, 300, "The reason")
        if state == make.IGNORED and not said:
            raise DocError("Say in a few words why this is fine. It is kept beside it.", 422)
        findings, ticks = {f["id"]: f for f in _unz(r["result"])["findings"]}, json.loads(r["ticks"])
        if any(i not in findings for i in ids):
            raise DocError("One of these is not here any more. This is the latest.", 409)
        for i in ids:
            if state:
                ticks[i] = {"state": state, "reason": said, "who": me.name, "at": activity.now(), "money": findings[i]["money"]}
            else:
                ticks.pop(i, None)
        with self.db() as db:
            db.execute("UPDATE checks SET ticks = ? WHERE id = ?", (json.dumps(ticks, ensure_ascii=False), check_id))

    def form(self, check_id: str, body: Mapping[str, Any], me: Person) -> None:
        """What no file has, for the origin file. Only what is sent is changed."""
        r = self._row(check_id, me.id)
        if r["kind"] != ORIGIN:
            raise DocError("This check has no such form.", 422)
        asked = json.loads(r["asked"])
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
        self._keep(check_id, ORIGIN, asked)

    def approve(self, check_id: str, code: str, on: Any, until: Any, me: Person) -> None:
        """MITI said yes. What is bought now is kept, so that a change of supplier shows later."""
        r = self._row(check_id, me.id)
        product = next((p for p in _unz(r["result"]).get("products", []) if p["code"] == code), None)
        if product is None:
            raise DocError("There is no such product in this check.", 404)
        if product["state"] in {"papers", "fails", "stop"}:
            raise DocError("Only a product with nothing missing that passes can be marked as approved.", 422)
        if not (when := day_of(on, "The day of approval")) or not (end := day_of(until, "The last day")) or end <= when:
            raise DocError("Write the day of approval, and a later day until when it counts.", 422)
        asked = json.loads(r["asked"])
        form = asked["form"]
        form.setdefault("products", {}).setdefault(code, {}).update({"approved_on": when, "until": end})
        form["approved"] = [a for a in form.get("approved", []) if a[0] != code] + [[code, x["part"], x["supplier"], x["country"], x["value"]] for x in product["lines"]]
        self._keep(check_id, ORIGIN, asked)

    def drop(self, check_id: str, me: Person, *, back: bool = False) -> None:
        r = self._row(check_id, me.id, gone=back)
        with self.db() as db:
            db.execute("UPDATE checks SET gone_at = ? WHERE id = ?", (None if back else activity.now(), check_id))
        if r["example"]:  # the made-up files go and come back with it
            for f in _unz(r["result"])["files"]:
                try:
                    self.files.drop(f["id"].removeprefix("own-"), me.name, back=back, viewer=me.id)
                except DocError:
                    pass
        self._told(me, "checks.back" if back else "checks.delete", check_id, r["private_to"])

    # -- what is made from it

    def lines(self, check_id: str, doc_id: str, start: int, viewer: str) -> dict[str, Any]:
        r = self._row(check_id, viewer)
        doc = next((d for d in self._docs(check_id, json.loads(r["asked"]))[1] if d["id"] == doc_id), None)
        if doc is None:
            raise DocError("That document is not in this check any more.", 404)
        start = max(0, start)
        rows = [{**bm.evidence(doc, x), "row": x["row"], "unread": x.get("unread", {}), "yours": x.get("yours", [])} for x in doc["lines"][start : start + 100]] if doc["kind"] in {bl.ORDER, bl.DELIVERY, bl.INVOICE, bl.CREDIT} else [{"row": x["row"], "cells": [[bl._LABELS.get(k, k), str(v)] for k, v in x.items() if k in bl.FIELDS], "where": bl.where(doc, x), "check": [], "unread": x.get("unread", {}), "yours": []} for x in doc["lines"][start : start + 100]]
        return {"rows": rows, "total": len(doc["lines"]), "start": start}

    def excel(self, check_id: str, me: Person, product: str = "") -> dict[str, Any]:
        r = self._row(check_id, me.id)
        asked = json.loads(r["asked"])
        result = _unz(r["result"])
        if r["kind"] == BILLS:
            _, docs = self._docs(check_id, asked)
            fresh = bm.run(docs, asked["settings"])  # also puts on each line how it was matched
            data = make.workbook({"title": r["title"], "example": r["example"], **asked["settings"]}, docs, fresh, self._ticks(json.loads(r["ticks"]), fresh["findings"]), day.today().isoformat())
            name = r["title"]
        else:
            _, docs = self._docs(check_id, asked)
            whole = origin.run(docs, asked["form"], day.today().isoformat())
            one = next((p for p in whole["products"] if p["code"] == product), None)
            if one is None:
                raise DocError("There is no such product in this check.", 404)
            data, name = origin.workbook(one, whole["company"], whole["today"], example=bool(r["example"])), f"Cost analysis {product}"
        name = " ".join(re.sub(r"[^\w .,()-]+", " ", name).split())[:100] or "Check"
        return self.files.add(f"{name}.xlsx", data, me.name, made_from=[(f["id"], f["name"]) for f in result["files"]][:20], private_to=r["private_to"])

    def example(self, kind: str, me: Person, reads: Reads) -> str:
        """The invented factory. Its files are this person's alone, and go away with the check."""
        names = [p for p in sorted(EXAMPLES.iterdir()) if (p.name in FOR_ORIGIN) == (kind == ORIGIN)]
        kept = [self.files.add(p.name, p.read_bytes(), me.name, private_to=me.id, note="Invented example.")["id"] for p in names]
        return self.new(kind, kept, me, reads, title="Example: bills of November" if kind == BILLS else "Example: origin files", example=True, private_to=me.id)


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
