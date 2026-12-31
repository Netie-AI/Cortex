"""The one way Crew reaches a saved secret: it asks OpenVault, on this machine, at the moment of use.

Crew keeps no key and no password. It keeps a reference (``ov:<id>``). The four calls every
part uses::

    ref = put("mail", "Office mail", {"user": ..., "password": ..., "host": ..., "port": 993})
    with use(ref, "mail") as fields:      # one use, written down by OpenVault, then dropped
        box.login(fields["user"], fields["password"])
    describe(ref)                         # label, last 4, who may use it, last used. Never a value.
    remove(ref)

``use`` names the part of Crew that is asking ("mail", "connections"). When a helper's tool is what set
it off, the runtime has said so in ``ASKING``, and OpenVault is asked for that helper instead: a
helper cannot borrow what a part was allowed. OpenVault hands the fields over only when that
name was allowed, for that service, until the date set. The part a service belongs to is allowed
when it is added (``PART_FOR``); a helper is allowed by a person on the Vault page.

There is no second store. OpenVault not running, locked, or not joined to this Crew raises
:class:`VaultLocked` with a sentence for the person. Nothing here is logged with a value, and
an error raised inside ``use`` that carries the secret is replaced by one that does not.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from CortexOS.crew import secret_mask, vault_state
from CortexOS.integrations import openvault_client

PREFIX = "ov:"
LINK_FILE_ENV = "CREW_VAULT_LINK_FILE"
APP_NAME = "Netie Crew"
TIMEOUT_S = 8.0
#: Adding and testing wait for the service itself to answer.
SLOW_S = 45.0
#: The part of Crew that is allowed to use a service from the moment it is added.
PART_FOR = {
    "mail": "mail", "hubspot": "connections", "stripe": "connections", "shopify": "connections",
    "airtable": "connections", "github": "connections", "oidc": "signin",
}
#: Netie itself: the company room and the private threads, as OpenVault knows them.
NETIE = "Netie"
#: The helper whose tool is running now, as :func:`helper_name` gives it. Empty for a person or a part.
ASKING: ContextVar[str] = ContextVar("crew_vault_asking", default="")
_ID = re.compile(r"[A-Za-z0-9_-]{6,80}")
_WHO = re.compile(r"\w[\w ._:@-]{0,79}")

OFF = "The vault is locked: it is not switched on for this copy of Netie. Ask whoever set Netie up to switch it on."
DOWN = "The vault is locked: the vault program is not running on this computer. Start it, then try again."
SEALED = "The vault is locked. Open the vault program and unlock it, then try again."
NOT_JOINED = "The vault is locked: this app is not joined to the vault yet. Join it on the Vault page."
FAR = "The vault is locked: the vault program has to run on this computer, and the setting points somewhere else."
OLD = "The vault is locked: the vault program is too old for the Vault page. Update it, then try again."


class VaultProblem(ValueError):
    """One plain sentence for the person, never with a secret in it. ``code`` is the HTTP answer to give."""

    def __init__(self, text: str, code: int = 422, why: str = "") -> None:
        super().__init__(text)
        self.code = code
        self.why = why


class VaultLocked(VaultProblem):
    """Nothing can be saved or used now. ``why`` is down, sealed, not_joined, far or old."""

    def __init__(self, text: str, why: str) -> None:
        super().__init__(text, 423, why)


def helper_name(name: str, space_id: str) -> str:
    """How OpenVault knows one helper: a name a person can read, and the id that makes it only this one."""
    plain = " ".join("".join(c if c.isalnum() or c in " ._-" else " " for c in str(name)).split())[:40]
    return f"{plain or 'helper'}:{str(space_id)[:12]}"


def asking_for(store: Any, space_id: str) -> str:
    """The helper that a job belongs to. The company room and the private threads are Netie."""
    from CortexOS.crew.bots import BotStore

    if BotStore(store).room_of(space_id):
        return NETIE
    return helper_name((store.get_space(space_id) or {}).get("title") or "", space_id)


class Fields(dict[str, Any]):
    """What was saved, for the length of one ``with``. Printing it shows names only."""

    def __repr__(self) -> str:
        return f"<vault fields: {', '.join(sorted(self))}>"

    __str__ = __repr__


# -- joined to OpenVault ------------------------------------------------------


_data_dir: Path | None = None
_lock = threading.Lock()


def configure(data_dir: Path) -> None:
    """Where the join is remembered. Without it, the Crew data folder."""
    global _data_dir
    _data_dir = Path(data_dir)


def _link_path() -> Path:
    named = os.environ.get(LINK_FILE_ENV, "").strip()
    if named:
        return Path(named)
    if _data_dir is not None:
        return _data_dir / "openvault-join.json"
    from CortexOS.crew.config import load_settings

    return load_settings().data_dir / "openvault-join.json"


def _link() -> dict[str, str]:
    try:
        held = json.loads(_link_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: str(v) for k, v in held.items()} if isinstance(held, dict) else {}


def _keep_link(held: Mapping[str, str]) -> None:
    """The join is this app's own pass to OpenVault, not a provider key. Its owner only, from the first byte."""
    path = _link_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump(dict(held), out)
    os.replace(tmp, path)


