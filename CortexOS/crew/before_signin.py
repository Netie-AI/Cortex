"""What was written before sign-in was on, and the one press that gives it to the first owner.

A copy without sign-in has one person, "person", and keeps its private threads and their files under that
name. Once sign-in is on nobody is called that, so they would be out of everyone's reach. The first
owner is that person. Every value that is changed is noted, so ``unclaim`` puts it all back for a return
to a release or a setting without sign-in:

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
#: (table, column that names the person, other columns of the same row that follow it)
COLUMNS = (("bot_profiles", "room"), ("said", "person_id"), ("said", "room"), ("said", "name"), ("files", "private_to"),
           ("cards", "private_to"), ("known", "private_to"), ("films", "private_to"), ("links", "private_to"))  # fmt: skip


@contextmanager
def _open(path: Path) -> Iterator[sqlite3.Connection]:
    db = sqlite3.connect(path, timeout=20)
    try:
        with db:
            yield db
    finally:
        db.close()


def _places(folder: Path) -> Iterator[tuple[Path, str, str]]:
    for path in sorted(folder.rglob("*.db")):
        if path.name == NOTES:
            continue
        with _open(path) as db:
            found = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            have = [(t, c) for t, c in COLUMNS if t in found and c in {r[1] for r in db.execute(f"PRAGMA table_info({t})")}]
        for table, column in have:
            yield path, table, column


def waiting(folder: Path) -> dict[str, int]:
    """How many chats and files still belong to nobody who can sign in."""
    out = {"chats": 0, "files": 0}
    for path, table, column in _places(folder):
        key = {("bot_profiles", "room"): "chats", ("files", "private_to"): "files"}.get((table, column))
        if key:
            with _open(path) as db:
                out[key] += db.execute(f"SELECT count(*) FROM {table} WHERE {column} = ?", (ALONE,)).fetchone()[0]
    return out


def claim(folder: Path, person_id: str, name: str) -> dict[str, int]:
    got = waiting(folder)
    for path, table, column in list(_places(folder)):
        new = name if column == "name" else person_id
        with _open(path) as db:
            rows = [r[0] for r in db.execute(f"SELECT rowid FROM {table} WHERE {column} = ?", (ALONE,))]
            if not rows:
                continue
            # Noted first: a stop between the two lines leaves a note that undoes nothing, never a change with none.
            with _open(folder / NOTES) as notes:
                notes.execute("CREATE TABLE IF NOT EXISTS taken (db TEXT, tbl TEXT, col TEXT, row INTEGER)")
                notes.executemany("INSERT INTO taken VALUES (?, ?, ?, ?)", [(str(path.relative_to(folder)), table, column, r) for r in rows])
            db.executemany(f"UPDATE {table} SET {column} = ? WHERE rowid = ?", [(new, r) for r in rows])
    return got


def unclaim(folder: Path) -> int:
    """Put back every value ``claim`` changed. Returns how many."""
    folder = Path(folder)
    if not (folder / NOTES).is_file():
        return 0
    with _open(folder / NOTES) as notes:
        rows = notes.execute("SELECT db, tbl, col, row FROM taken").fetchall()
    for name, table, column, row in rows:
        if (table, column) not in COLUMNS:
            continue
        with _open(folder / name) as db:
            db.execute(f"UPDATE {table} SET {column} = ? WHERE rowid = ?", (ALONE, row))
    with _open(folder / NOTES) as notes:
        notes.execute("DELETE FROM taken")
    return len(rows)


def build_router(store: signin.SigninStore, folder: Path) -> APIRouter:
    router = APIRouter(prefix="/crew/signin")

    def first() -> signin.Person | None:
        here = signin.current()
        return here if here is not None and here.id == store.first_id() else None

    # Plain functions: FastAPI runs them in threads, so reading the files does not hold the server.
    @router.get("/before")
    def before() -> dict[str, Any]:
        return waiting(folder) if first() else {"chats": 0, "files": 0}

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
