"""What was written before sign-in was on, and the one press that gives it to the first owner.

A copy without sign-in has one person, "person", and everything of its own is kept under that name: private threads, past
work, drawings, booking pages. Once sign-in is on nobody is called that, so it would be out of everyone's reach. The first
owner is that person. Every value that is changed is noted, so ``unclaim`` puts it all back for a return
to a release or a setting without sign-in, together with what the owner made since:

    python -m CortexOS.crew.before_signin unclaim <data folder>
"""

from __future__ import annotations

import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from CortexOS.crew import pointer_hands, signin
from CortexOS.crew.netie_brain import ALONE

NOTES = "before_signin.db"
#: Columns that say whose a thing is, by their name, in every database. By name and not table by table: the list of tables was
#: written once, and what came after it (past work, flows, jobs, booking pages) stayed out of everyone's reach.
IDS = frozenset({"owner", "private_to", "person", "person_id", "by_person", "by_id", "started_by", "star", "host", "who_id", "last_owner", "taken_by"})
NAMES = frozenset({"owner_name", "host_name", "taken_name", "by_name", "for_person"})
#: The same in a column that is called something else.
ALSO = {("netie.db", "said", "room"): "id", ("netie.db", "said", "name"): "name", ("crew.db", "bot_profiles", "room"): "id"}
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
    if file == RECORDS:
        return "name" if column == "owner" else ""
    if (file, table, column) == SEARCH:
        return "marks"
    return ALSO.get((file, table, column)) or ("id" if column in IDS else "name" if column in NAMES else "")


def _places(folder: Path) -> Iterator[tuple[Path, str, str, str]]:
    for path in sorted(folder.rglob("*.db")):
        if path.name in NOT:
            continue
        with _open(path) as db:
            tables = db.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall()
            plain = [n for n, sql in tables if not sql.upper().startswith("CREATE VIRTUAL") and "WITHOUT ROWID" not in sql.upper()]
            have = [(t, r[1], what) for t in plain for r in db.execute(f'PRAGMA table_info("{t}")') if (what := _what(path.name, t, r[1]))]
        for table, column, what in have:
            yield path, table, column, what


def _theirs(path: Path, table: str, column: str, what: str) -> list[tuple[int, str]]:
    """The rows that belong to the one person of before, and what stands there now."""
    if what == "marks":
        where, args = f'instr("{column}", ?)', (f"|{ALONE}|",)
    elif path.name == RECORDS:
        where, args = f'"{column}" IN (?, ?)', (ALONE, "me")
    else:
        where, args = f'"{column}" = ?', (ALONE,)
    with _open(path) as db:
        return db.execute(f'SELECT rowid, "{column}" FROM "{table}" WHERE {where}', args).fetchall()


def waiting(folder: Path) -> dict[str, int]:
    """How much still belongs to nobody who can sign in: private chats, files, and other things kept for one person."""
    out, rows = {"chats": 0, "files": 0, "more": 0}, set()
    for path, table, column, what in _places(folder):
        got = _theirs(path, table, column, what) if column == "for_person" or column in {"owner", "private_to", "room"} and what == "id" else []
        if (table, column) == ("bot_profiles", "room"):
            out["chats"] += len(got)
        elif (table, column) == ("files", "private_to"):
            out["files"] += len(got)
        elif table != "said":  # what was said is part of the chats
            rows |= {(path, table, r) for r, _ in got}
    return {**out, "more": len(rows)}


def claim(folder: Path, person_id: str, name: str) -> dict[str, int]:
    got = waiting(folder)
    for path, table, column, what in list(_places(folder)):
        rows = _theirs(path, table, column, what)
        if not rows:
            continue
        new = {"id": lambda _was: person_id, "name": lambda _was: name, "marks": lambda was: was.replace(f"|{ALONE}|", f"|{person_id}|")}[what]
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
            if not _what(Path(r["db"]).name, r["tbl"], r["col"]) or not (folder / r["db"]).is_file():
                continue
            with _open(folder / r["db"]) as db:
                count += db.execute(
                    f'UPDATE OR IGNORE "{r["tbl"]}" SET "{r["col"]}" = ? WHERE rowid = ? AND (? IS NULL OR "{r["col"]}" = ?)',
                    (r.get("was") or ALONE, r["row"], r.get("now"), r.get("now")),
                ).rowcount
        with _open(folder / NOTES) as notes:
            notes.execute("DELETE FROM taken")
    first = signin.SigninStore(folder).first_id() if (folder / "signin.db").is_file() else ""
    for path, table, column, what in list(_places(folder)) if first else []:
        if what not in {"id", "marks"}:
            continue
        put, where, args = (f'replace("{column}", ?, ?)', f'instr("{column}", ?)', (f"|{first}|", f"|{ALONE}|", f"|{first}|")) if what == "marks" else ("?", f'"{column}" = ?', (ALONE, first))
        with _open(path) as db:
            count += db.execute(f'UPDATE OR IGNORE "{table}" SET "{column}" = {put} WHERE {where}', args).rowcount
    return count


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
    if len(sys.argv) != 3 or sys.argv[1] != "unclaim":
        raise SystemExit("usage: python -m CortexOS.crew.before_signin unclaim <data folder>")
    print(f"put back {unclaim(Path(sys.argv[2]))} values")