def joined() -> bool:
    """Whether this app was let in at some time. OpenVault may still be locked or away."""
    return bool(_link().get("token"))


def base_url() -> str:
    url = os.environ.get("CREW_OPENVAULT_URL", "").strip().rstrip("/") or openvault_client.openvault_base_url()
    if not openvault_client.is_loopback_url(url):
        raise VaultLocked(FAR, "far")
    return url


def _call(
    path: str, body: Mapping[str, Any] | None = None, *, token: str | None = None, timeout: float = TIMEOUT_S
) -> dict[str, Any]:
    """One request to OpenVault. Every way it can go wrong comes back as a sentence.

    Only POST: an id or a secret never sits in an address, so it cannot reach an access log.
    """
    if os.environ.get("CREW_OPENVAULT", "1") == "0":
        raise VaultLocked(OFF, "off")
    held = _link().get("token", "") if token is None else token
    if token is None and not held:
        _reach()
        raise VaultLocked(NOT_JOINED, "not_joined")
    headers = {"Authorization": f"Bearer {held}"} if held else {}
    code, data = openvault_client.request_json("POST", path, body=body or {}, headers=headers, timeout=timeout, base=base_url())
    data = data or {}
    if 200 <= code < 300:
        if path.startswith("/api/consumer/items/") or path.endswith("/poll"):
            vault_state.forget()  # a key came, went or changed: the next message must see it
        return data
    detail = data.get("detail")
    said = detail if isinstance(detail, dict) else {}
    kind = str(said.get("why") or "")
    if code == 0:
        raise VaultLocked(DOWN, "down")
    if kind == "sealed" or (code == 403 and "sealed" in str(detail)):
        raise VaultLocked(SEALED, "sealed")
    if code == 401:
        raise VaultLocked(NOT_JOINED, "not_joined")
    if code in {404, 405} and not kind:
        raise VaultLocked(OLD, "old")
    text = re.sub(r"^([^:]{1,40}):\w{1,12}(?= may not )", r"\1", str(said.get("text") or "The vault did not accept that."))
    raise VaultProblem(text, code if 400 <= code < 500 else 502, kind)


def _reach() -> None:
    code, _ = openvault_client.request_json("GET", "/api/healthz", timeout=2.0, base=base_url())
    if code == 0:
        raise VaultLocked(DOWN, "down")


def state() -> dict[str, Any]:
    """``{ready, why, text}``. Never raises, so a page can always say what is going on."""
    try:
        _call("/api/consumer/state", timeout=3.0)
    except VaultLocked as exc:
        return {"ready": False, "why": exc.why, "text": str(exc)}
    except VaultProblem as exc:
        return {"ready": False, "why": "down", "text": str(exc)}
    return {"ready": True, "why": "", "text": ""}


def join_start() -> dict[str, str]:
    """Ask OpenVault to let this app in. The person types ``code`` on OpenVault's own page."""
    got = _call("/api/local/grants", {"client_name": APP_NAME, "label": "netie-crew-vault", "scope": "vault"}, token="")
    if got.get("scope") != "vault":
        raise VaultLocked(OLD, "old")
    with _lock:
        _keep_link({**_link(), "asked": str(got["grant_id"]), "proof": str(got.get("poll_secret") or "")})
    return {"code": str(got["user_code"]), "open": str(got["approve_url"])}


