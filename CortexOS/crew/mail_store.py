"""The mail of one company: a SQLite file and the mails as they came, in the company's own folder.

``mail.db`` holds what the pages read. ``mail/`` holds each mail as it came, packed. No password is here:
an account row holds ``ref``, which only OpenVault can turn into one.

A send is a row in ``outbox`` that moves one way::

    waiting -> sending -> sent | failed | unknown        waiting -> undone | held

``waiting`` to ``sending`` is one UPDATE that only one worker can win. ``handed`` is written, and safe on the
disk, before the first byte that could lead to a sent mail. So after a crash the row itself says whether the mail
certainly was not sent (``handed`` = 0) or nobody can tell (``handed`` = 1). Neither is ever tried again by itself.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import sqlite3
import threading
import uuid
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from CortexOS.crew.mail_read import Mail

KINDS = ("reply", "waiting", "info", "news")
#: A send row in one of these holds its draft: it cannot be changed or sent again.
HOLDS = ("waiting", "sending", "sent", "unknown")
#: This run of the program. A row left ``sending`` by another run was cut off.
RUN = uuid.uuid4().hex
KEY_DAYS = 2

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, address TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
    imap_host TEXT NOT NULL DEFAULT '', imap_port INTEGER NOT NULL DEFAULT 0,
    smtp_host TEXT NOT NULL DEFAULT '', smtp_port INTEGER NOT NULL DEFAULT 0,
    login TEXT NOT NULL DEFAULT '', ref TEXT NOT NULL DEFAULT '',
    problem TEXT NOT NULL DEFAULT '', synced_at TEXT NOT NULL DEFAULT '', made_at TEXT NOT NULL, gone_at TEXT, by_person TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS folders (
    id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL, path TEXT NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL,
    validity INTEGER NOT NULL DEFAULT 0, synced_at TEXT NOT NULL DEFAULT '', UNIQUE (account_id, path)
);
CREATE TABLE IF NOT EXISTS threads (
    id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL, subject TEXT NOT NULL DEFAULT '', last_at TEXT NOT NULL DEFAULT '',
    count INTEGER NOT NULL DEFAULT 0, unread INTEGER NOT NULL DEFAULT 0, who TEXT NOT NULL DEFAULT '', preview TEXT NOT NULL DEFAULT '',
    files INTEGER NOT NULL DEFAULT 0, kind TEXT NOT NULL DEFAULT 'info', why TEXT NOT NULL DEFAULT '', kind_by TEXT NOT NULL DEFAULT 'rule',
    sure INTEGER NOT NULL DEFAULT 1, last_message INTEGER NOT NULL DEFAULT 0, last_in INTEGER NOT NULL DEFAULT 0,
    done_message INTEGER NOT NULL DEFAULT 0, account TEXT NOT NULL DEFAULT '', account_by TEXT NOT NULL DEFAULT '',
    warn TEXT NOT NULL DEFAULT '[]', found TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS threads_last ON threads (last_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS threads_account ON threads (account);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL, thread_id INTEGER NOT NULL, same TEXT NOT NULL, mid TEXT NOT NULL,
    subject TEXT NOT NULL, from_name TEXT NOT NULL, from_addr TEXT NOT NULL, reply_to TEXT NOT NULL, to_people TEXT NOT NULL, cc_people TEXT NOT NULL,
    at TEXT NOT NULL, mine INTEGER NOT NULL, seen INTEGER NOT NULL, text TEXT NOT NULL, new TEXT NOT NULL, html INTEGER NOT NULL,
    bulk INTEGER NOT NULL, auto INTEGER NOT NULL, files TEXT NOT NULL, problems TEXT NOT NULL, raw TEXT NOT NULL, whole INTEGER NOT NULL,
    size INTEGER NOT NULL, look TEXT NOT NULL, auth TEXT NOT NULL DEFAULT '', checked TEXT NOT NULL DEFAULT '', UNIQUE (account_id, same)
);
CREATE INDEX IF NOT EXISTS messages_thread ON messages (thread_id, at);
CREATE INDEX IF NOT EXISTS messages_mid ON messages (account_id, mid);
CREATE INDEX IF NOT EXISTS messages_from ON messages (from_addr);
CREATE TABLE IF NOT EXISTS refs (account_id INTEGER NOT NULL, mid TEXT NOT NULL, message_id INTEGER NOT NULL, PRIMARY KEY (account_id, mid, message_id)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS places (folder_id INTEGER NOT NULL, uid INTEGER NOT NULL, message_id INTEGER NOT NULL, tell_seen INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (folder_id, uid)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS places_message ON places (message_id);
CREATE TABLE IF NOT EXISTS senders (address TEXT PRIMARY KEY, kind TEXT NOT NULL, who TEXT NOT NULL, at TEXT NOT NULL);
-- addresses a person wrote on a draft: from then on they are known
CREATE TABLE IF NOT EXISTS written (address TEXT PRIMARY KEY, who TEXT NOT NULL, at TEXT NOT NULL);
-- threads that are gone and still have to leave the one search; ``threads.found`` is empty while the search does not have the latest
CREATE TABLE IF NOT EXISTS unfound (id INTEGER PRIMARY KEY);
CREATE TRIGGER IF NOT EXISTS threads_gone AFTER DELETE ON threads BEGIN INSERT OR IGNORE INTO unfound VALUES (OLD.id); END;
CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY, thread_id INTEGER, account_id INTEGER NOT NULL, answers INTEGER NOT NULL DEFAULT 0, mid TEXT NOT NULL,
    to_people TEXT NOT NULL, cc_people TEXT NOT NULL DEFAULT '[]', subject TEXT NOT NULL, body TEXT NOT NULL, quote TEXT NOT NULL DEFAULT '', files TEXT NOT NULL DEFAULT '[]',
    by_whom TEXT NOT NULL, made_by TEXT NOT NULL, used TEXT NOT NULL DEFAULT '[]', unknown TEXT NOT NULL DEFAULT '[]', blanks TEXT NOT NULL DEFAULT '[]', notes TEXT NOT NULL DEFAULT '[]', asks TEXT NOT NULL DEFAULT '[]',
    version INTEGER NOT NULL DEFAULT 1, state TEXT NOT NULL DEFAULT 'ready', at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS drafts_thread ON drafts (thread_id);
CREATE UNIQUE INDEX IF NOT EXISTS drafts_one ON drafts (thread_id) WHERE state = 'ready' AND thread_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS keys (key TEXT PRIMARY KEY, draft_id INTEGER NOT NULL, seal TEXT NOT NULL, company TEXT NOT NULL, person TEXT NOT NULL, at TEXT NOT NULL, outbox_id INTEGER);
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY, draft_id INTEGER NOT NULL, account_id INTEGER NOT NULL, mid TEXT NOT NULL, seal TEXT NOT NULL, sender TEXT NOT NULL, to_all TEXT NOT NULL,
    raw TEXT NOT NULL, raw_sha TEXT NOT NULL, due TEXT NOT NULL, state TEXT NOT NULL, handed INTEGER NOT NULL DEFAULT 0, run TEXT NOT NULL DEFAULT '',
    by_whom TEXT NOT NULL, at TEXT NOT NULL, ended_at TEXT NOT NULL DEFAULT '', why TEXT NOT NULL DEFAULT '', in_sent INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS outbox_one ON outbox (draft_id) WHERE state IN ('waiting', 'sending', 'sent', 'unknown');
CREATE INDEX IF NOT EXISTS outbox_due ON outbox (state, due);
"""


