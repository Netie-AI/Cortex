"""Care: is this Netie well, which version is it, what went wrong, and who may come and look.

Two doors let somebody else's assistant in, each with its own code, both shut until the owner opens
them. ``support`` is for our maintenance engineer and never carries customer data: every sentence
it can say is written in this file or in the guide, with counts and dates added. ``data`` is for the
customer's own assistant: it reads the company's records and figures, and changes nothing.

Nothing that comes in through a door is ever run. ``propose_fix`` keeps a text for the owner to
read; no code here or anywhere applies it.

    python -m CortexOS.crew.care health      the health page in words, also when Crew is not running
    python -m CortexOS.crew.care faults      the latest faults
"""

from __future__ import annotations

import ast
import hashlib
import hmac
import importlib.util
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from contextvars import copy_context
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from CortexOS import __version__
from CortexOS.crew import activity, care_faults, sqlite_columns

log = logging.getLogger(__name__)

ROOT = care_faults.ROOT
GUIDE_DIR = Path(__file__).parent / "care_guide"
SUPPORT, DATA = "support", "data"
WHO = {SUPPORT: "Netie support", DATA: "Your own assistant"}
HOURS = {SUPPORT: (24, 7 * 24), DATA: (24, 30 * 24)}  # normal, most
FREE_TRIES = 5
MOST_WAIT_S = 60
CALLS_A_MINUTE = 60
AT_THIS_COMPUTER = "this-computer"  # opened with sign-in off: there is one person and no name
MAX_FAULTS = 500
MAX_WAITING = 20
MAX_TEXT = 4_000
MAX_PATCH = 60_000
RECORD_KINDS = ("accounts", "people", "deals", "tasks", "projects")
FREE_TEXT = frozenset({"about", "detail"})  # long notes of a record stay behind
SHUT = "This door is shut, or the code is not right. Ask the owner to open it on the Care page."
ENDED = "This code has ended. Ask the owner for a new one."

_SCHEMA = """
CREATE TABLE IF NOT EXISTS doors (
  profile TEXT PRIMARY KEY, hash TEXT NOT NULL, opened_at REAL NOT NULL, ends_at REAL NOT NULL,
  opened_by TEXT NOT NULL, calls INTEGER NOT NULL DEFAULT 0, last_call REAL);
CREATE TABLE IF NOT EXISTS faults (
  id TEXT PRIMARY KEY, type TEXT NOT NULL, place TEXT NOT NULL, route TEXT NOT NULL, trace TEXT NOT NULL,
  count INTEGER NOT NULL, first_at TEXT NOT NULL, last_at TEXT NOT NULL, version TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS proposals (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, text TEXT NOT NULL, patch TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'waiting', decided_at TEXT, decided_by TEXT);
CREATE TABLE IF NOT EXISTS kept (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class CareError(ValueError):
    """One plain sentence, the HTTP code for it, and seconds to wait."""

    def __init__(self, text: str, code: int = 422, wait: int = 0) -> None:
        super().__init__(text)
        self.code, self.wait = code, wait


def _iso(at: float | None = None) -> str:
    return datetime.fromtimestamp(time.time() if at is None else at, timezone.utc).isoformat(timespec="seconds")


def _digest(profile: str, code: str) -> str:
    """The door is part of what is hashed, so one door's code can never fit the other."""
    return hashlib.sha256(f"netie care {profile}\n{code}".encode()).hexdigest()


def _not_theirs(data_dir: Path, person_id: str, name: str) -> str:
    """Why this door may not stay open, or nothing. A door belongs to the owner who opened it."""
    if not person_id:
        return "Netie shut this door: it was opened before Netie kept who opens a door. Open it again if you still want it."
    if person_id == AT_THIS_COMPUTER:
        if not signin_on():
            return ""
        return "Netie shut this door: it was opened while sign-in was off, so nobody knows who opened it."
    from CortexOS.crew import signin

    if signin.standing(data_dir, person_id) == signin.OWNER:  # an owner always has Money
        return ""
    return f"Netie shut this door: {name}, who opened it, is no longer an owner here."


