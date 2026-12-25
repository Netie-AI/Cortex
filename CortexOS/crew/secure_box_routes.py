"""HTTP routes of the secure box, prefix ``/crew/secure-box``. Customer mode only.

The answer of the person goes through the one route here, never through the chat. The body is read once, handed on and dropped:
it is not logged, not stored, not put in an address and not sent back.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from CortexOS.crew import computers, secure_box
from CortexOS.crew.activity_routes import customer_gate, json_object
from CortexOS.crew.computers import ComputerError
from CortexOS.crew.computers_routes import _tell
from CortexOS.crew.mail_routes import hand
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.netie_routes import person
from CortexOS.crew.secure_box import SecureError
from CortexOS.crew.vault_client import VaultProblem

_WAKE = {
    "ready": "The person answered request {id} in the secure box. Fill it in now with computer_do {{do: 'fill', ref, secret: 'req:{id}'}}.",
    "saved": "The person answered request {id} in the secure box. Fill it in now with computer_do {{do: 'fill', ref, secret: 'req:{id}'}}.",
    "saved_key": "The person saved the key of request {id} in OpenVault. It is for server code and is never typed into a page.",
    "cancelled": "refused, because the person cancelled",
    "taken_over": "The person took over the computer to sign in. Wait until it is given back.",
}


def _me() -> Person:
    return person()


def _writer() -> Person:
    who = person()
    if who.role == "viewer":
        raise HTTPException(403, "You can look here but not change anything. Ask an owner if you need to.")
    return who


def build_secure_box_router(crew: Any) -> APIRouter:
    secure_box.configure(crew.settings.data_dir)
    router = APIRouter(prefix="/crew/secure-box", dependencies=[Depends(customer_gate)])

    @router.get("/requests")
    def requests(space: str = "", who: Person = Depends(_me)) -> dict[str, Any]:
        mine = secure_box.current().listing(who, space)
        vault = secure_box.vault_view() if mine else {"state": "ok", "text": ""}
        return {"requests": [secure_box.view(r, vault) for r in mine]}

    @router.post("/requests/{request_id}/answer")
    async def answer(request_id: str, request: Request, who: Person = Depends(_writer)) -> dict[str, Any]:
        hand(request)  # a press by a person on this page
        body = await json_object(request)
        fields = body.get("fields")
        action = str(body.get("action") or "")
        body.clear()
        fields = fields if isinstance(fields, dict) else {}
        box = secure_box.current()

        def take(req: secure_box.Request) -> None:
            computers.current().take(req.box, who)

        try:
            req, state = await run_in_threadpool(box.answer, request_id, who, action, fields, on_take=take)
        except SecureError as exc:
            raise HTTPException(exc.code, str(exc)) from None
        except VaultProblem as exc:
            raise HTTPException(exc.code, str(exc)) from None
        except ComputerError as exc:
            raise HTTPException(exc.code, str(exc)) from None
        finally:
            fields.clear()
        key = "saved_key" if req.kind == "api_key" and state == "saved" else "ready" if state == "filled" else state
        await _tell(crew, req.space, _WAKE[key].format(id=req.id), "Answered in the secure box.", who)
        return {"state": state, "request_id": req.id}

    @router.post("/forget")
    async def forget(request: Request, who: Person = Depends(_writer)) -> dict[str, Any]:
        hand(request)
        body = await json_object(request)
        site = secure_box.normal_host(body.get("site"))
        name = str(body.get("box") or "")
        if not site or not name:
            raise HTTPException(422, "Say which computer and which site.")

        def go() -> None:
            book = computers.current()
            book.seen_job(name, who)
            book.wire(name).json("POST", "/forget", {"site": site}, wait=30)

        try:
            await run_in_threadpool(go)
        except ComputerError as exc:
            raise HTTPException(exc.code, str(exc)) from None
        return {"ok": True, "site": site}

    return router
