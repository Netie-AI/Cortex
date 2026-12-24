"""HTTP routes of the page Files (``/crew/files``). Customer mode only.

The list is the one of ``docs_files``: what was added, what was made here and what came with Set up. A tool takes the ids of files and
gives new files, kept in the same list with who made them and out of what. The file that went in stays as it is. What is
made from a private file is private. A viewer reads; changing is for members, here and in ``signin.may``.
"""

from __future__ import annotations

import sqlite3
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from CortexOS.crew import (
    company,
    docs_routes,
    file_read,
    file_scan,
    file_tools,
    gather_read,
    outputs,
)
from CortexOS.crew.activity_routes import customer_gate
from CortexOS.crew.docs_files import MAX_FILE
from CortexOS.crew.docs_text import DocError
from CortexOS.crew.file_tools import Made, ToolError
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.netie_routes import person

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

ROWS = 200  # rows of a table that a page shows; the Excel copy has them all
LETTERS, ALL_LETTERS = 20_000, 400_000
SIDES = (260, 1400)  # a small picture of a page, and one to read
KEEP_READS, KEEP_PAGES = 8, 400

#: name, bytes, whose it is alone (or nothing)
File = tuple[str, bytes, str]


class _Kept:
    """The last answers, and one wait for all who ask for the same at once. A file under an id never changes, so nothing goes stale."""

    def __init__(self, most: int) -> None:
        self.most, self.lock = most, threading.Lock()
        self.made: OrderedDict[Any, Any] = OrderedDict()
        self.doing: dict[Any, threading.Lock] = {}

    def get(self, key: Any, make: Callable[[], Any]) -> Any:
        with self.lock:
            if key in self.made:
                self.made.move_to_end(key)
                return self.made[key]
            mine = self.doing.setdefault(key, threading.Lock())
        with mine:
            with self.lock:
                if key in self.made:
                    return self.made[key]
            try:
                got = make()
                self.put(key, got)
            finally:
                with self.lock:
                    self.doing.pop(key, None)
            return got

    def put(self, key: Any, value: Any) -> None:
        with self.lock:
            self.made[key] = value
            while len(self.made) > self.most:
                self.made.popitem(last=False)


