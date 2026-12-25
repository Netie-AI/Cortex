"""The secure box: a helper asks for a login, a key or a code, the person types it in a card, and it is typed into the page.

The model never holds the value. What is kept, and where:

- A **request** (who asked, which person, which site, what for) lives in memory only and ends after 5 minutes.
- A value to be used **once** (``use_once``, every one-time code, every card number) lives in memory, tied to its request,
  until one fill or the end of the 5 minutes.
- A value to be **saved** goes to OpenVault through ``vault_client.put``, bound to the site; only ``ov:<id>`` stays here.
- A card security code is refused and never stored. An API key is saved for server code and never typed into a page.

Nothing here logs, returns or raises a value. The helper only ever gets ``sb_<random>``, ``filled`` or ``refused, because ...``.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import secrets
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from CortexOS.crew import vault_client

TTL_S = 300
KINDS = ("login", "password", "api_key", "otp", "card")
SAVE_AND_FILL, USE_ONCE, TAKE_OVER, CANCEL = "save_and_fill", "use_once", "take_over", "cancel"
ACTIONS = (SAVE_AND_FILL, USE_ONCE, TAKE_OVER, CANCEL)
MOST_OPEN = 5
MOST_VALUE = 4096
#: How OpenVault files it: a user name with a password is a website sign-in; one secret alone is "something else", held as key.
SERVICE = {"login": "website", "password": "other", "api_key": "other"}

#: name, label, masked. The first masked one named in PRIMARY is what ``fill`` types when no field is named.
FIELDS: dict[str, list[tuple[str, str, bool]]] = {
    "login": [("user", "Username or email", False), ("password", "Password", True)],
    "password": [("password", "Password", True)],
    "api_key": [("key", "API key", True)],
    "otp": [("code", "One-time code", True)],
    "card": [("number", "Card number", True), ("expiry", "Expiry (MM/YY)", False), ("name", "Name on the card", False)],
}
PRIMARY = {"login": "password", "password": "password", "api_key": "key", "otp": "code", "card": "number"}
BUTTONS: dict[str, list[str]] = {
    "login": [SAVE_AND_FILL, USE_ONCE, TAKE_OVER, CANCEL],
    "password": [SAVE_AND_FILL, USE_ONCE, TAKE_OVER, CANCEL],
    "api_key": [SAVE_AND_FILL, TAKE_OVER, CANCEL],
    "otp": [USE_ONCE, TAKE_OVER, CANCEL],
    "card": [USE_ONCE, TAKE_OVER, CANCEL],
}
#: Kept in memory only, whatever button was pressed.
MEMORY_ONLY = frozenset({"otp", "card"})
_CVV = frozenset({"cvv", "cvc", "csc", "cardcode", "cvv2", "cvc2", "securitycode", "cardsecuritycode"})
#: Sign-ins that only a person on the screen can do.
_PERSON_ONLY = ("accounts.google.com", "appleid.apple.com", "idmsa.apple.com", "appleid.cdn-apple.com")
_PERSON_ONLY_KINDS = frozenset({"apple", "google", "passkey", "captcha"})

NEEDS_PERSON = "refused, because this sign-in needs you on the screen. Ask the person to take over the computer."
REFUSED_CVV = "refused, because a card security code is never stored"
_REF = re.compile(r"[A-Za-z0-9_.:\-]{1,60}")
_LABEL = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")


class SecureError(ValueError):
    """One plain sentence, never with a value in it. ``code`` is the HTTP answer to give."""

    def __init__(self, text: str, code: int = 422) -> None:
        super().__init__(text)
        self.code = code


def normal_host(raw: Any) -> str:
    """A host name as Crew compares it: lower case, no scheme, port or path, punycode. Empty when it is no name."""
    text = str(raw or "").strip().lower()
    if "://" in text:
        text = urlsplit(text).hostname or ""
    elif any(c in text for c in "/?#@: "):
        return ""
    try:
        text = text.rstrip(".").encode("idna").decode("ascii")
    except UnicodeError:
        return ""
    labels = text.split(".")
    if len(text) > 253 or len(labels) < 2 or not all(_LABEL.fullmatch(p) for p in labels):
        return ""
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return text
    return ""


def needs_person(host: str, kind: str = "") -> bool:
    """Apple and Google sign-in, passkeys and captchas are not for a helper's hands."""
    return kind.lower() in _PERSON_ONLY_KINDS or any(host == h or host.endswith("." + h) for h in _PERSON_ONLY)


