"""A person's own laptop, linked to this Netie by ``laptop_link.py`` which runs there and calls out to us.

The laptop holds its rules itself (see that file). This side holds them too, and keeps little:

- Of the key of a laptop only its SHA-256. The key comes with each call and seals the answer to that call, so a stolen
  copy of ``laptop.db`` can neither be the laptop nor give it work.
- A yes is one press of the person whose laptop it is. It is kept with a hash of all that the card showed, counts for two
  minutes and is used up by the first job that asks for it. There is no standing yes.
- A job is handed over in two steps. The laptop checks it and shows it, then asks "go?", and only one of the two can
  happen: it was told to go, or it was called off.
- What a look showed goes to the helper that asked and is not kept. The list of the day has titles of windows and the
  steps in plain words, for 30 days, and only the person whose laptop it is can read it.

``LaptopTools`` stands in the place of the ``pointer`` tool server: ``desktop_see`` and ``desktop_do`` go to the laptop of the
person a job is for, and to the old server when that person has none.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import logging
import re
import secrets
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from CortexOS.crew import (
    activity,
    bots,
    companies,
    day,
    laptop_link,
    pointer_hands,
    signin,
    vault_client,
)
from CortexOS.crew.laptop_link import PROGRAMS, VALID_S, digest, fingerprint, label
from CortexOS.crew.netie_brain import ALONE, Person

log = logging.getLogger(__name__)

FILE = "laptop.db"
CODE_S = 600
CODE_TRIES = 5
LAPTOPS_MAX = 5
HOLD_S = 25.0  # how long a question of the laptop is held open
TICK_S = 0.05
AWAY_S = 8.0  # no question for this long: the laptop is off
TAKE_S = 75.0  # the laptop shows the steps, and may ask there too
DONE_S = 95.0  # a little over the hands' own limit
ASK_S = 60.0
KEEP_DAYS = 30
LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
TRIAL = {"steps": [{"app": "notepad", "act": "start", "text": "Hello from Netie. This laptop is linked."}]}

#: Is this text clear with Cortex? (yes or no, why not)
Gate = Callable[[str], Awaitable[tuple[bool, str]]]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS laptops (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL, owner_name TEXT NOT NULL, name TEXT NOT NULL, os TEXT NOT NULL, digest TEXT NOT NULL, bye TEXT NOT NULL,
    made REAL NOT NULL, seen REAL NOT NULL, chosen REAL NOT NULL, off INTEGER NOT NULL DEFAULT 0, dropped TEXT NOT NULL DEFAULT '[]', gone REAL, gone_by TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS codes (
    front TEXT PRIMARY KEY, digest TEXT NOT NULL, owner TEXT NOT NULL, owner_name TEXT NOT NULL, made REAL NOT NULL, tries INTEGER NOT NULL DEFAULT 0, laptop TEXT NOT NULL DEFAULT '', key TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS yeses (
    id TEXT PRIMARY KEY, laptop TEXT NOT NULL, who TEXT NOT NULL, who_name TEXT NOT NULL, helper TEXT NOT NULL, hash TEXT NOT NULL, at REAL NOT NULL, used REAL
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, laptop TEXT NOT NULL, owner TEXT NOT NULL, kind TEXT NOT NULL, at REAL NOT NULL, helper TEXT NOT NULL, place TEXT NOT NULL, steps TEXT NOT NULL,
    state TEXT NOT NULL, result TEXT NOT NULL DEFAULT '{}', ended REAL
);
CREATE INDEX IF NOT EXISTS jobs_owner ON jobs (owner, at);
"""


class LaptopError(ValueError):
    """One plain sentence. ``code`` is for HTTP."""

    def __init__(self, text: str, code: int = 422) -> None:
        super().__init__(text)
        self.code = code


@dataclass
class Job:
    id: str
    kind: str
    args: dict[str, Any]
    helper: str
    who: str
    hash: str = ""
    said_at: float = 0.0  # when the yes was given
    gate: str = ""
    state: str = "waiting"  # waiting, sent, taken, done, off (called off), unknown
    sent: float = 0.0
    taken: float = 0.0
    out: dict[str, Any] = field(default_factory=dict)


@dataclass
class Line:
    """What is known of a laptop this moment. Nothing of it is on the disk."""

    last: float = 0.0
    polls: int = 0
    turn: object = None  # the newest question; an older one ends
    run: str = ""
    run_at: float = 0.0
    before: str = ""
    report: dict[str, Any] = field(default_factory=dict)
    job: Job | None = None
    ask: str = ""
    ask_at: float = 0.0
    refused: str = ""
    stop: str = ""
    told: str = ""
    told_at: float = 0.0
    closed: bool = False
    over: deque[str] = field(default_factory=lambda: deque(maxlen=20))  # jobs it told the end of


def _one_line(text: Any, most: int) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in str(text or "")).split())[:most]


def asker() -> Person | None:
    """The person a job is for. None when sign-in is on and nobody is behind it, such as a job from before a restart."""
    here = signin.current()
    if here is not None:
        return Person(here.id, here.name, here.role)
    return None if signin.enabled() else Person(ALONE, ALONE)