def now() -> datetime:
    return datetime.now(timezone.utc)


def stamp(at: datetime | None = None) -> str:
    return (at or now()).astimezone(timezone.utc).isoformat(timespec="seconds")


def subject_key(subject: str) -> str:
    """The subject without Re, Fwd and their relatives."""
    text = subject
    while True:
        cut = re.sub(r"^\s*(?:(?:re|fw|fwd|aw|sv|bls|trs|\u56de\u590d|\u56de\u8986|\u7b54\u590d|\u8f6c\u53d1|\u8f49\u5bc4)\s*(?:\[\d+\])?\s*[:\uff1a]|\[[^\]]{1,30}\])\s*", "", text, flags=re.I)
        if cut == text:
            return " ".join(text.split()).casefold()
        text = cut


def is_answer(subject: str) -> bool:
    return bool(re.match(r"\s*(?:re|aw|sv|bls|\u56de\u590d|\u56de\u8986|\u7b54\u590d)\s*(?:\[\d+\])?\s*[:\uff1a]", subject, re.I))


class MailStore:
    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.root = self.folder / "mail"
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(self.folder / "mail.db"), check_same_thread=False, timeout=20, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")  # "handed over" must survive a power cut
        self.db.executescript(_SCHEMA)
        for table, column, kind in (("messages", "auth", "''"), ("messages", "checked", "''"), ("threads", "warn", "'[]'"), ("drafts", "asks", "'[]'"), ("accounts", "by_person", "''"), ("threads", "found", "''")):  # a file from an earlier build
            if column not in {r["name"] for r in self.db.execute(f"PRAGMA table_info({table})")}:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT NOT NULL DEFAULT {kind}")
        self.version = 0
        self.recover()

    def close(self) -> None:
        with self.lock:
            self.db.close()

    @contextmanager
    def change(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            if self.db.in_transaction:  # already inside one: it belongs to the outer change
                yield self.db
                return
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield self.db
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
            self.db.execute("COMMIT")
            self.version += 1

    def rows(self, sql: str, args: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.db.execute(sql, tuple(args)).fetchall()

    def row(self, sql: str, args: Iterable[Any] = ()) -> sqlite3.Row | None:
        found = self.rows(sql, args)
        return found[0] if found else None

    def add(self, table: str, values: Mapping[str, Any]) -> int:
        with self.change() as db:
            made = db.execute(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})", tuple(values.values()))
            return int(made.lastrowid or 0)

    def set(self, table: str, rid: int, **values: Any) -> None:
        with self.change() as db:
            db.execute(f"UPDATE {table} SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?", (*values.values(), rid))

    def quietly(self, sql: str, ids: Iterable[int]) -> None:
        """A note to ourselves for each id: nothing on the page changed, so ``version`` stays and the page does not look again."""
        with self.lock:
            own = not self.db.in_transaction
            if own:
                self.db.execute("BEGIN IMMEDIATE")
            try:
                self.db.executemany(sql, [(i,) for i in ids])
            except BaseException:
                if own:
                    self.db.execute("ROLLBACK")
                raise
            if own:
                self.db.execute("COMMIT")

    def meta(self, name: str, value: str | None = None) -> str:
        if value is not None:
            with self.change() as db:
                db.execute("INSERT INTO meta VALUES (?, ?) ON CONFLICT (name) DO UPDATE SET value = excluded.value", (name, value))
            return value
        found = self.row("SELECT value FROM meta WHERE name = ?", (name,))
        return str(found["value"]) if found else ""

    # -- the mails as they came

    def keep(self, raw: bytes) -> str:
        name = hashlib.sha256(raw).hexdigest()
        path = self.root / name[:2] / f"{name}.gz"
        if not path.exists():
            path.parent.mkdir(exist_ok=True)
            part = path.with_suffix(f".{uuid.uuid4().hex[:8]}.part")
            part.write_bytes(gzip.compress(raw, 5, mtime=0))
            part.replace(path)
        return name

    def raw(self, name: str) -> bytes:
        if not re.fullmatch(r"[0-9a-f]{64}", name):
            return b""
        try:
            data = gzip.decompress((self.root / name[:2] / f"{name}.gz").read_bytes())
        except (OSError, EOFError, gzip.BadGzipFile):
            return b""
        return data if hashlib.sha256(data).hexdigest() == name else b""

    # -- mails and threads

    def take(self, account_id: int, mail: Mail, raw: bytes, *, mine: bool, seen: bool, whole: bool = True, size: int = 0) -> tuple[int, int, bool]:
        """Put one mail in. ``(message, thread, new)``. The same mail in two folders is one mail."""
        # The id alone does not make two mails the same: a stranger can copy an id to hide a mail behind another.
        same = hashlib.sha256("\0".join([mail.mid, mail.sender[1].lower(), mail.at, mail.subject, mail.text[:20_000]]).encode("utf-8", "replace")).hexdigest()
        with self.change() as db:
            old = db.execute("SELECT id, thread_id FROM messages WHERE account_id = ? AND same = ?", (account_id, same)).fetchone()
            if old is None and mine and mail.at:  # a server may give what we sent an id of its own
                at = datetime.fromisoformat(mail.at)
                old = db.execute(
                    "SELECT id, thread_id FROM messages WHERE account_id = ? AND mine = 1 AND subject = ? AND new = ? AND at BETWEEN ? AND ?",
                    (account_id, mail.subject, mail.new, stamp(at - timedelta(minutes=15)), stamp(at + timedelta(minutes=15))),
                ).fetchone()
            if old is not None:
                return int(old["id"]), int(old["thread_id"]), False
            thread = self._thread_for(db, account_id, mail)
            look = " ".join([mail.subject, *mail.sender, *(" ".join(p) for p in mail.to + mail.cc), *(f.name for f in mail.files), mail.text])
            message = db.execute(
                "INSERT INTO messages (account_id, thread_id, same, mid, subject, from_name, from_addr, reply_to, to_people, cc_people, at, mine, seen, text, new, html, bulk, auto, files, problems, raw, whole, size, look, auth)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (account_id, thread, same, mail.mid, mail.subject, mail.sender[0], mail.sender[1].lower(), json.dumps(mail.reply_to), json.dumps(mail.to), json.dumps(mail.cc),
                 mail.at or stamp(), mine, seen, mail.text, mail.new, bool(mail.html), mail.bulk, mail.auto, json.dumps([vars(f) for f in mail.files]), json.dumps(mail.problems),
                 self.keep(raw), whole, size or len(raw), look.casefold(), mail.auth),
            ).lastrowid  # fmt: skip
            db.executemany("INSERT OR IGNORE INTO refs VALUES (?, ?, ?)", [(account_id, r, message) for r in mail.refs])
            return int(message or 0), thread, True

    def _thread_for(self, db: sqlite3.Connection, account_id: int, mail: Mail) -> int:
        found: set[int] = set()
        for start in range(0, len(mail.refs), 200):
            some = mail.refs[start : start + 200]
            found |= {r[0] for r in db.execute(f"SELECT DISTINCT thread_id FROM messages WHERE account_id = ? AND mid IN ({','.join('?' * len(some))})", (account_id, *some))}
        if mail.mid:  # an answer can come in before what it answers
            found |= {r[0] for r in db.execute("SELECT DISTINCT m.thread_id FROM refs r JOIN messages m ON m.id = r.message_id WHERE r.account_id = ? AND r.mid = ?", (account_id, mail.mid))}
        if not found and not mail.refs and is_answer(mail.subject) and mail.at:
            # Some programs leave the link out. Same subject, same person, within 30 days, and never on the subject alone.
            people = {a.lower() for _, a in [mail.sender, *mail.to] if a}
            since = stamp(datetime.fromisoformat(mail.at) - timedelta(days=30))
            for r in db.execute("SELECT id, thread_id, subject, from_addr FROM messages WHERE account_id = ? AND at BETWEEN ? AND ? ORDER BY at DESC LIMIT 400", (account_id, since, mail.at)):
                if r["from_addr"] in people and subject_key(r["subject"]) == subject_key(mail.subject):
                    found = {r["thread_id"]}
                    break
        if not found:
            return int(db.execute("INSERT INTO threads (account_id) VALUES (?)", (account_id,)).lastrowid or 0)
        first = min(found)
        for other in found - {first}:
            db.execute("UPDATE messages SET thread_id = ? WHERE thread_id = ?", (first, other))
            if db.execute("SELECT 1 FROM drafts WHERE thread_id = ? AND state = 'ready'", (first,)).fetchone():
                db.execute("UPDATE drafts SET state = 'gone' WHERE thread_id = ? AND state = 'ready'", (other,))
            db.execute("UPDATE drafts SET thread_id = ? WHERE thread_id = ?", (first, other))
            db.execute("DELETE FROM threads WHERE id = ?", (other,))
        return first

    def messages(self, thread_id: int) -> list[sqlite3.Row]:
        return self.rows("SELECT * FROM messages WHERE thread_id = ? ORDER BY at, id", (thread_id,))

    def find(self, *, q: str = "", kind: str = "", folder: int = 0, account: str = "", done: bool | None = None, limit: int = 100, offset: int = 0) -> dict[str, Any]:
        """Threads, newest first. Every word of ``q`` must be in one mail of the thread."""
        where, args = ["t.count > 0"], []
        if kind in KINDS:
            where.append("t.kind = ?")
            args.append(kind)
        if account:
            where.append("t.account = ?")
            args.append(account)
        if folder:
            where.append("t.id IN (SELECT m.thread_id FROM places p JOIN messages m ON m.id = p.message_id WHERE p.folder_id = ?)")
            args.append(folder)
        if done is not None:
            where.append("t.done_message " + (">=" if done else "<") + " t.last_message")
        looked = [w for w in q.casefold().split() if w][:8]
        if looked:
            where.append("t.id IN (SELECT thread_id FROM messages WHERE " + " AND ".join("instr(look, ?) > 0" for _ in looked) + ")")
            args += looked
        told = " AND ".join(where)
        total = self.rows(f"SELECT COUNT(*) AS n FROM threads t WHERE {told}", args)[0]["n"]
        rows = self.rows(
            "SELECT t.*, d.id AS draft_id, d.by_whom AS draft_by, d.made_by AS draft_made, d.asks AS draft_asks, d.body AS draft_body, d.to_people AS draft_to, d.cc_people AS draft_cc, (SELECT o.state FROM outbox o JOIN drafts x ON x.id = o.draft_id WHERE x.thread_id = t.id ORDER BY o.id DESC LIMIT 1) AS sending"
            f" FROM threads t LEFT JOIN drafts d ON d.thread_id = t.id AND d.state = 'ready' WHERE {told} ORDER BY t.last_at DESC, t.id DESC LIMIT ? OFFSET ?",
            [*args, min(max(limit, 1), 200), max(offset, 0)],
        )
        return {"items": rows, "total": int(total)}

    # -- sending

    def recover(self) -> int:
        """After a stop in the middle. What was not handed over was not sent. The rest nobody knows."""
        with self.change() as db:
            cut = db.execute(
                "UPDATE outbox SET state = CASE handed WHEN 0 THEN 'failed' ELSE 'unknown' END, ended_at = ?,"
                " why = CASE handed WHEN 0 THEN 'Not sent. Netie stopped before it was handed to the mail server.'"
                " ELSE 'Not known if this was sent: Netie stopped while the mail server was taking it. Look in Sent.' END"
                " WHERE state = 'sending' AND run != ?", (stamp(), RUN),
            ).rowcount
            old = stamp(now() - timedelta(days=KEY_DAYS))
            db.execute("DELETE FROM keys WHERE at < ? AND outbox_id IS NULL", (old,))
            return cut

    def claim(self, outbox_id: int) -> bool:
        """Only one worker, in one program, gets a mail to send."""
        with self.change() as db:
            return db.execute("UPDATE outbox SET state = 'sending', run = ?, handed = 0 WHERE id = ? AND state = 'waiting'", (RUN, outbox_id)).rowcount == 1

    def due(self, at: str) -> list[sqlite3.Row]:
        return self.rows("SELECT * FROM outbox WHERE state = 'waiting' AND due <= ? ORDER BY due, id", (at,))
