"""What Netie did online, in one SQLite file, ``web.db``, beside the company's other files.

``pages``   the text of each page that was read, with its address, time and hash, so a claim can be looked up again
``outs``    everything that went out: a search, an address. The list a person can read
``asks``    what waits for a person's yes before it may go out
``jobs``    research and collecting, with what they found so far, so both go on after a restart

Who may see a line: ``owner`` is empty for the company, or the person in whose private thread it was done.
Others get ``a private search`` in the list of what went out, and nothing at all of the rest.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
import uuid
import zlib
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from CortexOS.crew import activity

RUNNING, NEEDS_YOU, DONE, STOPPED, FAILED, PAUSED = "running", "needs_you", "done", "stopped", "failed", "paused"
STATES = frozenset({RUNNING, NEEDS_YOU, DONE, STOPPED, FAILED, PAUSED})
AT_ONCE = 5
KEEP_DAYS = 60  # a page nothing refers to

_SCHEMA = """
CREATE TABLE IF NOT EXISTS pages (
    id TEXT PRIMARY KEY, url TEXT NOT NULL, asked TEXT NOT NULL, at TEXT NOT NULL, last_at TEXT NOT NULL, hash TEXT NOT NULL, title TEXT NOT NULL, about TEXT NOT NULL, body BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS pages_url ON pages (url, at);
CREATE TABLE IF NOT EXISTS page_who (page TEXT NOT NULL, owner TEXT NOT NULL, PRIMARY KEY (page, owner));
CREATE TABLE IF NOT EXISTS met (url TEXT NOT NULL, owner TEXT NOT NULL, PRIMARY KEY (url, owner));
CREATE TABLE IF NOT EXISTS outs (
    n INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, went_to TEXT NOT NULL, who TEXT NOT NULL, owner TEXT NOT NULL,
    job TEXT NOT NULL DEFAULT '', result TEXT NOT NULL DEFAULT '', page TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS outs_job ON outs (job);
CREATE TABLE IF NOT EXISTS asks (
    id TEXT PRIMARY KEY, at TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, hits TEXT NOT NULL, who TEXT NOT NULL, owner TEXT NOT NULL, room TEXT NOT NULL, job TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'open', ended_at TEXT, ended_by TEXT
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, who TEXT NOT NULL, owner TEXT NOT NULL, room TEXT NOT NULL, state TEXT NOT NULL, made_at TEXT NOT NULL, changed_at TEXT NOT NULL,
    ended_at TEXT, seen INTEGER NOT NULL DEFAULT 0, body TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_kind ON jobs (kind, made_at);
CREATE TABLE IF NOT EXISTS queue (
    job TEXT NOT NULL, run INTEGER NOT NULL, url TEXT NOT NULL, n INTEGER NOT NULL, rank REAL NOT NULL, state TEXT NOT NULL DEFAULT 'todo', why TEXT NOT NULL DEFAULT '', page TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (job, run, url)
);
CREATE TABLE IF NOT EXISTS found (
    id INTEGER PRIMARY KEY AUTOINCREMENT, job TEXT NOT NULL, run INTEGER NOT NULL, name TEXT NOT NULL, cells TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS found_job ON found (job, run, id);
"""


class WebError(ValueError):
    """One plain sentence for the person."""

    def __init__(self, text: str, code: int = 422) -> None:
        super().__init__(text)
        self.code = code


_HALF = re.compile("[\ud800-\udfff]")


def text_of(value: Any, name: str) -> str:
    """What somebody gave us, as text. A list, a number or half of an emoji is no text, and is said to be none before it is kept."""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise WebError(f"{name} has to be text.")
    if _HALF.search(value):
        raise WebError(f"{name} holds a broken letter, such as half of an emoji. Type it again.")
    return value


def number_of(value: Any, name: str, most: int = 2**53) -> int:
    """A whole number, or nothing at all for 0."""
    if value is None or value == "":
        return 0
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str) and re.fullmatch(r"\d{1,16}", value.strip(), re.A):
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= most:
        raise WebError(f"{name} has to be a whole number.")
    return value


def flag_of(value: Any, name: str) -> bool:
    if value is None or isinstance(value, bool):
        return bool(value)
    raise WebError(f"{name} has to be yes or no.")


def mended(got: Any) -> Any:
    """JSON from outside with every half of a letter replaced: one of those cannot be kept, and would end the whole job."""
    text = json.dumps(got, ensure_ascii=False)
    return json.loads(_HALF.sub("\ufffd", text)) if _HALF.search(text) else got


def loads(text: str) -> Any:
    return mended(json.loads(text))


@dataclass(frozen=True)
class By:
    """For whom something goes out. ``owner`` is set when it is one person's own and nobody else's."""

    who: str = "person"
    owner: str = ""
    room: str = ""
    asking: str = ""  # the helper as OpenVault knows it, so that a job in the background borrows nobody's key


@dataclass
class Held:
    """What a call left behind for whoever made it: the questions it has to ask, and the jobs it began."""

    asks: list[dict[str, Any]] = field(default_factory=list)
    jobs: list[str] = field(default_factory=list)


_held: ContextVar[Held | None] = ContextVar("web_held", default=None)


@contextmanager
def held() -> Iterator[Held]:
    """A question of what is called inside is not shown on the Online page. Whoever called puts it to the person (``jobs_asks.py``)."""
    here = Held()
    token = _held.set(here)
    try:
        yield here
    finally:
        _held.reset(token)


class Store:
    def __init__(self, folder: Path) -> None:
        self.root = Path(folder)
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "web.db"
        self.lock = threading.RLock()
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(_SCHEMA)

    @contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            db = sqlite3.connect(self.path, timeout=20)
            db.row_factory = sqlite3.Row
            try:
                with db:
                    yield db
            finally:
                db.close()

    # -- pages

    def keep_page(self, asked: str, url: str, title: str, text: str, about: Mapping[str, Any], owner: str) -> dict[str, Any]:
        """The text as it is now. ``changed`` says that it was other words the last time this address was read."""
        mark, at = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest(), activity.now()
        with self.db() as db:
            last = db.execute("SELECT id, hash, at FROM pages WHERE url = ? ORDER BY at DESC, rowid DESC LIMIT 1", (url,)).fetchone()
            seen = last is not None and db.execute("SELECT 1 FROM page_who WHERE page = ? AND owner IN ('', ?)", (last["id"], owner)).fetchone() is not None
            if last is not None and last["hash"] == mark:
                page = str(last["id"])
                db.execute("UPDATE pages SET last_at = ? WHERE id = ?", (at, page))
            else:
                page = uuid.uuid4().hex[:16]
                db.execute("INSERT INTO pages VALUES (?,?,?,?,?,?,?,?,?)", (page, url, asked, at, at, mark, title[:300], json.dumps(dict(about), ensure_ascii=False), zlib.compress(text.encode("utf-8", "replace"), 6)))
            db.execute("INSERT OR IGNORE INTO page_who VALUES (?, ?)", (page, owner))
        # That somebody read it before in a private thread is not told to others
        return {**self.page(page), "changed_since": last["at"] if last is not None and seen and last["hash"] != mark else ""}

    def page(self, page_id: str, viewer: str | None = None) -> dict[str, Any]:
        """``viewer`` is the person who asks; None is our own code."""
        with self.db() as db:
            row = db.execute("SELECT * FROM pages WHERE id = ?", (str(page_id),)).fetchone()
            may = row is not None and (viewer is None or db.execute("SELECT 1 FROM page_who WHERE page = ? AND owner IN ('', ?)", (page_id, viewer)).fetchone() is not None)
        if row is None or not may:
            raise WebError("There is no page with that id.", 404)
        return {**{k: row[k] for k in ("id", "url", "asked", "at", "last_at", "hash", "title")}, **json.loads(row["about"]), "text": zlib.decompress(row["body"]).decode("utf-8")}

    def known(self, url: str, owner: str) -> bool:
        """Whether this address came to us from a search or from a page that was read, and was not made up by a model."""
        bare = url.split("#", 1)[0]
        with self.db() as db:
            return db.execute("SELECT 1 FROM met WHERE url = ? AND owner IN ('', ?)", (bare, owner)).fetchone() is not None

    def met_host(self, host: str, owner: str) -> bool:
        """Whether a search or a page named this website before."""
        with self.db() as db:
            return any(db.execute("SELECT 1 FROM met WHERE url >= ? AND url < ? AND owner IN ('', ?) LIMIT 1", (f"{scheme}://{host}/", f"{scheme}://{host}0", owner)).fetchone() for scheme in ("https", "http"))

    def meet(self, urls: list[str], owner: str) -> None:
        with self.db() as db:
            db.executemany("INSERT OR IGNORE INTO met VALUES (?, ?)", [(u.split("#", 1)[0], owner) for u in urls[:4000]])

    # -- what went out

    def went(self, kind: str, text: str, to: str, by: By, *, job: str = "") -> int:
        with self.db() as db:
            return int(db.execute("INSERT INTO outs (at, kind, text, went_to, who, owner, job) VALUES (?,?,?,?,?,?,?)", (activity.now(), kind, text[:2000], to, by.who, by.owner, job)).lastrowid or 0)

    def came(self, n: int, result: str, page: str = "") -> None:
        with self.db() as db:
            db.execute("UPDATE outs SET result = ?, page = ? WHERE n = ?", (result[:300], page, n))

    def outs(self, viewer: str, *, before: int = 0, q: str = "", kind: str = "", limit: int = 60) -> dict[str, Any]:
        """Newest first. The pages of one collecting job are one line, with their number."""
        args: list[Any] = []
        where = ["(kind != 'collect' OR n = (SELECT MAX(n) FROM outs x WHERE x.job = outs.job AND x.kind = 'collect'))"]
        if before:
            where.append("n < ?")
            args.append(before)
        if kind:
            where.append("kind = ?")
            args.append(kind)
        if q:  # words are looked for only in lines this person may read
            where.append("owner IN ('', ?) AND (instr(lower(text), ?) OR instr(lower(went_to), ?))")
            args += [viewer, q.lower(), q.lower()]
        limit = max(1, min(limit, 200))
        with self.db() as db:
            rows = db.execute(f"SELECT * FROM outs WHERE {' AND '.join(where)} ORDER BY n DESC LIMIT ?", (*args, limit + 1)).fetchall()  # noqa: S608 - our own words only
            counts = {r["job"]: r["many"] for r in db.execute("SELECT job, COUNT(*) AS many FROM outs WHERE kind = 'collect' GROUP BY job")}
        items = []
        for r in rows[:limit]:
            if r["owner"] not in {"", viewer}:
                items.append({"n": r["n"], "at": r["at"], "kind": r["kind"], "private": True, "mine": False, "text": "", "went_to": "", "who": "", "result": "", "page": "", "job": "", "pages": 0})
                continue
            items.append({**{k: r[k] for k in ("n", "at", "kind", "text", "went_to", "who", "result", "page", "job")}, "private": False, "mine": bool(r["owner"]), "pages": counts.get(r["job"], 0) if r["kind"] == "collect" else 0})
        return {"items": items, "more": len(rows) > limit}

    # -- what waits for a yes

    def ask(self, kind: str, text: str, hits: list[dict[str, str]], by: By, job: str = "") -> dict[str, Any]:
        here = _held.get()
        with self.db() as db:
            of = db.execute("SELECT state FROM jobs WHERE id = ?", (job,)).fetchone() if job else None
            over = of is not None and of["state"] not in {RUNNING, NEEDS_YOU}  # it was stopped while its last call was on the way: nobody is asked for it
            state = "gone" if over else "open" if here is None else "held"
            old = db.execute("SELECT id FROM asks WHERE state = 'open' AND kind = ? AND text = ? AND owner = ? AND room = ? AND job = ?", (kind, text, by.owner, by.room, job)).fetchone() if state == "open" else None
            if old is None:
                ask_id = uuid.uuid4().hex[:16]
                db.execute("INSERT INTO asks (id, at, kind, text, hits, who, owner, room, job, state) VALUES (?,?,?,?,?,?,?,?,?,?)", (ask_id, activity.now(), kind, text, json.dumps(hits, ensure_ascii=False), by.who, by.owner, by.room, job, state))
            else:
                ask_id = old["id"]
        got = self.one_ask(ask_id, by.owner)
        if here is not None:
            here.asks.append(got)
        return got

    @staticmethod
    def _ask(row: sqlite3.Row) -> dict[str, Any]:
        return {**{k: row[k] for k in row.keys()}, "hits": json.loads(row["hits"]), "private": bool(row["owner"])}

    def one_ask(self, ask_id: str, viewer: str) -> dict[str, Any]:
        with self.db() as db:
            row = db.execute("SELECT * FROM asks WHERE id = ? AND owner IN ('', ?)", (str(ask_id), viewer)).fetchone()
        if row is None:
            raise WebError("There is no question with that id.", 404)
        return self._ask(row)

    def asks(self, viewer: str) -> list[dict[str, Any]]:
        with self.db() as db:
            return [self._ask(r) for r in db.execute("SELECT * FROM asks WHERE state = 'open' AND owner IN ('', ?) ORDER BY at", (viewer,))]

    def answer(self, ask_id: str, viewer: str, yes: bool, name: str) -> dict[str, Any]:
        self.one_ask(ask_id, viewer)
        with self.db() as db:
            if not db.execute("UPDATE asks SET state = ?, ended_at = ?, ended_by = ? WHERE id = ? AND state = 'open'", ("yes" if yes else "no", activity.now(), name, ask_id)).rowcount:
                raise WebError("This was answered already.", 409)
        return self.one_ask(ask_id, viewer)

    def use_yes(self, kind: str, text: str, by: By) -> bool:
        """A yes is for exactly these words, in this chat, once."""
        with self.db() as db:
            row = db.execute("SELECT id FROM asks WHERE state = 'yes' AND kind = ? AND text = ? AND owner = ? AND room = ? AND job = '' ORDER BY at LIMIT 1", (kind, text, by.owner, by.room)).fetchone()
            return row is not None and db.execute("UPDATE asks SET state = 'used' WHERE id = ? AND state = 'yes'", (row["id"],)).rowcount == 1

    def drop_asks(self, job: str) -> None:
        with self.db() as db:
            db.execute("UPDATE asks SET state = 'gone', ended_at = ? WHERE job = ? AND state IN ('open', 'held')", (activity.now(), job))

    def take_over(self, job: str) -> dict[str, Any] | None:
        """What this job waits for, to be asked somewhere else than on the Online page. One that was answered already is not asked again."""
        with self.db() as db:
            row = db.execute("SELECT * FROM asks WHERE job = ? AND state = 'open' ORDER BY at LIMIT 1", (job,)).fetchone()
            if row is None or not db.execute("UPDATE asks SET state = 'held' WHERE id = ? AND state = 'open'", (row["id"],)).rowcount:
                return None
        return self._ask(row)

    def asked_elsewhere(self, job: str) -> str:
        """For the page of this job, when its question stands somewhere else."""
        with self.db() as db:
            return "Its question stands in the job it belongs to, on the page Jobs." if db.execute("SELECT 1 FROM asks WHERE job = ? AND state = 'held'", (job,)).fetchone() else ""

    def settle(self, ask_id: str, yes: bool, name: str) -> dict[str, Any] | None:
        """The answer to one that was asked somewhere else. None when it was taken back meanwhile, and then nothing may go out."""
        with self.db() as db:
            if not db.execute("UPDATE asks SET state = ?, ended_at = ?, ended_by = ? WHERE id = ? AND state = 'held'", ("yes" if yes else "no", activity.now(), name, ask_id)).rowcount:
                return None
            return self._ask(db.execute("SELECT * FROM asks WHERE id = ?", (ask_id,)).fetchone())

    def take_back(self, room: str, whose: Callable[[str], bool], since: str = "") -> list[dict[str, Any]]:
        """What helpers of this chat asked goes, also a yes that nobody has used yet. ``whose`` says for a name whether it is meant. Gives
        the jobs they began that are not over, and with ``since`` only those from then on, for whoever takes them back to stop."""
        if not room:
            return []
        with self.db() as db:
            asks = db.execute("SELECT id, who FROM asks WHERE room = ? AND job = '' AND state IN ('open', 'held', 'yes')", (room,)).fetchall()
            db.executemany("UPDATE asks SET state = 'gone', ended_at = ? WHERE id = ?", [(activity.now(), a["id"]) for a in asks if whose(a["who"])])
            # ``since``: late asks of a helper that was let go. A pause is a person's choice and stays.
            states = ("running", "needs_you") if since else ("running", "needs_you", "paused")
            hold = ",".join("?" * len(states))
            jobs = db.execute(
                f"SELECT id, kind, who FROM jobs WHERE room = ? AND state IN ({hold}) AND made_at >= ?",  # noqa: S608
                (room, *states, since),
            ).fetchall()
        return [dict(j) for j in jobs if whose(j["who"])]

    # -- jobs

    def new_job(self, kind: str, title: str, by: By, body: Mapping[str, Any], state: str = RUNNING) -> str:
        job, at = uuid.uuid4().hex[:12], activity.now()
        with self.db() as db:
            db.execute("INSERT INTO jobs (id, kind, title, who, owner, room, state, made_at, changed_at, body) VALUES (?,?,?,?,?,?,?,?,?,?)", (job, kind, title, by.who, by.owner, by.room, state, at, at, json.dumps({**body, "asking": by.asking}, ensure_ascii=False)))
        if (here := _held.get()) is not None:
            here.jobs.append(job)
        return job

    def job(self, job: str, viewer: str | None = None, kind: str = "") -> dict[str, Any]:
        with self.db() as db:
            row = db.execute("SELECT * FROM jobs WHERE id = ?", (str(job),)).fetchone()
        if row is None or (viewer is not None and row["owner"] not in {"", viewer}) or (kind and row["kind"] != kind):
            raise WebError("There is nothing with that address.", 404)
        return {**{k: row[k] for k in row.keys() if k != "body"}, "seen": bool(row["seen"]), "body": json.loads(row["body"])}

    def jobs(self, kind: str, viewer: str | None, limit: int = 200, offset: int = 0) -> tuple[list[dict[str, Any]], int]:
        where, args = ("kind = ?", [kind]) if viewer is None else ("kind = ? AND owner IN ('', ?)", [kind, viewer])
        with self.db() as db:
            total = db.execute(f"SELECT COUNT(*) FROM jobs WHERE {where}", args).fetchone()[0]  # noqa: S608
            rows = db.execute(f"SELECT * FROM jobs WHERE {where} ORDER BY made_at DESC, rowid DESC LIMIT ? OFFSET ?", (*args, max(1, min(limit, 200)), max(0, offset))).fetchall()  # noqa: S608
        return [{**{k: r[k] for k in r.keys() if k != "body"}, "seen": bool(r["seen"]), "body": json.loads(r["body"])} for r in rows], total

    def room_for(self, kind: str) -> None:
        """A few at once. A helper that starts one after the other is told to wait, and so is a person."""
        with self.db() as db:
            now = db.execute("SELECT COUNT(*) FROM jobs WHERE kind = ? AND state = 'running'", (kind,)).fetchone()[0]
        if now >= AT_ONCE:
            raise WebError(f"{AT_ONCE} of these are running already. Wait until one is done, or stop one.", 409)

    def change(self, job: str, make: Callable[[dict[str, Any]], None] | None = None, *, state: str = "", only: frozenset[str] | None = None) -> bool:
        """Change what a job holds, all at once. ``only`` are the states it may be in: a job that was stopped takes nothing more."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT state, body FROM jobs WHERE id = ?", (job,)).fetchone()
            if row is None or (only is not None and row["state"] not in only):
                return False
            body = json.loads(row["body"])
            if make:
                make(body)
            now = state or row["state"]
            ended = activity.now() if now in {DONE, STOPPED, FAILED} else None
            db.execute("UPDATE jobs SET body = ?, state = ?, changed_at = ?, ended_at = ? WHERE id = ?", (json.dumps(body, ensure_ascii=False), now, activity.now(), ended, job))
        return True

    def saw(self, job: str) -> None:
        with self.db() as db:
            db.execute("UPDATE jobs SET seen = 1 WHERE id = ? AND state IN ('done', 'stopped', 'failed')", (job,))

    def drop_job(self, job: str) -> None:
        with self.db() as db:
            for table in ("queue", "found"):
                db.execute(f"DELETE FROM {table} WHERE job = ?", (job,))  # noqa: S608
            db.execute("DELETE FROM jobs WHERE id = ?", (job,))

    # -- tidy

    def tidy(self, now: float | None = None) -> int:
        """Pages nothing refers to go after a while. A page behind a claim or a cell stays."""
        old = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime((now or time.time()) - KEEP_DAYS * 86_400))
        with self.db() as db:
            used = {r[0] for r in db.execute("SELECT DISTINCT page FROM queue")}
            for r in db.execute("SELECT body FROM jobs WHERE kind = 'research'"):
                used |= {p.get("page") for p in json.loads(r["body"]).get("pages", [])}
            gone = [r["id"] for r in db.execute("SELECT id FROM pages WHERE last_at < ?", (old,)) if r["id"] not in used]
            db.executemany("DELETE FROM pages WHERE id = ?", [(g,) for g in gone])
            db.executemany("DELETE FROM page_who WHERE page = ?", [(g,) for g in gone])
        return len(gone)


# -- the one in use ------------------------------------------------------------------------

_CURRENT: Store | None = None


def put(store: Store) -> None:
    global _CURRENT
    _CURRENT = store


def prepare(folder: Path) -> Store:
    """Another company's file, ready to use. Nothing changes until ``put``."""
    if _CURRENT is not None and _CURRENT.root == Path(folder):
        return _CURRENT
    return Store(folder)


def current() -> Store:
    if _CURRENT is None:
        raise WebError("The Online part is not set up in this copy.", 503)
    return _CURRENT
