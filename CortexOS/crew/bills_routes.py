"""HTTP routes of Match bills (``/crew/bills``): supplier bills against orders and deliveries. Customer mode only.

The files are the company's own list (``docs_files``), so a check is seen by everybody who has the Money right:
``access.refusal`` refuses every ``/crew`` address it does not name to a person without it. A viewer reads, a member
works. Nothing here sends, pays or changes a file.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from CortexOS.crew import (
    bills_lines,
    bills_match,
    bills_store,
    bills_work,
    docs_routes,
    file_read,
    file_tools,
    gather_read,
    mail,
    outputs,
)
from CortexOS.crew.activity_routes import customer_gate
from CortexOS.crew.bills_store import BILLS, Checks
from CortexOS.crew.docs_text import DocError
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.netie_routes import person

#: the steps of one check that a person takes on the page
_STEPS = ("files", "excel", "mail", "back", "fix", "set", "same", "tick", "without")
_made: dict[str, Checks] = {}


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


@contextmanager
def _plain() -> Iterator[None]:
    try:
        yield
    except (file_tools.ToolError, gather_read.ReadError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except DocError as exc:
        raise HTTPException(exc.code, str(exc)) from exc
    except outputs.OutputError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


def checks() -> Checks:
    """The checks of the company that is open now."""
    kit = _kit()
    here = str(kit.folder)
    if here not in _made or _made[here].files is not kit.files:
        _made.clear()
        _made[here] = Checks(kit.files)
    return _made[here]


def file_of(file_id: str) -> tuple[str, bytes]:
    """Name and bytes of one file of the list. What is in somebody's private chat is not there."""
    kit = _kit()
    where, _, rest = file_id.partition("-")
    if where == "own":
        path, name = kit.files.path(rest)
        return name, path.read_bytes()
    if where == "made":
        made = outputs.current()
        if not made.seen_by(rest, ""):
            raise DocError("There is no file with that id.", 404)
        return made.file(rest)["name"], made.path(rest).read_bytes()
    store = kit.gathered() if where == "set" and kit.gathered else None
    if store is not None:
        with store._db() as db:
            row = db.execute("SELECT name, raw FROM sources WHERE id = ?", (rest,)).fetchone()
        if row is not None:
            return row["name"], bytes(row["raw"])
    raise DocError("There is no file with that id.", 404)


def _read(file_id: str) -> tuple[str, Any, str]:
    name, data = file_of(file_id)
    try:
        if len(data) > bills_work.BIG_FILE and file_tools.kind_of(name, data) in {"sheet", "data"}:  # read apart, so that the app goes on answering
            return name, bills_work.run("read", {"name": name}, [data])[1][0], ""
        return name, file_read.read(name, data), ""
    except gather_read.ReadError as exc:
        raise DocError(f"{name}: {exc}", 422) from exc


def _listing() -> list[dict[str, Any]]:
    """Files that can go into a check, newest first. ``looks``: by its name it is an order, a delivery or a bill."""
    return [{"id": f["id"], "name": f["name"], "at": f["at"], "looks": bills_store.looks_like_one(f["name"])} for f in _kit().files.listing() if file_tools.kind_by_name(f["name"]) not in {"film", "sound", "zip", "other", "slides"}][:500]


def _mailbox() -> bool:
    try:
        return bool(mail.current()._sender_account(None))
    except Exception:  # noqa: BLE001 - no mail part here is the same as no mailbox
        return False


