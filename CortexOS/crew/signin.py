"""Who may use this Crew: people, sessions, one-time links, and the gate in front of every route.

On in customer mode unless ``CREW_SIGNIN`` says no; elsewhere off unless it is set. Off means no sign-in at all. The routes are in
``signin_routes.py``. Three rules hold this together:

- The gate refuses by default. It wraps the whole application, so a route, a mounted folder or
  a socket added later is covered. What needs no session is the short ``PUBLIC`` list, matched
  exactly as the server got it, so no spelling of a path can slip past.
- A part this file does not know is for owners only, reading too. A new part is added to
  ``PARTS`` with what a viewer may read and a member may change.
- Tokens (session, link, known browser) are random and only their SHA-256 is kept. Passwords
  are kept as scrypt.
- A wrong password slows down the place it came from, never the account. A browser that signed
  in before has a count of its own, and somebody at the computer itself can always make a new
  link: ``python -m CortexOS.crew.signin owner-link``.
- Beside the role each person has two rights, ``money`` and ``activity`` (``access.py``). A viewer starts without both.
- 2-step sign-in (``totp.py``) asks for the code in the same request as the password, so there is no half-made session.
  A new password link does not get round it. A lost phone and lost recovery codes: an owner resets it, or somebody at
  the computer runs ``python -m CortexOS.crew.signin two-step-off``.
"""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import hmac
import ipaddress
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterator, MutableMapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import cookie_parser
from starlette.responses import JSONResponse, RedirectResponse, Response

from CortexOS.crew import access, revoke, totp

log = logging.getLogger(__name__)

FLAG = "CREW_SIGNIN"
PROXY_ENV = "CREW_TRUSTED_PROXY"
OWNER, MEMBER, VIEWER = "owner", "member", "viewer"
ROLES = (OWNER, MEMBER, VIEWER)
SETUP_FILE = "signin-setup-code.txt"

SESSION_S = 30 * 86400
IDLE_S = 7 * 86400
LINK_S = 7 * 86400
RESET_S = 86400
SEEN_EVERY_S = 300
MAX_PEOPLE = 200
MAX_SESSIONS = 20
MIN_PASSWORD = 12
RECOVERY_CODES = 8
SENT_BYTES = 8 * 1024 * 1024  # more than any way a person without Money can save takes
NEEDS_CODE = "Now write the 6-digit code from your authenticator app, or one of your recovery codes."
WRONG_CODE = "That code is not right, or it was used already. Wait for the next one and try again."
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**15, 8, 3
#: Names other parts use for "whoever is at the screen", and names that would mislead in the list.
RESERVED = frozenset({"person", "me", "you", "someone", "system", "crew", "netie crew", "operator", "helper", "manager", "everyone"})

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]


def enabled() -> bool:
    """On for anything but a clear no, so a slip in the setting does not open the door.

    Not set at all, a customer's copy is on and the operator's own desk is off.
    """
    said = os.environ.get(FLAG, "").strip().lower()
    if not said:
        return os.environ.get("CREW_AUDIENCE", "").strip().lower() == "customer"
    return said not in {"0", "false", "no", "off"}


def standing(data_dir: Path, person_id: str) -> str:
    """The role this person has now, read fresh from the file, or nothing when they are not here."""
    folder = Path(data_dir)
    if folder.parent.name == "companies":  # a further company's own folder: the people are one level up
        folder = folder.parent.parent
    path = folder / "signin.db"
    if not person_id or not path.is_file():
        return ""
    with contextlib.closing(sqlite3.connect(path, timeout=20)) as db:
        try:
            row = db.execute("SELECT role FROM people WHERE id = ? AND removed IS NULL", (person_id,)).fetchone()
        except sqlite3.Error:
            return ""  # unreadable means nobody: a key is then shut, never left open
    return str(row[0]) if row else ""


def guard_host(host: str) -> None:
    """Off this machine, sign-in is on. Unset turns it on; off is no start."""
    try:
        local = ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        local = host.strip().lower() == "localhost"
    if local:
        return
    if not os.environ.get(FLAG, "").strip():
        os.environ[FLAG] = "1"
        log.warning("Listening beyond this machine: sign-in is turned on (%s=1).", FLAG)
    elif not enabled():
        raise SystemExit(f"Crew will not listen on {host} with {FLAG} off. Set {FLAG}=1 or use 127.0.0.1.")


class SigninError(ValueError):
    """One plain sentence, with the HTTP code to send."""

    def __init__(self, text: str, code: int = 422, wait: int = 0, need: str = "") -> None:
        super().__init__(text)
        self.code = code
        self.wait = wait
        self.need = need  # "code": the password was right and the second step is still to come


@dataclass(frozen=True)
class Person:
    id: str
    name: str
    email: str
    role: str
    session: str = ""  # the hash of the session this request came with
    money: bool = False
    activity: bool = False
    two_step: bool = False
    must_enrol: bool = False  # an owner requires 2-step sign-in and this person has not set it up
    guest_demo: bool = False  # a one-click demo visitor, pinned to the isolated demo company


# -- who is asking, for the other parts ---------------------------------------

_person: ContextVar[Person | None] = ContextVar("crew_signed_in", default=None)


def current() -> Person | None:
    """The signed-in person behind this request, or behind the job that it started."""
    return _person.get()


def named(who: Any) -> Any:
    """``person`` and ``me`` become the signed-in name. Anything else, and sign-in off, stays."""
    here = _person.get()
    return here.name if here is not None and who in ("person", "me") else who


# -- small parts --------------------------------------------------------------


def _now() -> float:
    return time.time()


def _iso(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).isoformat(timespec="seconds")


def rights(role: str, money: Any, activity: Any) -> tuple[bool, bool]:
    """An owner has both. Others have what an owner chose, and before that a viewer has neither."""
    if role == OWNER:
        return True, True
    usual = role == MEMBER
    return (usual if money is None else bool(money)), (usual if activity is None else bool(activity))


def _recovery(given: str) -> str:
    return digest(re.sub(r"[^a-z0-9]", "", given.lower()))


def digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()