class CareStore:
    """care.db: doors, faults, proposals. No customer data is ever written here."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / "care.db"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        os.close(os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600))
        with self._open() as db:
            db.executescript(_SCHEMA)
            # Who opened it. A door from before has nobody, and is treated as shut.
            sqlite_columns.add(db, "doors", "person_id", "TEXT NOT NULL DEFAULT ''")
            sqlite_columns.add(db, "doors", "why", "TEXT NOT NULL DEFAULT ''")

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=20)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def _rows(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        with self._open() as db:
            return [dict(r) for r in db.execute(sql, args)]

    # -- small things ------------------------------------------------------

    def keep(self, name: str, value: Any) -> None:
        with self._open() as db:
            db.execute("INSERT OR REPLACE INTO kept VALUES (?, ?)", (name, json.dumps(value)))

    def kept(self, name: str) -> Any:
        row = self._rows("SELECT value FROM kept WHERE name = ?", name)
        return json.loads(row[0]["value"]) if row else None

    # -- doors -------------------------------------------------------------

    def open_door(self, profile: str, hours: Any, by: str, person_id: str = AT_THIS_COMPUTER) -> dict[str, Any]:
        """Open a door and give its code, this once. A code that was out before ends now."""
        normal, most = HOURS[_profile(profile)]
        hours = normal if hours is None else hours
        if isinstance(hours, bool) or not isinstance(hours, int) or not 1 <= hours <= most:
            raise CareError(f"Choose between 1 and {most} hours.")
        code, at = f"netie-{profile}-{secrets.token_urlsafe(32)}", time.time()
        with self._open() as db:
            db.execute(
                "INSERT OR REPLACE INTO doors (profile, hash, opened_at, ends_at, opened_by, person_id) VALUES (?, ?, ?, ?, ?, ?)",
                (profile, _digest(profile, code), at, at + hours * 3600, by, person_id),
            )
        return {"profile": profile, "code": code, "ends_at": _iso(at + hours * 3600)}

    def shut_door(self, profile: str) -> bool:
        """True when it was open. The code stops now, also for a session that is using it."""
        with self._open() as db:
            done = db.execute(
                "UPDATE doors SET ends_at = 0 WHERE profile = ? AND ends_at > ?", (_profile(profile), time.time())
            )
            return done.rowcount > 0

    def judge(self) -> None:
        """Shut every open door whose person may no longer hold one. Asked on every use of a code and every look at Care."""
        for row in self._rows("SELECT profile, hash, opened_by, person_id FROM doors WHERE ends_at > ?", time.time()):
            why = _not_theirs(self.data_dir, row["person_id"], row["opened_by"])
            if why:
                with self._open() as db:
                    db.execute("UPDATE doors SET ends_at = 0, why = ? WHERE profile = ? AND hash = ?", (why, row["profile"], row["hash"]))

    def shut_of(self, person_id: str, why: str) -> int:
        with self._open() as db:
            return db.execute(
                "UPDATE doors SET ends_at = 0, why = ? WHERE person_id = ? AND ends_at > ?", (why, person_id, time.time())
            ).rowcount

    def fits(self, profile: str, code: str) -> str:
        """``open``, ``ended`` or ``no``. Compared in constant time, also when there is no door."""
        self.judge()
        rows = self._rows("SELECT hash, ends_at FROM doors WHERE profile = ?", _profile(profile))
        held = rows[0]["hash"] if rows else _digest(profile, secrets.token_urlsafe(32))
        same = hmac.compare_digest(held, _digest(profile, code))
        if not same or not rows:
            return "no"
        return "open" if rows[0]["ends_at"] > time.time() else "ended"

    def used(self, profile: str) -> None:
        with self._open() as db:
            db.execute("UPDATE doors SET calls = calls + 1, last_call = ? WHERE profile = ?", (time.time(), profile))

    def doors(self) -> list[dict[str, Any]]:
        self.judge()
        held = {r["profile"]: r for r in self._rows("SELECT * FROM doors")}
        out = []
        for profile in (SUPPORT, DATA):
            row = held.get(profile)
            is_open = bool(row and row["ends_at"] > time.time())
            out.append(
                {
                    "profile": profile,
                    "open": is_open,
                    "opened_at": _iso(row["opened_at"]) if row and is_open else None,
                    "opened_by": (row["opened_by"] if row["person_id"] != AT_THIS_COMPUTER else "") if row and is_open else None,
                    "why": row["why"] if row and not is_open else "",
                    "ends_at": _iso(row["ends_at"]) if row and is_open else None,
                    "calls": row["calls"] if row else 0,
                    "last_call": _iso(row["last_call"]) if row and row["last_call"] else None,
                    "hours": HOURS[profile][0],
                    "most_hours": HOURS[profile][1],
                }
            )
        return out

    # -- faults ------------------------------------------------------------

    def add_fault(self, fault: dict[str, Any]) -> None:
        fault, at = care_faults.clean(fault), _iso()
        with self._open() as db:
            db.execute(
                "INSERT INTO faults VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET"
                " count = count + 1, last_at = excluded.last_at, version = excluded.version",
                (care_faults.signature(fault), fault["type"], fault["place"], fault["route"],
                 json.dumps(fault["trace"]), at, at, _running()),
            )
            db.execute(
                "DELETE FROM faults WHERE id NOT IN (SELECT id FROM faults ORDER BY last_at DESC, rowid DESC LIMIT ?)",
                (MAX_FAULTS,),
            )

    def faults(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self._rows("SELECT * FROM faults ORDER BY last_at DESC, rowid DESC LIMIT ?", min(max(limit, 1), 100))
        out = []
        for row in rows:
            try:
                row["trace"] = json.loads(row["trace"])
            except ValueError:
                row["trace"] = []
            row = care_faults.clean(row)
            row["id"] = care_faults.signature(row)
            for name in ("first_at", "last_at"):
                row[name] = row[name] if re.fullmatch(r"[0-9T:+-]{10,30}", str(row[name])) else ""
            row["version"] = row["version"] if re.fullmatch(r"[0-9a-f.]{1,60}( [0-9a-f]{7,12})?", str(row["version"])) else ""
            row["count"] = row["count"] if isinstance(row["count"], int) else 0
            out.append(row)
        return out

    def faults_since(self, seconds: float) -> int:
        return int(self._rows("SELECT COUNT(*) AS n FROM faults WHERE last_at >= ?", _iso(time.time() - seconds))[0]["n"])

    # -- proposals ---------------------------------------------------------

    def propose(self, text: Any, patch: Any) -> int:
        text, patch = _written(text, "text", MAX_TEXT, needed=True), _written(patch, "patch", MAX_PATCH)
        with self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            waiting = db.execute("SELECT COUNT(*) FROM proposals WHERE state = 'waiting'").fetchone()[0]
            if waiting >= MAX_WAITING:
                raise CareError(f"{MAX_WAITING} proposals already wait for the owner. Ask them to answer those first.", 409)
            made = db.execute("INSERT INTO proposals (at, text, patch) VALUES (?, ?, ?)", (_iso(), text, patch))
            return int(made.lastrowid or 0)

    def proposals(self) -> list[dict[str, Any]]:
        return self._rows("SELECT * FROM proposals ORDER BY state = 'waiting' DESC, id DESC LIMIT 50")

    def decide(self, number: int, answer: Any, by: str) -> dict[str, Any]:
        """The owner's answer is written down. Nothing is changed in the program by it."""
        state = {"yes": "agreed", "no": "refused"}.get(answer) if isinstance(answer, str) else None
        if state is None:
            raise CareError("Answer yes or no.")
        with self._open() as db:
            done = db.execute(
                "UPDATE proposals SET state = ?, decided_at = ?, decided_by = ? WHERE id = ? AND state = 'waiting'",
                (state, _iso(), by, number),
            )
        if not done.rowcount:
            raise CareError("That proposal was already answered, or is not there.", 409)
        return self._rows("SELECT * FROM proposals WHERE id = ?", number)[0]


