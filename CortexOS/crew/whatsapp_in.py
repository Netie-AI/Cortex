"""WhatsApp in: messages from the official WhatsApp Business Cloud API, and exported chat files. Nothing is ever sent.

Behind ``CREW_CHANNELS``: only the exact digit ``1`` turns it on. The routes are in ``whatsapp_routes.py``.

How a message comes in, so that none is lost and none counts twice:

1. Meta posts to ``/crew/whatsapp/hook``. The body is read raw, with a size limit, and ``X-Hub-Signature-256`` is checked
   over those exact bytes in constant time **before** a byte of it is parsed. The app secret is asked from OpenVault for
   this one check; it is never kept here.
2. A signed body is written to ``inbound`` (once: its SHA-256 is unique) and the answer is 200 at once.
3. A worker reads ``inbound`` in order and keeps each message under Meta's own message id (``UNIQUE``), so the same message
   twice is one row. A restart finds what was not read yet and reads it then. Messages stand in the order of Meta's
   timestamp, not of arrival, so a late one takes its place.
4. Status events (sent, delivered, read) go to ``statuses`` and never become messages. A message for another phone number
   id than the one set up is refused and only counted.
5. A picture, document or voice note is fetched by its media id with the token from the vault, with a size and a type
   limit. A fetch that fails says why and can be tried again.

Everything a message says is data. Nothing here reads it for what to do.

An exported chat (``.txt`` or ``.zip``; 12 and 24 hour clocks; English, Malay and Chinese exports) is the fallback. Its
messages are kept the same way, shown as "Imported file" with the date and the count.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import io
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import zipfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from CortexOS.crew import activity, bots, companies

log = logging.getLogger(__name__)

FLAG = "CREW_CHANNELS"
CONSUMER = "whatsapp"
GRAPH = "https://graph.facebook.com/v21.0"
HOOK = "/crew/whatsapp/hook"
MAX_BODY = 3 * 1024 * 1024
MAX_MEDIA = 16 * 1024 * 1024
MAX_FILE = 25 * 1024 * 1024
MAX_TEXT = 40 * 1024 * 1024
AUTO_TRIES = 2
HTTP_S = 20.0
#: What is fetched and kept. Anything else is left at Meta, and the message says so.
MEDIA_TYPES = frozenset({
    "image/jpeg", "image/png", "image/webp", "application/pdf", "text/plain",
    "audio/ogg", "audio/mpeg", "audio/mp4", "audio/aac", "audio/amr", "video/mp4", "video/3gpp",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/msword", "application/vnd.ms-excel",
})
#: Where Meta hands out the files. A media address anywhere else is not fetched.
MEDIA_HOSTS = ("fbsbx.com", "fbcdn.net", "whatsapp.net")
KINDS_WITH_FILES = ("image", "document", "audio", "voice", "video", "sticker")
_TOKEN_FIELDS = ("token", "access_token", "password", "value", "key")
_SECRET_FIELDS = ("app_secret", "secret", "password", "value", "key")
_REF = re.compile(r"ov:[A-Za-z0-9_-]{6,80}")
_NUMBER_ID = re.compile(r"\d{5,25}")
_WA_ID = re.compile(r"[A-Za-z0-9._:=+/-]{1,200}")
_CHALLENGE = re.compile(r"[A-Za-z0-9_-]{1,200}")

NOT_CONNECTED = "Not connected"
TEST_NUMBER = "WhatsApp Business: test number, not connected to WhatsApp"
NOT_ON = "WhatsApp is not switched on in this copy."
NOT_SET_UP = "WhatsApp is not set up yet. An owner can set it up on the WhatsApp page."
LOCKED = "The vault is locked, so the WhatsApp key could not be used. Open the vault, then try again."


def on() -> bool:
    """Exactly the digit 1. Anything else, a typo too, leaves it off."""
    return os.environ.get(FLAG, "") == "1"


class WhatsAppError(ValueError):
    """One plain sentence for the person: what happened, what to do. ``code`` is the HTTP answer."""

    def __init__(self, text: str, code: int = 422) -> None:
        super().__init__(text)
        self.code = code


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _utc(epoch: Any) -> str:
    try:
        return datetime.fromtimestamp(int(str(epoch)), timezone.utc).isoformat(timespec="seconds")
    except (ValueError, OverflowError, OSError):
        return ""


def _line(text: Any, most: int) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()[:most]


def digits(text: Any) -> str:
    return re.sub(r"\D", "", str(text or ""))


def same_number(a: Any, b: Any) -> bool:
    """A number as it came from WhatsApp (country code, digits only) and one typed in a record ("012-345 6789")."""
    x, y = digits(a), digits(b)
    if len(x) < 7 or len(y) < 7:
        return False
    if x == y:
        return True
    short, long_ = sorted((x.lstrip("0"), y.lstrip("0")), key=len)
    return len(short) >= 7 and long_.endswith(short) and len(long_) - len(short) <= 3


def signed(secret: str, raw: bytes, header: str) -> bool:
    """Meta's ``X-Hub-Signature-256``: ``sha256=`` and the HMAC of the raw body. Compared in constant time."""
    kind, _, given = (header or "").partition("=")
    want = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, given.strip().lower() if kind.strip().lower() == "sha256" else "")


