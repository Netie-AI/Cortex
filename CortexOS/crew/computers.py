"""Lends computers to helpers: who has which one, what was done on it, and what waits for a person.

A computer (``computer_box/``) is a place of its own, somewhere else, that Crew talks to over HTTP with a token. Crew never
starts one and has no way into Docker: it is given a list. What is kept here:

- **One helper at a time.** A row in ``jobs`` that has not ended is the loan, and the file itself refuses a second one.
  It is given back when the helper is done, when nothing was done for a while, when a person stops it, and after a restart.
- **A helper finds nothing of another one.** Before a computer goes to another chat it is wiped: signed-in websites, files, all.
- **Steps in plain words.** Never what was typed, never a picture.
- **Forty steps**, then a person says whether it goes on.
- **A yes** belongs to one request, by its digest. The fields that were shown are erased here once it is answered.

Whose it is: a job in somebody's private thread is theirs alone. Others see that the computer is in use, and nothing else.
"""

from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import logging
import os
import re
import shutil
import sqlite3
import ssl
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from CortexOS.crew import activity, companies, secret_mask
from CortexOS.crew.netie_brain import Person

log = logging.getLogger(__name__)

LIST_ENV, TOKEN_ENV = "CREW_COMPUTERS", "CREW_COMPUTERS_TOKEN_FILE"
MOST_STEPS = 40
STEPS_AT_ONCE = 10
IDLE_S = 10 * 60
OVER_S = 45
ASK_S = 15 * 60
AWAY_S = 3 * 60
OWN_AWAY_S = 15 * 60  # long enough to fetch a code from another app on the same phone
OWN = "person:"
LINE_S = 5 * 60
STOPPED_S = 30 * 60
KEEP_DAYS = 30
KEEP_FILES, KEEP_BYTES = 60, 200 * 1024 * 1024
MOST_FILE = 60 * 1024 * 1024
MOST_ANSWER, MOST_PICTURE = 6 * 1024 * 1024, 6 * 1024 * 1024
WORDS = 300
WORKING, DONE, STOPPED, LOST = "working", "done", "stopped", "lost"
NOT_KNOWN = "It is not known whether it was sent."

_SCHEMA = """
CREATE TABLE IF NOT EXISTS boxes (id TEXT PRIMARY KEY, last_space TEXT NOT NULL DEFAULT '', last_owner TEXT NOT NULL DEFAULT '', last_company TEXT NOT NULL DEFAULT '', shut INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, box TEXT NOT NULL, company TEXT NOT NULL, space TEXT NOT NULL, who TEXT NOT NULL, owner TEXT NOT NULL, began REAL NOT NULL, seen REAL NOT NULL, ended REAL,
    state TEXT NOT NULL DEFAULT 'working', why TEXT NOT NULL DEFAULT '', used INTEGER NOT NULL DEFAULT 0, most INTEGER NOT NULL DEFAULT 40, paused INTEGER NOT NULL DEFAULT 0,
    taken_by TEXT NOT NULL DEFAULT '', taken_name TEXT NOT NULL DEFAULT '', taken_at REAL NOT NULL DEFAULT 0, doing TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', tidy INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS one_at_a_time ON jobs (box) WHERE ended IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS one_each ON jobs (company, space) WHERE ended IS NULL;
CREATE INDEX IF NOT EXISTS jobs_by_box ON jobs (box, id);
CREATE TABLE IF NOT EXISTS steps (id INTEGER PRIMARY KEY AUTOINCREMENT, job INTEGER NOT NULL, at REAL NOT NULL, by TEXT NOT NULL, words TEXT NOT NULL, host TEXT NOT NULL DEFAULT '', ok INTEGER NOT NULL DEFAULT 1, note TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS steps_by_job ON steps (job, id);
CREATE TABLE IF NOT EXISTS asks (
    id TEXT PRIMARY KEY, job INTEGER NOT NULL, box TEXT NOT NULL, hold TEXT NOT NULL, digest TEXT NOT NULL, at REAL NOT NULL, shows TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'open', who TEXT NOT NULL DEFAULT '', answered REAL, result TEXT NOT NULL DEFAULT '', told INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS ask_once ON asks (job, hold);
CREATE TABLE IF NOT EXISTS line (company TEXT NOT NULL, space TEXT NOT NULL, who TEXT NOT NULL, owner TEXT NOT NULL, asked REAL NOT NULL, seen REAL NOT NULL, PRIMARY KEY (company, space));
CREATE TABLE IF NOT EXISTS stops (company TEXT NOT NULL, space TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (company, space));
CREATE TABLE IF NOT EXISTS files (job INTEGER NOT NULL, name TEXT NOT NULL, size INTEGER NOT NULL, at REAL NOT NULL, PRIMARY KEY (job, name));
"""


class ComputerError(ValueError):
    """One plain sentence. ``code`` is for HTTP, ``why`` one word for our own code."""

    def __init__(self, text: str, code: int = 409, why: str = "") -> None:
        super().__init__(text)
        self.code, self.why = code, why


# -- one computer on the wire ----------------------------------------------------------------


@dataclass(frozen=True)
class Place:
    """Where a computer answers. ``mark`` is the SHA-256 of its certificate, for one on the internet."""

    id: str
    name: str
    host: str
    port: int
    tls: bool = False
    mark: str = ""


def _ours(host: str) -> bool:
    """Whether a name or a number stays inside the house or the VPN, so that a token may go there without TLS."""
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return "." not in host or host.endswith((".ts.net", ".local", ".lan", ".internal"))
    return ip.is_private or ip.is_loopback or ip in ipaddress.ip_network("100.64.0.0/10")


def places(raw: str) -> tuple[list[Place], list[str]]:
    """``name=http://host:port;name=https://host:port#mark``, and what is wrong with the rest."""
    good, wrong, taken = [], [], set()
    for part in filter(None, (p.strip() for p in raw.replace("\n", ";").split(";"))):
        name, equals, url = part.partition("=")
        name = " ".join(name.split())[:40]
        try:
            at = urlsplit(url.strip())
            port = at.port or (443 if at.scheme == "https" else 80)
        except ValueError:
            at, port = urlsplit(""), 0
        mark = re.sub(r"[^0-9a-f]", "", at.fragment.lower())
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        if not equals or not slug or at.scheme not in {"http", "https"} or not at.hostname or at.username or at.path.strip("/"):
            wrong.append(f"{name or 'One computer'}: write it as Name=http://address:port")
        elif slug in {"rent", "asks", "chat", "kept", "before"}:
            wrong.append(f"{name}: please give it another name")
        elif slug in taken:
            wrong.append(f"{name}: there are two with this name")
        elif at.scheme == "http" and not _ours(at.hostname):
            wrong.append(f"{name}: {at.hostname} is on the internet, and without TLS the token could be read on the way. Start it with PUBLIC=1 and use the https line that run.sh prints")
        elif at.scheme == "https" and len(mark) != 64:
            wrong.append(f"{name}: the end of its line is missing: https://address:port#mark, as run.sh prints it")
        else:
            taken.add(slug)
            good.append(Place(slug, name, at.hostname, port, at.scheme == "https", mark))
    return good, wrong