@contextmanager
def _plain() -> Iterator[None]:
    try:
        yield
    except (ToolError, gather_read.ReadError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except DocError as exc:
        raise HTTPException(exc.code, str(exc)) from exc
    except outputs.OutputError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


def _kit() -> Any:
    if docs_routes._KIT is None:
        raise HTTPException(503, "The files are not set up in this copy.")
    return docs_routes._KIT


def _me() -> Person:
    return person()


def _writer() -> Person:
    who = person()
    if who.role == "viewer":
        raise HTTPException(403, "You can read here but not change anything. Ask an owner if you need to.")
    return who


def file_of(file_id: str, who: Person) -> File:
    """One file of the list, for a person who may see it. To anybody else it is not there. ``Ask`` may use this too."""
    kit = _kit()
    where, _, rest = file_id.partition("-")
    if where == "own":
        row = kit.files._row(rest, who.id)
        path, name = kit.files.path(rest, who.id)
        return name, path.read_bytes(), row["private_to"]
    if where == "made":
        made = outputs.current()
        if not made.seen_by(rest, who.id):
            raise DocError("There is no file with that id.", 404)
        found = made.file(rest)
        return found["name"], made.path(rest).read_bytes(), who.id if found["private"] else ""
    store = kit.gathered() if where == "set" and kit.gathered else None
    if store is not None:
        with store._db() as db:
            row = db.execute("SELECT name, raw FROM sources WHERE id = ?", (rest,)).fetchone()
        if row is not None:
            return row["name"], bytes(row["raw"]), ""
    raise DocError("There is no file with that id.", 404)


def _people() -> list[str]:
    """Names of the people in the company's record. They are offered to be covered wherever they stand."""
    try:
        rows = company.default_store()._all("SELECT DISTINCT name FROM people WHERE deleted_at IS NULL AND name <> '' LIMIT 20000")
    except (sqlite3.Error, company.CompanyError):
        return []
    return [str(r["name"]) for r in rows]


def report(read: file_read.FileText) -> dict[str, Any]:
    """What was read of a file, as the page shows it. What is cut here says so."""
    pages, left = [], ALL_LETTERS
    for p in read.pages:
        text = p.text[: min(LETTERS, max(left, 0))]
        left -= len(text)
        pages.append({"n": p.n, "label": p.label, "text": text, "how": p.how, "unsure": p.unsure[:200], "cut": len(text) < len(p.text)})
    check, tables = file_tools.unsure_in(read), []
    for t in file_tools.tables_in(read):
        heads, types, rows, on = file_tools.sheet_of(t)
        shown = rows[:ROWS]
        tables.append({
            "name": t.name.replace("_", " "), "columns": heads, "types": types, "rows": shown, "total": len(rows), "pages": [int(p) for p in on if p.isdigit()],
            "check": [[i, k] for i, r in enumerate(shown) for k, c in enumerate(r) if check and file_tools._squeezed(c) in check],
            "problems": file_tools.notes_of(t), "rules": t.rules[:40], "left_out": [{"row": s["row"], "why": s["reason"], "text": s.get("text") or ""} for s in t.skipped[:60]], "left_out_total": len(t.skipped),
        })  # fmt: skip
    return {"kind": read.kind, "pages": pages, "tables": tables, "problems": file_tools.problems_of(read), "inside": [n for n, _ in read.children[:100]], "unsure": sum(len(p.unsure) for p in read.pages)}


Tool = Callable[[Sequence[File], "Reader", dict[str, Any]], list[Made]]
Reader = Callable[[int], file_read.FileText]


def _each(run: Callable[[str, bytes, dict[str, Any]], Made]) -> Tool:
    return lambda files, _read, o: [run(n, d, o) for n, d, _ in files]


def _text(files: Sequence[File], read: Reader, _o: dict[str, Any]) -> list[Made]:
    return [Made(f"{file_tools.stem(n)} text.md", file_tools.text_copy(read(i))) for i, (n, _, _) in enumerate(files)]


def _tables(files: Sequence[File], read: Reader, _o: dict[str, Any]) -> list[Made]:
    return [Made(f"{file_tools.stem(n)} tables.xlsx", file_tools.tables_book(read(i))) for i, (n, _, _) in enumerate(files)]


def _together(files: Sequence[File], o: dict[str, Any], word: str) -> str:
    said = " ".join(str(o.get("name") or "").split())[:120].removesuffix(".pdf").strip()
    if said:
        return f"{said}.pdf"
    first = file_tools.stem(files[0][0])
    return f"{first} and {len(files) - 1} more.pdf" if len(files) > 1 else f"{first} {word}.pdf"


def _arrange(files: Sequence[File], _read: Reader, o: dict[str, Any]) -> list[Made]:
    plan = o.get("plan")
    if not isinstance(plan, list) or not all(isinstance(p, list) and len(p) == 3 and all(isinstance(x, int) and not isinstance(x, bool) for x in p) for p in plan):
        raise ToolError("Choose the pages first.")
    return [Made(_together(files, o, "pages"), file_tools.arrange([d for _, d, _ in files], plan))]


def _join(files: Sequence[File], _read: Reader, o: dict[str, Any]) -> list[Made]:
    return [Made(_together(files, o, "as PDF"), file_tools.join([d for _, d, _ in files]))]


TOOLS: dict[str, tuple[Tool, int]] = {  # what it does, and how many files it takes at once
    "text": (_text, 10),
    "tables": (_tables, 10),
    "cover": (lambda files, read, o: [file_tools.covered(read(0), files[0][1], o)], 1),
    "take-out": (lambda files, read, o: file_tools.take_out(read(0)), 1),
    "arrange": (_arrange, file_tools.MAX_PARTS),
    "join": (_join, file_tools.MAX_PARTS),
    "split": (lambda files, read, o: file_tools.split(*files[0][:2], o), 1),
    "numbers": (_each(file_tools.numbers), 10),
    "stamp": (_each(file_tools.stamp), 10),
    "smaller": (_each(file_tools.smaller), 10),
    "picture": (_each(file_tools.picture), 10),
    "bare": (_each(lambda n, d, o: file_tools.bare(n, d)), 10),
    "pictures": (lambda files, read, o: file_tools.pictures(*files[0][:2], o), 1),
    "search": (_each(lambda n, d, o: file_tools.searchable(n, d)), 5),
    "unlock": (_each(file_tools.unlock), 1),
}


reads = _Kept(KEEP_READS)
room = threading.Semaphore(3)  # what is worked on at once; the others wait


def key(file_id: str) -> tuple[str, str]:
    return str(_kit().folder), file_id


def read_of(file_id: str, file: File, who: Person) -> file_read.FileText:
    """What stands in a file, read once for the page, the tools and the jobs. ``file`` comes from ``file_of``, which says who may see it."""

    def make() -> file_read.FileText:
        with room:
            got = file_read.read(file[0], file[1])
        if file_id.startswith("own-") and any(p.how == "scan" for p in got.pages):
            _kit().files.words(file_id[4:], who.id, got.text)
        return got

    return reads.get(key(file_id), make)  # type: ignore[no-any-return]


def build_files_router(crew: CrewApp) -> APIRouter:
    router = APIRouter(prefix="/crew/files", dependencies=[Depends(customer_gate)])
    pages, facts = _Kept(KEEP_PAGES), _Kept(400)

    def shown(f: dict[str, Any]) -> dict[str, Any]:
        return {**f, "kind": file_tools.kind_by_name(f["name"])}

    @router.get("")
    def whole(who: Person = Depends(_me)) -> dict[str, Any]:
        return {"files": [shown(f) for f in _kit().files.listing(who.id)], "can_change": who.role != "viewer", "scans": file_scan.ready(), "most": MAX_FILE}

    @router.get("/{file_id}")
    def one(file_id: str, who: Person = Depends(_me)) -> dict[str, Any]:
        """The file as the list has it, and how many pages it has. What was read comes by itself: a scan takes a while."""
        with _plain():
            name, data, _ = file_of(file_id, who)
            f = next((f for f in _kit().files.listing(who.id) if f["id"] == file_id), None)
            if f is None:
                f = {"id": file_id, "name": name, "size": len(data), "who": "", "at": "", "origin": "made" if file_id.startswith("made-") else "setup", "note": "", "url": None, "from": [], "private": False}
        kind = file_tools.kind_of(name, data)
        out = {**f, "kind": kind, "count": 0, "sizes": [], "locked": False, "why": "", "can_change": who.role != "viewer"}
        if kind in {"pdf", "picture"}:
            try:
                got = facts.get(key(file_id), lambda: file_tools.about(data))
                out |= {"count": got["pages"], "sizes": got["sizes"], "place": bool(got.get("place")), "format": got["kind"]}
            except ToolError as exc:
                out |= {"why": str(exc), "locked": "locked with a password" in str(exc)}
        return out

    @router.get("/{file_id}/read")
    def what_was_read(file_id: str, who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            return report(read_of(file_id, file_of(file_id, who), who))

    @router.get("/{file_id}/page/{n}")
    def page(file_id: str, n: int, side: int = SIDES[1], who: Person = Depends(_me)) -> Response:
        if side not in SIDES:
            raise HTTPException(422, "There is no picture of that size.")
        with _plain():
            name, data, _ = file_of(file_id, who)
            whole_ = key(file_id)
            count = facts.get(whole_, lambda: file_tools.about(data))["pages"]
            if not 1 <= n <= count:
                raise DocError("There is no page with that number.", 404)
            some = 10 if side == SIDES[0] else 2  # the pages beside it are asked for next, and one start of the child draws them all
            first = (n - 1) // some * some + 1

            def draw() -> bool:
                wanted = list(range(first, min(first + some, count + 1)))
                for k, made in zip(wanted, file_tools.render(data, wanted, side), strict=True):
                    pages.put((*whole_, side, k), made)
                return True

            for _ in range(2):
                pages.get((*whole_, side, "block", first), draw)
                with pages.lock:
                    made = pages.made.get((*whole_, side, n))
                    if made is None:  # pushed out by others meanwhile
                        pages.made.pop((*whole_, side, "block", first), None)
                if made is not None:
                    return Response(made, media_type="image/jpeg", headers={"cache-control": "private, max-age=600", "x-content-type-options": "nosniff", "content-security-policy": "default-src 'none'"})
        raise HTTPException(503, "The page could not be drawn just now. Try again.")

    @router.get("/{file_id}/private")
    def private(file_id: str, who: Person = Depends(_me)) -> dict[str, Any]:
        """What in this file points to one person: the list to tick before a covered copy is made."""
        with _plain():
            file = file_of(file_id, who)
            read = read_of(file_id, file, who)
            with room:
                found, told = file_tools.private_in(read, file[1], _people())
        return {"found": found, "told": told, "checked": file_scan.ready()}

    @router.post("/{tool}", status_code=201)
    def work(tool: str, body: dict[str, Any] = Depends(docs_routes.big_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        if tool not in TOOLS:
            raise HTTPException(404, "There is no tool with that name.")
        run, most = TOOLS[tool]
        ids = body.pop("files", None)
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            raise HTTPException(422, "Choose a file first.")
        if len(ids) > most:
            raise HTTPException(422, f"This tool takes {most} files at once." if most > 1 else "This tool takes one file at a time.")
        kit = _kit()
        with _plain():
            files = [file_of(i, who) for i in ids]
            # A file whose words are needed is read before the work starts: reading waits for its own turn.
            read: Reader = lambda n: read_of(ids[n], files[n], who)  # noqa: E731
            if tool in {"text", "tables", "cover", "take-out"}:
                for n in range(len(files)):
                    read(n)
            with room:
                made = run(files, read, body)
            for one_ in made:
                if len(one_.data) > MAX_FILE:
                    raise ToolError(f"The result is larger than {MAX_FILE // 1048576} MB, so it was not kept. Make the file smaller first, or take fewer pages.")
            if _kit() is not kit:
                raise HTTPException(409, "Another company was opened meanwhile, so nothing was kept.")
            mine = who.id if any(p for _, _, p in files) else ""
            of = list(dict.fromkeys((i, f[0]) for i, f in zip(ids, files, strict=True)))
            kept = [kit.files.add(m.name, m.data, who.name, made_from=of, private_to=mine, note=m.note) for m in made]
        return {"files": [shown(f) for f in kept]}

    @router.delete("/{file_id}")
    def drop(file_id: str, who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            if not file_id.startswith("own-"):
                raise DocError("Only files that were added, or made on this page, can be deleted here.", 422)
            _kit().files.drop(file_id[4:], who.name, viewer=who.id)
        return {"ok": True}

    @router.post("/{file_id}/back")
    def back(file_id: str, who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            _kit().files.drop(file_id.removeprefix("own-"), who.name, back=True, viewer=who.id)
        return {"ok": True}

    return router
