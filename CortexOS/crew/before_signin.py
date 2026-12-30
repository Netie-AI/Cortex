"""What was written before sign-in was on, and the one press that gives it to the first owner.

A copy without sign-in has one person, "person", and everything of its own is kept under that name: private threads, past
work, drawings, booking pages. Once sign-in is on nobody is called that, so it would be out of everyone's reach. The first
owner is that person.

A return to an older program keeps sign-in on, and this comes first, with the newer program still in place:

    python -m CortexOS.crew.before_signin older <data folder>

Every value that the press changes is noted, so ``unclaim`` puts it all back, together with what the owner made since,
for a company that goes back to having no sign-in at all:

    python -m CortexOS.crew.before_signin unclaim <data folder>
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from CortexOS.crew import activity, pointer_hands, signin
from CortexOS.crew.netie_brain import ALONE

NOTES = "before_signin.db"
#: Columns that say whose a thing is, by their name, in every database. By name and not table by table: the list of tables was
#: written once, and what came after it (past work, flows, jobs, booking pages) stayed out of everyone's reach.
IDS = frozenset({"owner", "private_to", "person", "person_id", "by_person", "by_id", "started_by", "star", "host", "who_id", "last_owner", "taken_by", "link_by"})
#: Who made, changed or answered something is kept by name.
NAMES = frozenset({"owner_name", "host_name", "taken_name", "by_name", "who_name", "for_person", "who", "by", "made_by", "changed_by", "created_by",
                   "updated_by", "ended_by", "decided_by", "answered_by", "opened_by", "by_whom", "on_by", "gone_by"})
#: The columns that say whose, and not only who made or changed it.
_WHOSE = IDS | {"owner_name", "host_name", "taken_name", "by_name", "for_person", "room", "name", "may"}
#: The same in a column that is called something else, or one that holds the id where its name would say a name.
ALSO = {("netie.db", "said", "room"): "id", ("netie.db", "said", "name"): "name", ("crew.db", "bot_profiles", "room"): "id", ("laptop.db", "yeses", "who"): "id"}
#: A customer, a deal or a task is somebody's by name, and "me" would be somebody else to the next person who reads it.
RECORDS = "company.db"
#: Of the search: who may find a thing, as "|one|two|".
SEARCH = ("find.db", "may", "who")
#: The people themselves, and what everybody did: that stays as it was written.
NOT = frozenset({"signin.db", "activity.db", NOTES})


@contextmanager
def _open(path: Path) -> Iterator[sqlite3.Connection]:
    db = sqlite3.connect(path, timeout=20)
    try:
        with db:
            yield db
    finally:
        db.close()


def _what(file: str, table: str, column: str) -> str:
    """What stands in this column: the ``id`` of a person, a ``name``, the ``marks`` of the search, or nothing of the kind."""
    if file == RECORDS:  # a record is somebody's by name, never by id
        return "name" if column == "owner" or column in NAMES else ""
    if (file, table, column) == SEARCH:
        return "marks"
    return ALSO.get((file, table, column)) or ("id" if column in IDS else "name" if column in NAMES else "")


#: A cell that holds JSON with the one person somewhere in it: a record as it was, a list of who comes, the cells of a row.
_INSIDE = "typeof(\"{0}\") = 'text' AND substr(\"{0}\", 1, 1) IN ('{{', '[') AND (instr(\"{0}\", '\"person\"') OR instr(\"{0}\", '\"me\"'))"
#: The columns that hold the program's own JSON. By name, since a title or a note may be anything a person types, "{" at its start too.
_JSON = {"company.db": {"history"}, "tables.db": {"rows", "changes", "views", "suggestions"}, "calendar.db": {"events", "changes", "pages", "suggestions"}}
_JSON_COLUMNS = frozenset({"before", "after", "body", "cells", "items", "people", "attendees"})
#: Keys inside it that hold the id of a person. ``_NAMED_BY`` keys hold a name, unless their name stands beside them.
_ID_KEYS = frozenset({"owner", "private_to", "person_id", "by_person", "by_id", "started_by", "star", "host", "who_id", "last_owner", "taken_by", "link_by"})
_NAMED_BY = NAMES | {"person"}


def _inside(node: Any, pid: str, name: str, people: frozenset[str], records: bool, key: str = "", beside: bool = False) -> Any:
    """``node`` with the one person of before written as ``pid`` or ``name``. ``people``: table columns that hold a person."""
    if isinstance(node, dict):
        if key in _NAMED_BY or key in people or key in _ID_KEYS:  # {"id": ..., "name": ...}: a person, whole
            return {k: (pid if k == "id" else name) if v == ALONE and k in {"id", "name"} else _inside(v, pid, name, people, records, k) for k, v in node.items()}
        return {k: _inside(v, pid, name, people, records, k, f"{k}_name" in node) for k, v in node.items()}
    if isinstance(node, list):
        return [_inside(v, pid, name, people, records, key, beside) for v in node]
    if not isinstance(node, str):
        return node
    if key in _JSON_COLUMNS and node[:1] in ("{", "["):  # the program's JSON kept inside JSON, and not a title that looks like it
        try:
            got = json.loads(node)
        except ValueError:
            return node
        made = _inside(got, pid, name, people, records, key)
        return node if made == got else json.dumps(made, ensure_ascii=False)
    if node != ALONE and not (records and node == "me" and key in _NAMED_BY | _ID_KEYS):
        return node
    if records and key == "owner":  # a record is somebody's by name
        return name
    if key in _ID_KEYS:
        return pid
    if key in _NAMED_BY or key in people:
        return pid if beside else name
    return node


def _person_columns(folder: Path) -> frozenset[str]:
    """The ids of the table columns whose cells hold a person."""
    out: set[str] = set()
    for path in folder.rglob("tables.db"):
        with _open(path) as db:
            try:
                for ident, body in db.execute("SELECT id, body FROM cols"):
                    if json.loads(body).get("type") == "person":
                        out.add(ident)
            except (sqlite3.Error, ValueError):
                continue
    return frozenset(out)


def _rewritten(was: str, pid: str, name: str, people: frozenset[str], path: Path, column: str) -> str:
    try:
        got = json.loads(was)
    except ValueError:
        return was
    made = _inside(got, pid, name, people, path.name == RECORDS, column if column in NAMES | _ID_KEYS else "")
    return was if made == got else json.dumps(made, ensure_ascii=False)


def _places(folder: Path, *, whole: bool = True) -> Iterator[tuple[Path, str, str, str]]:
    """``whole``: also who made and changed things, and what is kept inside other things. Without it only whose they are."""
    for path in sorted(folder.rglob("*.db")):
        if path.name in NOT:
            continue
        with _open(path) as db:
            tables = db.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall()
            plain = [n for n, sql in tables if not sql.upper().startswith("CREATE VIRTUAL") and "WITHOUT ROWID" not in sql.upper()]
            have = []
            for t in plain:
                for r in db.execute(f'PRAGMA table_info("{t}")').fetchall():
                    if what := _what(path.name, t, r[1]):
                        if whole or r[1] in _WHOSE:
                            have.append((t, r[1], what))
                    elif whole and t in _JSON.get(path.name, ()) and r[1] in _JSON_COLUMNS and db.execute(f'SELECT 1 FROM "{t}" WHERE {_INSIDE.format(r[1])} LIMIT 1').fetchone():
                        have.append((t, r[1], "inside"))
        for table, column, what in have:
            yield path, table, column, what


def _theirs(path: Path, table: str, column: str, what: str) -> list[tuple[int, str]]:
    """The rows that belong to the one person of before, and what stands there now."""
    if what == "inside":
        where, args = _INSIDE.format(column), ()
    elif what == "marks":
        where, args = f'instr("{column}", ?)', (f"|{ALONE}|",)
    elif path.name == RECORDS:
        where, args = f'"{column}" IN (?, ?)', (ALONE, "me")
    else:
        where, args = f'"{column}" = ?', (ALONE,)
    with _open(path) as db:
        return db.execute(f'SELECT rowid, "{column}" FROM "{table}" WHERE {where}', args).fetchall()


def waiting(folder: Path) -> dict[str, int]:
    """How much still belongs to nobody who can sign in: private chats, files, and other things kept for one person."""
    out, rows, traces = {"chats": 0, "files": 0, "more": 0}, set(), set()
    people = _person_columns(folder)
    pressed = False
    if (folder / NOTES).is_file():
        with _open(folder / NOTES) as notes:
            with contextlib.suppress(sqlite3.Error):
                pressed = notes.execute("SELECT 1 FROM claimed").fetchone() is not None
    # After the press only what says whose a thing is can still wait, and no file has to be read through for it on every page.
    for path, table, column, what in _places(folder, whole=not pressed):
        got = _theirs(path, table, column, what)
        if what == "inside":
            got = [(r, was) for r, was in got if _rewritten(was, "?", "?", people, path, column) != was]
        if (table, column) == ("bot_profiles", "room"):
            out["chats"] += len(got)
        elif (table, column) == ("files", "private_to"):
            out["files"] += len(got)
        elif table != "said":  # what was said is part of the chats
            (rows if what != "inside" and column in _WHOSE else traces).update((path, table, r) for r, _ in got)
    # Who made or changed a thing is counted only when nothing else waits, so that the press is still offered for it.
    return {**out, "more": len(rows) if rows or out["chats"] or out["files"] else len(traces)}


def claim(folder: Path, person_id: str, name: str) -> dict[str, int]:
    got = waiting(folder)
    people = _person_columns(folder)
    with _open(folder / NOTES) as notes:  # when, for what carries no name of its own (``owner_before``)
        notes.execute("CREATE TABLE IF NOT EXISTS claimed (name TEXT, at TEXT)")
        if not notes.execute("SELECT 1 FROM claimed").fetchone():
            notes.execute("INSERT INTO claimed VALUES (?, ?)", (name, activity.now()))
    for path, table, column, what in list(_places(folder)):
        rows = _theirs(path, table, column, what)
        if not rows:
            continue
        new = {"id": lambda _was: person_id, "name": lambda _was: name, "marks": lambda was: was.replace(f"|{ALONE}|", f"|{person_id}|"),
               "inside": partial(_rewritten, pid=person_id, name=name, people=people, path=path, column=column)}[what]
        rows = [(r, was) for r, was in rows if new(was) != was]
        # Noted first: a stop between the two lines leaves a note that undoes nothing, never a change with none.
        with _open(folder / NOTES) as notes:
            notes.execute("CREATE TABLE IF NOT EXISTS taken (db TEXT, tbl TEXT, col TEXT, row INTEGER)")
            for more in {"was", "now"} - {r[1] for r in notes.execute("PRAGMA table_info(taken)")}:
                notes.execute(f"ALTER TABLE taken ADD COLUMN {more} TEXT")
            notes.executemany("INSERT INTO taken (db, tbl, col, row, was, now) VALUES (?, ?, ?, ?, ?, ?)",
                              [(str(path.relative_to(folder)), table, column, r, was, new(was)) for r, was in rows])  # fmt: skip
        with _open(path) as db:  # what the owner has already under their own name stays, such as a mark on a chat they have opened since
            db.executemany(f'UPDATE OR IGNORE "{table}" SET "{column}" = ? WHERE rowid = ?', [(new(was), r) for r, was in rows])
    return got


def owner_before(folder: Path, made_at: str) -> str:
    """Whose a thing is that no name was ever kept with: "person" until the press, then the first owner's name for what
    was there by then, and nobody's after. A copy without sign-in has only "person"."""
    folder = Path(folder)
    if folder.parent.name == "companies":  # a further company's own folder: the press is noted one level up
        folder = folder.parent.parent
    path = folder / NOTES
    if signin.enabled() and path.is_file():
        with _open(path) as db:
            try:
                row = db.execute("SELECT name, at FROM claimed").fetchone()
            except sqlite3.Error:
                row = None
        if row:
            return str(row[0]) if str(made_at)[:19] <= str(row[1])[:19] else ""
    return ALONE


