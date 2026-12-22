"""Files: everything made here or added, in one list, with where each came from.

Files made by Crew stay with ``outputs`` and files from Set up with ``gather``: this only lists them. What
a person adds here is kept in ``docs_files/`` under a name of our own. A file is only ever given
back as a download, never shown as a page of ours, whatever it holds.
"""

from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from CortexOS.crew import activity, docs_find, find_index, gather, outputs, secret_mask
from CortexOS.crew.docs_store import DocsStore
from CortexOS.crew.docs_text import DocError

log = logging.getLogger(__name__)

MAX_FILE = 30 * 1024 * 1024
MAX_ALL = 5 * 1024 * 1024 * 1024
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

    def add(self, filename: Any, data: bytes, who: str) -> dict[str, Any]:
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
            twin = db.execute("SELECT id FROM files WHERE sha = ? AND name = ? AND gone_at IS NULL", (sha, name)).fetchone()
            used = db.execute("SELECT COALESCE(SUM(size), 0) AS n FROM files").fetchone()["n"]
        if twin:
            return {**self.one(twin["id"]), "again": True}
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
                db.execute("INSERT INTO files VALUES (?, ?, ?, ?, ?, ?, ?, NULL)", (file_id, name, len(data), sha, who, at, "" if words else "Found by its name only."))
        except BaseException:  # a file that is in no list would only take room
            part.unlink(missing_ok=True)
            (self.root / file_id).unlink(missing_ok=True)
            raise
        find_index.add("file", f"own-{file_id}", name, words, "Files", go="docs/files?q=" + name, at=at)
        self.docs.told(who, "files.add", f"file {file_id}", readable=not why)
        return self.one(file_id)

    def _row(self, file_id: Any) -> sqlite3.Row:
        with self.docs.db() as db:
            row = db.execute("SELECT * FROM files WHERE id = ? AND gone_at IS NULL", (str(file_id),)).fetchone()
        if row is None:
            raise DocError("There is no file with that id.", 404)
        return row

    def one(self, file_id: Any) -> dict[str, Any]:
        return self._shown(self._row(file_id))

    @staticmethod
    def _shown(r: sqlite3.Row) -> dict[str, Any]:
        return {"id": f"own-{r['id']}", "name": r["name"], "size": r["size"], "who": r["who"], "at": r["at"], "origin": "added", "note": r["note"], "url": f"/crew/docs/files/{r['id']}", "own": r["id"]}

    def path(self, file_id: Any) -> tuple[Path, str]:
        row = self._row(file_id)
        path = self.root / row["id"]
        if not path.is_file():
            raise DocError("That file is no longer on this computer.", 404)
        return path, row["name"]

    def drop(self, file_id: str, who: str, *, back: bool = False) -> None:
        with self.docs.db() as db:
            row = db.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
            if row is None or bool(row["gone_at"]) != back:
                raise DocError("There is no file with that id.", 404)
            db.execute("UPDATE files SET gone_at = ? WHERE id = ?", (None if back else activity.now(), file_id))
        if back:
            path, name = self.path(file_id)
            find_index.add("file", f"own-{file_id}", name, docs_find.words_in(name, path.read_bytes())[0], "Files", go="docs/files?q=" + name, at=row["at"])
        else:
            find_index.remove("file", f"own-{file_id}")
        self.docs.told(who, "files.back" if back else "files.delete", f"file {file_id}")

    def listing(self) -> list[dict[str, Any]]:
        """Newest first. A part that cannot be read leaves the others."""
        with self.docs.db() as db:
            out = [self._shown(r) for r in db.execute("SELECT * FROM files WHERE gone_at IS NULL ORDER BY at DESC LIMIT 5000")]
        try:
            out += [
                {"id": f"made-{f['id']}", "name": f["name"], "size": f["size"], "who": f["who"], "at": f["created_at"], "origin": "made", "note": "", "url": f["url"]}
                for f in outputs.current().files(1000)
            ]
        except (sqlite3.Error, OSError):
            log.exception("files: the made files could not be listed")
        store = self.gathered() if self.gathered else None
        if store is not None:
            with store._db() as db:
                rows = db.execute("SELECT id, name, parent_id, origin, created, LENGTH(raw) AS size FROM sources ORDER BY n DESC LIMIT 2000").fetchall()
            out += [
                {"id": f"set-{r['id']}", "name": r["name"], "size": r["size"], "who": "person", "at": r["created"], "origin": "setup",
                 "note": "Inside another file" if r["parent_id"] else r["origin"], "url": None}
                for r in rows
            ]  # fmt: skip
        return sorted(out, key=lambda f: str(f["at"]), reverse=True)