def _profile(profile: str) -> str:
    if profile not in HOURS:
        raise CareError("There is no such door.", 404)
    return profile


def _written(value: Any, what: str, limit: int, *, needed: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str) or len(value) > limit:
        raise CareError(f"The {what} must be plain text of at most {limit} characters.")
    if any(not (c.isprintable() or c in "\n\t\r") for c in value):
        raise CareError(f"The {what} holds hidden characters, so the owner could not read all of it.")
    if needed and not value.strip():
        raise CareError(f"The {what} is empty.")
    return value


# -- which version ------------------------------------------------------------

_SHA = re.compile(r"[0-9a-f]{40}")
NO_GIT = "This copy cannot look for a newer version by itself. The guide says how to compare the image."


def _git(*args: str, wait: float = 10) -> str | None:
    """One git command with fixed words. Its errors are not passed on: they can hold an address with a key."""
    env = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "SYSTEMROOT", "USERPROFILE", "HTTPS_PROXY", "SSL_CERT_FILE"}}
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        done = subprocess.run(  # noqa: S603, S607
            ["git", "-C", str(ROOT), *args], capture_output=True, text=True, timeout=wait, env=env, check=False
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


@lru_cache(maxsize=1)
def _started_as() -> dict[str, Any]:
    """The version of the code that is running. Read once: an update on disk does not change it."""
    top = _git("rev-parse", "--show-toplevel")
    if top and Path(top).resolve() == ROOT:
        commit, day = _git("rev-parse", "HEAD") or "", _git("show", "-s", "--format=%cs", "HEAD") or ""
        if _SHA.fullmatch(commit):
            changed = _git("status", "--porcelain", "--untracked-files=no")
            return {"commit": commit[:12], "day": day if re.fullmatch(r"[0-9-]{10}", day) else None,
                    "from": "git", "changed_by_hand": None if changed is None else bool(changed)}
    label = os.environ.get("NETIE_REVISION", "").strip().lower()
    if _SHA.fullmatch(label):
        return {"commit": label[:12], "day": None, "from": "image", "changed_by_hand": None}
    return {"commit": None, "day": None, "from": "unknown", "changed_by_hand": None}


def _running() -> str:
    return " ".join(filter(None, [__version__, _started_as()["commit"]]))


def versions(store: CareStore) -> dict[str, Any]:
    now = {"version": __version__, **_started_as()}
    seen = store.kept("available") or {}
    new = bool(seen.get("commit")) and seen["commit"] != now["commit"] if now["commit"] and seen else None
    return {"now": now, "available": {k: seen.get(k) for k in ("commit", "looked_at", "count")}, "newer": new}


def look_for_update(store: CareStore) -> dict[str, Any]:
    """Ask the place this copy came from. It reads; the running program is not changed."""
    if _started_as()["from"] != "git":
        raise CareError(NO_GIT, 409)
    if _git("fetch", "-q", "origin", "main", wait=60) is None:
        raise CareError("The newest version could not be read. Check the internet and the access to the code.", 502)
    commit = _git("rev-parse", "FETCH_HEAD") or ""
    if not _SHA.fullmatch(commit):
        raise CareError("The newest version could not be read.", 502)
    said = _git("log", "--format=%s", "-n", "30", "HEAD..FETCH_HEAD") or ""
    count = _git("rev-list", "--count", "HEAD..FETCH_HEAD") or ""
    new = ["".join(c for c in line if c.isprintable())[:120] for line in said.splitlines()]
    store.keep("available", {"commit": commit[:12], "looked_at": _iso(), "new": new, "count": int(count) if count.isdigit() else None})
    return {**versions(store), "new": new}


# -- settings -----------------------------------------------------------------

_NAME = re.compile(r"(CREW|CORTEX|NETIE|DMS|DECK|CLI_SHIM|OPENVAULT)_[A-Z0-9_]{2,60}|[A-Z0-9]{2,30}_API_KEY|PACK")


@lru_cache(maxsize=1)
def switches() -> dict[str, tuple[str, ...]]:
    """Every setting name that is written in Crew's own code, and the files that read it."""
    out: dict[str, set[str]] = {}
    for path in sorted(Path(__file__).parent.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and _NAME.fullmatch(node.value):
                out.setdefault(node.value, set()).add(path.name)
    return {name: tuple(sorted(files)) for name, files in sorted(out.items())}


def settings() -> dict[str, str]:
    """Names from our code with ``on``, ``off``, ``set`` or ``not set``. Never a value."""
    def said(name: str) -> str:
        value = os.environ.get(name, "").strip().lower()
        if not value:
            return "not set"
        return "on" if value in {"1", "true", "yes", "on"} else "off" if value in {"0", "false", "no", "off"} else "set"

    return {name: said(name) for name in switches()}


# -- health -------------------------------------------------------------------

DATABASES = {
    "crew.db": "chats and helpers",
    "laptop.db": "linked laptops",
    "company.db": "customers and work",
    "activity.db": "the activity list",
    "gather.db": "files brought in",
    "outputs/outputs.db": "slides and workbooks",
    "docs.db": "docs, forms and files",
    "mail.db": "mail",
    "netie.db": "what Netie knows and prepared",
    "trail.db": "campaigns and videos",
    "jobs.db": "jobs",
    "push.db": "phones that get a message",
    "questions.db": "questions to you",
    "calendar.db": "the calendar and bookings",
    "past.db": "past work",
    "outputs/films/films.db": "films",
    "outputs/check.db": "what was checked one by one, and the answers behind it",
    "north.db": "the north star",
    "tables.db": "your tables and automations",
    "stock.db": "the warehouse",
    "apps/apps.db": "pages you made and shipped",
    "computers.db": "the computers of the helpers",
    "flows.db": "work that is drawn, and its runs",
    "machines.db": "what an hour of a machine costs, its hours, and what waits for it",
    "stock-try.db": "a made-up warehouse to try",
    "billing.db": "the files of the billing check, and what was said about its findings",
    "billing-try.db": "a made-up company for the billing check",
    "web.db": "what was looked up online, and the pages behind each claim",
    "skills.db": "skills",
    "signin.db": "who may sign in",
    "find.db": "the index of the one search",
    "meetings.db": "meetings, their transcripts and minutes",
    "day.db": "the three tasks picked for each day",
    "care.db": "this Care page",
}


def _said(state: str, say: str, do: str = "") -> dict[str, str]:
    return {"state": state, "say": say, "do": do}


def _disk(store: CareStore, deep: bool) -> dict[str, str]:
    free = shutil.disk_usage(store.data_dir).free // 10**9
    if not os.access(store.data_dir, os.W_OK):
        return _said("bad", "Netie cannot write to its folder.", "Give the account that runs Netie the right to write there.")
    if free < 1:
        return _said("bad", "The disk is full. New work cannot be saved.", "Make room on the disk now.")
    return _said("warn" if free < 5 else "ok", f"{free} GB of room is left.", "Make room on the disk soon." if free < 5 else "")


def _databases(store: CareStore, deep: bool) -> dict[str, str]:
    bad, there = [], 0
    for name, words in DATABASES.items():
        path = store.data_dir / name
        if not path.is_file():
            continue
        there += 1
        try:
            with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=10)) as db:
                sound = db.execute("PRAGMA integrity_check(1)" if deep else "SELECT COUNT(*) FROM sqlite_master").fetchone()
            if deep and sound[0] != "ok":
                bad.append(words)
        except sqlite3.Error:
            bad.append(words)
    if bad:
        return _said("bad", f"Saved work cannot be read: {', '.join(bad)}.", "Stop Netie and put back the last backup. The guide says how.")
    return _said("ok", f"{there} stores of saved work {'were read from end to end' if deep else 'open'}.")