def unclaim(folder: Path) -> int:
    """Put back every value ``claim`` changed, where it still stands as it was written then: the number of a row that was taken out
    goes to the next one that comes, and that one may be somebody else's. What the first owner made since is the one person's too,
    and would be out of reach. Returns how many values."""
    folder, count = Path(folder), 0
    if (folder / NOTES).is_file():
        with _open(folder / NOTES) as notes:
            notes.row_factory = sqlite3.Row
            rows = [dict(r) for r in notes.execute("SELECT * FROM taken")]
        for r in rows:
            if not (_what(Path(r["db"]).name, r["tbl"], r["col"]) or str(r.get("was") or "")[:1] in ("{", "[")) or not (folder / r["db"]).is_file():
                continue
            with _open(folder / r["db"]) as db:
                count += db.execute(
                    f'UPDATE OR IGNORE "{r["tbl"]}" SET "{r["col"]}" = ? WHERE rowid = ? AND (? IS NULL OR "{r["col"]}" = ?)',
                    (r.get("was") or ALONE, r["row"], r.get("now"), r.get("now")),
                ).rowcount
        with _open(folder / NOTES) as notes:
            notes.execute("DELETE FROM taken")
            notes.execute("CREATE TABLE IF NOT EXISTS claimed (name TEXT, at TEXT)")
            notes.execute("DELETE FROM claimed")
    first = signin.SigninStore(folder).first_id() if (folder / "signin.db").is_file() else ""
    for path, table, column, what in list(_places(folder)) if first else []:
        if what not in {"id", "marks"}:  # a name written since stays: the older program shows it as words
            continue
        put, where, args = (f'replace("{column}", ?, ?)', f'instr("{column}", ?)', (f"|{first}|", f"|{ALONE}|", f"|{first}|")) if what == "marks" else ("?", f'"{column}" = ?', (ALONE, first))
        with _open(path) as db:
            count += db.execute(f'UPDATE OR IGNORE "{table}" SET "{column}" = {put} WHERE {where}', args).rowcount
    return count


