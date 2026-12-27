"""Which company is open, and what belongs to it. Customer mode only.

One Crew holds one company, and refuses a second. A customer's data is kept apart by giving each
customer a copy of its own, because one running program always has something that is shared.
``CREW_MANY_COMPANIES=1`` lifts that for the owner's own test companies only. Then each still keeps
its own customers, deals, tasks, files, brand and helper chats in its own folder, and list and
search of those chats stay with the open company. The open company
is the DMS space in ``CREW_DMS_SPACE``. A page says which company it was drawn for in the
``x-netie-company`` header, so a page left open cannot write into the next company.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs

from CortexOS.crew import pointer_hands

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Message, Receive, Scope, Send

    from CortexOS.crew.store import CrewStore

SPACE_ENV = "CREW_DMS_SPACE"
HEADER = "x-netie-company"
NAME = re.compile(r"[A-Za-z0-9_-]{1,128}")
#: Held while the open company changes, and while a helper's company tool starts.
SWITCH = threading.RLock()

_CHAT = re.compile(r"/crew/(?:spaces|bots|team|trail/room|skills/in|flows/in)/([^/]+)")
#: JSON / query keys that name a chat, helper, or bot. Unknown values stay open (``is_open``).
_CHAT_KEYS = frozenset({
    "space_id", "space_ids", "room", "rooms", "room_id", "room_ids",
    "chat", "chats", "chat_id", "chat_ids",
    "helper", "helpers", "helper_id", "helper_ids",
    "bot_id", "bot_ids", "space", "from_space", "target_space",
    "thread",
})
_CONFIRM = re.compile(r"/crew/confirms/([^/]+)$")
_RUN = re.compile(r"/crew/runs/([^/]+)")
#: A press that puts what a helper made in front of the company, or lets it out. It counts only when no helper has its hands on a mouse.
_YES = re.compile(
    r"/crew/(?:(?:stock|calendar)/suggestions/[^/]+|(?:docs|tables|trail|netie/cards|flows/runs)/[^/]+/answer|(?:schedule/proposals/[^/]+/accept)|skills/[^/]+/proposals/[^/]+|apps/[^/]+/(?:ship|back|audience)|flows/[^/]+/keep|jobs/[^/]+/(?:start|accept|steps/[^/]+/(?:pass|pick)))/?"
)
MOVED = "Another company was opened since this page loaded. Load the page again."
WENT = "Another company was opened while this was made, so nothing was kept. Open the one before and ask again."
ONE_ONLY = "This Crew already belongs to a company. Another company needs a copy of its own, so their data never mixes."
NOT_YOURS = "This helper works for another company. Open that company first."
TOO_MUCH = "That is too much at once."
#: The most the guard looks through. The largest file a page takes in one piece is 60 MB, and a .json file comes as JSON too.
MOST_JSON = 64 * 1024 * 1024


class Moved(RuntimeError):
    """Another company is open than the one this was made for."""


def current() -> str:
    return os.environ.get(SPACE_ENV, "").strip()


def many_allowed() -> bool:
    return os.environ.get("CREW_MANY_COMPANIES", "").strip().lower() in {"1", "true", "yes", "on"}


@contextmanager
def still(space_id: str) -> Iterator[None]:
    """Held while something is written that took a while to make. ``Moved`` when another company was opened since."""
    with SWITCH:
        if current() != space_id:
            raise Moved(WENT)
        yield


def refuses(data_dir: Path, space_id: str) -> bool:
    """A second company in a copy that has one already."""
    mine = saved_space(data_dir)
    return bool(mine) and mine != space_id and not many_allowed()


def write_json(path: Path, value: dict[str, Any]) -> None:
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix="write-")
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump(value, out)
    os.replace(temp, path)


def _read(path: Path) -> str:
    try:
        said = str(json.loads(path.read_text(encoding="utf-8"))["space_id"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""
    return said if NAME.fullmatch(said) else ""


def space_file(data_dir: Path) -> Path:
    return data_dir / "company_space.json"


def saved_space(data_dir: Path) -> str:
    return _read(space_file(data_dir))


def _first_file(data_dir: Path) -> Path:
    return data_dir / "companies" / "first.json"


def first(data_dir: Path) -> str:
    """The company that keeps the folder an older install already had, or nothing yet."""
    return _read(_first_file(data_dir))


def _filled_from(record: Path) -> str:
    """The company an older record was really filled from. A list only looked at does not count."""
    if not record.is_file():
        return ""
    try:
        with closing(sqlite3.connect(f"{record.resolve().as_uri()}?mode=ro", uri=True, timeout=10)) as db:
            row = db.execute(
                "SELECT space_id FROM imports WHERE status = 'confirmed' ORDER BY made_at DESC LIMIT 1"
            ).fetchone()
    except sqlite3.Error:
        return ""
    return str(row[0]) if row and NAME.fullmatch(str(row[0])) else ""


def folder(data_dir: Path, space_id: str) -> Path:
    """Where one company's record, files and brand live. Never shared with another company."""
    if space_id and not NAME.fullmatch(space_id):
        raise ValueError("That is not a data space.")
    from CortexOS.crew import guest_demo

    isolated = guest_demo.workspace(data_dir, space_id)
    if isolated is not None:
        return isolated
    if not many_allowed():
        return data_dir  # one copy, one company: also what was typed in before its data was loaded
    home = data_dir / "companies"
    owner = first(data_dir)
    if not owner:
        if _first_file(data_dir).exists():  # cut off by a crash: guessing could hand one company to another
            raise ValueError("companies/first.json cannot be read. It names the company that owns this folder.")
        owner = _filled_from(data_dir / "company.db") or saved_space(data_dir) or current() or space_id
        if not owner:
            return data_dir
        home.mkdir(parents=True, exist_ok=True)
        write_json(_first_file(data_dir), {"space_id": owner})
    if not space_id or owner == space_id:
        return data_dir
    own = home / space_id
    own.mkdir(parents=True, exist_ok=True)
    return own