def gate_text(args: Mapping[str, Any]) -> str:
    """What Cortex is asked about: the controls and the verbs. Of what would be typed only the length, as Pointer does it."""

    def one(s: Mapping[str, Any]) -> str:
        what = f'{s["role"]} "{s["name"]}"' if s.get("ref") else s.get("app") or f"window {s.get('window')}"
        text = s.get("text")
        more = f" ({len(text or '')} characters)" if s["act"] in {"type", "add"} or s.get("app") else f" {text}" if text else ""
        return f"{s['act']} {what}{more}"

    where = args.get("in")
    at = f' in "{where["title"]}" ({where["proc"]})' if where else ""
    return f"computer.act hands{at}: {'; '.join(one(s) for s in args['steps'])}"[:2000]


def cortex_gate(url: str, headers: Mapping[str, str] | None = None) -> Gate:
    """Cortex's own ``/dms/secure``. Anything but a clear yes is a no."""

    async def ask(text: str) -> tuple[bool, str]:
        import httpx

        try:
            async with httpx.AsyncClient(timeout=10, headers=dict(headers or {})) as client:
                answer = await client.post(f"{url.rstrip('/')}/dms/secure", json={"text": text})
            got = answer.json() if answer.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            got = {}
        if not isinstance(got, dict) or got.get("ok") is not True or not isinstance(got.get("blocked"), bool):
            return False, "The safety check did not answer, and without it nothing is pressed on the laptop."
        return (False, "The safety check did not allow these steps.") if got["blocked"] else (True, "")

    return ask


async def _no_gate(_text: str) -> tuple[bool, str]:
    return False, "The safety check is not connected, and without it nothing is pressed on the laptop."