def _answers(name: str, path: str, title: str, off: str) -> dict[str, str]:
    base = os.environ.get(name, "").strip().rstrip("/")
    if not base:
        return _said("off", f"{title} is not connected.", off)
    parts = urlsplit(base)
    if parts.scheme not in {"http", "https"}:
        return _said("bad", f"The address of {title.lower()} is not right.", f"Correct {name}.")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(base + path, timeout=5):
            pass
    except urllib.error.HTTPError as exc:
        if exc.code >= 500:
            return _said("bad", f"{title} answers with an error.", "Look at its own log, then start it again.")
    except (OSError, ValueError):
        return _said("bad", f"{title} does not answer.", "Ask whoever set Netie up to start it, then look here again.")
    return _said("ok", f"{title} answers.")


def _business(store: CareStore, deep: bool) -> dict[str, str]:
    from CortexOS.crew import business_ask

    said = _answers("CREW_DMS_URL", "/health", "The business data", "Questions about sales and stock have no answer until it is.")
    if said["state"] == "ok" and not business_ask.configured():
        return _said("warn", "The business data answers, but no company is loaded.", "Open Set up and load the company's files.")
    return said


def _slides(store: CareStore, deep: bool) -> dict[str, str]:
    return _answers("CREW_DECK_URL", "/health", "The slide maker", "Slides cannot be made until it is. Everything else works.")