def private_file(path: Path, data: bytes) -> None:
    """A new file only its owner can read, from the first byte. Refuses to replace one."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(data)


def text(value: Any, what: str, limit: int) -> str:
    if not isinstance(value, str):
        raise SigninError(f"Please give {what}.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise SigninError(f"There is a character in {what} that cannot be used.") from None
    if not value.strip():
        raise SigninError(f"Please give {what}.")
    if len(value) > limit:
        raise SigninError(f"That is too long for {what}.")
    return value


def clean_name(value: Any) -> str:
    """A name goes into the activity list, so it must not pass for a helper or for the system."""
    raw = unicodedata.normalize("NFKC", text(value, "your name", 60))
    # Hidden and direction characters would let two names look the same.
    name = " ".join("".join(c if c.isprintable() and unicodedata.category(c) != "Cf" else " " for c in raw).split())
    if not any(c.isalpha() for c in name) or ":" in name or name.casefold() in RESERVED:
        raise SigninError("Please write a person's name, without a colon.")
    return name


def clean_email(value: Any) -> str:
    email = unicodedata.normalize("NFKC", text(value, "an email address", 200)).strip().casefold()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+", email):
        raise SigninError("That does not look like an email address.")
    return email


def clean_role(value: Any) -> str:
    if value not in ROLES:
        raise SigninError("Please choose owner, member or viewer.")
    return str(value)


def _password(value: Any) -> str:
    return unicodedata.normalize("NFC", text(value, "a password", 200))


def new_password(value: Any, *about: str) -> str:
    password = _password(value)
    if len(password) < MIN_PASSWORD:
        raise SigninError(f"Please use at least {MIN_PASSWORD} characters. A few words in a row work well.")
    if len(set(password)) < 5 or password.casefold() in {a.casefold() for a in about}:
        raise SigninError("That password is too easy to guess. A few words in a row work well.")
    return password


# Each check uses about 32 MB, so a crowd at the door waits its turn.
_HASHING = threading.BoundedSemaphore(2)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    with _HASHING:
        made = hashlib.scrypt(
            password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, maxmem=2**27, dklen=32
        )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${made.hex()}"


@lru_cache(maxsize=4)
def _nobodys_password(*_cost: int) -> str:
    """Checked when no such person exists, so both answers take the same time. Made once for each cost of a password, because it
    costs as much as a sign-in, and many parts open the store only to read a name. On a small server that was two seconds for each look."""
    return hash_password(secrets.token_hex(16))


def check_password(password: str, kept: str) -> bool:
    _, n, r, p, salt, made = kept.split("$")
    with _HASHING:
        got = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), maxmem=2**27, dklen=32
        )
    return hmac.compare_digest(got, bytes.fromhex(made))


class Slowdown:
    """Waits after misses: some free tries, then 1, 2, 4 seconds and so on up to five minutes.

    A try is counted before the password is checked, so many at once do not get in for free.
    Held in memory: a restart forgets the misses, and nobody outside can cause one.
    """

    CAP_S = 300
    FORGET_S = 900
    MOST = 20_000

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._held: OrderedDict[str, tuple[int, float, float]] = OrderedDict()

    def take(self, keys: dict[str, int]) -> bool:
        """Count one try against each ``{key: free tries}``. True when a wait has just begun."""
        now, began = _now(), False
        with self._lock:
            for key in keys:
                until = self._held.get(key, (0, 0.0, 0.0))[2]
                if now < until:
                    wait = int(until - now) + 1
                    raise SigninError(f"Too many tries. Wait {wait} seconds, then try again.", 429, wait)
            for key, free in keys.items():
                count, last, _ = self._held.pop(key, (0, 0.0, 0.0))
                count = 1 if now - last > self.FORGET_S else count + 1
                pause = min(self.CAP_S, 2 ** min(count - free, 9)) if count >= free else 0
                began = began or count == free
                self._held[key] = (count, now, now + pause)
            while len(self._held) > self.MOST:
                self._held.popitem(last=False)
        return began

    def clear(self, key: str) -> None:
        with self._lock:
            self._held.pop(key, None)

    def give_back(self, key: str) -> None:
        with self._lock:
            count, last, _ = self._held.get(key, (0, 0.0, 0.0))
            if count:
                self._held[key] = (count - 1, last, 0.0)


# -- what is kept -------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS people (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL, role TEXT NOT NULL,
    password TEXT NOT NULL, created REAL NOT NULL, removed REAL);
CREATE UNIQUE INDEX IF NOT EXISTS people_email ON people (email) WHERE removed IS NULL;
CREATE TABLE IF NOT EXISTS sessions (
    hash TEXT PRIMARY KEY, person_id TEXT NOT NULL, created REAL NOT NULL, seen REAL NOT NULL, guest_demo INTEGER);
CREATE TABLE IF NOT EXISTS browsers (hash TEXT PRIMARY KEY, person_id TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS links (
    id TEXT PRIMARY KEY, hash TEXT NOT NULL UNIQUE, role TEXT NOT NULL, note TEXT NOT NULL,
    person_id TEXT NOT NULL, made_by TEXT NOT NULL, expires REAL NOT NULL, used REAL);
CREATE TABLE IF NOT EXISTS recovery (person_id TEXT NOT NULL, hash TEXT NOT NULL, PRIMARY KEY (person_id, hash));
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS oidc_pending (
    hash TEXT PRIMARY KEY, person_id TEXT NOT NULL, until REAL NOT NULL);
"""
#: Added to ``people`` after the first release: a copy from before gets them when it next starts.
_LATER = {"money": "INTEGER", "activity": "INTEGER", "totp": "TEXT", "totp_new": "TEXT", "totp_step": "INTEGER", "guest_demo": "INTEGER"}
_SESSION_LATER = {"guest_demo": "INTEGER"}
OIDC_PENDING_S = 600