def _token() -> str:
    path = os.environ.get(TOKEN_ENV, "").strip()
    if not path:
        raise ComputerError(f"The token for the computers is missing. Whoever runs Crew names the file it lies in with {TOKEN_ENV}.", 503, "token")
    try:
        token = Path(path).read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError) as exc:
        raise ComputerError("The file with the token for the computers cannot be read.", 503, "token") from exc
    if len(token) < 32:
        raise ComputerError("The file with the token for the computers holds no real token.", 503, "token")
    return token


class Wire:
    """Asks one computer one thing. A computer may stand somewhere we do not control, so its answers have limits too."""

    def __init__(self, place: Place) -> None:
        self.place = place

    def ask(self, method: str, path: str, body: Any = None, *, wait: float = 75, headers: Mapping[str, str] | None = None, most: int = MOST_ANSWER) -> tuple[int, bytes, dict[str, str]]:
        p = self.place
        raw = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
        head = {"authorization": f"Bearer {_token()}", **({"content-type": "application/json"} if raw is not None else {}), **(headers or {})}
        link: http.client.HTTPConnection
        if p.tls:
            context = ssl.create_default_context()
            context.check_hostname, context.verify_mode = False, ssl.CERT_NONE  # it is known by its mark, checked below before a word is said
            link = http.client.HTTPSConnection(p.host, p.port, timeout=wait, context=context)
        else:
            link = http.client.HTTPConnection(p.host, p.port, timeout=wait)
        try:
            link.timeout = min(wait, 8)
            link.connect()
            if p.tls and hashlib.sha256(link.sock.getpeercert(True) or b"").hexdigest() != p.mark:
                raise ComputerError(f"Something else than {p.name} answers at its address. Nothing was sent to it.", 502, "mark")
            link.sock.settimeout(wait)
            link.request(method, path, raw, head)
            got = link.getresponse()
            data = got.read(most + 1)
            if len(data) > most:
                raise ComputerError(f"{p.name} sent more than fits.", 502, "much")
            return got.status, data, {k.lower(): v for k, v in got.getheaders()}
        except (OSError, http.client.HTTPException) as exc:
            log.info("computer %s: %s", p.id, exc)
            raise ComputerError(f"{p.name} does not answer.", 502, "away") from exc
        finally:
            link.close()

    def json(self, method: str, path: str, body: Any = None, *, wait: float = 75) -> dict[str, Any]:
        code, data, _ = self.ask(method, path, body, wait=wait)
        try:
            got = json.loads(data)
        except (ValueError, RecursionError):
            got = None
        if not isinstance(got, dict):
            raise ComputerError(f"{self.place.name} gave an answer nobody can read.", 502, "odd")
        if code == 401:
            raise ComputerError(f"{self.place.name} does not know our token.", 502, "token")
        if code >= 300:
            raise ComputerError(clean(got.get("error"), 600) or f"{self.place.name} could not do that.", 503 if code >= 500 else 409, "busy" if code == 503 else "refused")
        return got


def clean(value: Any, limit: int = WORDS) -> str:
    text = " ".join("".join(c if c.isprintable() else " " for c in str(value if value is not None else "")).split())
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def bare(url: str) -> str:
    """An address without what stands behind the question mark: that can hold words, names and keys, and it is kept."""
    return url.split("#", 1)[0].split("?", 1)[0]


def cover(text: str) -> str:
    return str(secret_mask.mask(text).text)


# -- the book ------------------------------------------------------------------------------------