def join_check() -> dict[str, Any]:
    """Has the person said yes on OpenVault's page? Then this app is joined."""
    with _lock:
        asked = _link().get("asked", "")
        if not _ID.fullmatch(asked):
            return {"joined": bool(_link().get("token")), "status": "none"}
        proof = _link().get("proof", "")  # says that we are the one who asked; any program here can read the id
        got = _call(f"/api/local/grants/{asked}/poll", {"poll_secret": proof} if proof else {}, token="")
        token, status = str(got.get("token") or ""), str(got.get("status") or "")
        if token:
            _keep_link({"token": token})
        elif status != "pending":
            held = _link()
            held.pop("asked", None)
            held.pop("proof", None)
            _keep_link(held)
    return {"joined": bool(token), "status": status}


# -- the four calls -----------------------------------------------------------


def _id(ref: Any) -> str:
    text = str(ref or "")
    if not text.startswith(PREFIX) or not _ID.fullmatch(text[len(PREFIX):]):
        raise VaultProblem("That is not something saved in the vault.", 404, "unknown")
    return text[len(PREFIX):]


def _who(name: Any) -> str:
    text = str(name or "").strip()
    if not _WHO.fullmatch(text):
        raise VaultProblem("Say who is asking for it.", 422, "who")
    return text


#: Fields that are no secret, and may well be in the name a person gives.
_SHOWN = frozenset({"user", "email", "address", "host", "port", "shop", "site", "url", "name", "region", "account"})


def _item(row: Mapping[str, Any]) -> dict[str, Any]:
    return {**{k: v for k, v in row.items() if k != "id"}, "ref": PREFIX + str(row.get("id") or "")}


def add(
    service: str, label: str, fields: Mapping[str, Any], *, helpers: Sequence[str] | None = None, untested: bool = False
) -> dict[str, Any]:
    """Save and test. Gives what :func:`describe` gives. A service that says no saves nothing."""
    allowed = [PART_FOR.get(service, service)] if helpers is None else [_who(h) for h in helpers]
    for name, value in fields.items():  # a name is shown in lists and in Activity, so the secret itself is no name
        if name not in _SHOWN and len(str(value)) >= 4:
            label = label.replace(str(value), "").strip()
    label = secret_mask.kept(label)
    body = {
        "service": service, "label": label, "fields": dict(fields), "untested": untested,
        "helpers": [{"helper": h, "until": None} for h in allowed],
    }
    return _item(_call("/api/consumer/items/add", body, timeout=SLOW_S)["item"])


def put(
    service: str, label: str, fields: Mapping[str, Any], *, helpers: Sequence[str] | None = None, untested: bool = False
) -> str:
    """Save ``fields`` in OpenVault and give back the reference to keep."""
    return str(add(service, label, fields, helpers=helpers, untested=untested)["ref"])


@contextmanager
def use(ref: str, consumer: str, *, service: str = "", why: str = "") -> Iterator[Fields]:
    """The saved fields, once, for the code in this ``with``. OpenVault writes the use down first."""
    who = ASKING.get() or _who(consumer)
    asked = _call(
        "/api/consumer/tickets",
        {"item": _id(ref), "helper": who, "service": service, "why": why[:120]},
    )
    got = _call("/api/consumer/tickets/redeem", {"ticket": asked["ticket"]})
    fields = Fields(got.pop("fields"))
    hidden = [str(v) for v in fields.values() if isinstance(v, str) and len(v) >= 6]
    try:
        yield fields
    except Exception as exc:
        # What a mail server or a web service sends back can hold what was sent to it.
        said = f"{exc!s} {exc!r}"
        if not isinstance(exc, VaultProblem) and any(v in said for v in _secret_values(fields, hidden)):
            raise VaultProblem("The service refused the sign-in. Its answer held the saved secret, so it is not shown.", 502) from None
        raise
    finally:
        fields.clear()


#: Fields that are not secret by themselves. A refusal may name them.
OPEN_FIELDS = frozenset({"user", "username", "email", "host", "port", "smtp_host", "smtp_port", "imap_host", "imap_port",
                         "shop", "base", "table", "owner", "site", "url"})


def _secret_values(fields: Mapping[str, Any], hidden: Sequence[str]) -> list[str]:
    open_values = {str(v) for k, v in fields.items() if k in OPEN_FIELDS}
    return [v for v in hidden if v not in open_values]


