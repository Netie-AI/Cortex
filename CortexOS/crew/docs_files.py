"""Files: everything made here or added, in one list, with where each came from.

Files made by Crew stay with ``outputs`` and files from Set up with ``gather``: this only lists them. What
a person adds here is kept in ``docs_files/`` under a name of our own, and so is what the tools of the page Files
make from a file, with the names of the files it was made from. A file is only ever given
back as a download, never shown as a page of ours, whatever it holds.

What is made from somebody's private file is theirs alone too (``private_to``). To everybody else it is not here.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from CortexOS.crew import (
    activity,
    docs_find,
    find_index,
    gather,
    outputs,
    secret_mask,
    sqlite_columns,
)
from CortexOS.crew.docs_store import DocsStore
from CortexOS.crew.docs_text import DocError

log = logging.getLogger(__name__)

MAX_FILE = 30 * 1024 * 1024
MAX_ALL = 5 * 1024 * 1024 * 1024
NAME_ONLY = "Found by its name only."
_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, size INTEGER NOT NULL, sha TEXT NOT NULL, who TEXT NOT NULL, at TEXT NOT NULL,
    note TEXT NOT NULL, gone_at TEXT
);
"""


class Files:
    def __init__(self, docs: DocsStore, gathered: Callable[[], Any] | None = None) -> None:
        self.docs, self.gathered = docs, gathered
        self.root = docs.root / "docs_files"
        self.root.mkdir(parents=True, exist_ok=True)
        with docs.db() as db:
            db.execute(_SCHEMA)
            sqlite_columns.add(db, "files", "made_from", "TEXT NOT NULL DEFAULT ''")  # [[id, name], ...] of a file made by a tool
            sqlite_columns.add(db, "files", "private_to", "TEXT NOT NULL DEFAULT ''")

    def add(self, filename: Any, data: bytes, who: str, *, made_from: Sequence[Sequence[str]] = (), private_to: str = "", note: str = "") -> dict[str, Any]:
        """``made_from`` and ``note`` come from a tool that made it out of other files; ``private_to`` is the id of the only person who may see it."""
        try:
            name = gather.clean_filename(str(filename or ""))
        except gather.GatherError as exc:
            raise DocError(str(exc)) from exc
        if not data:
            raise DocError("This file is empty.")
        if len(data) > MAX_FILE:
            raise DocError(f"This file is too big. The limit is {MAX_FILE // 1048576} MB.", 413)
        sha = hashlib.sha256(data).hexdigest()
        with self.docs.db() as db:
            twin = db.execute("SELECT id FROM files WHERE sha = ? AND name = ? AND private_to = ? AND gone_at IS NULL", (sha, name, private_to)).fetchone()
            used = db.execute("SELECT COALESCE(SUM(size), 0) AS n FROM files").fetchone()["n"]
        if twin:
            return {**self.one(twin["id"], private_to), "again": True}
        if used + len(data) > MAX_ALL:
            raise DocError("There is no room for more files. Delete some first.", 413)
        file_id, at = uuid.uuid4().hex, activity.now()
        words, why = docs_find.words_in(name, data)
        secret_mask.in_file(words)
        part = self.root / f"{file_id}.part"
        try:
            part.write_bytes(data)
            os.replace(part, self.root / file_id)
            with self.docs.db() as db:
                db.execute(
                    "INSERT INTO files (id, name, size, sha, who, at, note, made_from, private_to) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (file_id, name, len(data), sha, who, at, note or ("" if words else NAME_ONLY), json.dumps([list(f[:2]) for f in made_from]) if made_from else "", private_to),
                )
        except BaseException:  # a file that is in no list would only take room
            part.unlink(missing_ok=True)
            (self.root / file_id).unlink(missing_ok=True)
            raise
        self._find(file_id, name, words, at, private_to)
        self._told(who, "files.make" if made_from else "files.add", file_id, private_to, readable=not why)
        return self.one(file_id, private_to)

    @staticmethod
    def _find(file_id: str, name: str, words: str, at: str, private_to: str) -> None:
        find_index.add("file", f"own-{file_id}", name, words, "Files", [private_to] if private_to else None, go=f"files/own-{file_id}", at=at)

    def _told(self, who: str, action: str, file_id: str, private_to: str, **detail: Any) -> None:
        """Everybody reads the activity list: of a private file only that there is one, not whose."""
        if private_to:
            self.docs.told("Somebody", "files.own", "")
        else:
            self.docs.told(who, action, f"file {file_id}", **detail)

    def words(self, file_id: str, viewer: str, words: str) -> None:
        """A scan was read when it was opened: from now on the search finds what stands in it."""
        row = self._row(file_id, viewer)
        if row["note"] != NAME_ONLY or not words.strip():
            return
        with self.docs.db() as db:
            db.execute("UPDATE files SET note = '' WHERE id = ?", (row["id"],))
        self._find(row["id"], row["name"], words, row["at"], row["private_to"])

    def _row(self, file_id: Any, viewer: str = "") -> sqlite3.Row:
        with self.docs.db() as db:
            row = db.execute("SELECT * FROM files WHERE id = ? AND gone_at IS NULL AND private_to IN ('', ?)", (str(file_id), viewer)).fetchone()
        if row is None:
            raise DocError("There is no file with that id.", 404)
        return row

    def one(self, file_id: Any, viewer: str = "") -> dict[str, Any]:
        return self._shown(self._row(file_id, viewer))

    @staticmethod
    def _shown(r: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": f"own-{r['id']}", "name": r["name"], "size": r["size"], "who": r["who"], "at": r["at"], "origin": "added", "note": r["note"], "url": f"/crew/docs/files/{r['id']}", "own": r["id"],
            "from": [{"id": i, "name": n} for i, n in json.loads(r["made_from"] or "[]")], "private": bool(r["private_to"]),
        }  # fmt: skip

    def path(self, file_id: Any, viewer: str = "") -> tuple[Path, str]:
        row = self._row(file_id, viewer)
        path = self.root / row["id"]
        if not path.is_file():
            raise DocError("That file is no longer on this computer.", 404)
        return path, row["name"]

    def drop(self, file_id: str, who: str, *, back: bool = False, viewer: str = "") -> None:
        with self.docs.db() as db:
            row = db.execute("SELECT * FROM files WHERE id = ? AND private_to IN ('', ?)", (file_id, viewer)).fetchone()
            if row is None or bool(row["gone_at"]) != back:
                raise DocError("There is no file with that id.", 404)
            db.execute("UPDATE files SET gone_at = ? WHERE id = ?", (None if back else activity.now(), file_id))
        if back:
            path, name = self.path(file_id, viewer)
            self._find(file_id, name, docs_find.words_in(name, path.read_bytes())[0], row["at"], row["private_to"])
        else:
            find_index.remove("file", f"own-{file_id}")
        self._told(who, "files.back" if back else "files.delete", file_id, row["private_to"])

    def listing(self, viewer: str = "") -> list[dict[str, Any]]:
        """Newest first, with those of ``viewer``'s own private work. A part that cannot be read leaves the others."""
        with self.docs.db() as db:
            out = [self._shown(r) for r in db.execute("SELECT * FROM files WHERE gone_at IS NULL AND private_to IN ('', ?) ORDER BY at DESC LIMIT 5000", (viewer,))]
        try:
            out += [
                {"id": f"made-{f['id']}", "name": f["name"], "size": f["size"], "who": f["who"], "at": f["created_at"], "origin": "made", "note": "", "url": f["url"], "from": [], "private": f["private"], "picture": f["picture"]}
                for f in outputs.current().files(1000, viewer)
            ]
        except (sqlite3.Error, OSError):
            log.exception("files: the made files could not be listed")
        store = self.gathered() if self.gathered else None
        if store is not None:
            with store._db() as db:
                rows = db.execute("SELECT id, name, parent_id, origin, created, LENGTH(raw) AS size FROM sources ORDER BY n DESC LIMIT 2000").fetchall()
            out += [
                {"id": f"set-{r['id']}", "name": r["name"], "size": r["size"], "who": "person", "at": r["created"], "origin": "setup",
                 "note": "Inside another file" if r["parent_id"] else r["origin"], "url": None, "from": [], "private": False}
                for r in rows
            ]  # fmt: skip
        return sorted(out, key=lambda f: str(f["at"]), reverse=True)
