"""HTTP routes of the page that checks. Prefix ``/crew/check``, customer mode only.

Nothing here approves: there is no route that says yes to a thing. ``shown`` stands before every route of the app and only
stops: when a press says which look it belongs to, and the thing is not that any more, the press is refused. ``said`` writes
down what somebody answered, after the thing's own route has done it, and can hand their words to the helper as their message.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.requests import HTTPConnection

from CortexOS.crew import activity, bots, business_ask, check, check_kinds, check_proof
from CortexOS.crew.activity_routes import customer_gate, json_object
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.netie_routes import may_know, person

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

_NUMBER = frozenset({"version", "change", "send"})
_SENDS = frozenset({"POST", "PATCH", "PUT", "DELETE", "GET"})
WORDS = 1000


def stands_before(crew: CrewApp) -> Callable[[HTTPConnection], Any]:
    """For every route of the app: a press from the page that checks counts only for what was on it."""

    async def shown(connection: HTTPConnection) -> None:
        if connection.scope["type"] != "http":  # an open line (a socket) has a door of its own, and is no press
            return
        request = Request(connection.scope)
        said = request.headers.get(check.SHOWN)
        if said is None or not bots.customer_mode() or request.method not in _SENDS:
            return
        from CortexOS.crew.mail_routes import hand, hand_to_stop

        if said.startswith("yes "):
            hand(request)  # this person, on this page, for this company, and no helper moves a mouse
        else:
            hand_to_stop(request)
        path = request.url.path.removeprefix("/crew")
        why = await run_in_threadpool(check.refused, check.At(crew, person()), said, path)
        if why:
            raise HTTPException(409, why, headers={"x-crew-why": "changed" if why == check.CHANGED else "over"})

    return shown


def _came(given: Any) -> dict[str, Any]:
    """What the thing's own route answered, as far as it is needed to take a yes back. Only numbers and names of ours."""
    given = given if isinstance(given, Mapping) else {}
    out: dict[str, Any] = {k: given[k] for k in _NUMBER if type(given.get(k)) is int and abs(given[k]) < 2**62}
    if isinstance(given.get("group"), str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", given["group"]):
        out["group"] = given["group"]
    if isinstance(given.get("path"), str) and re.fullmatch(r"(?:/[A-Za-z0-9_-]{1,64}){1,6}", given["path"]):
        out["path"] = given["path"]
    for key in ("history_ids", "moves"):
        if isinstance(given.get(key), list) and all(type(x) is int for x in given[key]):
            out[key] = given[key][:200]
    return out


def build_check_router(crew: CrewApp, *, figures: Callable[[], Mapping[str, Any] | None] | None = None) -> APIRouter:
    router = APIRouter(prefix="/crew/check", dependencies=[Depends(customer_gate)])
    business_ask.HEARD[:] = [h for h in business_ask.HEARD if h is not check_proof.heard] + [check_proof.heard]

    def here(me: Person, **how: Any) -> check.At:
        return check.At(crew, me, figures or (lambda: None), **how)

    @router.get("/one")
    def one(ref: str, me: Person = Depends(person)) -> dict[str, Any]:
        """Everything about one thing, for somebody who looks at it now."""
        at = here(me, looks=True, deep=True)
        look = check.one(at, ref)
        if look["state"] == check.WAITING and not check.may(at, look):
            look.update(yes=None, no=None, change=None, choices=None, cannot="Only an owner can answer this.")
            look["seal"] = check.seal(look)
        return look

    @router.get("/still")
    def still(ref: str, seal: str = "", me: Person = Depends(person)) -> dict[str, Any]:
        """Whether it is still what is on the screen. Asked while somebody reads."""
        look = check.one(here(me), ref)
        return {"same": look["state"] == check.WAITING and look["seal"] == seal, "state": look["state"], "over": look.get("over", "")}

    @router.get("/together")
    def together(refs: str, me: Person = Depends(person)) -> dict[str, Any]:
        """Several, in short, for one yes to all of them: only those that may go together, each with its own seal."""
        wanted = list(dict.fromkeys(r for r in refs.split(",") if r))
        if len(wanted) > check.MOST_TOGETHER:
            raise HTTPException(422, f"At most {check.MOST_TOGETHER} go together. The rest comes after them.")
        at, out = here(me), []
        for ref in wanted:
            look = check.one(at, ref)
            if look["state"] != check.WAITING:
                out.append({"ref": ref, "state": look["state"], "why": look["over"]})
                continue
            why = look["alone"] or look["stop"] or look["cannot"] or ("" if look["yes"] and check.may(at, look) else "There is no yes for it here.")
            out.append({k: look[k] for k in ("ref", "kind", "state", "say", "brief", "who", "at", "seal", "yes")} | {"why": why})
        return {"items": out, "most": check.MOST_TOGETHER}

    @router.get("/more")
    def more(me: Person = Depends(person)) -> dict[str, Any]:
        """For Home's list: what waited on its own page only."""
        return check_kinds.more(here(me))

    @router.post("/said", status_code=201)
    async def said(request: Request, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        """Write down what was answered, once the thing's own route has done it. ``tell`` gives the words to the helper as this person's message."""
        from CortexOS.crew.mail_routes import hand

        hand(request)
        me = person()
        ref, answer, words = str(body.get("ref") or ""), str(body.get("answer") or ""), " ".join(str(body.get("words") or "").split())
        if answer not in {"yes", "no", "changed", "answered"} or len(words) > WORDS:
            raise HTTPException(422, f"Say yes or no, with at most {WORDS} letters beside it.")
        look = await run_in_threadpool(check.one, here(me), ref)
        if look["state"] == check.WAITING and answer != "changed" and not _partly(body, look):
            raise HTTPException(409, "It still waits, so there is nothing to write down.")
        if not check.REF.fullmatch(ref) or look.get("broke"):
            raise HTTPException(404, check.NOT_HERE)
        kind = ref.partition("/")[0]
        number = check_proof.book().said(me.id, ref, kind, str(body.get("say") or "")[:300], answer, words, str(body.get("next") or ""), _came(body.get("came")))
        told = ""
        if body.get("tell") is True and words:
            told = await _tell(str(body.get("who") or ""), str(body.get("say") or "")[:200], answer, words)
        activity.record(me.name, "checked one by one", kind, "ok", {"answer": answer, "words": bool(words), "told": bool(told)})  # never what it was about
        row = check_proof.book().one(number, me.id)
        way = await run_in_threadpool(check_kinds.back, here(me), row) if row else {}
        return {"id": number, "told": told, "back": bool(way.get("call"))}

    def _partly(body: Mapping[str, Any], look: Mapping[str, Any]) -> bool:
        """Some rows were ticked and got their yes; the others still wait."""
        return body.get("partly") is True and bool(look.get("yes") and look["yes"].get("pick"))

    async def _tell(who: str, say: str, answer: str, words: str) -> str:
        """The person's own words, as their next message in the helper's chat. Gives the helper's name, or nothing."""
        space = check_proof.space_of(crew, who)
        if not space or not may_know(crew.store, space):
            return ""
        text = f'About "{say}": ' + (f"I left it out. Do it again, but like this: {words}" if answer == "changed" else f"no. {words}")
        got = await crew.runtime.on_user_message(space, text, to_agent=crew.runtime.ensure_manager(space))
        return "" if got.get("error") else check.name(who)

    @router.get("/said")
    def all_said(since: str = "", me: Person = Depends(person)) -> dict[str, Any]:
        """What this person said here, newest first. Nobody else gets it."""
        return {"items": [{k: r[k] for k in ("id", "at", "ref", "kind", "say", "answer", "words", "next", "state")} for r in check_proof.book().since(me.id, since)]}

    def _said(number: int, me: Person) -> dict[str, Any]:
        row = check_proof.book().one(number, me.id)
        if row is None:
            raise HTTPException(404, check.NOT_HERE)
        return row

    @router.get("/said/{number}/back")
    def way_back(number: int, me: Person = Depends(person)) -> dict[str, Any]:
        """The call that takes it back, looked up now, or why there is none."""
        return {"call": None, "why": "", **check_kinds.back(here(me), _said(number, me))}

    @router.post("/said/{number}/back")
    def went_back(number: int, me: Person = Depends(person)) -> dict[str, Any]:
        """It was taken back by its own route, so the list says so."""
        _said(number, me)
        check_proof.book().taken_back(number)
        return {"ok": True}

    return router
