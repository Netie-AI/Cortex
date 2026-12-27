"""One-click guest demo sign-in. Off unless ``CREW_GUEST_DEMO_ENABLED`` is the digit 1.

Each click mints a unique viewer with Money and Activity off, pinned to an isolated demo
company folder. The guest flag is stored on the person and the session in ``signin.db``, so a
restart with the same data folder still confines that cookie. ``companies.Guard`` still refuses
a page drawn for another company; this layer also refuses billing, vault, people, keys, a
company switch, and signing every guest out at once.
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
_KEY_ROUTES = re.compile(r"/crew/gather/[^/]+/service(?:/.*)?")
_OWN = frozenset({"/crew/signin/out", "/crew/signin/me"})


def enabled() -> bool:
    """Off unless the value is the digit 1. A slip does not open the door."""
    return os.environ.get(FLAG, "").strip() == "1"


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
    if not enabled() or not space_id or space_id != company_id():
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
    person = store._add(name, email, signin.VIEWER, secrets.token_urlsafe(24) + " extra words")
    store.flag_guest(person.id)
    with store._db() as db:
        return store._person(db, store._one(db, person.id))


def enter(store: signin.SigninStore, data_dir: Path) -> signin.Person:
    if not enabled():
        raise signin.SigninError(CLOSED, 404)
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