def build_bills_router() -> APIRouter:
    router = APIRouter(prefix="/crew/bills", dependencies=[Depends(customer_gate)])

    def shown(check_id: str, who: Person) -> dict[str, Any]:
        out = checks().view(check_id, who.id)
        have = {f["id"] for f in out["files"]}
        newer = [] if out["example"] else [f for f in _listing() if f["looks"] and f["at"] > out["at"] and f["id"] not in have]
        return {**out, "can_change": who.role != "viewer", "newer": newer[:40], "can_mail": who.role != "viewer" and _mailbox()}

    @router.get("")
    def whole(who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            return {
                "checks": checks().listing(who.id), "files": _listing(), "can_change": who.role != "viewer",
                "kinds": bills_lines.KINDS, "fields": {k: v[0] for k, v in bills_lines.FIELDS.items()},
                "titles": {k: v[0] for k, v in bills_match.KINDS.items()}, "do": bills_match.DO_THIS,
            }  # fmt: skip

    @router.post("", status_code=201)
    def new(body: dict[str, Any] = Depends(docs_routes.big_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return shown(checks().new(BILLS, body.get("files"), who, _read, title=bills_store.words_of(body.get("title"), 120, "The name")), who)

    @router.post("/example", status_code=201)
    def example(who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            return shown(checks().example(who), who)

    @router.get("/{check_id}")
    def one(check_id: str, who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            return shown(check_id, who)

    @router.get("/{check_id}/findings")
    def findings(check_id: str, start: int = 0, kind: str = "", who: Person = Depends(_me)) -> dict[str, Any]:
        """The next findings of a long check, or those of one kind. All of them are in the Excel."""
        with _plain():
            return checks().page(check_id, who.id, start, kind)

    @router.get("/{check_id}/messages")
    def messages(check_id: str, start: int = 0, who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            return checks().letters(check_id, who.id, start)

    @router.get("/{check_id}/lines")
    def lines(check_id: str, doc: str, start: int = 0, who: Person = Depends(_me)) -> dict[str, Any]:
        with _plain():
            return checks().lines(check_id, doc, start, who.id)

    @router.post("/{check_id}/{what}")
    def change(check_id: str, what: str, body: dict[str, Any] = Depends(docs_routes.big_json), who: Person = Depends(_writer)) -> dict[str, Any]:
        store = checks()
        with _plain():
            if what not in _STEPS:
                raise HTTPException(404, "There is no step with that name.")
            if what == "files":
                added = store.add(check_id, body.get("files"), who, _read)
                return {**shown(check_id, who), "added": added}
            if what == "excel":
                return {"file": store.excel(check_id, who)}
            if what == "mail":
                return _mail(store, check_id, body, who)
            if what == "back":
                store.drop(check_id, who, back=True)
                return {"ok": True}
            {
                "fix": lambda: store.fix(check_id, body, who), "set": lambda: store.set(check_id, body, who), "same": lambda: store.same(check_id, body.get("line"), body.get("key"), who), "without": lambda: store.without(check_id, str(body.get("file") or ""), who),
                "tick": lambda: store.tick(check_id, body.get("ids"), body.get("state"), body.get("reason"), who),
            }[what]()  # fmt: skip
            return shown(check_id, who)

    @router.delete("/{check_id}")
    def drop(check_id: str, who: Person = Depends(_writer)) -> dict[str, Any]:
        with _plain():
            checks().drop(check_id, who)
        return {"ok": True}

    return router


def _mail(store: Checks, check_id: str, body: Mapping[str, Any], who: Person) -> dict[str, Any]:
    """The message to one supplier as a draft in Mail, or as a file that opens in a mail program. It is never sent from here."""
    if not isinstance(body.get("supplier"), str) or not store.letters(check_id, who.id, only=body["supplier"])["messages"]:
        raise DocError("There is no message for that supplier any more.", 404)
    subject, text = body.get("subject"), body.get("text")
    if not isinstance(subject, str) or not isinstance(text, str) or not subject.strip() or not text.strip() or len(subject) > 200 or len(text) > 50_000:
        raise DocError("Write a subject and the words of the message.", 422)
    if not _mailbox():
        return {"name": f"{' '.join(subject.split())[:80]}.eml", "mail": outputs.build_mail(subject, text).decode("utf-8", "replace")}
    try:
        return {"draft": mail.current().new_draft({"subject": subject, "body": text}, who.name)["id"]}
    except mail.MailError as exc:
        raise DocError(str(exc), 422) from exc


__all__ = ["build_bills_router", "checks", "file_of"]
