"""The team room: one job, done by several helpers, seen on one screen.

It keeps nothing of its own. Everything is read from what Crew already stores (agents,
messages, runs, approvals) and turned into plain words here, on the server, so the page
never receives a tool's name, its arguments or a file's contents. The one exception is an
approval: the person must see the whole of what they allow.

Customer mode only, like the rest of the company app.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from CortexOS.crew import a2a, activity, approvals, bots, life
from CortexOS.crew.config import active_provider
from CortexOS.crew.store import CrewStore

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

LEAD = "Manager"  # what the runtime calls it; the person knows it by its own name
YOU = "You"
TALK_ROWS = 400
TALK_CHARS = 8000
STEP_ROWS = 80
JOBS = 12
NAME_CHARS = 40
TEXT_CHARS = 4000

# What a tool does, in words. {file} is a file name, never a path or a file's contents.
_DOING = {
    "ws_ls": "Looking through the files",
    "ws_glob": "Looking through the files",
    "ws_read": "Reading {file}",
    "ws_write": "Writing {file}",
    "ws_edit": "Changing {file}",
    "table_calc": "Working out numbers",
    "ask_business": "Asking your company data",
    "business_figures": "Looking at your company figures",
    "find_records": "Looking in your company records",
    "read_customer": "Reading about a customer",
    "save_record": "Saving to your company records",
    "add_task": "Adding a task",
    "my_tasks": "Looking at the tasks",
    "make_deck": "Making slides",
    "make_workbook": "Making a workbook",
    "forecast": "Working out a forecast",
    "draft_email": "Writing an email draft",
    "gathered_data": "Looking at the data you loaded",
    "search_gathered_text": "Searching the documents you loaded",
    "remember": "Making a note",
    "recall": "Checking its notes",
    "forget": "Removing a note",
    "web_fetch": "Opening {site}",
    "skill_use": "Reading how this is done here",
    "skill_find": "Looking through its skills",
    "skill_check": "Having the result checked",
    "skill_suggest": "Proposing a change to a skill",
    "spawn_agent": "Bringing in a helper",
    "send_to_agent": "Writing to the team",
    "ask_agent": "Asking the team",
    "broadcast": "Writing to everyone",
    "wait_for_replies": "Waiting for the team",
    "stop_agent": "Stopping a helper",
    "finish": "Finishing",
    "pointer_status": "Checking the computer",
    "pointer_observe": "Looking at the screen",
    "pointer_act": "Using the computer",
    "app_make": "Making a page",
    "app_state": "Looking at the pages",
    "flow_make": "Drawing the work",
    "flow_state": "Looking at how the work is drawn",
    "computer_see": "Looking at a web page",
    "computer_do": "Working on its computer",
    "computer_run": "Running a program on its computer",
    "computer_files": "Using the files of its computer",
    "stock_find": "Asking the warehouse",
    "machines_look": "Looking at the machines",
    "stock_read": "Reading the warehouse list",
    "stock_suggest": "Suggesting a move in the warehouse",
    "calendar_read": "Reading the calendar",
    "calendar_free": "Looking for a free time",
    "calendar_suggest": "Suggesting a day for the calendar",
    "doc_find": "Looking through the docs",
    "doc_read": "Reading a doc",
    "doc_new": "Writing a doc",
    "doc_suggest": "Suggesting a change in a doc",
    "table_list": "Looking at the tables",
    "table_read": "Reading a table",
    "table_suggest": "Suggesting changes to a table",
    "make_film": "Making a film",
    "film_state": "Looking at how the film is going",
    "make_video": "Making a video",
    "past_find": "Looking through past work",
    "past_read": "Reading past work",
    "start_campaign": "Preparing a campaign",
    "where_is": "Finding where it is",
    "mail_draft": "Writing a reply draft",
    "mail_find": "Looking through the mail",
    "mail_read": "Reading a mail",
    "netie_recall": "Looking in what it knows",
    "netie_remember": "Making a note",
    "plan_propose": "Proposing a change to the plan",
    "plan_read": "Reading the plan",
    "prepare_draft": "Preparing a draft",
    "propose_workflow": "Drawing up the steps",
    "read_services_again": "Reading your online services again",
    "research": "Researching a question",
    "web_collect": "Collecting a table from a website",
    "web_read": "Reading {site}",
    "web_search": "Searching the internet",
    "ask_person": "Asking you",
    "plan_job": "Writing a plan",
    "job_state": "Looking at a job",
    "verdict": "Writing down what it found",
    "pick_best": "Picking the best one",
    "more_tools": "Getting more tools",
}
_TOOL_NAMES = re.compile(r"\b(" + "|".join(sorted(k for k in _DOING if "_" in k)) + r")\b")
_FAILED = re.compile(r"^(denied|tool error|error|refused|no answer)", re.I)
_MADE_LINK = re.compile(r"^(?:Made|Draft only, not sent:) (.+?) \((/crew/outputs/files/[A-Za-z0-9_-]+)\)")
# System notes are written for whoever runs the server. Only these have words for a customer.
NO_AI = "No AI is connected, so this was not answered. The owner connects one on the Vault page. If that is not you, ask an owner."
_NOTES = (
    (re.compile(re.escape(NO_AI)), NO_AI),
    (re.compile(r"no model provider|not configured", re.I), "No AI model is connected, so nobody can work."),
    (re.compile(r"budget exhausted", re.I), "The team reached the work limit for one job and stopped."),
    (re.compile(r"cut off after", re.I), "A helper ran out of time. Its part is missing from the answer."),
    (re.compile(r"run (failed|crashed)", re.I), "The job broke off. Send the request again to retry."),
    (re.compile(r"resumed after a restart", re.I), "The server restarted. The job goes on where it was."),
    (re.compile(r"stopped by a restart", re.I), "The server restarted and this job was not picked up again."),
)
_LOGIN = re.compile(r"password|passwd|otp|2fa|totp|login|sign-?in", re.I)


# -- words -------------------------------------------------------------------


def shown_name(name: Any) -> str:
    return " ".join(str(name or "").replace("_", " ").split()) or "Helper"


def _file_name(value: Any) -> str:
    raw = str(value or "").replace("\\", "/").rstrip("/").split("/")[-1]
    clean = "".join(c for c in raw if c.isprintable()).strip()
    return clean if len(clean) <= 80 else clean[:60] + "..." + clean[-16:]


def step_line(tool: Any, args: Any) -> str:
    """One plain line for a tool call. Nothing from ``args`` but a file name or a site."""
    given = args if isinstance(args, dict) else {}
    name = str(tool or "").split(".")[-1]
    if name.startswith("mcp_pointer_"):
        name = name[len("mcp_pointer_") :]
    site = ""
    if name in {"web_fetch", "web_read"}:
        try:
            site = (urlsplit(str(given.get("url") or "")).hostname or "")[:80]
        except ValueError:
            site = ""
    line = _DOING.get(name, "Working")
    return line.format(file=_file_name(given.get("path")) or "a file", site=site or "a web page")


def _said(text: Any) -> tuple[str, bool]:
    """What one helper wrote to another, without our tool names. Plain text; the page never parses it."""
    clean = _TOOL_NAMES.sub("its tools", str(text or "")).strip()
    return clean[:TALK_CHARS], len(clean) > TALK_CHARS


def _step(row: dict[str, Any]) -> str:
    """An approval's step in full. Whatever has no words of its own is shown as it is."""
    rest = {k: v for k, v in row.items() if k not in {"type", "safety"}}
    kind = str(row.get("type") or "")
    text = rest.pop("value", None) if rest.get("value") is not None else rest.pop("text", None)
    line = kind or "Step"
    if kind.endswith("click") and rest.get("x") is not None and rest.get("y") is not None:
        word = {"click": "Click", "doubleclick": "Double-click", "rightclick": "Right-click"}
        line = f"{word.get(kind, kind)} at {rest.pop('x')}, {rest.pop('y')}"
    elif kind == "type" and text is not None:
        line, text = f'Type "{text}"', None
    elif kind in {"key", "hotkey", "press"} and text is not None:
        line, text = f"Press {text}", None
    elif kind == "open" and rest.get("target") is not None:
        line = f"Open {rest.pop('target')}"
    elif kind == "open" and text is not None:
        line, text = f"Open {text}", None
    elif kind == "wait" and isinstance(rest.get("ms"), int):
        line = f"Wait {rest.pop('ms') / 1000:g} seconds"
    if text is not None:
        rest["text"] = text
    return line + (f" {json.dumps(rest, ensure_ascii=False)}" if rest else "")