# -- helper chats --------------------------------------------------------------


def stamp_chats(store: CrewStore, owner: str) -> None:
    """Chats made before companies were kept apart belong to the first one."""
    if not owner:
        return
    with store._lock:
        store._db.execute("INSERT OR IGNORE INTO bot_profiles (space_id) SELECT id FROM spaces")
        store._db.execute("UPDATE bot_profiles SET company = ? WHERE company = ''", (owner,))
        store._db.commit()


def owner_of(store: CrewStore, chat_id: str) -> str:
    with store._lock:
        try:
            row = store._db.execute("SELECT company FROM bot_profiles WHERE space_id = ?", (chat_id,)).fetchone()
        except sqlite3.OperationalError:  # no helpers were ever made
            return ""
    return str(row["company"]) if row else ""


def working_for(store: CrewStore, chat_id: str) -> str | None:
    """The company a helper works for, when this copy holds several."""
    return (owner_of(store, chat_id) or None) if many_allowed() else None


def is_open(store: CrewStore, chat_id: str) -> bool:
    return not many_allowed() or owner_of(store, chat_id) in {"", current()}


def of_open(store: CrewStore, rows: list[dict[str, Any]], key: str = "id") -> list[dict[str, Any]]:
    """Chats of the open company, or not yet claimed. No filter when this copy holds one."""
    return [r for r in rows if is_open(store, str(r[key]))]


def _json_type(scope: Scope) -> bool:
    raw = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"content-type"), "")
    return raw.split(";")[0].strip().lower() == "application/json"


def _as_ids(value: Any) -> list[str]:
    if isinstance(value, str) and value:
        return [value]
    if isinstance(value, list):
        return [x for x in value if isinstance(x, str) and x]
    return []


def _ids_in(value: Any, *, depth: int = 0) -> list[str]:
    """Every chat/helper/bot id a JSON body names, nested dicts included."""
    if depth > 12 or value is None:
        return []
    found: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key in _CHAT_KEYS:
                found.extend(_as_ids(item))
            found.extend(_ids_in(item, depth=depth + 1))
    elif isinstance(value, list):
        for item in value:
            found.extend(_ids_in(item, depth=depth + 1))
    return found


async def _look(receive: Receive) -> tuple[bytes | None, Receive]:
    """What a page sends, read before the app reads it, and how the app gets it: as it came, then from the line itself,
    so it still hears when the page hangs up. ``None`` when it is more than any page sends."""
    held: list[Message] = []
    size = 0
    while True:
        message = await receive()
        held.append(message)
        size += len(message.get("body") or b"")
        if size > MOST_JSON or message["type"] != "http.request" or not message.get("more_body"):
            break

    async def again() -> Message:
        return held.pop(0) if held else await receive()

    return None if size > MOST_JSON else b"".join(m.get("body") or b"" for m in held), again


class Guard:
    """Refuses a write from a page drawn for another company, any use of another company's chat, and a yes that a helper's hands may have pressed."""

    def __init__(self, app: ASGIApp, store: CrewStore) -> None:
        self.app, self.store = app, store

    def refuses(self, scope: Scope, body: bytes = b"") -> str:
        sent = next((v.decode("latin-1") for k, v in scope["headers"] if k == HEADER.encode()), None)
        if scope["method"] not in {"GET", "HEAD", "OPTIONS"} and sent is not None and sent != current():
            return MOVED
        if scope["method"] == "POST" and _YES.fullmatch(scope["path"]) and (wait := pointer_hands.seconds_left()) > 0:
            return f"Nothing was done. A helper is using a mouse and keyboard, so this press may not be yours. Press again in {int(wait) + 1} seconds."
        chats: list[str] = []
        if chat := _CHAT.match(scope["path"]):
            chats.append(chat[1])
        query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        for key in _CHAT_KEYS:
            chats.extend(query.get(key, []))
        if found := _CONFIRM.match(scope["path"]):
            row = self.store.get_confirm(found[1])
            if row:
                chats.append(str(row["space_id"]))
        if found := _RUN.match(scope["path"]):
            row = self.store.get_run(found[1])
            if row:
                chats.append(str(row.get("space_id") or ""))
        if body:
            try:
                parsed = json.loads(body)
            except (ValueError, TypeError, RecursionError, UnicodeDecodeError):
                parsed = None
            if parsed is not None:
                chats.extend(_ids_in(parsed))
        return next((NOT_YOURS for sid in chats if sid and not is_open(self.store, sid)), "")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        from CortexOS.crew.bots import customer_mode

        if scope["type"] != "http" or not scope["path"].startswith("/crew/") or not customer_mode():
            await self.app(scope, receive, send)
            return
        body: bytes | None = b""
        if many_allowed() and scope["method"] in {"POST", "PUT", "PATCH"} and _json_type(scope):  # one company has no other to name
            body, receive = await _look(receive)
        why = TOO_MUCH if body is None else self.refuses(scope, body)
        if why:
            from starlette.responses import JSONResponse

            code = 413 if body is None else 409
            await JSONResponse({"detail": why}, status_code=code, headers={HEADER: current()})(scope, receive, send)
            return

        async def named(message: Message) -> None:
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), (HEADER.encode(), current().encode())]}
            await send(message)

        await self.app(scope, receive, named)
