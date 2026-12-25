"""A message to a phone while the app is closed. It says nothing: the phone shows "Netie needs you", and the app reads the rest.

What leaves this machine is one empty request to the push service of whoever made the phone, signed with a key that is made here
and stays here (RFC 8030 and 8292). No word, no name, no number. A person switches it on for a phone of their own, says for what and
at which hours not. ``SERVICES`` names the only hosts that are ever asked: the address comes from a browser, and a browser can say
anything.

One look a few seconds apart finds what waits for somebody: a question, an approval, a job that is ready. Each thing rings once,
and only when it still waits after ``GRACE_S``: who sits in front of the app has answered by then.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from CortexOS.crew import bots, jobs, questions, signin
from CortexOS.crew.netie_brain import ALONE, Person

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

FLAG = "CREW_PUSH"
KINDS = ("question", "approval", "ready")
#: The push services of the browsers there are. A name with a dot in front stands for everything under it.
SERVICES = {"fcm.googleapis.com": "Google", ".push.apple.com": "Apple", ".push.services.mozilla.com": "Mozilla", ".notify.windows.com": "Microsoft"}
#: Who answers for these messages when a push service has a question (RFC 8292, "sub").
SUBJECT = "https://netie.ai"
LOOK_S, GRACE_S = 10.0, 20.0
#: A phone that was off gets it within this time, or not at all: what waited yesterday is on Home.
KEPT_S = 12 * 3600
MOST_PHONES, MOST_MISSED = 10, 20
AGAIN_S = (60.0, 300.0, 1800.0)
QUIET = ("22:00", "07:00")
_CLOCK = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS phones (endpoint TEXT PRIMARY KEY, person TEXT NOT NULL, at TEXT NOT NULL, missed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS ways (person TEXT PRIMARY KEY, kinds TEXT NOT NULL, quiet_from TEXT NOT NULL, quiet_to TEXT NOT NULL, tz TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS told (person TEXT NOT NULL, ref TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (person, ref));
"""


class PushError(ValueError):
    """One plain sentence for the person."""


def enabled() -> bool:
    return bots.customer_mode() and os.environ.get(FLAG, "1").strip().lower() not in {"0", "false", "no", "off"}


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def service(endpoint: Any) -> str:
    """Whose push service this address belongs to, or nothing. Nothing else is ever asked."""
    if not isinstance(endpoint, str) or not endpoint.isascii() or not endpoint.isprintable() or " " in endpoint or len(endpoint) > 2000:
        return ""
    try:
        at = urlsplit(endpoint)
        host, port = (at.hostname or "").lower(), at.port
    except ValueError:
        return ""
    if at.scheme != "https" or port not in {None, 443} or "@" in at.netloc or "\\" in endpoint or len(at.path) < 2:
        return ""
    return next((who for name, who in SERVICES.items() if host == name or (name.startswith(".") and host.endswith(name))), "")


def quiet(now: datetime, begins: str, ends: str) -> bool:
    """Whether this is a time not to ring. The same time twice: never quiet. It may go over midnight."""
    at = now.strftime("%H:%M")
    if begins == ends:
        return False
    return begins <= at < ends if begins < ends else at >= begins or at < ends


