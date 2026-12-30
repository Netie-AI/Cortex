"""One helper's chat and what stands behind its name, in plain words. Customer mode only.

Like the team room it keeps almost nothing of its own: it reads the messages, runs, approvals, routines,
questions and files Crew already has, and turns them into what a person reads. The page never gets a
tool's name or what was given to it. Two things are kept here: which answers a person marked as good (each
of those is also a note the helper reads before its next job), and what one person did with a chat in the
list: pinned it, hid it, read it up to here.

A chat is given in pages, the newest first (``view``): a chat of years opens as fast as a new one.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from CortexOS.crew import (
    a2a,
    bots,
    characters,
    chat_ideas,
    chat_next,
    helper_kinds,
    life,
    questions,
    team_room,
)
from CortexOS.crew import store as store_clock

if TYPE_CHECKING:
    from CortexOS.crew.netie_brain import Person
    from CortexOS.crew.server import CrewApp

SHOWN = 1500  # messages read back when no page is asked for; a chat longer than this starts there and says so
WHY_CHARS = 180
NOTE_CHARS = 160  # a note's one line, as crew/memory.py takes it
#: The commands that mean something to somebody who runs a company. The others start and stop single helpers by name; the team room does that.
_SAID = {
    "remember": {"title": "Remember something", "hint": "It reads this before every job", "say": "What should it remember?"},
    "memory": {"title": "What it remembers", "hint": "All its notes", "say": ""},
}

# What a finished tool call did. The True ones are results a person looks for; the others are steps on the way.
_DID: dict[str, tuple[str, bool]] = {
    "ws_read": ("Read {file}", False), "ws_ls": ("Looked through the files", False), "ws_glob": ("Looked through the files", False),
    "ws_write": ("Saved {file}", True), "ws_edit": ("Changed {file}", True), "table_calc": ("Worked out the numbers", False),
    "ask_business": ("Looked up your company data", False), "business_figures": ("Looked up your company figures", False),
    "find_records": ("Looked in the company record", False), "read_customer": ("Read about a customer", False),
    "save_record": ("Saved to the company record", True), "add_task": ("Added a task", True), "my_tasks": ("Looked at the tasks", False),
    "plan_read": ("Read the plan", False), "plan_propose": ("Proposed a change to the plan", True),
    "make_deck": ("Made slides", True), "make_workbook": ("Made a workbook", True), "forecast": ("Worked out a forecast", True),
    "draft_email": ("Wrote an email draft, not sent", True), "gathered_data": ("Looked at the data you loaded", False),
    "search_gathered_text": ("Searched the documents you loaded", False), "read_services_again": ("Read your online services again", True),
    "web_search": ("Searched the internet", False), "web_read": ("Read a web page", True), "web_collect": ("Collected a table from a website", True), "research": ("Researched a question", True),
    "web_fetch": ("Opened {site}", True), "remember": ("Made a note", False), "forget": ("Removed a note", False), "recall": ("Checked its notes", False),
    "pointer_act": ("Used the computer", True), "desktop_do": ("Used the computer", True), "pointer_observe": ("Looked at the screen", False), "desktop_see": ("Looked at the screen", False),
    "prepare_draft": ("Prepared a draft", True), "netie_remember": ("Made a note", False), "netie_recall": ("Looked in what it knows", False), "propose_workflow": ("Drew up the steps", True),
    "skill_use": ("Opened a skill", False), "skill_find": ("Looked through its skills", False), "skill_check": ("Had the result checked by somebody else", True), "skill_suggest": ("Proposed a change to a skill", True),
    "mail_find": ("Looked through the mail", False), "mail_read": ("Read a mail", False), "mail_draft": ("Wrote a reply draft, not sent", True),
    "app_make": ("Made a draft of a page", True),
    "app_state": ("Looked at the pages", False),
    "flow_make": ("Drew the work", True),
    "flow_state": ("Looked at how the work is drawn", False),
    "computer_see": ("Looked at a web page", False),
    "computer_do": ("Worked on its computer", True),
    "computer_run": ("Ran a program on its computer", True),
    "computer_files": ("Used the files of its computer", False),
    "stock_find": ("Asked the warehouse", False),
    "machines_look": ("Looked at the machines", False),
    "stock_read": ("Read the warehouse list", False),
    "stock_suggest": ("Suggested a move in the warehouse", True),
    "calendar_read": ("Read the calendar", False),
    "calendar_free": ("Looked for a free time", False),
    "calendar_suggest": ("Suggested a day for the calendar", True),
    "doc_find": ("Looked through the docs", False),
    "doc_read": ("Read a doc", False),
    "doc_new": ("Wrote a doc", True),
    "doc_suggest": ("Suggested a change in a doc", True),
    "table_list": ("Looked at the tables", False),
    "table_read": ("Read a table", False),
    "table_suggest": ("Suggested changes to a table", True),
    "make_film": ("Made a film", True),
    "film_state": ("Looked at how the film is going", False),
    "make_video": ("Made a video", True),
    "past_find": ("Looked through past work", False),
    "past_read": ("Read past work", False),
    "start_campaign": ("Prepared a campaign, not sent", True),
    "where_is": ("Found where it is", False),
    "plan_job": ("Made a plan", False),
    "job_state": ("Looked at a job", False),
    "memory_remember": ("Made a note", True),
    "memory_forget": ("Removed a note", True),
    "memory_recall": ("Checked its notes", False),
}  # fmt: skip
_QUIET = frozenset({"spawn_agent", "wait_for_replies", "send_to_agent", "ask_agent", "broadcast", "finish", "stop_agent", questions.ASK})
# The tool gate writes for whoever runs the server.
_WHY = (
    ("gated tool needs operator approval", "Web pages are not switched on for helpers."),
    ("agent grant denies", "You switched this off for this helper."),
    ("operator denied", "You did not allow it, or nobody answered in time."),
)
FILES_ADDED = re.compile(r"\n\nFiles added: ([^\n]+)\s*$")
_FILES = FILES_ADDED  # its older name, for check_proof.py
#: What broke a job off, from the runtime's own line about it. The first that fits is said; the rest of that line is for whoever runs the server.
_BROKE = (
    (re.compile(r"no model provider|not configured|no AI is connected", re.I), "No AI model is connected."),
    (re.compile(r"\b40[13]\b|unauthori[sz]ed|invalid (?:api )?key|permission denied", re.I), "The AI service did not accept its key."),
    (re.compile(r"\b402\b|insufficient|quota|billing|credit balance", re.I), "The account of the AI service has nothing left."),
    (re.compile(r"\b(?:429|503|529)\b|rate.?limit|overloaded|too many requests|is busy", re.I), "The AI service is busy."),
    (re.compile(r"timed? ?out|deadline", re.I), "The AI service took too long."),
    (re.compile(r"context (?:length|window)|too (?:long|large)|maximum.{0,20}tokens", re.I), "There is too much in this chat for the AI model."),
    (re.compile(r"connect|network|unreachable|\bdns\b|reset by peer", re.I), "The AI service could not be reached."),
)
_AGAIN = re.compile(r"failed|crashed|no model provider|not configured|picked up", re.I)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS bot_good (
    message_id TEXT PRIMARY KEY,
    space_id TEXT NOT NULL,
    note TEXT NOT NULL,
    at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_marks (
    person TEXT NOT NULL,
    space_id TEXT NOT NULL,
    pinned INTEGER NOT NULL DEFAULT 0,
    hidden INTEGER NOT NULL DEFAULT 0,
    seen INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (person, space_id)
);
"""