class Computers:
    """``busy(space)`` says whether a helper is at work in a chat now. ``tell(ask, text)`` gives a person's answer to the helper."""

    def __init__(self, folder: Path) -> None:
        self.root = Path(folder)
        self.kept = self.root / "computers"
        self.path = self.root / "computers.db"
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.busy: Callable[[str], bool] | None = None
        self.turns: dict[str, threading.Lock] = {}
        self.waits: dict[str, int] = {}
        self._states: dict[str, tuple[float, dict[str, Any]]] = {}
        self._looked: dict[str, float] = {}
        with self.db() as db:
            db.executescript(_SCHEMA)
        self._after_a_restart()

    @contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def rows(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        with self.db() as db:
            return [dict(r) for r in db.execute(sql, args)]

    def _after_a_restart(self) -> None:
        """Nobody works on a computer when Crew starts. What was lent is given back, and what waited waits no more."""
        now = time.time()
        with self.db() as db:
            db.execute("UPDATE jobs SET ended = ?, state = ?, why = 'Netie was started again.', tidy = 1, taken_by = '' WHERE ended IS NULL", (now, LOST))
            db.execute("UPDATE asks SET state = 'gone', shows = '{}', answered = ? WHERE state IN ('open', 'held')", (now,))
            db.execute("DELETE FROM line")

    # -- the list

    def places(self) -> list[Place]:
        return places(os.environ.get(LIST_ENV, ""))[0]

    def place(self, box: str) -> Place:
        found = next((p for p in self.places() if p.id == box), None)
        if found is None:
            raise ComputerError("There is no computer with that name.", 404)
        return found

    def wire(self, box: str) -> Wire:
        return Wire(self.place(box))

    def state_of(self, box: str, *, fresh: float = 3.0) -> dict[str, Any]:
        """What a computer says of itself, asked at most every few seconds. A computer that is away says so."""
        at, kept = self._states.get(box, (0.0, {}))
        if time.monotonic() - at < fresh and kept:
            return kept
        try:
            got = {"there": True, **self.wire(box).json("GET", "/state", wait=8)}
        except ComputerError as exc:
            got = {"there": False, "why": str(exc)}
        self._states[box] = (time.monotonic(), got)
        return got

    @staticmethod
    def able(state: Mapping[str, Any]) -> bool:
        return bool(state.get("there")) and state.get("gate") in {"shut", "open"}

    # -- lending

    def job_of(self, space: str, company: str | None = None) -> dict[str, Any] | None:
        got = self.rows("SELECT * FROM jobs WHERE company = ? AND space = ? AND ended IS NULL", companies.current() if company is None else company, space)
        return got[0] if got else None

    def job_on(self, box: str) -> dict[str, Any] | None:
        got = self.rows("SELECT * FROM jobs WHERE box = ? AND ended IS NULL", box)
        return got[0] if got else None

    def _job(self, job: int) -> dict[str, Any]:
        got = self.rows("SELECT * FROM jobs WHERE id = ?", job)
        if not got:
            raise ComputerError("There is no such job.", 404)
        return got[0]

    def lend(self, space: str, who: str, owner: str) -> dict[str, Any]:
        """The computer of this chat: the one it has, or a free one. Otherwise its place in the line."""
        company = companies.current()
        with self.lock:
            if job := self.job_of(space, company):
                return job
            stopped = self.rows("SELECT at FROM stops WHERE company = ? AND space = ?", company, space)
            if stopped and time.time() - stopped[0]["at"] < STOPPED_S:
                raise ComputerError("A person stopped your work on the computer. Do not start it again. Go on without it, or tell the person what you would need it for.", why="stopped")
            if not self.places():
                raise ComputerError("There is no computer for helpers here yet.", 503, "none")
        able = [p for p in self.places() if self.able(self.state_of(p.id))]  # asked outside the lock: a computer can be slow
        with self.lock:
            if job := self.job_of(space, company):
                return job
            now = time.time()
            known = {b["id"]: b for b in self.rows("SELECT * FROM boxes")}
            taken = {j["box"] for j in self.rows("SELECT box FROM jobs WHERE ended IS NULL")}
            free = [p for p in able if p.id not in taken and not known.get(p.id, {}).get("shut")]
            with self.db() as db:
                db.execute("DELETE FROM line WHERE seen < ?", (now - LINE_S,))
                db.execute("INSERT INTO line VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO UPDATE SET seen = excluded.seen", (company, space, who, owner, now, now))
                line = [(r["company"], r["space"]) for r in db.execute("SELECT company, space FROM line ORDER BY asked, rowid")]
            at = line.index((company, space))
            if at >= len(free):
                if not able:
                    raise ComputerError("No computer answers just now. Go on without it, or say so to the person.", 503, "away")
                raise ComputerError(f"All computers are in use. You are number {at - len(free) + 1} in the line. Do what you can without one and ask again in a while.", why="line")
            here = (company, space)
            pick = min(free, key=lambda p: 0 if (known.get(p.id, {}).get("last_company"), known.get(p.id, {}).get("last_space")) == here else 1 if not known.get(p.id, {}).get("last_space") else 2)
            was = known.get(pick.id, {})
            with self.db() as db:
                n = db.execute("INSERT INTO jobs (box, company, space, who, owner, began, seen, most, doing) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Getting ready')", (pick.id, company, space, who, owner, now, now, MOST_STEPS)).lastrowid
                db.execute("DELETE FROM line WHERE company = ? AND space = ?", here)
                db.execute("INSERT INTO boxes (id, last_space, last_owner, last_company) VALUES (?, ?, ?, ?) ON CONFLICT DO UPDATE SET last_space = excluded.last_space, last_owner = excluded.last_owner, last_company = excluded.last_company", (pick.id, space, owner, company))
        self._make_ready(int(n or 0), pick.id, (was.get("last_company"), was.get("last_space")) == here, "helper")
        self._note(who if not owner else "helper", "took a computer", pick.name if not owner else "for a private thread")
        return self._job(int(n or 0))

    def _make_ready(self, job: int, box: str, same: bool, to: str) -> None:
        """Wiped, unless the same one had it last, and in the right hands."""
        try:
            if not same:
                self._keep_files_of(box)
                self.wire(box).json("POST", "/clean", {}, wait=90)
            if same or to == "person":
                self.wire(box).json("POST", "/hand", {"to": to}, wait=20)
        except ComputerError:
            with self.db() as db:  # it was not wiped, so it is as if nobody had it: the next one tries again
                db.execute("UPDATE boxes SET last_space = 'unwiped', last_owner = '', last_company = '' WHERE id = ?", (box,))
            self.end(job, LOST, "The computer did not answer.")
            raise

    def use(self, box: str, person: Person) -> None:
        """A free computer for a person, without a helper. Private to that person, and wiped before anybody else gets it."""
        place, space, company = self.place(box), OWN + person.id, companies.current()
        if not self.able(self.state_of(box, fresh=0.8)):
            raise ComputerError("This computer cannot be used just now.", 503, "away")
        with self.lock:
            if now := self.job_on(box):
                if now["space"] == space and now["company"] == company and now["taken_by"] == person.id:
                    return
                raise ComputerError("This computer is in use.", 409)
            if self.job_of(space, company):
                raise ComputerError("You have another computer already. Give that one back first.", 409)
            known = {b["id"]: b for b in self.rows("SELECT * FROM boxes")}.get(box, {})
            if known.get("shut"):
                raise ComputerError("This computer is out of use.", 409)
            at, here = time.time(), (company, space)
            self._looked[box] = at
            with self.db() as db:
                n = int(db.execute("INSERT INTO jobs (box, company, space, who, owner, began, seen, most, taken_by, taken_name, taken_at) VALUES (?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?)", (box, company, space, person.id, at, at, MOST_STEPS, person.id, person.name, at)).lastrowid or 0)
                db.execute("INSERT INTO boxes (id, last_space, last_owner, last_company) VALUES (?, ?, ?, ?) ON CONFLICT DO UPDATE SET last_space = excluded.last_space, last_owner = excluded.last_owner, last_company = excluded.last_company", (box, space, person.id, company))
        self._make_ready(n, box, (known.get("last_company"), known.get("last_space")) == here, "person")
        self._states.pop(box, None)
        self._note(person.name, "used a computer", place.name)

    def pass_on(self, box: str, person: Person, space: str, who: str) -> None:
        """What a person began goes on in a private thread of that person: the same pages, the same sign-ins, in a helper's hands."""
        with self.lock:
            job = self.holder(box, person)
            if job["space"] != OWN + person.id:
                raise ComputerError("This is a helper's computer already. Give it back.", 409)
            if self.job_of(space):
                raise ComputerError("That thread has a computer already.", 409)
            self.wire(box).json("POST", "/hand", {"to": "helper"}, wait=30)
            with self.db() as db:
                db.execute("UPDATE jobs SET space = ?, who = ?, taken_by = '', taken_name = '', used = 0, seen = ? WHERE id = ?", (space, clean(who, 60), time.time(), job["id"]))
                db.execute("UPDATE boxes SET last_space = ? WHERE id = ?", (space, box))
        self.step(job["id"], "Let the helper go on from here", by=person.name)
        self._note("person", "let a helper go on at a computer", "a private thread")

    def end(self, job: int, state: str, why: str = "") -> None:
        """Give it back. The files are fetched and the held requests let go; that may fail, and is tried again by the clock."""
        with self.lock, self.db() as db:
            if not self._over(db, job, state, why):
                return
        self._tidy(self._job(job))

    @staticmethod
    def _over(db: sqlite3.Connection, job: int, state: str, why: str) -> bool:
        now = time.time()
        if not db.execute("UPDATE jobs SET ended = ?, state = ?, why = ?, tidy = 1, taken_by = '', paused = 0, doing = '' WHERE id = ? AND ended IS NULL", (now, state, clean(why), job)).rowcount:
            return False
        db.execute("UPDATE asks SET state = 'gone', shows = '{}', answered = ? WHERE job = ? AND state IN ('open', 'held')", (now, job))
        return True

    def leave(self, space: str, whose: Callable[[str], bool], why: str) -> None:
        """Whoever worked in this chat was let go. What waits for a yes waits no more, and the clock tidies the computer. This asks no
        computer and waits for nobody, so it may be called from the server's own loop."""
        company = companies.current()
        with self.db() as db:
            for job in db.execute("SELECT id, who FROM jobs WHERE company = ? AND space = ? AND ended IS NULL", (company, space)).fetchall():
                if whose(job["who"]):
                    self._over(db, job["id"], STOPPED, why)
            for row in db.execute("SELECT rowid, who FROM line WHERE company = ? AND space = ?", (company, space)).fetchall():
                if whose(row["who"]):
                    db.execute("DELETE FROM line WHERE rowid = ?", (row["rowid"],))

    def _tidy(self, job: Mapping[str, Any]) -> None:
        """After a job: nothing waits on the computer any more, and its files are here."""
        if (now := self.job_on(str(job["box"]))) and now["id"] != job["id"]:
            with self.db() as db:  # somebody else has it already, and it was wiped for them
                db.execute("UPDATE jobs SET tidy = 0 WHERE id = ?", (job["id"],))
            return
        try:
            wire = self.wire(str(job["box"]))
            wire.json("POST", "/hand", {"to": "helper"}, wait=20)
            for h in wire.json("GET", "/state", wait=10).get("waiting") or []:
                wire.json("POST", "/answer", {"hold": h.get("id"), "yes": False}, wait=20)
            self.fetch_files(int(job["id"]), str(job["box"]))
        except ComputerError as exc:
            if exc.why not in {"away", "busy"} and exc.code != 404:
                log.warning("computer %s was not tidied: %s", job["box"], exc)
            elif exc.code != 404 and time.time() - float(job["ended"] or 0) < 3600:
                return  # later
        with self.db() as db:
            db.execute("UPDATE jobs SET tidy = 0 WHERE id = ?", (job["id"],))

    def _keep_files_of(self, box: str) -> None:
        for job in self.rows("SELECT * FROM jobs WHERE box = ? AND tidy = 1 AND ended IS NOT NULL ORDER BY id DESC LIMIT 1", box):
            try:
                self.fetch_files(int(job["id"]), box)
            except ComputerError:
                log.warning("the files of job %s could not be fetched before the computer was wiped", job["id"])
            with self.db() as db:
                db.execute("UPDATE jobs SET tidy = 0 WHERE id = ?", (job["id"],))

    # -- the clock

    def tick(self) -> None:
        """Every few seconds: give back what nobody uses, and forget what is old."""
        now = time.time()
        for job in self.rows("SELECT * FROM jobs WHERE ended IS NULL"):
            open_ = self.rows("SELECT * FROM asks WHERE job = ? AND state = 'open'", job["id"])
            for ask in open_:
                if now - ask["at"] > ASK_S:
                    self._closed(ask["id"], "gone", "", "Nobody answered in a quarter of an hour.")
            if job["taken_by"]:
                away = now - self._looked.get(job["box"], job["taken_at"])  # the person closed the page
                if job["space"].startswith(OWN):
                    if away > OWN_AWAY_S:
                        self.end(job["id"], DONE, "Nobody was there for a quarter of an hour, so the computer was given back.")
                elif away > AWAY_S:
                    self.give(job["box"], None)
                continue
            if any(now - a["at"] <= ASK_S for a in open_) or self.waits.get(job["space"]):
                continue
            still = now - job["seen"]
            if job["paused"]:
                if still > 60 * 60:
                    self.end(job["id"], DONE, "It was paused for an hour, so the computer was given back.")
            elif still > IDLE_S:
                self.end(job["id"], DONE, "Nothing was done for ten minutes, so the computer was given back.")
            elif still > OVER_S and self.busy is not None and not self.busy(job["space"]):
                self.end(job["id"], DONE, "The helper finished.")
        for job in self.rows("SELECT * FROM jobs WHERE tidy = 1 AND ended IS NOT NULL AND ended > ? ORDER BY id DESC LIMIT 20", now - 7200):
            self._tidy(job)
        self._forget(now)

    def _forget(self, now: float) -> None:
        files_at, stops_at, old_at = now - KEEP_DAYS * 86400, now - 86400, now - 180 * 86400
        old = self.rows("SELECT DISTINCT job FROM files WHERE at < ?", files_at)
        for r in old:
            shutil.rmtree(self.kept / str(int(r["job"])), ignore_errors=True)
        peek = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, timeout=15)
        try:
            n = (
                peek.execute("SELECT COUNT(*) FROM files WHERE at < ?", (files_at,)).fetchone()[0]
                + peek.execute("SELECT COUNT(*) FROM stops WHERE at < ?", (stops_at,)).fetchone()[0]
                + peek.execute("SELECT COUNT(*) FROM steps WHERE at < ?", (old_at,)).fetchone()[0]
                + peek.execute("SELECT COUNT(*) FROM asks WHERE at < ?", (old_at,)).fetchone()[0]
                + peek.execute("SELECT COUNT(*) FROM jobs WHERE ended < ?", (old_at,)).fetchone()[0]
            )
        finally:
            peek.close()
        if not n:
            return
        with self.db() as db:
            db.execute("DELETE FROM files WHERE at < ?", (files_at,))
            db.execute("DELETE FROM stops WHERE at < ?", (stops_at,))
            db.execute("DELETE FROM steps WHERE at < ?", (old_at,))
            db.execute("DELETE FROM asks WHERE at < ?", (old_at,))
            db.execute("DELETE FROM jobs WHERE ended < ?", (old_at,))

    # -- steps

    def step(self, job: int, words: str, *, by: str = "helper", url: str = "", ok: bool = True, note: str = "") -> None:
        host = clean(urlsplit(url).hostname or "", 100) if url else ""
        words = clean(cover(re.sub(r"https?://(?:www\.)?", "", re.sub(r"\br\d+\b ?", "", words))), WORDS).rstrip("./ ")
        with self.db() as db:
            db.execute("INSERT INTO steps (job, at, by, words, host, ok, note) VALUES (?, ?, ?, ?, ?, ?, ?)", (job, time.time(), by, words, host, int(ok), clean(cover(note), WORDS)))
            if url:
                db.execute("UPDATE jobs SET url = ? WHERE id = ?", (clean(cover(bare(url)), 300), job))
            db.execute("UPDATE jobs SET seen = ? WHERE id = ?", (time.time(), job))

    def steps(self, job: int, after: int = 0, limit: int = 60) -> list[dict[str, Any]]:
        got = self.rows("SELECT * FROM (SELECT id, at, by, words, host, ok, note FROM steps WHERE job = ? AND id > ? ORDER BY id DESC LIMIT ?) ORDER BY id", job, after, min(200, max(1, limit)))
        return [{**g, "ok": bool(g["ok"])} for g in got]

    def _set(self, job: int, **what: Any) -> None:
        with self.db() as db:
            db.execute(f"UPDATE jobs SET {', '.join(f'{k} = ?' for k in what)} WHERE id = ?", (*what.values(), job))  # noqa: S608 - the names are ours

    def may_work(self, job_id: int, *, steps: int = 0) -> dict[str, Any]:
        """The job as it is this moment, or the reason why the helper stops here. Asked before every single step."""
        job = self._job(job_id)
        if job["ended"]:
            raise ComputerError("A person stopped your work on the computer. Do not start it again." if job["state"] == STOPPED else "The computer was given back. Ask for it anew if you still need it.", why="over")
        if job["taken_by"]:
            raise ComputerError("A person has the computer now. You see nothing until it is given back. Finish your turn with one line that says you wait, or do something else.", why="person")
        if job["paused"]:
            raise ComputerError("A person paused you. Finish your turn with one line that says where you are.", why="paused")
        if steps and job["used"] + steps > job["most"]:
            raise ComputerError(f"That were {job['used']} steps, and more need a word from the person. Finish your turn: say what you have so far and what is left. They press Go on where the computer is shown.", why="steps")
        return job

    def _spend(self, job: int) -> None:
        with self.db() as db:
            db.execute("UPDATE jobs SET used = used + 1, seen = ? WHERE id = ?", (time.time(), job))

    # -- what waits for a yes

    def look_for_asks(self, job: Mapping[str, Any], *, also: str = "") -> list[dict[str, Any]]:
        """Write down what a press of the helper wants to send, so that a person can see it. ``also`` is something a page wants by itself."""
        waiting = self.wire(str(job["box"])).json("GET", "/state", wait=15).get("waiting") or []
        there = {str(h.get("id")): h for h in waiting if isinstance(h, dict)}
        for ask in self.rows("SELECT * FROM asks WHERE job = ? AND state IN ('open', 'held')", job["id"]):
            if ask["hold"] not in there:
                self._closed(ask["id"], "gone", "", "The page it came from is gone.")
        for hold, h in list(there.items())[:12]:
            if not h.get("pressed") and hold != also:
                continue
            shows = {
                "method": clean(h.get("method"), 10), "to": clean(cover(str(h.get("to") or "")), 2000), "host": clean(h.get("host"), 253), "page": clean(cover(str(h.get("page") or "")), 2000), "page_host": clean(h.get("page_host"), 253),
                "button": clean(cover(str(h.get("button") or "")), 160), "why": clean(h.get("why"), 300), "note": clean(h.get("note"), 300), "more": int(h.get("more") or 0), "pressed": bool(h.get("pressed")),
                "fields": [
                    {"name": clean(f.get("name"), 120), "value": "" if f.get("secret") else str(cover(str(f.get("value") or "")))[:4000], "secret": bool(f.get("secret")), "unseen": bool(f.get("unseen")), "cut": bool(f.get("cut"))}
                    for f in (h.get("fields") or [])[:200] if isinstance(f, dict)
                ],
            }  # fmt: skip
            with self.db() as db:
                # Not for a job that was stopped while its last step was still on the way: nobody would ever close that.
                db.execute(
                    "INSERT INTO asks (id, job, box, hold, digest, at, shows) SELECT ?, ?, ?, ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM jobs WHERE id = ? AND ended IS NULL) ON CONFLICT DO NOTHING",
                    (uuid.uuid4().hex, job["id"], job["box"], hold, str(h.get("digest") or ""), time.time(), json.dumps(shows), job["id"]),
                )
        return self.asks(job=int(job["id"]))

    def asks(self, *, job: int = 0, state: str = "open") -> list[dict[str, Any]]:
        got = self.rows("SELECT a.*, j.who AS helper, j.owner, j.space, j.company FROM asks a JOIN jobs j ON j.id = a.job WHERE a.state = ? AND (? = 0 OR a.job = ?) ORDER BY a.at", state, job, job)
        return [{**{k: g[k] for k in ("id", "job", "box", "hold", "at", "helper", "owner", "space", "company")}, **json.loads(g["shows"])} for g in got]

    def hold(self, space: str) -> dict[str, Any] | None:
        """The next thing that waits for a yes in this chat, to be asked in the job it belongs to. It is not shown with the computer then."""
        for ask in self.asks():
            if (ask["space"], ask["company"]) == (space, companies.current()):
                with self.db() as db:
                    if db.execute("UPDATE asks SET state = 'held' WHERE id = ? AND state = 'open'", (ask["id"],)).rowcount:
                        return ask
        return None

    def sent(self, space: str) -> list[dict[str, Any]]:
        """What went out from a computer in this chat, each with the yes of a person: who pressed what, and what came of it. A website
        chose the words on its button and its address, so only a short, plain name is said again."""
        out = []
        for g in self.rows("SELECT j.who AS helper, a.shows, a.result FROM asks a JOIN jobs j ON j.id = a.job WHERE (a.state = 'yes' OR a.result = ?) AND j.company = ? AND j.space = ? ORDER BY a.answered", NOT_KNOWN, companies.current(), space):
            shows = json.loads(g["shows"])
            button = str(shows.get("button") or "")
            out.append({"helper": g["helper"], "what": f"{button if _PLAIN_NAME.fullmatch(button) else 'something'} on {shows.get('page_host') or 'a page'}", "result": _came(g["result"])})
        return out

    @contextmanager
    def standing(self, space: str) -> Iterator[None]:
        """A helper stands and waits for a yes. Until it has one the clock takes nothing away from it."""
        self.waits[space] = self.waits.get(space, 0) + 1
        try:
            yield
        finally:
            self.waits[space] = max(0, self.waits.get(space, 1) - 1)

    def _closed(self, ask: str, state: str, who: str, result: str) -> bool:
        with self.db() as db:
            row = db.execute("SELECT shows FROM asks WHERE id = ?", (ask,)).fetchone()
            shows = json.loads(row["shows"]) if row else {}
            left = {k: shows.get(k) for k in ("method", "host", "button", "page_host")}  # what was in the fields is nobody's business any more
            return bool(db.execute("UPDATE asks SET state = ?, who = ?, answered = ?, result = ?, shows = ? WHERE id = ? AND state IN ('open', 'held', 'going')", (state, who, time.time(), clean(result), json.dumps(left), ask)).rowcount)

    def answer(self, ask_id: str, yes: bool, person: Person, *, held: bool = False) -> dict[str, Any]:
        """A person's yes or no to one request. No tool reaches this. ``held``: it was pressed in the job that asks (``hold``)."""
        got = self.rows("SELECT a.*, j.who AS helper, j.owner, j.space, j.company, j.ended FROM asks a JOIN jobs j ON j.id = a.job WHERE a.id = ?", ask_id)
        if not got or not self.sees(got[0], person):
            raise ComputerError("That is not waiting.", 404)
        ask = got[0]
        with self.lock, self.db() as db:  # the first press counts, however many come at once
            first = db.execute("UPDATE asks SET state = 'going' WHERE id = ? AND state = ?", (ask_id, "held" if held else "open")).rowcount
        if not first:
            raise ComputerError("That was answered already, or the page it came from is gone.", 409, "late")
        shows = json.loads(ask["shows"])
        try:
            said = self.wire(ask["box"]).json("POST", "/answer", {"hold": ask["hold"], "digest": ask["digest"], "yes": yes}, wait=40)
        except ComputerError as exc:
            self._closed(ask_id, "gone", person.name, NOT_KNOWN if yes else "The computer did not answer.")
            raise ComputerError(f"{exc} {'It is not known whether it was sent: look at the page.' if yes else ''}".strip(), 502) from exc
        done = said.get("ok") is True
        self._closed(ask_id, ("yes" if yes else "no") if done else "gone", person.name, clean(said.get("text")))
        self._set(ask["job"], used=0, seen=time.time())
        what = f'"{shows["button"]}" on {shows["page_host"]}' if shows.get("button") else f"what {shows.get('page_host')} wanted to send"
        self.step(ask["job"], f"{'Said yes to' if yes else 'Said no to'} {what}", by=person.name, ok=done, note=clean(said.get("text")))
        self._note(person.name if not ask["owner"] else "person", "let a computer send something" if yes else "kept a computer from sending something", "a private thread" if ask["owner"] else clean(shows.get("host"), 100), "ok" if done else "failed")
        if yes and said.get("next"):
            self.look_for_asks(self._job(ask["job"]))
        # This goes to the helper as the person's own message, and a website chose the words on its button. Only a short, plain name is told, and no address.
        told = what if _PLAIN_NAME.fullmatch(str(shows.get("button") or "")) else f"what waited on {shows.get('page_host')} ({ask['hold']})"
        came = _came(said.get("text"))
        words = f"About the computer: {'yes' if yes else 'no'} to {told}. {came}"
        return {"ok": done, "text": clean(said.get("text")), "space": ask["space"], "words": words, "waiting": bool(self.waits.get(ask["space"]))}

    # -- what a person does

    @staticmethod
    def sees(job: Mapping[str, Any], person: Person) -> bool:
        return job["company"] == companies.current() and (not job["owner"] or job["owner"] == person.id)

    def seen_job(self, box: str, person: Person) -> dict[str, Any]:
        self.place(box)
        job = self.job_on(box)
        if job is None:
            raise ComputerError("Nobody works on this computer now.", 409, "free")
        if not self.sees(job, person):
            raise ComputerError("This computer is in use for somebody else's private work.", 403, "private")
        return job

    def take(self, box: str, person: Person) -> None:
        with self.lock:
            job = self.seen_job(box, person)
            if job["taken_by"] and job["taken_by"] != person.id:
                raise ComputerError(f"{job['taken_name']} has it already.", 409)
            self.wire(box).json("POST", "/hand", {"to": "person"}, wait=20)
            self._looked[box] = time.time()
            self._set(job["id"], taken_by=person.id, taken_name=person.name, taken_at=time.time())
        self.step(job["id"], "Took over", by=person.name)
        self._note("person" if job["owner"] else person.name, "took over a computer", "a private thread" if job["owner"] else self.place(box).name)

    def give(self, box: str, person: Person | None) -> None:
        """Back to the helper. ``None`` is the clock: the person closed the page."""
        with self.lock:
            job = self.job_on(box)
            if job is None or not job["taken_by"] or (person is not None and job["taken_by"] != person.id):
                raise ComputerError("You do not have this computer.", 409)
            own = job["space"].startswith(OWN)  # no helper stands behind it
            if not own:
                try:
                    self.wire(box).json("POST", "/hand", {"to": "helper"}, wait=30)
                except ComputerError as exc:
                    if person is not None or exc.why not in {"away", "busy"}:
                        raise
                    return
                self._set(job["id"], taken_by="", taken_name="", used=0, seen=time.time())
        if own:
            self.end(job["id"], DONE)
            return
        self.step(job["id"], "Gave it back" if person else "Was away for three minutes, so it went back to the helper", by=person.name if person else str(job["taken_name"]))

    def holder(self, box: str, person: Person) -> dict[str, Any]:
        job = self.job_on(box)
        if job is None or job["taken_by"] != person.id or job["company"] != companies.current():
            raise ComputerError("Take over first.", 409)
        return job

    def hands(self, box: str, person: Person, what: Mapping[str, Any]) -> dict[str, Any]:
        """The person's mouse and keys. What is typed goes through and stays nowhere."""
        self.holder(box, person)
        self._looked[box] = time.time()
        got = self.wire(box).json("POST", "/input", dict(what), wait=30)
        if "size" in got:
            self._states.pop(box, None)  # what we knew of it says the old size
        return got

    def picture(self, box: str, person: Person, mark: str = "") -> tuple[int, bytes, str]:
        """The window now. While a person has it, only for that person: others must not read along."""
        job = self.seen_job(box, person)
        if job["taken_by"]:
            if job["taken_by"] != person.id:
                raise ComputerError(f"{job['taken_name']} has this computer now.", 409, "person")
            self._looked[box] = time.time()
        code, data, head = self.wire(box).ask("GET", "/picture", wait=10, headers={"if-none-match": mark} if re.fullmatch(r'"[0-9a-f]{24}"', mark) else None, most=MOST_PICTURE)
        if code == 304:
            return 304, b"", mark
        if code != 200 or data[:3] != b"\xff\xd8\xff":
            try:
                why = clean(json.loads(data).get("error"))
            except (ValueError, AttributeError):
                why = ""
            raise ComputerError(why or "There is no picture just now.", 409, "none")
        now = self.job_on(box)
        if now is None or now["id"] != job["id"] or now["taken_by"] != job["taken_by"]:  # it changed hands while the picture was made
            raise ComputerError("There is no picture just now.", 409, "none")
        return 200, data, head.get("etag", "")

    def button(self, box: str, what: str, person: Person) -> None:
        """Pause, Go on, Stop."""
        job = self.seen_job(box, person)
        if what == "pause":
            self._set(job["id"], paused=1, seen=time.time())
            self.step(job["id"], "Paused it", by=person.name)
        elif what == "go":
            self._set(job["id"], paused=0, used=0, seen=time.time())
            self.step(job["id"], "Let it go on", by=person.name)
        elif what == "stop":
            with self.db() as db:
                db.execute("INSERT INTO stops VALUES (?, ?, ?) ON CONFLICT DO UPDATE SET at = excluded.at", (job["company"], job["space"], time.time()))
            self.step(job["id"], "Stopped it", by=person.name)
            self.end(job["id"], STOPPED, f"{person.name if person.name != 'person' else 'You'} stopped it.")
        else:
            raise ComputerError("There is no such button.", 404)
        self._note("person" if job["owner"] else person.name, {"pause": "paused a computer", "go": "let a computer go on", "stop": "stopped a computer"}[what], "a private thread" if job["owner"] else self.place(box).name)

    def again(self, space: str, person: Person) -> None:
        """A chat that was stopped may have a computer again."""
        last = self.rows("SELECT company, owner FROM jobs WHERE company = ? AND space = ? ORDER BY id DESC LIMIT 1", companies.current(), space)
        if last and not self.sees(last[0], person):
            raise ComputerError("There is no such chat.", 404)
        with self.db() as db:
            db.execute("DELETE FROM stops WHERE company = ? AND space = ?", (companies.current(), space))
        self._note(person.name, "let a helper use a computer again", "")

    def wipe(self, box: str, person: Person) -> None:
        """As new. Only when nobody works on it."""
        place = self.place(box)
        with self.lock:
            if self.job_on(box):
                raise ComputerError("Somebody works on it now. Stop that first.", 409)
            self._keep_files_of(box)
            self.wire(box).json("POST", "/clean", {}, wait=90)
            with self.db() as db:
                db.execute("UPDATE boxes SET last_space = '', last_owner = '', last_company = '' WHERE id = ?", (box,))
        self._note(person.name, "wiped a computer", place.name)

    def shut(self, box: str, on: bool, person: Person) -> None:
        """Out of the line, or back in it."""
        place = self.place(box)
        with self.db() as db:
            db.execute("INSERT INTO boxes (id, shut) VALUES (?, ?) ON CONFLICT DO UPDATE SET shut = excluded.shut", (box, int(on)))
        self._note(person.name, "took a computer out of use" if on else "put a computer back in use", place.name)

    # -- files

    def fetch_files(self, job: int, box: str, only: str = "") -> list[str]:
        """Bring the files of a job here, where they stay thirty days."""
        wire, got, size = self.wire(box), [], 0
        folder = self.kept / str(job)
        for f in (wire.json("GET", "/files", wait=20).get("files") or [])[:KEEP_FILES]:
            name = file_name(f.get("name"))
            if not name or (only and name != only):
                continue
            here = folder / name
            if not only and here.is_file() and here.stat().st_size == f.get("size") and here.stat().st_mtime >= float(f.get("at") or 0):
                continue
            code, data, _ = wire.ask("GET", f"/files/{quote(name)}", wait=60, most=MOST_FILE)
            size += len(data)
            if code != 200 or size > KEEP_BYTES:
                continue
            folder.mkdir(parents=True, exist_ok=True)
            half = folder / f".{uuid.uuid4().hex}"
            half.write_bytes(data)
            half.replace(here)
            with self.db() as db:
                db.execute("INSERT INTO files VALUES (?, ?, ?, ?) ON CONFLICT DO UPDATE SET size = excluded.size, at = excluded.at", (job, name, len(data), time.time()))
            got.append(name)
        return got

    def files_of(self, job: int) -> list[dict[str, Any]]:
        return self.rows("SELECT name, size, at FROM files WHERE job = ? ORDER BY name", job)

    def file(self, job: int, name: str, person: Person) -> Path:
        row = self._job(job)
        path = self.kept / str(job) / file_name(name)
        if not self.sees(row, person) or file_name(name) != name or path.is_symlink() or not path.is_file():
            raise ComputerError("That file is not here any more.", 404)
        return path

    def put_file(self, box: str, name: str, data: bytes, person: Person) -> dict[str, Any]:
        job = self.seen_job(box, person)
        if not file_name(name):
            raise ComputerError("Give the file a name.", 422)
        if len(data) > MOST_FILE:
            raise ComputerError(f"This file is too big. The limit is {MOST_FILE // 1048576} MB.", 413)
        code, raw, _ = self.wire(box).ask("PUT", f"/files/{quote(file_name(name))}", data, wait=60, headers={"content-type": "application/octet-stream"})
        try:
            said = json.loads(raw)
        except ValueError:
            said = {}
        if code != 200:
            raise ComputerError(clean(said.get("error")) or "The file could not be put there.", 409)
        self.step(job["id"], f"Put the file {said['name']} on it", by=person.name)
        return {"name": clean(said.get("name"), 120), "size": len(data)}

    # -- for the pages

    def views(self, person: Person) -> list[dict[str, Any]]:
        known = {b["id"]: b for b in self.rows("SELECT * FROM boxes")}
        found = self.places()
        threads = [threading.Thread(target=self.state_of, args=(p.id,)) for p in found]  # one that is away must not hold up the others
        for t in threads:
            t.start()
        for t in threads:
            t.join(9)
        return [self.view(p, person, known.get(p.id, {})) for p in found]

    def view(self, place: Place, person: Person, known: Mapping[str, Any]) -> dict[str, Any]:
        state = self._states.get(place.id, (0.0, {}))[1]
        job = self.job_on(place.id)
        out: dict[str, Any] = {
            "id": place.id, "name": place.name, "there": bool(state.get("there")), "able": self.able(state), "why": clean(state.get("why") or ("" if self.able(state) or not state.get("there") else state.get("gate"))),
            "shut": bool(known.get("shut")), "used_by_us": bool(known.get("last_space")) and known.get("last_company") == companies.current(), "python": bool(state.get("python")), "walls": bool(state.get("sandbox")), "job": None, "private": False,
        }  # fmt: skip
        if state.get("gate") == "checking":
            out["why"] = "It is starting and checks its gate."
        if job is None:
            return out
        if not self.sees(job, person):
            return {**out, "private": True, "since": job["began"]}
        return {**out, "job": self.job_view(job, state, person)}

    def job_view(self, job: Mapping[str, Any], state: Mapping[str, Any], person: Person) -> dict[str, Any]:
        mine = job["taken_by"] == person.id and bool(job["taken_by"])
        hidden = bool(job["taken_by"]) and not mine
        out = {k: job[k] for k in ("id", "who", "space", "began", "ended", "state", "why", "used", "most", "doing", "taken_name")}
        out |= {"own": str(job["space"]).startswith(OWN), "paused": bool(job["paused"]), "taken": bool(job["taken_by"]), "mine": mine, "private": bool(job["owner"]), "steps": self.steps(int(job["id"])), "asks": [a for a in self.asks(job=int(job["id"]))], "files": self.files_of(int(job["id"]))}
        out["url"] = "" if hidden else clean(cover(str((state.get("url") if not job["ended"] else "") or job["url"])), 300)
        out["title"] = "" if hidden else clean(state.get("title"), 120) if not job["ended"] else ""
        if mine:
            out["dialog"], out["tabs"], out["secret"] = state.get("dialog"), state.get("tabs") or [], bool(state.get("secret"))
            out["size"] = state.get("size") or [1280, 800]
        return out

    def before(self, person: Person, limit: int = 20, box: str = "") -> list[dict[str, Any]]:
        got = self.rows("SELECT * FROM jobs WHERE ended IS NOT NULL AND company = ? AND (owner = '' OR owner = ?) AND (? = '' OR box = ?) ORDER BY ended DESC LIMIT ?", companies.current(), person.id, box, box, min(100, max(1, limit)))
        names = {p.id: p.name for p in self.places()}
        count = {r["job"]: r["n"] for r in self.rows("SELECT job, COUNT(*) AS n FROM steps GROUP BY job")}
        return [{**{k: g[k] for k in ("id", "who", "began", "ended", "state", "why")}, "own": g["space"].startswith(OWN), "box": names.get(g["box"], g["box"]), "private": bool(g["owner"]), "count": count.get(g["id"], 0), "files": self.files_of(g["id"])} for g in got]

    def strip(self, space: str, person: Person) -> dict[str, Any] | None:
        """What a chat shows: the job that runs in it, or the last one for a while after it ended."""
        got = self.rows("SELECT * FROM jobs WHERE company = ? AND space = ? AND (ended IS NULL OR ended > ?) ORDER BY id DESC LIMIT 1", companies.current(), space, time.time() - 12 * 3600)
        if not got or not self.sees(got[0], person):
            return None
        job = got[0]
        name = next((p.name for p in self.places() if p.id == job["box"]), job["box"])
        state = self.state_of(job["box"]) if not job["ended"] else {}
        return {"box": job["box"], "name": name, "there": bool(state.get("there")) or bool(job["ended"]), "job": self.job_view(job, state, person)}

    @staticmethod
    def _note(who: str, action: str, subject: str, result: str = "ok") -> None:
        try:
            activity.record(who, action, subject, result)
        except (activity.ActivityError, sqlite3.Error):
            log.warning("the activity line %r was not written", action)


