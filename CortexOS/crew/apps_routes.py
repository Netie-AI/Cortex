"""HTTP routes for the pages a company makes: ``/crew/apps`` for whoever makes them, ``/apps/<name>/`` for whoever opens them.

**What goes out under ``/apps/``.** Every answer there, also a refusal, has the headers of ``_send``: a sandbox that gives the
page an origin of its own (no cookies, no storage, nothing of Netie), no network, no form that sends, the right kind and no
guessing. A page that was made here is one file, and only its own script, by its hash, runs in it. A page that was dropped lies
in a frame of ours, because a page on top could go to another address and take words along in it; ``frame-src`` forbids that.

**Its own files.** A page in a sandbox sends no cookie when it asks for its pictures and scripts. So the frame points to an
address with a pass in it, ``/apps/<name>/~<pass>/``, made for this person, this page and this version. It ends with the
sign-in. A pass opens nothing else, and an address with a pass that is opened on top leads back to the front door.

A name in an address is looked up in the list of the version and never used as a path.
"""

from __future__ import annotations

import html
import io
import logging
import re
import zipfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from CortexOS.crew import (
    apps,
    apps_data,
    apps_files,
    apps_look,
    apps_make,
    apps_ready,
    ask_model,
    bots,
    outputs,
    signin,
)
from CortexOS.crew.activity_routes import customer_gate, json_with_words
from CortexOS.crew.apps import DROPPED, NOT_HERE, AppError
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.netie_routes import person

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

MOST_PICTURE = 25 * 1024 * 1024
INTERNET = "Not possible yet. A page goes on the open internet only through the gate of OpenVault, and that is not joined to this copy. Until then it opens for people who are signed in here."
_HOST = re.compile(r"[A-Za-z0-9._-]+(?::\d{1,5})?")
#: Ways to write a path so that two programs read it differently. No link of ours has them.
_ODD = re.compile(rb"%(?:2f|5c|00|2e|25(?:2f|5c|2e))|\\|//|/\.\.?(?:/|$)|;", re.I)
_SAFE = {
    "x-content-type-options": "nosniff", "referrer-policy": "no-referrer", "cache-control": "no-store", "x-dns-prefetch-control": "off", "x-robots-tag": "noindex, nofollow", "cross-origin-opener-policy": "same-origin",
    "permissions-policy": "accelerometer=(), camera=(), display-capture=(), geolocation=(), gyroscope=(), hid=(), idle-detection=(), microphone=(), midi=(), payment=(), publickey-credentials-get=(), screen-wake-lock=(), serial=(), usb=(), xr-spatial-tracking=()",
}  # fmt: skip


async def _raw(request: Request, most: int, why: str) -> bytes:
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > most:
            raise HTTPException(413, why)
    return bytes(raw)


@contextmanager
def _plain() -> Iterator[None]:
    """Every refusal as one sentence, with what the page needs to show more."""
    try:
        yield
    except AppError as exc:
        raise HTTPException(exc.code, {"message": str(exc), **exc.more} if exc.more else str(exc)) from exc


def _me() -> Person:
    return person()


def _writer() -> Person:
    """Somebody who may change things. The door in front of the app says the same; this holds without it."""
    who = person()
    if who.role == "viewer":
        raise HTTPException(403, "You can read here but not change anything. Ask an owner if you need to.")
    return who


_body = json_with_words("ask", "start", "hash", "audience", "name", "title", "seen", "n")


# -- what goes out ----------------------------------------------------------------------------------------------------------------------------


def _send(body: bytes, kind: str, csp: str, status: int = 200, **more: str) -> Response:
    return Response(body, status, media_type=None, headers={**_SAFE, "content-type": kind, "content-security-policy": csp, **more})


def _none(status: int = 404) -> Response:
    """The same answer for a name that never was, a page that is not live, one that was put away and one that is not yours."""
    text = f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>No page here</title><body style="margin:18vh auto;max-width:30rem;padding:0 1.5rem;font:17px/1.6 system-ui,sans-serif;color-scheme:light dark"><h1 style="font-size:1.5rem">No page here</h1><p>{html.escape(NOT_HERE)} Ask whoever gave you the link.</p></body></html>'
    return _send(text.encode(), "text/html; charset=utf-8", f"{apps_look.SHUT}; style-src 'unsafe-inline'; frame-ancestors 'self'", status)


