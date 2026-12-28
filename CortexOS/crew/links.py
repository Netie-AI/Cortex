"""One resolver for every kind of thing: what a link shows, and to whom.

    links.resolve(refs, person)     -> {ref: face}
    links.about(ref, person)        -> the face with its facts, for the small card and for the page of a thing
    links.found_in(text, person)    -> where a text names things: [{a, b, ref}] or [{a, b, many: [refs]}]
    links.back(ref, person)         -> what links here, newest first

A ref is ``kind/id`` (``links_text.py``). Each kind has one row in ``KINDS``: the part of the app it belongs to, and the function
that reads its rows. That function is where the rights are, and it asks the rule of the store itself, never one of its own.

**What nobody may learn here.** A thing of somebody else, a thing this person's role does not reach, and an id that never was give the
very same answer, ``HIDDEN``, and give it before anything else about the thing is read. So neither the words, a state, a
count, an error nor the time it takes says which of the three it is. "Gone" is said only of what this person could see.
A name found in a text counts only what the reader may see, also when it decides whether a name is only one thing.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from CortexOS.crew import (
    apps,
    bots,
    calendar_store,
    companies,
    company,
    day,
    docs_store,
    film,
    find_index,
    flow_make,
    links_text,
    machines,
    mail,
    meetings,
    outputs,
    past_work,
    questions,
    signin,
    skills_store,
    stock,
    tables_store,
    trail,
    web_store,
)
from CortexOS.crew.netie_brain import COMPANY_ROOM, BrainError, Person
from CortexOS.crew.outputs_figures import OutputError

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

MAX_REFS = 400
MAX_TEXTS = 600
Face = dict[str, Any]
Seen = dict[str, Face]  # by id: a face, or one with "gone". What is not in it is hidden

HIDDEN: Face = {"hidden": True, "name": "something you cannot open"}
LOST: Face = {"lost": True, "name": "something that could not be read just now"}
#: A store that cannot be read stops its own kind only. Its words never go out: they could say what it was about.
_BROKEN = (sqlite3.Error, OSError, KeyError, ValueError, TypeError, IndexError, BrainError, OutputError)

_crew: CrewApp | None = None


def _nothing() -> Any:
    return None


_figures: Callable[[], Mapping[str, Any] | None] = _nothing
_gathered: Callable[[], Any] = _nothing


def configure(crew: CrewApp, *, figures: Callable[[], Mapping[str, Any] | None] | None = None, gathered: Callable[[], Any] | None = None) -> None:
    """``figures`` gives the business view that is at hand, or nothing. It never waits."""
    global _crew, _figures, _gathered
    _crew, _figures, _gathered = crew, figures or _nothing, gathered or _nothing


def nobody() -> Person:
    """For a job, or a list that everybody gets: what the whole company may see and nothing more."""
    return Person(past_work.COMPANY, "", signin.VIEWER)


def somebody(person_id: str) -> Person:
    """The person behind an id, as strict as can be: a role is only believed of the one who asks right now."""
    here = signin.current()
    if here is not None and here.id == person_id:
        return Person(here.id, here.name, here.role)
    return Person(person_id, person_id, signin.VIEWER if signin.enabled() else signin.OWNER)


# -- small words ---------------------------------------------------------------------------------------


def _one(value: Any, limit: int = 160) -> str:
    """A name as one line, without signs that turn the direction of the words round it."""
    text = " ".join("".join(c if c.isprintable() else " " for c in str(value or "")[: limit * 3]).split())
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def nice(d: date | None, today: date | None = None) -> str:
    today = today or day.today()
    if d is None:
        return ""
    near = {0: "today", 1: "tomorrow", -1: "yesterday"}.get((d - today).days)
    return near or f"{d.day} {d:%b}" + ("" if d.year == today.year else f" {d.year}")


def _at(stamp: Any) -> str:
    """A time of ours as a day on the company's clock."""
    try:
        when = datetime.fromisoformat(str(stamp))
    except ValueError:
        return ""
    return nice(when.astimezone(bots.zone(bots.DEFAULT_TZ)).date() if when.tzinfo else when.date())


def _many(n: int, one: str, many: str = "") -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def _marks(ids: Sequence[Any]) -> str:
    return ", ".join("?" * len(ids))


def _fact(label: str, text: Any, **more: Any) -> dict[str, Any] | None:
    """One line of a card. ``ref`` makes it a chip, ``who`` a person or helper, ``money`` an amount with its currency."""
    return {"label": label, "text": _one(text, 300), **more} if text or more.get("ref") or more.get("who") or more.get("money") else None


# -- each kind: the rows this person may see. A thing that is not in the answer is hidden --------------------


def _records(kind: str, shape: Callable[[Mapping[str, Any]], Face]) -> Callable[[Sequence[str], Person], Seen]:
    def read(ids: Sequence[str], _me: Person) -> Seen:
        rows = company.default_store()._all(f"SELECT * FROM {kind} WHERE id IN ({_marks(ids)})", ids)  # noqa: S608 - fixed names only
        return {r["id"]: {**shape(r), **({"gone": True} if r["deleted_at"] else {})} for r in rows}

    return read


def _account(r: Mapping[str, Any]) -> Face:
    state = {"prospect": "prospect", "past": "past"}.get(r["status"], "")
    return {"name": r["name"], "state": state, "go": f"customers/{r['id']}"}


def _task(r: Mapping[str, Any]) -> Face:
    due = _day(r["due_on"])
    if r["status"] == "done":
        state, tone = "done", "good"
    elif due and due < day.today():
        state, tone = "late", "late"
    else:
        state, tone = {"doing": ("doing", "busy"), "waiting": ("waiting", "wait")}.get(r["status"], ("open", "open"))
    return {"name": r["title"], "state": state, "tone": tone}


_STAGE = {"lead": ("new", "open"), "talking": ("talking", "busy"), "quoted": ("quoted", "wait"), "won": ("won", "good"), "lost": ("lost", "off")}
_PROJECT = {"planned": ("planned", "open"), "active": ("going on", "busy"), "paused": ("paused", "wait"), "done": ("done", "good")}


def _deal(r: Mapping[str, Any]) -> Face:
    state, tone = _STAGE.get(r["stage"], ("", ""))
    return {"name": r["title"], "state": state, "tone": tone}


def _project(r: Mapping[str, Any]) -> Face:
    state, tone = _PROJECT.get(r["status"], ("", ""))
    return {"name": r["title"], "state": state, "tone": tone, "go": f"plan?project={r['id']}"}


