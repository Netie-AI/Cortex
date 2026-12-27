"""HTTP routes for the company's own tables (``/crew/tables``) and for "when this happens, do that" (``/crew/when``)."""

from __future__ import annotations

import io
import json
import logging
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from CortexOS.crew import outputs, signin, tables_files, tables_store, tables_totals, when
from CortexOS.crew import tables_formula as formula
from CortexOS.crew.activity_routes import customer_gate, json_object
from CortexOS.crew.docs_text import DocError
from CortexOS.crew.netie_brain import ALONE, Person
from CortexOS.crew.netie_routes import person
from CortexOS.crew.tables_store import Store, TableError, Unread

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

MAX_BODY = 12 * 1024 * 1024  # a pasted block of 5,000 rows
MAX_PICTURE = 12 * 1024 * 1024
MAX_PIXELS = 60_000_000
#: keep(name, kind, data, who) -> the file as it is kept with the company's other files
Keep = Callable[[str, str, bytes, str], Any]


async def _bytes(request: Request, most: int, why: str) -> bytes:
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > most:
            raise HTTPException(413, why)
    return bytes(raw)


async def _json(request: Request) -> dict[str, Any]:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Please send JSON.")
    raw = await _bytes(request, MAX_BODY, "That is too much at once. Do it in two parts.")
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(422, "That is not JSON we can read.") from exc
    if not isinstance(body, dict):
        raise HTTPException(422, "Please send one JSON object.")
    return body


@contextmanager
def _plain() -> Iterator[None]:
    """Every refusal as one sentence, with what the page needs to show where it went wrong."""
    try:
        yield
    except TableError as exc:
        raise HTTPException(exc.code, {"message": str(exc), **exc.more} if exc.more else str(exc)) from exc
    except Unread as exc:
        raise HTTPException(422, str(exc)) from exc
    except DocError as exc:
        raise HTTPException(exc.code, str(exc)) from exc


def _me() -> Person:
    return person()


def _writer() -> Person:
    """Somebody who may change things. The door in front of the app says the same; this holds without it."""
    who = person()
    if who.role == "viewer":
        raise HTTPException(403, "You can read here but not change anything. Ask an owner if you need to.")
    return who


def _keep_file(name: str, kind: str, data: bytes, who: str) -> Any:
    from CortexOS.crew import docs_routes

    return docs_routes.keep_file(name, kind, data, who)


def _file(file_id: str) -> tuple[Path, str]:
    from CortexOS.crew import docs_routes

    if docs_routes._KIT is None:
        raise DocError("The files are not set up in this copy.", 503)
    return docs_routes._KIT.files.path(file_id.removeprefix("own-"))


def _live_people(data_dir: Path) -> list[dict[str, Any]]:
    """People this session may name. A guest never sees a live company's sign-in names."""
    from CortexOS.crew import guest_demo

    rows = signin.SigninStore(data_dir).people()
    if guest_demo.is_guest(signin.current()):
        return [p for p in rows if guest_demo.is_guest_email(str(p.get("email") or ""))]
    return rows


def _people(data_dir: Path) -> list[str]:
    """Who can sign in here, by name. With sign-in off there is one person, and nobody to choose from."""
    if not signin.enabled():
        return []
    return sorted(p["name"] for p in _live_people(data_dir))


def _rights(data_dir: Path) -> list[dict[str, Any]] | None:
    """What each person who can sign in may do. None with sign-in off, when the one person may do everything."""
    if not signin.enabled():
        return None
    return [
        {"id": p["id"], "name": p["name"], "owner": p["role"] == signin.OWNER, "writes": signin.may(p["role"], "POST", "/crew/when"), "mail": _opens_mail(p["role"])}
        for p in _live_people(data_dir)
    ]


def _opens_mail(role: str) -> bool:
    return signin.may(role, "GET", "/crew/mail/threads")