class SigninStore:
    def __init__(self, data_dir: Path) -> None:
        self.dir = Path(data_dir)
        self.path = self.dir / "signin.db"
        self.setup_path = self.dir / SETUP_FILE
        self.slow = Slowdown()
        #: Goes up with every change here, so an open stream knows to look again.
        self.changes = 0
        self._nobody = _nobodys_password(SCRYPT_N, SCRYPT_R, SCRYPT_P)
        if not self.path.exists():
            self.dir.mkdir(parents=True, exist_ok=True)
            try:
                private_file(self.path, b"")
            except FileExistsError:
                pass
        with self._db() as db:
            db.executescript(_SCHEMA)
            have = {r["name"] for r in db.execute("PRAGMA table_info(people)")}
            for column, kind in _LATER.items():
                if column not in have:
                    db.execute(f"ALTER TABLE people ADD COLUMN {column} {kind}")
            sessions = {r["name"] for r in db.execute("PRAGMA table_info(sessions)")}
            for column, kind in _SESSION_LATER.items():
                if column not in sessions:
                    db.execute(f"ALTER TABLE sessions ADD COLUMN {column} {kind}")

    @contextmanager
    def _db(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=20, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                if write:
                    db.execute("ROLLBACK")
                raise
            if write:
                db.execute("COMMIT")
                self.changes += 1
        finally:
            db.close()

    # -- first visit ----------------------------------------------------------

    def needs_setup(self) -> bool:
        with self._db() as db:
            return db.execute("SELECT 1 FROM people LIMIT 1").fetchone() is None

    def new_setup_code(self) -> str | None:
        """A fresh code at every start until there is an owner, so an old log line opens nothing."""
        self.setup_path.unlink(missing_ok=True)
        if not self.needs_setup():
            return None
        code = "-".join("".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(5)) for _ in range(3))
        private_file(self.setup_path, code.encode() + b"\n")
        return code

    def setup(self, code: Any, name: Any, email: Any, password: Any, place: str) -> Person:
        if not self.needs_setup():
            raise SigninError("This Crew already has an owner. Ask them for an invitation.", 409)
        self.slow.take({f"setup:{place}": 10})
        given = re.sub(r"[^a-z0-9]", "", text(code, "the setup code", 100).lower())
        try:
            real = re.sub(r"[^a-z0-9]", "", self.setup_path.read_text(encoding="ascii"))
        except (OSError, ValueError):
            real = ""
        if not real or not hmac.compare_digest(given.encode(), real.encode()):
            raise SigninError("That is not the setup code. It is in the Crew window, and it changes at every start.", 403)
        person = self._add(name, email, OWNER, password, first=True)
        self.setup_path.unlink(missing_ok=True)
        return person

    def _add(self, name: Any, email: Any, role: str, password: Any, *, first: bool = False, link: str = "") -> Person:
        name, email = clean_name(name), clean_email(email)
        kept = hash_password(new_password(password, name, email))
        person = Person(secrets.token_hex(8), name, email, role, "", *rights(role, None, None))
        with self._db(write=True) as db:
            if first and db.execute("SELECT 1 FROM people LIMIT 1").fetchone():
                raise SigninError("This Crew already has an owner. Ask them for an invitation.", 409)
            rows = db.execute("SELECT name, email, removed FROM people").fetchall()
            if sum(r["removed"] is None for r in rows) >= MAX_PEOPLE:
                raise SigninError("There are too many people here already.")
            for r in rows:
                if r["removed"] is None and r["email"] == email:
                    raise SigninError("Somebody here already uses that email address.", 409)
                # A name stays with its history, so a new person cannot take a former one's.
                if r["name"].casefold() == name.casefold() and r["email"] != email:
                    raise SigninError("Somebody here already has that name. Add a last name or an initial.", 409)
            if link:
                self._use(db, link)
            db.execute(
                "INSERT INTO people (id, name, email, role, password, created) VALUES (?, ?, ?, ?, ?, ?)",
                (person.id, name, email, role, kept, _now()),
            )
        return person

    # -- signing in -----------------------------------------------------------

    def _person(self, db: sqlite3.Connection, row: sqlite3.Row, session: str = "", *, session_guest: bool = False) -> Person:
        money, activity = rights(row["role"], row["money"], row["activity"])
        on = bool(row["totp"])
        must = not on and self._required(db)
        from CortexOS.crew import guest_demo

        keys = row.keys()
        flagged = bool(row["guest_demo"]) if "guest_demo" in keys and row["guest_demo"] else False
        guest = flagged or session_guest or guest_demo.is_guest_email(str(row["email"] or ""))
        return Person(row["id"], row["name"], row["email"], row["role"], session, money, activity, on, must, guest)

    def enter(self, email: Any, password: Any, place: str, browser: str = "", code: Any = "") -> tuple[Person, bool]:
        """The person, or one answer for every kind of miss."""
        given, password = clean_email(email), _password(password)
        with self._db() as db:
            row = db.execute("SELECT * FROM people WHERE email = ? AND removed IS NULL", (given,)).fetchone()
            known = row is not None and browser and db.execute(
                "SELECT 1 FROM browsers WHERE hash = ? AND person_id = ?", (digest(browser), row["id"])
            ).fetchone()
        mine = f"browser:{digest(browser)}" if known else f"login:{place}:{digest(given)}"
        keys = {mine: 5} if known else {mine: 5, f"place:{place}": 25}
        began = self.slow.take(keys)
        right = check_password(password, row["password"] if row else self._nobody)
        if row is None or not right:
            if began:
                _record("someone", "sign-in slowed down", place, "refused")
            raise SigninError("That email address and password do not go together.", 401)
        self.slow.clear(mine)
        self.slow.give_back(f"place:{place}")
        if row["totp"]:
            if not isinstance(code, str) or not code.strip():
                raise SigninError(NEEDS_CODE, 401, need="code")
            self.check_code(row["id"], code)
        with self._db() as db:
            return self._person(db, self._one(db, row["id"])), bool(known)

    def open_session(self, person: Person, old: str = "", *, know_browser: bool = True, guest_demo: bool = False) -> tuple[str, str]:
        """A new token every time. What the browser held before is ended, never taken over."""
        token, browser, now = secrets.token_urlsafe(32), secrets.token_urlsafe(32), _now()
        guest = bool(guest_demo or person.guest_demo)
        with self._db(write=True) as db:
            db.execute(
                "DELETE FROM sessions WHERE hash = ? OR created < ? OR seen < ?",
                (digest(old), now - SESSION_S, now - IDLE_S),
            )
            db.execute(
                "INSERT INTO sessions (hash, person_id, created, seen, guest_demo) VALUES (?, ?, ?, ?, ?)",
                (digest(token), person.id, now, now, 1 if guest else None),
            )
            if know_browser:
                db.execute("INSERT INTO browsers VALUES (?, ?, ?)", (digest(browser), person.id, now))
            for table in ("sessions", "browsers"):
                db.execute(
                    f"DELETE FROM {table} WHERE person_id = ? AND hash NOT IN (SELECT hash FROM {table}"
                    " WHERE person_id = ? ORDER BY created DESC, rowid DESC LIMIT ?)",
                    (person.id, person.id, MAX_SESSIONS),
                )
        return token, browser if know_browser else ""

    def session(self, token: str) -> Person | None:
        return self.session_by_hash(digest(token)) if token else None

    def session_by_hash(self, key: str) -> Person | None:
        now = _now()
        with self._db() as db:
            row = db.execute(
                "SELECT p.*, s.seen, s.created AS session_at, s.guest_demo AS session_guest FROM sessions s JOIN people p ON p.id = s.person_id"
                " WHERE s.hash = ? AND p.removed IS NULL AND s.created > ? AND s.seen > ?",
                (key, now - SESSION_S, now - IDLE_S),
            ).fetchone()
            if row is None:
                return None
            from CortexOS.crew import guest_demo

            session_guest = bool(row["session_guest"]) if "session_guest" in row.keys() and row["session_guest"] else False
            person = self._person(db, row, key, session_guest=session_guest)
            if person.guest_demo:
                started = float(row["session_at"] or 0)
                if started and now - started > guest_demo.TTL_S:
                    db.execute("DELETE FROM sessions WHERE hash = ?", (key,))
                    return None
            if now - row["seen"] > SEEN_EVERY_S:
                with contextlib.suppress(sqlite3.OperationalError):  # a full disk does not sign anybody out
                    db.execute("UPDATE sessions SET seen = ? WHERE hash = ?", (now, key))
            return person

    def close_session(self, key: str) -> None:
        with self._db(write=True) as db:
            db.execute("DELETE FROM sessions WHERE hash = ?", (key,))

    @staticmethod
    def _sign_out_all(db: sqlite3.Connection, person_id: str) -> None:
        db.execute("DELETE FROM sessions WHERE person_id = ?", (person_id,))
        db.execute("DELETE FROM browsers WHERE person_id = ?", (person_id,))

    def sign_out_everywhere(self, person_id: str) -> None:
        with self._db(write=True) as db:
            self._sign_out_all(db, person_id)

    def change_password(self, person: Person, old: Any, new: Any) -> None:
        """Every session ends, this one too; the route opens a new one here."""
        old = _password(old)
        self.slow.take({f"change:{person.id}": 5})
        with self._db() as db:
            row = db.execute("SELECT password FROM people WHERE id = ?", (person.id,)).fetchone()
        if not check_password(old, row["password"]):
            raise SigninError("That is not your password now.", 403)
        self.slow.clear(f"change:{person.id}")
        kept = hash_password(new_password(new, person.name, person.email))
        with self._db(write=True) as db:
            db.execute("UPDATE people SET password = ? WHERE id = ?", (kept, person.id))
            db.execute("DELETE FROM links WHERE person_id = ?", (person.id,))
            self._sign_out_all(db, person.id)

    # -- people and links -----------------------------------------------------

    def first_id(self) -> str:
        """The person who set this Crew up. Kept even after they are removed, so nobody takes their place."""
        with self._db() as db:
            row = db.execute("SELECT id FROM people ORDER BY created, rowid LIMIT 1").fetchone()
        return str(row["id"]) if row else ""

    def people(self) -> list[dict[str, Any]]:
        now = _now()
        with self._db() as db:
            rows = db.execute(
                "SELECT p.id, p.name, p.email, p.role, p.created, p.money, p.activity, p.totp IS NOT NULL AS two_step,"
                " COUNT(s.hash) AS sessions, MAX(s.seen) AS seen"
                " FROM people p LEFT JOIN sessions s ON s.person_id = p.id AND s.created > ? AND s.seen > ?"
                " WHERE p.removed IS NULL GROUP BY p.id ORDER BY p.created",
                (now - SESSION_S, now - IDLE_S),
            ).fetchall()
        out = []
        for r in rows:
            money, activity = rights(r["role"], r["money"], r["activity"])
            out.append({**dict(r), "money": money, "activity": activity, "two_step": bool(r["two_step"]),
                        "created": _iso(r["created"]), "seen": _iso(r["seen"]) if r["seen"] else None})
        return out

    def everybody(self) -> list[dict[str, Any]]:
        """People who are here and people who were removed, without the ones already deleted."""
        with self._db() as db:
            rows = db.execute(
                "SELECT id, name, email, role, money, activity, totp IS NOT NULL AS two_step, created, removed FROM people"
                " WHERE removed IS NULL OR email != '' ORDER BY created"
            ).fetchall()
        return [{**dict(r), "created": _iso(r["created"]), "removed": _iso(r["removed"]) if r["removed"] else None} for r in rows]

    @staticmethod
    def _one(db: sqlite3.Connection, person_id: str) -> sqlite3.Row:
        row = db.execute("SELECT * FROM people WHERE id = ? AND removed IS NULL", (person_id,)).fetchone()
        if row is None:
            raise SigninError("That person is not here any more.", 404)
        return row

    @staticmethod
    def _still_an_owner(db: sqlite3.Connection, leaving: str) -> None:
        if not db.execute(
            "SELECT 1 FROM people WHERE role = ? AND removed IS NULL AND id != ?", (OWNER, leaving)
        ).fetchone():
            raise SigninError("This is the only owner. Make somebody else an owner first.", 409)

    def set_role(self, person_id: str, role: Any) -> dict[str, Any]:
        role = clean_role(role)
        with self._db(write=True) as db:
            row = self._one(db, person_id)
            if row["role"] == OWNER and role != OWNER:
                self._still_an_owner(db, person_id)
                db.execute("DELETE FROM links WHERE made_by = ? AND used IS NULL", (person_id,))
            # A new role starts from what that role usually has, so nobody keeps a right by accident.
            keep = "" if role == row["role"] else ", money = NULL, activity = NULL"
            db.execute(f"UPDATE people SET role = ?{keep} WHERE id = ?", (role, person_id))
        if role != row["role"]:
            revoke.shut(self.dir, person_id, row["name"], role=role)
        return {"id": person_id, "name": row["name"], "role": role}

    def set_rights(self, person_id: str, money: Any = None, activity: Any = None) -> dict[str, Any]:
        wanted = {k: v for k, v in (("money", money), ("activity", activity)) if v is not None}
        if not wanted or not all(isinstance(v, bool) for v in wanted.values()):
            raise SigninError("Say on or off for Money or Activity log.")
        with self._db(write=True) as db:
            row = self._one(db, person_id)
            if row["role"] == OWNER:
                raise SigninError("An owner always sees both.", 409)
            for name, on in wanted.items():
                db.execute(f"UPDATE people SET {name} = ? WHERE id = ?", (int(on), person_id))
            row = self._one(db, person_id)
        now_money, now_activity = rights(row["role"], row["money"], row["activity"])
        return {"id": person_id, "name": row["name"], "money": now_money, "activity": now_activity}

    # -- 2-step sign-in -------------------------------------------------------

    @staticmethod
    def _required(db: sqlite3.Connection) -> bool:
        return db.execute("SELECT 1 FROM settings WHERE name = 'two_step' AND value = '1'").fetchone() is not None

    def two_step_required(self) -> bool:
        with self._db() as db:
            return self._required(db)

    def require_two_step(self, on: Any, owner_id: str) -> None:
        if not isinstance(on, bool):
            raise SigninError("Say on or off.")
        with self._db(write=True) as db:
            if on and not self._one(db, owner_id)["totp"]:
                raise SigninError("Set up 2-step sign-in for yourself first, then require it from everyone.", 409)
            db.execute("INSERT OR REPLACE INTO settings VALUES ('two_step', ?)", ("1" if on else "0",))

    def _confirm_password(self, person: Person, password: Any) -> None:
        password = _password(password)
        self.slow.take({f"change:{person.id}": 5})
        with self._db() as db:
            row = self._one(db, person.id)
        if not check_password(password, row["password"]):
            raise SigninError("That is not your password now.", 403)
        self.slow.clear(f"change:{person.id}")

    def two_step_start(self, person: Person, password: Any) -> dict[str, str]:
        """A new key, not in use until a code from it has come back."""
        if person.two_step:
            raise SigninError("2-step sign-in is on already.", 409)
        self._confirm_password(person, password)
        secret = totp.new_secret()
        with self._db(write=True) as db:
            db.execute("UPDATE people SET totp_new = ? WHERE id = ?", (secret, person.id))
        return {"secret": secret, "address": totp.address(secret, person.email)}

    def _new_recovery(self, db: sqlite3.Connection, person_id: str) -> list[str]:
        letters = "abcdefghjkmnpqrstuvwxyz23456789"
        codes = ["-".join("".join(secrets.choice(letters) for _ in range(5)) for _ in range(2)) for _ in range(RECOVERY_CODES)]
        db.execute("DELETE FROM recovery WHERE person_id = ?", (person_id,))
        db.executemany("INSERT INTO recovery VALUES (?, ?)", [(person_id, _recovery(c)) for c in codes])
        return codes

    def two_step_confirm(self, person: Person, code: Any) -> list[str]:
        """Turns it on. The recovery codes are in this one answer and are kept only as hashes."""
        given = text(code, "the code", 20)
        self.slow.take({f"code:{person.id}": 5})
        with self._db(write=True) as db:
            row = self._one(db, person.id)
            step = totp.step_of(row["totp_new"], given, _now()) if row["totp_new"] and not row["totp"] else None
            if step is None:
                raise SigninError(WRONG_CODE, 403)
            db.execute("UPDATE people SET totp = totp_new, totp_new = NULL, totp_step = ? WHERE id = ?", (step, person.id))
            codes = self._new_recovery(db, person.id)
            db.execute("DELETE FROM sessions WHERE person_id = ? AND hash != ?", (person.id, person.session))
        self.slow.clear(f"code:{person.id}")
        return codes

    def check_code(self, person_id: str, code: str) -> str:
        """An app code or a recovery code, each good once. Says which it was."""
        self.slow.take({f"code:{person_id}": 5})
        given, used = code[:40], ""
        with self._db(write=True) as db:
            row = self._one(db, person_id)
            if row["totp"]:
                step = totp.step_of(row["totp"], given, _now(), after=-1 if row["totp_step"] is None else row["totp_step"])
                if step is not None:
                    db.execute("UPDATE people SET totp_step = ? WHERE id = ?", (step, person_id))
                    used = "app"
                elif db.execute("DELETE FROM recovery WHERE person_id = ? AND hash = ?", (person_id, _recovery(given))).rowcount:
                    used = "recovery"
        if not used:
            raise SigninError(WRONG_CODE, 401, need="code")
        self.slow.clear(f"code:{person_id}")
        return used

    def recovery_left(self, person_id: str) -> int:
        with self._db() as db:
            return db.execute("SELECT COUNT(*) FROM recovery WHERE person_id = ?", (person_id,)).fetchone()[0]

    def recovery_again(self, person: Person, password: Any, code: Any) -> list[str]:
        self._confirm_password(person, password)
        self.check_code(person.id, text(code, "the code", 40))
        with self._db(write=True) as db:
            return self._new_recovery(db, person.id)

    def two_step_off(self, person: Person, password: Any, code: Any) -> None:
        with self._db() as db:
            if self._required(db):
                raise SigninError("The owner requires 2-step sign-in, so it cannot be switched off.", 409)
        self._confirm_password(person, password)
        self.check_code(person.id, text(code, "the code", 40))
        self.two_step_reset(person.id, sign_out=False)

    def two_step_reset(self, person_id: str, *, sign_out: bool = True) -> str:
        with self._db(write=True) as db:
            row = self._one(db, person_id)
            db.execute("UPDATE people SET totp = NULL, totp_new = NULL, totp_step = NULL WHERE id = ?", (person_id,))
            db.execute("DELETE FROM recovery WHERE person_id = ?", (person_id,))
            if sign_out:
                self._sign_out_all(db, person_id)
        return str(row["name"])

    def forget(self, person_id: str) -> str:
        """Remove the person and take the name and address off the account. History elsewhere keeps the name."""
        with self._db(write=True) as db:
            row = db.execute("SELECT * FROM people WHERE id = ?", (person_id,)).fetchone()
            if row is None:
                raise SigninError("That person is not here any more.", 404)
            if row["role"] == OWNER and row["removed"] is None:
                self._still_an_owner(db, person_id)
            db.execute(
                "UPDATE people SET removed = COALESCE(removed, ?), password = '', email = '', name = ?, money = NULL,"
                " activity = NULL, totp = NULL, totp_new = NULL, totp_step = NULL WHERE id = ?",
                (_now(), f"Deleted person {person_id[:4]}", person_id),
            )
            db.execute("DELETE FROM recovery WHERE person_id = ?", (person_id,))
            db.execute("DELETE FROM links WHERE made_by = ? OR person_id = ? OR note = ?", (person_id, person_id, row["name"]))
            self._sign_out_all(db, person_id)
        revoke.shut(self.dir, person_id, row["name"])
        return str(row["name"])

    def remove(self, person_id: str) -> str:
        with self._db(write=True) as db:
            row = self._one(db, person_id)
            if row["role"] == OWNER:
                self._still_an_owner(db, person_id)
            db.execute("UPDATE people SET removed = ?, password = '' WHERE id = ?", (_now(), person_id))
            db.execute("DELETE FROM links WHERE (made_by = ? OR person_id = ?) AND used IS NULL", (person_id, person_id))
            self._sign_out_all(db, person_id)
        revoke.shut(self.dir, person_id, row["name"])
        return str(row["name"])

    def make_link(self, made_by: str, role: Any = MEMBER, note: Any = "", person_id: str = "") -> dict[str, Any]:
        """A link that works once. With ``person_id`` it sets that person's new password."""
        role, token = clean_role(role), secrets.token_urlsafe(32)
        note = " ".join(text(note, "a note", 80).split()) if note else ""
        expires = _now() + (RESET_S if person_id else LINK_S)
        with self._db(write=True) as db:
            if person_id:
                row = self._one(db, person_id)
                role, note = row["role"], row["name"]
                db.execute("DELETE FROM links WHERE person_id = ? AND used IS NULL", (person_id,))
            link_id = secrets.token_hex(8)
            db.execute(
                "INSERT INTO links VALUES (?, ?, ?, ?, ?, ?, ?, NULL)",
                (link_id, digest(token), role, note, person_id, made_by, expires),
            )
        return {"id": link_id, "token": token, "role": role, "note": note, "expires": _iso(expires)}

    def links(self) -> list[dict[str, Any]]:
        with self._db() as db:
            rows = db.execute(
                "SELECT id, role, note, person_id != '' AS reset, expires FROM links"
                " WHERE used IS NULL AND expires > ? ORDER BY expires",
                (_now(),),
            ).fetchall()
        return [{**dict(r), "reset": bool(r["reset"]), "expires": _iso(r["expires"])} for r in rows]

    def drop_link(self, link_id: str) -> None:
        with self._db(write=True) as db:
            if not db.execute("DELETE FROM links WHERE id = ? AND used IS NULL", (link_id,)).rowcount:
                raise SigninError("That link is not open any more.", 404)

    _DEAD = "This link does not work any more. It works once, for a limited time. Ask for a new one."

    def read_link(self, token: Any) -> sqlite3.Row:
        with self._db() as db:
            row = db.execute(
                "SELECT l.*, p.name, p.email FROM links l LEFT JOIN people p ON p.id = l.person_id"
                " WHERE l.hash = ? AND l.used IS NULL AND l.expires > ?",
                (digest(text(token, "the link", 200)), _now()),
            ).fetchone()
        if row is None:
            raise SigninError(self._DEAD, 404)
        return row

    def _use(self, db: sqlite3.Connection, key: str) -> None:
        """Inside the writing transaction, so of two at once only one gets through."""
        if not db.execute(
            "UPDATE links SET used = ? WHERE hash = ? AND used IS NULL AND expires > ?", (_now(), key, _now())
        ).rowcount:
            raise SigninError(self._DEAD, 404)

    def join(self, token: Any, name: Any, email: Any, password: Any) -> tuple[Person, bool]:
        """Use a link: a new person, or a new password. The flag says which (True: new password)."""
        row = self.read_link(token)
        if not row["person_id"]:
            return self._add(name, email, row["role"], password, link=row["hash"]), False
        kept = hash_password(new_password(password, row["name"], row["email"]))
        with self._db(write=True) as db:
            self._use(db, row["hash"])
            person = self._one(db, row["person_id"])
            db.execute("UPDATE people SET password = ? WHERE id = ?", (kept, person["id"]))
            self._sign_out_all(db, person["id"])
        with self._db() as db:
            return self._person(db, self._one(db, person["id"])), True

    def federated(self, name: Any, email: Any, role: str = VIEWER, *, create: bool = True) -> Person:
        """Find by email, or add with an unusable password. OpenID Connect is the factor.

        Never mints an owner. Unknown emails are refused unless ``create`` is true (the caller
        has already checked the auto-provision flag and any domain allow-list).
        """
        email = clean_email(email)
        with self._db() as db:
            row = db.execute("SELECT * FROM people WHERE email = ? AND removed IS NULL", (email,)).fetchone()
            if row is not None:
                return self._person(db, row)
        if not create:
            raise SigninError("That sign-in did not work. Try again.", 401)
        role = clean_role(role)
        if role == OWNER:
            role = VIEWER
        try:
            shown = clean_name(name) if isinstance(name, str) else ""
        except SigninError:
            shown = ""
        if not shown:
            local = email.split("@")[0].replace(".", " ").replace("_", " ")
            try:
                shown = clean_name(local)
            except SigninError:
                shown = clean_name("Signed in person")
        return self._add(shown, email, role, secrets.token_urlsafe(24) + " extra words")

    def flag_guest(self, person_id: str) -> None:
        """Persist that this person is a guest-demo visitor. Survives a restart."""
        with self._db(write=True) as db:
            db.execute("UPDATE people SET guest_demo = 1, money = 0, activity = 0 WHERE id = ?", (person_id,))

    def hold_oidc(self, person_id: str) -> str:
        """A short-lived proof that OpenID Connect succeeded; 2-step is still to come."""
        token, until = secrets.token_urlsafe(32), _now() + OIDC_PENDING_S
        with self._db(write=True) as db:
            db.execute("DELETE FROM oidc_pending WHERE until < ?", (_now(),))
            db.execute("INSERT INTO oidc_pending VALUES (?, ?, ?)", (digest(token), person_id, until))
        return token

    def finish_oidc(self, token: str, code: Any) -> Person:
        """The authenticator code, then the OpenID pending proof is spent and the person may have a session."""
        key = digest(token) if token else ""
        with self._db() as db:
            row = db.execute(
                "SELECT person_id FROM oidc_pending WHERE hash = ? AND until > ?", (key, _now())
            ).fetchone()
        if row is None:
            raise SigninError("That sign-in did not work. Try again.", 401)
        person_id = str(row["person_id"])
        self.check_code(person_id, text(code, "the code", 40))
        with self._db(write=True) as db:
            db.execute("DELETE FROM oidc_pending WHERE hash = ?", (key,))
        with self._db() as db:
            return self._person(db, self._one(db, person_id))