def _note(r: Mapping[str, Any]) -> Face:
    words = links_text.plain(str(r["text"]).strip().split("\n")[0])
    if len(words) > 48:
        words = words[:48].rsplit(" ", 1)[0].rstrip(" ,.;:(") + "..."
    return {"name": words.rstrip(".") if not words.endswith("...") else words, "state": _at(r["created_at"])}


def _docs(ids: Sequence[str], _me: Person) -> Seen:
    with docs_store.current().db() as db:
        rows = db.execute(f"SELECT id, title, gone_at, (SELECT COUNT(*) FROM changes c WHERE c.doc_id = docs.id AND c.state = 'waiting') AS waits FROM docs WHERE id IN ({_marks(ids)})", ids).fetchall()  # noqa: S608
    return {r["id"]: {"name": r["title"] or docs_store.UNTITLED, "state": "to look at" if r["waits"] else "", "tone": "wait" if r["waits"] else "", "gone": bool(r["gone_at"]), "go": f"docs/{r['id']}"} for r in rows}


def _tables(ids: Sequence[str], _me: Person) -> Seen:
    rows = tables_store.current().all(f"SELECT t.id, t.name, t.gone_at, (SELECT COUNT(*) FROM rows r WHERE r.table_id = t.id AND r.gone_at IS NULL) AS n FROM tables t WHERE t.id IN ({_marks(ids)})", ids)  # noqa: S608
    return {r["id"]: {"name": r["name"], "state": _many(r["n"], "row"), "gone": bool(r["gone_at"]), "go": f"tables/{r['id']}"} for r in rows}


def _rows(ids: Sequence[str], _me: Person) -> Seen:
    store = tables_store.current()
    want = {i.partition(".")[2]: i for i in ids}
    found = store.all(f"SELECT r.id, r.table_id, r.gone_at, t.name, t.gone_at AS away FROM rows r JOIN tables t ON t.id = r.table_id WHERE r.id IN ({_marks(want)})", list(want))  # noqa: S608
    out: Seen = {}
    for r in found:
        if want[r["id"]] != f"{r['table_id']}.{r['id']}":
            continue
        gone = bool(r["gone_at"] or r["away"])
        with store.lock:
            name = "A row" if gone else store.sheets.title(r["table_id"], r["id"])
        out[want[r["id"]]] = {"name": name or "No name", "state": f"in {_one(r['name'], 40)}", "gone": gone, "go": f"tables/{r['table_id']}?row={r['id']}"}
    return out


def _mail(ids: Sequence[str], _me: Person) -> Seen:
    rows = mail.current().store.rows(f"SELECT id, subject, kind, done_message, last_message FROM threads WHERE count > 0 AND id IN ({_marks(ids)})", [int(i) for i in ids])  # noqa: S608
    out: Seen = {}
    for r in rows:
        done, wants = r["done_message"] >= r["last_message"], r["kind"] == "reply"
        out[str(r["id"])] = {"name": r["subject"] or "No subject", "state": "done" if done else "to answer" if wants else "", "tone": "good" if done else "wait" if wants else "", "go": f"mail/{r['id']}?in=all"}
    return out


def _drafts(ids: Sequence[str], _me: Person) -> Seen:
    rows = mail.current().store.rows(
        f"SELECT d.id, d.subject, d.state, d.thread_id, (SELECT o.state FROM outbox o WHERE o.draft_id = d.id ORDER BY o.id DESC LIMIT 1) AS sent FROM drafts d WHERE d.id IN ({_marks(ids)})", [int(i) for i in ids],  # noqa: S608
    )  # fmt: skip
    said = {"waiting": ("goes out soon", "busy"), "sending": ("going out", "busy"), "sent": ("sent", "good"), "unknown": ("not known if sent", "late")}
    out: Seen = {}
    for r in rows:
        state, tone = said.get(r["sent"] or "", ("sent", "good") if r["state"] == "sent" else ("draft", "wait"))
        out[str(r["id"])] = {"name": r["subject"] or "No subject", "state": state, "tone": tone, "gone": r["state"] == "gone", "go": f"mail/{r['thread_id']}?in=all" if r["thread_id"] else f"mail/draft-{r['id']}"}
    return out


def _events(ids: Sequence[str], me: Person) -> Seen:
    store = calendar_store.current()
    with store._open() as db:
        rows = db.execute(f"SELECT * FROM events WHERE id IN ({_marks(ids)})", ids).fetchall()  # noqa: S608
    out: Seen = {}
    if not rows:
        return out
    zone, now = calendar_store.zone(store.home), store.now()
    for r in rows:
        if not store.sees(r, me.id):
            continue
        on = calendar_store.day_of(r["start_at"]) if r["all_day"] else calendar_store.to_wall(r["start_at"], zone).date()
        over = not r["repeat"] and r["end_at"] <= now
        clock = "" if r["all_day"] else f" {calendar_store.to_wall(r['start_at'], zone):%H:%M}"
        out[r["id"]] = {"name": r["title"], "state": "repeats" if r["repeat"] else "over" if over else nice(on) + clock, "tone": "off" if over else "", "gone": bool(r["gone_at"]), "go": f"calendar/{r['id']}"}
    return out


def _items(ids: Sequence[str], _me: Person) -> Seen:
    rows = stock.current().all(f"SELECT i.*, (SELECT COALESCE(SUM(qty), 0) FROM held h WHERE h.item = i.id) AS there FROM items i WHERE i.id IN ({_marks(ids)})", ids)  # noqa: S608
    out: Seen = {}
    for r in rows:
        low = r["low"] is not None and r["there"] <= r["low"]
        out[r["id"]] = {"name": r["name"], "state": "none left" if not r["there"] else stock.many(r["there"], r["unit"]) + (", low" if low else ""), "tone": "late" if low or not r["there"] else "", "gone": bool(r["gone_at"]), "go": f"stock/items/{r['id']}"}
    return out


def _machines(ids: Sequence[str], _me: Person) -> Seen:
    """As the page Machines says it now: an old reading is never "runs" here either."""
    out: Seen = {}
    for i in ids:
        if c := machines.current().card_for_link(i):
            out[i] = {"name": c["name"], "state": str(c["state"]).lower(), "tone": {"bad": "late", "ask": "wait", "good": "good"}.get(c["tone"], ""), "gone": False, "go": c["go"]}
    return out


