"""Sign-in routes, and the few places the rest of Crew asks about people.

``install`` is the only wiring: it adds the routes and puts the gate in front of the whole
application. With sign-in off it adds no gate and only says that it is off.

The company's own AI key is not kept here. It is a key in OpenVault, added on the Vault page
and spent by OpenVault through FreeRoute like every other model call.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from CortexOS.crew import before_signin, guest_demo, signin, sso_oidc, vault_client
from CortexOS.crew.activity_routes import json_object

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

PAGE_HEADERS = {
    "Cache-Control": "no-cache",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; object-src 'none'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}
FILES = {"/signin": "signin.html", "/signin.css": "signin.css", "/signin.js": "signin.js", "/signin-app.js": "signin-app.js"}
MEDIA = {".html": "text/html", ".css": "text/css", ".js": "text/javascript"}


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except signin.SigninError as exc:
        headers = {"Retry-After": str(exc.wait)} if exc.wait else {}
        if exc.need:
            headers["X-Crew-Need"] = exc.need
        raise HTTPException(exc.code, str(exc), headers or None) from None


def _me() -> signin.Person:
    person = signin.current()
    if person is None:
        raise HTTPException(401, "Please sign in.")
    return person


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


def build_signin_router(store: signin.SigninStore) -> APIRouter:
    router = APIRouter(prefix="/crew/signin")

    def start(request: Request, person: signin.Person, *, known: bool = False) -> JSONResponse:
        """Signed in from here on. The token goes in the cookie and nowhere else."""
        token, browser = store.open_session(person, signin.cookie(request.scope), know_browser=not known)
        response = JSONResponse({"name": person.name, "role": person.role})
        _set(request, response, signin.COOKIE, token, signin.SESSION_S)
        if browser:
            _set(request, response, signin.BROWSER_COOKIE, browser, 365 * 86400)
        return response

    def gone(request: Request) -> JSONResponse:
        response = JSONResponse({"ok": True})
        _set(request, response, signin.COOKIE, "", 0)
        return response

    # Plain functions: FastAPI runs them in threads, so a password check does not hold the server.
    @router.get("/me")
    def me() -> dict[str, Any]:
        person = signin.current()
        who = {k: getattr(person, k) for k in ("id", "name", "email", "role", "money", "activity", "two_step", "must_enrol")} if person else None
        if who and person:
            if person.guest_demo and guest_demo.whole():
                who["guest"] = True  # the room of everyone is closed to them (netie_routes.write), so the page does not offer it
            who["two_step_required"] = store.two_step_required()
            who["recovery_left"] = store.recovery_left(person.id) if person.two_step else 0
        return {
            "needs_setup": person is None and store.needs_setup(),
            "person": who,
            "sso": sso_oidc.listed(),
            "guest_demo": guest_demo.enabled(),
            "made_up": guest_demo.whole(),
        }

    @router.get("/names")
    def names() -> dict[str, list[str]]:
        """Who has an account, by name only: for "Who does it". Nothing else about them."""
        _me()
        return {"names": sorted(p["name"] for p in store.people())}

    @router.post("/setup")
    def setup(request: Request, body: dict[str, Any] = Depends(json_object)) -> JSONResponse:
        with _plain_errors():
            person = store.setup(
                body.get("code"), body.get("name"), body.get("email"), body.get("password"), signin.place_of(request.scope)
            )
        signin._record(person.name, "became the owner of", "this Crew")
        return start(request, person)

    @router.post("/enter")
    def enter(request: Request, body: dict[str, Any] = Depends(json_object)) -> JSONResponse:
        with _plain_errors():
            person, known = store.enter(
                body.get("email"),
                body.get("password"),
                signin.place_of(request.scope),
                signin.cookie(request.scope, signin.BROWSER_COOKIE),
                body.get("code"),
            )
        signin._record(person.name, "signed in", "")
        return start(request, person, known=known)

    @router.post("/link")
    def link(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        """What a link is for. Whoever holds one may know the name on it."""
        with _plain_errors():
            row = store.read_link(body.get("token"))
        return {"reset": bool(row["person_id"]), "role": row["role"], "name": row["name"] or "", "email": row["email"] or ""}

    @router.post("/join")
    def join(request: Request, body: dict[str, Any] = Depends(json_object)) -> JSONResponse:
        with _plain_errors():
            person, reset = store.join(body.get("token"), body.get("name"), body.get("email"), body.get("password"))
        signin._record(person.name, "set a new password" if reset else "joined as", "" if reset else person.role)
        if person.two_step:  # a link is one step only, so the code is still asked for
            return JSONResponse({"name": person.name, "sign_in": True})
        return start(request, person)

    @router.post("/out")
    def out(request: Request) -> JSONResponse:
        store.close_session(_me().session)
        return gone(request)

    @router.post("/out-everywhere")
    def out_everywhere(request: Request) -> JSONResponse:
        person = _me()
        store.sign_out_everywhere(person.id)
        signin._record(person.name, "signed out everywhere", "")
        return gone(request)

    @router.post("/password")
    def password(request: Request, body: dict[str, Any] = Depends(json_object)) -> JSONResponse:
        person = _me()
        with _plain_errors():
            store.change_password(person, body.get("old"), body.get("new"))
        signin._record(person.name, "changed their password", "")
        return start(request, person)

    # -- 2-step sign-in, your own -------------------------------------------

    @router.post("/two-step/start")
    def two_step_start(body: dict[str, Any] = Depends(json_object)) -> dict[str, str]:
        with _plain_errors():
            return store.two_step_start(_me(), body.get("password"))

    @router.post("/two-step/confirm")
    def two_step_confirm(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        person = _me()
        with _plain_errors():
            codes = store.two_step_confirm(person, body.get("code"))
        signin._record(person.name, "switched on 2-step sign-in", "")
        return {"codes": codes}

    @router.post("/two-step/codes")
    def two_step_codes(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        person = _me()
        with _plain_errors():
            codes = store.recovery_again(person, body.get("password"), body.get("code"))
        signin._record(person.name, "made new recovery codes", "")
        return {"codes": codes}

    @router.post("/two-step/off")
    def two_step_off(body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        person = _me()
        with _plain_errors():
            store.two_step_off(person, body.get("password"), body.get("code"))
        signin._record(person.name, "switched off 2-step sign-in", "")
        return {"ok": True}

    # -- owners only from here on. The gate holds the list; this is a second lock. --

    def owner() -> signin.Person:
        person = _me()
        if person.role != signin.OWNER:
            raise HTTPException(403, "Only an owner can do this.")
        return person

    @router.get("/people")
    def people(_: signin.Person = Depends(owner)) -> dict[str, Any]:
        return {"people": store.people(), "links": store.links(), "two_step_required": store.two_step_required()}

    @router.patch("/people/{person_id}")
    def change(
        person_id: str, body: dict[str, Any] = Depends(json_object), by: signin.Person = Depends(owner)
    ) -> dict[str, Any]:
        with _plain_errors():
            if "role" in body:
                made = store.set_role(person_id, body.get("role"))
                signin._record(by.name, f"made {made['role']}", made["name"])
                if "money" not in body and "activity" not in body:
                    return made  # rights sent along with a role are kept too, never dropped without a word
            made = store.set_rights(person_id, body.get("money"), body.get("activity"))
        for key, what in (("money", "Money"), ("activity", "Activity log")):
            if key in body:
                signin._record(by.name, f"switched {what} {'on' if made[key] else 'off'} for", made["name"])
        return made

    @router.post("/people/{person_id}/two-step-reset")
    def two_step_reset(person_id: str, by: signin.Person = Depends(owner)) -> dict[str, Any]:
        with _plain_errors():
            name = store.two_step_reset(person_id)
        signin._record(by.name, "reset 2-step sign-in for", name)
        return {"ok": True}

    @router.put("/require-two-step")
    def require(body: dict[str, Any] = Depends(json_object), by: signin.Person = Depends(owner)) -> dict[str, Any]:
        with _plain_errors():
            store.require_two_step(body.get("on"), by.id)
        signin._record(by.name, "required 2-step sign-in" if body.get("on") else "stopped requiring 2-step sign-in", "")
        return {"required": store.two_step_required()}

    @router.delete("/people/{person_id}")
    def remove(person_id: str, by: signin.Person = Depends(owner)) -> dict[str, Any]:
        with _plain_errors():
            name = store.remove(person_id)
        signin._record(by.name, "removed", name)
        return {"ok": True}

    @router.post("/people/{person_id}/sign-out")
    def sign_out(person_id: str, by: signin.Person = Depends(owner)) -> dict[str, Any]:
        name = next((p["name"] for p in store.people() if p["id"] == person_id), None)
        if name is None:
            raise HTTPException(404, "That person is not here any more.")
        store.sign_out_everywhere(person_id)
        signin._record(by.name, "signed out", name)
        return {"ok": True}

    @router.post("/people/{person_id}/reset")
    def reset(person_id: str, by: signin.Person = Depends(owner)) -> dict[str, Any]:
        with _plain_errors():
            made = store.make_link(by.id, person_id=person_id)
        signin._record(by.name, "made a new password link", made["note"])
        return made

    @router.post("/links")
    def invite(body: dict[str, Any] = Depends(json_object), by: signin.Person = Depends(owner)) -> dict[str, Any]:
        with _plain_errors():
            made = store.make_link(by.id, body.get("role"), body.get("note") or "")
        signin._record(by.name, f"invited a new {made['role']}", made["note"])
        return made

    @router.delete("/links/{link_id}")
    def drop(link_id: str, by: signin.Person = Depends(owner)) -> dict[str, Any]:
        with _plain_errors():
            store.drop_link(link_id)
        signin._record(by.name, "cancelled a link", "")
        return {"ok": True}

    @router.get("/ai")
    def ai(_: signin.Person = Depends(owner)) -> dict[str, Any]:
        """Which AI keys OpenVault holds. They are added and taken away on the Vault page."""
        try:
            held = [i for i in vault_client.items() if i.get("kind") == "ai"]
        except vault_client.VaultProblem as exc:
            return {"ready": False, "text": str(exc), "keys": []}
        return {"ready": True, "text": "", "keys": [{k: i[k] for k in ("label", "service_name", "last4")} for i in held]}

    return router


# -- approvals ----------------------------------------------------------------


def may_answer(crew: CrewApp, confirm: dict[str, Any], person: signin.Person) -> bool:
    """An owner may answer any question. A member may answer one that only they asked for.

    The runtime keeps who wrote into each job. A routine's job, one that somebody else had a
    hand in, and one from before a restart are not the member's own.
    """
    if person.role == signin.OWNER:
        return True
    writers = crew.runtime.run_writers.get(confirm.get("run_id") or "")
    return person.role == signin.MEMBER and writers == {person.id}


def answers(crew: CrewApp) -> signin.Answers:
    """For the gate: who may answer a question, and a line in the activity list once it is answered."""

    def look(confirm_id: str) -> tuple[str, Any]:
        person, confirm = signin.current(), crew.store.get_confirm(confirm_id)
        if person is None or confirm is None or confirm.get("status") != "pending":
            return "", lambda: None
        if not may_answer(crew, confirm, person):
            return "Only the person who asked for this, or an owner, can answer it.", lambda: None

        def note() -> None:
            row = crew.store.get_confirm(confirm_id) or {}
            said = {"approved": "said yes to", "denied": "said no to", "takeover": "took over"}.get(str(row.get("status")))
            if said:
                signin._record("person", said, str(row.get("tool") or "a step"))

        return "", note

    return look


# -- wiring -------------------------------------------------------------------


def _knows_who(app: FastAPI, address: str) -> None:
    """The page at ``address``, with the script that knows who is signed in. Its own headers stay."""
    before = next((r for r in app.router.routes if getattr(r, "path", "") == address), None)
    if before is None or (address == "/app" and getattr(app.state, "bundles", None) is not None):
        return  # the packed app has the script in its bundle

    @app.get(address, include_in_schema=False)
    async def served() -> Response:
        res = await before.endpoint()  # type: ignore[attr-defined]
        if not isinstance(res, FileResponse):
            return res
        html = Path(res.path).read_text(encoding="utf-8")
        keep = {k: v for k, v in res.headers.items() if k in {"cache-control", "content-security-policy"}}
        return HTMLResponse(html.replace("</body>", '<script src="/signin-app.js"></script>\n</body>', 1), headers=keep)

    app.router.routes.insert(app.router.routes.index(before), app.router.routes.pop())


def install(app: FastAPI, crew: CrewApp) -> None:
    """Call this last in ``create_app``: the gate must be the outermost layer."""
    vault_client.configure(crew.settings.data_dir)
    if not signin.enabled():
        # the page asks who is here, to hide what that person may not open: nobody is, so it is told so
        customer = os.environ.get("CREW_AUDIENCE", "").strip().lower() == "customer"
        if customer:
            log.warning("SIGN-IN IS OFF because %s says so. Whoever can open this address sees and changes everything.", signin.FLAG)
        app.add_api_route("/crew/signin/me", lambda: {"needs_setup": False, "person": None, "off": customer}, methods=["GET"])
        return
    store = signin.SigninStore(crew.settings.data_dir)
    app.state.signin = store
    app.include_router(build_signin_router(store))
    app.include_router(before_signin.build_router(store, crew.settings.data_dir))
    app.include_router(sso_oidc.build_router(store))
    app.include_router(guest_demo.build_router(store, crew))

    @app.get("/healthz")
    async def healthz() -> dict[str, bool]:
        return {"ok": True}

    def serve(address: str, name: str) -> None:
        @app.get(address, name=name)
        async def file() -> FileResponse:
            found = crew.settings.ui_dir / name
            return FileResponse(found, media_type=MEDIA[found.suffix], headers=PAGE_HEADERS)

    for address, name in FILES.items():
        serve(address, name)
    for address in ("/", "/desk", "/app"):
        _knows_who(app, address)
    app.add_middleware(guest_demo.GuestGuard, crew=crew)
    app.add_middleware(signin.Gate, store=store, answers=answers(crew))
    if code := store.new_setup_code():
        log.warning(
            "Netie Crew has no owner yet. Open /signin and use this setup code: %s (also in %s)", code, store.setup_path
        )