def ask_view(row: dict[str, Any], who: str, lead: str = "") -> dict[str, Any]:
    """``who`` asks. ``lead`` is the helper whose chat it is, when that is somebody else."""
    args = row.get("args") or {}
    tool = str(row.get("tool") or "").split(".")[-1]
    title, lines, yes, no = f"{who} asks to use {tool.replace('_', ' ')}", [], "Allow", "No"
    kind = "action"
    always: dict[str, str] | None = None
    shows: list[dict[str, str]] = []
    if tool == bots.BUDGET_TOOL:
        kind = "budget"
        title = f"This job has used {int(args.get('used') or 0):,} tokens. Go on?"
        lines = ["The whole team is paused until you answer. If you stop, saved files stay."]
        yes, no = f"Go on, up to {int(args.get('more') or 0):,} more", "Stop the job here"
    elif tool == "pointer_act" and isinstance(args.get("actions"), list):
        steps = [_step(s) if isinstance(s, dict) else str(s) for s in args["actions"]]
        title, lines = f"{who} wants to do this on your computer", steps
        yes = "Allow this step" if len(steps) == 1 else f"Allow these {len(steps)} steps"
    elif tool == "pointer_act":
        title = f"{who} wants to plan this on your computer"
        lines = [str(args.get("instruction") or ""), "Clicks and opening apps come back to you first."]
    elif tool == "web_fetch":
        title, lines = f"{who} wants to open this web page", [str(args.get("url") or "")]
    elif tool == "web_out":  # something of the company's own is in it (``jobs_asks.online``)
        from CortexOS.crew import web_find

        title, yes, no = f"{who} wants to {web_find.wants(str(args.get('kind') or ''))}", "Let it out", "Keep it here"
        named = {"search": "Words", "research": "Question"}.get(str(args.get("kind")), "Address")
        shows = [{"label": named, "text": str(args.get("text") or "")}, {"label": "Why", "text": " ".join(f"{str(h).rstrip('.')}." for h in args.get("holds") or [])}]
        lines = [f"{s['label']}: {s['text']}" for s in shows]
    elif tool == "computer_out":  # what a page on a computer wants to send (``jobs_asks.on_computer``). The fields are kept with the computer, and only until this is answered
        from CortexOS.crew import computers

        title, yes, no = f"{who} wants to send something from a page", "Yes, send it", "No"
        if ask := next((a for a in computers.current().asks(state="held") if a["id"] == args.get("ask")), None):
            title = computers.wants(ask, who)
            rows = [("Goes to", f"{ask['method']} {ask['to']}", ""), *computers.goes(ask), ("Note", " ".join(filter(None, [ask["why"], ask["note"]])), "")]
            shows = [{"label": label, "text": f"{text} (hidden on the page)" if hidden else text} for label, text, hidden in rows if text]
        lines = [f"{s['label']}: {s['text']}" for s in shows]
    elif always := approvals.always_for(row.get("tool"), lead or who):
        from CortexOS.crew import shared  # it imports this module's neighbours

        title = f"{who} wants to {'add' if tool == 'add_task' else 'write' if tool == 'doc_new' else 'save'} {shared.what(tool, args)}"
        shows = shared.shows({k: v for k, v in args.items() if k != "kind"})  # the title names the kind
        lines = [f"{s['label']}: {s['text']}" for s in shows]
    else:
        lines = [f"{k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}" for k, v in args.items()]
    return {
        "id": row["id"],
        "agent_id": row.get("agent_id"),
        "who": who,
        "kind": kind,
        "title": title,
        "lines": [x for x in lines if x],
        "yes": yes,
        "no": no,
        "always": always,  # what "Always allow" covers, in words; None where it is not offered
        "shows": shows,  # the same as ``lines``, with the names of the parts apart
        "own_hands": kind == "action" and not always and bool(_LOGIN.search(json.dumps(args))),
        "at": row.get("created_at"),
    }


