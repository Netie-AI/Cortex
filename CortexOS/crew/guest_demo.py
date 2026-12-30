"""One-click guest demo sign-in. Off unless ``CREW_GUEST_DEMO_ENABLED`` is the digit 1.

Each click mints a unique viewer with Money and Activity off, pinned to an isolated demo
company folder. The guest flag is stored on the person and the session in ``signin.db``, so a
restart with the same data folder still confines that cookie. ``companies.Guard`` still refuses
a page drawn for another company; this layer also refuses billing, vault, people, keys, a
company switch, and signing every guest out at once.

``CREW_GUEST_DEMO_WHOLE=1`` is for a copy that holds nothing but a made-up company, such as the one a
jury opens. There the guest walks in as a member of that company and may try what ``TRIES`` lists:
say yes to a move, change its number, ask, start a job. Every other change is refused, so a new route
is closed until somebody adds it here. The switch is the owner's word that nothing real is in the copy.
"""

from __future__ import annotations

import os
import re
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.responses import Response

from CortexOS.crew import companies, signin

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Receive, Scope, Send

    from CortexOS.crew.server import CrewApp

FLAG = "CREW_GUEST_DEMO_ENABLED"
COMPANY_ENV = "CREW_GUEST_DEMO_COMPANY"
DEFAULT_COMPANY = "guest-demo"
GUEST_DOMAIN = "guest-demo.invalid"
GUEST_NAME = "Guest"
TTL_S = 2 * 3600
WHOLE = "CREW_GUEST_DEMO_WHOLE"
#: With nobody about for this long, the made-up factory starts again for the next guest.
QUIET_S = 30 * 60
NOT_HERE = "The guest demo cannot do that. Everything you can press here is on made-up data."
CLOSED = "There is nothing with that id."

#: Billing, secrets, admin, live company switch, export, Care, people names. A guest never reaches these.
FORBIDDEN = (
    "/crew/billing",
    "/crew/bills",
    "/crew/vault",
    "/crew/signin/people",
    "/crew/signin/names",
    "/crew/signin/ai",
    "/crew/signin/links",
    "/crew/signin/require-two-step",
    "/crew/signin/out-everywhere",
    "/crew/company/space",
    "/crew/company/workspace",
    "/crew/company/numbers/template",
    "/crew/netie/limits",
    "/crew/data",
    "/crew/care",
    "/crew/keys",
    "/crew/tables/people",
    "/crew/when",
)
#: In a copy that is made up from end to end the figures, the bills and the rules are part of the show.
_SHOWN = frozenset({"/crew/billing", "/crew/bills", "/crew/when", "/crew/signin/names"})
#: And these stay shut there too, for looking as well: machines of the owner, doors to the outside, how it is built.
_SHUT = (
    "/crew/computers", "/crew/computer", "/crew/laptop", "/crew/connectors", "/crew/mcp", "/crew/providers",
    "/crew/appshell", "/crew/runtime", "/crew/freeroute", "/crew/signin/sso", "/crew/imports", "/crew/worktrees",
)  # fmt: skip
_ONE = r"[^/]+"
#: What a guest may change in a copy that is made up. Nothing that sends, uploads, deletes a record,
#: or sets the app up. ``netie/room`` takes a line for the visitor's own chat only: see ``netie_routes.write``.
TRIES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (method, re.compile("/crew/" + path))
    for method, path in (
        ("POST", "factory"),
        ("POST", "stock/moves"), ("POST", rf"stock/moves/{_ONE}/right"), ("POST", rf"stock/suggestions/{_ONE}"), ("POST", "stock/orders"), ("PATCH", rf"stock/orders/{_ONE}"),
        ("POST", rf"confirms/{_ONE}"), ("POST", rf"questions/{_ONE}/(?:answer|tell)"), ("POST", "check/said"), ("POST", rf"check/said/{_ONE}/back"),
        ("POST", "netie/(?:threads|step|room)"), ("POST", rf"netie/cards/{_ONE}/answer"), ("POST", rf"spaces/{_ONE}/messages"),
        ("POST", rf"bots/{_ONE}/(?:seen|good|next/go)"), ("PUT", rf"bots/{_ONE}/next"), ("POST", rf"runs/{_ONE}/cancel"),
        ("POST", "jobs"), ("POST", rf"jobs/{_ONE}/(?:start|stop|accept|again|change)"), ("PUT", rf"jobs/{_ONE}/steps"), ("POST", rf"jobs/{_ONE}/steps/{_ONE}/(?:again|pass|pick|stop|tell)"),
        ("POST", "company/(?:tasks|deals|notes)"), ("PATCH", rf"company/(?:tasks|deals|notes)/{_ONE}"), ("POST", rf"company/history/{_ONE}/undo"),
        ("POST", "mail/drafts"), ("PATCH", rf"mail/drafts/{_ONE}"), ("POST", rf"mail/drafts/{_ONE}/(?:away|back|choose|rewrite)"), ("POST", rf"mail/threads/{_ONE}/(?:seen|done|draft|checked)"),
        ("POST", "outputs/(?:deck|workbook|forecast)"), ("POST", rf"(?:tables|docs)/{_ONE}/answer"), ("POST", "billing/answer"),
        ("POST", "flows"), ("POST", rf"flows/runs/{_ONE}/{_ONE}"), ("PUT", "day"), ("POST", "links/page"), ("PUT", rf"bells/{_ONE}"),  # the last two only read
    )
)  # fmt: skip
_KEY_ROUTES = re.compile(r"/crew/gather/[^/]+/service(?:/.*)?")
_OWN = frozenset({"/crew/signin/out", "/crew/signin/me"})


