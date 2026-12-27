"""HTTP routes for WhatsApp in, prefix ``/crew/whatsapp``. Customer mode only, and only with ``CREW_CHANNELS=1``.

Two kinds of route:

- ``/hook`` is Meta's. It has no session: sign-in lets exactly this path through (``signin.HOOKS``), and the route
  itself is the lock. It answers 404 until a number is set up, 401 for a missing or wrong signature, and 200 as soon
  as a signed body is on the disk. The reading happens in the worker (``whatsapp_in.start``).
- Everything else is a person's. Who may read WhatsApp reads like Mail (a member or an owner); only an owner sets it up.

There is no route that sends. Nothing here writes to WhatsApp.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response

from CortexOS.crew import whatsapp_in
from CortexOS.crew.activity_routes import customer_gate, json_object
from CortexOS.crew.whatsapp_in import WhatsAppError

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)
OWNER_ONLY = "Only an owner can set up WhatsApp."


@contextmanager
def _plain() -> Iterator[None]:
    try:
        yield
    except WhatsAppError as exc:
        raise HTTPException(exc.code, str(exc)) from None


def _switched_on() -> None:
    if not whatsapp_in.on():
        raise HTTPException(404, "Not Found")


def _person() -> Any:
    from CortexOS.crew.netie_routes import person

    return person()


def _owner() -> Any:
    who = _person()
    if str(getattr(who, "role", "")) not in {"", "owner"}:
        raise HTTPException(403, OWNER_ONLY)
    return who


async def _raw(request: Request, most: int) -> bytes:
    """The body as it came, never more than ``most``. A body that says it is bigger is refused before it is read."""
    told = request.headers.get("content-length", "")
    if told.isdigit() and int(told) > most:
        raise HTTPException(413, "That is too much at once.")
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > most:
            raise HTTPException(413, "That is too much at once.")
    return bytes(raw)


def build_whatsapp_router(crew: CrewApp, *, vault: Any = None, http: Any = None) -> APIRouter:
    whatsapp_in.configure(crew.settings.data_dir, vault=vault, http=http)
    if whatsapp_in.on():
        whatsapp_in.start()  # what came before a restart is read now
    router = APIRouter(prefix="/crew/whatsapp", dependencies=[Depends(customer_gate), Depends(_switched_on)])

    # -- Meta's door

    @router.get("/hook")
    def handshake(request: Request) -> Response:
        q = request.query_params
        with _plain():
            said = whatsapp_in.current().handshake(q.get("hub.mode", ""), q.get("hub.verify_token", ""), q.get("hub.challenge", ""))
        return PlainTextResponse(said, headers={"Cache-Control": "no-store"})

    @router.post("/hook")
    async def hook(request: Request) -> Response:
        raw = await _raw(request, whatsapp_in.MAX_BODY)  # read, not parsed: the signature comes first
        here = whatsapp_in.current()
        with _plain():
            here.receive(raw, request.headers.get("x-hub-signature-256", ""))
        whatsapp_in.start()
        whatsapp_in.wake()
        return Response(status_code=200, headers={"Cache-Control": "no-store"})

    # -- set-up, for an owner

    def setup_view(request: Request) -> dict[str, Any]:
        here = whatsapp_in.current()
        made = here.setup()
        address = str(request.base_url).rstrip("/") + whatsapp_in.HOOK
        out: dict[str, Any] = {"status": here.status(), "address": address, "sends": False, "refused": here.counted("refused")}
        if made is not None:
            out |= {"phone_number_id": made.number_id, "token_ref": made.token_ref, "secret_ref": made.secret_ref, "verify_token": made.verify,
                    "tested_at": made.tested_at, "problem": made.problem, "name": made.name, "mode": made.mode}
        return out

    @router.get("/setup")
    def setup(request: Request) -> dict[str, Any]:
        with _plain():
            who = _person()
            view = setup_view(request)
            if str(getattr(who, "role", "")) not in {"", "owner"}:
                view.pop("verify_token", None)  # the key Meta knows the address by is an owner's
            return view

    @router.post("/setup")
    def save(request: Request, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        who = _owner()
        with _plain():
            whatsapp_in.current().save(body.get("phone_number_id"), body.get("token_ref"), body.get("secret_ref"), who.name)
            return setup_view(request)

    @router.post("/setup/test")
    def test(request: Request) -> dict[str, Any]:
        who = _owner()
        with _plain():
            whatsapp_in.current().test(who.name)
            return setup_view(request)

    @router.delete("/setup")
    def forget(request: Request) -> dict[str, Any]:
        who = _owner()
        with _plain():
            whatsapp_in.current().forget(who.name)
            return setup_view(request)

    # -- reading

    @router.get("/chats")
    def chats() -> dict[str, Any]:
        with _plain():
            here = whatsapp_in.current()
            return {"chats": here.chats(), "imports": here.imports(), "status": here.status()}

    @router.get("/chats/{chat}")
    def chat(chat: str) -> dict[str, Any]:
        with _plain():
            return whatsapp_in.current().chat(chat)

    @router.post("/messages/{message_id}/fetch")
    def fetch(message_id: int) -> dict[str, Any]:
        with _plain():
            return whatsapp_in.current().fetch(message_id)

    @router.get("/messages/{message_id}/file")
    def file(message_id: int) -> Response:
        from CortexOS.crew.mail_routes import _file_headers

        with _plain():
            path, kind, name = whatsapp_in.current().file(message_id)
        return FileResponse(path, media_type=kind or "application/octet-stream", headers=_file_headers(name, inline=kind in {"image/png", "image/jpeg", "image/webp"}))

    # -- an exported chat

    @router.post("/import")
    async def import_file(request: Request) -> dict[str, Any]:
        raw = await _raw(request, whatsapp_in.MAX_FILE)
        if not raw:
            raise HTTPException(422, "Choose an exported WhatsApp chat (.txt or .zip) first.")
        name = unquote(request.headers.get("x-file-name", "chat.txt"))[:200]
        with _plain():
            return whatsapp_in.current().import_file(name, raw, _person().name)

    return router