def older(folder: Path) -> None:
    """Before an older program opens this folder: everybody is signed out, and the column of the sign-ins that older
    programs cannot write beside is taken off. This program puts it back at its next start."""
    path = Path(folder) / "signin.db"
    if not path.is_file():
        return
    with _open(path) as db:
        db.execute("DELETE FROM sessions")
        if "guest_demo" in {r[1] for r in db.execute("PRAGMA table_info(sessions)")}:
            db.execute("ALTER TABLE sessions DROP COLUMN guest_demo")


def build_router(store: signin.SigninStore, folder: Path) -> APIRouter:
    router = APIRouter(prefix="/crew/signin")

    def first() -> signin.Person | None:
        here = signin.current()
        return here if here is not None and here.id == store.first_id() else None

    # Plain functions: FastAPI runs them in threads, so reading the files does not hold the server.
    @router.get("/before")
    def before() -> dict[str, Any]:
        return waiting(folder) if first() else {"chats": 0, "files": 0, "more": 0}

    @router.post("/before")
    def take() -> dict[str, Any]:
        here = first()
        if here is None:
            raise HTTPException(403, "Only the person who set this Crew up can do this.")
        if pointer_hands.seconds_left() > 0:
            raise HTTPException(409, "A helper is using a mouse and keyboard, so this press may not be yours. Press again in a moment.")
        got = claim(folder, here.id, here.name)
        signin._record(here.name, "took over", "what was written before sign-in")
        return got

    return router


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in {"unclaim", "older"} or not Path(sys.argv[2]).is_dir():
        raise SystemExit("usage: python -m CortexOS.crew.before_signin older|unclaim <data folder>")
    if sys.argv[1] == "older":
        older(Path(sys.argv[2]))
        print("ready for the older program: keep CREW_SIGNIN=1, and everybody signs in again")
    else:
        print(f"put back {unclaim(Path(sys.argv[2]))} values")