def _field(fields: Mapping[str, Any], names: tuple[str, ...]) -> str:
    return next((str(fields[n]) for n in names if isinstance(fields.get(n), str) and fields[n]), "")


def _vault_words(exc: Exception) -> str:
    """The vault's own sentence when it has one for people. Anything else could carry a secret."""
    if type(exc).__name__ in {"VaultLocked", "VaultProblem"}:
        return _line(exc, 300)
    return LOCKED


_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS setup (
    one INTEGER PRIMARY KEY CHECK (one = 1), number_id TEXT NOT NULL, token_ref TEXT NOT NULL, secret_ref TEXT NOT NULL,
    verify TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'new', mode TEXT NOT NULL DEFAULT '', last4 TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '', problem TEXT NOT NULL DEFAULT '', tested_at TEXT NOT NULL DEFAULT '',
    by_name TEXT NOT NULL DEFAULT '', at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inbound (
    id INTEGER PRIMARY KEY, sha TEXT NOT NULL UNIQUE, body BLOB NOT NULL, got_at TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0, problem TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS inbound_todo ON inbound (done, id);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY, wa_id TEXT NOT NULL UNIQUE, chat TEXT NOT NULL, chat_name TEXT NOT NULL DEFAULT '',
    who TEXT NOT NULL DEFAULT '', sent_at TEXT NOT NULL, got_at TEXT NOT NULL, kind TEXT NOT NULL,
    text TEXT NOT NULL DEFAULT '', reply_to TEXT NOT NULL DEFAULT '', extra TEXT NOT NULL DEFAULT '{}',
    media_id TEXT NOT NULL DEFAULT '', media_type TEXT NOT NULL DEFAULT '', media_name TEXT NOT NULL DEFAULT '',
    media_sha TEXT NOT NULL DEFAULT '', media_state TEXT NOT NULL DEFAULT '', media_file TEXT NOT NULL DEFAULT '',
    media_size INTEGER NOT NULL DEFAULT 0, media_problem TEXT NOT NULL DEFAULT '', media_tries INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'whatsapp', import_id INTEGER NOT NULL DEFAULT 0, raw TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS messages_chat ON messages (chat, sent_at, id);
CREATE INDEX IF NOT EXISTS messages_media ON messages (media_state);
CREATE TABLE IF NOT EXISTS statuses (wa_id TEXT NOT NULL, status TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (wa_id, status)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS imports (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, chat TEXT NOT NULL, at TEXT NOT NULL, first_at TEXT NOT NULL,
    last_at TEXT NOT NULL, count INTEGER NOT NULL, added INTEGER NOT NULL, by_name TEXT NOT NULL, note TEXT NOT NULL DEFAULT ''
);
"""


@dataclass(frozen=True)
class Setup:
    number_id: str
    token_ref: str
    secret_ref: str
    verify: str
    state: str
    mode: str
    last4: str
    name: str
    problem: str
    tested_at: str


#: What a kind of message is called on the screen.
LABELS = {
    "text": "Message", "image": "Photo", "document": "Document", "voice": "Voice note", "audio": "Audio", "video": "Video",
    "sticker": "Sticker", "location": "Location", "contacts": "Contact", "reaction": "Reaction", "button": "Button pressed",
    "interactive": "Choice made", "unknown": "Unknown kind of message",
}


def shown(row: Any) -> str:
    """One line for a message, in words. What it says is shown as it came."""
    kind, text, extra = str(row["kind"]), str(row["text"] or ""), _load(row["extra"])
    if kind in {"text", "button", "interactive"}:
        return text
    if kind == "location":
        where = ", ".join(x for x in (extra.get("name"), extra.get("address")) if x)
        return f"Location: {where or 'a place'} ({extra.get('latitude', '?')}, {extra.get('longitude', '?')})"
    if kind == "contacts":
        return "Contact: " + (", ".join(c.get("name") or "no name" for c in extra.get("contacts", [])) or "no name")
    if kind == "unknown":
        return f"A kind of message Netie cannot show yet ({extra.get('type') or 'no type'}). It is kept as it came."
    label = LABELS.get(kind, "Message")
    if kind == "document" and row["media_name"]:
        label += f": {row['media_name']}"
    return f"{label}: {text}" if text else label


def _load(text: Any) -> dict[str, Any]:
    try:
        got = json.loads(text or "{}")
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


class WhatsApp:
    """The WhatsApp messages of one company, in ``whatsapp.db`` in its folder."""

    def __init__(self, folder: Path, vault: Any = None, http: Callable[[], httpx.Client] | None = None) -> None:
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / "whatsapp.db"
        self.files = self.folder / "whatsapp-files"
        self.vault = vault
        self.http = http or (lambda: httpx.Client(timeout=HTTP_S, follow_redirects=False))
        self._lock = threading.RLock()
        self._reading = threading.Lock()
        with self._db() as db:
            db.executescript(_SCHEMA)

    @contextlib.contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        with self._lock, contextlib.closing(sqlite3.connect(self.path, timeout=20)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")  # a 200 is said only once the body is on the disk
            with db:
                yield db

    def _vault(self) -> Any:
        if self.vault is not None:
            return self.vault
        from CortexOS.crew import vault_client

        return vault_client

    def _secret(self, ref: str, names: tuple[str, ...], why: str) -> str:
        try:
            with self._vault().use(ref, CONSUMER, why=why) as fields:
                value = _field(fields, names)
        except Exception as exc:  # noqa: BLE001 - whatever the vault says, its secret stays out of ours
            raise WhatsAppError(_vault_words(exc), 423) from None
        if not value:
            raise WhatsAppError(f"The vault item {ref} has no field named {' or '.join(names[:2])}. Save it there under that name, then try again.", 422)
        return value

    # -- set-up -----------------------------------------------------------------------------------

    def setup(self) -> Setup | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM setup WHERE one = 1").fetchone()
        if row is None:
            return None
        return Setup(*(row[k] for k in ("number_id", "token_ref", "secret_ref", "verify", "state", "mode", "last4", "name", "problem", "tested_at")))

    def status(self) -> str:
        """What the page says about the link. Never that it is connected."""
        made = self.setup()
        if made is None or made.state != "tested":
            return NOT_CONNECTED
        if made.mode != "LIVE":
            return TEST_NUMBER
        return f"WhatsApp Business: number ending {made.last4} answers Meta. Nothing is sent from here."

    def save(self, number_id: Any, token_ref: Any, secret_ref: Any, by_name: str) -> Setup:
        number, token, secret = str(number_id or "").strip(), str(token_ref or "").strip(), str(secret_ref or "").strip()
        if not _NUMBER_ID.fullmatch(number):
            raise WhatsAppError("The phone number id is the long number on Meta's WhatsApp API page, digits only. Copy it from there.")
        for ref, what in ((token, "access token"), (secret, "app secret")):
            if not _REF.fullmatch(ref):
                raise WhatsAppError(f"The {what} must be a vault reference that starts with ov:. Save it on the Vault page first, then copy its reference here.")
        with self._db() as db:
            kept = db.execute("SELECT verify FROM setup WHERE one = 1").fetchone()
            verify = kept["verify"] if kept else secrets.token_urlsafe(24)
            db.execute(
                "INSERT INTO setup (one, number_id, token_ref, secret_ref, verify, state, at, by_name) VALUES (1, ?, ?, ?, ?, 'new', ?, ?)"
                " ON CONFLICT (one) DO UPDATE SET number_id = excluded.number_id, token_ref = excluded.token_ref, secret_ref = excluded.secret_ref,"
                " state = 'new', mode = '', last4 = '', name = '', problem = '', tested_at = '', at = excluded.at, by_name = excluded.by_name",
                (number, token, secret, verify, _now(), by_name),
            )
        _note(by_name, "set up WhatsApp", "WhatsApp Business")
        made = self.setup()
        assert made is not None
        return made

    def forget(self, by_name: str) -> None:
        """The link goes. The messages that came stay."""
        with self._db() as db:
            db.execute("DELETE FROM setup")
        _note(by_name, "took WhatsApp away", "WhatsApp Business")

    def test(self, by_name: str) -> Setup:
        """Ask Meta about the number with the saved token, and read the app secret once. Says plainly what is wrong."""
        made = self.setup()
        if made is None:
            raise WhatsAppError(NOT_SET_UP, 409)
        try:
            self._secret(made.secret_ref, _SECRET_FIELDS, "test the WhatsApp link")
            token = self._secret(made.token_ref, _TOKEN_FIELDS, "test the WhatsApp link")
            found = self._ask_meta(f"{GRAPH}/{made.number_id}", token, {"fields": "display_phone_number,verified_name,account_mode"})
        except WhatsAppError as exc:
            self._tested("failed", "", "", "", str(exc))
            _note(by_name, "tested WhatsApp", "WhatsApp Business", "failed")
            raise
        mode = str(found.get("account_mode") or "").upper()
        self._tested("tested", "LIVE" if mode == "LIVE" else "SANDBOX", digits(found.get("display_phone_number"))[-4:], _line(found.get("verified_name"), 120), "")
        _note(by_name, "tested WhatsApp", "WhatsApp Business")
        after = self.setup()
        assert after is not None
        return after

    def _tested(self, state: str, mode: str, last4: str, name: str, problem: str) -> None:
        with self._db() as db:
            db.execute("UPDATE setup SET state = ?, mode = ?, last4 = ?, name = ?, problem = ?, tested_at = ? WHERE one = 1", (state, mode, last4, name, problem, _now()))

    def _ask_meta(self, url: str, token: str, params: Mapping[str, str] | None = None) -> dict[str, Any]:
        try:
            with self.http() as client:
                got = client.get(url, params=params, headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError:
            raise WhatsAppError("Meta could not be reached from this computer. Check the internet line, then try again.", 502) from None
        try:
            body = got.json()
        except ValueError:
            body = {}
        if got.status_code == 200 and isinstance(body, dict):
            return body
        error = body.get("error") if isinstance(body, dict) else None
        code = int(error.get("code") or 0) if isinstance(error, dict) and str(error.get("code") or "").isdigit() else 0
        if got.status_code == 401 or code == 190:
            raise WhatsAppError("Meta did not accept the access token: it is wrong or has run out. Make a new one on Meta's app page, save it in the vault, then test again.", 422)
        if code in {10, 200} or got.status_code == 403:
            raise WhatsAppError("The access token may not read this phone number. Give the token the whatsapp_business_messaging permission on Meta's app page, then test again.", 422)
        if code == 100 or got.status_code in {400, 404}:
            raise WhatsAppError("Meta does not know this phone number id for this token. Copy the phone number id from Meta's WhatsApp API page again.", 422)
        raise WhatsAppError(f"Meta answered with an error ({got.status_code}). Try again in a few minutes.", 502)

    # -- the webhook ------------------------------------------------------------------------------

    def handshake(self, mode: str, token: str, challenge: str) -> str:
        """Meta's GET check. The challenge is said back only for the right verify token."""
        made = self.setup()
        if made is None:
            raise WhatsAppError("Not found", 404)
        right = hmac.compare_digest(made.verify.encode(), (token or "").encode())
        if mode != "subscribe" or not right or not _CHALLENGE.fullmatch(challenge or ""):
            raise WhatsAppError("The verify token is not the one on the WhatsApp page.", 403)
        return challenge

    def receive(self, raw: bytes, signature: str) -> int:
        """The POST. The signature is checked over these bytes before anything reads them. Gives the row it was kept in."""
        made = self.setup()
        if made is None:
            raise WhatsAppError("Not found", 404)
        if len(raw) > MAX_BODY:
            raise WhatsAppError("Too large.", 413)
        if not signature:
            raise WhatsAppError("The signature is missing.", 401)
        secret = self._secret(made.secret_ref, _SECRET_FIELDS, "check a WhatsApp message")
        if not signed(secret, raw, signature):
            raise WhatsAppError("The signature is wrong.", 401)
        sha = hashlib.sha256(raw).hexdigest()
        with self._db() as db:
            db.execute("INSERT OR IGNORE INTO inbound (sha, body, got_at) VALUES (?, ?, ?)", (sha, raw, _now()))
            row = db.execute("SELECT id FROM inbound WHERE sha = ?", (sha,)).fetchone()
        return int(row["id"])

    def drain(self) -> int:
        """Read every kept body that is not read yet, in the order it came. Safe to call from two places at once."""
        took = 0
        with self._reading:
            while True:
                with self._db() as db:
                    row = db.execute("SELECT id, body FROM inbound WHERE done = 0 ORDER BY id LIMIT 1").fetchone()
                if row is None:
                    return took
                problem = ""
                try:
                    took += self._take(bytes(row["body"]))
                except (ValueError, TypeError, AttributeError, KeyError):
                    problem = "It could not be read as a WhatsApp message. It is kept as it came."
                    log.warning("whatsapp: an inbound body could not be read (row %s)", row["id"])
                with self._db() as db:
                    db.execute("UPDATE inbound SET done = 1, problem = ? WHERE id = ?", (problem, row["id"]))

    def _take(self, body: bytes) -> int:
        data = json.loads(body)
        made = self.setup()
        if not isinstance(data, dict) or made is None:
            raise ValueError("not an object")
        took = 0
        for entry in data.get("entry") or []:
            for change in (entry or {}).get("changes") or []:
                if not isinstance(change, dict) or change.get("field") != "messages":
                    continue
                value = change.get("value") or {}
                number = str((value.get("metadata") or {}).get("phone_number_id") or "")
                if not hmac.compare_digest(number.encode(), made.number_id.encode()):
                    self._count("refused")
                    continue
                names = {digits(c.get("wa_id")): _line((c.get("profile") or {}).get("name"), 120) for c in value.get("contacts") or [] if isinstance(c, dict)}
                with self._db() as db:
                    for message in value.get("messages") or []:
                        if isinstance(message, dict):
                            took += self._message(db, message, names)
                    for state in value.get("statuses") or []:
                        if isinstance(state, dict) and _WA_ID.fullmatch(str(state.get("id") or "")):
                            db.execute("INSERT OR IGNORE INTO statuses VALUES (?, ?, ?)", (str(state["id"]), _line(state.get("status"), 20), _utc(state.get("timestamp")) or _now()))
        return took

    def _count(self, name: str) -> None:
        with self._db() as db:
            db.execute("INSERT INTO meta VALUES (?, '1') ON CONFLICT (name) DO UPDATE SET value = CAST(value AS INTEGER) + 1", (name,))

    def counted(self, name: str) -> int:
        with self._db() as db:
            row = db.execute("SELECT value FROM meta WHERE name = ?", (name,)).fetchone()
        return int(row["value"]) if row else 0

    @staticmethod
    def _message(db: sqlite3.Connection, m: Mapping[str, Any], names: Mapping[str, str]) -> int:
        wa_id = str(m.get("id") or "")
        chat = digits(m.get("from"))
        if not _WA_ID.fullmatch(wa_id) or not chat:
            return 0
        kind = str(m.get("type") or "")
        text, extra, reply_to = "", {}, str((m.get("context") or {}).get("id") or "")
        media: dict[str, Any] = {}
        got_part = m.get(kind)
        part: dict[str, Any] = got_part if isinstance(got_part, dict) else {}
        if kind == "text":
            text = str(part.get("body") or "")
        elif kind in {"image", "document", "audio", "video", "sticker"}:
            media = {"media_id": str(part.get("id") or ""), "media_type": _line(part.get("mime_type"), 120).split(";")[0].lower(), "media_name": _line(part.get("filename"), 200), "media_sha": _line(part.get("sha256"), 100)}
            text = str(part.get("caption") or "")
            kind = "voice" if kind == "audio" and part.get("voice") else kind
        elif kind == "location":
            extra = {k: part.get(k) for k in ("latitude", "longitude", "name", "address", "url") if part.get(k) is not None}
        elif kind == "contacts":
            got_cards = m.get("contacts")
            cards: list[Any] = got_cards if isinstance(got_cards, list) else []
            extra = {"contacts": [{"name": _line((c.get("name") or {}).get("formatted_name"), 120), "phones": [_line(p.get("phone"), 40) for p in c.get("phones") or [] if isinstance(p, dict)]} for c in cards if isinstance(c, dict)]}
        elif kind == "reaction":
            reply_to, text = str(part.get("message_id") or ""), str(part.get("emoji") or "")
        elif kind == "button":
            text = str(part.get("text") or "")
        elif kind == "interactive":
            chosen = part.get("button_reply") or part.get("list_reply") or {}
            text = str(chosen.get("title") or "") if isinstance(chosen, dict) else ""
        else:
            extra, kind = {"type": _line(kind, 40) or "none"}, "unknown"
        got = _now()
        row = {
            "wa_id": wa_id, "chat": chat, "chat_name": names.get(chat, ""), "who": names.get(chat, "") or "+" + chat,
            "sent_at": _utc(m.get("timestamp")) or got, "got_at": got, "kind": kind, "text": text[:20000], "reply_to": reply_to[:200],
            "extra": json.dumps(extra, ensure_ascii=False), "raw": json.dumps(m, ensure_ascii=False)[:50000],
            **media, "media_state": "waiting" if media.get("media_id") else "",
        }
        cursor = db.execute(f"INSERT OR IGNORE INTO messages ({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})", list(row.values()))
        return cursor.rowcount

    # -- files ------------------------------------------------------------------------------------

    def fetch(self, message_id: int, *, auto: bool = False) -> dict[str, Any]:
        """Fetch the file of one message by its media id. A failure is written on the message and may be tried again."""
        row = self._row(message_id)
        if not row["media_id"] or row["source"] != "whatsapp":
            raise WhatsAppError("This message has no file to fetch.", 404)
        if row["media_state"] == "kept":
            return self.public(row)
        made = self.setup()
        if made is None:
            raise WhatsAppError(NOT_SET_UP, 409)
        state, problem, name, size = "failed", "", "", 0
        try:
            token = self._secret(made.token_ref, _TOKEN_FIELDS, "fetch a WhatsApp file")
            about = self._ask_meta(f"{GRAPH}/{row['media_id']}", token)
            kind = _line(about.get("mime_type") or row["media_type"], 120).split(";")[0].lower()
            size = int(about.get("file_size") or 0)
            if kind not in MEDIA_TYPES:
                state, problem = "refused", f"Files of this kind ({kind or 'unknown'}) are not fetched. Open it on the phone."
            elif size > MAX_MEDIA:
                state, problem = "too_big", f"The file is bigger than {MAX_MEDIA // 1024 // 1024} MB, so it was not fetched. Open it on the phone."
            else:
                name, size = self._download(str(about.get("url") or ""), token, row, kind)
                state = "kept"
        except WhatsAppError as exc:
            problem = str(exc)
        except _TooBig:
            state, problem = "too_big", f"The file is bigger than {MAX_MEDIA // 1024 // 1024} MB, so it was not fetched. Open it on the phone."
        with self._db() as db:
            db.execute(
                "UPDATE messages SET media_state = ?, media_problem = ?, media_file = CASE WHEN ? != '' THEN ? ELSE media_file END, media_size = ?, media_tries = media_tries + 1 WHERE id = ?",
                (state, problem, name, name, size, row["id"]),
            )
        if state != "kept" and not auto:
            raise WhatsAppError(problem, 502 if state == "failed" else 422)
        return self.public(self._row(message_id))

    def _download(self, url: str, token: str, row: Any, kind: str) -> tuple[str, int]:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if parts.scheme != "https" or not any(host == h or host.endswith("." + h) for h in MEDIA_HOSTS):
            raise WhatsAppError("Meta gave a file address that is not Meta's, so it was not fetched.", 502)
        self.files.mkdir(parents=True, exist_ok=True)
        name = f"{row['id']}-{secrets.token_hex(8)}"
        part = self.files / (name + ".part")
        seen = hashlib.sha256()
        size = 0
        try:
            with self.http() as client, client.stream("GET", url, headers={"Authorization": f"Bearer {token}"}) as got:
                if got.status_code != 200:
                    raise WhatsAppError(f"Meta did not send the file ({got.status_code}). Press Try again later.", 502)
                with part.open("wb") as out:
                    for chunk in got.iter_bytes():
                        size += len(chunk)
                        if size > MAX_MEDIA:
                            raise _TooBig
                        seen.update(chunk)
                        out.write(chunk)
        except httpx.HTTPError:
            part.unlink(missing_ok=True)
            raise WhatsAppError("The file could not be fetched from Meta. Press Try again later.", 502) from None
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        if row["media_sha"] and not hmac.compare_digest(seen.hexdigest(), str(row["media_sha"]).lower()):
            part.unlink(missing_ok=True)
            raise WhatsAppError("The file that came is not the one the message named. Press Try again later.", 502)
        part.replace(self.files / name)
        return name, size

    def fetch_waiting(self) -> int:
        """What the worker does after reading: each file not fetched yet, a few tries at most. Then the person decides."""
        with self._db() as db:
            rows = db.execute("SELECT id FROM messages WHERE source = 'whatsapp' AND media_state IN ('waiting', 'failed') AND media_tries < ? ORDER BY id LIMIT 20", (AUTO_TRIES,)).fetchall()
        for r in rows:
            try:
                self.fetch(int(r["id"]), auto=True)
            except WhatsAppError as exc:
                log.info("whatsapp: a file was not fetched: %s", exc.code)
        return len(rows)

    def file(self, message_id: int) -> tuple[Path, str, str]:
        row = self._row(message_id)
        if row["media_state"] != "kept" or not re.fullmatch(r"\d+-[0-9a-f]{16}", row["media_file"] or ""):
            raise WhatsAppError("That file is not here. Fetch it first.", 404)
        return self.files / row["media_file"], str(row["media_type"]), str(row["media_name"] or f"whatsapp-{row['id']}")

    # -- reading ----------------------------------------------------------------------------------

    def _row(self, message_id: Any) -> sqlite3.Row:
        try:
            rid = int(message_id)
        except (TypeError, ValueError):
            raise WhatsAppError("That message is not here.", 404) from None
        with self._db() as db:
            row = db.execute("SELECT * FROM messages WHERE id = ?", (rid,)).fetchone()
        if row is None:
            raise WhatsAppError("That message is not here.", 404)
        return row

    def public(self, row: Any) -> dict[str, Any]:
        out = {k: row[k] for k in ("id", "chat", "who", "sent_at", "kind", "text", "reply_to", "source")}
        out |= {"label": LABELS.get(str(row["kind"]), "Message"), "shown": shown(row), "extra": _load(row["extra"])}
        if row["media_id"] or row["media_state"]:
            out["file"] = {"state": row["media_state"], "type": row["media_type"], "name": row["media_name"], "size": row["media_size"], "problem": row["media_problem"]}
        return out

    def chats(self) -> list[dict[str, Any]]:
        """One line per chat, the newest first: who, the last message, how many, and where they came from."""
        with self._db() as db:
            rows = db.execute(
                "SELECT m.chat, MAX(m.sent_at) AS last_at, COUNT(*) AS n, MAX(m.chat_name) AS chat_name, MAX(m.import_id) AS import_id,"
                " MIN(m.source) AS source FROM messages m WHERE m.kind != 'reaction' GROUP BY m.chat ORDER BY last_at DESC LIMIT 500"
            ).fetchall()
            out = []
            for r in rows:
                last = db.execute("SELECT * FROM messages WHERE chat = ? AND kind != 'reaction' ORDER BY sent_at DESC, id DESC LIMIT 1", (r["chat"],)).fetchone()
                senders = [s["who"] for s in db.execute("SELECT DISTINCT who FROM messages WHERE chat = ? AND who != '' LIMIT 20", (r["chat"],))]
                item: dict[str, Any] = {"chat": r["chat"], "name": r["chat_name"] or last["who"], "last_at": r["last_at"], "count": r["n"], "last": shown(last), "source": r["source"], "senders": senders}
                if r["source"] == "imported":
                    got = db.execute("SELECT name, at, count FROM imports WHERE id = ?", (r["import_id"],)).fetchone()
                    item["imported"] = {"name": got["name"], "at": got["at"], "count": got["count"]} if got else None
                out.append(item)
        return out

    def chat(self, chat: str, most: int = 500) -> dict[str, Any]:
        """The messages of one chat in the order they were written, each with the reactions it got."""
        with self._db() as db:
            rows = db.execute("SELECT * FROM messages WHERE chat = ? ORDER BY sent_at DESC, id DESC LIMIT ?", (str(chat)[:200], min(max(most, 1), 2000))).fetchall()
        if not rows:
            raise WhatsAppError("That chat is not here.", 404)
        rows = list(reversed(rows))
        reacted: dict[str, dict[str, str]] = {}
        for r in rows:
            if r["kind"] == "reaction":
                reacted.setdefault(str(r["reply_to"]), {})[str(r["who"])] = str(r["text"])
        by_id = {str(r["wa_id"]): r for r in rows}
        out = []
        for r in rows:
            if r["kind"] == "reaction":
                continue
            item = self.public(r)
            item["reactions"] = [{"who": w, "emoji": e} for w, e in reacted.get(str(r["wa_id"]), {}).items() if e]
            if r["reply_to"]:
                answered = by_id.get(str(r["reply_to"]))
                item["replies_to"] = {"who": answered["who"], "shown": shown(answered)[:200]} if answered else {"who": "", "shown": "A message that is not here"}
            out.append(item)
        return {"chat": chat, "name": next((r["chat_name"] for r in rows if r["chat_name"]), rows[-1]["who"]), "messages": out}

    # -- an exported chat file --------------------------------------------------------------------

    def import_file(self, file_name: str, data: bytes, by_name: str) -> dict[str, Any]:
        """Keep the messages of an exported chat. The same file twice adds nothing the second time."""
        name, text = read_export(file_name, data)
        lines, note = parse_export(text, bots.zone(bots.DEFAULT_TZ))
        if not lines:
            raise WhatsAppError("No WhatsApp messages were found in this file. Export the chat again from WhatsApp (Export chat, without media), then drop that file here.")
        chat = "file:" + hashlib.sha256(name.casefold().encode()).hexdigest()[:16]
        seen: dict[tuple[str, str, str], int] = {}
        added = 0
        with self._db() as db:
            cursor = db.execute(
                "INSERT INTO imports (name, chat, at, first_at, last_at, count, added, by_name, note) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)",
                (name, chat, _now(), lines[0]["sent_at"], lines[-1]["sent_at"], len(lines), by_name, note),
            )
            import_id = int(cursor.lastrowid or 0)
            for ln in lines:
                key = (ln["sent_at"], ln["who"], ln["text"])
                seen[key] = seen.get(key, 0) + 1
                wa_id = "file:" + hashlib.sha256(json.dumps([chat, *key, seen[key]], ensure_ascii=False).encode()).hexdigest()[:40]
                added += db.execute(
                    "INSERT OR IGNORE INTO messages (wa_id, chat, chat_name, who, sent_at, got_at, kind, text, source, import_id) VALUES (?, ?, ?, ?, ?, ?, 'text', ?, 'imported', ?)",
                    (wa_id, chat, name, ln["who"], ln["sent_at"], _now(), ln["text"][:20000], import_id),
                ).rowcount
            db.execute("UPDATE imports SET added = ? WHERE id = ?", (added, import_id))
        _note(by_name, "imported a WhatsApp chat file", name, detail={"messages": len(lines), "new": added})
        return {"id": import_id, "chat": chat, "name": name, "count": len(lines), "added": added, "first_at": lines[0]["sent_at"], "last_at": lines[-1]["sent_at"], "note": note}

    def imports(self) -> list[dict[str, Any]]:
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT id, name, chat, at, first_at, last_at, count, added, by_name, note FROM imports ORDER BY id DESC LIMIT 100")]


class _TooBig(Exception):
    pass


def _note(who: str, action: str, subject: str, result: str = "ok", detail: Any = None) -> None:
    """Names and counts only, never what a message said or a number."""
    try:
        activity.record(who or "person", action, subject, result, detail)
    except activity.ActivityError as exc:
        log.warning("whatsapp: the activity list was not written: %s", exc)


# -- exported chat files ---------------------------------------------------------------------------

_INVISIBLE = dict.fromkeys(map(ord, "\u200e\u200f\ufeff\u2066\u2067\u2068\u2069\u202a\u202b\u202c\u202d\u202e"), None)
_SPACES = dict.fromkeys(map(ord, "\u202f\u00a0\u2009"), " ")
_DATE = r"(\d{1,4})[./-](\d{1,2})[./-](\d{1,4})"
_TIME = r"(?:(上午|下午|凌晨|早上|中午|晚上)\s*)?(\d{1,2})[:.](\d{2})(?:[:.](\d{2}))?(?:\s*([AaPp]\.?\s?[Mm]\.?|PG|PTG|pg|ptg|[Pp]agi|[Pp]etang|上午|下午))?"
_IOS = re.compile(rf"^\[{_DATE},?\s+{_TIME}\]\s?(.*)$")
_ANDROID = re.compile(rf"^{_DATE},?\s+{_TIME}\s?[-–]\s(.*)$")
_SAYS = re.compile(r"^(.{1,120}?)(?::\s|：\s?)(.*)$", re.S)
_NAMED = re.compile(r"^(?:WhatsApp Chat with |WhatsApp Chat - |Sembang WhatsApp dengan |与|與)?(.+?)(?:的 WhatsApp 聊天|的WhatsApp聊天|的 WhatsApp 對話)?$")
_PM = {"pm", "p.m.", "p.m", "ptg", "petang", "下午", "中午", "晚上"}


def read_export(file_name: str, data: bytes) -> tuple[str, str]:
    """The chat's name and its text, from a ``.txt`` or a ``.zip`` WhatsApp made. Media in the zip is not taken."""
    base = Path(str(file_name or "chat.txt").replace("\\", "/")).name[:200] or "chat.txt"
    if len(data) > MAX_FILE:
        raise WhatsAppError(f"The file is bigger than {MAX_FILE // 1024 // 1024} MB. Export the chat without media, then drop that file here.", 413)
    if base.lower().endswith(".zip") or data[:4] == b"PK\x03\x04":
        try:
            box = zipfile.ZipFile(io.BytesIO(data))
            texts = [i for i in box.infolist() if i.filename.lower().endswith(".txt") and not i.is_dir()]
        except zipfile.BadZipFile:
            raise WhatsAppError("This zip file cannot be opened. Export the chat again from WhatsApp, then drop that file here.") from None
        if not texts:
            raise WhatsAppError("There is no chat text in this zip. Export the chat again from WhatsApp, then drop that file here.")
        chosen = next((i for i in texts if Path(i.filename).name == "_chat.txt"), texts[0])
        if chosen.file_size > MAX_TEXT:
            raise WhatsAppError("The chat text in this zip is too big to read here.", 413)
        with box.open(chosen) as f:
            raw = f.read(MAX_TEXT + 1)
        if len(raw) > MAX_TEXT:
            raise WhatsAppError("The chat text in this zip is too big to read here.", 413)
        stem = base[:-4] if base.lower().endswith(".zip") else Path(chosen.filename).stem
        if Path(chosen.filename).name != "_chat.txt" and not base.lower().endswith(".zip"):
            stem = Path(chosen.filename).stem
    else:
        raw, stem = data, base.rsplit(".", 1)[0] if "." in base else base
    if raw[:2] in {b"\xff\xfe", b"\xfe\xff"}:
        text = raw.decode("utf-16", "replace")
    else:
        text = raw.decode("utf-8-sig", "replace")
    found = _NAMED.match(stem.strip())
    return _line(found.group(1) if found else stem, 120) or "Imported chat", text


def parse_export(text: str, zone: Any) -> tuple[list[dict[str, str]], str]:
    """Messages of an exported chat in the order of the file, with their time in UTC. And a note when a date could be read two ways.

    Day and month are told apart by the file itself: a first number above 12 means day first, a second above 12 month
    first. When no line tells, it is day first (as in Malaysia and Singapore), and the note says so.
    """
    heads: list[tuple[tuple[str, ...], str]] = []
    rest: list[list[str]] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.translate(_INVISIBLE).translate(_SPACES)
        found = _IOS.match(line) or _ANDROID.match(line)
        if found:
            heads.append((found.groups()[:8], found.group(9)))
            rest.append([])
        elif rest:
            rest[-1].append(raw.translate(_INVISIBLE))
    if not heads:
        return [], ""
    firsts = [(int(g[0]), int(g[1])) for g, _ in heads if len(g[0]) <= 2]
    day_first = any(a > 12 for a, _ in firsts) or not any(b > 12 for _, b in firsts)
    unsure = bool(firsts) and not any(a > 12 or b > 12 for a, b in firsts)
    out: list[dict[str, str]] = []
    for (groups, said), more in zip(heads, rest, strict=True):
        at = _when(groups, day_first, zone)
        who_says = _SAYS.match(said)
        if at is None or who_says is None:
            continue  # a line from WhatsApp itself: who joined, that the chat is encrypted
        body = "\n".join([who_says.group(2), *more]).rstrip()
        out.append({"sent_at": at, "who": _line(who_says.group(1), 120), "text": body})
    note = "Every date in this file could be read two ways. They were read as day, then month." if unsure and out else ""
    return out, note


def _when(g: tuple[str, ...], day_first: bool, zone: Any) -> str | None:
    a, b, c, before, hour, minute, second, after = g
    if len(a) == 4:
        year, month, day = int(a), int(b), int(c)
    else:
        day, month = (int(a), int(b)) if day_first else (int(b), int(a))
        year = int(c) + (2000 if len(c) <= 2 else 0)
    h, mark = int(hour), (before or after or "").lower().replace(" ", "")
    if mark:
        if not 1 <= h <= 12:
            return None
        h = h % 12 + (12 if mark in _PM else 0)
    try:
        local = datetime(year, month, day, h, int(minute), int(second or 0), tzinfo=zone)
    except ValueError:
        return None
    return local.astimezone(timezone.utc).isoformat(timespec="seconds")


# -- one per company, and the worker ---------------------------------------------------------------

_root: Path | None = None
_vault_in: Any = None
_http_in: Callable[[], httpx.Client] | None = None
_open: dict[Path, WhatsApp] = {}
_guard = threading.Lock()
_wake = threading.Event()
_stop = threading.Event()
_worker: threading.Thread | None = None


def configure(data_dir: Path, *, vault: Any = None, http: Callable[[], httpx.Client] | None = None) -> None:
    global _root, _vault_in, _http_in
    with _guard:
        _root, _vault_in, _http_in = Path(data_dir), vault, http
        _open.clear()


def current() -> WhatsApp:
    """The WhatsApp of the company that is open now."""
    if _root is None:
        raise WhatsAppError(NOT_ON, 404)
    folder = companies.folder(_root, companies.current())
    with _guard:
        if folder not in _open:
            _open[folder] = WhatsApp(folder, _vault_in, _http_in)
        return _open[folder]


def wake() -> None:
    _wake.set()


def start() -> None:
    """One worker for the program: it reads what came, then fetches the files. Also what was left before a restart."""
    global _worker
    with _guard:
        if _worker is not None and _worker.is_alive():
            return
        _stop.clear()
        _worker = threading.Thread(target=_work, daemon=True, name="crew-whatsapp")
        _worker.start()
    _wake.set()


def stop() -> None:
    """The worker ends after what it is doing. What is not read yet stays on the disk for the next start."""
    _stop.set()
    _wake.set()
    if _worker is not None:
        _worker.join(10)


def _work() -> None:
    while not _stop.is_set():
        _wake.wait(60)
        _wake.clear()
        if _stop.is_set() or not on():
            continue
        try:
            here = current()
            here.drain()
            here.fetch_waiting()
        except (WhatsAppError, OSError, sqlite3.Error, ValueError) as exc:
            log.warning("whatsapp worker: %s", type(exc).__name__)
