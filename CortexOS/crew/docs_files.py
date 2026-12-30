"""Files: everything made here or added, in one list, with where each came from.

Files made by Crew stay with ``outputs`` and files from Set up with ``gather``: this only lists them. What
a person adds here is kept in ``docs_files/`` under a name of our own. A file is never shown as a page of
ours, whatever it holds: the original only comes back as a download, and looking at it in place goes
through ``docs_read``.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import sqlite3
import threading
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from CortexOS.crew import (
    activity,
    before_signin,
    docs_find,
    docs_read,
    find_index,
    gather,
    outputs,
    secret_mask,
)
from CortexOS.crew.docs_store import DocsStore
from CortexOS.crew.docs_text import DocError

log = logging.getLogger(__name__)

MAX_FILE = 30 * 1024 * 1024
MAX_ALL = 5 * 1024 * 1024 * 1024
_TURNS = re.compile("[\u202a-\u202e\u2066-\u2069]")  # marks that turn a name round, so "gpj.exe" reads as "exe.jpg"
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
        self.readable, self.lock = docs_read.Readable(docs.db), threading.RLock()

    def add(self, filename: Any, data: bytes, who: str, *, once: bool = False) -> dict[str, Any]:
        """``once``: the same bytes are kept one time, whatever they are called now."""
        with self.lock:  # two sends of one file at the same moment must not both get in
            return self._add(filename, data, who, once)

    def _add(self, filename: Any, data: bytes, who: str, once: bool) -> dict[str, Any]:
        try:
            name = gather.clean_filename(_TURNS.sub("", str(filename or "")))
        except gather.GatherError as exc:
            raise DocError(str(exc)) from exc
        if not data:
            raise DocError("This file is empty.")
        if len(data) > MAX_FILE:
            raise DocError(f"This file is too big. The limit is {MAX_FILE // 1048576} MB.", 413)
        sha = hashlib.sha256(data).hexdigest()
        with self.docs.db() as db:
            twin = db.execute("SELECT id FROM files WHERE sha = ? AND (name = ? OR ?) AND gone_at IS NULL ORDER BY name = ? DESC", (sha, name, once, name)).fetchone()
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

    def source(self, key: str) -> tuple[str, Path, str]:
        """(key, path, name) of a file of this list that can be looked at. ``made-`` files of private threads are not."""
        if key.startswith("made-"):
            service = outputs.current()
            try:
                if not service.seen_by(key[5:], ""):
                    raise DocError("There is no file with that id.", 404)
                return key, service.path(key[5:]), service.file(key[5:])["name"]
            except outputs.OutputError as exc:
                raise DocError(str(exc), 404) from exc
        own = key.removeprefix("own-")
        path, name = self.path(own)
        return f"own-{own}", path, name

    def index(self, key: str, name: str, words: str, index: Any) -> None:
        """The clean text becomes findable, unless the file was deleted while it was read."""
        with self.lock:
            try:
                self.source(key)
            except DocError:
                return
            at = self._row(key[4:])["at"] if key.startswith("own-") else activity.now()
            index.add("file", key, name, words, "Files", go="docs/files?q=" + name, at=at)

    def mark(self) -> str:
        """Changes when a file is added, deleted or read. An open page asks for it every two seconds."""
        with self.docs.db() as db:
            row = db.execute("SELECT COUNT(*) AS n, COUNT(gone_at) AS g, COALESCE(MAX(at), '') AS at, COALESCE(MAX(gone_at), '') AS went FROM files").fetchone()
        return f"{row['n']}:{row['g']}:{row['at']}:{row['went']}:{self.readable.mark()}"

    def drop(self, file_id: str, who: str, *, back: bool = False) -> None:
        with self.lock:
            self._drop(file_id, who, back)

    def _drop(self, file_id: str, who: str, back: bool) -> None:
        with self.docs.db() as db:
            row = db.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
            if row is None or bool(row["gone_at"]) != back:
                raise DocError("There is no file with that id.", 404)
            db.execute("UPDATE files SET gone_at = ? WHERE id = ?", (None if back else activity.now(), file_id))
        if back:
            path, name = self.path(file_id)
            words = self.readable.text(f"own-{file_id}") or docs_find.words_in(name, path.read_bytes())[0]
            find_index.add("file", f"own-{file_id}", name, words, "Files", go="docs/files?q=" + name, at=row["at"])
        else:
            find_index.remove("file", f"own-{file_id}")
        self.docs.told(who, "files.back" if back else "files.delete", f"file {file_id}")

    def ids_named(self, names: list[str]) -> list[dict[str, str]]:
        """The newest file of each name: what a chat line "Files: a, b" points to."""
        with self.docs.db() as db:
            rows = [(n, db.execute("SELECT id FROM files WHERE name = ? AND gone_at IS NULL ORDER BY at DESC LIMIT 1", (n,)).fetchone()) for n in names[:20]]
        return [{"name": n, "id": f"own-{r['id']}" if r else ""} for n, r in rows]

    def listing(self, viewer: str = "", names: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
        """Newest first. A part that cannot be read leaves the others. With ``viewer``, also the files of
        their own private threads and the ones somebody gave them."""
        with self.docs.db() as db:
            out = [self._shown(r) for r in db.execute("SELECT * FROM files WHERE gone_at IS NULL ORDER BY at DESC LIMIT 5000")]
        try:
            out += [
                {"id": f"made-{f['id']}", "name": f["name"], "size": f["size"], "who": f["who"], "at": f["created_at"], "origin": "made",
                 "note": "Only you" if f["private"] else "", "url": f["url"], **({"mine_alone": True} if f["private"] else {})}
                for f in outputs.current().files(1000, viewer)
            ]  # fmt: skip
            out += [
                {"id": f"made-{f['id']}", "name": f["name"], "size": f["size"], "who": f["who"], "at": f["created_at"], "origin": "made",
                 "note": f"From {(names or {}).get(f['owner'], 'somebody')}, for you", "url": f["url"], "given": True}
                for f in (outputs.current().shared_to(viewer) if viewer else [])
            ]  # fmt: skip
        except (sqlite3.Error, OSError):
            log.exception("files: the made files could not be listed")
        store = self.gathered() if self.gathered else None
        if store is not None:
            with store._db() as db:
                rows = db.execute("SELECT id, name, parent_id, origin, created, LENGTH(raw) AS size FROM sources ORDER BY n DESC LIMIT 2000").fetchall()
            out += [
                {"id": f"set-{r['id']}", "name": r["name"], "size": r["size"], "who": before_signin.owner_before(self.docs.root, r["created"]), "at": r["created"], "origin": "setup",
                 "note": "Inside another file" if r["parent_id"] else r["origin"], "url": None}
                for r in rows
            ]  # fmt: skip
        return sorted(out, key=lambda f: str(f["at"]), reverse=True)
