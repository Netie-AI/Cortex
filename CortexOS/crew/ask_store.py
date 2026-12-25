"""What people ask about their files, in one SQLite file, ``ask.db``, beside the company's other files.

``chats``   one person's chats. Nobody else gets them, an owner neither: every read names who asks
``files``   what was put into a chat: its bytes in ``ask_files/<chat>/<file>``, what was read from it here, packed
``notes``   the questions and the answers, as a tree: a question that was edited stands beside the first one, and both stay
``made``    what was made from an answer, so that pressing twice makes one

A file's words lie only here. They are not in the one search of the company, because they belong to one person.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import threading
import time
import uuid
import zlib
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from CortexOS.crew import gather_clean, secret_mask
from CortexOS.crew.file_read import FileText, Page

MAX_FILE = 25 * 1024 * 1024
MAX_FILES = 20  # in one chat
MAX_CHAT = 100 * 1024 * 1024
MAX_CHATS = 500  # of one person
MAX_QUESTION = 8000
MAX_NOTES = 400  # in one chat
KEEP_GONE_S = 7 * 86_400  # a deleted chat or file can be brought back for a week

READING, READY, FAILED = "reading", "ready", "failed"
RUNNING, DONE, STOPPED, BROKEN = "running", "done", "stopped", "failed"
NEW = "New chat"
CUT_SHORT = "Netie was started again before this was finished. Ask once more."

_SCHEMA = """
CREATE TABLE IF NOT EXISTS chats (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL, title TEXT NOT NULL, named INTEGER NOT NULL DEFAULT 0, web INTEGER NOT NULL DEFAULT 0, leaf TEXT NOT NULL DEFAULT '',
    made_at REAL NOT NULL, changed_at REAL NOT NULL, gone_at REAL
);
CREATE INDEX IF NOT EXISTS chats_owner ON chats (owner, changed_at);
CREATE TABLE IF NOT EXISTS files (
    n INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE, chat TEXT NOT NULL, name TEXT NOT NULL, size INTEGER NOT NULL, sha TEXT NOT NULL, inside TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL, say TEXT NOT NULL DEFAULT '', about TEXT NOT NULL DEFAULT '{}', body BLOB, at REAL NOT NULL, gone_at REAL
);
CREATE INDEX IF NOT EXISTS files_chat ON files (chat, n);
CREATE TABLE IF NOT EXISTS notes (
    n INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE, chat TEXT NOT NULL, parent TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, state TEXT NOT NULL, at REAL NOT NULL, body TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS notes_chat ON notes (chat, n);
CREATE TABLE IF NOT EXISTS made (key TEXT PRIMARY KEY, id TEXT NOT NULL UNIQUE, note TEXT NOT NULL, kind TEXT NOT NULL, at REAL NOT NULL, body TEXT NOT NULL, data BLOB);
"""
_HALF = re.compile("[\ud800-\udfff]")


class AskError(ValueError):
    """One plain sentence for the person."""

    def __init__(self, text: str, code: int = 422) -> None:
        super().__init__(text)
        self.code = code


#: The same for what is not there and for what is somebody else's, so that nobody learns which it is.
NOT_HERE = "That is not here. It may have been deleted."


def text_of(value: Any, what: str, most: int) -> str:
    if not isinstance(value, str) or _HALF.search(value):
        raise AskError(f"{what} has to be text.")
    if len(value) > most:
        raise AskError(f"{what} is too long. Keep it under {most:,} letters, or put it in a file and add that.")
    return value.replace("\0", "")


def clean_name(value: Any) -> str:
    """The last part of a name, with what a disk or a page would trip over taken out."""
    name = re.split(r"[\\/]", text_of(value or "", "The name of the file", 1000))[-1]
    name = re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", "", name).strip()
    return name if len(name) <= 160 else name[:120] + "..." + name[-30:] if name else "file"


def _iso(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).isoformat(timespec="seconds")


def pack(read: FileText) -> bytes:
    """What was read, without what was packed inside the file: that is a file of its own."""
    body = {"name": read.name, "kind": read.kind, "problems": read.problems, "pages": [asdict(p) for p in read.pages], "tables": [asdict(t) for t in read.tables]}
    return zlib.compress(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace"), 3)


def unpack(body: bytes) -> FileText:
    got = json.loads(zlib.decompress(body))
    return FileText(got["name"], got["kind"], [Page(**p) for p in got["pages"]], [gather_clean.Table(**t) for t in got["tables"]], got["problems"])


class Store:
    def __init__(self, folder: Path) -> None:
        self.root = Path(folder)
        self.files_dir = self.root / "ask_files"
        self.files_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "ask.db"
        self.lock = threading.RLock()  # one making at a time, so that a second press finds what the first one made
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(_SCHEMA)
            for row in db.execute("SELECT id, body FROM notes WHERE state = ?", (RUNNING,)).fetchall():
                db.execute("UPDATE notes SET state = ?, body = ? WHERE id = ?", (STOPPED, json.dumps({**json.loads(row["body"]), "why": CUT_SHORT}), row["id"]))

    @contextmanager
    def db(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=20, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            if write:  # all of it or nothing, and nobody else's change in between
                db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
            if db.in_transaction:
                db.execute("COMMIT")
        finally:
            db.close()

    # -- chats: every one of these names who asks

    @staticmethod
    def _chat(db: sqlite3.Connection, chat: Any, owner: str, *, gone: bool = False) -> sqlite3.Row:
        row = db.execute("SELECT * FROM chats WHERE id = ? AND owner = ?", (str(chat), owner)).fetchone()
        if row is None or (row["gone_at"] is not None) != gone:
            raise AskError(NOT_HERE, 404)
        return row

    def new_chat(self, owner: str, title: Any = "") -> str:
        title = " ".join(text_of(title or "", "The name", 200).split())
        chat, now = uuid.uuid4().hex, time.time()
        with self.db(True) as db:
            if db.execute("SELECT COUNT(*) FROM chats WHERE owner = ? AND gone_at IS NULL", (owner,)).fetchone()[0] >= MAX_CHATS:
                raise AskError(f"You have {MAX_CHATS} chats here. Delete some first.", 409)
            # A chat nobody used is taken again: pressing New twice leaves one.
            old = db.execute(
                "SELECT id FROM chats c WHERE owner = ? AND gone_at IS NULL AND named = 0 AND NOT EXISTS (SELECT 1 FROM notes WHERE chat = c.id) AND NOT EXISTS (SELECT 1 FROM files WHERE chat = c.id AND gone_at IS NULL)", (owner,)
            ).fetchone()
            if old and not title:
                db.execute("UPDATE chats SET changed_at = ?, web = 0 WHERE id = ?", (now, old["id"]))
                return str(old["id"])
            db.execute("INSERT INTO chats (id, owner, title, named, made_at, changed_at) VALUES (?, ?, ?, ?, ?, ?)", (chat, owner, title or NEW, bool(title), now, now))
        return chat

    def chats(self, owner: str, q: str = "") -> list[dict[str, Any]]:
        """Newest first. A word is looked for in the names, the questions, the answers and the names of the files."""
        words = [w for w in " ".join(text_of(q or "", "What to look for", 200).split()).casefold().split(" ") if w]
        with self.db() as db:
            rows = db.execute("SELECT * FROM chats WHERE owner = ? AND gone_at IS NULL ORDER BY changed_at DESC", (owner,)).fetchall()
            out = []
            for r in rows:
                last = db.execute("SELECT text, state, kind FROM notes WHERE chat = ? ORDER BY n DESC LIMIT 1", (r["id"],)).fetchone()
                files = [f["name"] for f in db.execute("SELECT name FROM files WHERE chat = ? AND gone_at IS NULL ORDER BY n", (r["id"],))]
                if words:
                    said = "\n".join([r["title"], *files, *(n["text"] for n in db.execute("SELECT text FROM notes WHERE chat = ?", (r["id"],)))]).casefold()
                    if not all(w in said for w in words):
                        continue
                out.append({"id": r["id"], "title": r["title"], "at": _iso(r["changed_at"]), "files": len(files), "names": files[:3], "busy": bool(last and last["state"] == RUNNING), "last": " ".join((last["text"] if last else "").split())[:120]})
        return out

    def chat(self, chat: Any, owner: str) -> dict[str, Any]:
        with self.db() as db:
            r = self._chat(db, chat, owner)
        return {"id": r["id"], "title": r["title"], "named": bool(r["named"]), "web": bool(r["web"]), "leaf": r["leaf"], "at": _iso(r["changed_at"])}

    def change_chat(self, chat: Any, owner: str, *, title: Any = None, web: Any = None) -> None:
        with self.db(True) as db:
            row = self._chat(db, chat, owner)
            if title is not None:
                title = " ".join(text_of(title, "The name", 200).split())
                if not title:
                    raise AskError("Give it a name.")
                db.execute("UPDATE chats SET title = ?, named = 1 WHERE id = ?", (title, row["id"]))
            if web is not None:
                if not isinstance(web, bool):
                    raise AskError("The web is on or off.")
                db.execute("UPDATE chats SET web = ? WHERE id = ?", (web, row["id"]))

    def drop_chat(self, chat: Any, owner: str, *, back: bool = False) -> None:
        with self.db(True) as db:
            row = self._chat(db, chat, owner, gone=back)
            db.execute("UPDATE chats SET gone_at = ? WHERE id = ?", (None if back else time.time(), row["id"]))

    def owner_of(self, table: str, one: Any) -> tuple[str, str]:
        """(the chat, whose it is) for the id of a file or a note. Only for the part itself; a route asks with ``chat_of``."""
        with self.db() as db:
            row = db.execute(f"SELECT c.id, c.owner FROM {'files' if table == 'files' else 'notes'} x JOIN chats c ON c.id = x.chat WHERE x.id = ? AND c.gone_at IS NULL", (str(one),)).fetchone()  # noqa: S608 - our own words only
        if row is None:
            raise AskError(NOT_HERE, 404)
        return row["id"], row["owner"]

    def chat_of(self, table: str, one: Any, owner: str) -> str:
        chat, whose = self.owner_of(table, one)
        if whose != owner:
            raise AskError(NOT_HERE, 404)
        return chat

    # -- files

    def _place(self, chat: str, file: str) -> Path:
        return self.files_dir / chat / file

    def add_file(self, chat: Any, owner: str, name: Any, data: bytes, *, inside: str = "") -> dict[str, Any]:
        """Kept, not read yet. The same file twice in one chat is one file."""
        name = clean_name(name)
        if not data:
            raise AskError(f"{name} is empty.")
        if len(data) > MAX_FILE:
            raise AskError(f"{name} is too big. The limit is {MAX_FILE // 1048576} MB for one file.", 413)
        sha, file = hashlib.sha256(data).hexdigest(), uuid.uuid4().hex
        with self.db(True) as db:
            row = self._chat(db, chat, owner)
            here = db.execute("SELECT id, sha, name, size FROM files WHERE chat = ? AND gone_at IS NULL", (row["id"],)).fetchall()
            twin = next((h["id"] for h in here if h["sha"] == sha and h["name"] == name), "")
            if not twin:
                if len(here) >= MAX_FILES:
                    raise AskError(f"A chat holds {MAX_FILES} files. Take one out, or start a new chat.", 409)
                if sum(h["size"] for h in here) + len(data) > MAX_CHAT:
                    raise AskError(f"The files of one chat may be {MAX_CHAT // 1048576} MB together. Start a new chat for this one.", 413)
                place = self._place(row["id"], file)
                place.parent.mkdir(parents=True, exist_ok=True)
                part = place.with_suffix(".part")
                part.write_bytes(data)
                os.replace(part, place)
                db.execute("INSERT INTO files (id, chat, name, size, sha, inside, state, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (file, row["id"], name, len(data), sha, inside, READING, time.time()))
                db.execute("UPDATE chats SET changed_at = ? WHERE id = ?", (time.time(), row["id"]))
        return self.file(twin or file, owner)

    @staticmethod
    def _shown(r: sqlite3.Row) -> dict[str, Any]:
        return {"id": r["id"], "chat": r["chat"], "name": r["name"], "size": r["size"], "state": r["state"], "say": r["say"], "inside": r["inside"], **json.loads(r["about"])}

    def file(self, file: Any, owner: str) -> dict[str, Any]:
        self.chat_of("files", file, owner)
        with self.db() as db:
            row = db.execute("SELECT * FROM files WHERE id = ? AND gone_at IS NULL", (str(file),)).fetchone()
        if row is None:
            raise AskError(NOT_HERE, 404)
        return self._shown(row)

    def files(self, chat: str) -> list[dict[str, Any]]:
        with self.db() as db:
            return [self._shown(r) for r in db.execute("SELECT * FROM files WHERE chat = ? AND gone_at IS NULL ORDER BY n", (chat,))]

    def drop_file(self, file: Any, owner: str, *, back: bool = False) -> None:
        self.chat_of("files", file, owner)
        with self.db(True) as db:
            if not db.execute(f"UPDATE files SET gone_at = ? WHERE id = ? AND gone_at IS {'NOT ' if back else ''}NULL", (None if back else time.time(), str(file))).rowcount:  # noqa: S608
                raise AskError(NOT_HERE, 404)

    def data(self, file: str) -> bytes:
        """The bytes as they were given. The route has asked before whose they are."""
        with self.db() as db:
            row = db.execute("SELECT chat, id FROM files WHERE id = ?", (file,)).fetchone()
        try:
            return self._place(row["chat"], row["id"]).read_bytes()
        except (OSError, TypeError):
            raise AskError("That file is no longer on this computer.", 404) from None

    def was_read(self, file: str, read: FileText | None, about: Mapping[str, Any], say: str = "") -> None:
        with self.db(True) as db:
            db.execute("UPDATE files SET state = ?, say = ?, about = ?, body = ? WHERE id = ?", (READY if read else FAILED, say, json.dumps(dict(about), ensure_ascii=False), pack(read) if read else None, file))

    def read(self, file: str) -> FileText | None:
        with self.db() as db:
            row = db.execute("SELECT body FROM files WHERE id = ? AND state = ?", (file, READY)).fetchone()
        return unpack(row["body"]) if row and row["body"] else None

    def unread(self) -> list[tuple[str, str]]:
        """(file, owner) of what was still being read when Netie stopped."""
        with self.db() as db:
            return [(r["id"], r["owner"]) for r in db.execute("SELECT f.id, c.owner FROM files f JOIN chats c ON c.id = f.chat WHERE f.state = ? AND f.gone_at IS NULL AND c.gone_at IS NULL ORDER BY f.n", (READING,))]

    # -- questions and answers

    def notes(self, chat: str) -> list[dict[str, Any]]:
        with self.db() as db:
            return [{**{k: r[k] for k in ("id", "parent", "kind", "text", "state")}, "at": _iso(r["at"]), "body": json.loads(r["body"])} for r in db.execute("SELECT * FROM notes WHERE chat = ? ORDER BY n", (chat,))]

    def note(self, note: Any, owner: str, kind: str = "") -> dict[str, Any]:
        chat = self.chat_of("notes", note, owner)
        got = next((x for x in self.notes(chat) if x["id"] == str(note)), None)
        if got is None or (kind and got["kind"] != kind):
            raise AskError(NOT_HERE, 404)
        return {**got, "chat": chat}

    def line(self, chat: str, leaf: str) -> list[dict[str, Any]]:
        """From the first question to ``leaf``, each question with its versions."""
        return line_of(self.notes(chat), leaf)

    def ask(self, chat: Any, owner: str, text: Any, instead: Any = "") -> tuple[str, str]:
        """A question at the end, or in place of ``instead``. Gives (question, the answer that is now being worked on)."""
        text = secret_mask.kept(text_of(text, "The question", MAX_QUESTION).strip())
        if not text:
            raise AskError("Write a question first.")
        with self.db(True) as db:
            row = self._chat(db, chat, owner)
            if db.execute("SELECT 1 FROM notes WHERE chat = ? AND state = ?", (row["id"], RUNNING)).fetchone():
                raise AskError("The last question is still being answered. Press Stop first, or wait.", 409)
            if db.execute("SELECT COUNT(*) FROM notes WHERE chat = ?", (row["id"],)).fetchone()[0] >= MAX_NOTES:
                raise AskError("This chat is full. Start a new one.", 409)
            parent = row["leaf"]
            if instead:
                old = db.execute("SELECT parent FROM notes WHERE id = ? AND chat = ? AND kind = 'question'", (str(instead), row["id"])).fetchone()
                if old is None:
                    raise AskError(NOT_HERE, 404)
                parent = old["parent"]
            question, answer, now = uuid.uuid4().hex, uuid.uuid4().hex, time.time()
            db.execute("INSERT INTO notes (id, chat, parent, kind, text, state, at) VALUES (?, ?, ?, 'question', ?, ?, ?)", (question, row["id"], parent, text, DONE, now))
            db.execute("INSERT INTO notes (id, chat, parent, kind, text, state, at) VALUES (?, ?, ?, 'answer', '', ?, ?)", (answer, row["id"], question, RUNNING, now))
            title = row["title"] if row["named"] or row["title"] != NEW else " ".join(text.split())[:80]
            db.execute("UPDATE chats SET leaf = ?, changed_at = ?, title = ? WHERE id = ?", (answer, now, title, row["id"]))
        return question, answer

    def answered(self, answer: str, text: str, state: str, body: Mapping[str, Any]) -> None:
        with self.db(True) as db:
            db.execute("UPDATE notes SET text = ?, state = ?, body = ? WHERE id = ? AND state = ?", (text, state, json.dumps(dict(body), ensure_ascii=False), answer, RUNNING))

    def show(self, chat: Any, owner: str, note: Any) -> None:
        """Another version is on the page now, with what was said last under it."""
        with self.db(True) as db:
            row = self._chat(db, chat, owner)
            notes = db.execute("SELECT id, parent FROM notes WHERE chat = ? ORDER BY n", (row["id"],)).fetchall()
            at = str(note)
            if at not in {n["id"] for n in notes}:
                raise AskError(NOT_HERE, 404)
            while below := [n["id"] for n in notes if n["parent"] == at]:
                at = below[-1]
            db.execute("UPDATE chats SET leaf = ? WHERE id = ?", (at, row["id"]))

    # -- what was made from an answer

    def was_made(self, note: str) -> dict[str, dict[str, Any]]:
        with self.db() as db:
            return {r["key"]: {**json.loads(r["body"]), "id": r["id"], "kind": r["kind"]} for r in db.execute("SELECT key, id, kind, body FROM made WHERE note = ?", (note,))}

    def keep_made(self, key: str, note: str, kind: str, body: Mapping[str, Any], data: bytes | None = None) -> dict[str, Any]:
        made = uuid.uuid4().hex
        with self.db(True) as db:
            db.execute("INSERT INTO made VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (key) DO UPDATE SET id = excluded.id, at = excluded.at, body = excluded.body, data = excluded.data", (key, made, note, kind, time.time(), json.dumps(dict(body), ensure_ascii=False), data))
        return {**body, "id": made, "kind": kind}

    def made_file(self, made: Any, owner: str) -> tuple[str, bytes]:
        with self.db() as db:
            row = db.execute("SELECT m.body, m.data FROM made m JOIN notes n ON n.id = m.note JOIN chats c ON c.id = n.chat WHERE m.id = ? AND c.owner = ? AND c.gone_at IS NULL AND m.data IS NOT NULL", (str(made), owner)).fetchone()
        if row is None:
            raise AskError(NOT_HERE, 404)
        return json.loads(row["body"])["name"], row["data"]

    # -- tidy

    def tidy(self, now: float | None = None) -> int:
        """What was deleted more than a week ago goes for good, its bytes too."""
        old = (now or time.time()) - KEEP_GONE_S
        with self.db(True) as db:
            chats = [r["id"] for r in db.execute("SELECT id FROM chats WHERE gone_at < ?", (old,))]
            files = [(r["chat"], r["id"]) for r in db.execute("SELECT chat, id FROM files WHERE gone_at < ?", (old,))]
            for chat in chats:
                db.execute("DELETE FROM made WHERE note IN (SELECT id FROM notes WHERE chat = ?)", (chat,))
                for table, by in (("notes", "chat"), ("files", "chat"), ("chats", "id")):
                    db.execute(f"DELETE FROM {table} WHERE {by} = ?", (chat,))  # noqa: S608 - our own words only
            db.executemany("DELETE FROM files WHERE id = ?", [(f,) for _, f in files])
        for chat in chats:
            shutil.rmtree(self.files_dir / chat, ignore_errors=True)
        for chat, file in files:
            self._place(chat, file).unlink(missing_ok=True)
        return len(chats) + len(files)


def line_of(notes: list[dict[str, Any]], leaf: str) -> list[dict[str, Any]]:
    by = {n["id"]: n for n in notes}
    out: list[dict[str, Any]] = []
    while leaf in by:
        note = by[leaf]
        same = [n["id"] for n in notes if n["parent"] == note["parent"] and n["kind"] == note["kind"]]
        out.append({**note, "versions": same if note["kind"] == "question" else [note["id"]]})
        leaf = note["parent"]
    return out[::-1]


# -- the one of the company that is open -----------------------------------------------------

_CURRENT: Store | None = None


def prepare(folder: Path) -> Store:
    return _CURRENT if _CURRENT is not None and _CURRENT.root == Path(folder) else Store(folder)


def put(store: Store) -> None:
    global _CURRENT
    _CURRENT = store


def current() -> Store:
    if _CURRENT is None:
        raise AskError("Ask is not set up in this copy.", 503)
    return _CURRENT