def _engine(store: CareStore, deep: bool) -> dict[str, str]:
    if not os.environ.get("CREW_ENGINE_URL", "").strip():
        return _answers_at_default()
    return _answers("CREW_ENGINE_URL", "/health", "The program engine", "")


def _answers_at_default() -> dict[str, str]:
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open("http://127.0.0.1:8010/health", timeout=3):
            return _said("ok", "The program engine answers.")
    except (OSError, ValueError):
        return _said("warn", "The program engine does not answer.", "Only work on this computer's own programs needs it. Ask whoever set Netie up to start it.")


def _model(store: CareStore, deep: bool) -> dict[str, str]:
    from CortexOS.crew.config import resolve_providers

    if any(p.active for p in resolve_providers()):
        return _said("ok", "An AI model is set up. This page does not call it, because a call costs money.")
    return _said("bad", "No AI model is set up, so helpers cannot answer.", "Add the company's key, or start the model service.")


def _recent(store: CareStore, deep: bool) -> dict[str, str]:
    n = store.faults_since(24 * 3600)
    if not n:
        return _said("ok", "Nothing went wrong inside Netie in the last day.")
    return _said("warn", f"{n} kind{'s' if n > 1 else ''} of fault in the last day.", "Open the faults below, or let Netie support look.")


def _backup(store: CareStore, deep: bool) -> dict[str, str]:
    made = store.kept("last_backup")
    try:
        days = int((time.time() - datetime.fromisoformat(str(made)).timestamp()) // 86400)
    except ValueError:
        return _said("warn", "No backup was made yet.", "Make one today. The guide has the command.")
    said = "today" if days < 1 else "yesterday" if days == 1 else f"{days} days ago"
    return _said("warn" if days > 7 else "ok", f"The last backup was made {said}.", "Make a new one." if days > 7 else "")


def _closed_threads(store: CareStore) -> int:
    """Private threads that belong to a person who signed in. How many, never whose."""
    from CortexOS.crew.netie_brain import ALONE, COMPANY_ROOM

    path = store.data_dir / "crew.db"
    if not path.is_file():
        return 0
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=10)) as db:
            row = db.execute(
                "SELECT COUNT(*) FROM spaces s JOIN bot_profiles p ON p.space_id = s.id WHERE p.room NOT IN ('', ?, ?) AND s.archived = 0"
                " AND EXISTS (SELECT 1 FROM messages m WHERE m.space_id = s.id)", (COMPANY_ROOM, ALONE),
            ).fetchone()  # fmt: skip
    except sqlite3.Error:  # a copy from before there were threads
        return 0
    return int(row[0])