def enabled() -> bool:
    """Off unless the value is the digit 1. A slip does not open the door."""
    return os.environ.get(FLAG, "").strip() == "1"


def whole() -> bool:
    """This copy holds only a made-up company. Off unless both switches are the digit 1."""
    return enabled() and os.environ.get(WHOLE, "").strip() == "1"


def _may_try(method: str, path: str) -> bool:
    under = any(path == root or path.startswith(root + "/") for root in _SHUT)
    if under or (_forbidden(path) and not any(path == root or path.startswith(root + "/") for root in _SHOWN)):
        return False
    return method in {"GET", "HEAD", "OPTIONS"} or any(m == method and p.fullmatch(path) for m, p in TRIES)


def company_id() -> str:
    said = os.environ.get(COMPANY_ENV, "").strip() or DEFAULT_COMPANY
    return said if companies.NAME.fullmatch(said) else ""


def is_guest_email(email: str) -> bool:
    return str(email or "").casefold().endswith("@" + GUEST_DOMAIN)


def is_guest(person: signin.Person | None) -> bool:
    """A guest is whoever ``signin.db`` marked, or any ``@guest-demo.invalid`` person."""
    if person is None:
        return False
    return bool(person.guest_demo) or is_guest_email(person.email)


def workspace(data_dir: Path, space_id: str) -> Path | None:
    """The dedicated demo folder, or nothing when this is not an isolated guest company.

    Never returns the live company's folder. ``companies.folder`` calls this first so a
    copy that holds one company still keeps the demo apart.
    """
    if not enabled() or whole() or not space_id or space_id != company_id():
        return None
    live = companies.first(data_dir) or companies.saved_space(data_dir)
    if live and live == space_id:
        return None
    own = Path(data_dir) / "companies" / space_id
    own.mkdir(parents=True, exist_ok=True)
    return own


def _forbidden(path: str) -> bool:
    return _KEY_ROUTES.fullmatch(path) is not None or any(
        path == root or path.startswith(root + "/") for root in FORBIDDEN
    )


def _live_space(data_dir: Path) -> str:
    return companies.first(data_dir) or companies.saved_space(data_dir) or companies.current()


def _sweep(store: signin.SigninStore) -> None:
    """Drop guest people and sessions that have outlived the short demo."""
    cutoff = signin._now() - TTL_S
    with store._db(write=True) as db:
        rows = db.execute(
            "SELECT id, email, guest_demo, created FROM people WHERE removed IS NULL"
        ).fetchall()
        stale = [
            str(r["id"])
            for r in rows
            if float(r["created"] or 0) < cutoff and (r["guest_demo"] or is_guest_email(str(r["email"] or "")))
        ]
        for person_id in stale:
            db.execute(
                "UPDATE people SET removed = COALESCE(removed, ?), password = '' WHERE id = ?",
                (signin._now(), person_id),
            )
            db.execute("DELETE FROM sessions WHERE person_id = ?", (person_id,))
            db.execute("DELETE FROM browsers WHERE person_id = ?", (person_id,))


def _guest_person(store: signin.SigninStore) -> signin.Person:
    _sweep(store)
    suffix = secrets.token_hex(8)
    email = f"guest-{suffix}@{GUEST_DOMAIN}"
    name = f"{GUEST_NAME} {suffix[:8]}"
    person = store._add(name, email, signin.MEMBER if whole() else signin.VIEWER, secrets.token_urlsafe(24) + " extra words")
    store.flag_guest(person.id, sees=whole())
    with store._db() as db:
        return store._person(db, store._one(db, person.id))