def _record(who: str, action: str, subject: str, result: str = "ok") -> None:
    """The activity list says what was done; when it cannot be written, the log does."""
    from CortexOS.crew import activity

    try:
        activity.record(who, action, subject, result)
    except activity.ActivityError as exc:
        log.warning("%s was not written to the activity list: %s", action, exc)


# -- the gate -----------------------------------------------------------------

COOKIE = "crew_session"
BROWSER_COOKIE = "crew_browser"

SAFE = frozenset({"GET", "HEAD"})
#: The typeface of the app (ui/fonts, OFL). The sign-in page shows it too, so it is public like look.css.
FONTS = ("/fonts/inter-latin-wght-normal.woff2", "/fonts/inter-latin-ext-wght-normal.woff2")
#: What a phone reads to put the app on its Home Screen: the name Netie and its pictures. A phone asks for them without the session,
#: and an iPhone sends messages only to an app that stands there.
SHELF = ("/app.webmanifest", "/art/icon-180.png", "/art/icon-192.png", "/art/icon-512.png")
#: Everything a person without a session may ask for. Exact, or it is not on the list.
PUBLIC = frozenset(
    {(m, p) for m in SAFE for p in ("/signin", "/signin.css", "/signin.js", "/app.css", "/look.css", "/healthz", "/crew/signin/me", *FONTS, *SHELF)}
    | {("POST", f"/crew/signin/{p}") for p in ("setup", "enter", "link", "join", "guest-demo")}
    # Care's two doors have a lock of their own: a code that an owner made and that runs out.
    | {("POST", f"/crew/care/door/{p}") for p in ("support", "data")}
    # A linked laptop calls in with a key of its own, and gets a 401 without one.
    | {("POST", f"/crew/laptop/link/{p}") for p in ("pair", "poll", "tell", "take", "done", "bye")}
)
#: OpenID start and return. Exact names only, so an unknown provider is still asked for a session.
_SSO = re.compile(r"/crew/signin/sso/(google|microsoft|okta)(?:/callback)?$")
#: A form that somebody of the company gave the link of. The link is the key, and its answers wait for a yes.
_FORM = re.compile(r"/form/[A-Za-z0-9_-]{16,}|/book/[A-Za-z0-9_-]{16,}(?:/done/[A-Za-z0-9_-]{16,}(?:\.ics)?)?")
#: A file of a shipped page. The page runs without the cookie, so the address carries a pass that the page's own route checks: one
#: person, one page, one version, and it ends.
_APP_FILE = re.compile(r"/apps/[a-z0-9-]{3,48}/~[A-Za-z0-9_-]{32}/.*")
#: What anybody signed in may change: their own account.
OWN = frozenset(
    {"/crew/signin/out", "/crew/signin/out-everywhere", "/crew/signin/password"}
    | {f"/crew/signin/two-step/{p}" for p in ("start", "confirm", "off", "codes")}
)
#: Several reads in one trip (``ui_bundle.py``). Each read inside it passes this gate again, on its own.
PACK = "/crew/pack"
#: One line for all that a tab listens to (``bells.py``). Each stream on it passes this gate again, on its own. Naming them changes
#: nothing, so who only reads may do it too.
BELLS = "/crew/bells"
_LINE = re.compile(rf"{BELLS}/[A-Za-z0-9_-]{{16,64}}")
#: Asked with a body because it holds the words of a page, and it changes nothing: also for who only reads.
ASKS = frozenset({("POST", "/crew/links/page")})
#: The parts of the company app. A viewer reads them, a member also changes them.
PARTS = ("/crew/bots", "/crew/spaces", "/crew/confirms", "/crew/runs", "/crew/company", "/crew/gather", "/crew/outputs",
         "/crew/team", "/crew/jobs", "/crew/suite", "/crew/push", "/crew/schedule", "/crew/netie", "/crew/docs", "/crew/trail", "/crew/questions", "/crew/calendar", "/crew/tables", "/crew/when", "/crew/web", "/crew/skills", "/crew/past", "/crew/north-star", "/crew/film", "/crew/laptop", "/crew/stock", "/crew/apps", "/apps", "/crew/computers", "/crew/flows", "/crew/constructor", "/crew/links", "/crew/check", "/crew/machines", "/crew/billing", "/crew/bills", "/crew/factory", "/crew/meetings", "/crew/day")