def _flat(name: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


@dataclass
class Request:
    id: str
    kind: str
    site: str
    helper: str  # as OpenVault knows it
    shown: str  # as the card says it
    person: str  # the one person who was asked; nobody else sees or answers it
    space: str
    box: str
    ref: str
    reason: str
    created: float
    expires: float
    state: str = "open"  # open, busy, ready, used, cancelled, taken_over
    ov: str = ""
    used: set[str] = field(default_factory=set)
    memory: dict[str, str] = field(default_factory=dict, repr=False)

    def __repr__(self) -> str:
        return f"<secure box request {self.id} {self.kind} {self.site} {self.state}>"


def _wipe(req: Request) -> None:
    for name in list(req.memory):
        req.memory[name] = ""
    req.memory.clear()


class Book:
    """Open requests, and the saved items that were bound to a helper, a person and a site."""

    def __init__(self, folder: Path | None = None) -> None:
        self.lock = threading.RLock()
        self.requests: dict[str, Request] = {}
        self.index_path = Path(folder) / "secure-box-saved.json" if folder else None
        self.saved: dict[str, dict[str, str]] = self._read()

    # -- the index of saved items: references and who may use them, never a value

    def _read(self) -> dict[str, dict[str, str]]:
        if self.index_path is None:
            return {}
        try:
            held = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {str(k): {str(a): str(b) for a, b in v.items()} for k, v in held.items() if isinstance(v, dict)} if isinstance(held, dict) else {}

    def _write(self) -> None:
        if self.index_path is None:
            return
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.index_path.with_name(f"{self.index_path.name}.{secrets.token_hex(4)}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(self.saved, out)
        os.replace(tmp, self.index_path)

    # -- requests

    def _sweep(self) -> None:
        now = time.time()
        for rid, req in list(self.requests.items()):
            if now >= req.expires:
                _wipe(req)
                if now >= req.expires + TTL_S:
                    del self.requests[rid]

    def new(self, *, kind: str, site: str, helper: str, shown: str, person: str, space: str, box: str, ref: str, reason: str) -> Request:
        with self.lock:
            self._sweep()
            now = time.time()
            mine = [r for r in self.requests.values() if r.space == space and r.helper == helper and r.state == "open" and now < r.expires]
            if len(mine) >= MOST_OPEN:
                raise SecureError("there are already five open requests; wait for the person to answer them", 429)
            req = Request(f"sb_{secrets.token_urlsafe(12)}", kind, site, helper, shown, person, space, box, ref, reason, now, now + TTL_S)
            self.requests[req.id] = req
            return req

    @staticmethod
    def _mine(req: Request, who: Any) -> bool:
        return bool(req.person) and req.person == who.id

    def listing(self, who: Any, space: str = "") -> list[Request]:
        with self.lock:
            self._sweep()
            now = time.time()
            return [r for r in self.requests.values() if r.state == "open" and now < r.expires and (not space or r.space == space) and self._mine(r, who)]

    def seen(self, rid: str, who: Any) -> Request:
        """The request of this person. Anyone else gets what a missing one gets."""
        with self.lock:
            self._sweep()
            req = self.requests.get(str(rid))
            if req is None or not self._mine(req, who):
                raise SecureError("There is no such request.", 404)
            return req

    def answer(self, rid: str, who: Any, action: str, fields: Mapping[str, Any], *, on_take: Callable[[Request], None] | None = None) -> tuple[Request, str]:
        """One answer, once. Gives the request and the state to tell the page. ``fields`` is read here and nowhere else."""
        if action not in ACTIONS:
            raise SecureError("Say what to do: save and fill, use once, take over, or cancel.")
        if any(_flat(n) in _CVV for n in fields):
            raise SecureError(REFUSED_CVV)
        with self.lock:
            req = self.seen(rid, who)
            if time.time() >= req.expires:
                raise SecureError("refused, because the request ran out. Ask the helper to ask again.", 410)
            if req.state != "open":
                raise SecureError("refused, because this request was answered already", 409)
            if action not in BUTTONS[req.kind]:
                raise SecureError(f"refused, because a {req.kind.replace('_', ' ')} request cannot be answered that way")
            values = self._values(req, fields) if action in {SAVE_AND_FILL, USE_ONCE} else {}
            req.state = "busy"  # nobody else answers while this one is on its way
        try:
            return req, self._do(req, action, values, on_take)
        finally:
            values.clear()
            with self.lock:
                if req.state == "busy":  # it did not go through, and nothing was kept: the person may try again
                    req.state = "open"

    @staticmethod
    def _values(req: Request, fields: Mapping[str, Any]) -> dict[str, str]:
        named = {n for n, _l, _m in FIELDS[req.kind]}
        if not fields or set(fields) - named:
            raise SecureError("Fill in the boxes of the card.")
        need = {"number"} if req.kind == "card" else named
        got: dict[str, str] = {}
        for name, value in fields.items():
            if not isinstance(value, str) or len(value) > MOST_VALUE:
                raise SecureError("Fill in the boxes of the card.")
            if value:
                got[name] = value
        if not need <= set(got):
            raise SecureError("Fill in the boxes of the card.")
        return got

    def _do(self, req: Request, action: str, values: dict[str, str], on_take: Callable[[Request], None] | None) -> str:
        if action == CANCEL:
            self._close(req, "cancelled")
            return "cancelled"
        if action == TAKE_OVER:
            if on_take is not None:
                on_take(req)
            self._close(req, "taken_over")
            return "taken_over"
        if action == SAVE_AND_FILL and req.kind not in MEMORY_ONLY:
            # No silent fallback: when OpenVault cannot keep it, nothing is kept and the person is told.
            held = values if req.kind == "login" else {"key": values[PRIMARY[req.kind]]}
            ref = vault_client.put(SERVICE[req.kind], f"{req.site} sign-in {req.id[3:9]}", {**held, "site": req.site}, helpers=[req.helper], untested=True)
            with self.lock:
                req.ov = ref
                req.state = "ready"
                if req.kind != "api_key":
                    self.saved[ref] = {"helper": req.helper, "person": req.person, "site": req.site, "kind": req.kind, "box": req.box}
                    self._write()
            return "saved"
        with self.lock:
            req.memory.update(values)
            req.state = "ready"
        return "filled"

    def _close(self, req: Request, state: str) -> None:
        with self.lock:
            req.state = state
            _wipe(req)

    # -- the fill

    def redeem(self, secret: str, *, helper: str, space: str, box: str, owner: str, name: str = "") -> tuple[str, str]:
        """``(value, site)``, once. ``secret`` is ``req:<id>`` or ``ov:<id>``. Raises :class:`SecureError` with the reason."""
        kind, _, ident = str(secret).partition(":")
        if kind == "req":
            return self._redeem_request(ident, helper, space, box, owner, name)
        if kind == "ov":
            return self._redeem_saved(f"ov:{ident}", helper, owner, name)
        raise SecureError("the secret must be req:<request id> or ov:<id>")

    @staticmethod
    def _field(kind: str, name: str) -> str:
        names = [n for n, _l, _m in FIELDS[kind]]
        pick = name or PRIMARY[kind]
        if pick not in names:
            raise SecureError(f"there is no box called {pick[:30]!r} here; the boxes are {', '.join(names)}")
        return pick

    def _redeem_request(self, rid: str, helper: str, space: str, box: str, owner: str, name: str) -> tuple[str, str]:
        with self.lock:
            self._sweep()
            req = self.requests.get(rid)
            if req is None or req.helper != helper or req.space != space:
                raise SecureError("there is no such request for you")
            if time.time() >= req.expires:
                raise SecureError("the request ran out")
            if req.state in {"cancelled", "taken_over"}:
                raise SecureError("the person cancelled" if req.state == "cancelled" else "the person took over the screen instead")
            if req.state == "used":
                raise SecureError("it was used already")
            if req.state != "ready":
                raise SecureError("the person has not answered yet")
            if req.kind == "api_key":
                raise SecureError("an API key is for server code and is never typed into a page")
            if owner != req.person or req.box != box:
                raise SecureError("this request was made for another person or computer")
            pick = self._field(req.kind, name)
            if pick in req.used:
                raise SecureError("it was used already")
            req.used.add(pick)  # spent before it is read: a second call finds it gone
            site, ref, held = req.site, req.ov, req.memory.pop(pick, "")
            if len(req.used) >= len(FIELDS[req.kind]) or (not ref and not req.memory):
                req.state = "used"
                _wipe(req)
        if ref:
            held = self._from_vault(ref, helper, site, pick, req.kind)
        if not held:
            raise SecureError("that box was left empty")
        return held, site

    def _redeem_saved(self, ref: str, helper: str, owner: str, name: str) -> tuple[str, str]:
        with self.lock:
            entry = self.saved.get(ref)
            if entry is None or entry["helper"] != helper or not owner or entry["person"] != owner:
                raise SecureError("there is nothing saved like that for you")
            site, kind = entry["site"], entry["kind"]
        pick = self._field(kind, name)
        return self._from_vault(ref, helper, site, pick, kind), site

    @staticmethod
    def _from_vault(ref: str, helper: str, site: str, name: str, kind: str) -> str:
        with vault_client.use(ref, helper, service=SERVICE[kind], why="filled a box on a page", site=site) as got:
            held = str(got.get(name if kind == "login" else "key") or "")
            bound = normal_host(got.get("site"))
        if bound != site:
            raise SecureError("the saved item is not bound to this site")
        return held


_BOOK = Book()


def configure(folder: Path) -> Book:
    global _BOOK
    _BOOK = Book(folder)
    return _BOOK


def current() -> Book:
    return _BOOK


def vault_view() -> dict[str, str]:
    """``{state: ok|locked|down, text}`` for the card."""
    got = vault_client.state()
    if got["ready"]:
        return {"state": "ok", "text": ""}
    down = got.get("why") in {"down", "far"}
    return {"state": "down" if down else "locked", "text": "OpenVault is not answering." if down else "OpenVault is locked. Unlock it on the Vault page."}


def view(req: Request, vault: Mapping[str, str]) -> dict[str, Any]:
    gone = vault["state"] != "ok"
    return {
        "request_id": req.id, "kind": req.kind, "site": req.site, "site_url": f"https://{req.site}", "helper": req.shown, "reason": req.reason,
        "fields": [{"name": n, "label": lab, "masked": m} for n, lab, m in FIELDS[req.kind]],
        "buttons": list(BUTTONS[req.kind]), "disabled": [b for b in BUTTONS[req.kind] if gone and b in {SAVE_AND_FILL, USE_ONCE}],
        "expires_at": int(req.expires), "vault": dict(vault),
    }