def broke(raw: str) -> str:
    """Why a job did not finish, in one line."""
    return next((words for sign, words in _BROKE if sign.search(raw)), "The AI model or a tool stopped answering.")


def elapsed(run: dict[str, Any] | None) -> int | None:
    """For how long a job has run, in seconds. Counted here, because the clock of somebody's phone may be wrong."""
    began, now = team_room._when((run or {}).get("started_at")), team_room._when(store_clock._now())
    return max(0, int((now - began).total_seconds())) if began and now else None


def _low(text: str) -> str:
    return text[:1].lower() + text[1:]


def did(tool: str, args: dict[str, Any], outcome: str) -> dict[str, Any] | None:
    """One result line, with a tick or a cross. Nothing for the talk inside the team."""
    if tool in _QUIET:
        return None
    text, main = _DID.get(tool, ("Did a step", False))
    site = ""
    if tool == "web_fetch":
        try:
            site = (urlsplit(str(args.get("url") or "")).hostname or "")[:80]
        except ValueError:
            site = ""
    text = text.format(file=team_room._file_name(args.get("path")) or "a file", site=site or "a web page")
    if outcome.startswith("ASKED:"):  # in a private thread, before the company would see it: see ``shared.py``
        return {"text": "Asked you first: the company would see it", "ok": True, "main": False, "why": ""}
    failed = bool(team_room._FAILED.match(outcome))
    if not failed:
        return {"text": text, "ok": True, "main": main, "why": ""}
    text = "Not done: " + text[:1].lower() + text[1:]
    # a look that failed changed nothing: when a later step did work, the page keeps it behind the count of steps
    look = {} if main else {"look": True}
    for sign, words in _WHY:
        if sign in outcome:
            return {"text": text, "ok": False, "main": True, "why": words, **look}
    why = team_room._said(re.sub(r"^(denied|tool error|error|refused|no answer)\W*", "", outcome, flags=re.I))[0].split("\n")[0]
    return {"text": text, "ok": False, "main": True, "why": why[:WHY_CHARS], **look}