def describe(ref: str) -> dict[str, Any] | None:
    """What a page may show, or None when it is gone. Raises :class:`VaultLocked` when nobody can tell."""
    try:
        return _item(_call("/api/consumer/items/get", {"item": _id(ref)})["item"])
    except VaultLocked:
        raise
    except VaultProblem as exc:
        if exc.why == "unknown":
            return None
        raise


def remove(ref: str) -> bool:
    """Take it away: the saved secret is deleted, and nobody can use it any more. The log of uses stays."""
    try:
        _call("/api/consumer/items/remove", {"item": _id(ref)})
    except VaultLocked:
        raise
    except VaultProblem as exc:
        if exc.why == "unknown":
            return False
        raise
    return True


# -- the Vault page -----------------------------------------------------------


def services() -> list[dict[str, Any]]:
    return list(_call("/api/consumer/services")["services"])


def items() -> list[dict[str, Any]]:
    return [_item(r) for r in _call("/api/consumer/items")["items"]]


def uses(ref: str = "", limit: int = 100) -> list[dict[str, Any]]:
    body = {"item": _id(ref) if ref else "", "limit": int(limit)}
    return [
        {**{k: v for k, v in r.items() if k != "item_id"}, "ref": PREFIX + str(r.get("item_id") or "")}
        for r in _call("/api/consumer/uses", body)["uses"]
    ]


def test(ref: str) -> dict[str, Any]:
    return _item(_call("/api/consumer/items/test", {"item": _id(ref)}, timeout=SLOW_S)["item"])


def replace(ref: str, fields: Mapping[str, Any], *, untested: bool = False) -> dict[str, Any]:
    """A new secret under the same reference. Who may use it stays as it was."""
    body = {"item": _id(ref), "fields": dict(fields), "untested": untested}
    return _item(_call("/api/consumer/items/replace", body, timeout=SLOW_S)["item"])


def allow(ref: str, helper: str, until: str | None, *, service: str = "") -> dict[str, Any]:
    """Let ``helper`` use it for its service, until the day ``until`` (YYYY-MM-DD), or until taken away."""
    body = {"item": _id(ref), "helper": _who(helper), "until": until, "service": service}
    return _item(_call("/api/consumer/items/allow", body)["item"])


def disallow(ref: str, grant_id: str) -> dict[str, Any]:
    if not _ID.fullmatch(str(grant_id)):
        raise VaultProblem("That is not on the list any more.", 404, "unknown")
    return _item(_call("/api/consumer/items/disallow", {"item": _id(ref), "grant": str(grant_id)})["item"])


# -- for a part that keeps things by a name of its own ------------------------


class Named:
    """``put``, ``get`` and ``delete`` by name, for the connected services in Set up. Only references are kept here."""

    def __init__(self, data_dir: Path, consumer: str = "connections") -> None:
        self.path = Path(data_dir) / f"vault-{consumer}.json"
        self.consumer = consumer
        self._lock = threading.Lock()

    def shut(self) -> str:
        """Why nothing can be saved now, or nothing when it can."""
        return str(state()["text"])

    def _held(self) -> dict[str, str]:
        try:
            held = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        return {str(k): str(v) for k, v in held.items()}

    def _keep(self, name: str, ref: str) -> None:
        held = {**self._held(), name: ref}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({k: v for k, v in held.items() if v}, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def put_service(self, name: str, service: str, label: str, fields: Mapping[str, Any]) -> None:
        """Save it, or replace what this name had, so a person's choice of who may use it stays."""
        with self._lock:
            ref = self._held().get(name, "")
            if ref and describe(ref) is not None:
                replace(ref, fields, untested=True)
                return
            self._keep(name, put(service, label, fields, helpers=[self.consumer], untested=True))

    def put(self, name: str, value: str) -> None:
        self.put_service(name, "other", name, {"key": value})

    def get(self, name: str) -> str | None:
        ref = self._held().get(name)
        if not ref or describe(ref) is None:
            return None
        with use(ref, self.consumer, why="read the service again") as fields:
            return str(fields["key"])

    def delete(self, name: str) -> None:
        with self._lock:
            ref = self._held().get(name)
            if ref:
                remove(ref)
                self._keep(name, "")