def _places(ids: Sequence[str], _me: Person) -> Seen:
    rows = stock.current().all(f"SELECT p.*, (SELECT COUNT(*) FROM held h WHERE h.place = p.id AND h.qty > 0) AS n FROM places p WHERE p.id IN ({_marks(ids)})", ids)  # noqa: S608
    return {r["id"]: {"name": r["code"], "state": _many(r["n"], "lot") if r["n"] else "empty", "gone": bool(r["gone_at"]), "go": f"stock?at={r['id']}"} for r in rows}


def _orders(ids: Sequence[str], _me: Person) -> Seen:
    rows = stock.current().all(f"SELECT * FROM orders WHERE id IN ({_marks(ids)})", ids)  # noqa: S608
    out: Seen = {}
    for r in rows:
        due = _day(r["due"])
        state, tone = ("done", "good") if r["closed_at"] else ("late", "late") if due and due < day.today() else ("open", "open")
        out[r["id"]] = {"name": f"Order {r['n']}, {r['party']}", "state": state, "tone": tone}
    return out


def _flows(ids: Sequence[str], me: Person) -> Seen:
    store = flow_make.current()
    with store.db() as db:
        rows = [r for r in db.execute(f"SELECT * FROM flows WHERE id IN ({_marks(ids)})", ids).fetchall() if store._sees(r, me)]  # noqa: S608
        if not rows:
            return {}
        names = {r["flow_id"]: r["name"] for r in db.execute(f"SELECT v.flow_id, json_extract(v.body, '$.name') AS name FROM versions v JOIN flows f ON f.id = v.flow_id AND f.version = v.n WHERE f.id IN ({_marks(rows)})", [r["id"] for r in rows])}  # noqa: S608
        last = {r["flow_id"]: r["state"] for r in db.execute(f"SELECT flow_id, state, MAX(rowid) FROM runs WHERE owner IN ('', ?) AND flow_id IN ({_marks(rows)}) GROUP BY flow_id", [me.id, *(r["id"] for r in rows)])}  # noqa: S608
    said = {flow_make.GOING: ("working", "busy"), flow_make.ASKS: ("asks you", "wait"), flow_make.WAITS: ("waits for a day", "wait"), flow_make.STOPPED: ("stopped", "late")}
    out: Seen = {}
    for r in rows:
        state, tone = said.get(last.get(r["id"], ""), ("", "") if r["kept"] else ("a drawing", ""))
        out[r["id"]] = {"name": names.get(r["id"]) or "Work", "state": state, "tone": tone, "gone": bool(r["gone_at"]), "go": f"flows/{r['id']}"}
    return out


_JOB = {"waiting": ("waiting", "open"), "working": ("working", "busy"), "checking": ("working", "busy"), "running": ("working", "busy"), "needs_you": ("needs you", "wait"), "paused": ("paused", "wait"), "done": ("done", "good"), "failed": ("failed", "late"), "stopped": ("stopped", "off"), "unknown": ("broke off", "late")}  # fmt: skip


def _jobs(ids: Sequence[str], _me: Person) -> Seen:
    """A job is the company's (``trail_routes``). The private thread it was asked for in is not named here at all."""
    book = trail.current()
    book.settle()
    with book.db() as db:
        rows = db.execute(f"SELECT id, title, stopped FROM trails WHERE id IN ({_marks(ids)})", ids).fetchall()  # noqa: S608
        steps: dict[str, list[str]] = {}
        for s in db.execute(f"SELECT trail, state FROM steps WHERE trail IN ({_marks(ids)}) ORDER BY n", ids):  # noqa: S608
            steps.setdefault(s["trail"], []).append(s["state"])
    out: Seen = {}
    for r in rows:
        state, tone = _JOB.get(trail.whole_state(steps.get(r["id"], []), bool(r["stopped"])), ("", ""))
        out[r["id"]] = {"name": r["title"], "state": state, "tone": tone, "go": f"trail/{r['id']}"}
    return out


def _web(ids: Sequence[str], me: Person) -> Seen:
    jobs = list({i.partition(".")[0] for i in ids})
    with web_store.current().db() as db:
        rows = {r["id"]: r for r in db.execute(f"SELECT id, kind, title, state FROM jobs WHERE owner IN ('', ?) AND id IN ({_marks(jobs)})", [me.id, *jobs])}  # noqa: S608
    out: Seen = {}
    for i in ids:
        if r := rows.get(i.partition(".")[0]):
            state, tone = _JOB.get(r["state"], ("", ""))
            out[i] = {"name": r["title"], "state": state, "tone": tone, "go": f"web/collect/{r['id']}" if r["kind"] == "collect" else f"web/{r['id']}"}
    return out


def _apps(ids: Sequence[str], me: Person) -> Seen:
    store = apps.current()
    out: Seen = {}
    for r in store._all(f"SELECT * FROM apps WHERE id IN ({_marks(ids)})", ids):  # noqa: S608
        if store.opens(r, me) and not (r["live"] is None and me.role == signin.VIEWER):
            out[r["id"]] = {"name": r["title"], "state": "shipped" if r["live"] is not None else "draft", "tone": "good" if r["live"] is not None else "wait", "gone": bool(r["gone_at"]), "go": f"apps/{r['id']}"}
    return out


def _films(ids: Sequence[str], me: Person) -> Seen:
    with film.current().db() as db:
        rows = db.execute(f"SELECT id, title, state FROM films WHERE private_to IN ('', ?) AND id IN ({_marks(ids)})", [me.id, *ids]).fetchall()  # noqa: S608
    said = {film.DRAFT: ("draft", "wait"), film.MAKING: ("being made", "busy"), film.DONE: ("done", "good"), film.HELD: ("look at it", "wait"), film.FAILED: ("failed", "late"), film.STOPPED: ("stopped", "off"), film.UNKNOWN: ("broke off", "late")}
    return {r["id"]: {"name": r["title"], **dict(zip(("state", "tone"), said.get(r["state"], ("", "")), strict=True)), "go": f"films/{r['id']}"} for r in rows}


_FILE = {"pptx": "slides", "xlsx": "workbook", "xlsm": "workbook", "csv": "table", "tsv": "table", "docx": "document", "pdf": "PDF", "eml": "email draft", "mp4": "video", "webm": "video", "png": "picture", "jpg": "picture", "jpeg": "picture", "webp": "picture", "gif": "picture", "md": "text", "txt": "text"}


