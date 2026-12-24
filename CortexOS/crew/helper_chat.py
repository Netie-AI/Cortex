"""One helper's chat and its side panel, in plain words. Customer mode only.

Like the team room it keeps almost nothing of its own: it reads the messages, runs, approvals, routines,
questions and files Crew already has, and turns them into what a person reads. The page never gets a
tool's name or what was given to it. The one thing kept here is which answers a person marked as good;
each of those is also a note the helper reads before its next job.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from CortexOS.crew import a2a, bots, characters, helper_kinds, life, questions, team_room

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

SHOWN = 1500  # messages read back; a chat longer than this starts there and says so
WHY_CHARS = 180

# What a finished tool call did. The True ones are results a person looks for; the others are steps on the way.
_DID: dict[str, tuple[str, bool]] = {
    "ws_read": ("Read {file}", False), "ws_ls": ("Looked through the files", False), "ws_glob": ("Looked through the files", False),
    "ws_write": ("Saved {file}", True), "ws_edit": ("Changed {file}", True), "table_calc": ("Worked out the numbers", False),
    "ask_business": ("Looked up your company data", False), "business_figures": ("Looked up your company figures", False),
    "find_records": ("Looked in the company record", False), "read_customer": ("Read about a customer", False),
    "save_record": ("Saved to the company record", True), "add_task": ("Added a task", True), "my_tasks": ("Looked at the tasks", False),
    "plan_read": ("Read the plan", False), "plan_propose": ("Proposed a change to the plan", True),
    "make_deck": ("Made slides", True), "make_workbook": ("Made a workbook", True), "forecast": ("Worked out a forecast", True), "match_bills": ("Matched orders, deliveries and bills", True),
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
    "coding_job_start": ("Asked for a coding job", True),
    "coding_job_look": ("Looked at a coding job", False),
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
}  # fmt: skip
_QUIET = frozenset({"spawn_agent", "wait_for_replies", "send_to_agent", "ask_agent", "broadcast", "finish", "stop_agent", questions.ASK})
# The tool gate writes for whoever runs the server.
_WHY = (
    ("gated tool needs operator approval", "Web pages are not switched on for helpers."),
    ("agent grant denies", "You switched this off for this helper."),
    ("operator denied", "You did not allow it, or nobody answered in time."),
)
_FILES = re.compile(r"\n\nFiles added: ([^\n]+)\s*$")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS bot_good (
    message_id TEXT PRIMARY KEY,
    space_id TEXT NOT NULL,
    note TEXT NOT NULL,
    at TEXT NOT NULL
);
"""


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
    for sign, words in _WHY:
        if sign in outcome:
            return {"text": text, "ok": False, "main": True, "why": words}
    why = team_room._said(re.sub(r"^(denied|tool error|error|refused|no answer)\W*", "", outcome, flags=re.I))[0].split("\n")[0]
    return {"text": text, "ok": False, "main": True, "why": why[:WHY_CHARS]}