#: Letters are for people who work with them. A viewer does not read them.
MEMBER_PARTS = ("/crew/mail",)
#: Everybody signed in may read these, and only an owner may change them.
READ_PARTS = ("/crew/activity", "/crew/health", "/crew/signin/me", "/crew/signin/names")
#: Inside a part, and still only an owner's: money, which company, how the figures look, and keys.
OWNER_WRITES = ("/crew/company/space", "/crew/company/workspace", "/crew/company/numbers/template", "/crew/netie/limits")
_KEY_ROUTES = re.compile(r"/crew/gather/[^/]+/service(?:/.*)?")
#: The app's own files: one name at the top, or a picture.
_FILES = re.compile(r"/(?:app|art/[A-Za-z0-9._-]+|[A-Za-z0-9_-]+\.(?:js|css|webmanifest|svg|png|ico))")


def _under(path: str, roots: tuple[str, ...]) -> bool:
    return any(path == r or path.startswith(r + "/") for r in roots)


def may(role: str, method: str, path: str) -> bool:
    """What a role may do. ``method`` is ``WEBSOCKET`` for a socket, which counts as writing.

    Whatever is not named here is an owner's: the vault, people, care, the operator's desk, and
    every part that nobody has thought about yet.
    """
    if role == OWNER or path in OWN or (method, path) in ASKS or (path in (PACK, BELLS) and method in SAFE):
        return True
    if method == "PUT" and _LINE.fullmatch(path):
        return True
    reading = method in SAFE
    if reading and (_FILES.fullmatch(path) or _under(path, READ_PARTS)):
        return True
    if not reading and (_under(path, OWNER_WRITES) or _KEY_ROUTES.fullmatch(path)):
        return False
    if role == MEMBER:
        return _under(path, PARTS + MEMBER_PARTS)
    return role == VIEWER and reading and _under(path, PARTS)