def _signin(store: CareStore, deep: bool) -> dict[str, str]:
    if signin_on():
        return _said("ok", "People sign in with their own name.")
    if waiting := _closed_threads(store):
        many = waiting > 1
        return _said("warn", f"{waiting} private thread{'s' if many else ''} from when people signed in {'are' if many else 'is'} closed, because sign-in is off.",
                     f"Nothing is lost. To open {'them' if many else 'it'} again, set CREW_SIGNIN=1 and start Netie again. Then whoever wrote a thread signs in and finds it in Messages.")
    return _said("off", "Sign-in is off. Whoever can open this address sees everything.",
                 "That is right for one person on one computer. Turn sign-in on before others get the address.")


def _activity(store: CareStore, deep: bool) -> dict[str, str]:
    said = activity.ActivityLog(store.data_dir).verify()
    if not said["checked"]:
        return _said("off", "The activity list was not compared: no second record is connected here.", "")
    if said["ok"]:
        return _said("ok", "The activity list matches its second record.")
    return _said("bad", f"The activity list and the ledger differ in {int(said['problem_count'])} places.",
                 "Keep a copy of the folder as it is, then ask Netie support.")


def _netie_apps(store: CareStore, deep: bool) -> dict[str, str]:
    from CortexOS.crew import suite

    return suite.care_line(store.data_dir)


CHECKS: dict[str, tuple[str, Callable[[CareStore, bool], dict[str, str]]]] = {
    "saved_work": ("Saved work", _databases),
    "disk": ("Room on the disk", _disk),
    "ai_model": ("AI model", _model),
    "business_data": ("Business data", _business),
    "slides": ("Slides", _slides),
    "cortex": ("Cortex", _engine),
    "netie_apps": ("Netie apps", _netie_apps),
    "faults": ("Faults", _recent),
    "backup": ("Backup", _backup),
    "sign_in": ("Sign-in", _signin),
    "activity_list": ("Activity list", _activity),
}


def run_check(store: CareStore, name: str, *, deep: bool = True) -> dict[str, Any]:
    if name not in CHECKS:
        raise CareError(f"There is no such check. Choose one of: {', '.join(CHECKS)}.")
    title, look = CHECKS[name]
    begun = time.monotonic()
    try:
        said = look(store, deep)
    except Exception as exc:  # noqa: BLE001 - a check that breaks is itself an answer
        care_faults.note(exc)
        said = _said("bad", "This check stopped before it was done.", "The newest fault says where.")
    return {"id": name, "title": title, **said, "ms": round((time.monotonic() - begun) * 1000)}


def health(store: CareStore) -> dict[str, Any]:
    """Every check, side by side: most of them wait for another program, and one that is slow holds up nobody else."""
    with ThreadPoolExecutor(max_workers=len(CHECKS), thread_name_prefix="care") as pool:
        checks = [job.result() for job in [pool.submit(copy_context().run, run_check, store, name, deep=False) for name in CHECKS]]
    bad, warn = (sum(c["state"] == s for c in checks) for s in ("bad", "warn"))
    say = (f"{bad} thing{'s do' if bad > 1 else ' does'} not work." if bad
           else f"Netie works. {warn} thing{'s need' if warn > 1 else ' needs'} a look." if warn else "Netie is well.")
    return {"state": "bad" if bad else "warn" if warn else "ok", "say": say, "at": _iso(), "checks": checks}


def signin_on() -> bool:
    """Part F, when it is in this copy and switched on."""
    if importlib.util.find_spec("CortexOS.crew.signin") is None:
        return False
    from CortexOS.crew import signin  # type: ignore[attr-defined,unused-ignore]

    return bool(signin.enabled())


# -- the guide ----------------------------------------------------------------


def topics() -> dict[str, str]:
    """Topic name to title, in reading order. The files are part of the program."""
    out = {}
    for path in sorted(GUIDE_DIR.glob("guide-*.md")):
        out[path.stem.split("-", 2)[2]] = path.read_text(encoding="utf-8").split("\n", 1)[0].lstrip("# ")
    return out


def guide(topic: str) -> str:
    if not topic:
        return "Topics:\n" + "\n".join(f"{k}: {v}" for k, v in topics().items())
    if topic not in topics():
        raise CareError(f"There is no such topic. Choose one of: {', '.join(topics())}.")
    return next(GUIDE_DIR.glob(f"guide-*-{topic}.md")).read_text(encoding="utf-8")


# -- the tools behind the two doors -------------------------------------------


def _tool(name: str, says: str, needed: tuple[str, ...] = (), /, *, reads: bool = True, **props: Any) -> dict[str, Any]:
    return {
        "name": name,
        "description": says,
        "inputSchema": {"type": "object", "properties": props, "required": list(needed), "additionalProperties": False},
        "annotations": {"readOnlyHint": reads, "destructiveHint": False},
    }


