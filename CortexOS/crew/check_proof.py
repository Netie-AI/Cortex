"""What a result rests on, read from what was written down when it was made. Nothing here guesses.

Three things are read. The **job**: the person's words that began it, each step after that with what it looked at and
what came of it, and the model that worked. The **figures**: a tile of DMS with its question, its day, its rows and
its query. The **answers** of ``ask_business``: DMS sends its query and its rows beside the words, and a helper gets the
words only, so the rest is kept here (``Answers``) and found again by exactly the text the helper got.

What is not there is said (``unknown``), and never filled in.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import threading
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from CortexOS.crew import (
    activity,
    bots,
    companies,
    company,
    helper_chat,
    outputs,
    signin,
    team_room,
)
from CortexOS.crew import store as store_mod
from CortexOS.crew.netie_brain import ALONE, COMPANY_ROOM, BrainError, Person

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

ROWS = 60
KEPT = 5000
STEPS = 60
WORDS = 700
SQL_CHARS = 12_000
READ_BACK = 1500  # messages of a chat that are looked through

_SCHEMA = """
CREATE TABLE IF NOT EXISTS answers (
  sha TEXT PRIMARY KEY, at TEXT NOT NULL, question TEXT NOT NULL, answer TEXT NOT NULL, badge TEXT NOT NULL, as_of TEXT NOT NULL,
  sql TEXT NOT NULL, rows TEXT NOT NULL, total INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS answers_by_time ON answers (at);
CREATE TABLE IF NOT EXISTS said (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, person TEXT NOT NULL, ref TEXT NOT NULL, kind TEXT NOT NULL, say TEXT NOT NULL,
  answer TEXT NOT NULL, words TEXT NOT NULL, next TEXT NOT NULL, came TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'said');
CREATE INDEX IF NOT EXISTS said_by_person ON said (person, id);
"""


class Book:
    """``check.db`` in the folder of one company: what DMS answered, and what each person said on the page that checks."""

    def __init__(self, folder: Path) -> None:
        self.path = Path(folder) / "check.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=15)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    # -- answers of DMS

    @staticmethod
    def _sha(said: str) -> str:
        """The text as a chat keeps it: cut, and with what is secret covered."""
        return hashlib.sha256(str(store_mod._covered(said[:4000])).encode("utf-8", "replace")).hexdigest()

    def keep(self, question: str, got: Mapping[str, Any], said: str) -> None:
        rows = [r for r in got.get("rows") or [] if isinstance(r, Mapping)] if isinstance(got.get("rows"), list) else []
        total = got.get("row_count") if isinstance(got.get("row_count"), int) and not isinstance(got.get("row_count"), bool) else len(rows)
        query = got.get("sql_used") or got.get("sql")
        cover = store_mod._covered
        with self.db() as db:
            db.execute(
                "INSERT OR REPLACE INTO answers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (self._sha(said), activity.now(), cover(question[:WORDS]), cover(str(got.get("text") or "")[:WORDS]), str(got.get("badge") or "")[:40], str(got.get("as_of") or "")[:40],
                 query[:SQL_CHARS] if isinstance(query, str) else "", json.dumps(cover([dict(r) for r in rows[:ROWS]]), ensure_ascii=False, default=str), max(int(total), len(rows))),
            )  # fmt: skip
            db.execute("DELETE FROM answers WHERE sha IN (SELECT sha FROM answers ORDER BY at DESC, rowid DESC LIMIT -1 OFFSET ?)", (KEPT,))

    def find(self, said: str) -> dict[str, Any] | None:
        """The answer behind exactly this text. The text in a chat is cut and covered already."""
        with self.db() as db:
            row = db.execute("SELECT * FROM answers WHERE sha = ?", (hashlib.sha256(said.encode("utf-8", "replace")).hexdigest(),)).fetchone()
        return {**dict(row), "rows": json.loads(row["rows"])} if row else None

    # -- what a person said here

    def said(self, person: str, ref: str, kind: str, say: str, answer: str, words: str, after: str, came: Mapping[str, Any]) -> int:
        with self.db() as db:
            made = db.execute(
                "INSERT INTO said (at, person, ref, kind, say, answer, words, next, came) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (activity.now(), person, ref, kind, say[:300], answer, words[:500], after[:300], json.dumps(dict(came), ensure_ascii=False)),
            )
            return int(made.lastrowid or 0)

    def one(self, number: int, person: str) -> dict[str, Any] | None:
        with self.db() as db:
            row = db.execute("SELECT * FROM said WHERE id = ? AND person = ?", (number, person)).fetchone()
        return self._row(row) if row else None

    def since(self, person: str, at: str, limit: int = 200) -> list[dict[str, Any]]:
        with self.db() as db:
            return [self._row(r) for r in db.execute("SELECT * FROM said WHERE person = ? AND at >= ? ORDER BY id DESC LIMIT ?", (person, at, limit))]

    def taken_back(self, number: int) -> None:
        with self.db() as db:
            db.execute("UPDATE said SET state = 'back' WHERE id = ?", (number,))

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, Any]:
        return {**dict(row), "came": json.loads(row["came"])}


_open: dict[Path, Book] = {}
_lock = threading.Lock()


def book() -> Book:
    """The one of whichever company is open now, beside its files."""
    folder = Path(outputs.current().root)
    with _lock:
        made = _open.get(folder)
        if made is None or not made.path.exists():
            made = _open[folder] = Book(folder)
        return made


def heard(question: str, got: dict[str, Any], said: str) -> None:
    """``business_ask`` tells each answer that stands."""
    if bots.customer_mode():
        book().keep(question, got, said)


# -- the figures of DMS ------------------------------------------------------------------------


def _table(rows: Any, columns: Any = None) -> dict[str, Any]:
    kept = [dict(r) for r in rows or [] if isinstance(r, Mapping)]
    names = [str(c.get("name") if isinstance(c, Mapping) else c) for c in columns or []] or list(dict.fromkeys(str(k) for r in kept for k in r))
    return {"columns": names, "rows": [["" if r.get(c) is None else str(r.get(c)) for c in names] for r in kept[:ROWS]]}


def tile(view: Mapping[str, Any] | None, figure: str) -> dict[str, Any] | None:
    return next((t for t in (view or {}).get("tiles") or [] if isinstance(t, Mapping) and t.get("id") == figure), None)


def _day(view: Mapping[str, Any] | None, one: Mapping[str, Any]) -> str:
    return str(one.get("as_of") or (view or {}).get("as_of") or "")[:40]


def figure(view: Mapping[str, Any] | None, wanted: str) -> dict[str, Any]:
    """One figure as DMS gives it now, with its question and its query."""
    one = tile(view, wanted)
    if one is None:
        why = "The figures could not be read just now." if view is None else "DMS has no figure with this name any more."
        return {"title": wanted.replace("_", " ").capitalize(), "question": "", "as_of": "", "read_at": "", "sql": "", "columns": [], "rows": [], "total": 0, "go": "", "notes": [why], "when": "now"}
    ready = one.get("status") == "ok"
    notes = [str(x) for x in one.get("left_out") or [] if isinstance(x, str)]
    if not ready:
        notes.append("This figure is not ready now." + (f" It needs {one['needs']}." if one.get("needs") else ""))
    table = _table(one.get("rows"), one.get("columns"))
    return {
        "title": str(one.get("title") or wanted), "question": str(one.get("question") or ""), "as_of": _day(view, one), "read_at": str((view or {}).get("read_at") or ""), "sql": str(one.get("sql") or "")[:SQL_CHARS], **table,
        "total": one["row_count"] if isinstance(one.get("row_count"), int) else len(table["rows"]), "currency": str(one.get("currency") or ""), "go": f"numbers?figure={wanted}", "notes": notes, "when": "now",
    }  # fmt: skip


def behind_table(view: Mapping[str, Any] | None, table: Mapping[str, Any]) -> dict[str, Any]:
    """A table a draft was made from: its rows as they were then, and the query DMS keeps for the figure they came from."""
    kept = _table(table.get("rows"), table.get("columns"))
    out = {"title": str(table.get("title") or "The rows"), "question": str(table.get("question") or ""), "as_of": str(table.get("as_of") or ""), "read_at": "", "sql": "", **kept, "total": table.get("row_count") or len(kept["rows"]), "currency": str(table.get("currency") or ""), "go": "", "notes": [], "when": "then"}
    wanted = str(table.get("figure") or "")
    if not wanted:
        return out
    out["go"], now = f"numbers?figure={wanted}", tile(view, wanted)
    if view is None:
        out["notes"].append("DMS could not be asked just now, so its query is not here and it is not known if the figure is still the same.")
    elif now is None or now.get("status") != "ok":
        out["notes"].append("DMS does not give this figure any more, so its query is not here.")
    else:
        out["sql"] = str(now.get("sql") or "")[:SQL_CHARS] if now.get("question") == table.get("question") else ""
        if now.get("question") != table.get("question"):
            out["notes"].append("DMS asks this figure in another way now, so its query of then is not here.")
        full = {json.dumps({k: str(r.get(k)) for k in sorted(r)}, sort_keys=True) for r in now.get("rows") or [] if isinstance(r, Mapping)}
        was = [json.dumps({k: str(r.get(k)) for k in sorted(r)}, sort_keys=True) for r in table.get("rows") or [] if isinstance(r, Mapping)]
        if any(r not in full for r in was):
            out["notes"].append("DMS gives other rows for this figure now. What you see was made from the rows below.")
    return out


# -- the job behind a thing --------------------------------------------------------------------

_LOOKED = {  # what a step looked at: the name of what the helper gave, and how a person says it
    "ask_business": ("question", "Asked"), "web_search": ("query", "Looked for"), "stock_find": ("question", "Asked"), "find_records": ("q", "Looked for"), "doc_find": ("q", "Looked for"), "mail_find": ("q", "Looked for"), "past_find": ("q", "Looked for"),
    "search_gathered_text": ("query", "Looked for"), "research": ("question", "Asked"), "web_collect": ("url", "Opened"), "web_read": ("url", "Opened"), "web_fetch": ("url", "Opened"), "ws_read": ("path", "Opened"), "calendar_read": ("day", "Looked at"),
}  # fmt: skip


def _site(url: str) -> str:
    try:
        parts = urlsplit(url)
        return (parts.hostname or "") + (parts.path if parts.path != "/" else "")
    except ValueError:
        return ""


def _looked(tool: str, args: Mapping[str, Any], view: Mapping[str, Any] | None, me: Person) -> list[dict[str, str]]:
    """What a step read, by its own name. An id alone is never shown: without a name it is left out."""
    from CortexOS.crew import shared

    if tool == "business_figures":
        names = [w for w in re.split(r"[,\s]+", str(args.get("figure") or "")) if w]
        return [{"text": str(t["title"]), "go": f"numbers?figure={w}"} for w in names if (t := tile(view, w))] or ([] if names else [{"text": "The list of all figures", "go": "numbers"}])
    if tool == "table_read" and args.get("table"):
        from CortexOS.crew import tables_store

        try:
            kept = tables_store.current()._table(str(args["table"]))
            return [{"text": str(kept["name"]), "go": f"tables/{args['table']}"}]
        except (tables_store.TableError, sqlite3.Error, KeyError):
            return []
    if tool == "mail_read" and not may_read(me, "/crew/mail/threads"):
        return []
    for key in ("doc", "id", "customer", "thread"):
        given = args.get(key)
        if isinstance(given, str) and given and tool in {"doc_read", "read_customer", "mail_read"}:
            text, url = shared._named("doc" if tool == "doc_read" else "thread" if tool == "mail_read" else key, given)
            go = f"customers/{given.upper()}" if tool == "read_customer" else url.removeprefix("#/")
            return [{"text": text, "go": go}] if text != given else []
    if tool in _LOOKED and isinstance(args.get(_LOOKED[tool][0]), str):
        text = str(args[_LOOKED[tool][0]]).strip()
        text = _site(text) if _LOOKED[tool][0] == "url" else text
        return [{"text": text[:200], "go": ""}] if text else []
    return []


def may_read(me: Person, path: str) -> bool:
    """Whether this person's role opens that part at all. With sign-in off there is one person and all is theirs."""
    return not signin.enabled() or signin.may(me.role, "GET", path)


def space_of(crew: CrewApp, who: str) -> str:
    """The chat of the helper with this name, when there is exactly one."""
    name = who.removeprefix("helper:").strip().casefold()
    found = [r["id"] for r in bots.BotStore(crew.store).bots() if str(r["name"]).strip().casefold() == name] if name else []
    return found[0] if len(found) == 1 else ""


def _tool(row: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    meta = row.get("meta") or {}
    return str(meta.get("tool") or "").split(".")[-1], meta["args"] if isinstance(meta.get("args"), dict) else {}


def _model(crew: CrewApp, space_id: str, at: str) -> dict[str, Any] | None:
    """The run that was going at ``at``, and the models it called."""
    for run in crew.store.list_runs(space_id, 200):
        if str(run["started_at"]) <= at and (not run["finished_at"] or at <= str(run["finished_at"])):
            stats = run["stats"] if isinstance(run.get("stats"), dict) else {}
            routes = stats.get("by_route") if isinstance(stats.get("by_route"), dict) else {}
            return {"names": [n for n in routes if n != "unknown"], "calls": int(stats.get("llm_calls") or 0), "known": "unknown" not in routes}
    return None


def _seconds(first: Any, then: Any) -> float:
    """From the one to the other. A time that is none is never near."""
    try:
        return (datetime.fromisoformat(str(then)) - datetime.fromisoformat(str(first))).total_seconds()
    except (TypeError, ValueError):
        return float("inf")


def _soon(made: str, told: Any) -> bool:
    """A step writes the thing first and its own line right after."""
    return not made or -2 <= _seconds(made, told) <= 20


def job(crew: CrewApp, space_id: str, me: Person, view: Mapping[str, Any] | None, *, seq: int = 0, tool: str = "", holds: str = "", near: str = "", when: str = "") -> dict[str, Any] | None:
    """The work that led to a thing. ``seq`` is a message of it, ``when`` a moment while it went on, or ``tool``, ``holds`` and ``near`` say which step
    made it: its name, words of its answer, and when the thing was made. None when it cannot be told, also when it could be two jobs."""
    from CortexOS.crew.netie_routes import may_know

    store = crew.store
    if not space_id or not may_know(store, space_id) or not companies.is_open(store, space_id):
        return None
    rows = store.list_messages(space_id, limit=100_000)[-READ_BACK:]
    if tool:
        fits = [int(m["seq"]) for m in rows if m["role"] == "tool" and _tool(m)[0] == tool and holds in str(m["content"]) and _soon(near, m["created_at"])]
        starts = {max((int(m["seq"]) for m in rows if m["role"] == "user" and int(m["seq"]) < n), default=0) for n in fits}
        seq = fits[-1] if len(starts) == 1 else 0
    if when:
        seq = next((int(m["seq"]) for m in reversed(rows) if _seconds(when, m["created_at"]) <= 1), 0)
    if not seq:
        return None
    began = next((m for m in reversed(rows) if m["role"] == "user" and int(m["seq"]) <= seq), None)
    first = int(began["seq"]) if began else 0
    end = next((int(m["seq"]) for m in rows if m["role"] == "user" and int(m["seq"]) > seq), 0)
    mine = [m for m in rows if int(m["seq"]) > first and (not end or int(m["seq"]) < end)]
    steps, numbers, unknown = [], [], []
    files: dict[str, dict[str, Any]] = {}
    kept = book()
    for m in mine:
        if m["role"] != "tool":
            continue
        name, args = _tool(m)
        said = str(m["content"] or "")
        line = helper_chat.did(name, args, said)
        if line is None:
            continue
        made = team_room._made(m)
        if made:
            files[made.get("path") or made["url"]] = made
        steps.append({"text": line["text"], "ok": line["ok"], "why": line["why"], "at": m["created_at"], "read": _looked(name, args, view, me), "made": [made["name"]] if made else []})
        if line["ok"] and name == "ask_business":
            found = kept.find(said)
            if found is None:
                numbers.append({"title": str(args.get("question") or "A question to DMS")[:200], "question": "", "as_of": "", "read_at": m["created_at"], "sql": "", "columns": [], "rows": [], "total": 0, "go": "", "when": "then", "answer": said[:WORDS], "notes": ["The rows and the query of this answer were not kept."]})
            else:
                numbers.append({"title": found["question"], "question": "", "as_of": found["as_of"], "read_at": found["at"], "sql": found["sql"], **_table(found["rows"]), "total": found["total"], "go": "", "when": "then", "answer": found["answer"], "badge": found["badge"], "notes": [] if found["sql"] else ["DMS did not say with which query it found this."]})
        elif line["ok"] and name == "business_figures":
            numbers += [figure(view, w) for w in re.split(r"[,\s]+", str(args.get("figure") or "")) if w and tile(view, w)]
    asked = {"who": "", "words": "", "at": "", "itself": ""}
    if began:
        asked.update(words=team_room._said(helper_chat._FILES.sub("", str(began["content"] or "")))[0][:WORDS], at=began["created_at"])
        data = bots.BotStore(store)
        room = data.room_of(space_id)
        if room:
            from CortexOS.crew import netie_loop

            try:
                asked["who"] = netie_loop.current().brain.writers(space_id).get(began["id"], {}).get("name", "")
            except BrainError:
                pass
        same = next((r for r in data.routines(space_id) if str(r["instruction"]).strip() == str(began["content"] or "").strip()), None)
        if same:
            asked["itself"] = str(same["name"])
        elif not asked["who"] and not signin.enabled():
            asked["who"] = ALONE
        if not asked["who"] and not asked["itself"]:
            unknown.append("Who wrote these words in the chat is not written down.")
    else:
        unknown.append("The words that began this are not in the chat any more.")
    model = _model(crew, space_id, str(next((m["created_at"] for m in mine if int(m["seq"]) >= seq), "")))
    if model is None or not model["known"]:
        unknown.append("Which AI model worked on it is not written down.")
    return {
        "space": space_id, "asked": asked, "steps": steps[-STEPS:], "left": max(0, len(steps) - STEPS), "numbers": list({json.dumps([n["title"], n["when"], n["rows"]]): n for n in numbers}.values())[:12], "files": list(files.values())[-6:], "model": model, "unknown": unknown,
        "private": data_room(crew, space_id) not in {"", COMPANY_ROOM}, "said": next((team_room._said(m["content"])[0] for m in reversed(mine) if m["role"] == "assistant" and str(m["content"]).strip()), ""),
    }  # fmt: skip


def data_room(crew: CrewApp, space_id: str) -> str:
    return bots.BotStore(crew.store).room_of(space_id)


def place(crew: CrewApp, space_id: str) -> str:
    """The page that holds this chat: a job, the room with Netie, a private thread, or the chat itself."""
    room = data_room(crew, space_id)
    return bots.page_of(crew.store, space_id) or (f"messages/{space_id}" if not room else "netie" if room == "company" else f"netie/t/{space_id}")


def name_of(account_id: Any) -> str:
    try:
        return str(company.live.get("accounts", account_id)["name"]) if account_id else ""
    except (company.CompanyError, sqlite3.Error):
        return ""