def _files(ids: Sequence[str], me: Person) -> Seen:
    by: dict[str, list[str]] = {}
    for i in ids:
        by.setdefault(i.partition("-")[0], []).append(i.partition("-")[2])
    rows: list[tuple[str, str, bool, str]] = []
    if want := by.get("made"):
        with outputs.current()._db() as db:
            rows += [(f"made-{r['id']}", r["name"], False, f"/crew/outputs/files/{r['id']}") for r in db.execute(f"SELECT id, name FROM files WHERE private_to IN ('', ?) AND id IN ({_marks(want)})", [me.id, *want])]  # noqa: S608
    if want := by.get("own"):
        with docs_store.current().db() as db:
            rows += [(f"own-{r['id']}", r["name"], bool(r["gone_at"]), f"/crew/docs/files/{r['id']}") for r in db.execute(f"SELECT id, name, gone_at FROM files WHERE id IN ({_marks(want)})", want)]  # noqa: S608
    if (want := by.get("set")) and (kept := _gathered()) is not None:
        with kept._db() as db:
            rows += [(f"set-{r['id']}", r["name"], False, "") for r in db.execute(f"SELECT id, name FROM sources WHERE id IN ({_marks(want)})", want)]  # noqa: S608
    return {i: {"name": name, "state": _FILE.get(name.rsplit(".", 1)[-1].lower(), "file"), "gone": gone, "url": url} for i, name, gone, url in rows}


_lines: tuple[Any, dict[str, Any]] = (None, {})


def headlines() -> dict[str, Any] | None:
    """Every figure as one line, worked out once for one reading of the figures. None while they are not at hand."""
    global _lines
    from CortexOS.crew import docs_routes, outputs_figures

    view = _figures()
    if view is None:
        return None
    if _lines[0] is not view:
        tiles = {str(t.get("id")): t for t in view.get("tiles") or [] if isinstance(t, Mapping)}
        heads = {i: docs_routes.headline(f) for i, f in outputs_figures.read(view).items()}
        _lines = (view, {i: (t, heads.get(i)) for i, t in tiles.items()})
    return _lines[1]


def _figure(ids: Sequence[str], _me: Person) -> Seen:
    known = headlines()
    if known is None:  # being read behind the page. It says so, and the page asks once more
        return {i: {"name": "A figure", "state": "being read", "wait": True, "go": f"numbers?figure={i}"} for i in ids}
    out: Seen = {}
    for i in ids:
        if i in known:
            tile, head = known[i]
            ok = tile.get("status") == "ok"
            out[i] = {"name": tile.get("title") or "A figure", "state": (head or {}).get("text") or ("" if ok else "not ready"), "go": f"numbers?figure={i}"}
    return out


def _spaces(ids: Sequence[str], me: Person, *, chats: bool) -> Seen:
    """A helper and a chat are the same row here: a chat with nobody's name on it is a helper's own."""
    if _crew is None or getattr(_crew, "store", None) is None:
        return {}
    from CortexOS.crew.netie_routes import several

    data = bots.BotStore(_crew.store)
    rows = data._read(f"SELECT s.id, s.title, s.archived, COALESCE(p.room, '') AS room, COALESCE(p.page, '') AS page, COALESCE(p.own, '') AS own FROM spaces s LEFT JOIN bot_profiles p ON p.space_id = s.id WHERE s.id IN ({_marks(ids)})", tuple(ids))  # noqa: S608
    out: Seen = {}
    for r in rows:
        room = r["room"]
        if room not in {"", COMPANY_ROOM, me.id} or not companies.is_open(_crew.store, r["id"]):
            continue
        busy = not r["archived"] and _busy(r["id"])
        if not chats and room:
            continue
        go = re.sub(r"^netie", "messages/netie", bots.page_of_chat(r["id"], r))
        name = r["title"] if not chats or room != COMPANY_ROOM else "Everyone" if several(_crew.settings.data_dir) else "Netie"
        out[r["id"]] = {"name": (f"Chat with {name}" if chats and not room else name), "state": "working" if busy else "", "tone": "busy" if busy else "", "gone": bool(r["archived"]), "go": go}
    return out


def _busy(space: str) -> bool:
    try:
        return bool(_crew and _crew.runtime._space_run.get(space))
    except AttributeError:
        return False


def _skills(ids: Sequence[str], me: Person) -> Seen:
    rows = skills_store.current().rows(f"SELECT id, owner, parts, gone_at FROM skills WHERE owner IN ('', ?) AND id IN ({_marks(ids)})", (me.id, *ids))  # noqa: S608
    return {r["id"]: {"name": json.loads(r["parts"])["title"], "state": "only yours" if r["owner"] else "", "gone": bool(r["gone_at"]), "go": f"skills/{r['id']}"} for r in rows}


def _past(ids: Sequence[str], me: Person) -> Seen:
    book = past_work.current()
    with book.view() as db:
        rows = db.execute(f"SELECT id, title, at, newest, newest_open, owner FROM docs WHERE {book.SEEN} AND id IN ({_marks(ids)})", [me.id, *ids]).fetchall()  # noqa: S608
    return {r["id"]: {"name": r["title"], "state": "" if (r["newest"] if r["owner"] == me.id else r["newest_open"]) else "an older version", "tone": "off", "go": f"past/doc/{r['id']}"} for r in rows}


def _asked(ids: Sequence[str], me: Person) -> Seen:
    if _crew is None or getattr(_crew, "store", None) is None:
        return {}
    found = questions.store_for(_crew.settings.data_dir).rows(f"id IN ({_marks(ids)}) AND company IN ('', ?)", (*ids, companies.current()))
    chats = _spaces(list({q["space_id"] for q in found}) or ["-"], me, chats=True)  # also when there is none, so that both answers take the same time
    said = {"open": ("waits for an answer", "wait"), "skipped": ("skipped", "off")}
    out: Seen = {}
    for q in found:
        if (chat := chats.get(q["space_id"])) and not chat.get("gone"):
            state, tone = said.get(q["state"], ("answered", "good"))
            out[q["id"]] = {"name": q["question"], "state": state, "tone": tone, "go": chat["go"]}
    return out


def _meetings(ids: Sequence[str], me: Person) -> Seen:
    """Private until its owner shares it."""
    out: Seen = {}
    for i in ids:
        try:
            m = meetings.current().get(i, me.id)
        except meetings.MeetingError:
            continue
        out[i] = {"name": meetings.title_of(m), "state": "" if m["shared"] else "only yours", "go": f"meetings/{i}"}
    return out