_TEXT = {"type": "string"}
SUPPORT_TOOLS = [
    _tool("health", "What works, what does not, and what to do about it. Start here."),
    _tool("recent_faults", "Errors inside the program, newest first: type, place, count, first and last time, and a trace "
          "of files, lines and functions. The words of an error are left out because they can hold customer data.",
          limit={"type": "integer", "minimum": 1, "maximum": 100}),
    _tool("versions", "The version that runs, and the newest one the owner has looked up."),
    _tool("settings", "The names of the settings, each on, off, set or not set. Values are never shown."),
    _tool("guide", "The engineer's guidebook. Leave topic empty for the list.", topic=_TEXT),
    _tool("run_check", "Run one health check again, more deeply. It changes nothing.", ("name",),
          name={"type": "string", "enum": list(CHECKS)}),
    _tool("propose_fix", "File a proposal for the owner to read: what is wrong, what to change, and if you have it a patch. "
          "It is only kept. Nothing applies it; a fix comes in with a new version.", ("text",), reads=False,
          text={"type": "string", "maxLength": MAX_TEXT}, patch={"type": "string", "maxLength": MAX_PATCH}),
]
DATA_TOOLS = [
    _tool("ask_business", "Ask the company's business data one clear question in plain words. Name the period and what to count. "
          "NO ANSWER means there is no figure: say so, never guess.", ("question",), question=_TEXT),
    _tool("find_record", "Find customers, people, deals, tasks or projects by a word in them. At most 20 come back, without their long notes.",
          ("kind",), kind={"type": "string", "enum": list(RECORD_KINDS)}, words=_TEXT),
    _tool("figures", "The company's ready figures. Leave figure empty for the list, or give one id for its rows.", figure=_TEXT),
    _tool("plan_read", "The company's plan: when each task starts and finishes, how far it can slip, what holds the finish, and what is late.",
          project={"type": "string", "description": "A project id such as J-3, or its exact name. Empty for all work."},
          only={"type": "string", "enum": ["all", "critical", "late"]}),
]


def _plan() -> Any:
    """Part P, when it is in this copy and offers ``plan_read``."""
    if importlib.util.find_spec("CortexOS.crew.plan_book") is None:
        return None
    module = importlib.import_module("CortexOS.crew.plan_book")
    return module if callable(getattr(module, "run_tool", None)) else None


def tools(profile: str) -> list[dict[str, Any]]:
    if _profile(profile) == SUPPORT:
        return SUPPORT_TOOLS
    return [t for t in DATA_TOOLS if t["name"] != "plan_read" or _plan() is not None]


def _args(profile: str, name: str, args: Any) -> dict[str, Any]:
    """Only a tool of this door, with only the fields it names. What was sent is not repeated."""
    spec = next((t["inputSchema"] for t in tools(profile) if t["name"] == name), None)
    if spec is None:
        raise CareError("This door has no such tool.")
    args = args if isinstance(args, dict) else {}
    for key, value in args.items():
        if key not in spec["properties"]:
            raise CareError(f"{name} has a field it does not know. It takes: {', '.join(spec['properties']) or 'nothing'}.")
        want = int if spec["properties"][key]["type"] == "integer" else str
        if not isinstance(value, want) or isinstance(value, bool):
            raise CareError(f"{name}: {key} must be {'a whole number' if want is int else 'text'}.")
    missing = [k for k in spec["required"] if not str(args.get(k) or "").strip()]
    if missing:
        raise CareError(f"{name} needs {', '.join(missing)}.")
    return args


def _support(store: CareStore, name: str, args: dict[str, Any]) -> str:
    said: Any
    if name == "health":
        said = health(store)
    elif name == "recent_faults":
        said = {"faults": store.faults(args.get("limit", 20)), "note": "The words of each error were left out on purpose."}
    elif name == "versions":
        said = versions(store)
    elif name == "settings":
        said = settings()
    elif name == "guide":
        return guide(args.get("topic", "").strip())
    elif name == "run_check":
        said = run_check(store, args["name"])
    else:
        number = store.propose(args["text"], args.get("patch"))
        return f"Proposal {number} is filed. The owner sees it on the Care page. Nothing was changed."
    return json.dumps(said, ensure_ascii=True, indent=1)


def _data(name: str, args: dict[str, Any]) -> str:
    from CortexOS.crew import business_ask, company, company_app

    who = WHO[DATA]
    if name == "ask_business":
        return business_ask.run(args["question"])
    if name == "figures":
        return company_app.run_tool(company_app.FIGURES, {"figure": args.get("figure", "")}, who)
    if name == "plan_read":
        return str(_plan().run_tool("plan_read", args, who))  # this name is fixed: plan_propose has no way in
    if args["kind"] not in RECORD_KINDS:
        raise CareError(f"Choose one of: {', '.join(RECORD_KINDS)}.")
    try:
        found = company.default_store().find(args["kind"], q=args.get("words", ""), limit=20, unread=FREE_TEXT)
    except company.CompanyError as exc:
        raise CareError(str(exc)) from None
    rows = [{k: v for k, v in row.items() if k not in FREE_TEXT} for row in found["items"]]
    return company._marked({"kind": args["kind"], "found": found["total"], "records": rows})