def _here(request: Request) -> str:
    """This address as a rule for the header: without its scheme, so it holds behind a proxy too."""
    host = request.headers.get("host", "")
    return host if _HOST.fullmatch(host) else "'self'"


def _within(request: Request, link: str, key: str) -> str:
    here = _here(request)
    return here if here == "'self'" else f"{here}/apps/{link}/~{key}/"


def _file(request: Request, store: apps.Apps, one: Mapping[str, Any], csp: str) -> Response:
    """One file, read against its hash. A film can be asked for in pieces."""
    path = store.file(one["sha"])
    if str(one["type"]).startswith(("video/", "audio/")):
        return FileResponse(path, media_type=one["type"], headers={**_SAFE, "content-security-policy": csp})
    return _send(path.read_bytes() if request.method != "HEAD" else b"", str(one["type"]), csp, **{"access-control-allow-origin": "null"}, **({"content-length": str(one["size"])} if request.method == "HEAD" else {}))


def _shown(request: Request, store: apps.Apps, row: Mapping[str, Any], body: Mapping[str, Any], who: Person, path: str = "", *, live: bool = False) -> Response:
    """The front door of a page: the page itself when it was made here, the frame round it when it was dropped."""
    files = {f["path"]: f for f in body["files"]}
    if body["kind"] != DROPPED:
        one = files.get(path or body["first"])
        return _file(request, store, one, one["csp"]) if one else _none()
    one = files.get(path or body["first"]) or files.get(f"{path.rstrip('/')}/index.html")
    if one is None:
        return _none()
    here = signin.current()
    key = store.let_in(row["id"], body["hash"], who, here.session if here else "", live=live)
    if not str(one["type"]).startswith("text/html"):
        return _file(request, store, one, apps_look.dropped_header(_within(request, row["link"], key)))
    text, csp = apps_look.frame(row["title"], f"/apps/{row['link']}/~{key}/{quote(one['path'])}", _within(request, row["link"], key))
    return _send(text, "text/html; charset=utf-8", csp)