# -- one job, out of the transcript --------------------------------------------


def _wire(msg: dict[str, Any]) -> dict[str, Any]:
    return a2a.a2a_meta(msg)


def _tool(msg: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    meta = msg.get("meta") or {}
    args = meta.get("args")
    return str(meta.get("tool") or "").split(".")[-1], args if isinstance(args, dict) else {}


def _made(msg: dict[str, Any]) -> dict[str, str] | None:
    """The file a finished tool call saved, if it saved one."""
    tool, args = _tool(msg)
    text = str(msg.get("content") or "")
    if tool in {"ws_write", "ws_edit"} and text.startswith("wrote "):
        path = str(args.get("path") or "").strip().replace("\\", "/").lstrip("/")
        return {"name": _file_name(path), "path": path} if path else None
    if tool == "ask_business" and "\n(wrote " in text:  # its rows, saved by code
        path = str(args.get("save_as") or "").strip().replace("\\", "/").lstrip("/")
        return {"name": _file_name(path), "path": path} if path else None
    if tool in {"make_deck", "make_workbook", "draft_email"} and (hit := _MADE_LINK.match(text)):
        return {"name": _file_name(hit.group(1)), "url": hit.group(2)}
    return None


def files_made(store: CrewStore, space_id: str, from_seq: int) -> list[str]:
    found = [_made(m) for m in store.list_messages(space_id, after=from_seq, limit=10_000) if m["role"] == "tool"]
    return list(dict.fromkeys(f["name"] for f in found if f))


def _when(text: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text))
    except ValueError:
        return None