class Doors:
    """Every call from outside goes through ``call``: code, limit, activity line, tool, code again."""

    def __init__(self, store: CareStore) -> None:
        self.store = store
        self._lock = threading.Lock()
        self._misses: dict[tuple[str, str], tuple[int, float]] = {}
        self._times: dict[str, list[float]] = {}

    def enter(self, profile: str, code: str, place: str) -> None:
        """Raise unless this code opens this door now. Wrong codes from one place must wait longer and longer."""
        key = (_profile(profile), place)
        with self._lock:
            missed, wait_until = self._misses.get(key, (0, 0.0))
            wait = wait_until - time.monotonic()
        if wait > 0:
            raise CareError("Too many wrong codes. Wait, then try again.", 429, int(wait) + 1)
        said = self.store.fits(profile, code)
        if said == "open":
            with self._lock:
                self._misses.pop(key, None)
            return
        with self._lock:
            missed = self._misses.get(key, (0, 0.0))[0] + 1
            hold = min(2.0 ** (missed - FREE_TRIES), MOST_WAIT_S) if missed >= FREE_TRIES else 0.0
            if len(self._misses) >= 1000 and key not in self._misses:
                self._misses.pop(next(iter(self._misses)))
            self._misses[key] = (missed, time.monotonic() + hold)
        self._write(profile, "tried a code", "refused", {"why": said})
        raise CareError(ENDED if said == "ended" else SHUT, 403)  # not 401: that is the sign-in's word

    def _write(self, profile: str, what: str, result: str, detail: dict[str, Any]) -> None:
        """Nothing is given out that is not in the activity list first."""
        try:
            activity.ActivityLog(self.store.data_dir).record(WHO[profile], f"care.{what}", f"{profile} door", result, detail)
        except activity.ActivityError:
            raise CareError("The activity list cannot be written, so nothing was given out.", 503) from None

    def _not_too_fast(self, profile: str) -> None:
        with self._lock:
            now = time.monotonic()
            held = [t for t in self._times.get(profile, []) if now - t < 60]
            if len(held) >= CALLS_A_MINUTE:
                raise CareError(f"At most {CALLS_A_MINUTE} calls a minute. Wait a little.", 429, 60)
            self._times[profile] = [*held, now]

    def list(self, profile: str, code: str, place: str) -> list[dict[str, Any]]:
        self.enter(profile, code, place)
        return tools(profile)

    def call(self, profile: str, code: str, place: str, name: str, args: Any) -> tuple[bool, str]:
        self.enter(profile, code, place)
        self._not_too_fast(profile)
        known = name if any(t["name"] == name for t in tools(profile)) else "unknown tool"
        self._write(profile, known, "asked", {"what": str(args.get("name") or args.get("kind") or "")
                    if isinstance(args, dict) and (args.get("name") in CHECKS or args.get("kind") in RECORD_KINDS) else ""})
        self.store.used(profile)
        try:
            args = _args(profile, name, args)
            ok, text = True, _support(self.store, name, args) if profile == SUPPORT else _data(name, args)
        except CareError as exc:
            ok, text = False, str(exc)
        if self.store.fits(profile, code) != "open":  # the owner shut it while this was being worked out
            raise CareError(ENDED, 403)
        return ok, text


def main(argv: list[str] | None = None) -> int:
    import argparse

    from CortexOS.crew.config import load_settings

    parser = argparse.ArgumentParser(prog="care", description="Look at this Netie from the computer it runs on.")
    parser.add_argument("what", choices=["health", "faults", "versions", "settings", "check", "guide"])
    parser.add_argument("name", nargs="?", default="", help="the check or the topic")
    parser.add_argument("--data", type=Path, help="Crew's data folder; CREW_DATA_DIR when left out")
    args = parser.parse_args(argv)
    if args.data and not args.data.is_dir():
        print("There is no data folder there.", file=sys.stderr)
        return 2
    store = CareStore(args.data or load_settings().data_dir)
    try:
        if args.what == "health":
            said = health(store)
            print(said["say"])
            for c in said["checks"]:
                print(f"  {c['state']:<5}{c['title']}: {c['say']} {c['do']}".rstrip())
            return 1 if said["state"] == "bad" else 0
        name = {"faults": "recent_faults", "check": "run_check"}.get(args.what, args.what)
        print(_support(store, name, _args(SUPPORT, name, {"run_check": {"name": args.name}, "guide": {"topic": args.name}}.get(name, {}))))
    except CareError as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