def _networks(raw: str) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    out = []
    for part in raw.split(","):
        try:
            if part.strip():
                out.append(ipaddress.ip_network(part.strip(), strict=False))
        except ValueError:
            log.warning("%s: %r is not an address, so it is not trusted", PROXY_ENV, part.strip())
    return out


def _inside(host: str, networks: list[Any]) -> bool:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(address in n for n in networks)


def place_of(scope: Scope) -> str:
    """Where a try comes from. One IPv6 customer holds a whole /64, so that counts as one place."""
    host = str((scope.get("client") or ("unknown",))[0])
    try:
        address = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        return host[:80]
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


def cookie_name(scope: Scope, name: str = COOKIE) -> str:
    """Over https the name starts with ``__Host-``: then only this exact site can have set it."""
    return f"__Host-{name}" if scope.get("scheme") in {"https", "wss"} else name


def cookie(scope: Scope, name: str = COOKIE) -> str:
    raw = "; ".join(Headers(scope=scope).getlist("cookie"))
    return cookie_parser(raw).get(cookie_name(scope, name), "")


def _bare(netloc: str) -> str:
    return re.sub(r":(80|443)$", "", netloc.strip().lower())


CONFIRM = re.compile(r"/crew/confirms/([^/]+)")
#: Looks at a question before it is answered: why this person may not, and what to write down after.
Answers = Callable[[str], tuple[str, Callable[[], None]]]