class Chat:
    """Reads one helper's chat."""

    def __init__(self, crew: CrewApp) -> None:
        self.crew, self.store, self.data = crew, crew.store, bots.BotStore(crew.store)
        self.faces = characters.Faces(crew.store)
        self.asked = questions.store_for(crew.settings.data_dir)
        self.next = chat_next.Next(crew)
        with crew.store._lock:
            crew.store._db.executescript(_SCHEMA)

    def _db(self, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self.store._lock:
            return [dict(r) for r in self.store._db.execute(sql, args)]

    # -- what is being done ----------------------------------------------------------

    def _team(self, space_id: str) -> list[dict[str, Any]]:
        return [a for a in self.store.list_agents(space_id) if a["name"] != team_room.LEAD and life.is_alive(a)]

    def workers(self, space_id: str) -> list[dict[str, Any]]:
        """Who works in this job and what each does, the lead first. Nobody when nothing runs.

        Between two steps the AI is taking in what the last one brought, so the last one is what is said: "Reading
        stock.csv" stays until something else begins, and the line on the page does not jump to "Thinking" and back.
        """
        run_id = self.crew.runtime._space_run.get(space_id)
        run = self.store.get_run(run_id) if run_id else None
        if run is None:
            return []
        lead = self.crew.runtime.ensure_manager(space_id)
        since = int((run["stats"] or {}).get("from_seq") or 0)
        last: dict[str, dict[str, Any]] = {}
        for m in self.store.list_messages(space_id, after=since, limit=10_000):
            if m["role"] == "tool":
                last[str(m["agent_id"])] = m.get("meta") or {}
        out = []
        for agent in (lead, *(a for a in self._team(space_id) if self.crew.runtime.is_running(a["id"]))):
            handle = self.crew.runtime._handles.get(agent["id"])
            meta = last.get(agent["id"], {})
            tool, args = (handle.doing if handle else None) or (str(meta.get("tool") or "").split(".")[-1], meta.get("args"))
            args = args if isinstance(args, dict) else {}
            path = str(args.get("path") or "") if tool.startswith("ws_") else ""
            waits = tool in {"wait_for_replies", "ask_agent"} or life.canonical_status(agent.get("status")) == life.STATUS_WAITING
            out.append({
                "id": agent["id"], "name": team_room.shown_name(agent["name"]), "lead": agent["id"] == lead["id"], "waits": waits, "path": path,
                "text": team_room.step_line(tool, args) if tool and tool not in _QUIET - {"ask_agent", "wait_for_replies", "spawn_agent"} else "Thinking",
            })  # fmt: skip
        return out

    def now(self, space_id: str, workers: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
        """One line for the whole chat: the lead's own step, or who works for it."""
        crew = self.workers(space_id) if workers is None else workers
        if not crew:
            return None
        lead, others = crew[0], [w for w in crew[1:] if not w["waits"]]
        path = next((w["path"] for w in (lead, *others) if w["path"]), "")
        if not others:
            return {"text": lead["text"], "path": path}
        return {"text": f"{others[0]['name']} is {_low(others[0]['text'])}" if len(others) == 1 else f"{len(others)} helpers at work", "path": path}

    def _ended(self) -> dict[str, dict[str, Any]]:
        """The last job of every chat."""
        return {r["space_id"]: r for r in self._db("SELECT r.* FROM runs r JOIN (SELECT MAX(rowid) AS n FROM runs GROUP BY space_id) x ON r.rowid = x.n")}

    def _lasts(self) -> dict[str, dict[str, Any]]:
        """Who said the last thing in every chat, and where it stands."""
        rows = self._db("SELECT m.space_id, m.seq, m.role, m.meta FROM messages m JOIN (SELECT space_id AS s, MAX(seq) AS n FROM messages WHERE role IN ('user', 'assistant') GROUP BY space_id) x ON m.space_id = x.s AND m.seq = x.n")
        out = {}
        for r in rows:
            meta = json.loads(r["meta"] or "{}")
            out[r["space_id"]] = {"seq": r["seq"], "role": r["role"], "by": str(meta.get("by") or ""), "by_name": str(meta.get("by_name") or "")}
        return out

    @staticmethod
    def _over(run: dict[str, Any] | None, said_at: Any) -> str:
        """How the last job ended, when that is still the newest thing in the chat. The words of docs/JOBS.md."""
        state = {"failed": "failed", "cancelled": "stopped"}.get(str((run or {}).get("status")), "")
        ended, said = team_room._when((run or {}).get("finished_at")), team_room._when(said_at)
        return state if state and not (ended and said and said > ended) else ""

    # -- the list ------------------------------------------------------------------

    def listing(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The list on the left: who, how they look, what waits for this person, what is being done, and what is new to them."""
        from CortexOS.crew.netie_routes import person

        me = person()
        waiting: dict[str, list[str]] = {}
        for q in self.asked.waiting():
            waiting.setdefault(q["space_id"], []).append(q["question"] if q["state"] == "open" else "Your answer has not reached it yet")
        faces = self.faces.of(r["id"] for r in sorted(rows, key=lambda r: r["id"]) if r["id"])
        ended, lasts = self._ended(), self._lasts()
        marks = self.marks(me.id, {r["id"]: lasts[r["id"]]["seq"] if r["id"] in lasts else 0 for r in rows})
        out = []
        for r in rows:
            space_id, team = r["id"], self._team(r["id"])
            now = self.now(space_id)
            asks = self.store.pending_confirms(space_id) if r["needs_you"] else []
            questions_ = waiting.get(space_id, [])
            state = "needs_you" if asks or questions_ else "working" if now else self._over(ended.get(space_id), r["last_at"])
            line = asks and team_room.ask_view(asks[0], r["name"])["title"] or (questions_ or [""])[0] or (now["text"] if now else "")
            if state == "failed":
                line = self._why_failed(space_id)
            last, mark = lasts.get(space_id) or {"seq": 0, "role": "", "by": "", "by_name": ""}, marks.get(space_id, {})
            out.append({
                **r, "last_message": FILES_ADDED.sub("", team_room._said(r["last_message"])[0]), "busy": bool(now), "now": now["text"] if now else "", "face": faces[space_id],
                "questions": len(questions_), "team": [{"id": a["id"], "name": team_room.shown_name(a["name"])} for a in team],
                "state": state, "line": line, "since": ended[space_id]["started_at"] if now and space_id in ended else None,
                "last_by": "" if last["role"] != "user" else "You" if last["by"] in {"", me.id} else last["by_name"],
                "last_seq": last["seq"], "pinned": bool(mark.get("pinned")), "hidden": bool(mark.get("hidden")), "unread": last["role"] == "assistant" and last["seq"] > int(mark.get("seen") or 0),
            })  # fmt: skip
        return out

    def _why_failed(self, space_id: str) -> str:
        for m in reversed(self.store.list_messages(space_id, after=self.store.max_seq(space_id) - 20, limit=20)):
            if m["role"] == "system" and _AGAIN.search(str(m["content"] or "")):
                return broke(str(m["content"]))
        return broke("")

    # -- what one person did with a chat -------------------------------------------------

    def marks(self, person_id: str, now: dict[str, int]) -> dict[str, dict[str, Any]]:
        """Pinned, hidden, and how far it was read. For somebody who is here for the first time, all there is counts as read.
        ``now``: every chat, with the place of its last words."""
        kept = {r["space_id"]: r for r in self._db("SELECT * FROM chat_marks WHERE person = ?", (person_id,))}
        if not kept:
            with self.store._lock:
                self.store._db.executemany("INSERT OR IGNORE INTO chat_marks (person, space_id, seen) VALUES (?, ?, ?)", [(person_id, "", 0), *((person_id, i, seq) for i, seq in now.items())])
                self.store._db.commit()
            kept = {i: {"seen": seq} for i, seq in now.items()}
        return kept

    def mark(self, person_id: str, space_id: str, **new: int) -> None:
        """``pinned``, ``hidden`` or ``seen``. Reading on another device never takes back what was read here."""
        with self.store._lock:
            self.store._db.execute("INSERT OR IGNORE INTO chat_marks (person, space_id) VALUES (?, ?)", (person_id, space_id))
            for name, value in new.items():
                column = {"pinned": "pinned", "hidden": "hidden", "seen": "seen"}[name]
                expr = "MAX(seen, ?)" if name == "seen" else "?"
                self.store._db.execute(f"UPDATE chat_marks SET {column} = {expr} WHERE person = ? AND space_id = ?", (int(value), person_id, space_id))
            self.store._db.commit()

    def seen(self, person_id: str, space_id: str) -> int:
        rows = self._db("SELECT seen FROM chat_marks WHERE person = ? AND space_id = ?", (person_id, space_id))
        return int(rows[0]["seen"]) if rows else 0

    # -- the chat --------------------------------------------------------------------

    def _good(self, space_id: str) -> set[str]:
        return {r["message_id"] for r in self._db("SELECT message_id FROM bot_good WHERE space_id = ?", (space_id,))}

    def _page(self, space_id: str, most: int, before: int, since: int) -> tuple[list[dict[str, Any]], bool]:
        """The rows of one page, and whether there are older ones. A page begins with something a person wrote, so no job is cut
        in two. ``since``: the page goes back at least to this place, because that is where the unread part begins."""
        top = before or self.store.max_seq(space_id) + 1
        if not most:
            rows = self.store.list_messages(space_id, limit=100_000)
            return rows[-SHOWN:], len(rows) > SHOWN
        reach = max(most * 4, 200)
        while True:
            low = max(0, top - 1 - reach)
            rows = [m for m in self.store.list_messages(space_id, after=low, limit=reach + 1) if m["seq"] < top]
            count = 0
            for n in range(len(rows) - 1, -1, -1):
                count += rows[n]["role"] in {"user", "assistant"}
                if rows[n]["role"] == "user" and count >= most and (rows[n]["seq"] <= since + 1 or count >= most * 8 or not since):
                    return rows[n:], n > 0 or low > 0
            if not low:
                return rows, False
            reach *= 3

    def items(self, space_id: str, me: str = "", *, most: int = 0, before: int = 0, since: int = 0) -> tuple[list[dict[str, Any]], bool]:
        rows, cut = self._page(space_id, most, before, since)
        begins, ends = (rows[0]["created_at"], rows[0]["seq"]) if rows and cut else ("", 0), None
        if before and rows:
            later = self.store.list_messages(space_id, after=before - 1, limit=1)
            ends = later[0]["created_at"] if later else None
        waiting = {r["id"] for r in self.next.rows(space_id)}
        agents = self.store.list_agents(space_id)
        names = {a["id"]: team_room.shown_name(a["name"]) for a in agents}
        lead = next((a["id"] for a in agents if a["name"] == team_room.LEAD), "")
        good, hidden = self._good(space_id), self.asked.answer_messages(space_id)
        out: list[dict[str, Any]] = []
        results: list[dict[str, Any]] = []
        files: dict[str, dict[str, Any]] = {}
        handed: list[dict[str, Any]] = []
        theirs: dict[str, list[dict[str, Any]]] = {}
        began: Any = None

        def bare() -> list[dict[str, Any]]:
            return [{k: v for k, v in r.items() if k != "at"} for r in results]

        def close(row: dict[str, Any] | None = None) -> None:
            """What a job did belongs to the answer that ends it. A job with no answer still shows it."""
            nonlocal results, files, handed, theirs
            if handed:
                out.append({"kind": "handed", "id": "h" + handed[0]["id"], "at": handed[0]["at"], "parts": handed})
            if row is None and (results or files):
                row = {"kind": "said", "id": f"d{out[-1]['id'] if out else ''}", "at": results[-1]["at"] if results else None, "text": "", "good": False, "real": False}
            if row is not None:
                start, end = team_room._when(began), team_room._when(row["at"])
                out.append({**row, "results": bare(), "files": list(files.values()), "seconds": max(0, int((end - start).total_seconds())) if start and end else 0})
            results, files, handed, theirs = [], {}, [], {}

        runs = [(int((r["stats"] or {}).get("from_seq") or 0), team_room._when(r["finished_at"])) for r in self.store.list_runs(space_id, 200)]

        def midway(m: dict[str, Any]) -> bool:
            """Written while a job ran, and read by it. It does not cut the job in two: what was done before it and after it
            belongs to the one answer. A message that a job began with is where that job starts."""
            begun, over = max(((s, e) for s, e in runs if s <= m["seq"]), key=lambda x: x[0], default=(m["seq"], None))
            when = team_room._when(m["created_at"])
            return begun < m["seq"] and began is not None and (over is None or (when is not None and when < over))

        for m in rows:
            role, at, meta = m["role"], m["created_at"], m.get("meta") or {}
            if m["id"] in waiting:
                continue
            if role == "user":
                if not midway(m):
                    close()
                    began = at
                if m["id"] in hidden:
                    continue
                added = FILES_ADDED.search(m["content"] or "")
                by = {"id": str(meta["by"]), "name": str(meta.get("by_name") or "")} if meta.get("by") and me and meta["by"] != me else None
                out.append({
                    "kind": "you", "id": m["id"], "seq": m["seq"], "at": at, "text": FILES_ADDED.sub("", m["content"] or ""), "to": names.get(m.get("to_agent_id"), "") if m.get("to_agent_id") not in {None, lead} else "", "by": by,
                    "files": [{"name": team_room._file_name(p), "path": p} for p in (x.strip() for x in added[1].split(", "))] if added else [],
                })  # fmt: skip
            elif role == "tool":
                tool = str(meta.get("tool") or "").split(".")[-1]
                args = meta.get("args") if isinstance(meta.get("args"), dict) else {}
                if tool == "memory_list" and meta.get("slash"):  # "/memory": the notes themselves are the answer
                    close({"kind": "said", "id": m["id"], "seq": m["seq"], "at": at, "text": self._notes_text(space_id), "good": False, "real": False})
                    continue
                made = team_room._made(m)
                line = did(tool, args, str(m["content"] or ""))
                if line and not (results and results[-1]["text"] == line["text"] and results[-1]["ok"] == line["ok"]):
                    results.append({**line, "file": bool(made), "at": at})  # file: it stands under the answer as a file, so its line may fold
                if made:
                    files[made.get("path") or made["url"]] = made
                    theirs.setdefault(str(m.get("agent_id")), []).append(made)
            elif role == "agent":
                wire = a2a.a2a_meta(m)
                if m.get("to_agent_id") == lead and wire.get("kind") == a2a.REPORT:
                    text, _cut = team_room._said(m["content"])
                    who = str(m.get("agent_id") or "")
                    handed.append({"id": m["id"], "at": at, "who": {"id": who, "name": names.get(who, "Someone who left")}, "text": text, "ok": str(wire.get("ended") or "done") == "done", "files": theirs.pop(who, [])})
            elif role == "assistant":
                close({"kind": "said", "id": m["id"], "seq": m["seq"], "at": at, "text": team_room._said(m["content"])[0], "good": m["id"] in good, "real": True})
            elif role == "system":
                raw = str(m["content"] or "")
                words = next((w for pattern, w in team_room._NOTES if pattern.search(raw)), "")
                if words:
                    close()
                    again = bool(_AGAIN.search(raw))
                    failed = bool(re.search(r"\brun (failed|crashed)", raw, re.I))
                    out.append({"kind": "note", "id": m["id"], "at": at, "text": broke(raw) if failed else words, "retry": again, "failed": failed})
        busy = bool(self.crew.runtime._space_run.get(space_id)) and not before
        if busy:  # what the running job did so far belongs to its live line, not to an answer
            live = {"results": bare(), "files": list(files.values())}
            results, files = [], {}
            close()
            out.append({"kind": "live", "id": "live", "at": None, **live})
        else:
            close()

        def inside(at: Any) -> bool:
            when = team_room._when(at)
            first, last = team_room._when(begins[0]), team_room._when(ends)
            return when is not None and (first is None or when >= first) and (last is None or when < last)

        for q in self.asked.of(space_id):
            here = (not cut or q["after_seq"] >= begins[1]) and (not before or q["after_seq"] < before - 1)
            if not here and (before or q["state"] != "open"):
                continue
            # Under the answer of the job that asked: that is where the talk stopped and waits. One from before this page still waits, so it stands last.
            later = [n for n, i in enumerate(out) if i.get("seq", 0) > q["after_seq"]] if here else []
            place = (later[0] + (out[later[0]]["kind"] == "said")) if later else len(out)
            out.insert(place, {**q, "kind": "question", "at": q["asked_at"]})
        came = team_room._when((self.store.get_space(space_id) or {}).get("created_at"))
        for r in self.data.routines(space_id):
            made_at = datetime.fromtimestamp(int(r["created_at"]), timezone.utc)
            if inside(made_at.isoformat()) and not (came and made_at < came + timedelta(minutes=2)):  # those it came with are behind its name
                self._into(out, {"kind": "routine", "id": "r" + r["id"], "at": made_at.isoformat(), "name": r["name"], "on": bool(r["enabled"])})
        for run in self.store.list_runs(space_id, 200):
            if run["status"] == "cancelled" and run["finished_at"] and out and inside(run["finished_at"]):
                self._into(out, {"kind": "stop", "id": "s" + run["id"], "at": run["finished_at"]})
        return out, cut

    @staticmethod
    def _into(out: list[dict[str, Any]], item: dict[str, Any]) -> None:
        """By time: after everything that was there when it happened."""
        when = team_room._when(item["at"])
        place = len(out)
        while place and (out[place - 1]["at"] is None or (when and (t := team_room._when(out[place - 1]["at"])) and t > when)):
            place -= 1
        out.insert(place, item)

    def view(self, space: dict[str, Any], me: Person | None = None, *, most: int = 0, before: int = 0, back_to: bool = False) -> dict[str, Any]:
        """``most``: a page with about so many items, the newest, or those from before the place ``before``. ``back_to``: as far back
        as what this person has not read yet."""
        space_id, mine = space["id"], me.id if me else ""
        seen = self.seen(mine, space_id) if me else 0
        items, cut = self.items(space_id, mine, most=most, before=before, since=seen if back_to else 0)
        workers = self.workers(space_id)
        now = self.now(space_id, workers)
        name = team_room.shown_name(space["title"])
        names = {a["id"]: name if a["name"] == team_room.LEAD else team_room.shown_name(a["name"]) for a in self.store.list_agents(space_id)}
        works = {w["id"]: w for w in workers}
        run_id = self.crew.runtime._space_run.get(space_id)
        run = self.store.get_run(run_id) if run_id else None
        waiting = []
        for m in self.next.rows(space_id):
            added, meta = FILES_ADDED.search(m["content"] or ""), m.get("meta") or {}
            waiting.append({
                "id": m["id"], "at": m["created_at"], "text": FILES_ADDED.sub("", m["content"] or ""), "files": [{"name": team_room._file_name(p.strip()), "path": p.strip()} for p in added[1].split(", ")] if added else [],
                "by": str(meta.get("by_name") or "") if meta.get("by") and meta["by"] != mine else "",
            })  # fmt: skip
        return {
            "id": space_id, "name": name, "items": items, "cut": cut, "busy": bool(now), "now": now["text"] if now else "",
            "from": next((i["seq"] for i in items if i.get("seq")), 0), "seen": seen, "next": waiting,
            "run_id": run_id, "started_at": run["started_at"] if run else None, "elapsed": elapsed(run), "seq": self.store.max_seq(space_id),
            "asks": [team_room.ask_view(c, names.get(str(c.get("agent_id")), name), name) for c in self.store.pending_confirms(space_id)],
            "team": [{"id": a["id"], "name": team_room.shown_name(a["name"]), "busy": a["id"] in works, "now": works[a["id"]]["text"] if a["id"] in works else ""} for a in self._team(space_id)],
        }  # fmt: skip

    def _notes_text(self, space_id: str) -> str:
        notes = [f["description"] for f in self.crew.runtime._mem(space_id).public_facts()]
        return "I remember:\n" + "\n".join(f"- {n}" for n in notes) if notes else "I have no notes yet. Write /remember and what I should keep in mind."

    # -- behind its name -----------------------------------------------------------------

    def about(self, space: dict[str, Any], files: list[dict[str, Any]]) -> dict[str, Any]:
        space_id = space["id"]
        now = self.now(space_id)
        items, _cut = self.items(space_id)
        made: dict[str, dict[str, Any]] = {}
        for item in items:
            for f in item.get("files") or []:
                if f.get("url"):
                    made[f["url"]] = {**f, "at": item["at"]}
        for f in files:
            made[f["path"]] = {"name": team_room._file_name(f["path"]), "path": f["path"], "at": f["modified"], "size": f["size"]}
        last = next((r["text"] for i in reversed(items) for r in reversed(i.get("results") or []) if r["ok"]), "")
        return {
            "now": now, "last": last, "job": str(self.data.profile(space_id).get("job") or ""),
            "files": sorted(made.values(), key=lambda f: str(f["at"] or ""), reverse=True)[:60], "files_total": len(made),
            "uses": self.uses(space_id), "asks": self.asks(space_id),
            "remembers": [{"name": f["name"], "text": f["description"]} for f in self.crew.runtime._mem(space_id).public_facts()],
        }  # fmt: skip

    def _tools(self, space_id: str) -> tuple[set[str], frozenset[str]]:
        """What this copy offers the lead, and what a person switched off for it."""
        from CortexOS.crew.runtime import _str_list

        lead = self.crew.runtime.ensure_manager(space_id)
        row = self.store.get_agent(lead["id"]) or lead
        offered = {s["function"]["name"].split("_", 2)[-1] if s["function"]["name"].startswith("mcp_") else s["function"]["name"] for s in self.crew.runtime._toolspecs(True, row)}
        if not self.crew.approvals.covers("web_fetch", "web_fetch"):
            offered.discard("web_fetch")  # offered to the model, and refused until the server allows it
        return offered, helper_kinds.refused(_str_list(row.get("deny_tools")))

    def uses(self, space_id: str) -> list[dict[str, Any]]:
        offered, off = self._tools(space_id)
        return helper_kinds.groups(offered, set(off))

    def set_uses(self, space_id: str, uses: list[str]) -> None:
        """What is switched off is refused by the tool gate, for this helper and for those it brings in."""
        self.crew.runtime.ensure_manager(space_id)
        self.store.upsert_agent(space_id, team_room.LEAD, deny_tools=helper_kinds.denies(uses))

    def asks(self, space_id: str) -> list[dict[str, Any]]:
        """What it may do without asking: each kind of action that can be taken back, and whether it asks first."""
        offered, off = self._tools(space_id)
        return self.crew.runtime.ask_first.listing(space_id, offered - off)

    def ideas(self, space_id: str, files: list[Any]) -> dict[str, Any]:
        return chat_ideas.ideas({u["id"] for u in self.uses(space_id) if u["on"]}, files)

    def remember(self, space_id: str, text: Any) -> None:
        """A line that a person wrote for it. It is read before every job, like the ones it keeps itself."""
        from CortexOS.crew.memory import CrewMemoryError

        line = " ".join(bots._clean(text, "what it should remember", 600).split())
        try:
            self.crew.runtime._mem(space_id).remember(bots.note_name(line), line if len(line) <= NOTE_CHARS else line[: NOTE_CHARS - 3] + "...", line)
        except CrewMemoryError as exc:
            raise bots.BotError(f"That could not be kept: {exc}.") from exc

    def can(self) -> list[dict[str, str]]:
        """What "/" offers in a chat: the server's own commands that a customer may use, in plain words."""
        from CortexOS.crew import commands

        return [{"slash": c["slash"], **_SAID[c["slash"]]} for c in bots.fit_commands(commands.catalog()) if c["slash"] in _SAID]

    # -- good ------------------------------------------------------------------------------

    def good(self, space_id: str, message_id: str, on: bool) -> None:
        """A thumbs-up is a note the helper reads before its next job. Taking it back takes the note out."""
        from CortexOS.crew.memory import CrewMemoryError

        row = self.store.get_message(message_id)
        if row is None or row["space_id"] != space_id or row["role"] != "assistant":
            raise bots.BotError("There is no such answer in this chat.")
        note, mem = f"good-answer-{message_id[:8]}", self.crew.runtime._mem(space_id)
        plain = re.sub(r"[*_`#|]+", " ", team_room._said(row["content"])[0])
        text = " ".join(plain.split())
        short = " ".join(re.split(r"\n\s*\n", plain.strip())[0].split())
        try:
            if on:
                mem.remember(note, "The person marked this answer as good. Do it like this again: " + (short if len(short) <= 135 else short[:132] + "..."), text[:1500])
            elif any(f.name == note for f in mem.list_facts()):
                mem.forget(note)
        except CrewMemoryError as exc:
            raise bots.BotError(f"That could not be kept: {exc}.") from exc
        with self.store._lock:
            if on:
                self.store._db.execute("INSERT OR IGNORE INTO bot_good (message_id, space_id, note, at) VALUES (?, ?, ?, ?)", (message_id, space_id, note, datetime.now(timezone.utc).isoformat()))
            else:
                self.store._db.execute("DELETE FROM bot_good WHERE message_id = ?", (message_id,))
            self.store._db.commit()

    def forget(self, space_id: str, name: str) -> None:
        """Take one note out. When it came from a thumbs-up, that goes too."""
        from CortexOS.crew.memory import CrewMemoryError

        try:
            self.crew.runtime._mem(space_id).forget(name)
        except CrewMemoryError as exc:
            raise bots.BotError("That note is not there any more.") from exc
        with self.store._lock:
            self.store._db.execute("DELETE FROM bot_good WHERE space_id = ? AND note = ?", (space_id, name))
            self.store._db.commit()
