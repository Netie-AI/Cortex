"""The Vault page inside Crew. Prefix ``/crew/vault``, customer mode only, and only for an owner.

Crew talks to OpenVault, the browser talks to Crew. A secret goes one way: from the page, through
here, to OpenVault. No route here gives one back, and nothing here writes one down.

``install`` also puts ``Covered`` in front of the places where people write. A password, a key or a
card number that is pasted into a chat or a doc is covered in the request itself, before any
other code has seen it, and the answer says so in the header ``x-crew-covered``.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from CortexOS.crew import activity, bots, keys, secret_mask, signin, vault_client
from CortexOS.crew.activity_routes import PERSON, customer_gate, json_object

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Message, Receive, Scope, Send

    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

THIS_COMPUTER = "Sign-in is off, so the vault opens only on the computer Netie runs on. Turn sign-in on first."
#: Parts of Crew that use a saved thing themselves, and what a person calls them.
PARTS = {"mail": "Mail page", "connections": "Set up page", "cursor": "Coding jobs", vault_client.NETIE: "Netie"}


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except vault_client.VaultProblem as exc:
        raise HTTPException(exc.code, str(exc), {"x-crew-why": exc.why} if exc.why else None) from None


def _owner(request: Request) -> None:
    """The gate keeps others out when sign-in is on. This is a second lock, and the one for sign-in off."""
    if signin.enabled():
        person = signin.current()
        if person is None or person.role != signin.OWNER:
            raise HTTPException(403, "Only an owner can use the vault.", {"x-crew-why": "owner"})
        return
    from CortexOS.crew.care_routes import _here

    if not _here(request):
        raise HTTPException(403, THIS_COMPUTER, {"x-crew-why": "elsewhere"})
    if request.headers.get("sec-fetch-site", "same-origin") not in {"same-origin", "none"}:
        raise HTTPException(403, "Another website asked for this, so it was refused.")


def _note(action: str, subject: str, result: str = "ok") -> None:
    try:
        activity.record(PERSON, action, subject, result)
    except activity.ActivityError as exc:
        log.warning("the activity list was not written: %s", type(exc).__name__)


def build_vault_router(crew: CrewApp) -> APIRouter:
    router = APIRouter(prefix="/crew/vault", dependencies=[Depends(customer_gate), Depends(_owner)])
    vault_client.configure(crew.settings.data_dir)
    data = crew.settings.data_dir
    listed = bots.BotStore(crew.store)

    def helpers() -> list[dict[str, str]]:
        """Who can be allowed: the parts of the app, then the helpers. ``id`` is the name OpenVault knows."""
        parts = [{"id": k, "name": v} for k, v in PARTS.items()]
        own = [
            {"id": vault_client.helper_name(b["name"], b["id"]), "name": str(b["name"])} for b in listed.bots()
        ]
        return parts + own

    def named(item: dict[str, Any], known: dict[str, str]) -> dict[str, Any]:
        def name(who: str) -> str:
            return known.get(who) or who.split(":")[0]

        last = item.get("last_used")
        return {
            **{k: v for k, v in item.items() if k != "ref"},
            "id": str(item["ref"]).removeprefix(vault_client.PREFIX),
            "helpers": [{**h, "name": name(h["helper"])} for h in item.get("helpers") or []],
            "last_used": {"at": last["at"], "name": name(last.get("helper") or "")} if last else None,
        }

    def one(item: dict[str, Any]) -> dict[str, Any]:
        return {"item": named(item, {h["id"]: h["name"] for h in helpers()})}

    # Plain functions: OpenVault may take seconds to test a key, and FastAPI runs these in threads.
    @router.get("")
    def page() -> dict[str, Any]:
        state = vault_client.state()
        out: dict[str, Any] = {"state": state, "items": [], "services": [], "uses": [], "helpers": helpers(), "old_keys": keys.left_on_disk(data)}
        if not state["ready"]:
            return out
        known = {h["id"]: h["name"] for h in out["helpers"]}
        with _plain_errors():
            out["items"] = [named(i, known) for i in vault_client.items()]
            out["services"] = vault_client.services()
            out["uses"] = [
                {**{k: u[k] for k in ("at", "label", "result", "why")}, "name": known.get(u["helper"]) or u["helper"].split(":")[0]}
                for u in vault_client.uses(limit=40)
            ]
        return out

    @router.post("/add")
    def add(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        fields = body.get("fields")
        if not isinstance(fields, dict):
            raise HTTPException(422, "There is nothing to save.")
        service = str(body.get("service") or "")
        chosen = [str(h) for h in body.get("helpers") or []] if isinstance(body.get("helpers"), list) else None
        with _plain_errors():
            made = vault_client.add(service, str(body.get("label") or ""), fields, helpers=chosen, untested=body.get("untested") is True)
        _note("saved in the vault", made["label"])
        return one(made)

    @router.post("/join")
    def join() -> dict[str, str]:
        with _plain_errors():
            return vault_client.join_start()

    @router.post("/join/check")
    def join_check() -> dict[str, Any]:
        with _plain_errors():
            got = vault_client.join_check()
        if got["status"] == "ready":
            _note("joined the vault", "OpenVault")
        return got

    @router.post("/old-keys/move")
    def move_old() -> dict[str, Any]:
        with _plain_errors():
            if not vault_client.state()["ready"]:
                raise vault_client.VaultLocked(vault_client.state()["text"], "down")
            got = keys.move_to_vault(data)
        for name in got["moved"]:
            _note("moved into the vault", name)
        return got

    def ref(item_id: str) -> str:
        return vault_client.PREFIX + item_id

    @router.post("/{item_id}/test")
    def test(item_id: str) -> dict[str, Any]:
        with _plain_errors():
            got = vault_client.test(ref(item_id))
        said = got.pop("said", "")
        return {**one(got), "ok": got["tested"] == "ok", "said": said}

    @router.post("/{item_id}/replace")
    def replace(item_id: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        fields = body.get("fields")
        if not isinstance(fields, dict):
            raise HTTPException(422, "There is nothing to save.")
        with _plain_errors():
            got = vault_client.replace(ref(item_id), fields, untested=body.get("untested") is True)
        _note("replaced in the vault", got["label"])
        return one(got)

    @router.post("/{item_id}/allow")
    def allow(item_id: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        who = str(body.get("helper") or "")
        known = {h["id"]: h["name"] for h in helpers()}
        if who not in known:
            raise HTTPException(422, "Please choose a helper from the list.")
        with _plain_errors():
            got = vault_client.allow(ref(item_id), who, body.get("until") or None)
        _note("let a helper use from the vault", f"{known[who]}, {got['label']}")
        return one(got)

    @router.delete("/{item_id}/allow/{grant_id}")
    def disallow(item_id: str, grant_id: str) -> dict[str, Any]:
        with _plain_errors():
            got = vault_client.disallow(ref(item_id), grant_id)
        _note("stopped a helper's use from the vault", got["label"])
        return one(got)

    @router.delete("/{item_id}")
    def remove(item_id: str) -> dict[str, Any]:
        with _plain_errors():
            held = vault_client.describe(ref(item_id))
            if held is None or not vault_client.remove(ref(item_id)):
                raise HTTPException(404, "That is not in the vault any more.")
        _note("took away from the vault", held["label"])
        return {"removed": True}

    return router


# -- what people paste --------------------------------------------------------

#: Where people write to helpers and to each other. Not the vault, sign-in or a service's own key box, which take a
#: secret on purpose, and not mail: what a person sends to somebody is theirs to decide, and must go out as shown.
WRITTEN = re.compile(
    r"/crew/(?:spaces|netie|team|bots|docs|questions|plan|trail|import|imports)(?:/.*)?"
    r"|/crew/company(?!/(?:import|space)(?:/|$))(?:/.*)?"
)
MOST = 8_000_000


class Covered:
    """Covers a pasted secret in a JSON body before the app reads it."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        kind = next((v for k, v in scope.get("headers") or [] if k == b"content-type"), b"").split(b";")[0].strip().lower()
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"} or not scope["path"].startswith("/crew/"):
            await self.app(scope, receive, send)
            return
        noted = secret_mask.noting()  # what the stores cover, and what is in a file somebody adds

        async def told(message: Message) -> None:
            if noted and message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), (b"x-crew-covered", ", ".join(noted).encode())]}
            await send(message)

        if kind != b"application/json" or not WRITTEN.fullmatch(scope["path"]):
            await self.app(scope, receive, told)
            return
        raw, more = bytearray(), True
        while more and len(raw) <= MOST:
            message = await receive()
            if message["type"] != "http.request":
                return
            raw += message.get("body", b"")
            more = bool(message.get("more_body"))
        body, found = await run_in_threadpool(self._cover, bytes(raw)) if not more else (bytes(raw), ())
        sent = False

        async def again() -> Message:
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": body, "more_body": more}

        if found:
            noted += dict.fromkeys(found)
            headers = [(k, v) for k, v in scope["headers"] if k != b"content-length"]
            scope = {**scope, "headers": [*headers, (b"content-length", str(len(body)).encode())]}
        await self.app(scope, again, told)

    @staticmethod
    def _cover(raw: bytes) -> tuple[bytes, tuple[str, ...]]:
        try:
            value = json.loads(raw)
        except (ValueError, RecursionError):
            return raw, ()  # not JSON: the route says so in its own words
        done, found = secret_mask.mask_all(value)
        return (json.dumps(done).encode(), found) if found else (raw, ())


def install(app: FastAPI, crew: CrewApp) -> None:
    """Call it before ``signin_routes.install``, so the gate stays the outermost layer."""
    app.include_router(build_vault_router(crew))
    app.add_middleware(Covered)