class _Ended(Exception):
    """The session ended while an answer was still going out. That is as it should be, so Care does not count it as a fault."""

    _netie_noted = True


async def _whole(receive: Receive) -> tuple[bytes | None, Receive]:
    """The body, to be looked at before the app has it, and a ``receive`` that gives it again. None when it is too big."""
    parts, more = bytearray(), True
    first: Message | None = None
    while more:
        message = await receive()
        if message["type"] != "http.request":
            first, more = message, False
            break
        parts.extend(message.get("body", b""))
        more = bool(message.get("more_body"))
        if len(parts) > SENT_BYTES:
            return None, receive
    given = [{"type": "http.request", "body": bytes(parts), "more_body": False}, *([first] if first else [])]

    async def again() -> Message:
        return given.pop(0) if given else await receive()

    return bytes(parts), again


class Gate:
    """In front of the whole application. Anything it does not know is refused."""

    LOOK_AGAIN_S = 30

    def __init__(self, app: Any, store: SigninStore, answers: Answers | None = None) -> None:
        self.app = app
        self.store = store
        self.answers = answers
        self.proxies = _networks(os.environ.get(PROXY_ENV, ""))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        kind = scope["type"]
        if kind == "lifespan":
            await self.app(scope, receive, send)
            return
        if kind not in {"http", "websocket"}:
            raise RuntimeError(f"sign-in does not know {kind!r} connections, so it refuses them")
        headers = Headers(scope=scope)
        scope, host = self._behind_proxy(scope, headers)
        method = "WEBSOCKET" if kind == "websocket" else str(scope["method"]).upper()
        path = str(scope["path"])
        person = self.store.session(cookie(scope))
        no = self._refusal(scope, headers, host, method, path, person)
        if no is not None:
            if kind == "websocket":
                await send({"type": "websocket.close", "code": 1008, "reason": "Sign in first."})
            else:
                await no(scope, receive, send)
            return
        if kind == "http" and person is not None and not person.money and method not in SAFE and path.startswith("/crew/") and not path.startswith("/crew/signin/"):
            body, receive = await _whole(receive)
            why = "That is too much to send in one go." if body is None else access.may_send(method, path, headers.get("content-type", ""), body)
            if why:
                await JSONResponse({"detail": why}, 413 if body is None else 422, {"Cache-Control": "no-store"})(scope, receive, send)
                return
        mark = _person.set(person)
        try:
            asked = CONFIRM.fullmatch(path) if self.answers and method == "POST" else None
            if asked and self.answers:
                refused, note = self.answers(asked[1])
                if refused:
                    await JSONResponse({"detail": refused}, 403)(scope, receive, send)
                    return
                await self._watched(scope, receive, send, person)
                note()
                return
            await self._watched(scope, receive, send, person)
        finally:
            _person.reset(mark)

    def _behind_proxy(self, scope: Scope, headers: Headers) -> tuple[Scope, str]:
        """Forwarded headers count only when the setting names the machine that sent them."""
        host = headers.get("host", "")
        if not _inside(str((scope.get("client") or ("",))[0]), self.proxies):
            return scope, host
        scope = dict(scope)
        if headers.get("x-forwarded-proto", "").split(",")[-1].strip().lower() == "https":
            scope["scheme"] = "wss" if scope["type"] == "websocket" else "https"
        hops = [h.strip() for h in headers.get("x-forwarded-for", "").split(",") if h.strip()]
        came = next((h for h in reversed(hops) if not _inside(h, self.proxies)), "")
        if came:
            scope["client"] = (came, 0)
        return scope, headers.get("x-forwarded-host", "").split(",")[-1].strip() or host

    @staticmethod
    def _refusal(
        scope: Scope, headers: Headers, host: str, method: str, path: str, person: Person | None
    ) -> Response | None:
        def no(code: int, why: str) -> Response:
            return JSONResponse({"detail": why}, code, headers={"Cache-Control": "no-store"})

        if method in SAFE and _APP_FILE.fullmatch(path) and not scope.get("root_path"):
            return None
        site = headers.get("sec-fetch-site", "")
        if method not in SAFE:
            origin = headers.get("origin")
            same = bool(host) and origin is not None and _bare(urlsplit(origin).netloc) == _bare(host)
            # A browser names the page that asks. No name means no browser, or a page that hides.
            if not same and not (origin is None and site == "same-origin"):
                return no(403, "Another website asked for this, so it was refused.")
        elif site in {"cross-site", "same-site"} and headers.get("sec-fetch-mode") != "navigate":
            return no(403, "Another website asked for this, so it was refused.")
        if ((method, path) in PUBLIC or (method in {"GET", "HEAD", "POST"} and _FORM.fullmatch(path))) and not scope.get("root_path"):
            return None
        if method in SAFE and _SSO.fullmatch(path) and not scope.get("root_path"):
            return None
        if method == "POST" and path == "/crew/signin/sso/code" and not scope.get("root_path"):
            return None
        if person is None:
            if method == "GET" and re.fullmatch(r"/apps/[a-z0-9-]+/", path):
                return RedirectResponse(f"/signin?to={quote(path, safe='')}", 303, {"Cache-Control": "no-store"})
            if method == "GET" and "text/html" in headers.get("accept", ""):
                from CortexOS.crew import bots

                to = "?to=owner" if path == "/desk" else "?to=desk" if path == "/" and not bots.customer_mode() else ""
                return RedirectResponse("/signin" + to, 303, {"Cache-Control": "no-store"})
            return no(401, "Please sign in.")
        if person.must_enrol and path not in OWN and path != "/crew/signin/me" and not (method in SAFE and _FILES.fullmatch(path) and path != "/app"):
            if method == "GET" and "text/html" in headers.get("accept", ""):
                return RedirectResponse("/signin#two-step", 303, {"Cache-Control": "no-store"})
            return no(403, "Set up 2-step sign-in first. Open your account page.")
        if may(person.role, method, path):
            why = access.refusal(person.money, person.activity, method, path)
            if not why:
                return None
            stub, body = access.empty_answer(method, path)
            return JSONResponse(body, 200, {"Cache-Control": "no-store"}) if stub else no(403, why)
        if method == "GET" and path == "/":  # the operator's desk is not theirs, the app is
            return RedirectResponse("/app", 303, {"Cache-Control": "no-store"})
        if person.role == VIEWER and method not in SAFE:
            return no(403, "You can read here but not change anything. Ask an owner if you need to.")
        return no(403, "Only an owner can do this.")

    async def _watched(self, scope: Scope, receive: Receive, send: Send, person: Person | None) -> None:
        """Pass it on, and stop a long answer when the session behind it ends."""
        looked = (self.store.changes, _now())
        begun = sized = ended = False
        held: dict[str, Any] | None = None  # an answer that is being written again for who may not see all of it
        parts = bytearray()

        def live() -> bool:
            nonlocal looked
            if person is None or (looked[0] == self.store.changes and _now() - looked[1] < self.LOOK_AGAIN_S):
                return True
            looked = (self.store.changes, _now())
            now = self.store.session_by_hash(person.session)
            if now is None:
                return False
            method = "WEBSOCKET" if scope["type"] == "websocket" else str(scope["method"]).upper()
            if (now.money, now.activity) != (person.money, person.activity) and access.refusal(now.money, now.activity, method, scope["path"]):
                return False
            return scope["type"] == "http" or may(now.role, "WEBSOCKET", scope["path"])

        trimmed = person is not None and not (person.money and person.activity) and scope["type"] == "http" and str(scope["path"]).startswith("/crew/") and scope["path"] not in (PACK, BELLS) and not str(scope["path"]).startswith("/crew/signin/")

        packable = False
        if trimmed:  # what is trimmed must arrive as words; it is packed again here
            packable = "gzip" in Headers(scope=scope).get("accept-encoding", "")
            scope["headers"] = [(k, v) for k, v in scope["headers"] if k != b"accept-encoding"]

        async def out(message: Message) -> None:
            nonlocal begun, sized, ended, held
            if ended:
                raise _Ended
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                sized = "content-length" in headers
                if scope["path"].startswith("/crew"):
                    headers["Cache-Control"] = "no-store"
                if trimmed and not (person.money and not str(scope["path"]).endswith("/story")):
                    held = message
                    return
            elif message["type"] == "http.response.body" and held is not None:
                parts.extend(message.get("body", b""))
                if message.get("more_body"):
                    return
                assert person is not None
                headers = MutableHeaders(scope=held)
                body = access.rewrite(person.money, person.activity, scope["path"], headers.get("content-type", ""), bytes(parts))
                if packable and len(body) > 600:
                    body = gzip.compress(body, 5, mtime=0)
                    headers["content-encoding"] = "gzip"
                headers["content-length"] = str(len(body))
                if not person.money and "content-disposition" in headers:
                    headers["content-disposition"] = access.file_name(headers["content-disposition"])
                await send(held)
                held = None
                await send({"type": "http.response.body", "body": body})
                return
            elif message["type"] == "http.response.body":
                if begun and not live():
                    ended = True
                    if not sized:
                        await send({"type": "http.response.body", "body": b"", "more_body": False})
                    raise _Ended
                begun = True
            elif message["type"] == "websocket.send" and not live():
                ended = True
                await send({"type": "websocket.close", "code": 1008, "reason": "Signed out."})
                raise _Ended
            await send(message)

        async def heard() -> Message:
            nonlocal ended
            message = await receive()
            if message["type"] == "websocket.receive" and not live():
                ended = True
                await send({"type": "websocket.close", "code": 1008, "reason": "Signed out."})
                return {"type": "websocket.disconnect", "code": 1008}
            return message

        try:
            await self.app(scope, heard, out)
        except Exception:
            if not ended:
                raise


