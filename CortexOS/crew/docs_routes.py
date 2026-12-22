"""HTTP routes for docs, snippets, files, forms and the one search. Customer mode only."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response

from CortexOS.crew import (
    care_faults,
    company,
    docs_find,
    docs_forms,
    docs_store,
    docs_text,
    docs_word,
    find_index,
    outputs,
    outputs_figures,
)
from CortexOS.crew import day as company_day
from CortexOS.crew.activity_routes import customer_gate, json_object
from CortexOS.crew.docs_files import MAX_FILE, Files
from CortexOS.crew.docs_text import DocError
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.netie_routes import person

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

MAX_SAVE = 12 * 1024 * 1024  # what a page started from and what it has now
NEAR_S = 12.0  # a page that has not asked for this long is closed
OWNER = "owner"


async def _bytes(request: Request, most: int, why: str) -> bytes:
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > most:
            raise HTTPException(413, why)
    return bytes(raw)


async def big_json(request: Request) -> dict[str, Any]:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Please send JSON.")
    raw = await _bytes(request, MAX_SAVE, "This doc is too long. Please split it in two.")
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(422, "That is not JSON we can read.") from exc
    if not isinstance(body, dict):
        raise HTTPException(422, "Please send one JSON object.")
    return body


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except docs_forms.Wrong as exc:
        raise HTTPException(422, {"message": str(exc), "by": exc.by}) from exc
    except DocError as exc:
        raise HTTPException(exc.code, str(exc)) from exc
    except company.CompanyError as exc:
        raise HTTPException(exc.code, str(exc)) from exc


class Near:
    """Who has which doc open now, and in which line they are. Only in memory."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock, self.lock = clock, threading.Lock()
        self.pages: dict[str, dict[str, tuple[float, Person, str]]] = {}

    def here(self, doc_id: str, tab: str, me: Person, block: str) -> list[dict[str, Any]]:
        now = self.clock()
        with self.lock:
            pages = self.pages.setdefault(doc_id, {})
            for key in [k for k, (at, _, _) in pages.items() if now - at > NEAR_S]:
                del pages[key]
            if tab and (tab in pages or len(pages) < 200):
                pages[tab] = (now, me, block)
            return [{"tab": t, "name": p.name, "me": p.id == me.id, "block": b} for t, (_, p, b) in pages.items() if t != tab]

    def left(self, doc_id: str, tab: str) -> None:
        with self.lock:
            self.pages.get(doc_id, {}).pop(tab, None)


def headline(figure: outputs_figures.Figure) -> dict[str, Any] | None:
    """One figure in a line: the last full month or week, or the one row there is. Nothing is added up."""
    if not figure.ok or figure.mixed:
        return None
    column, _ = figure.main()
    if column is None:
        return None
    scale = figure.scale() if not figure.unit else outputs_figures.Scale()
    dated = figure.as_of.isoformat() if figure.as_of else ""
    try:
        points, _ = outputs_figures.series(figure)
        full = [p for p in points if not outputs_figures.unfinished(p[0], figure.as_of, company_day.today())]
        if not full:
            return None
        return {"id": figure.id, "title": figure.title, "text": scale.text(full[-1][1]), "when": outputs_figures.month_name(full[-1][0]), "as_of": dated}
    except outputs_figures.OutputError:
        value = outputs_figures.number(figure.rows[0].get(column)) if len(figure.rows) == 1 == figure.row_count else None
        return None if value is None else {"id": figure.id, "title": figure.title, "text": scale.text(value), "when": "", "as_of": dated}


class Kit:
    """The docs, files, forms and search of one company, in its own folder."""

    def __init__(self, folder: Path, crew_store: Any = None, gathered: Callable[[], Any] | None = None) -> None:
        self.folder, self.crew_store, self.gathered = Path(folder), crew_store, gathered
        self.store, self.index = docs_store.DocsStore(folder), find_index.FindIndex(folder)
        self.files, self.forms = Files(self.store, gathered), docs_forms.Forms(self.store)
        docs_find.connect(self.index, crew_store, self.files, gathered)


