"""HTTP routes for mail, prefix ``/crew/mail``. Customer mode only.

``hand`` is the only place a :class:`mail.Hand` is made. It wants a request that this app's own page made in the
person's browser: same origin, the company the page was drawn for, and with sign-in on, somebody who may write.
The routes that send, or decide about a send, are the only ones that ask for it.
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from CortexOS.crew import bots, companies, company, mail, mail_read, pointer_hands, signin
from CortexOS.crew import llm as llm_mod
from CortexOS.crew.activity_routes import customer_gate, json_object
from CortexOS.crew.docs_text import DocError

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)
MODEL_WAIT_S = 120
#: Opened in the browser. Everything else is only ever downloaded.
SHOWS = {"image/png", "image/jpeg", "image/gif", "image/webp"}
_PLAIN = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cross-Origin-Resource-Policy": "same-origin"}


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except mail.MailError as exc:
        raise HTTPException(exc.code, str(exc)) from exc
    except company.CompanyError as exc:
        raise HTTPException(exc.code, str(exc)) from exc
    except DocError as exc:
        raise HTTPException(exc.code, str(exc)) from exc
    except bots.BotError as exc:
        raise HTTPException(422, str(exc)) from exc


def _person() -> Any:
    from CortexOS.crew.netie_routes import person

    return person()


def _owner() -> bool:
    """An owner, or the one person when nobody signs in."""
    return str(getattr(_person(), "role", "")) in {"", "owner"}


def hand(request: Request) -> mail.Hand:
    """The person at the page, or a refusal in plain words. Not while a helper's hands are on the mouse."""
    wait = pointer_hands.seconds_left()
    if wait > 0:
        raise HTTPException(409, f"Nothing was done. A helper is using the mouse and keyboard of this computer, so this press may not be yours. Press again in {int(wait) + 1} seconds.")
    return hand_to_stop(request)


def hand_to_stop(request: Request) -> mail.Hand:
    """The same, for taking something back: that is always allowed."""
    where = request.headers.get("sec-fetch-site", "")
    origin = request.headers.get("origin", "")
    own = where == "same-origin" if where else bool(origin) and urlsplit(origin).netloc == request.headers.get("host", "")
    if not own:
        raise HTTPException(403, "Only a person can send, with the button on the Mail page.")
    drawn_for = request.headers.get(companies.HEADER)
    if drawn_for is None or drawn_for != companies.current():
        raise HTTPException(409, companies.MOVED)
    who = _person()
    if str(getattr(who, "role", "")) == "viewer":
        raise HTTPException(403, "You can read here. Ask the owner if you should be able to send.")
    return mail.Hand(who.id, who.name, drawn_for)


def _file_headers(name: str, *, inline: bool = False) -> dict[str, str]:
    plain = re.sub(r'[^\x20-\x7e]|["\\]', "_", name)
    return {**_PLAIN, "Content-Disposition": f"{'inline' if inline else 'attachment'}; filename=\"{plain}\"; filename*=UTF-8''{quote(name, safe='')}", "Content-Security-Policy": "default-src 'none'; sandbox"}