STARTS: dict[str, dict[str, Any]] = {
    "vehicles": {"name": "Vehicles", "about": "Plates, drivers, permits and what runs out when", "columns": [
        {"name": "Vehicle", "type": "text"}, {"name": "Plate", "type": "text"}, {"name": "Driver", "type": "person"}, {"name": "Permit runs out", "type": "date"},
        {"name": "Days left", "type": "formula", "formula": "days([Permit runs out], today())"}, {"name": "State", "type": "choice", "options": ["In use", "In the workshop", "Not in use"]},
        {"name": "Last service", "type": "date"}, {"name": "Photo", "type": "file"}, {"name": "Notes", "type": "long"}]},
    "stock": {"name": "Stock", "about": "What is there, what it is worth and when to order again", "columns": [
        {"name": "Item", "type": "text"}, {"name": "In stock", "type": "number"}, {"name": "Order again at", "type": "number"},
        {"name": "Order now", "type": "formula", "formula": "[In stock] <= [Order again at]"}, {"name": "Price", "type": "money", "currency": "MYR"},
        {"name": "Worth", "type": "formula", "formula": "[In stock] * [Price]"}, {"name": "Supplier", "type": "text"}, {"name": "Counted on", "type": "date"}]},
    "renewals": {"name": "Permits and contracts", "about": "Licences, insurance and contracts, before they end", "columns": [
        {"name": "What", "type": "text"}, {"name": "Kind", "type": "choice", "options": ["Licence", "Permit", "Insurance", "Contract"]}, {"name": "Ends on", "type": "date"},
        {"name": "Days left", "type": "formula", "formula": "days([Ends on], today())"}, {"name": "Who renews it", "type": "person"}, {"name": "Costs", "type": "money", "currency": "MYR"},
        {"name": "Renewed", "type": "yes"}, {"name": "Papers", "type": "file"}]},
}  # fmt: skip