def _code(ids: Sequence[str], _me: Person) -> Seen:
    out: Seen = {}
    for i in ids:
        if at := links_text.code_of("code/" + i):
            lines = f"L{at['from']}" + (f"-{at['to']}" if at["to"] != at["from"] else "") if at["from"] else ""
            address = f"https://github.com/{at['owner']}/{at['repo']}/blob/{at['at'] or 'HEAD'}/{i.split('/', 2)[2].split('?')[0].split('#')[0]}"
            out[i] = {"name": str(at["path"]).rsplit("/", 1)[-1], "state": lines, "url": address + (f"#L{at['from']}-L{at['to']}" if at["from"] else ""), "away": True, "more": f"{at['owner']}/{at['repo']}"}
    return out


@dataclass(frozen=True)
class Kind:
    word: str  # what it is, on the card
    icon: str
    part: str  # the part of the app: who may not read that sees no chip of it either
    read: Callable[[Sequence[str], Person], Seen]
    find: str = ""  # its name in the one search


KINDS: dict[str, Kind] = {
    "accounts": Kind("Customer", "customers", "/crew/company", _records("accounts", _account), "customer"),
    "people": Kind("Person", "person", "/crew/company", _records("people", lambda r: {"name": r["name"], "state": _one(r["role"], 40)}), "person"),
    "deals": Kind("Deal", "deals", "/crew/company", _records("deals", _deal), "deal"),
    "tasks": Kind("Task", "tasks", "/crew/company", _records("tasks", _task), "task"),
    "projects": Kind("Project", "plan", "/crew/company", _records("projects", _project), "project"),
    "notes": Kind("Note", "edit", "/crew/company", _records("notes", _note), "note"),
    "docs": Kind("Doc", "docs", "/crew/docs", _docs, "doc"),
    "tables": Kind("Table", "tables", "/crew/tables", _tables, "table"),
    "rows": Kind("Row", "tables", "/crew/tables", _rows),
    "mail": Kind("Letter", "mail", "/crew/mail", _mail, "mail"),
    "drafts": Kind("Draft of a letter", "mail", "/crew/mail", _drafts),
    "events": Kind("In the calendar", "calendar", "/crew/calendar", _events, "event"),
    "items": Kind("Item", "stock", "/crew/stock", _items, "item"),
    "places": Kind("Place", "stock", "/crew/stock", _places),
    "orders": Kind("Order", "stock", "/crew/stock", _orders, "order"),
    "machines": Kind("Machine", "machines", "/crew/machines", _machines),
    "flows": Kind("Flow", "flows", "/crew/flows", _flows, "flow"),
    "jobs": Kind("Job", "trail", "/crew/trail", _jobs),
    "apps": Kind("App", "apps", "/crew/apps", _apps, "app"),
    "films": Kind("Film", "films", "/crew/film", _films, "film"),
    "files": Kind("File", "file", "/crew/docs", _files, "file"),
    "figures": Kind("Figure", "numbers", "/crew/company", _figure),
    "helpers": Kind("Helper", "helpers", "/crew/bots", lambda ids, me: _spaces(ids, me, chats=False), "helper"),
    "chats": Kind("Chat", "messages", "/crew/bots", lambda ids, me: _spaces(ids, me, chats=True)),
    "skills": Kind("Skill", "skills", "/crew/skills", _skills, "skill"),
    "past": Kind("Past work", "past", "/crew/past", _past, past_work.KIND),
    "questions": Kind("Question", "messages", "/crew/questions", _asked),
    "web": Kind("Online", "web", "/crew/web", _web),
    "meetings": Kind("Meeting", "mic", "/crew/meetings", _meetings),
    "code": Kind("Code", "code", "/crew/docs", _code),
}
REF_KIND = {k.find: name for name, k in KINDS.items() if k.find}
_lost_said: set[str] = set()


def resolve(refs: Iterable[Any], person: Person) -> dict[str, Face]:
    """A face for each ref. What is not one, not there or not for this person is ``HIDDEN``, all three alike."""
    want: dict[str, list[str]] = {}
    out: dict[str, Face] = {}
    for ref in refs:
        if not isinstance(ref, str) or ref in out:
            continue
        kind, rid = links_text.split(ref)
        out[ref] = HIDDEN
        if kind in KINDS and signin.may(person.role, "GET", KINDS[kind].part):
            want.setdefault(kind, []).append(rid)
        if len(out) >= MAX_REFS:
            break
    for kind, ids in want.items():
        about = KINDS[kind]
        try:
            seen = about.read(ids, person)
        except _BROKEN:
            if kind not in _lost_said:  # once: a page asks again every few seconds
                _lost_said.add(kind)
                log.exception("links: %s could not be read", kind)
            out.update({f"{kind}/{i}": LOST for i in ids})
            continue
        for rid, face in seen.items():
            ref = f"{kind}/{rid}"
            name = _one(face["name"]) or about.word
            if face.get("gone"):
                out[ref] = {"ref": ref, "kind": kind, "word": about.word, "icon": about.icon, "name": name, "state": "gone", "tone": "off", "gone": True}
                continue
            out[ref] = {"ref": ref, "kind": kind, "word": about.word, "icon": about.icon, "name": name, "state": _one(face.get("state"), 48), "tone": face.get("tone") or "", "go": face.get("go") or ("" if face.get("away") else f"thing/{ref}"),
                        **{k: face[k] for k in ("url", "away", "wait", "more") if face.get(k)}}  # fmt: skip
    return out


def visible(ref: str, person_id: str) -> bool:
    face = resolve([ref], somebody(person_id))[ref]
    return not (face.get("hidden") or face.get("lost") or face.get("gone"))


# -- names in a text ------------------------------------------------------------------------------------------------

#: Names that may be linked when they stand alone in a text. One word is only enough for those that are called by one.
NAMED = ("customer", "person", "deal", "task", "project", "doc", "table", "item", "flow", "app", "film", "skill", "helper")
ONE_WORD = frozenset({"customer", "person", "project", "helper"})
_CJK = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af"
# Combining marks (Mn, Mc) sit in the word. Python \w leaves them out, so a Hindi or Tamil name never matched.
_MARK = "".join(chr(i) for i in range(0x110000) if unicodedata.category(chr(i)) in {"Mn", "Mc"})
_WORD = re.compile(rf"[{_CJK}][{_MARK}]*|(?:[^\W_{_CJK}]|[{_MARK}])+")
_GAP = re.compile(r"[ \t\u00a0&.,'\u2019/()+-]{0,4}")
MAX_WORDS = 14
MAX_TEXT = 120_000