# -- from the computer itself -------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    """``owner-link``: a one-time link that sets a new password, for an owner who is locked out."""
    import argparse

    from CortexOS.crew.config import load_settings

    parser = argparse.ArgumentParser(description="Help an owner who cannot sign in")
    parser.add_argument("what", choices=["owner-link", "two-step-off"])
    parser.add_argument("--email", default="", help="which owner, when there is more than one")
    parser.add_argument("--address", default="", help="the address people open, such as http://127.0.0.1:8020")
    args = parser.parse_args(argv)
    settings = load_settings()
    store = SigninStore(settings.data_dir)
    owners = [p for p in store.people() if p["role"] == OWNER and args.email.strip().casefold() in {"", p["email"]}]
    if len(owners) != 1:
        print("Say which owner with --email." if owners else "There is no owner with that email address here.")
        return 1
    if args.what == "two-step-off":
        store.two_step_reset(owners[0]["id"])
        _record("someone", "switched off 2-step sign-in at the computer for", owners[0]["name"])
        print(f"2-step sign-in is off for {owners[0]['name']}. Sign in with the password and set it up again.")
        return 0
    link = store.make_link(owners[0]["id"], person_id=owners[0]["id"])
    address = args.address.rstrip("/") or f"http://127.0.0.1:{settings.port}"
    print(f"For {owners[0]['name']}. Works once, for one day:\n{address}/signin#join={link['token']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