class Chat:
    """Reads one helper's chat."""

    def __init__(self, crew: CrewApp) -> None:
        self.crew, self.store, self.data = crew, crew.store, bots.BotStore(crew.store)
        self.faces = characters.Faces(crew.store)
        self.asked = questions.store_for(crew.settings.data_dir)
        with crew.store._lock:
            crew.store._db.executescript(_SCHEMA)

    # -- the list ------------------------------------------------------------------

    def _team(self, space_id: str) -> list[dict[str, Any]]:
        return [a for a in self.store.list_agents(space_id) if a["name"] != team_room.LEAD and life.is_alive(a)]

    def now(self, space_id: str) -> dict[str, Any] | None:
        """What is being done this moment, by the lead or else by one of the others."""
        if not self.crew.runtime._space_run.get(space_id):
            return None
        for agent_id in self.crew.runtime.running_ids(space_id):
            handle = self.crew.runtime._handles.get(agent_id)
            if handle and handle.doing and handle.doing[0] != "wait_for_replies":
                tool, args = handle.doing
                path = str((args or {}).get("path") or "") if isinstance(args, dict) and tool.startswith("ws_") else ""
                return {"text": team_room.step_line(tool, args), "path": path}
        return {"text": "Thinking", "path": ""}

    def listing(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The list on the left: who, how they look, what they do now, and what waits for the person."""
        open_ = [q["space_id"] for q in self.asked.waiting()]
        faces = self.faces.of(r["id"] for r in sorted(rows, key=lambda r: r["id"]) if r["id"])
        out = []
        for r in rows:
            now, team = self.now(r["id"]), self._team(r["id"])
            said, _cut = team_room._said(r["last_message"])
            out.append({
                **r, "last_message": _FILES.sub("", said), "busy": bool(now), "now": now["text"] if now else "", "face": faces[r["id"]],
                "questions": open_.count(r["id"]), "team": [{"id": a["id"], "name": team_room.shown_name(a["name"])} for a in team],
            })  # fmt: skip
        return out

    # -- the chat --------------------------------------------------------------------

    def _good(self, space_id: str) -> set[str]:
        with self.store._lock:
            return {r[0] for r in self.store._db.execute("SELECT message_id FROM bot_good WHERE space_id = ?", (space_id,))}

    def items(self, space_id: str) -> tuple[list[dict[str, Any]], bool]:
        rows = self.store.list_messages(space_id, limit=100_000)
        cut, rows = len(rows) > SHOWN, rows[-SHOWN:]
        names = {a["id"]: team_room.shown_name(a["name"]) for a in self.store.list_agents(space_id)}
        lead = next((a["id"] for a in self.store.list_agents(space_id) if a["name"] == team_room.LEAD), "")
        good, hidden = self._good(space_id), self.asked.answer_messages(space_id)
        out: list[dict[str, Any]] = []
        results: list[dict[str, Any]] = []
        files: dict[str, dict[str, Any]] = {}
        handed: list[dict[str, Any]] = []
        theirs: dict[str, list[dict[str, Any]]] = {}

        def close(row: dict[str, Any] | None = None) -> None:
            """What a job did belongs to the answer that ends it. A job with no answer still shows it."""
            nonlocal results, files, handed, theirs
            if handed:
                out.append({"kind": "handed", "id": "h" + handed[0]["id"], "at": handed[0]["at"], "parts": handed})
            if row is None and (results or files):
                row = {"kind": "said", "id": f"d{out[-1]['id'] if out else ''}", "at": results[-1]["at"] if results else None, "text": "", "good": False, "real": False}
            if row is not None:
                out.append({**row, "results": [{k: v for k, v in r.items() if k != "at"} for r in results], "files": list(files.values())})
            results, files, handed, theirs = [], {}, [], {}

        for m in rows:
            role, at = m["role"], m["created_at"]
            if role == "user":
                close()
                if m["id"] in hidden:
                    continue
                added = _FILES.search(m["content"] or "")
                out.append({
                    "kind": "you", "id": m["id"], "seq": m["seq"], "at": at, "text": _FILES.sub("", m["content"] or ""), "to": names.get(m.get("to_agent_id"), "") if m.get("to_agent_id") not in {None, lead} else "",
                    "files": [{"name": team_room._file_name(p), "path": p} for p in (x.strip() for x in added[1].split(", "))] if added else [],
                })  # fmt: skip
            elif role == "tool":
                meta = m.get("meta") or {}
                tool = str(meta.get("tool") or "").split(".")[-1]
                args = meta.get("args") if isinstance(meta.get("args"), dict) else {}
                line = did(tool, args, str(m["content"] or ""))
                if line and not (results and results[-1]["text"] == line["text"] and results[-1]["ok"] == line["ok"]):
                    results.append({**line, "at": at})
                made = team_room._made(m)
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
                words = team_room.note_words(raw)
                if words:
                    close()
                    out.append({"kind": "note", "id": m["id"], "at": at, "text": words, "retry": bool(re.search(r"failed|crashed|no model provider|not configured|picked up", raw, re.I))})
        busy = bool(self.crew.runtime._space_run.get(space_id))
        if busy:  # what the running job did so far belongs to its live line, not to an answer
            live = {"results": [{k: v for k, v in r.items() if k != "at"} for r in results], "files": list(files.values())}
            results, files = [], {}
            close()
            out.append({"kind": "live", "id": "live", "at": None, **live})
        else:
            close()
        for q in self.asked.of(space_id):
            # Under the answer of the job that asked: that is where the talk stopped and waits.
            later = [n for n, i in enumerate(out) if i.get("seq", 0) > q["after_seq"]]
            place = (later[0] + (out[later[0]]["kind"] == "said")) if later else len(out)
            out.insert(place, {**q, "kind": "question", "at": q["asked_at"]})
        for r in self.data.routines(space_id):
            made_at = datetime.fromtimestamp(int(r["created_at"]), timezone.utc).isoformat()
            self._into(out, {"kind": "routine", "id": "r" + r["id"], "at": made_at, "name": r["name"], "on": bool(r["enabled"])})
        return out, cut

    @staticmethod
    def _into(out: list[dict[str, Any]], item: dict[str, Any]) -> None:
        """By time: after everything that was there when it happened."""
        when = team_room._when(item["at"])
        place = len(out)
        while place and (out[place - 1]["at"] is None or (when and (t := team_room._when(out[place - 1]["at"])) and t > when)):
            place -= 1
        out.insert(place, item)

    def view(self, space: dict[str, Any]) -> dict[str, Any]:
        space_id = space["id"]
        items, cut = self.items(space_id)
        now = self.now(space_id)
        name = team_room.shown_name(space["title"])
        names = {a["id"]: name if a["name"] == team_room.LEAD else team_room.shown_name(a["name"]) for a in self.store.list_agents(space_id)}
        running = set(self.crew.runtime.running_ids(space_id))
        return {
            "id": space_id, "name": name, "items": items, "cut": cut, "busy": bool(now), "now": now["text"] if now else "",
            "run_id": self.crew.runtime._space_run.get(space_id), "seq": self.store.max_seq(space_id),
            "asks": [team_room.ask_view(c, names.get(str(c.get("agent_id")), name)) for c in self.store.pending_confirms(space_id)],
            "team": [{"id": a["id"], "name": team_room.shown_name(a["name"]), "busy": a["id"] in running} for a in self._team(space_id)],
        }  # fmt: skip

    # -- the side panel ------------------------------------------------------------------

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
            "now": now, "last": last,
            "files": sorted(made.values(), key=lambda f: str(f["at"] or ""), reverse=True)[:60],
            "uses": self.uses(space_id),
            "remembers": [{"name": f["name"], "text": f["description"]} for f in self.crew.runtime._mem(space_id).public_facts()],
        }  # fmt: skip

    def uses(self, space_id: str) -> list[dict[str, Any]]:
        from CortexOS.crew.runtime import _str_list

        lead = self.crew.runtime.ensure_manager(space_id)
        row = self.store.get_agent(lead["id"]) or lead
        offered = {s["function"]["name"].split("_", 2)[-1] if s["function"]["name"].startswith("mcp_") else s["function"]["name"] for s in self.crew.runtime._toolspecs(True, row)}
        if not self.crew.approvals.covers("web_fetch", "web_fetch"):
            offered.discard("web_fetch")  # offered to the model, and refused until the server allows it
        return helper_kinds.groups(offered, set(_str_list(row.get("deny_tools"))))

    def set_uses(self, space_id: str, uses: list[str]) -> None:
        """What is switched off is refused by the tool gate, for this helper and for those it brings in."""
        self.crew.runtime.ensure_manager(space_id)
        self.store.upsert_agent(space_id, team_room.LEAD, deny_tools=helper_kinds.denies(uses))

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