def _fresh(store: signin.SigninStore) -> None:
    """The first guest after a quiet while finds the made-up factory as it was at first. Two who come together share it."""
    from CortexOS.crew import factory_routes

    with store._db() as db:
        about = db.execute("SELECT 1 FROM sessions WHERE guest_demo = 1 AND seen > ? LIMIT 1", (signin._now() - QUIET_S,)).fetchone()
    if about is None:
        factory_routes.again("Netie")


def enter(store: signin.SigninStore, data_dir: Path) -> signin.Person:
    if not enabled():
        raise signin.SigninError(CLOSED, 404)
    if whole():
        _fresh(store)
        return _guest_person(store)
    space = company_id()
    if not space:
        raise signin.SigninError("The guest demo company is not a valid name.", 409)
    live = _live_space(data_dir)
    if live and live == space:
        raise signin.SigninError("The guest demo cannot use the live company.", 409)
    folder = workspace(data_dir, space)
    if folder is None:
        raise signin.SigninError("The guest demo cannot use the live company.", 409)
    from CortexOS.crew import company as company_mod

    record = company_mod.prepare(folder)
    company_mod.seed_demo(record)
    return _guest_person(store)


@contextmanager
def pinned(crew: CrewApp, space_id: str) -> Iterator[None]:
    """Open only the demo company for this request, then put the live one back."""
    from CortexOS.crew import company_app

    with companies.SWITCH:
        was = companies.current()
        if was != space_id:
            company_app.open_company(crew, space_id, chosen=False)
        try:
            yield
        finally:
            if companies.current() != was:
                if was:
                    company_app.open_company(crew, was, chosen=False)
                else:
                    os.environ.pop(companies.SPACE_ENV, None)
                    company_app.open_company(crew, "", chosen=False)


class GuestGuard:
    """Inside the sign-in gate: a guest never sees or changes a live company."""

    def __init__(self, app: ASGIApp, crew: CrewApp) -> None:
        self.app, self.crew = app, crew

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        person = signin.current()
        if not is_guest(person):
            await self.app(scope, receive, send)
            return
        path = str(scope["path"])
        if path in _OWN:
            await self.app(scope, receive, send)
            return
        if not enabled():
            await JSONResponse({"detail": CLOSED}, 404, headers={"Cache-Control": "no-store"})(
                scope, receive, send
            )
            return
        if whole():
            if not _may_try(str(scope["method"]), path):
                await JSONResponse({"detail": NOT_HERE}, 403, headers={"Cache-Control": "no-store"})(scope, receive, send)
                return
            await self.app(scope, receive, send)
            return
        if _forbidden(path):
            await JSONResponse(
                {"detail": "You can read here but not change anything. Ask an owner if you need to."},
                403,
                headers={"Cache-Control": "no-store"},
            )(scope, receive, send)
            return
        space = company_id()
        folder = workspace(self.crew.settings.data_dir, space) if space else None
        if not space or folder is None:
            await JSONResponse(
                {"detail": "The guest demo cannot use the live company."},
                409,
                headers={"Cache-Control": "no-store"},
            )(scope, receive, send)
            return
        sent = next((v.decode("latin-1") for k, v in scope.get("headers") or [] if k == b"x-netie-company"), None)
        if sent is not None and sent != space:
            await JSONResponse(
                {"detail": companies.MOVED}, 409, headers={"Cache-Control": "no-store"}
            )(scope, receive, send)
            return
        with pinned(self.crew, space):
            await self.app(scope, receive, send)


def build_router(store: signin.SigninStore, crew: CrewApp) -> APIRouter:
    router = APIRouter(prefix="/crew/signin")

    def _set(request: Request, response: Response, name: str, value: str, age: int) -> None:
        response.set_cookie(
            signin.cookie_name(request.scope, name),
            value,
            max_age=age,
            path="/",
            httponly=True,
            samesite="strict",
            secure=request.scope.get("scheme") == "https",
        )

    @router.post("/guest-demo")
    def guest_demo(request: Request) -> JSONResponse:
        try:
            person = enter(store, crew.settings.data_dir)
        except signin.SigninError as exc:
            raise HTTPException(exc.code, str(exc)) from None
        token, browser = store.open_session(
            person, signin.cookie(request.scope), know_browser=False, guest_demo=True
        )
        signin._record(person.name, "signed in as", "guest demo")
        response = JSONResponse({"name": person.name, "role": person.role, "guest_demo": True})
        _set(request, response, signin.COOKIE, token, min(signin.SESSION_S, TTL_S))
        if browser:
            _set(request, response, signin.BROWSER_COOKIE, browser, 365 * 86400)
        return response

    return router