def _serve_router(alive: Callable[[str], bool]) -> APIRouter:
    router = APIRouter()

    @router.api_route("/apps/{link}", methods=["GET", "HEAD"], include_in_schema=False)
    def without_slash(link: str) -> Response:
        if not bots.customer_mode():
            raise HTTPException(404, "Not Found")
        return RedirectResponse(f"/apps/{quote(link, safe='')}/", 308, dict(_SAFE)) if apps._LINK.fullmatch(link) else _none()

    @router.api_route("/apps/{link}/{rest:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def page(link: str, rest: str, request: Request) -> Response:
        if not bots.customer_mode():
            raise HTTPException(404, "Not Found")
        raw = request.scope.get("raw_path") or b""
        if _ODD.search(raw.split(b"?")[0]) or "\\" in rest or "\0" in rest or request.headers.get("service-worker"):
            return _none()
        store = apps.current()
        try:
            if rest.startswith("~"):
                key, slash, path = rest[1:].partition("/")
                if not slash:
                    return _none()
                if request.headers.get("sec-fetch-dest") == "document":  # on top there is no frame to hold it in
                    return RedirectResponse(f"/apps/{quote(link, safe='')}/", 303, dict(_SAFE))
                return _file(request, store, store.by_pass(link, key, path, alive), apps_look.dropped_header(_within(request, link, key)))
            who = person()
            row, body = store.at_link(link, who)
            return _shown(request, store, {**dict(row), "link": link}, body, who, rest, live=True)
        except AppError as exc:
            if exc.code == 404:
                return _none()
            text = f'<!doctype html><meta charset="utf-8"><title>Not shown</title><p style="font:17px/1.6 system-ui;margin:18vh auto;max-width:30rem">{html.escape(str(exc))}</p>'
            return _send(text.encode(), "text/html; charset=utf-8", f"{apps_look.SHUT}; style-src 'unsafe-inline'; frame-ancestors 'self'", exc.code)

    return router


# -- making them ----------------------------------------------------------------------------------------------------------------------------------


def build_apps_router(crew: CrewApp, *, view: apps_data.View | None = None, model: ask_model.Model | None = None, alive: Callable[[str], bool] | None = None) -> APIRouter:
    """``view`` gives the figures of the Numbers page. ``model`` and ``alive`` are for tests. Include it after the outputs and tables routers."""
    loop = ask_model.Loop()
    apps.configure(crew.settings.data_dir)

    def asked() -> ask_model.Model | None:
        if model is not None:
            return model
        if loop.loop is None:  # a helper's tool can come before the first visit of the page
            from CortexOS.crew import netie_loop

            loop.loop = netie_loop.event_loop()
        return ask_model.model_of(crew, loop, apps_make.WAIT_S)

    apps_make.configure(view=view, model=asked)

    def still(session: str) -> bool:
        here = signin.SigninStore(crew.settings.data_dir).session_by_hash(session)
        return here is not None and here.money and not here.must_enrol

    whole = APIRouter()
    whole.include_router(_serve_router(alive or still))
    router = APIRouter(prefix="/crew/apps", dependencies=[Depends(customer_gate), Depends(loop)])
    here, maker = apps.current, apps_make.current

    def seen(app_id: str, who: Person, **more: Any) -> dict[str, Any]:
        return {**here().view(app_id, who), "many": signin.enabled(), "internet": INTERNET, **more}

    @router.get("")
    @router.get("/", include_in_schema=False)
    def listing(q: str = "", limit: int = 60, offset: int = 0, gone: bool = False, who: Person = Depends(_me)) -> dict[str, Any]:
        got = here().listing(who, q=q[:200], limit=limit, offset=offset, gone=gone)
        return {**got, "starts": apps_ready.offered(), "can_change": who.role != "viewer", "many": signin.enabled(), "model": asked() is not None}

    @router.get("/sources")
    def sources(who: Person = Depends(_writer)) -> dict[str, Any]:
        return {"items": maker().sources()}

    @router.post("", status_code=201)
    def new(body: dict[str, Any] = Depends(_body), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            use = body.get("use")
            made = maker().make(body.get("ask"), who, use=[str(u) for u in use][:12] if isinstance(use, list) and use else None, start=str(body.get("start") or ""))
            return seen(made["id"], who, done=made["done"])

    @router.post("/drop", status_code=201)
    async def drop(request: Request, app: str = "", at: int = -1, who: Person = Depends(_writer)) -> dict[str, Any]:
        """Files as one body: see ``apps_files.sent``."""
        data = await _raw(request, apps_files.MOST_SENT, f"That is more than {apps_files.MOST_SENT // apps_files.MB} MB. Make the pictures smaller, or drop only the finished page.")
        with _plain():
            try:
                files = apps_files.sent(data)
            except apps_files.FileError as exc:
                raise AppError(str(exc), exc.code) from exc
            made = await run_in_threadpool(maker().drop, files, who, app_id=app, seen=at)
            return await run_in_threadpool(seen, made["id"], who, done=made["done"])

    @router.get("/{app_id}")
    def one(app_id: str, who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            return seen(app_id, who)

    @router.patch("/{app_id}")
    def change(app_id: str, body: dict[str, Any] = Depends(_body), who: Person = Depends(_writer)) -> dict[str, Any]:
        """One change in the person's own words."""
        with _plain():
            made = maker().change(app_id, body.get("seen"), body.get("ask"), who)
            return seen(app_id, who, done=made["done"])

    @router.post("/{app_id}/edit")
    def edit(app_id: str, body: dict[str, Any] = Depends(_body), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            move = body.get("move")
            made = maker().edit(app_id, body.get("seen"), move if isinstance(move, Mapping) else {}, who)
            return seen(app_id, who, done=made["done"])

    @router.post("/{app_id}/{way}")
    def step(app_id: str, way: str, body: dict[str, Any] = Depends(_body), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            store, done = here(), ""
            if way in {"undo", "redo"}:
                store.undo(app_id, body.get("seen"), who, on=way == "redo")
            elif way == "fresh":
                done = maker().fresh(app_id, body.get("seen"), who)["done"]
            elif way == "place":
                done = maker().place_pictures(app_id, body.get("seen"), who)["done"]
            elif way == "check":
                store.row(app_id, who, change=True)
                store.check(store.draft(app_id), again=body.get("again") is True)
            elif way == "ship":
                accept = body.get("accept")
                got = store.ship(app_id, body.get("hash"), who, audience=body.get("audience"), accept=[str(a) for a in accept] if isinstance(accept, list) else [])
                done = f"Version {got['version']} is live."
            elif way == "back":
                store.back(app_id, body.get("n"), who)
                done = f"Version {body.get('n')} is live again."
            elif way == "close":
                store.close(app_id, who)
                done = "The link shows nothing now. The versions are kept."
            elif way == "audience":
                store.set_audience(app_id, body.get("audience"), who)
                done = "The company can open it now." if body.get("audience") == apps.COMPANY else "Only you can open it now."
            elif way == "link":
                store.rename_link(app_id, body.get("name"), who)
                done = "The link has its new name. The old one still works."
            elif way == "title":
                store.rename(app_id, body.get("title"), who)
            elif way == "bring-back":
                store.away(app_id, who, back=True)
            else:
                raise HTTPException(404, "Not Found")
            return seen(app_id, who, done=done)

    @router.delete("/{app_id}")
    def away(app_id: str, who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            here().away(app_id, who)
            return {"id": app_id}

    @router.post("/{app_id}/pictures/add", status_code=201)
    async def picture(app_id: str, request: Request, filename: str = "", who: Person = Depends(_writer)) -> dict[str, Any]:
        """One picture as the raw body. A new one is made from it, without where and with what it was taken."""
        data = await _raw(request, MOST_PICTURE, "This picture is too big. The limit is 25 MB.")
        with _plain():
            return {"id": await run_in_threadpool(maker().add_picture, app_id, filename, data, who)}

    @router.get("/{app_id}/pictures/{sha}")
    def kept_picture(app_id: str, sha: str, who: Person = Depends(_writer)) -> Response:
        with _plain():
            here().row(app_id, who)
            if sha not in here().pictures(app_id):
                raise AppError("There is no picture with that name.", 404)
            return FileResponse(here().file(sha), media_type="image/jpeg", headers={"cache-control": "private, max-age=86400", "x-content-type-options": "nosniff"})

    def hashes(app_id: str, who: Person) -> set[str]:
        """The pages of this app that this person may look at."""
        store = here()
        row = store.row(app_id, who)
        if who.role == "viewer":
            return {store.version(app_id, row["live"])["hash"]}
        return {r["hash"] for t in ("versions", "steps") for r in store._all(f"SELECT hash FROM {t} WHERE app = ?", (app_id,))}

    @router.get("/{app_id}/shot/{digest}/{view}")
    def shot(app_id: str, digest: str, view: str, who: Person = Depends(_me)) -> Response:
        """A small picture of a page as the check saw it."""
        with _plain():
            if digest not in hashes(app_id, who):
                raise AppError(NOT_HERE, 404)
            return FileResponse(here().shot(digest, view), media_type="image/jpeg", headers={"cache-control": "private, max-age=86400", "x-content-type-options": "nosniff"})

    @router.get("/{app_id}/look/{which}/")
    def look(app_id: str, which: str, request: Request, who: Person = Depends(_writer)) -> Response:
        """The draft, or an older version, before anybody else sees it. Locked in like the real one."""
        with _plain():
            store = here()
            row = store.row(app_id, who)
            body = store.draft(app_id) if which == "draft" else store.version(app_id, int(which) if which.isdigit() and len(which) < 9 else 0)
            return _shown(request, store, dict(row), body, who)

    @router.get("/{app_id}/save/{which}")
    def save(app_id: str, which: str, who: Person = Depends(_writer)) -> Response:
        """A page to keep: one file when it was made here, a zip when it was dropped."""
        with _plain():
            store = here()
            row = store.row(app_id, who)
            body = store.draft(app_id) if which == "draft" else store.version(app_id, int(which) if which.isdigit() and len(which) < 9 else 0)
            name = re.sub(r"[^\w .()-]+", " ", row["title"]).strip() or "Page"
            if body["kind"] != DROPPED:
                data, kind = store.file(body["files"][0]["sha"]).read_bytes(), "html"
            else:
                out = io.BytesIO()
                with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as pack:
                    for f in body["files"]:
                        pack.writestr(f["path"], store.file(f["sha"]).read_bytes())
                data, kind = out.getvalue(), "zip"
            return Response(data, media_type="application/octet-stream", headers={"content-disposition": outputs.disposition(f"{name}.{kind}"), "x-content-type-options": "nosniff", "content-security-policy": apps_look.SHUT})

    whole.include_router(router)
    return whole


def prepare(folder: Any) -> apps.Apps:
    """Another company's pages, ready to use. Nothing changes until ``put``."""
    return apps.prepare(folder)


def put(store: apps.Apps) -> None:
    apps.put(store)