class Phones:
    """The phones of this copy, what each person wants, and what each was told."""

    def __init__(self, crew: CrewApp, *, send: Callable[..., httpx.Response] | None = None) -> None:
        self.crew, self.dir = crew, Path(crew.settings.data_dir)
        self.send = send
        self.lock = threading.Lock()
        self.seen: dict[tuple[str, str], float] = {}  # person and thing -> when it was first seen waiting
        self.later: dict[str, tuple[int, float]] = {}  # person -> how often in a row nobody was reached, and not before then
        self._key: ec.EllipticCurvePrivateKey | None = None
        self._clock: threading.Thread | None = None
        self.end = threading.Event()

    # -- the store -------------------------------------------------------------------------

    def _open(self) -> sqlite3.Connection:
        path = self.dir / "push.db"
        if not path.exists():
            self.dir.mkdir(parents=True, exist_ok=True)
            os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))  # an address of a phone is nobody else's business
        db = sqlite3.connect(path, timeout=20)
        db.row_factory = sqlite3.Row
        db.executescript(_SCHEMA)
        return db

    def _rows(self, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self.lock, closing(self._open()) as db, db:
            return [dict(r) for r in db.execute(sql, args)]

    def key(self) -> ec.EllipticCurvePrivateKey:
        """Made here once. A new one would cut off every phone, so it is never made again while the old one is there."""
        with self.lock:
            if self._key is None:
                path = self.dir / "push-key.pem"
                if not path.is_file():
                    made = ec.generate_private_key(ec.SECP256R1())
                    pem = made.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
                    fresh = path.with_suffix(".new")
                    fresh.unlink(missing_ok=True)
                    with os.fdopen(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
                        f.write(pem)
                    fresh.replace(path)
                got = serialization.load_pem_private_key(path.read_bytes(), None)
                assert isinstance(got, ec.EllipticCurvePrivateKey)
                self._key = got
            return self._key

    def public(self) -> str:
        """The half that the browser is given. It ties the phone to this copy."""
        return _b64(self.key().public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))

    # -- what a person sets ----------------------------------------------------------------

    def ways(self, person: str) -> dict[str, Any]:
        row = next(iter(self._rows("SELECT * FROM ways WHERE person = ?", (person,))), None)
        kinds = json.loads(row["kinds"]) if row else list(KINDS)
        return {
            "kinds": {k: k in kinds for k in KINDS},
            "quiet": {"from": row["quiet_from"] if row else QUIET[0], "to": row["quiet_to"] if row else QUIET[1]},
            "tz": row["tz"] if row else bots.DEFAULT_TZ,
        }

    def shown(self, person: str) -> dict[str, Any]:
        if not enabled():
            return {"can": False}
        ways = self.ways(person)
        phones = len(self._rows("SELECT 1 FROM phones WHERE person = ?", (person,)))
        return {"can": True, "on": phones > 0, "phones": phones, "key": self.public(), "kinds": ways["kinds"], "quiet": ways["quiet"]}

    def set_ways(self, person: str, kinds: Any, hours: Any, tz: Any = "") -> None:
        kinds, hours = kinds if isinstance(kinds, dict) else {}, hours if isinstance(hours, dict) else {}
        begins, ends = str(hours.get("from") or QUIET[0]), str(hours.get("to") or QUIET[1])
        if not (_CLOCK.fullmatch(begins) and _CLOCK.fullmatch(ends)):
            raise PushError("Quiet hours are two times, such as 22:00 and 07:00.")
        zone = str(tz or self.ways(person)["tz"])
        try:
            bots.zone(zone)
        except bots.BotError:
            zone = bots.DEFAULT_TZ
        self._rows(
            "INSERT INTO ways VALUES (?, ?, ?, ?, ?) ON CONFLICT (person) DO UPDATE SET"
            " kinds = excluded.kinds, quiet_from = excluded.quiet_from, quiet_to = excluded.quiet_to, tz = excluded.tz",
            (person, json.dumps([k for k in KINDS if kinds.get(k) is not False]), begins, ends, zone),
        )

    def add(self, me: Person, endpoint: Any) -> None:
        """This phone, for this person. What waits already is on the screen in front of them, so it does not ring."""
        if not service(endpoint):
            raise PushError("This browser uses a message service that Netie does not know, so nothing was switched on.")
        mine = {r["endpoint"] for r in self._rows("SELECT endpoint FROM phones WHERE person = ?", (me.id,))}
        if endpoint not in mine and len(mine) >= MOST_PHONES:
            raise PushError(f"{MOST_PHONES} phones and computers are on already. Switch one off first.")
        first = not mine
        self._rows(
            "INSERT INTO phones (endpoint, person, at) VALUES (?, ?, ?) ON CONFLICT (endpoint) DO UPDATE SET person = excluded.person, at = excluded.at, missed = 0",
            (endpoint, me.id, _now()),
        )
        self.later.pop(me.id, None)
        if first:
            self._tell_all(me.id, self.waits(me))
        self.start()

    def drop(self, person: str, endpoint: Any) -> None:
        self._rows("DELETE FROM phones WHERE person = ? AND endpoint = ?", (person, str(endpoint or "")))

    def forget(self, person: str) -> None:
        """This person is not here any more, or may not read what would ring."""
        for table in ("phones", "ways", "told"):
            self._rows(f"DELETE FROM {table} WHERE person = ?", (person,))  # noqa: S608 - names from this file

    # -- what waits for somebody -------------------------------------------------------------

    def _person(self, person_id: str) -> Person | None:
        """With the rights they have now. None: gone, or the chats and jobs are closed for them."""
        if not signin.enabled():
            return Person(ALONE, ALONE) if person_id == ALONE else None
        row = next((p for p in signin.SigninStore(self.dir).people() if p["id"] == person_id), None)
        return Person(row["id"], row["name"], row["role"]) if row and row["money"] and row["role"] != signin.VIEWER else None

    def waits(self, me: Person) -> dict[str, str]:
        """What stands still until this person does something: its mark, and its kind."""
        store, rooms = self.crew.store, bots.BotStore(self.crew.store)
        out: dict[str, str] = {}
        for q in questions.store_for(self.dir).waiting():
            space = store.get_space(q["space_id"]) if q["state"] == "open" else None
            if space and not space["archived"] and rooms.room_of(q["space_id"]) in {"", "company", me.id} and not rooms.page_of(q["space_id"]):
                out[f"question/{q['id']}"] = "question"
        for b in rooms.bots():
            if b["needs_you"]:
                out.update({f"approval/{c['id']}": "approval" for c in store.pending_confirms(b["id"])})
        engine = jobs.current()
        for card in engine.board.listing(me)["jobs"] if engine else []:
            if signin.enabled() and (card.get("by") or {}).get("id") != me.id:
                continue  # a job of a colleague is on the board, and it does not ring here
            ref, state = f"job/{card['id']}", card["state"]
            if state == "needs_you":
                asks = {f"{ref}/{a['card'].get('id')}": "approval" if a["kind"] == "approval" else "question" for a in card.get("asks") or []}
                out.update(asks or {f"{ref}/unsure/{card.get('changed_at')}": "question"})
            elif state == "plan":
                out[f"{ref}/plan"] = "ready"
            elif state == "ready":
                out[f"{ref}/ready/{card.get('ended_at') or card.get('changed_at')}"] = "ready"
        return out

    def _tell_all(self, person: str, refs: Any) -> None:
        with self.lock, closing(self._open()) as db, db:
            db.executemany("INSERT OR IGNORE INTO told VALUES (?, ?, ?)", [(person, ref, _now()) for ref in refs])

    # -- ringing -----------------------------------------------------------------------------

    def _signed(self, endpoint: str) -> dict[str, str]:
        at = urlsplit(endpoint)
        head = _b64(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
        body = _b64(json.dumps({"aud": f"https://{at.hostname}", "exp": int(time.time()) + KEPT_S, "sub": SUBJECT}, separators=(",", ":")).encode())
        r, s = decode_dss_signature(self.key().sign(f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256())))
        token = f"{head}.{body}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
        return {"Authorization": f"vapid t={token}, k={self.public()}", "TTL": str(KEPT_S), "Urgency": "high", "Topic": "netie"}

    def ring(self, person: str, *, only: str = "") -> int:
        """Every phone of this person, or ``only`` this one, now. How many were reached. One that the service does not know any more is taken off."""
        reached = 0
        for row in self._rows("SELECT * FROM phones WHERE person = ?", (person,)):
            endpoint = row["endpoint"]
            if only and endpoint != only:
                continue
            if not service(endpoint):
                self.drop(person, endpoint)
                continue
            try:
                code = (self.send or httpx.post)(endpoint, content=b"", headers=self._signed(endpoint), timeout=10.0, follow_redirects=False).status_code
            except httpx.HTTPError as exc:
                log.warning("push: %s could not be reached (%s)", service(endpoint), type(exc).__name__)
                code = 0
            if 200 <= code < 300:
                reached += 1
                self._rows("UPDATE phones SET missed = 0 WHERE endpoint = ?", (endpoint,))
            elif code in {404, 410} or row["missed"] + 1 >= MOST_MISSED:
                self.drop(person, endpoint)
            else:
                log.warning("push: %s answered %s", service(endpoint), code)
                self._rows("UPDATE phones SET missed = missed + 1 WHERE endpoint = ?", (endpoint,))
        return reached

    def look(self, at: float | None = None, clock: datetime | None = None) -> None:
        """One look round: who has something new that waits, and is it a time to ring."""
        at, clock = time.monotonic() if at is None else at, clock or datetime.now(timezone.utc)
        for person in [r["person"] for r in self._rows("SELECT DISTINCT person FROM phones")]:
            me = self._person(person)
            if me is None:
                self.forget(person)
                continue
            ways, now = self.ways(person), self.waits(me)
            told = {r["ref"] for r in self._rows("SELECT ref FROM told WHERE person = ?", (person,))}
            self._tidy(person, now, told)
            fresh = [ref for ref, kind in now.items() if ref not in told and ways["kinds"][kind]]
            due = [ref for ref in fresh if at - self.seen.setdefault((person, ref), at) >= GRACE_S]
            missed, not_before = self.later.get(person, (0, 0.0))
            if not due or at < not_before or quiet(clock.astimezone(bots.zone(ways["tz"])), ways["quiet"]["from"], ways["quiet"]["to"]):
                continue
            if self.ring(person):
                self.later.pop(person, None)
                self._tell_all(person, due)
            else:
                self.later[person] = (missed + 1, at + AGAIN_S[min(missed, len(AGAIN_S) - 1)])

    def _tidy(self, person: str, now: dict[str, str], told: set[str]) -> None:
        """What does not wait any more is forgotten, so the list stays as short as what is open."""
        if gone := told - set(now):
            with self.lock, closing(self._open()) as db, db:
                db.executemany("DELETE FROM told WHERE person = ? AND ref = ?", [(person, ref) for ref in gone])
        for one in [k for k in self.seen if k[0] == person and k[1] not in now]:
            del self.seen[one]

    # -- its clock -----------------------------------------------------------------------------

    def start(self) -> None:
        """Somebody looks from now on. Nobody does while no phone is on."""
        if (self._clock is None or not self._clock.is_alive()) and enabled() and self._rows("SELECT 1 FROM phones LIMIT 1"):
            self._clock = threading.Thread(target=self._run, daemon=True, name="crew-phones")
            self._clock.start()

    def _run(self) -> None:
        while not self.end.wait(LOOK_S):
            try:
                self.look()
            except Exception:
                log.exception("push: nobody could look what waits")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def services(data_dir: Path) -> list[str]:
    """Whose push services are asked now, for the page that says what leaves."""
    path = Path(data_dir) / "push.db"
    if not path.is_file():
        return []
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=20)) as db:
        try:
            return sorted({service(r[0]) for r in db.execute("SELECT endpoint FROM phones")} - {""})
        except sqlite3.Error:
            return []