class Room:
    """Reads one space. ``rows`` are the messages of the chosen job."""

    def __init__(self, crew: CrewApp, space: dict[str, Any], wanted: str = "") -> None:
        self.crew, self.store, self.runtime = crew, crew.store, crew.runtime
        self.space = space
        self.agents = {a["id"]: a for a in self.store.list_agents(space["id"])}
        self.lead = next((a for a in self.agents.values() if a["name"] == LEAD), None)
        self.lead_name = shown_name(space["title"])
        self.runs = self.store.list_runs(space["id"], JOBS)
        starts = [n for r in self.runs if (n := int(r["stats"].get("from_seq") or 0))]
        after = min(starts, default=1) - 1
        self.all = self.store.list_messages(space["id"], after=after, limit=100_000)
        self.jobs = self._jobs()
        live = self.runtime._space_run.get(space["id"])
        self.job = next((j for j in self.jobs if j["id"] == wanted), None) if wanted else None
        if wanted and self.job is None:
            raise HTTPException(404, "That job is not here any more.")
        if self.job is None:
            self.job = next(
                (j for j in self.jobs if j["id"] == live),
                next((j for j in self.jobs if j["team"]), self.jobs[0] if self.jobs else None),
            )
        self.live = bool(self.job and self.job["id"] == live)
        self.rows = self.job["rows"] if self.job else []
        self.asks = self.store.pending_confirms(space["id"]) if self.live else []

    def _jobs(self) -> list[dict[str, Any]]:
        """Newest first. A job runs from the message that started it to the next job's message."""
        by_seq = {int(m["seq"]): m for m in self.all}
        out: list[dict[str, Any]] = []
        end = float("inf")
        for run in self.runs:
            first = int(run["stats"].get("from_seq") or 0)
            start = by_seq.get(first)
            # Clearing a chat starts the numbers again, so the old job's first message is gone.
            if start is None or start["role"] != "user" or start["created_at"] > run["started_at"]:
                continue
            rows = [m for m in self.all if first <= int(m["seq"]) < end]
            end = first
            team = any(m["role"] == "agent" for m in rows)
            out.append({"id": run["id"], "run": run, "first": start, "rows": rows, "team": team})
        return out

    def name(self, agent_id: Any) -> str:
        row = self.agents.get(str(agent_id or ""))
        if row is None:
            return "Someone who left"
        return self.lead_name if row["name"] == LEAD else shown_name(row["name"])

    # -- people --------------------------------------------------------------

    def _helpers(self) -> list[dict[str, Any]]:
        ids: dict[str, None] = {}
        for m in self.rows:
            if m["role"] in {"agent", "tool"} and m.get("agent_id"):
                ids[m["agent_id"]] = None
            if m.get("to_agent_id") and _wire(m).get("kind") not in {a2a.BROADCAST, a2a.NO_ANSWER}:
                ids[m["to_agent_id"]] = None
        if self.live:
            ids.update(dict.fromkeys(self.runtime.running_ids(self.space["id"])))
        lead = self.lead["id"] if self.lead else None
        return [self.agents[i] for i in ids if i in self.agents and i != lead]

    def person(self, row: dict[str, Any], *, lead: bool = False) -> dict[str, Any]:
        me = row["id"]
        steps, files, brief, ended = [], {}, "", ""
        work: list[dict[str, Any]] = []
        last = None
        for m in self.rows:
            wire = _wire(m)
            if m["role"] == "tool" and m.get("agent_id") == me:
                tool, args = _tool(m)
                bad = bool(_FAILED.match(str(m["content"] or "")))
                steps.append({"at": m["created_at"], "text": step_line(tool, args), "bad": bad})
                if made := _made(m):
                    files[made.get("path") or made["url"]] = made
                last = m["created_at"]
            elif m["role"] == "agent" and m.get("agent_id") == me:
                last = m["created_at"]
                # A reply to a question can also be its last word, so any message from it ends the
                # stretch; the next thing it does opens the stretch again.
                if m.get("to_agent_id") == (self.lead or {}).get("id"):
                    ended = str(wire.get("ended") or "done")
            elif m.get("to_agent_id") == me and m["role"] in {"user", "agent"}:
                if not brief and (m["role"] == "user" or wire.get("kind") == a2a.BRIEF):
                    brief = _said(m["content"])[0]
            else:
                continue
            self._stretch(work, m, me)
        running = self.live and (lead or self.runtime.is_running(me))
        ask = next((c for c in self.asks if c.get("agent_id") == me and c["tool"] != bots.BUDGET_TOOL), None)
        state, now = self._state(row, lead=lead, running=running, ask=ask, ended=ended, steps=steps, started=bool(brief))
        if lead:
            run = self.job["run"] if self.job else {}
            work = [{"from": run.get("started_at"), "to": run.get("finished_at")}] if run else []
        elif work and running:
            work[-1]["to"] = None
        elif work and work[-1]["to"] is None:
            work[-1]["to"] = max(last or "", work[-1]["from"])
        spent = (self.job["run"]["stats"].get("by_agent") or {}) if self.job else {}
        return {
            "id": me,
            "name": self.name(me),
            "brief": brief,
            "state": state,
            "now": now,
            "last_at": last,
            "tokens": int(spent.get(me) or 0),
            "files": list(files.values()),
            "work": work,
            "steps": steps[-STEP_ROWS:],
            "steps_total": len(steps),
        }

    def _stretch(self, work: list[dict[str, Any]], m: dict[str, Any], me: str) -> None:
        """Times at work: opened by a brief or message to it, closed by its word to the lead."""
        at = m["created_at"]
        if not work or work[-1]["to"] is not None:
            work.append({"from": at, "to": None})
        to_lead = m.get("to_agent_id") == (self.lead or {}).get("id")
        if m["role"] == "agent" and m.get("agent_id") == me and to_lead and _wire(m).get("kind") != a2a.ASK:
            work[-1]["to"] = at

    def _state(
        self, row: dict[str, Any], *, lead: bool, running: bool, ask: Any, ended: str,
        steps: list[dict[str, Any]], started: bool,
    ) -> tuple[str, str]:
        me = row["id"]
        if running and ask:
            return "needs_you", "Waiting for your answer"
        if running and any(c["tool"] == bots.BUDGET_TOOL for c in self.asks):
            return "paused", "Paused until you answer"
        if running:
            handle = self.runtime._handles.get(me)
            doing = handle.doing if handle else None
            asked = [self.name(i) for i in self.runtime.switch.waiting_targets(me)]
            if asked:
                return "waiting", "Waiting for " + " and ".join(asked)
            if life.canonical_status(row.get("status")) == life.STATUS_WAITING:
                busy = [self.name(i) for i in self.runtime.running_ids(self.space["id"]) if i != me]
                return "waiting", "Waiting for " + _and(busy) if busy else "Waiting for the team"
            if doing:
                return "working", step_line(*doing)
            if lead and not steps:
                return "working", "Planning the job"
            return "working", "Thinking" + (f", after {_low(steps[-1]['text'])}" if steps else " about the brief")
        if lead:
            state = self.state()
            return state, {"failed": "The job broke off", "stopped": "The job was stopped"}.get(state, "Finished")
        if ended == "done":
            return "done", "Finished"
        if ended == "failed":
            return "failed", "Did not finish"
        if ended == "stopped" or not life.is_alive(row):
            return "stopped", "Stopped before finishing"
        if self.live and started:
            return "working", "Starting"
        return "stopped", "Stopped before finishing"

    # -- the job ---------------------------------------------------------------

    def state(self) -> str:
        if self.job is None:
            return "none"
        run = self.job["run"]
        if self.live:
            if any(c["tool"] == bots.BUDGET_TOOL for c in self.asks):
                return "paused"
            return "needs_you" if self.asks else "working"
        if run["status"] == "done":
            return "stopped" if run["stats"].get("token_stop") else "done"
        return "failed" if run["status"] == "failed" else "stopped"

    def talk(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for m in self.rows:
            line = self._line(m)
            if line is None:
                continue
            before = out[-1] if out else {}
            if line["kind"] == a2a.BROADCAST:
                same = ("kind", "from_id", "text")
                if all(before.get(k) == line[k] for k in same):
                    continue  # stored once for each reader; said once
                line.update(to="everyone", to_id=None)
            out.append(line)
        return out[-TALK_ROWS:]

    def _line(self, m: dict[str, Any]) -> dict[str, Any] | None:
        wire, role = _wire(m), m["role"]
        kind, frm, frm_id, to = "", "", m.get("agent_id"), self.name(m.get("to_agent_id"))
        text, cut = _said(m["content"])
        if role == "user":
            kind, frm, frm_id = "you", YOU, None
        elif role == "agent":
            kind, frm = str(wire.get("kind") or a2a.TELL), self.name(frm_id)
            if wire.get("ended") == "stopped" and text.startswith("The person stopped me"):
                kind, frm, frm_id, text = "stopped", YOU, None, ""
                to = self.name(m.get("agent_id"))
            elif wire.get("ended") == "failed" and re.match(r"I (failed|crashed):", text):
                text = "I could not finish. The AI model or a tool stopped answering."
        elif role == "assistant":
            kind, frm, to = "answer", self.lead_name, YOU
        elif role == "system" and wire.get("kind") == a2a.NO_ANSWER:
            kind, frm, frm_id, to = "note", "", None, ""
            text = f"{self.name(m.get('agent_id'))} did not answer {self.name(m.get('to_agent_id'))}."
        elif role == "system":
            said = next((words for rule, words in _NOTES if rule.search(str(m["content"] or ""))), "")
            if not said:
                return None
            kind, frm, frm_id, to, text = "note", "", None, "", said
        else:
            return None
        to_id = m.get("to_agent_id") if kind not in {"answer", "note"} else None
        if kind == "stopped":
            to_id = m.get("agent_id")
        return {
            "seq": m["seq"], "from": frm, "from_id": frm_id, "to": to, "to_id": to_id,
            "text": text, "cut": cut, "at": m["created_at"], "kind": kind,
        }

    def view(self) -> dict[str, Any]:
        people = [self.person(a) for a in self._helpers()]
        lead = self.person(self.lead, lead=True) if self.lead else None
        files: dict[str, dict[str, Any]] = {}
        for p in [*([lead] if lead else []), *people]:
            for f in p["files"]:
                files[f.get("path") or f["url"]] = {**f, "by": p["name"]}
        job = None
        if self.job:
            run = self.job["run"]
            job = {
                "id": run["id"],
                "title": _said(self.job["first"]["content"])[0][:600],
                "state": self.state(),
                "live": self.live,
                "started_at": run["started_at"],
                "ended_at": run["finished_at"],
                "tokens": bots.tokens_used(run["stats"]),
                "token_limit": run["stats"].get("token_limit"),
            }
        return {
            "name": self.lead_name,
            "job": job,
            "lead": lead,
            "helpers": people,
            "talk": self.talk(),
            "asks": [ask_view(c, self.name(c.get("agent_id")), self.lead_name) for c in self.asks],
            "files": list(files.values()),
            "jobs": [
                {"id": j["id"], "title": _said(j["first"]["content"])[0][:80], "at": j["run"]["started_at"]}
                for j in self.jobs
                if j["team"] or j is self.job
            ],
            "most_at_once": bots.MAX_AT_ONCE,
            "read_at": activity.now(),
        }


def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _low(text: str) -> str:
    return text[:1].lower() + text[1:]


# -- routes ------------------------------------------------------------------


class HelperIn(BaseModel):
    name: str = ""
    brief: str = ""


class SayIn(BaseModel):
    text: str = ""


def build_team_router(crew: CrewApp) -> APIRouter:
    from CortexOS.crew.company_app import _customer_only

    router = APIRouter(prefix="/crew/team", dependencies=[Depends(_customer_only)])
    store, runtime = crew.store, crew.runtime

    def space(space_id: str) -> dict[str, Any]:
        row = store.get_space(space_id)
        if row is None or row["archived"]:
            raise HTTPException(404, "There is no helper with that address.")
        runtime.ensure_manager(space_id)
        return row

    def member(space_id: str, agent_id: str) -> dict[str, Any]:
        space(space_id)
        row = store.get_agent(agent_id)
        if row is None or row["space_id"] != space_id:
            raise HTTPException(404, "That helper is not on this team.")
        return row

    def clean(value: str, what: str, limit: int) -> str:
        try:
            return bots._clean(value, what, limit)
        except bots.BotError as exc:
            raise HTTPException(422, str(exc)) from None

    def note(space_id: str, action: str, subject: str) -> None:
        # The name of the helper, never what was written to it. Everybody reads this list, so of a private thread not even the name.
        if bots.BotStore(store).room_of(space_id) not in {"", "company"}:
            subject = "a helper in a private thread"
        activity.record("person", action, subject, "ok", {})

    async def send(space_row: dict[str, Any], agent: dict[str, Any], text: str) -> dict[str, Any]:
        result = await runtime.on_user_message(space_row["id"], text, to_agent=agent)
        if result.get("error"):
            raise HTTPException(503, "The AI model did not accept this. Check the model, then try again.")
        return {"ok": True, "agent_id": agent["id"], "job_id": result.get("run_id")}

    def model_ready(space_row: dict[str, Any]) -> None:
        if active_provider() is None and not (space_row.get("model") or "").strip():
            raise HTTPException(503, "No AI model is connected yet, so helpers cannot work.")

    @router.get("/{space_id}")
    async def read(space_id: str, job: str = "") -> dict[str, Any]:
        return Room(crew, space(space_id), job).view()

    @router.post("/{space_id}/helper")
    async def start(space_id: str, body: HelperIn) -> dict[str, Any]:
        from CortexOS.crew.runtime import AGENT_COLORS, _agent_name

        row = space(space_id)
        name = _agent_name(clean(body.name, "a name for the helper", NAME_CHARS))
        brief = clean(body.brief, "what the helper should do", TEXT_CHARS)
        if not name.replace("_", "").replace("-", ""):
            raise HTTPException(422, "Please use letters or numbers in the name.")
        model_ready(row)
        known = store.get_agent_by_name(space_id, name)
        if bots.taken_name(name, str(row["title"] or "")):
            raise HTTPException(409, "That name would read as you or as the lead. Use another one.")
        if known is not None and runtime.is_running(known["id"]):
            raise HTTPException(409, f"{shown_name(name)} is working already. Send it a message, or use another name.")
        if known is not None and not life.is_alive(known):
            raise HTTPException(409, f"{shown_name(name)} was removed. Use another name.")
        if len(runtime.running_ids(space_id)) >= bots.MAX_AT_ONCE:
            raise HTTPException(409, f"{bots.MAX_AT_ONCE} helpers are working already. Wait for one to finish, or stop one.")
        lead = runtime.ensure_manager(space_id)
        helper = store.upsert_agent(
            space_id, name, icon=name[:1].upper(), spawned_by=lead["id"],
            color=AGENT_COLORS[len(store.list_agents(space_id)) % len(AGENT_COLORS)],
        )
        if not life.can_accept(helper):  # it broke off in an earlier job
            store.set_agent_status(helper["id"], life.STATUS_IDLE)
        crew.bus.emit(space_id, "agent", {"agent": helper})
        done = await send(row, helper, brief)
        note(space_id, "started a helper", shown_name(name))
        return done

    @router.post("/{space_id}/{agent_id}/say")
    async def say(space_id: str, agent_id: str, body: SayIn) -> dict[str, Any]:
        agent = member(space_id, agent_id)
        text = clean(body.text, "a message", TEXT_CHARS)
        row = space(space_id)
        model_ready(row)
        if not life.is_alive(agent):
            raise HTTPException(409, "This helper was removed. Start a new one.")
        if agent["name"] != LEAD and not runtime.is_running(agent_id):
            if len(runtime.running_ids(space_id)) >= bots.MAX_AT_ONCE:
                raise HTTPException(409, f"{bots.MAX_AT_ONCE} helpers are working already. Wait for one to finish, or stop one.")
            if not life.can_accept(agent):  # it broke off earlier; a message from the person is a new try
                runtime._set_status(agent_id, life.STATUS_IDLE)
                agent = store.get_agent(agent_id) or agent
        return await send(row, agent, text)

    @router.post("/{space_id}/{agent_id}/stop")
    async def stop(space_id: str, agent_id: str) -> dict[str, Any]:
        agent = member(space_id, agent_id)
        if agent["name"] == LEAD:
            run_id = runtime._space_run.get(space_id)
            stopped = bool(run_id and runtime.cancel_run(run_id))
            name = "the whole job"
        else:
            stopped = runtime.is_running(agent_id)
            runtime.stop_for_person(agent_id)
            name = shown_name(agent["name"])
        if stopped:
            note(space_id, "stopped a helper", name)
        return {"ok": True, "stopped": stopped}

    return router