def build_tables_router(crew: CrewApp, *, people: Callable[[], list[str]] | None = None, keep: Keep | None = None) -> APIRouter:
    """``people`` gives the names of those who can sign in, ``keep`` takes in a file for a file column."""
    tables_store.configure(crew.settings.data_dir)
    when.configure(people or (lambda: _people(crew.settings.data_dir)), lambda: _rights(crew.settings.data_dir))
    keep = keep or _keep_file
    whole = APIRouter()
    router = APIRouter(prefix="/crew/tables", dependencies=[Depends(customer_gate)])

    def store() -> Store:
        return tables_store.current()

    def now(table_id: str, body: Mapping[str, Any], **more: Any) -> dict[str, Any]:
        """What a change did, and everything that looks different for this page since its last look."""
        return {**more, "now": store().sheets.delta(table_id, body.get("tick", -1), str(body.get("epoch") or ""))}

    # -- the list

    @router.get("")
    @router.get("/", include_in_schema=False)
    def tables(gone: bool = False, who: Person = Depends(_me)) -> dict[str, Any]:
        with store().lock:
            store().sheets.look()
            found = [{**t, **({} if gone else store().peek(t["id"]))} for t in store().listing(gone=gone)]
        return {"tables": found, "starts": [{"id": k, "name": v["name"], "about": v["about"]} for k, v in STARTS.items()], "types": tables_store.TYPES, "can_change": who.role != "viewer"}

    @router.post("", status_code=201)
    def new(body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            start = STARTS.get(str(body.get("start") or ""))
            name = body.get("name") or (start or {}).get("name")
            if start and not body.get("name"):  # a second one gets a number, so a press always works
                taken = {t["name"].casefold() for t in store().listing()}
                n = 2
                while str(name).casefold() in taken:
                    name, n = f"{start['name']} {n}", n + 1
            return {"table": store().new(name, who.name, start["columns"] if start else ())}

    @router.post("/look", status_code=201)
    async def look(request: Request, filename: str = "", who: Person = Depends(_writer)) -> dict[str, Any]:
        from starlette.concurrency import run_in_threadpool

        data = await _bytes(request, tables_files.MAX_FILE, f"This file is too big. The limit is {tables_files.MAX_FILE // 1048576} MB.")
        with _plain():
            return await run_in_threadpool(tables_files.look, store(), filename or "file.csv", data)

    @router.post("/look/{look_id}")
    def look_again(look_id: str, body: dict[str, Any] = Depends(_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return tables_files.again(store(), look_id, body.get("sheet", 0), body.get("columns"))

    @router.post("/bring", status_code=201)
    def bring(body: dict[str, Any] = Depends(_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return tables_files.bring(store(), body, who.name)

    @router.get("/people")
    def names() -> dict[str, Any]:
        return {"people": when.current().people()}

    @router.get("/linkable")
    def linkable(to: str, q: str = "", who: Person = Depends(_me)) -> dict[str, Any]:
        """Records or rows to link to, by the words in their name."""
        if to not in tables_store.RECORDS:
            with _plain():
                first = store().columns(store()._table(to)["id"])[:1]
                store().sheets.warm(to, [c["id"] for c in first])
        with _plain(), store().lock:
            sheets = store().sheets
            sheets.look()
            low, items = q.strip().casefold(), []
            for rid in sheets.records(to) if to in tables_store.RECORDS else sheets.rows(to):
                title = sheets.title(to, rid)
                if low in title.casefold() or low == rid.casefold():
                    items.append({"id": rid, "name": title})
            items.sort(key=lambda i: (not i["name"].casefold().startswith(low), i["name"].casefold()))
            return {"items": items[:30], "count": len(items)}

    # -- files in a cell

    @router.post("/files", status_code=201)
    async def add_file(request: Request, filename: str = "", who: Person = Depends(_writer)) -> dict[str, Any]:
        from starlette.concurrency import run_in_threadpool

        data = await _bytes(request, 30 * 1024 * 1024, "This file is too big. The limit is 30 MB.")
        with _plain():
            got = await run_in_threadpool(keep, filename or "File", "table", data, who.name)
            return {"id": got["id"], "name": got["name"]}

    @router.get("/files/{file_id}")
    def file(file_id: str) -> Response:
        with _plain():
            path, name = _file(file_id)
        return Response(path.read_bytes(), media_type="application/octet-stream", headers={"content-disposition": outputs.disposition(name), "x-content-type-options": "nosniff"})

    @router.get("/files/{file_id}/picture")
    def picture(file_id: str) -> Response:
        """A small picture of a picture. Always one we made ourselves, whatever the file says it is."""
        with _plain():
            path, _ = _file(file_id)
        try:
            from PIL import Image, ImageOps

            if path.stat().st_size > MAX_PICTURE:
                raise ValueError("too big")
            with Image.open(path, formats=("PNG", "JPEG", "GIF", "WEBP", "BMP")) as im:
                if im.width * im.height > MAX_PIXELS:
                    raise ValueError("too many pixels")
                small = ImageOps.exif_transpose(im).convert("RGB")
                small.thumbnail((640, 480))
                out = io.BytesIO()
                small.save(out, "JPEG", quality=82)
        except Exception as exc:  # noqa: BLE001 - a broken picture fails in many ways, and the page shows its name
            raise HTTPException(404, "There is no picture of this file.") from exc
        return Response(out.getvalue(), media_type="image/jpeg", headers={"cache-control": "private, max-age=86400", "x-content-type-options": "nosniff"})

    # -- one table

    @router.get("/{table_id}")
    def table(table_id: str, tick: int = -1, epoch: str = "", who: Person = Depends(_me)) -> Response:
        """All of it, or what looks different since ``tick``. A page asks every few seconds."""
        with _plain():
            store()._table(table_id)
            got = store().sheets.delta(table_id, tick, epoch)
        body = {**got, "can_change": who.role != "viewer", "me": who.name}
        return Response(json.dumps(body, ensure_ascii=False, separators=(",", ":")), media_type="application/json")

    @router.patch("/{table_id}")
    def change(table_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            store().change_table(table_id, body, who.name)
            return now(table_id, body)

    @router.delete("/{table_id}")
    def away(table_id: str, who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            store().put_away(table_id, who.name)
        return {"ok": True}

    @router.post("/{table_id}/back")
    def back(table_id: str, who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            store().put_away(table_id, who.name, back=True)
        return {"ok": True}

    @router.post("/{table_id}/edit")
    def edit(table_id: str, body: dict[str, Any] = Depends(_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            got = store().edit(table_id, who.name, changes=body.get("changes") or [], adds=body.get("adds") or [], group=body.get("group"))
            return now(table_id, body, **got)

    @router.post("/{table_id}/rows/{what}")
    def rows(table_id: str, what: str, body: dict[str, Any] = Depends(_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        if what not in {"away", "back"}:
            raise HTTPException(404, "Not Found")
        with _plain():
            got = store().away(table_id, body.get("rows"), who.name, back=what == "back", group=body.get("group"))
            return now(table_id, body, **got)

    @router.post("/{table_id}/undo")
    def undo(table_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return now(table_id, body, **store().undo(table_id, body.get("group"), who.name))

    @router.get("/{table_id}/gone")
    def gone(table_id: str) -> dict[str, Any]:
        with _plain():
            return store().gone(table_id)

    @router.get("/{table_id}/rows/{row_id}/history")
    def history(table_id: str, row_id: str) -> dict[str, Any]:
        with _plain():
            store()._table(table_id)
            return {"items": store().row_history(table_id, row_id)}

    # -- columns

    @router.post("/{table_id}/columns", status_code=201)
    def add_column(table_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return now(table_id, body, **store().add_column(table_id, body, who.name, after=body.get("after"), before=body.get("before")))

    @router.patch("/{table_id}/columns/{column_id}")
    def change_column(table_id: str, column_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return now(table_id, body, **store().change_column(table_id, column_id, body, who.name, accept=body.get("accept") is True))

    @router.delete("/{table_id}/columns/{column_id}")
    def drop_column(table_id: str, column_id: str, tick: int = -1, epoch: str = "", who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return now(table_id, {"tick": tick, "epoch": epoch}, **store().drop_column(table_id, column_id, who.name))

    @router.post("/{table_id}/columns/{column_id}/back")
    def column_back(table_id: str, column_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return now(table_id, body, **store().drop_column(table_id, column_id, who.name, back=True))

    @router.get("/{table_id}/words")
    def words(table_id: str) -> dict[str, Any]:
        """What a formula in this table can name, and what each function does."""
        with _plain(), store().lock:
            store()._table(table_id)
            sheets = store().sheets
            sheets.look()
            links = []
            for c in store().columns(table_id):
                if c["type"] == "link":
                    fields = [v[0] for v in tables_store.RECORDS[c["to"]].values()] if c["to"] in tables_store.RECORDS else [x["name"] for x in store().columns(c["to"])]
                    links.append({"name": c["name"], "fields": fields})
            back = sheets.pointing(table_id)
            names_ = [b["name"] for b in back]
            links += [{"name": b["full"] if names_.count(b["name"]) > 1 else b["name"], "fields": [x["name"] for x in store().columns(b["table"])], "back": True} for b in back]
        return {"links": links, "functions": [{"name": k, "how": v[2], "what": v[3]} for k, v in formula.FUNCTIONS.items()]}

    @router.post("/{table_id}/try")
    def try_formula(table_id: str, body: dict[str, Any] = Depends(json_object)) -> dict[str, Any]:
        """A formula worked out for the first rows, before it is kept."""
        with _plain(), store().lock:
            store()._table(table_id)
            sheets = store().sheets
            sheets.look()
            column = str(body.get("column") or "")
            try:
                tree, _ = formula.parse(str(body.get("formula") or ""), sheets.names(table_id))
                kind = formula.gives(tree, sheets.kind_of(table_id))
            except formula.Wrong as exc:
                return {"ok": False, "why": str(exc), "at": exc.at}
            if sheets.too_much(table_id, column or "new", tree):  # the same answer as when it is kept
                return {"ok": False, "why": tables_store.TOO_MUCH_YET, "at": 0}
            out: list[dict[str, Any]] = []
            for rid in list(sheets.rows(table_id))[:4]:
                try:
                    got = formula.shown(sheets.trial(table_id, rid, column, tree))
                    out.append({"name": sheets.title(table_id, rid), "value": got})
                except (formula.Bad, formula.Blank) as exc:
                    out.append({"name": sheets.title(table_id, rid), "why": str(exc), "bad": isinstance(exc, formula.Bad)})
            return {"ok": True, "gives": kind, "sample": out}

    # -- views

    @router.post("/{table_id}/views", status_code=201)
    def new_view(table_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return now(table_id, body, view=store().keep_view(table_id, body, who.name))

    @router.patch("/{table_id}/views/{view_id}")
    def change_view(table_id: str, view_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return now(table_id, body, view=store().keep_view(table_id, body, who.name, view_id))

    @router.delete("/{table_id}/views/{view_id}")
    def drop_view(table_id: str, view_id: str, tick: int = -1, epoch: str = "", who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            store().drop_view(table_id, view_id, who.name)
            return now(table_id, {"tick": tick, "epoch": epoch})

    @router.post("/{table_id}/views/{view_id}/back")
    def view_back(table_id: str, view_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            store().drop_view(table_id, view_id, who.name, back=True)
            return now(table_id, body)

    # -- what a helper suggested, and out again

    @router.post("/{table_id}/answer")
    def answer(table_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        """A person's yes or no to what a helper suggested. No tool reaches this."""
        with _plain():
            return now(table_id, body, **store().answer(table_id, body.get("ids"), body.get("yes"), who.name))

    @router.post("/{table_id}/export")
    def export(table_id: str, body: dict[str, Any] = Depends(_json)) -> Response:
        """The rows of a view in its order, or all. A POST because the list of rows can be long; it changes nothing."""
        kind = body.get("format")
        if kind not in {"csv", "xlsx"}:
            raise HTTPException(422, "Choose csv or xlsx.")
        ids = body.get("rows")
        hidden = {str(h) for h in body.get("hidden") or []}
        sums = None
        with _plain():
            seen: list[str] = []
            name, columns, lines = tables_files.lines(store(), table_id, [str(i) for i in ids] if isinstance(ids, list) else None, seen=seen)
            if body.get("totals") or body.get("groups"):
                sums = tables_totals.summary(columns, seen, lines, body.get("totals"), body.get("groups"), body.get("by"), hidden)
        shown = [i for i, c in enumerate(columns) if c["id"] not in hidden]
        return _sheet_file(kind, name, [columns[i] for i in shown], [[line[i] for i in shown] for line in lines], sums)

    @router.get("/{table_id}/aged")
    def aged(table_id: str, who: str = "", amount: str = "", due: str = "", on: str = "", format: str = "") -> Any:  # noqa: A002 - the word in the address
        """Who owes how much and how late. It reads and changes nothing."""
        if format not in {"", "csv", "xlsx"}:
            raise HTTPException(422, "Choose csv or xlsx.")
        with _plain():
            got = tables_totals.aged(store(), table_id, who, amount, due, on)
            if not format:
                return got
            name, columns, lines = tables_totals.aged_sheet(got)
        return _sheet_file(format, name, columns, lines)

    whole.include_router(router)
    whole.include_router(_when_router())
    return whole


def _sheet_file(kind: str, name: str, columns: list[dict[str, Any]], lines: list[list[Any]], sums: Any = None) -> Response:
    if kind == "csv":
        return Response(tables_files.to_csv(columns, lines, sums), media_type="text/csv; charset=utf-8", headers={"content-disposition": outputs.disposition(f"{name}.csv"), "x-content-type-options": "nosniff"})
    return Response(tables_files.to_xlsx(name, columns, lines, sums), media_type=outputs.MEDIA["xlsx"], headers={"content-disposition": outputs.disposition(f"{name}.xlsx")})


def _when_router() -> APIRouter:
    router = APIRouter(prefix="/crew/when", dependencies=[Depends(customer_gate)])
    this = when.current

    @router.get("")
    @router.get("/", include_in_schema=False)
    def listing(gone: bool = False, who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            return {"whens": this().listing(gone=gone, mail=_opens_mail(who.role)), "can_change": who.role != "viewer"}

    @router.get("/options")
    def options(who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            return {**this().options(), "can_change": who.role != "viewer"}

    @router.get("/notes")
    def notes(who: Person = Depends(_me)) -> dict[str, Any]:
        return {"notes": this().notes(who.name, alone=who.id == ALONE, mail=_opens_mail(who.role))}

    @router.post("/notes/{note_id}")
    def answer(note_id: int, body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return this().answer(note_id, body.get("answer"), who.name, alone=who.id == ALONE)

    @router.post("/would")
    def would(body: dict[str, Any] = Depends(json_object), who: Person = Depends(_me)) -> dict[str, Any]:
        """The sentence, and what it would have done over the last 30 days. Nothing is kept."""
        with _plain():
            return this().would(body, mail=_opens_mail(who.role))

    @router.post("", status_code=201)
    def new(body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return this().keep(body, who.name)

    @router.get("/{when_id}")
    def one(when_id: str, who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            return this().one(when_id, mail=_opens_mail(who.role))

    @router.patch("/{when_id}")
    def change(when_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return this().keep(body, who.name, when_id)

    @router.post("/{when_id}/switch")
    def switch(when_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return this().switch(when_id, body.get("on"), who.name, already=body.get("already") is True, who_id=who.id)

    @router.post("/{when_id}/go-on")
    def go_on(when_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return this().go_on(when_id, body.get("do"), who.name, who_id=who.id)

    @router.delete("/{when_id}")
    def away(when_id: str, who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            this().put_away(when_id, who.name)
        return {"ok": True}

    @router.post("/{when_id}/back")
    def back(when_id: str, who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            this().put_away(when_id, who.name, back=True)
        return {"ok": True}

    return router


def prepare(folder: Path) -> Store:
    """Another company's tables, ready to use. Nothing changes until ``put``."""
    return tables_store.prepare(folder)


def put(store: Store) -> None:
    tables_store.put(store)