class _Names:
    """Every name in the index of one company, by its first word. Made again when one of them changed."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.mark: tuple[Any, ...] = ()
        self.first: dict[str, list[tuple[tuple[str, ...], list[tuple[str, str, str, str]]]]] = {}

    def fresh(self, index: find_index.FindIndex) -> dict[str, list[tuple[tuple[str, ...], list[tuple[str, str, str, str]]]]]:
        index.catch_up()
        kinds = _marks(NAMED)
        row = index.rows(f"SELECT COUNT(*) AS c, COALESCE(MAX(n), 0) AS m FROM may WHERE kind IN ({kinds})", NAMED)[0]  # noqa: S608
        mark = (str(index.path), id(index), row["c"], row["m"])
        with self.lock:
            if mark == self.mark:
                return self.first
        by: dict[tuple[str, ...], list[tuple[str, str, str, str]]] = {}
        for r in index.rows(f"SELECT m.kind, m.who, i.id, i.title FROM may m JOIN items i ON i.n = m.n WHERE m.kind IN ({kinds})", NAMED):  # noqa: S608
            words = tuple(_WORD.findall(find_index._fold(r["title"])))
            if not words or len(words) > MAX_WORDS:
                continue
            letters = sum(len(w) for w in words)
            han = all(re.match(f"[{_CJK}]", w) for w in words)
            if (len(words) == 1 and (r["kind"] not in ONE_WORD or letters < 4 or words[0].isdigit())) or (han and letters < 3) or letters < 4 and not han:
                continue
            by.setdefault(words, []).append((f"{REF_KIND[r['kind']]}/{r['id']}", r["who"], r["title"], r["kind"]))
        first: dict[str, list[Any]] = {}
        for words, things in by.items():
            first.setdefault(words[0], []).append((words, things))
        for xs in first.values():
            xs.sort(key=lambda x: -len(x[0]))  # the longest name wins
        with self.lock:
            self.mark, self.first = mark, first
        return first


_names = _Names()


def _exact(text: str, a: int, b: int, title: str) -> bool:
    """A name of one word is a name only when it is written as one: "Bright" is not "bright"."""
    said = text[a:b]
    return said == title.strip() and (said[:1].isupper() or not said[:1].isascii())


def _named(text: str, taken: list[links_text.Span], person_id: str, first: Mapping[str, Any]) -> list[tuple[int, int, list[str]]]:
    out: list[tuple[int, int, list[str]]] = []
    low = find_index._fold(text)
    words = [(m.start(), m.end(), m[0]) for m in _WORD.finditer(low)]
    shut = iter([*((s[0], s[1]) for s in taken), (len(text) + 1, len(text) + 1)])
    a, b = next(shut)
    k, n = 0, len(words)
    while k < n:
        start, _end, word = words[k]
        while start >= b:
            a, b = next(shut)
        if start >= a:
            k += 1
            continue
        for name, things in first.get(word, ()):
            last = k + len(name) - 1
            if last >= n or words[last][1] > a or any(words[k + j][2] != name[j] for j in range(1, len(name))) or any(not _GAP.fullmatch(text, words[j][1], words[j + 1][0]) for j in range(k, last)):
                continue
            end = words[last][1]
            mine = [t for t in things if not t[1] or f"|{person_id}|" in t[1]]  # only what this reader may see decides if it is one thing
            if len(name) == 1:
                mine = [t for t in mine if _exact(text, start, end, t[2])]
            if mine:
                out.append((start, end, [t[0] for t in mine[:20]]))
                k = last
                break
        k += 1
    return out


Found = dict[str, Any]


def _spots(text: str, person: Person, first: Mapping[str, Any], outside: bool, own: Iterable[str]) -> list[tuple[int, int, str, list[str]]]:
    taken = list(links_text.spans(text, outside=outside, own=own))
    out = [(a, b, how, [ref]) for a, b, how, ref in taken if how != "plain"]
    out += [(a, b, "name", refs) for a, b, refs in _named(text, taken, person.id, first)]
    return sorted(out)


_BETWEEN = re.compile(r"[ ,:(\"'\u201c-]{1,4}")
_SHUTS = {"(": ")", '"': '"', "\u201c": "\u201d", "'": "'"}


def _with_name(text: str, a: int, b: int, name: str) -> tuple[int, int]:
    """ "T-12, Call Mei" and "Call Mei (T-12)" are one thing and not two: the place of the number with the name beside it."""
    low, size = name.casefold(), len(name)
    m = _BETWEEN.match(text, b)
    if m and text[m.end() : m.end() + size].casefold() == low and not text[m.end() + size : m.end() + size + 1].isalnum():
        b = m.end() + size
        return a, b + (1 if text[b : b + 1] and text[b] == _SHUTS.get(m[0][-1]) else 0)
    lead = re.search(r"[ ,:(\"'\u201c\u201d-]{1,4}$", text[max(0, a - 4) : a])
    if lead:
        start = a - len(lead[0]) - size
        if start >= 0 and text[start : start + size].casefold() == low and not text[max(0, start - 1) : start].isalnum():
            return start, b + (1 if lead[0].endswith("(") and text[b : b + 1] == ")" else 0)
    return a, b


def _settled(text: str, spots: list[tuple[int, int, str, list[str]]], faces: Mapping[str, Face], outside: bool) -> list[Found]:
    out: list[Found] = []
    for a, b, how, refs in spots:
        if out and a < out[-1]["b"]:
            continue
        there = [r for r in refs if not (faces[r].get("hidden") or faces[r].get("lost") or faces[r].get("gone"))]
        if how in {"mark", "address", "code"} and not outside:
            out.append({"a": a, "b": b, "ref": refs[0]})  # the text points at it, so it says also when it cannot be opened
        elif len(there) == 1:
            if how == "id":
                a, b = _with_name(text, a, b, faces[there[0]]["name"])
                while out and out[-1]["b"] > a:  # the name before the number was found by itself, perhaps as one of two
                    out.pop()
            out.append({"a": a, "b": b, "ref": there[0]})
        elif len(there) > 1 and not outside:
            out.append({"a": a, "b": b, "many": there})
    return out


def found_many(texts: Sequence[str], person: Person, *, outside: Sequence[bool] = (), own: Iterable[str] = (), more: Iterable[str] = ()) -> tuple[list[list[Found]], dict[str, Face]]:
    """For all texts of a page at once: where each names something, and every face that is needed for it (and for ``more``)."""
    index = find_index.current()
    try:
        first = _names.fresh(index)
    except sqlite3.Error:
        log.exception("links: the names could not be read")
        first = {}
    homes = list(own)
    kinds = [bool(outside[i]) if i < len(outside) else False for i in range(len(texts))]
    spots = [_spots(t[:MAX_TEXT], person, first, k, homes) for t, k in zip(texts, kinds, strict=True)]
    refs = list(dict.fromkeys([*more, *(r for xs in spots for x in xs for r in x[3])]))
    faces: dict[str, Face] = {}
    for k in range(0, len(refs), MAX_REFS):
        faces |= resolve(refs[k : k + MAX_REFS], person)
    found = [_settled(t, xs, faces, k) for t, xs, k in zip(texts, spots, kinds, strict=True)]
    keep = {*more, *(r for xs in found for x in xs for r in x.get("many") or [x["ref"]])}
    return found, {r: f for r, f in faces.items() if r in keep}  # what was looked at and left out is not told


def found_in(text: Any, person: Person, *, outside: bool = False, own: Iterable[str] = ()) -> list[Found]:
    """Where a text names a thing: ``{a, b, ref}``, or ``{a, b, many}`` when two things have that name and only a person can say which."""
    return found_many([text], person, outside=[outside], own=own)[0][0] if isinstance(text, str) and text else []


# -- what @ offers ----------------------------------------------------------------------------------------------------

_NUMBERED = frozenset({"customer", "person", "deal", "task", "project"})
_OFFERED = ("customer", "person", "deal", "task", "project", "doc", "table", "item", "order", "event", "mail", "flow", "app", "film", "file", "skill", "helper", past_work.KIND)


def _figures_called(words: str) -> list[dict[str, Any]]:
    low = words.casefold()
    known = [(i, _one(t.get("title")), h) for i, (t, h) in (headlines() or {}).items() if h and (not low or low in str(t.get("title") or "").casefold())]
    return [{"to": f"netie:figures/{i}", "ref": f"figures/{i}", "name": n, "kind": "figure", "word": "Figure", "icon": "numbers", "more": ", ".join(filter(None, (h["text"], h["when"]))), "mark": links_text.mark(f"figures/{i}", n), "label": n, "private": False, "say": links_text.mark(f"figures/{i}", n)}
            for i, n, h in known if links_text.split(f"figures/{i}")[0]][: 4 if low else 2]  # fmt: skip


def offered(q: Any, person: Person, limit: int = 8, *, figures: bool = False) -> list[dict[str, Any]]:
    """Things this person may link to, best first. Without words, the ones that changed last. ``to`` goes into a doc, ``mark`` into any other text."""
    index = find_index.current()
    words = str(q or "").strip()
    if words:
        hits = index.search(words, person.id, _OFFERED, limit * 3)["items"]
        # what is called like that comes before what only says it somewhere
        hits.sort(key=lambda h: 0 if h["title_marks"] else 1)
    else:
        index.catch_up()
        hits = [h for kind, most in (("customer", 4), ("task", 2), ("doc", 2)) for h in index.rows(
            "SELECT i.kind, i.id, i.title, i.place, m.who FROM may m JOIN items i ON i.n = m.n WHERE m.kind = ? AND (m.who = '' OR instr(m.who, ?)) ORDER BY i.at DESC LIMIT ?", (kind, f"|{person.id}|", most)
        )]  # fmt: skip
    refs = [f"{REF_KIND[h['kind']]}/{h['id']}" for h in hits]
    faces = resolve(refs, person)
    out: list[dict[str, Any]] = []
    for ref, h in zip(refs, hits, strict=True):
        face = faces[ref]
        if face.get("hidden") or face.get("lost") or face.get("gone"):
            continue
        private = _private(index, h)
        # The name of a thing that only some may see does not go into a text that others read
        label = f"a private {face['word'].lower()}" if private else "a letter" if h["kind"] == "mail" else face["name"]
        out.append({
            "to": f"netie:{ref}", "ref": ref, "name": face["name"], "kind": h["kind"], "word": face["word"], "icon": face["icon"], "more": ", ".join(filter(None, (_one(h["place"], 60), face["state"]))),
            "mark": links_text.mark(ref, label), "label": label, "private": private,
            # in a field, where the letters themselves are seen: a name with its number reads well, and helpers know the number too
            "say": f"{face['name']} ({h['id']})" if h["kind"] in _NUMBERED and "\n" not in face["name"] else links_text.mark(ref, label),
        })  # fmt: skip
        if len(out) >= limit:
            break
    if figures:
        out += _figures_called(words)
    twice = [x for x in out if sum(1 for y in out if y["name"].casefold() == x["name"].casefold()) > 1]
    for x in twice:  # two of one name: something to tell them apart
        x["more"] = ", ".join(filter(None, (x["more"], _tell_apart(x["ref"]))))
    return out


def _private(index: find_index.FindIndex, hit: Mapping[str, Any]) -> bool:
    row = index.rows("SELECT m.who FROM may m JOIN items i ON i.n = m.n WHERE i.kind = ? AND i.id = ?", (hit["kind"], hit["id"]))
    return bool(row and row[0]["who"])


def _tell_apart(ref: str) -> str:
    kind, _, rid = ref.partition("/")
    if kind in company.KINDS:
        r = company.default_store().get(kind, rid)
        return str(r.get("phone") or r.get("email") or r.get("address") or rid)[:60]
    return ""


#: Marks whose words are not the name of the thing: a figure's say what it counts, a source's say which website.
_OWN_WORDS = ("figures/", "web/")


def labels(refs: Iterable[str], person: Person) -> dict[str, str]:
    """The words for the marks of a text that goes to this person: the name of now, or that they cannot open it."""
    want = [r for r in dict.fromkeys(refs) if not r.startswith(_OWN_WORDS)]
    out: dict[str, str] = {}
    for k in range(0, len(want), MAX_REFS):
        out |= {r: f["name"] for r, f in resolve(want[k : k + MAX_REFS], person).items() if not f.get("lost")}
    return out


def shared_names(refs: Iterable[str]) -> dict[str, str]:
    """The names of now of what the whole company may see, for the one search."""
    everybody = nobody()
    want = [r for r in dict.fromkeys(refs) if not r.startswith(_OWN_WORDS)][:MAX_REFS]
    return {r: f["name"] for r, f in resolve(want, everybody).items() if not (f.get("hidden") or f.get("lost"))}


def kept_labels(refs: Iterable[str]) -> dict[str, str]:
    """The words that may be kept in a text of the company for things that not everybody may see: what kind of thing it is, and no name."""
    want = [r for r in dict.fromkeys(refs) if not r.startswith(_OWN_WORDS)]
    out: dict[str, str] = {}
    for k in range(0, len(want), MAX_REFS):
        for r, f in resolve(want[k : k + MAX_REFS], nobody()).items():
            kind = links_text.split(r)[0]
            if f.get("hidden") and kind in KINDS:
                out[r] = "a letter" if kind == "mail" else f"a private {KINDS[kind].word.lower()}"
    return out


def written(text: str, person: Person) -> str:
    """A text of a helper with marks where it names things by a number, an address or a name that is only one thing. Its words stay."""
    out, at = [], 0
    for f in found_in(text, person):
        said = text[f["a"] : f["b"]]
        if "ref" not in f or links_text.MARK.fullmatch(said):
            continue
        face = resolve([f["ref"]], person)[f["ref"]]
        if not face.get("hidden"):
            out += [text[at : f["a"]], links_text.mark(f["ref"], links_text.unescaped(said) if "/" not in said else face["name"])]
            at = f["b"]
    return "".join([*out, text[at:]])


# -- what links here --------------------------------------------------------------------------------------------------

_SHOWN = ("message", "note", "doc", "mail", past_work.KIND, "file", "event", "task", "deal", "project", "customer", "person", "order", "flow")
LOOK_AT = 400


_LISTED = frozenset({"task", "deal", "person", "note", "project"})


def back(ref: str, person: Person, *, limit: int = 30, after: int = 0, lists: bool = True) -> dict[str, Any]:
    """Everything that names this thing, newest first, as far as this person may see it. Nothing at all about a thing they may not."""
    none: dict[str, Any] = {"items": [], "more": False}
    kind, rid = links_text.split(ref)
    face = resolve([ref], person)[ref]
    if not kind or face.get("hidden") or face.get("lost"):
        return none
    index = find_index.current()
    index.catch_up()
    who, own = f"|{person.id}|", (KINDS[kind].find, rid)
    may = "(m.who = '' OR instr(m.who, ?))"
    rows = {r["n"]: r for r in index.rows(f"SELECT i.*, d.how FROM named d JOIN may m ON m.n = d.n JOIN items i ON i.n = d.n WHERE d.ref = ? AND {may} ORDER BY i.at DESC LIMIT ?", (ref, who, LOOK_AT))}  # noqa: S608
    if not face.get("gone"):
        for r in _by_name(index, ref, face["name"], person, who, may):
            rows.setdefault(r["n"], r)
    out: list[dict[str, Any]] = []
    skip, more = max(0, after), False
    for r in sorted(rows.values(), key=lambda r: (r["at"], r["n"]), reverse=True):
        if (r["kind"], r["id"]) == own or (not lists and r["how"] == "of" and r["kind"] in _LISTED) or not index.shows(r, person.id):
            continue
        to = REF_KIND.get(r["kind"], "")
        if to and not signin.may(person.role, "GET", KINDS[to].part):
            continue
        if skip:
            skip -= 1
            continue
        if len(out) >= limit:
            more = True
            break
        out.append(_back_line(r, face, to))
    return {"items": out, "more": more}


def _by_name(index: find_index.FindIndex, ref: str, name: str, person: Person, who: str, may: str) -> list[dict[str, Any]]:
    """Texts that say the name in full, when that name is only this one thing."""
    if [f.get("ref") for f in found_in(name, person)] != [ref]:
        return []
    words = _WORD.findall(find_index._fold(name))
    phrase = '"' + " ".join(words) + '"'
    rows = index.rows(f"SELECT i.*, 'name' AS how FROM words w CROSS JOIN may m ON m.n = w.rowid JOIN items i ON i.n = w.rowid WHERE words MATCH ? AND {may} AND m.kind IN ({_marks(_SHOWN)}) ORDER BY i.at DESC LIMIT 80", ("{title body} : " + phrase, who, *_SHOWN))  # noqa: S608
    first = _names.fresh(index)
    out = []
    for r in rows:
        text = f"{r['title']}\n{r['body']}"
        # every place the name stands: the first match may be a longer name that starts the same
        if any(ref in refs for at in _wheres(text, words) for _a, _b, refs in _named(text[max(0, at - 160) : at + 260], [], person.id, first)):
            out.append(r)
    return out


def _wheres(text: str, words: Sequence[str]) -> list[int]:
    if not words:
        return []
    return [m.start() for m in re.finditer(r"[\W_]{0,4}".join(re.escape(w) for w in words), find_index._fold(text[:200_000]))]


def _where(text: str, words: Sequence[str]) -> int:
    found = _wheres(text, words)
    return found[0] if found else -1


def _back_line(r: Mapping[str, Any], face: Face, to: str) -> dict[str, Any]:
    about = KINDS.get(to)
    body, words = str(r["body"]), _WORD.findall(find_index._fold(face["name"]))
    ref = f"{to}/{r['id']}" if to else ""
    at = _where(body, words) if words else -1
    if at < 0:
        at = max(0, body.find(face["ref"].partition("/")[2]))
    # the line it stands in, from a little before it
    top, end = body.rfind("\n", 0, at) + 1, body.find("\n", at)
    start = max(top, at - 60)
    if start > top and (cut := re.compile(r"[\s,.;:]").search(body, start, at)):
        start = cut.end()
    said = _one(body[start : min(start + 170, len(body) if end < 0 else end)], 170)
    outside = r["kind"] in find_index.OUTSIDE
    title = _one(r["title"]) or said or r["place"]
    if r["kind"] in {"note", "message"}:  # it has no name of its own: the piece that says it is enough
        title, said = said or title, ""
    return {
        "ref": ref, "icon": about.icon if about else "messages", "word": about.word if about else "Message", "title": title, "place": _one(r["place"], 80), "text": "" if r["how"] == "of" or find_index._fold(said).startswith(find_index._fold(title)[:40]) or find_index._fold(title).startswith(find_index._fold(said)) else said,
        "go": f"thing/{ref}" if to in {"people", "deals", "tasks", "notes", "orders", "files"} else r["go"], "at": r["at"], "how": r["how"], "outside": outside,
    }  # fmt: skip