class Laptops:
    def __init__(self, data_dir: Path, gate: Gate | None = None) -> None:
        self.root = Path(data_dir)  # Crew root; the open company's folder is looked up on each use
        self.gate: Gate = gate or _no_gate
        self._lines: dict[str, Line] = {}
        self._lock = threading.RLock()
        self._swept = ""
        with self._db(write=True) as db:
            # A job from before this start has nobody waiting for it any more.
            db.execute("UPDATE jobs SET state = 'off', ended = ? WHERE state IN ('waiting', 'sent')", (time.time(),))
            db.execute("UPDATE jobs SET state = 'unknown', ended = ? WHERE state = 'taken'", (time.time(),))

    @property
    def dir(self) -> Path:
        """The open company's laptop folder. Looked up on each call, never captured at start."""
        return companies.folder(self.root, companies.current())

    @property
    def path(self) -> Path:
        return self.dir / FILE

    @contextmanager
    def _db(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        self.dir.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(str(self.path), timeout=20, isolation_level=None)
        try:
            db.row_factory = sqlite3.Row
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'jobs'").fetchone():
                db.executescript(_SCHEMA)
                with contextlib.suppress(OSError):
                    self.path.chmod(0o600)
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")
        finally:
            db.close()

    def _line(self, laptop: str) -> Line:
        with self._lock:
            return self._lines.setdefault(laptop, Line())

    # -- pairing

    def code(self, who: Person) -> dict[str, Any]:
        """A short code, shown once. An older one of this person ends."""
        if who.role == "viewer":
            raise LaptopError("You can read here. Ask the owner if you should be able to change things.", 403)
        now = time.time()
        with self._db(write=True) as db:
            if db.execute("SELECT COUNT(*) FROM laptops WHERE owner = ? AND gone IS NULL", (who.id,)).fetchone()[0] >= LAPTOPS_MAX:
                raise LaptopError(f"You have {LAPTOPS_MAX} laptops linked. Un-pair one first.", 409)
            db.execute("DELETE FROM codes WHERE owner = ? OR made < ?", (who.id, now - CODE_S))
            while True:
                text = "".join(secrets.choice(LETTERS) for _ in range(9))
                if not db.execute("SELECT 1 FROM codes WHERE front = ?", (text[:3],)).fetchone():
                    break
            db.execute("INSERT INTO codes (front, digest, owner, owner_name, made) VALUES (?, ?, ?, ?, ?)", (text[:3], digest(text), who.id, who.name, now))
        return {"code": f"{text[:3]}-{text[3:6]}-{text[6:]}", "seconds": CODE_S}

    def pair(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """The laptop trades the code for a place on the list. It brings its own key, and we keep the hash of that.

        The first three letters say which code is meant and the other six are the secret, so a wrong try is counted on
        the code it was aimed at. The same laptop may say the same thing twice: its first answer can get lost.
        """
        text, key, bye = laptop_link.tidy_code(body.get("code") or ""), str(body.get("key") or ""), str(body.get("bye") or "")
        no = LaptopError("This code is wrong, used or older than 10 minutes. Make a new one on the page.", 403)
        if not re.fullmatch(r"[A-Za-z0-9_-]{40,60}", key) or not re.fullmatch(r"[0-9a-f]{64}", bye):
            raise LaptopError("The program on this laptop is not one we know. Download it again.", 422)
        now, name = time.time(), _one_line(body.get("name"), 60) or "Laptop"
        with self._db(write=True) as db:
            row = db.execute("SELECT * FROM codes WHERE front = ?", (text[:3],)).fetchone()
            good = row is not None and hmac.compare_digest(row["digest"], digest(text)) and row["tries"] < CODE_TRIES and now - row["made"] <= CODE_S
            good = good and (not signin.enabled() or self._still({"gone": None, "owner": row["owner"]}))  # not for who has left since
            if row is not None and not good:
                db.execute("UPDATE codes SET tries = tries + 1 WHERE front = ?", (text[:3],))
            if good and row["laptop"]:
                good = hmac.compare_digest(row["key"], digest(key))
            elif good:
                laptop = secrets.token_hex(8)
                db.execute(
                    "INSERT INTO laptops (id, owner, owner_name, name, os, digest, bye, made, seen, chosen) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (laptop, row["owner"], row["owner_name"], name, _one_line(body.get("os"), 60), digest(key), digest(bye), now, now, now),
                )
                db.execute("UPDATE codes SET laptop = ?, key = ? WHERE front = ?", (laptop, digest(key), text[:3]))
                row = db.execute("SELECT * FROM codes WHERE front = ?", (text[:3],)).fetchone()
        if not good:  # raised outside, so that the wrong try stays counted
            raise no
        self._line(row["laptop"]).last = time.monotonic()
        self._note(row["owner_name"], "linked a laptop", name)
        return {"laptop": row["laptop"], "for": "" if row["owner"] == ALONE else row["owner_name"]}

    def knock(self, laptop: str, key: str, *, bye: bool = False) -> sqlite3.Row:
        """Whose laptop this is, by its key. One that was un-paired is still told so."""
        with self._db() as db:
            row = db.execute("SELECT * FROM laptops WHERE id = ?", (laptop[:40],)).fetchone()
        if row is None or not hmac.compare_digest(row["bye" if bye else "digest"], digest(key)):
            raise LaptopError("Netie does not know this laptop.", 401)
        return row  # type: ignore[no-any-return]

    def _still(self, row: Mapping[str, Any]) -> bool:
        """Whether the person may still work here. Who left, or may only read now, takes the laptop along."""
        if row["gone"]:
            return False
        if not signin.enabled():
            return bool(row["owner"] == ALONE)
        return any(p["id"] == row["owner"] and signin.may(p["role"], "POST", "/crew/bots") for p in signin.SigninStore(self.root).people())

    def unpair(self, laptop: str, by: str) -> None:
        with self._db(write=True) as db:
            row = db.execute("SELECT * FROM laptops WHERE id = ?", (laptop,)).fetchone()
            if row is None or row["gone"]:
                return
            db.execute("UPDATE laptops SET gone = ?, gone_by = ? WHERE id = ?", (time.time(), by, laptop))
        line = self._line(laptop)
        line.closed = True
        job = line.job
        if job is not None:
            self._end(job, "unknown" if job.state == "taken" else "off", {"reason": "the laptop was un-paired"})
        self._note(row["owner_name"], "un-paired a laptop", row["name"])

    # -- what the laptop asks

    @staticmethod
    def report(body: Mapping[str, Any]) -> dict[str, Any]:
        """What a laptop says of itself, in the shape we expect and no bigger."""
        names = body.get("programs")
        said = body.get("answers")
        hands = body.get("hands")
        out: dict[str, Any] = {k: body.get(k) is True for k in ("paused", "ask_here", "locked", "faced", "asking", "off", "quick", "first")}
        out |= {"run": str(body.get("run") or "")[:40], "busy": str(body.get("busy") or "")[:40], "hands": hands if hands in ("pointer", "host") else ""}
        out["v"] = body["v"] if isinstance(body.get("v"), int) else 0
        out["programs"] = [_one_line(p, 40) for p in names[:60]] if isinstance(names, list) else []
        out["answers"] = {str(k)[:40]: v is True for k, v in list(said.items())[:20]} if isinstance(said, dict) else {}
        return out

    def _heard(self, row: Mapping[str, Any], report: dict[str, Any]) -> Line:
        line, now = self._line(row["id"]), time.monotonic()
        run = report["run"]
        if run and run != line.run:
            if run == line.before and now - line.run_at > 5:
                self.unpair(row["id"], "two")
                self._note(row["owner_name"], "un-paired a laptop, its key was in use in two places", row["name"], "stopped")
                return line
            job = line.job
            if job is not None and job.state == "taken":
                self._end(job, "unknown", {"reason": "the program on the laptop was started again in the middle; look again before doing anything"})
            line.before, line.run, line.run_at = line.run, run, now
        if report["busy"] in line.over:  # this question left the laptop before the answer did, and came after it
            report["busy"] = ""
        line.last, line.report = now, report
        if line.ask:
            if line.ask in report["programs"]:
                line.ask = ""
            elif line.ask in report["answers"]:
                line.ask, line.refused = "", line.ask
        gone = set(json.loads(row["dropped"])) - set(report["programs"])
        if gone or time.time() - row["seen"] > 60:
            with self._db(write=True) as db:
                kept = [p for p in json.loads(row["dropped"]) if p not in gone]
                db.execute("UPDATE laptops SET seen = ?, dropped = ? WHERE id = ?", (time.time(), json.dumps(kept), row["id"]))
        return line

    async def poll(self, laptop: str, key: str, body: Mapping[str, Any], gone: Callable[[], Awaitable[bool]] | None = None) -> dict[str, Any]:
        """Is there anything to do? Held open until there is, or 25 seconds."""
        row = self.knock(laptop, key)
        if not self._still(row):
            self.unpair(laptop, "person")
            return {"gone": True}
        report = self.report(body)
        if report["quick"]:
            return {}
        line = self._heard(row, report)
        if report["first"] and not line.closed:
            return {"off": bool(row["off"])}
        me = line.turn = object()
        line.polls += 1
        began = looked = time.monotonic()
        try:
            while True:
                now = time.monotonic()
                if now - looked > 1:
                    looked = now
                    if gone is not None and await gone():
                        return {}
                    if not self._still(self.knock(laptop, key)):
                        self.unpair(laptop, "person")
                if line.closed:
                    return {"gone": True}
                if line.turn is not me:
                    return {}
                news = self._news(laptop, line)
                if news or now - began > HOLD_S:
                    return news
                await asyncio.sleep(TICK_S)
        finally:
            line.polls -= 1
            line.last = time.monotonic()

    def tell(self, laptop: str, key: str, body: Mapping[str, Any]) -> dict[str, Any]:
        row = self.knock(laptop, key)
        if self._still(row):
            self._heard(row, self.report(body))
        return {}

    def _news(self, laptop: str, line: Line) -> dict[str, Any]:
        report = line.report  # the newest, which may have come while this question was open
        with self._db() as db:
            row = db.execute("SELECT off, dropped FROM laptops WHERE id = ?", (laptop,)).fetchone()
        out: dict[str, Any] = {}
        if bool(row["off"]) != report["off"]:
            out["off"] = bool(row["off"])
        drop = [p for p in json.loads(row["dropped"]) if p in report["programs"]]
        if drop:
            out["drop"] = drop
        if line.ask and time.monotonic() - line.ask_at < ASK_S and not report["busy"]:
            out["ask"] = line.ask
        if line.stop and line.stop == report["busy"]:
            out["stop"] = True
        job, now = line.job, time.monotonic()
        if job is not None and not report["busy"] and (job.state == "waiting" or (job.state == "sent" and now - job.sent > 1)):
            job.state, job.sent = "sent", now
            out["job"] = {"id": job.id, "kind": job.kind, "args": job.args, "who": job.who, "helper": job.helper, "hash": job.hash, "gate": job.gate, "age": max(0.0, time.time() - job.said_at) if job.kind == "do" else 0}
            return {"off": bool(row["off"]), **out}
        said = json.dumps(out, sort_keys=True)
        if out and said == line.told and now - line.told_at < 1.5:
            return {}  # it was told this a moment ago and is still at it
        line.told, line.told_at = said, now
        return {"off": bool(row["off"]), **out} if out else {}

    def take(self, laptop: str, key: str, body: Mapping[str, Any]) -> dict[str, Any]:
        """Go? Only while somebody still waits for it, once, and with the yes still young."""
        row, line = self.knock(laptop, key), self._line(laptop)

        def no(why: str) -> dict[str, Any]:
            return {"go": False, "why": why}

        with self._lock:
            job = line.job
            if not self._still(row) or line.closed:
                return no("this laptop is not paired any more")
            if job is None or job.id != body.get("job") or job.kind != "do" or job.state != "sent":
                return no("it was called off")
            if not hmac.compare_digest(job.hash, str(body.get("hash") or "")):
                return no("these are not the steps that were approved")
            if row["off"]:
                return no("this laptop is switched off on the page")
            if row["dropped"] != "[]":
                return no("a program was taken away on the page just now")
            if time.time() - job.said_at > VALID_S:
                return no("the yes is older than two minutes")
            job.state, job.taken = "taken", time.monotonic()
        with self._db(write=True) as db:
            db.execute("UPDATE jobs SET state = 'taken' WHERE id = ?", (job.id,))
        return {"go": True}

    def done(self, laptop: str, key: str, body: Mapping[str, Any]) -> dict[str, Any]:
        """How it went. It may come long after: then it only puts the list of the day right."""
        self.knock(laptop, key)
        out, line = self._out(body.get("out")), self._line(laptop)
        with self._lock:
            job = line.job
            line.over.append(str(body.get("job"))[:40])
            if line.report.get("busy") == body.get("job"):
                line.report["busy"] = ""
            if job is not None and job.id == body.get("job") and job.state in {"sent", "taken"}:
                self._end(job, "done", out)
                return {}
        with self._db(write=True) as db:
            db.execute("UPDATE jobs SET state = 'done', result = ?, ended = ? WHERE id = ? AND laptop = ? AND state = 'unknown'", (self._kept(out), time.time(), str(body.get("job"))[:40], laptop))
        return {}

    def bye(self, laptop: str, word: str) -> None:
        self.knock(laptop, word, bye=True)
        self.unpair(laptop, "laptop")

    @staticmethod
    def _out(raw: Any) -> dict[str, Any]:
        """What the laptop sends back, in the one shape ``pointer_hands.tell`` reads."""
        got = raw if isinstance(raw, dict) else {}
        hands = got.get("hands") if isinstance(got.get("hands"), dict) else {}
        steps = hands.get("steps") if isinstance(hands.get("steps"), list) else []
        out: dict[str, Any] = {"ok": got.get("ok") is True, "ran": got.get("ran") is True, "reason": _one_line(got.get("reason"), 600)}
        out["hands"] = {"text": str(hands.get("text") or "")[:60_000], "steps": [{"ok": s.get("ok") is True, "note": _one_line(s.get("note"), 300)} for s in steps[:12] if isinstance(s, dict)]}
        for name in ("done", "of"):
            value = hands.get(name)
            if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 12:
                out["hands"][name] = value
        return out

    @staticmethod
    def _kept(out: Mapping[str, Any]) -> str:
        """What of it stays: how far it came and why it stopped. Never what the window showed."""
        hands = out.get("hands") or {}
        return json.dumps({"ok": out.get("ok") is True, "reason": out.get("reason") or "", "done": hands.get("done"), "steps": [{"ok": s["ok"], "note": s["note"]} for s in hands.get("steps") or []]})

    # -- a yes

    def said_yes(self, ident: str, args: Mapping[str, Any], presser: Person, helper: str = "", writers: set[str] | None = None, laptop: str = "") -> bool:
        """Write down whose yes it was, and to what exactly. Called for the press on the card, before the job goes on.

        False when the presser has no laptop here: then it is a job for the computer Netie runs on, as before.
        """
        for whose in (writers or set()) - {presser.id, ""}:
            row = self._mine(whose)
            if row is not None:
                raise LaptopError(f"These steps are for the laptop of {row['owner_name']}. Only {row['owner_name']} can say yes to them.", 403)
        row = self._own(laptop, presser) if laptop else self._mine(presser.id)
        if row is None:
            return False
        now = time.time()
        with self._db(write=True) as db:
            db.execute("DELETE FROM yeses WHERE at < ?", (now - 86400,))
            db.execute("INSERT OR IGNORE INTO yeses (id, laptop, who, who_name, helper, hash, at) VALUES (?, ?, ?, ?, ?, ?, ?)", (ident, row["id"], presser.id, presser.name, _one_line(helper, 60), fingerprint(dict(args)), now))
        return True

    def _use_yes(self, laptop: str, who: str, wanted: str) -> sqlite3.Row:
        now = time.time()
        with self._db(write=True) as db:
            row = db.execute("SELECT * FROM yeses WHERE laptop = ? AND who = ? AND hash = ? AND used IS NULL AND at BETWEEN ? AND ? ORDER BY at LIMIT 1", (laptop, who, wanted, now - VALID_S, now + 1)).fetchone()
            if row is None:
                raise LaptopError("There is no yes for exactly these steps on this laptop. A yes counts once, for two minutes, and only from the person whose laptop it is.", 403)
            db.execute("UPDATE yeses SET used = ? WHERE id = ?", (now, row["id"]))
        return row  # type: ignore[no-any-return]

    def take_back(self, whose: Callable[[str], bool]) -> None:
        """A yes that nobody has used yet counts no more. ``whose`` says for the id of the card whether it is meant."""
        with self._db() as db:
            open_ = [r["id"] for r in db.execute("SELECT id FROM yeses WHERE used IS NULL AND at > ?", (time.time() - VALID_S - 1,))]
        if gone := [(i,) for i in open_ if whose(i)]:
            with self._db(write=True) as db:
                db.executemany("DELETE FROM yeses WHERE id = ? AND used IS NULL", gone)

    # -- jobs

    def _mine(self, owner: str) -> sqlite3.Row | None:
        """The laptop that helpers of this person use: the one chosen last."""
        with self._db() as db:
            row = db.execute("SELECT * FROM laptops WHERE owner = ? AND gone IS NULL ORDER BY chosen DESC LIMIT 1", (owner,)).fetchone()
        return row if row is not None and self._still(row) else None

    def online(self, laptop: str) -> bool:
        line = self._line(laptop)
        return line.polls > 0 or (line.last > 0 and time.monotonic() - line.last < AWAY_S)

    def why_not(self, row: Mapping[str, Any]) -> str:
        """Why helpers cannot use this laptop now, in words for the person and the helper. Nothing when they can."""
        name, line = row["name"], self._line(row["id"])
        if row["off"]:
            return f"The laptop {name} is switched off for helpers on the page My laptop. Only the person can switch it on again."
        if not self.online(row["id"]):
            return f"The laptop {name} is off, asleep or without a network, or the Netie program on it was closed. Netie last heard from it {self._when(row['seen'], line)}. Once it is open again it links by itself."
        r = line.report
        if not r:
            return f"The laptop {name} is linking. That takes a few seconds."
        if r.get("paused"):
            return f"The person at the laptop {name} pressed Pause. Only somebody at the laptop can let it go on."
        if r.get("locked"):
            return f"The screen of the laptop {name} is locked. Nothing is seen or done there until somebody unlocks it."
        if not r.get("hands"):
            return f"There is nothing on the laptop {name} that can look at a window. Netie Pointer has to run on it, and that works on Windows only."
        if not r.get("faced"):
            return f"The laptop {name} cannot show its small note, and without it nothing is done there."
        if not r.get("programs"):
            return f"No program is ticked on the laptop {name} yet, so there is nothing a helper may see."
        return ""

    @staticmethod
    def _when(seen: float, line: Line) -> str:
        at = time.time() - (time.monotonic() - line.last) if line.last else seen
        ago = max(0, int((time.time() - at) / 60))
        if ago < 1:
            return "less than a minute ago"
        if ago < 60:
            return f"{ago} minute{'s' if ago > 1 else ''} ago"
        there = datetime.fromtimestamp(at, bots.zone(bots.DEFAULT_TZ))
        return f"at {there:%H:%M}" + ("" if there.date() == day.today() else f" on {there.date().isoformat()}")

    def _ready(self, owner: str, laptop: str = "") -> sqlite3.Row:
        row = self._own(laptop, Person(owner, owner)) if laptop else self._mine(owner)
        if row is None:
            raise LaptopError("No laptop is linked. The person can link one on the page My laptop.", 409)
        why = self.why_not(row)
        if why:
            raise LaptopError(why, 409)
        return row

    async def see(self, owner: str, args: Mapping[str, Any], helper: str = "", *, laptop: str = "") -> str:
        """One look, as text. Raises when there is none to give."""
        _method, params = pointer_hands.to_pointer(pointer_hands.SEE, dict(args))
        row = self._ready(owner, laptop)
        job = Job(secrets.token_hex(8), "see", params["hands"], helper, row["owner_name"])
        out = await self._run(row, job, str(params["hands"].get("window") or ""), [])
        text, bad = pointer_hands.tell(pointer_hands.SEE, out)
        if bad:
            raise LaptopError(text, 409)
        return text

    async def do(self, owner: str, args: Mapping[str, Any], *, laptop: str = "") -> tuple[str, bool]:
        """The steps of one card. The text for the helper, and whether it went wrong."""
        pointer_hands.to_pointer(pointer_hands.DO, dict(args))  # the words are of these steps, or it stops here
        row = self._ready(owner, laptop)
        yes = self._use_yes(row["id"], owner, fingerprint(dict(args)))
        gate = ""
        if self._line(row["id"]).report.get("hands") == "host":  # Pointer asks its own gate; without Pointer we ask
            clear, why = await self.gate(gate_text(args))
            if not clear:
                raise LaptopError(why, 403)
            gate = "cortex"
        job = Job(secrets.token_hex(8), "do", dict(args), yes["helper"] or "A helper", yes["who_name"], hash=yes["hash"], said_at=yes["at"], gate=gate)
        out = await self._run(row, job, str(args.get("where") or ""), list(args["plain"]))
        self._note(yes["who_name"], "did steps on a laptop", row["name"], "ok" if out.get("ok") else "stopped", {"steps": len(args["plain"]), "done": (out.get("hands") or {}).get("done") or 0})
        return pointer_hands.tell(pointer_hands.DO, out)

    async def _run(self, row: Mapping[str, Any], job: Job, place: str, steps: list[str]) -> dict[str, Any]:
        """Hand one job to the laptop and wait. One at a time: two helpers do not share a keyboard."""
        line, began = self._line(row["id"]), time.monotonic()
        while True:
            with self._lock:
                if line.job is None:
                    line.job, line.stop = job, ""
                    break
            if time.monotonic() - began > 20:
                raise LaptopError(f"The laptop {row['name']} is busy with another job. Try again when it is done.", 409)
            await asyncio.sleep(TICK_S)
        try:
            self._sweep()
            with self._db(write=True) as db:
                db.execute("INSERT INTO jobs (id, laptop, owner, kind, at, helper, place, steps, state) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'waiting')", (job.id, row["id"], row["owner"], job.kind, time.time(), job.helper, _one_line(place, 200), json.dumps(steps)))
            began = time.monotonic()
            while job.state not in {"done", "off", "unknown"}:
                now, name = time.monotonic(), row["name"]
                with self._lock:
                    if job.state in {"waiting", "sent"}:
                        if not self.online(row["id"]):
                            self._end(job, "off", {"reason": f"the laptop {name} went away before the first step, so nothing was done"})
                        elif now - began > TAKE_S:
                            self._end(job, "off", {"reason": f"the laptop {name} did not begin in time, so nothing was done"})
                    elif job.state == "taken" and now - job.taken > DONE_S:
                        self._end(job, "unknown", {"reason": f"the laptop {name} did not say how it went. Some steps may have happened, so look again before doing anything"})
                await asyncio.sleep(TICK_S)
            return job.out
        except asyncio.CancelledError:
            # The helper was stopped. What did not begin does not begin, and what runs is stopped.
            with self._lock:
                if job.state in {"waiting", "sent"}:
                    self._end(job, "off", {"reason": "the helper was stopped"})
                elif job.state == "taken":
                    line.stop = job.id
                    self._end(job, "unknown", {"reason": "the helper was stopped in the middle"})
            raise
        finally:
            with self._lock:
                if line.job is job:
                    line.job = None

    def _end(self, job: Job, state: str, out: dict[str, Any]) -> None:
        job.out, job.state = {"ok": False, "ran": False, "hands": {}, **out}, state
        with contextlib.suppress(sqlite3.Error), self._db(write=True) as db:
            place = title_of(job.out["hands"].get("text") or "") if job.kind == "see" else ""
            db.execute("UPDATE jobs SET state = ?, result = ?, ended = ?, place = CASE WHEN ? != '' THEN ? ELSE place END WHERE id = ?", (state, self._kept(job.out), time.time(), place, place, job.id))

    def _sweep(self) -> None:
        today = day.today().isoformat()
        if self._swept == today:
            return
        self._swept = today
        with self._db(write=True) as db:
            db.execute("DELETE FROM jobs WHERE at < ?", (time.time() - KEEP_DAYS * 86400,))
            db.execute("DELETE FROM laptops WHERE gone < ?", (time.time() - 90 * 86400,))

    # -- what the person presses on the page

    def _own(self, laptop: str, who: Person) -> sqlite3.Row:
        """Only your own. Somebody else's is not here, whoever asks."""
        with self._db() as db:
            row = db.execute("SELECT * FROM laptops WHERE id = ? AND owner = ? AND gone IS NULL", (laptop[:40], who.id)).fetchone()
        if row is None:
            raise LaptopError("That laptop is not here any more.", 404)
        return row  # type: ignore[no-any-return]

    def switch(self, laptop: str, who: Person, on: bool) -> None:
        row = self._own(laptop, who)
        with self._db(write=True) as db:
            db.execute("UPDATE laptops SET off = ? WHERE id = ?", (0 if on else 1, laptop))
        if not on:
            self.stop(laptop, who)
        self._note(who.name, "switched a laptop on" if on else "switched a laptop off", row["name"])

    def stop(self, laptop: str, who: Person) -> bool:
        self._own(laptop, who)
        line = self._line(laptop)
        with self._lock:
            job = line.job
            if job is None:
                return False
            if job.state in {"waiting", "sent"}:
                self._end(job, "off", {"reason": "the person pressed Stop before the first step, so nothing was done"})
            line.stop = job.id  # also when it was called off: the laptop may just be showing it
            return True

    def choose(self, laptop: str, who: Person) -> None:
        self._own(laptop, who)
        with self._db(write=True) as db:
            db.execute("UPDATE laptops SET chosen = ? WHERE id = ?", (time.time(), laptop))

    def rename(self, laptop: str, who: Person, name: Any) -> None:
        self._own(laptop, who)
        text = _one_line(name, 40)
        if not text:
            raise LaptopError("Please give the laptop a name.")
        with self._db(write=True) as db:
            db.execute("UPDATE laptops SET name = ? WHERE id = ?", (text, laptop))

    def forget(self, laptop: str, who: Person) -> None:
        self._own(laptop, who)
        self.unpair(laptop, "page")

    def allow(self, laptop: str, who: Person, name: Any) -> str:
        """Ask for one more program. The laptop asks the person in front of it; this side cannot tick anything."""
        self._own(laptop, who)
        word = self._word(name)
        line = self._line(laptop)
        if not self.online(laptop):
            raise LaptopError("The laptop has to be on for this. The yes is given there.", 409)
        line.ask, line.ask_at, line.refused = word, time.monotonic(), ""
        return word

    def drop(self, laptop: str, who: Person, name: Any) -> str:
        """Take a tick away. It counts here at once, and there as soon as the laptop hears it."""
        self._own(laptop, who)
        word = self._word(name)
        with self._db(write=True) as db:
            row = db.execute("SELECT dropped FROM laptops WHERE id = ?", (laptop,)).fetchone()
            db.execute("UPDATE laptops SET dropped = ? WHERE id = ?", (json.dumps(sorted({*json.loads(row["dropped"]), word})[:60]), laptop))
        return word

    @staticmethod
    def _word(name: Any) -> str:
        try:
            return laptop_link.program(str(name or "")[:60])
        except laptop_link.Refused as exc:
            text = str(exc)
            raise LaptopError(text[0].upper() + text[1:] + ".") from exc

    def trial(self) -> dict[str, Any]:
        """The one small job a person can try without a helper: Notepad with one line in it."""
        return pointer_hands.LookBook().card(json.loads(json.dumps(TRIAL)))

    def state(self, who: Person) -> dict[str, Any]:
        """Everything the page shows."""
        with self._db() as db:
            rows = db.execute("SELECT * FROM laptops WHERE owner = ? AND gone IS NULL ORDER BY chosen DESC", (who.id,)).fetchall()
            start = datetime.combine(day.today(), datetime.min.time(), bots.zone(bots.DEFAULT_TZ)).timestamp()
            done = db.execute("SELECT * FROM jobs WHERE owner = ? AND at >= ? ORDER BY at DESC LIMIT 200", (who.id, start)).fetchall()
            many = db.execute("SELECT kind, COUNT(*) FROM jobs WHERE owner = ? AND at >= ? GROUP BY kind", (who.id, start)).fetchall()
            code = db.execute("SELECT made, laptop, tries FROM codes WHERE owner = ?", (who.id,)).fetchone()
        rows = [r for r in rows if self._still(r)]
        left = int(CODE_S - (time.time() - code["made"])) if code and not code["laptop"] and code["tries"] < CODE_TRIES else 0
        return {"laptops": [self._shown(r, n == 0) for n, r in enumerate(rows)], "today": [self._told(r) for r in done], "counts": dict(tuple(r) for r in many), "code_left": max(0, left)}

    def _shown(self, row: sqlite3.Row, chosen: bool) -> dict[str, Any]:
        line, on = self._line(row["id"]), self.online(row["id"])
        r = line.report if line.report else {}
        dropped = set(json.loads(row["dropped"]))
        ticked = [p for p in r.get("programs") or [] if p not in dropped]
        asked = line.ask if line.ask and time.monotonic() - line.ask_at < ASK_S else ""
        names = [*PROGRAMS, *(p for p in [*ticked, asked, line.refused] if p and p not in PROGRAMS)]
        job = line.job
        now = None
        if job is not None:
            waits = "It waits for a yes on the laptop." if r.get("asking") and job.state != "taken" else "It is about to begin." if job.state != "taken" else ""
            now = {"kind": job.kind, "helper": job.helper, "where": str(job.args.get("where") or ""), "steps": list(job.args.get("plain") or []), "waits": waits, "stopping": line.stop == job.id}
        return {
            "id": row["id"], "name": row["name"], "os": row["os"], "chosen": chosen, "on": on, "off": bool(row["off"]), "why": self.why_not(row), "seen": self._when(row["seen"], line),
            "paused": bool(r.get("paused")), "locked": bool(r.get("locked")), "ask_here": bool(r.get("ask_here")), "hands": r.get("hands") or "", "old": bool(r) and r.get("v", 0) < laptop_link.VERSION, "known": bool(r),
            "programs": [{"id": p, "name": label(p), "on": p in ticked, "asked": p == asked, "refused": p == line.refused} for p in names], "job": now,
        }  # fmt: skip

    @staticmethod
    def _told(r: sqlite3.Row) -> dict[str, Any]:
        result = json.loads(r["result"])
        went = result.get("steps") or []
        steps = [{"text": s, **(went[n] if n < len(went) else {})} for n, s in enumerate(json.loads(r["steps"]))]
        return {"id": r["id"], "kind": r["kind"], "at": datetime.fromtimestamp(r["at"], timezone.utc).isoformat(timespec="seconds"), "helper": r["helper"], "where": r["place"], "state": r["state"], "ok": result.get("ok") is True, "reason": result.get("reason") or "", "steps": steps}

    def status(self, who: Person | None) -> dict[str, Any] | None:
        """For the line "computer control" beside a helper. None when this person has no laptop here."""
        row = self._mine(who.id) if who else None
        if row is None:
            return None
        why = self.why_not(row)
        return {"available": not why, "detail": why or f"The laptop {row['name']} is on. It asks you before it presses or types."}

    def _note(self, who: str, action: str, subject: str, result: str = "ok", detail: dict[str, Any] | None = None) -> None:
        try:
            activity.record(who, action, subject, result, detail)
        except activity.ActivityError as exc:
            log.warning("the activity list was not written: %s", type(exc).__name__)


def title_of(text: str) -> str:
    """The title in the first line of a look, and nothing else of it."""
    head = pointer_hands._HEAD.match(text.split("\n", 1)[0])
    return _one_line(json.loads(head[3], strict=False), 160) if head else ""


# -- in the place of the old tool server --------------------------------------


class LaptopTools:
    """What the runtime calls ``mcp.clients["pointer"]``. A person with a laptop reaches it, everybody else what was there before."""

    OFFERED = frozenset({pointer_hands.SEE, pointer_hands.DO})

    def __init__(self, inner: Any, laptops: Laptops) -> None:
        self.inner, self.laptops = inner, laptops

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def _row(self) -> tuple[Person, sqlite3.Row] | None:
        who = asker()
        row = self.laptops._mine(who.id) if who else None
        return (who, row) if who and row is not None else None

    @property
    def armed_here(self) -> bool:
        """Linking a laptop is how a person switches this on. The saved switch of the old server stays as it is."""
        return self._row() is not None or bool(self.inner.spec.armed)

    def offered_tools(self) -> list[dict[str, Any]]:
        if self._row() is not None:
            return [t for t in pointer_hands.TOOLS if t["name"] in self.OFFERED]
        return list(self.inner.offered_tools())

    def not_for(self, writers: set[str]) -> str:
        """Why this job may not reach the laptop, or nothing. A look has no card, so a job that somebody else wrote into gets none."""
        found = self._row()
        if found is None or not writers - {found[0].id, ""}:
            return ""
        name = found[1]["owner_name"]
        return f"somebody else wrote into this job too, so it does not reach the laptop of {name}. {name} can ask for it again in a new message."

    async def call(self, tool: str, args: dict[str, Any], timeout: int = 90) -> str:
        found = self._row()
        if found is None:
            return str(await self.inner.call(tool, args, timeout))
        who, _row = found
        name = vault_client.ASKING.get().rsplit(":", 1)[0]
        try:
            if tool == pointer_hands.SEE:
                return await self.laptops.see(who.id, args, name or "A helper")
            if tool == pointer_hands.DO:
                text, bad = await self.laptops.do(who.id, args)
                return f"TOOL ERROR: {text}" if bad else text
        except (LaptopError, pointer_hands.HandsError) as exc:
            return f"TOOL ERROR: {exc}"
        return "TOOL ERROR: on a laptop there are only desktop_see and desktop_do"


# -- one for this Crew --------------------------------------------------------

_current: Laptops | None = None
_guard = threading.Lock()


def configure(data_dir: Path, gate: Gate | None = None) -> Laptops:
    global _current
    with _guard:
        if _current is None or _current.root != Path(data_dir):
            _current = Laptops(data_dir, gate)
        elif gate is not None:
            _current.gate = gate
        return _current


def current() -> Laptops:
    if _current is None:
        raise LaptopError("My laptop is not set up in this copy of Netie.", 503)
    return _current


def install(crew: Any) -> Laptops:
    """Join it to a Crew: the store, Cortex's gate, and the place of the old tool server."""
    bridge = getattr(crew, "bridge", None)
    url = str(getattr(crew.settings, "engine_url", "") or "")
    gate = cortex_gate(url, bridge._headers() if hasattr(bridge, "_headers") else None) if url else None
    laptops = configure(crew.settings.data_dir, gate)
    clients = getattr(getattr(crew, "mcp", None), "clients", None)
    if clients is not None and "pointer" in clients and not isinstance(clients["pointer"], LaptopTools):
        clients["pointer"] = LaptopTools(clients["pointer"], laptops)
    return laptops