_KIT: Kit | None = None


def prepare(folder: Path) -> Kit | None:
    """Another company's docs, ready to use. Nothing changes until ``put``."""
    if _KIT is None or _KIT.folder == Path(folder):
        return _KIT
    return Kit(folder, _KIT.crew_store, _KIT.gathered)


def put(kit: Kit | None) -> None:
    global _KIT
    if kit is None:
        return
    _KIT = kit
    docs_store.put(kit.store)
    find_index.put(kit.index)


def keep_file(name: str, _kind: str, data: bytes, who: str) -> Any:
    """A file from another part, kept with the files of the company that is open now."""
    if _KIT is None:
        raise DocError("The docs are not set up in this copy.", 503)
    return _KIT.files.add(name, data, who)


class _Live:
    """One part of the kit of whichever company is open now."""

    def __init__(self, part: str) -> None:
        self._part = part

    def __getattr__(self, name: str) -> Any:
        return getattr(getattr(_KIT, self._part), name)


def build_docs_router(
    crew: CrewApp, *, figures: Callable[[], Mapping[str, Any] | None] | None = None, gathered: Callable[[], Any] | None = None
) -> APIRouter:
    """``figures`` gives the business view the Numbers page shows, ``gathered`` the store behind Set up."""
    put(Kit(crew.settings.data_dir, getattr(crew, "store", None), gathered))
    store: Any = _Live("store")
    index: Any = _Live("index")
    files: Any = _Live("files")
    forms: Any = _Live("forms")
    near = Near()
    look = docs_forms.look_of(crew.settings.ui_dir) if hasattr(crew.settings, "ui_dir") else ""

    whole = APIRouter()
    router = APIRouter(prefix="/crew/docs", dependencies=[Depends(customer_gate)])

    def me() -> Person:
        return person()

    def owner() -> Person:
        who = person()
        if who.role != OWNER:
            raise HTTPException(403, "Only an owner can do this.")
        return who

    # -- the search, and what @ offers

    @router.get("/find")
    def find(q: str = "", kinds: str = "", limit: int = 30, who: Person = Depends(me)) -> dict[str, Any]:
        return index.search(q, who.id, [k for k in kinds.split(",") if k], limit)

    def view() -> dict[str, Any]:
        """Every figure that fits in a line, by id. None when the figures cannot be read."""
        try:
            got = figures() if figures else None
        except outputs.OutputError:
            got = None
        read = outputs_figures.read(got) if got else {}
        lines = [h for f in read.values() if (h := headline(f))]
        return {"figures": lines, "read_at": str((got or {}).get("read_at") or ""), "ok": got is not None}

    @router.get("/figures")
    def all_figures() -> dict[str, Any]:
        return view()

    @router.get("/mention")
    def mention(q: str = "", who: Person = Depends(me)) -> dict[str, Any]:
        """Customers, deals, tasks, docs and files to link to. With no words, the ones changed last."""
        ref = {"customer": "accounts", "deal": "deals", "task": "tasks", "project": "projects", "doc": "docs", "file": "files"}
        if q.strip():
            hits = index.search(q, who.id, list(ref), 8)["items"]
            return {"items": [{"to": f"netie:{ref[h['kind']]}/{h['id']}", "name": h["title"], "kind": h["kind"], "more": h["place"]} for h in hits]}
        with _plain_errors():
            last = company.default_store().find("accounts", limit=5)["items"]
        docs = store.listing(limit=3)["items"]
        return {"items": [{"to": f"netie:accounts/{a['id']}", "name": a["name"], "kind": "customer", "more": "Customers"} for a in last]
                + [{"to": f"netie:docs/{d['id']}", "name": d["title"] or docs_store.UNTITLED, "kind": "doc", "more": "Docs"} for d in docs]}  # fmt: skip

    # -- snippets

    @router.get("/snippets")
    def snippets() -> list[dict[str, Any]]:
        return store.snippets()

    @router.post("/snippets", status_code=201)
    def new_snippet(body: dict[str, Any] = Depends(json_object), who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return store.keep_snippet(body, who.name)

    @router.patch("/snippets/{snippet_id}")
    def change_snippet(snippet_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return store.keep_snippet(body, who.name, snippet_id)

    @router.delete("/snippets/{snippet_id}")
    def drop_snippet(snippet_id: str, who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            store.drop_snippet(snippet_id, who.name)
        return {"ok": True}

    @router.post("/snippets/{snippet_id}/{what}")
    def snippet_again(snippet_id: str, what: str, who: Person = Depends(me)) -> dict[str, Any]:
        if what not in {"back", "used"}:
            raise HTTPException(404, "Not Found")
        with _plain_errors():
            store.used_snippet(snippet_id) if what == "used" else store.drop_snippet(snippet_id, who.name, back=True)
        return {"ok": True}

    # -- files

    @router.get("/files")
    def all_files() -> dict[str, Any]:
        return {"files": files.listing()}

    @router.post("/files", status_code=201)
    async def add_file(request: Request, filename: str = "") -> dict[str, Any]:
        from starlette.concurrency import run_in_threadpool

        who = person()
        data = await _bytes(request, MAX_FILE, f"This file is too big. The limit is {MAX_FILE // 1048576} MB.")
        with _plain_errors():
            return await run_in_threadpool(files.add, filename, data, who.name)

    @router.get("/files/{file_id}")
    def file(file_id: str) -> FileResponse:
        with _plain_errors():
            path, name = files.path(file_id)
        return FileResponse(path, media_type="application/octet-stream", headers={"content-disposition": outputs.disposition(name), "x-content-type-options": "nosniff"})

    @router.delete("/files/{file_id}")
    def drop_file(file_id: str, who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            files.drop(file_id, who.name)
        return {"ok": True}

    @router.post("/files/{file_id}/back")
    def file_back(file_id: str, who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            files.drop(file_id, who.name, back=True)
        return {"ok": True}

    @router.post("/files/{file_id}/doc", status_code=201)
    def file_to_doc(file_id: str, who: Person = Depends(me)) -> dict[str, Any]:
        """A text or Markdown file as a new doc."""
        with _plain_errors():
            path, name = files.path(file_id)
            if not name.lower().endswith((".md", ".txt", ".markdown")):
                raise DocError("Only a text or Markdown file can become a doc.")
            try:
                text = path.read_bytes().decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise DocError("This file is not UTF-8 text.") from exc
            return store.new(name.rsplit(".", 1)[0], who.name, md=text)

    # -- forms

    @router.get("/forms")
    def all_forms() -> dict[str, Any]:
        return {
            "forms": forms.listing(), "types": docs_forms.TYPES,
            "targets": {t: {k: {"label": label, "types": sorted(kinds)} for k, (label, kinds) in fields.items()} for t, fields in docs_forms.TARGETS.items()},
        }  # fmt: skip

    @router.post("/forms", status_code=201)
    def new_form(body: dict[str, Any] = Depends(json_object), who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return forms.keep(body, who.name)

    @router.get("/forms/{form_id}")
    def form(form_id: str) -> dict[str, Any]:
        with _plain_errors():
            return forms.answers(form_id)

    @router.patch("/forms/{form_id}")
    def change_form(form_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return forms.keep(body, who.name, form_id)

    @router.delete("/forms/{form_id}")
    def drop_form(form_id: str, who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            forms.drop(form_id, who.name)
        return {"ok": True}

    @router.post("/forms/{form_id}/back")
    def form_back(form_id: str, who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            forms.drop(form_id, who.name, back=True)
        return {"ok": True}

    @router.post("/forms/{form_id}/link")
    def form_link(form_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(owner)) -> dict[str, Any]:
        with _plain_errors():
            return forms.share(form_id, body.get("on"), who.name)

    @router.post("/forms/{form_id}/answers", status_code=201)
    def fill_in(form_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return forms.from_here(form_id, body.get("answers"), who.name)

    @router.post("/forms/{form_id}/decide")
    def decide(form_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(owner)) -> dict[str, Any]:
        with _plain_errors():
            return forms.answer(form_id, body.get("ids"), body.get("yes"), who.name)

    @router.get("/forms/{form_id}/table.xlsx")
    def form_table(form_id: str) -> Response:
        with _plain_errors():
            title, data = forms.workbook(form_id)
        return Response(data, media_type=outputs.MEDIA["xlsx"], headers={"content-disposition": outputs.disposition(f"{title}.xlsx")})

    # -- docs

    @router.get("")
    @router.get("/", include_in_schema=False)
    def docs(about: str = "", gone: bool = False, limit: int = 200, offset: int = 0) -> dict[str, Any]:
        return store.listing(about=about, gone=gone, limit=limit, offset=offset)

    @router.post("", status_code=201)
    def new_doc(body: dict[str, Any] = Depends(big_json), who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return store.new(body.get("title"), who.name, md=str(body.get("md") or ""), blocks=body.get("blocks"))

    @router.get("/{doc_id}")
    def doc(doc_id: str) -> dict[str, Any]:
        with _plain_errors():
            got = store.get(doc_id)
            if got["unread"]:
                store.seen(doc_id)
            return {**got, "mark": store.version(doc_id)[1]}

    @router.get("/{doc_id}/now")
    def now(doc_id: str, since: int = 0, mark: int = -1, tab: str = "", block: str = "", who: Person = Depends(me)) -> dict[str, Any]:
        """Asked every few seconds by an open page: who else is here, and the doc when it changed."""
        with _plain_errors():
            version, there = store.version(doc_id)
            out: dict[str, Any] = {"version": version, "mark": there, "who": near.here(doc_id, tab[:40], who, block[:24])}
            if version != since or there != mark:
                out["doc"] = store.get(doc_id)
            return out

    @router.post("/{doc_id}/left")
    def left(doc_id: str, tab: str = "") -> dict[str, Any]:
        near.left(doc_id, tab)
        return {"ok": True}

    @router.post("/{doc_id}/save")
    def save(doc_id: str, body: dict[str, Any] = Depends(big_json), who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            got = store.save(doc_id, body, who.name)
            return {**got, "mark": store.version(doc_id)[1]}

    @router.delete("/{doc_id}")
    def delete(doc_id: str, who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            store.delete(doc_id, who.name)
        return {"ok": True}

    @router.post("/{doc_id}/back")
    def doc_back(doc_id: str, who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            store.bring_back(doc_id, who.name)
        return {"ok": True}

    @router.get("/{doc_id}/versions")
    def versions(doc_id: str) -> dict[str, Any]:
        with _plain_errors():
            return {"versions": store.versions(doc_id)}

    @router.get("/{doc_id}/versions/{version_id}")
    def one_version(doc_id: str, version_id: int) -> dict[str, Any]:
        with _plain_errors():
            return store.one_version(doc_id, version_id)

    @router.post("/{doc_id}/versions/{version_id}/restore")
    def restore(doc_id: str, version_id: int, who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return store.restore(doc_id, version_id, who.name)

    @router.post("/{doc_id}/answer")
    def answer(doc_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(me)) -> dict[str, Any]:
        """A person's yes or no to what a helper suggested. No tool reaches this."""
        with _plain_errors():
            got = store.answer(doc_id, body.get("changes"), body.get("yes"), who.name)
            return {**got, "mark": store.version(doc_id)[1]}

    @router.get("/{doc_id}/export")
    def export(doc_id: str, format: str = "docx") -> Response:
        with _plain_errors():
            got = store.get(doc_id)
        title = got["title"] or docs_store.UNTITLED
        live = {f["id"]: f for f in view()["figures"]} if any("netie:figures/" in str(b) for b in got["blocks"]) else {}

        def said(to: str, words: str) -> str | None:
            """A figure as it stands today, with its date. A figure that cannot be read says so."""
            if not to.startswith("netie:figures/"):
                return None
            f = live.get(to.split("/", 1)[1])
            if f is None:
                return f"{words} (not available on {outputs_figures.day_name(company_day.today())})"
            when = f["when"] or (outputs_figures.day_name(day) if (day := outputs_figures.day(f["as_of"])) else "")
            return f["text"] + (f" ({when})" if when else "")

        if format == "md":
            def link(m: re.Match[str]) -> str:
                return docs_text.write_inline([(said(m[2], docs_text.plain(m[1])) or docs_text.plain(m[1]), frozenset(), "")])

            text = re.sub(r"\[((?:\\.|[^\[\]\\])*)\]\((netie:[^()\s]+)\)", link, docs_text.to_md(got["blocks"], title))
            return Response(text, media_type="text/markdown; charset=utf-8", headers={"content-disposition": outputs.disposition(f"{title}.md")})
        if format != "docx":
            raise HTTPException(422, "Choose docx or md.")
        changed = outputs_figures.day_name(datetime.fromisoformat(got["changed_at"]).date())
        data = docs_word.build(title, got["blocks"], under=f"Last changed {changed}", said=said)
        return Response(data, media_type=docs_word.MEDIA, headers={"content-disposition": outputs.disposition(f"{title}.docx")})

    # -- the page behind a form's link: no session, own network only

    def html_page(text: str, code: int = 200) -> HTMLResponse:
        return HTMLResponse(text, code, headers=docs_forms.PAGE_HEADERS)

    def place(request: Request) -> str:
        customer_gate(request)
        at = docs_forms.own_network(request.client.host if request.client else "", request.headers)
        if not at:
            raise HTTPException(404, "Not Found")
        return at

    @whole.get("/form/{link}", include_in_schema=False)
    def form_page(link: str, sent: int = 0, _at: str = Depends(place)) -> HTMLResponse:
        got = forms.by_link(link)
        if got is None:
            return html_page(docs_forms.note("This form is closed", "Ask the person who gave you the link for a new one.", look), 404)
        if sent:
            covered = " There was a password or a card number in it. It was covered and not kept. If it was real, change it." if sent == 2 else ""
            return html_page(docs_forms.note("Thank you", f"Your answer was sent.{covered}", look))
        return html_page(docs_forms.page(got, look))

    @whole.post("/form/{link}", include_in_schema=False)
    async def form_sent(link: str, request: Request, at: str = Depends(place)) -> Response:
        from starlette.concurrency import run_in_threadpool

        origin = request.headers.get("origin", "")
        if origin and origin.split("://", 1)[-1] != request.headers.get("host", ""):
            raise HTTPException(403, "Another website asked for this, so it was refused.")
        try:
            raw = await _bytes(request, docs_forms.MAX_BODY, "That is too much at once.")
        except HTTPException as exc:
            return html_page(docs_forms.note("That is too much at once", "Nothing was sent. Go back, make the answers shorter and send them again.", look), exc.status_code)

        def take() -> Response:
            got = forms.by_link(link)
            if got is None:
                return html_page(docs_forms.note("This form is closed", "Nothing was sent. Ask the person who gave you the link for a new one.", look), 404)
            try:
                given, once = docs_forms.read_post(got, raw)
            except DocError as exc:
                return html_page(docs_forms.note("That is too much at once", "Nothing was sent. Go back, make the answers shorter and send them again.", look), exc.code)
            try:
                covered = forms.from_link(link, given, once, at)
            except docs_forms.Wrong as exc:
                return html_page(docs_forms.page(got, look, given, exc.by, once=once), 422)
            except DocError as exc:
                return html_page(docs_forms.page(got, look, given, top=str(exc), once=once), exc.code)
            except (OSError, sqlite3.Error) as exc:
                if not care_faults.disk_full(exc):
                    raise
                return html_page(docs_forms.page(got, look, given, top="Your answer could not be kept, because the computer behind this form has no room left. Tell the person who gave you the link, and send it again later.", once=once), 507)
            return RedirectResponse(f"/form/{link}?sent={2 if covered else 1}", 303, docs_forms.PAGE_HEADERS)

        return await run_in_threadpool(take)

    whole.include_router(router)
    return whole