_LEAVE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta name="referrer" content="no-referrer"><title>Open this address?</title><style>
:root { color-scheme: light dark; } body { max-width: 560px; margin: 14vh auto 0; padding: 0 24px; font: 15px/1.6 "Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif; color: #10201c; background: #fcfdfd; }
h1 { margin: 0 0 6px; font-size: 22px; } p { margin: 0 0 14px; } .to { padding: 12px 14px; border-radius: 8px; background: #e9f0ed; overflow-wrap: anywhere; } .to b { display: block; font-size: 17px; } a { display: inline-block; padding: 7px 16px; border-radius: 7px; background: #0d6b5c; color: #fff; font-weight: 600; text-decoration: none; }
@media (prefers-color-scheme: dark) { body { color: #e6efec; background: #111e1a; } .to { background: #1a2925; } a { background: #117564; } }
</style></head><body><h1>Open this address?</h1><p>This link was in a mail. Nothing has been opened yet.</p><p class="to"><b>%(host)s</b>%(url)s</p><p>%(note)s</p><p><a href="%(url)s" rel="noopener noreferrer nofollow">Open %(host)s</a></p></body></html>"""


def build_mail_router(crew: CrewApp, *, vault: Any = None, view: Any = None, gather: Any = None, docs: Any = None, work: bool | None = None) -> APIRouter:
    """``view`` gives the business figures, ``gather`` the Set up store, ``docs`` keeps a file. Each may be missing."""
    aio: list[asyncio.AbstractEventLoop] = []

    async def ready(request: Request) -> None:
        aio[:] = [asyncio.get_running_loop()]
        pointer_hands.know(request.headers.get("host", ""))

    router = APIRouter(prefix="/crew/mail", dependencies=[Depends(customer_gate), Depends(ready)])

    def model(system: str, user: str, most: int) -> str:
        if not aio or not aio[0].is_running():
            raise mail.MailError("No AI model is connected.", 503)
        try:
            route = llm_mod.resolve_route()
            call = crew.runtime._llm(route.model, [{"role": "system", "content": system}, {"role": "user", "content": user}], api_base=route.api_base, max_tokens=most, timeout=crew.settings.llm_timeout_s)
            return str(asyncio.run_coroutine_threadsafe(call, aio[0]).result(MODEL_WAIT_S).text)
        except (llm_mod.LLMError, TimeoutError) as exc:
            raise mail.MailError("The AI model did not answer.", 502) from exc

    def model_ready() -> bool | None:
        from CortexOS.crew.config import active_provider

        if getattr(crew, "runtime", None) is None or active_provider() is None:
            return None
        return bool(aio) and aio[0].is_running()

    mail.configure(crew.settings.data_dir, mail.Parts(model=model, model_ready=model_ready, vault=vault, view=view, gather=gather, docs=docs))
    here = mail.current
    if work if work is not None else bots.customer_mode():
        mail.start()

    def readers() -> dict[str, Any]:
        """Who can read the mail here, for the page to say before a mailbox is connected."""
        if not signin.enabled():
            return {"signin": False, "names": []}
        people = signin.SigninStore(crew.settings.data_dir).people()
        return {"signin": True, "names": [p["name"] for p in people if signin.may(p["role"], "GET", "/crew/mail/state")]}

    # Plain functions: FastAPI runs them in threads, so a slow mail server does not hold the app.

    @router.get("/state")
    def state() -> dict[str, Any]:
        with _plain_errors():
            now, who, owner = here(), _person(), _owner()
            got = now.state()
            for a in got["accounts"]:
                a["yours"] = now.manages(now._account(a["id"]), who.id, owner)
            return {**got, "readers": readers()}

    @router.get("/threads")
    def threads(q: str = "", kind: str = "", folder: int = 0, customer: str = "", done: bool | None = None, limit: int = 60, offset: int = 0) -> dict[str, Any]:
        with _plain_errors():
            return here().listed(q=q[:200], kind=kind, folder=folder, account=customer[:20], done=done, limit=limit, offset=offset)

    @router.get("/threads/{thread_id}")
    def thread(thread_id: str) -> dict[str, Any]:
        with _plain_errors():
            return here().thread(thread_id, _person().id)

    @router.post("/threads/{thread_id}/seen")
    def seen(thread_id: str) -> dict[str, bool]:
        with _plain_errors():
            here().seen(thread_id)
        return {"ok": True}

    @router.post("/threads/{thread_id}/done")
    def done(thread_id: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, bool]:
        with _plain_errors():
            here().done(thread_id, body.get("yes") is not False)
        return {"ok": True}

    @router.post("/threads/{thread_id}/move")
    def move(thread_id: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            return here().move_sender(thread_id, str(body.get("kind")), _person().name)

    @router.post("/threads/{thread_id}/customer")
    def customer(thread_id: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            return here().make_customer(thread_id, _person().name, str(body.get("account_id") or ""), str(body.get("name") or ""))

    @router.post("/threads/{thread_id}/checked")
    def checked(thread_id: str, body: dict[str, Any] = Depends(json_object), by: mail.Hand = Depends(hand)) -> dict[str, Any]:
        with _plain_errors():
            return here().checked(by, thread_id, body.get("seen"))

    @router.post("/threads/{thread_id}/draft")
    def prepare(thread_id: str) -> dict[str, Any]:
        with _plain_errors():
            made = here().prepare(thread_id, asked=True)
            return here().show(made["id"], _person().id) if made else {}

    # -- drafts

    @router.get("/drafts")
    def drafts() -> dict[str, Any]:
        with _plain_errors():
            return here().own_drafts()

    @router.post("/drafts")
    def new_draft(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            who = _person()
            return here().show(here().new_draft(body, who.name)["id"], who.id)

    @router.get("/drafts/{draft_id}")
    def draft(draft_id: str) -> dict[str, Any]:
        with _plain_errors():
            return here().show(draft_id, _person().id)

    @router.patch("/drafts/{draft_id}")
    def change(draft_id: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            who = _person()
            if not isinstance(body.get("version"), int):  # without it, an older window would write over a newer text
                raise mail.MailError("Say which version of the draft this changes.")
            return here().show(here().change_draft(draft_id, body["version"], body, who.name)["id"], who.id)

    @router.post("/drafts/{draft_id}/choose")
    def choose(draft_id: str, body: dict[str, Any] = Depends(json_object), by: mail.Hand = Depends(hand)) -> dict[str, Any]:
        """A decision is the person's, so it needs their hand like a send does."""
        with _plain_errors():
            return here().show(here().choose(draft_id, body.get("version"), body.get("ask"), body.get("option"), by.name)["id"], by.id)

    @router.post("/drafts/{draft_id}/rewrite")
    def rewrite(draft_id: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            who = _person()
            return here().show(here().rewrite(draft_id, body.get("version"), str(body.get("words") or ""), who.name)["id"], who.id)

    @router.post("/drafts/{draft_id}/file")
    async def attach(draft_id: str, request: Request, filename: str = "", version: int | None = None) -> dict[str, Any]:
        data = await _body(request, mail.MAX_FILES_BYTES, "That is too much for one mail. Most mail servers take 18 MB of files.")
        who = _person()
        kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
        kind = kind if re.fullmatch(r"[a-z]+/[a-z0-9.+-]{1,100}", kind) else ""

        def work_() -> dict[str, Any]:
            made = here().attach(draft_id, version, who.name, name=filename, kind=kind, data=data)
            return here().show(made["id"], who.id)

        with _plain_errors():
            return await asyncio.to_thread(work_)

    @router.post("/drafts/{draft_id}/made")
    def attach_made(draft_id: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            who = _person()
            return here().show(here().attach(draft_id, body.get("version"), who.name, file_id=str(body.get("file_id") or ""))["id"], who.id)

    @router.post("/drafts/{draft_id}/away")
    def away(draft_id: str) -> dict[str, Any]:
        with _plain_errors():
            return here().put_away(draft_id)

    @router.post("/drafts/{draft_id}/back")
    def back(draft_id: str) -> dict[str, Any]:
        with _plain_errors():
            return here().show(here().bring_back(draft_id)["id"], _person().id)

    @router.get("/drafts/{draft_id}/eml")
    def eml(draft_id: str) -> Response:
        """The draft as a file, for another mail program. ``X-Unsent`` opens it as one still to be sent."""
        with _plain_errors():
            made = here()._draft(draft_id)
            raw = made and here().build(made, here().exact(made))
        return Response(b"X-Unsent: 1\r\n" + raw, media_type="message/rfc822", headers=_file_headers("draft.eml"))

    # -- sending: the only routes that need a person's hand

    @router.post("/send")
    def send(body: dict[str, Any] = Depends(json_object), by: mail.Hand = Depends(hand)) -> dict[str, Any]:
        items = body.get("items")
        if not isinstance(items, list) or not 1 <= len(items) <= 50 or not all(isinstance(i, dict) for i in items):
            raise HTTPException(422, "Choose what to send, at most 50 at once.")
        at = str(body.get("at") or "")
        out = []
        for one in items:
            try:
                if len(items) > 1 and (why := here().alone(one.get("key"))):
                    raise mail.MailError(why, 409)
                out.append({"ok": True, "send": here().press(by, one.get("key"), one.get("seal"), at)})
            except mail.MailError as exc:
                if len(items) == 1:
                    raise HTTPException(exc.code, str(exc)) from exc
                out.append({"ok": False, "why": str(exc)})
        return {"items": out}

    @router.get("/sends/{send_id}")
    def one_send(send_id: str) -> dict[str, Any]:
        with _plain_errors():
            return here().sending(send_id)

    @router.post("/sends/{send_id}/undo")
    def undo(send_id: str, by: mail.Hand = Depends(hand_to_stop)) -> dict[str, Any]:
        with _plain_errors():
            return here().undo(by, send_id)

    @router.post("/sends/{send_id}/look")
    def look(send_id: str) -> dict[str, Any]:
        with _plain_errors():
            return here().look_in_sent(send_id)

    @router.post("/sends/{send_id}/not-sent")
    def not_sent(send_id: str, by: mail.Hand = Depends(hand)) -> dict[str, Any]:
        with _plain_errors():
            return here().give_up(by, send_id)

    # -- mailboxes and files

    @router.post("/accounts")
    def connect(body: dict[str, Any] = Depends(json_object), by: mail.Hand = Depends(hand)) -> dict[str, Any]:
        with _plain_errors():
            return here().connect(body, by.name, person_id=by.id, owner=_owner())

    @router.delete("/accounts/{account_id}")
    def disconnect(account_id: str, mails: bool = False, by: mail.Hand = Depends(hand)) -> dict[str, Any]:
        with _plain_errors():
            return here().disconnect(account_id, by.name, mails_too=mails, person_id=by.id, owner=_owner())

    @router.post("/sync")
    def sync(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        with _plain_errors():
            now = here()
            ids = [body["account_id"]] if body.get("account_id") else [a["id"] for a in now.accounts()]
            got = [now.sync(i, int(body.get("folder_id") or 0)) for i in ids]
            now.wake.set()
            return {"new": sum(g["new"] for g in got), "problems": [g["problem"] for g in got if g.get("problem")]}

    @router.post("/files")
    async def add_file(request: Request, filename: str = "") -> dict[str, Any]:
        data = await _body(request, mail.MAX_DROP, "This file is too big. The limit is 200 MB.")
        with _plain_errors():
            return await asyncio.to_thread(here().add_file, filename, data, _person().name)

    @router.get("/messages/{message_id}/view")
    def view_(message_id: str, pictures: bool = False) -> HTMLResponse:
        with _plain_errors():
            page = here().page(message_id, pictures)
        return HTMLResponse(page, headers={**_PLAIN, "Content-Security-Policy": mail_read.policy(pictures)})

    @router.get("/messages/{message_id}/link/{n}")
    def link(message_id: str, n: int) -> HTMLResponse:
        """Where a link goes, before it is opened. The mail itself never holds the address."""
        with _plain_errors():
            url = here().link(message_id, n)
        parts = urlsplit(url)
        note = "It is not a safe (https) address, so others on the way can read what you type there." if parts.scheme.lower() != "https" else ""
        if "xn--" in (parts.hostname or "") or not (parts.hostname or "").isascii():
            note = "Look closely: the name uses letters that can pass for others. " + note
        page = _LEAVE % {"host": html.escape(parts.hostname or ""), "url": html.escape(url), "note": html.escape(note)}
        return HTMLResponse(page, headers={**_PLAIN, "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"})

    @router.get("/messages/{message_id}/file/{n}")
    def file(message_id: str, n: str, show: bool = False) -> Response:
        with _plain_errors():
            name, kind, data = here().file(message_id, n)
        inline = show and kind in SHOWS
        return Response(data, media_type=kind if inline else "application/octet-stream", headers=_file_headers(name, inline=inline))

    @router.post("/messages/{message_id}/whole")
    def whole(message_id: str) -> dict[str, bool]:
        with _plain_errors():
            here().whole(message_id)
        return {"ok": True}

    @router.post("/messages/{message_id}/file/{n}/keep")
    def keep(message_id: str, n: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        """One press: a file from a mail goes to Set up, or to Docs."""
        with _plain_errors():
            name, kind, data = here().file(message_id, n)
            place = body.get("place")
            if place == "docs" and docs is not None:
                docs(name, kind, data, _person().name)
                return {"say": f"{name} is in Docs"}
            if place != "setup" or gather is None:
                raise mail.MailError("That place is not in this copy.", 404)
            store = gather()
            rows = store.setups()
            if not rows:
                raise mail.MailError("Open Set up once first, so the file has a place to go.", 409)
            from CortexOS.crew.gather import GatherError

            try:
                store.add_file(rows[0]["setup_id"], name, data, "mail")
            except GatherError as exc:
                raise mail.MailError(str(exc), exc.code) from exc
            return {"say": f"{name} is on the Set up page", "setup_id": rows[0]["setup_id"]}

    return router


async def _body(request: Request, most: int, said: str) -> bytes:
    out = bytearray()
    async for chunk in request.stream():
        out += chunk
        if len(out) > most:
            raise HTTPException(413, said)
    return bytes(out)