_PLAIN_NAME = re.compile(r"[^\W_]+(?:[ &'/-]{1,3}[^\W_]+){0,3}")


def _came(text: Any) -> str:
    """What the computer said to a yes, without the address that the website went to."""
    return clean(re.sub(r" The page is now .*", "", str(text or "")))


def wants(ask: Mapping[str, Any], who: str) -> str:
    """What waits for a yes, in one line."""
    return f"{who} wants to press {ask['button']} on {ask['page_host'] or 'a page'}" if ask["button"] and ask["pressed"] else f"A page {who} has open wants to send something"


def goes(ask: Mapping[str, Any]) -> list[tuple[str, str, str]]:
    """All that would be sent, field by field: its name, what stands in it, and whether the page hides it."""
    out = [(f["name"] or "Text", "Typed by a person, not shown" if f["secret"] else (f["value"] or "Empty") + (" and more" if f["cut"] else ""), "Not shown on the page" if f["unseen"] else "") for f in ask["fields"]]
    return out + [("And", f"{ask['more']} more fields that are not listed", "")] if ask["more"] else out


def file_name(raw: Any) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", str(raw or "").replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")
    return name[:120]


# -- which one is open -----------------------------------------------------------------------------

_CURRENT: Computers | None = None
_guard = threading.Lock()


def configure(folder: Path) -> Computers:
    """One for the whole server: the computers are shared by its companies, and each job carries the company it is for."""
    global _CURRENT
    with _guard:
        if _CURRENT is None or _CURRENT.root != Path(folder):
            _CURRENT = Computers(folder)
        return _CURRENT


def current() -> Computers:
    if _CURRENT is not None:
        return _CURRENT
    from CortexOS.crew.config import load_settings

    return configure(load_settings().data_dir)


def ready() -> bool:
    """Whether helpers are offered the tools: at least one computer is on the list."""
    return bool(places(os.environ.get(LIST_ENV, ""))[0]) and bool(os.environ.get(TOKEN_ENV, "").strip())
