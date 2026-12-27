"""Jobs: a goal becomes a plan that a person agrees to, helpers do its steps side by side, a checker tries to prove them wrong,
and the person accepts. The contract is ``docs/JOBS.md``.

This is what a person can do with a job, and what moves it on. The plan is in ``jobs_plan.py``, the work in ``jobs_run.py``, the check in
``jobs_check.py``, the files in ``jobs_files.py``, what is kept in ``jobs_store.py``, and what the page reads in ``jobs_board.py``.

A press moves a job only from the stage it is in, in one step of the database, so of two presses at the same moment one counts and
the other is told. What a person presses runs on the event loop of the server, one press after the other. The tools of a helper
(``run_tool``) put a plan before the person and tell how a job is going. They cannot start, accept, pick or pass, and there is no other
way in.
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import re
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from CortexOS.crew import (
    activity,
    bots,
    characters,
    companies,
    effects,
    jobs_asks,
    jobs_plan,
    life,
    questions,
    signin,
    team_room,
)
from CortexOS.crew.jobs_files import GIVEN, MOST_BYTES, Files, ending, free, readable
from CortexOS.crew.jobs_run import BROKE, YOU_STOPPED, Run, result_files
from CortexOS.crew.jobs_store import (
    CHECKING,
    DONE,
    FAILED,
    GOING,
    NEEDS_YOU,
    PLAN,
    PLANNING,
    READY,
    STOPPED,
    WAITING,
    WORKING,
    JobStore,
    new_id,
    now,
)
from CortexOS.crew.outputs_figures import OutputError, clean

if TYPE_CHECKING:
    from CortexOS.crew.netie_brain import Person
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

CHANNEL = "jobs:all"
MOST_GIVEN, MOST_SHOWN_FILES, MOST_HELPERS = 20, 40, 20
MOST_NOTES, NOTE_CHARS, TELL_CHARS = 30, 2000, 4000
#: Plans of a helper that wait in one chat before it has to wait too.
MOST_PLANS = 3
#: So often may the server stop in the middle of one step. After that it is not begun again by itself.
MOST_RESTARTS = 2
#: So often is looked whether a job has something to do that nobody does, and so long may nobody be at work in one.
WATCH_S, STILL_S = 5.0, 90.0
#: A call that was on its way when its helper was let go, such as a page that opens slowly, may still ask something so much later.
LATE_S = 180.0

CHANGED = "The plan was changed meanwhile. Look at it again."
MOVED = "The job has moved on meanwhile."
NEVER = "Nothing of it has run yet. Press Start first."
NOT_HERE = "There is no job with that address."
RESTARTED = "The server restarted."
RESTARTED_TOO_OFTEN = "This was cut off three times, so it was not begun again."
STILL = "It stood still."
STOOD_STILL = "It stood still three times, so it was stopped. Press Start to go on."
NOT_RESUMED = "The server restarted, so this stopped. Press Start to go on."
END_BROKE = "Every step is done, but the last look broke off."
LEFT = "Whoever started this is not here any more. Press Start to go on."


class JobError(ValueError):
    """One plain sentence for the person, with the code to send and the reasons when there are several."""

    def __init__(self, text: str, code: int = 422, reasons: Iterable[str] = ()) -> None:
        super().__init__(text)
        self.code, self.reasons = code, list(reasons)


class Jobs:
    """The jobs of one Crew."""

    def __init__(self, crew: CrewApp) -> None:
        from CortexOS.crew.jobs_board import Board

        self.crew, self.db = crew, JobStore(crew.settings.data_dir / "jobs.db")
        self.data, self.faces = bots.BotStore(crew.store), characters.Faces(crew.store)
        self.questions = questions.store_for(crew.settings.data_dir)
        self.runs: dict[str, Run] = {}
        self.healed: dict[str, int] = {}  # job -> how often it stood still since somebody pressed something
        self.left: dict[str, tuple[float, str]] = {}  # helper that was let go -> until when its last call may still be on its way, and since when
        self.counting = threading.Lock()  # a run that ends is counted in the job or by itself, never in both or in none
        self.loop: asyncio.AbstractEventLoop | None = None
        self.board = Board(self)

    # -- who --------------------------------------------------------------------------------------

    def one(self, job_id: str, me: Person) -> dict[str, Any]:
        """The job, for somebody who may know of it. For everybody else there is none."""
        job = self.db.job(job_id)
        if job is None or job["gone"] or job["company"] not in {"", companies.current()} or job["private_to"] not in {"", me.id}:
            raise JobError(NOT_HERE, 404)
        return job

    def checker(self, job_id: str) -> dict[str, str]:
        return {"id": f"{job_id}.checker", "name": "Checker"}

    def own_ways(self, who: Mapping[str, Any]) -> dict[str, Any]:
        """What a helper of the company brings with it when a step is given to it: what it is for, and what it may not use."""
        from CortexOS.crew.runtime import _str_list

        bot = str(who.get("bot") or "")
        if not bot or self.crew.store.get_space(bot) is None:
            return {"role": "", "deny": []}
        lead = self.crew.store.get_agent_by_name(bot, team_room.LEAD) or {}
        return {"role": str(self.data.profile(bot).get("job") or ""), "deny": _str_list(lead.get("deny_tools"))}

    def _lead(self, chat: str) -> dict[str, str]:
        """Who plans it: the helper it was asked of, else Netie."""
        space = self.crew.store.get_space(chat) if chat and not self.data.room_of(chat) else None
        return {"id": chat, "name": team_room.shown_name(space["title"]), "bot": chat} if space else {"id": "netie", "name": "Netie"}

    # -- what a plan can work with ----------------------------------------------------------------------

    def _chat_files(self, chat: str) -> dict[str, Path]:
        """The files of the chat it is asked in, the newest first."""
        from CortexOS.crew.bots_routes import _list_files
        from CortexOS.crew.workspace import workspace_for

        if not chat:
            return {}
        ws = workspace_for(self.crew.settings.data_dir, chat)
        return {row["path"]: ws.root / row["path"] for row in _list_files(ws) if row["size"] <= MOST_BYTES}

    def rules(self, job: Mapping[str, Any]) -> jobs_plan.Rules:
        offered = {s["function"]["name"] for s in self.crew.runtime._toolspecs(False)}
        people = {team_room.shown_name(b["name"]): str(b["id"]) for b in self.data.bots()[:MOST_HELPERS] if not bots.taken_name(b["name"])}
        near = [n.rsplit("/", 1)[-1] for n in self._chat_files(job["chat"])]
        return jobs_plan.Rules(job["id"], job["mode"], job["lead"], goal=job["goal"], taken=[f["name"] for f in job["given"] if f.get("own")], near=near, endings=jobs_plan.kinds(offered), people=people)

    def known(self, job: Mapping[str, Any]) -> dict[str, Any]:
        """What the plan is written from beside the goal: the day, the files that are there with their columns, and the helpers there are."""
        from CortexOS.crew import day, netie_brain

        there = Files(self.crew.settings.data_dir, job["room"]).paths(job["given"])
        for name, path in self._chat_files(job["chat"]).items():
            there.setdefault(name, path)
        helpers = [{"name": team_room.shown_name(b["name"]), "does": clean(b["job"], 200)} for b in self.data.bots()[:MOST_HELPERS] if not bots.taken_name(b["name"])]
        files = [_glance(name, path) for name, path in list(there.items())[:MOST_SHOWN_FILES]]
        return {"about": job["about"], "files": files, "today": netie_brain.today_name(day.today()), "helpers": helpers}

    def _bring(self, job: Mapping[str, Any], steps: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """What the job has: the files the person gave, and those of the chat that this plan names by their exact name."""
        files, own = Files(self.crew.settings.data_dir, job["room"]), [f for f in job["given"] if f.get("own")]
        said, names = "\n".join([job["goal"], *(s["brief"] for s in steps)]), {f["name"] for f in own}
        for path, at in self._chat_files(job["chat"]).items():
            name = path.rsplit("/", 1)[-1]
            if len(own) < MOST_GIVEN and name not in names and jobs_plan.says(said, name):
                own.append(files.give(name, at.read_bytes()))
                names.add(name)
        return own

    def _sent(self, chat: str, files: Any, me: Person) -> list[tuple[str, bytes]]:
        """The files a person sent along: of that chat, of Files, or one that was made here."""
        from CortexOS.crew import docs_routes, outputs
        from CortexOS.crew.docs_text import DocError
        from CortexOS.crew.workspace import WorkspaceError, workspace_for

        rows = files if isinstance(files, list) else []
        if len(rows) > MOST_GIVEN:
            raise JobError(f"At most {MOST_GIVEN} files can come with a job.")
        out: dict[str, bytes] = {}
        for row in rows:
            row = row if isinstance(row, Mapping) else {}
            url, name = str(row.get("url") or ""), str(row.get("name") or "")
            made, box = (re.fullmatch(rf"/crew/{part}/files/([0-9a-f]{{32}})", url) for part in ("outputs", "docs"))
            try:
                if made:
                    if not outputs.current().may_read(made[1], me.id):
                        raise JobError("There is no file with that address.", 404)
                    path, name = outputs.current().path(made[1]), outputs.current().file(made[1])["name"]
                elif box and docs_routes._KIT is not None:
                    path, name = docs_routes._KIT.files.path(box[1])
                elif chat and row.get("path"):
                    path = workspace_for(self.crew.settings.data_dir, chat).resolve(str(row["path"]))
                    name = path.name
                else:
                    raise JobError("There is no file with that address.", 404)
                if not path.is_file():
                    raise JobError(f"{clean(name, 60) or 'A file'} is not here any more.", 404)
                if path.stat().st_size > MOST_BYTES:
                    raise JobError(f"{clean(name, 60)} is too big. The limit is {MOST_BYTES // 1048576} MB.", 413)
                out[free(jobs_plan.file_name(name, "file"), out)] = path.read_bytes()
            except (WorkspaceError, OutputError, DocError) as exc:
                raise JobError("There is no file with that address.", 404) from exc
        return list(out.items())

    # -- a new one -----------------------------------------------------------------------------------------

    def make(
        self, me: Person, *, goal: Any, mode: Any = "", files: Any = None, chat: Any = "", about: Any = "", title: str = "", steps: Any = None, helper: str = "",
    ) -> dict[str, Any]:  # fmt: skip
        """A new job. With ``steps`` it has its plan already, from the ``helper`` that leads that chat. Nothing starts in either case."""
        from CortexOS.crew.netie_routes import may_know

        said, chat = jobs_plan.text(goal, jobs_plan.GOAL_CHARS + 1), str(chat or "")
        if not said:
            raise JobError("Say what needs doing.")
        if len(said) > jobs_plan.GOAL_CHARS:
            raise JobError(f"Please keep it under {jobs_plan.GOAL_CHARS:,} characters.")
        kind = str(mode or jobs_plan.TEAM)
        if kind not in {jobs_plan.TEAM, jobs_plan.RACE}:
            raise JobError("A job is done by a team, or as a race.")
        space = self.crew.store.get_space(chat) if chat else None
        if chat and not companies.is_open(self.crew.store, chat):
            raise JobError(companies.NOT_YOURS, 409)
        if chat and (space is None or space["archived"] or self.data.page_of(chat) or not may_know(self.crew.store, chat)):
            raise JobError("There is no chat with that id.", 404)
        whose, sent = self.data.room_of(chat) if chat else "", self._sent(chat, files, me)
        private_to, job_id, lead = "" if whose == "company" else whose, new_id(), self._lead(chat)
        short = jobs_plan.short(title, jobs_plan.TITLE_CHARS) or jobs_plan.short_title(said)
        draft = {"id": job_id, "mode": kind, "goal": said, "lead": lead, "chat": chat, "given": [], "room": ""}
        plan = self.rules(draft).read(steps) if steps is not None else None  # refused before anything is made
        room = self.data.make_page_room(short, f"jobs/{job_id}", private_to)
        if space and space.get("model"):
            self.crew.store.update_space(room, model=space["model"])
        self.crew.runtime.ensure_manager(room)
        shelf = Files(self.crew.settings.data_dir, room)
        given = [{**shelf.give(name, data), "own": True} for name, data in sent]
        about = jobs_plan.text(about, 1000)
        self.db.add(
            id=job_id, company=companies.current(), private_to=private_to, room=room, chat=chat, title=short, goal=said, about=about, mode=kind,
            given=given, by_id=me.id, by_name=me.name, lead=lead, stage=PLANNING,
        )  # fmt: skip
        activity.record(helper or me.name or "person", "planned a job" if helper else "asked for a job", "a private job" if private_to else short, "ok", {})
        if plan is not None:
            self.planned(job_id, short, plan, "")
        else:
            self._soon(self.kick, job_id)
        return self._job(job_id)

    def planned(self, job_id: str, title: str, steps: list[dict[str, Any]] | None, why: str) -> None:
        """A plan is there. Without steps the one before stays, because the wish could not be met."""
        job = self._job(job_id)
        if steps is None:
            self.db.move(job_id, [PLANNING], PLAN, wish="", why=why)
        else:
            given = self._bring(job, steps)
            seal = jobs_plan.seal(title, job["goal"], job["mode"], [f["name"] for f in given], steps)
            self.faces.of([w for w in (job["lead"]["id"], *(s["who"]["id"] for s in steps)) if w != "netie"])  # beside each other, so no two look the same
            self.db.plan(job_id, steps, frm=PLANNING, title=title, given=given, seal=seal, wish="", why=why)
        self.ring(job_id)

    def edit(self, job: Mapping[str, Any], me: Person, seal: Any, steps: Any) -> None:
        """The plan as the person wrote it. For the plan they saw, and never for another one."""
        if job["stage"] != PLAN or str(seal or "") != job["seal"]:
            raise JobError(CHANGED if job["stage"] in {PLAN, PLANNING} else MOVED, 409)
        made = self.rules(job).read(steps, by_person=True)
        given = self._bring(job, made)
        new = jobs_plan.seal(job["title"], job["goal"], job["mode"], [f["name"] for f in given], made)
        if not self.db.plan(job["id"], made, frm=PLAN, seen=job["seal"], given=given, seal=new, why=""):
            raise JobError(CHANGED, 409)
        self.ring(job["id"])

    def change(self, job: Mapping[str, Any], me: Person, text: Any) -> None:
        """The plan changed in the person's words, by the model that wrote it. It waits for Start again."""
        wish = jobs_plan.text(text, TELL_CHARS)
        if not wish:
            raise JobError("Say what to change.")
        if not self.db.move(job["id"], [PLAN], PLANNING, wish=wish, why=""):
            raise JobError(MOVED, 409)
        self.kick(job["id"])
        self.ring(job["id"])

    # -- start and stop ---------------------------------------------------------------------------------------

    def start(self, job: Mapping[str, Any], me: Person, seal: Any) -> None:
        """Only for the plan that was shown. Two presses for the same plan start it once, and both see it work."""
        seal = str(seal or "")
        begun = {"started_by": me.id, "ended_at": None, "why": "", "checked": None}
        if not self.db.move(job["id"], [PLAN, STOPPED], GOING, seal=seal, **begun, **({} if job["started_at"] else {"started_at": now()})):
            fresh = self._job(job["id"])
            if fresh["stage"] == GOING and fresh["seal"] == seal:
                return
            raise JobError(CHANGED if fresh["stage"] in {PLAN, PLANNING} else MOVED, 409)
        if not self.db.steps(job["id"]):  # stopped before there was a plan
            self.db.move(job["id"], [GOING], PLANNING, started_at=None)
        elif not job["started_at"]:
            lead = self.crew.runtime.ensure_manager(job["room"])
            self.crew.store.add_message(job["room"], "user", job["goal"], to_agent_id=lead["id"], meta={"by": me.id, "by_name": me.name})
        for step in self.db.steps(job["id"]):
            self.db.set_step(job["id"], step["key"], frm=[STOPPED], state=WAITING, why="", ended_at=None)
        self._same_switches(job)
        self._note(me, "started a job", job)
        self.kick(job["id"])
        self.ring(job["id"])

    def _same_switches(self, job: Mapping[str, Any]) -> None:
        """What is switched off for the helper that leads is off for everybody in its job, and what a person wants to be asked about
        first is asked about here too."""
        denied = self.own_ways(job["lead"])["deny"]
        self.crew.store.upsert_agent(job["room"], team_room.LEAD, deny_tools=denied)
        helpers = [str(s["who"].get("bot") or "") for s in self.db.steps(job["id"])]
        self.crew.runtime.ask_first.same_as(job["room"], [c for c in (job["chat"], *helpers) if c])

    def halt(self, job_id: str, why: str = "") -> bool:
        """Everything stops where it is. What was made stays, and Start goes on from there."""
        if not self.db.move(job_id, [PLANNING, PLAN, GOING], STOPPED, why=why, wish="", ended_at=now()):
            return False
        for step in self.db.steps(job_id):
            self.db.set_step(job_id, step["key"], frm=[WORKING, CHECKING], state=STOPPED, ended_at=now())
        self.hush(self._job(job_id))
        self._gone(t["agent"] for tries in self.db.tries(job_id).values() for t in tries)
        self.healed.pop(job_id, None)
        if (run := self.runs.get(job_id)) is not None:
            run.ending = True  # a Start that comes right after this gets a run of its own
            run.nudge.set()
            self.crew.runtime.cancel_run(run.number)
        self.ring(job_id)
        return True

    def stop(self, job: Mapping[str, Any], me: Person) -> None:
        if not self.halt(job["id"]):
            raise JobError(MOVED, 409)
        self._note(me, "stopped a job", job)

    def hush(self, job: Mapping[str, Any], who: Iterable[str] | None = None) -> None:
        """What somebody asked who does not work any more is taken back, wherever it stands. ``who``: these helpers, or everybody in the job."""
        jobs_asks.take_back(self.crew, job["room"], None if who is None else [str((self.crew.store.get_agent(a) or {}).get("name")) for a in who])

    def _gone(self, agents: Iterable[str]) -> None:
        self.left.update(dict.fromkeys(filter(None, agents), (time.monotonic() + LATE_S, now())))

    def _late(self) -> None:
        """What was asked after whoever asked it was let go is taken back as well."""
        rooms: dict[tuple[str, str], list[str]] = {}
        for agent, (until, since) in list(self.left.items()):
            row = self.crew.store.get_agent(agent)
            if row is None or time.monotonic() > until:
                del self.left[agent]
            if row is not None:
                rooms.setdefault((row["space_id"], since), []).append(row["name"])
        for (room, since), names in rooms.items():
            jobs_asks.take_back(self.crew, room, names, since=since)

    def back(self, agent: str) -> None:
        """This helper gets a new brief. From here on what it asks counts again."""
        if agent in self.left:
            self._late()
            self.left.pop(agent, None)

    # -- one step -----------------------------------------------------------------------------------------------

    def _step_of(self, job: Mapping[str, Any], key: str) -> dict[str, Any]:
        step = self.db.step(job["id"], key)
        if step is None:
            raise JobError("There is no step with that name.", 404)
        return step

    def _drop(self, job_id: str, step: Mapping[str, Any]) -> None:
        """Whoever works on this step puts it down."""
        run = self.runs.get(job_id)
        makers = [t["agent"] for t in self.db.tries(job_id).get(step["key"], []) if t["agent"]]
        if run is not None:
            run.drop(step["key"])
        self.hush(self._job(job_id), makers)
        self._gone(makers)

    def stop_step(self, job: Mapping[str, Any], me: Person, key: str) -> None:
        step = self._step_of(job, key)
        if job["stage"] != GOING or not self.db.set_step(job["id"], key, frm=[WAITING, WORKING, CHECKING], state=STOPPED, why=YOU_STOPPED, fresh=1, ended_at=now()):
            raise JobError(MOVED, 409)
        self._drop(job["id"], step)
        for t in self.db.tries(job["id"]).get(key, []):
            if t["state"] in {WORKING, CHECKING}:
                self.db.set_try(job["id"], key, t["n"], state=STOPPED, ended_at=now())
        self.ring(job["id"])

    def again(self, job: Mapping[str, Any], me: Person, key: str) -> None:
        """From the beginning, by a new helper. What rests on it runs after it."""
        step = self._step_of(job, key)
        if job["stage"] not in {GOING, READY, DONE, STOPPED} or step["state"] in {WORKING, CHECKING} and job["stage"] == GOING:
            raise JobError("It is being done now. Stop it first." if job["stage"] == GOING else MOVED, 409)
        self._redo(job, me, {key}, fresh=True)

    def all_again(self, job: Mapping[str, Any], me: Person) -> None:
        """Every step that did not finish, each by a new helper. One press, however many broke off for the same reason."""
        keys = {s["key"] for s in self.db.steps(job["id"]) if s["state"] == FAILED}
        if not keys or not self.board.at_rest(job):
            raise JobError(MOVED, 409)
        self._redo(job, me, keys, fresh=True)

    def passed(self, job: Mapping[str, Any], me: Person, key: str) -> None:
        """ "It is fine": the person's word against a checker that is not sure."""
        step = self._step_of(job, key)
        tries = self.db.tries(job["id"]).get(key, [])
        last = next((t for t in reversed(tries) if t["agent"] == step["agent"]), None)
        if job["stage"] not in {GOING, STOPPED} or step["state"] != NEEDS_YOU or last is None or (last["checked"] or {}).get("state") != "unsure":
            raise JobError("There is nothing open here." if step["state"] != NEEDS_YOU else "Pick one of them first.", 409)
        self.db.set_step(job["id"], key, state=DONE, picked=last["n"], files=last["files"], why="You passed it.", ended_at=now())
        self._settled(job["id"], key)
        self.db.mark_notes([n["id"] for n in self.db.open_notes(job["id"], key)], "done")
        self._note(me, "passed a step of a job", job)
        self.kick(job["id"])
        self.ring(job["id"])

    def _settled(self, job_id: str, key: str) -> None:
        """The person's word stands above what the checker found so far: whoever makes the step again later is not told of it."""
        for t in self.db.tries(job_id).get(key, []):
            if t["checked"] and t["checked"]["state"] != "passed":
                self.db.set_try(job_id, key, t["n"], checked={**t["checked"], "settled": True})

    def pick(self, job: Mapping[str, Any], me: Person, key: str, n: Any) -> None:
        """Another one of a race, or an earlier version. What rests on it runs again with it."""
        step = self._step_of(job, key)
        found = next((t for t in self.db.tries(job["id"]).get(key, []) if t["n"] == n and t["files"]), None)
        if isinstance(n, bool) or found is None:
            raise JobError("There is no such version.")
        if job["stage"] not in {GOING, READY, DONE, STOPPED} or step["state"] in {WAITING, WORKING, CHECKING} and job["stage"] == GOING:
            raise JobError("It is being done now. Stop it first." if job["stage"] == GOING else MOVED, 409)
        if step["state"] == DONE and step["picked"] == n:
            return
        self.db.set_step(job["id"], key, state=DONE, picked=n, who=found["who"], agent=found["agent"], files=found["files"], fresh=0, why="You picked this one.", ended_at=now())
        self._settled(job["id"], key)
        self._note(me, "picked a result", job)
        self._redo(job, me, set(), rests_on=key)

    async def tell(self, job: Mapping[str, Any], me: Person, key: str, text: Any) -> None:
        """Say something to the helper of a step. One at work hears it at once. After that it is a comment, and the step runs again with it."""
        step, said = self._step_of(job, key), jobs_plan.text(text, TELL_CHARS + 1)
        if not said:
            raise JobError("Write something first.")
        if len(said) > TELL_CHARS:
            raise JobError(f"Please keep it under {TELL_CHARS:,} characters.")
        if job["stage"] in {PLANNING, PLAN}:
            raise JobError("Nothing has started yet. Change the plan instead.", 409)
        makers = [t["agent"] for t in self.db.tries(job["id"]).get(key, []) if t["state"] == WORKING and t["agent"]]
        if job["stage"] == GOING and step["state"] == WORKING and makers and job["id"] in self.runs:
            for agent in makers:
                if (helper := self.crew.store.get_agent(agent)) is not None:
                    await self.crew.runtime.on_user_message(job["room"], said, to_agent=helper)
            self.ring(job["id"])
        elif job["stage"] == GOING and step["state"] in {WAITING, WORKING, CHECKING, NEEDS_YOU}:
            self.db.add_notes(job["id"], [{"step": key, "file": "", "where": "", "text": said}], me.id, me.name)
            if step["state"] == NEEDS_YOU:  # it waited for this, also while others are at work
                self._note(me, "sent a step of a job back", job)
                self._redo(job, me, {key})
            self.ring(job["id"])
        else:
            self.notes(job, me, [{"step": key, "text": said}])

    # -- the result ------------------------------------------------------------------------------------------------

    def notes(self, job: Mapping[str, Any], me: Person, given: Any) -> None:
        """Comments, sent together. Only the steps they are about and what rests on those run again."""
        rows = given if isinstance(given, list) else []
        keys = [s["key"] for s in self.db.steps(job["id"])]
        said = []
        for row in rows:
            row = row if isinstance(row, Mapping) else {}
            text, key = jobs_plan.text(row.get("text"), NOTE_CHARS), str(row.get("step") or "")
            if not text:
                raise JobError("A comment needs words.")
            if key and key not in keys:
                raise JobError("There is no step with that name.", 404)
            said.append({"step": key or (keys[0] if len(keys) == 1 else ""), "file": clean(row.get("file"), 200), "where": clean(row.get("where"), 300), "text": text})
        if not said or len(said) > MOST_NOTES:
            raise JobError("There is no comment to send." if not said else f"Send at most {MOST_NOTES} comments together.")
        self._begun(job)
        if not self.board.at_rest(job):
            raise JobError("It is still being worked on. Tell the helper instead." if job["stage"] == GOING else MOVED, 409)
        self.db.add_notes(job["id"], said, me.id, me.name)
        self._note(me, f"sent {len(said)} comment{'' if len(said) == 1 else 's'} on a job", job)
        self._redo(job, me, {n["step"] for n in said if n["step"]})

    @staticmethod
    def _begun(job: Mapping[str, Any]) -> None:
        """A plan that was stopped before Start waits for Start, as any plan does: nothing else sets its helpers to work."""
        if job["stage"] == STOPPED and not job["started_at"]:
            raise JobError(NEVER, 409)

    def _redo(self, job: Mapping[str, Any], me: Person, keys: set[str], *, fresh: bool = False, rests_on: str = "") -> None:
        """These steps run again, and after them everything that rests on them. The rest stays as it is."""
        self._begun(job)
        steps, job_id = self.db.steps(job["id"]), job["id"]
        first = keys | ({rests_on} if rests_on else set())
        after = resting(steps, first) - first
        if not self.db.move(job_id, [GOING, READY, DONE, STOPPED], GOING, why="", checked=None, ended_at=None, started_by=me.id):
            raise JobError(MOVED, 409)
        if (run := self.runs.get(job_id)) is not None:
            run.drop("")  # whoever puts the end together at this moment does it for steps that are not done any more
        for step in steps:
            key = step["key"]
            if key not in keys | after:
                continue
            if step["state"] in {WORKING, CHECKING} or fresh and key in keys:  # whoever had it is done with it, and with what still runs for it
                self._drop(job_id, step)
            self.db.set_step(job_id, key, state=WAITING, picked=None, files=[], why="", started_at=None, ended_at=None, restarts=0, **({"fresh": 1, "agent": ""} if fresh and key in keys else {}), **({"changed": 1} if key in after and step["agent"] else {}))
        self._same_switches(job)
        self.kick(job_id)
        self.ring(job_id)

    def accept(self, job: Mapping[str, Any], me: Person) -> None:
        """Done, by the person's word. The files go into the chat it was asked in, under names that are free there."""
        if not (self.db.move(job["id"], [READY], DONE, why="", ended_at=now()) or self.db.move(job["id"], [GOING], DONE, at="unsure", why="", ended_at=now())):
            raise JobError("It is not finished yet." if job["stage"] == GOING else MOVED, 409)
        self._note(me, "accepted a job", job)
        self._deliver(self._job(job["id"]))
        self.ring(job["id"])

    def _deliver(self, job: Mapping[str, Any]) -> None:
        from CortexOS.crew.bots_routes import _free_name, _save
        from CortexOS.crew.workspace import workspace_for

        files = Files(self.crew.settings.data_dir, job["room"])
        if job["chat"] and self.crew.store.get_space(job["chat"]):
            ws = workspace_for(self.crew.settings.data_dir, job["chat"])
            for name, path in files.paths(f for f in result_files(self.db.steps(job["id"]), job["words"], job["given"]) if f.get("path")).items():
                data, there = path.read_bytes(), ws.root / name
                if not (there.is_file() and there.read_bytes() == data):
                    _save(ws, _free_name(there), data)
        files.clear()

    # -- keeping it going --------------------------------------------------------------------------------------------

    def _job(self, job_id: str) -> dict[str, Any]:
        job = self.db.job(job_id)
        if job is None:
            raise JobError(NOT_HERE, 404)
        return job

    def _soon(self, do: Callable[..., Any], *args: Any) -> None:
        """On the server's loop, from whichever thread this is."""
        try:
            here: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            here = None
        if self.loop is None or here is self.loop or self.loop.is_closed():
            do(*args)
        else:
            self.loop.call_soon_threadsafe(do, *args, context=contextvars.copy_context())

    def here(self) -> None:
        self.loop = asyncio.get_running_loop()

    def kick(self, job_id: str, again: str = "") -> None:
        """Somebody leads this job from now on. If somebody does already, they look again. Nobody waits for one that is only putting things away."""
        run, runtime = self.runs.get(job_id), self.crew.runtime
        if run is not None and not run.ending and runtime.leads(run.number):
            run.nudge.set()
            return
        if run is not None:
            self._count(run)
        job = self._job(job_id)
        runtime.let_go(job["room"])  # it belongs to this job alone, whatever has become of whoever had it
        run = self.runs[job_id] = Run(self, job)
        try:
            run.number = runtime.start_led(job["room"], run, run_id=again)
        except Exception:
            log.exception("jobs: a job could not be led")  # it is tried again: ``_watch``
            self.runs.pop(job_id, None)
            return
        runtime._note_writer(run.number)
        self.db.set(job_id, run=run.number)

    def _count(self, run: Run, *, goes_on: bool = False) -> None:
        """This run leads the job no more, and what it used counts once. ``goes_on``: after a restart, and its tokens with it."""
        with self.counting:
            if self.runs.get(run.id) is run:
                del self.runs[run.id]
            if not run.counted:
                run.counted = True
                self.db.add_up(run.id, tokens=0 if goes_on else run.tokens(), busy=run.busy)

    def cost(self, job: Mapping[str, Any], *, now_: bool = False) -> dict[str, int]:
        """What it took so far. ``now_``: to the last token, read again together with the run that is at work."""
        with self.counting:
            run, row = self.runs.get(job["id"]), (self.db.job(job["id"]) if now_ else None) or job
            return {"tokens": row["tokens"] + (run.tokens() if run else 0), "seconds": int(row["busy"] + (run.busy if run else 0))}

    def _waits(self, job: Mapping[str, Any]) -> bool:
        """Whether there is something to do that nobody does."""
        if job["stage"] != GOING or job["part"] == "unsure":
            return bool(job["stage"] == PLANNING)
        steps = self.db.steps(job["id"])
        state = {s["key"]: s["state"] for s in steps}
        return all(v == DONE for v in state.values()) or any(s["state"] in {WORKING, CHECKING} or s["state"] == WAITING and all(state[n] == DONE for n in s["needs"]) for s in steps)

    def over(self, run: Run, status: str) -> None:
        """The run has ended and the room is free. What somebody asked for in the last moment is not lost."""
        led = self.runs.get(run.id) is run
        self._count(run, goes_on=status == "running")
        if not led or self.crew.runtime._closing:  # somebody else leads it by now, or it goes on after the restart
            return
        self.db.set(run.id, run="")
        if (job := self.db.job(run.id)) is None:
            return  # deleted meanwhile, with the person it belonged to
        if status == "failed":
            self.broke(run.id, None)
        elif status == "cancelled" and job["stage"] in {PLANNING, GOING}:  # by a way that is not ours
            self.halt(run.id)
        elif self._waits(job):
            self.kick(run.id)
        else:
            self.healed.pop(run.id, None)
        self.ring(run.id)

    def broke(self, job_id: str, key: str | None) -> None:
        """Something of ours broke, in a step, at the end (""), or in the whole (None). It is said, and nothing hangs."""
        job, steps = self._job(job_id), self.db.steps(job_id)
        if job["stage"] == PLANNING:
            alone = jobs_plan.Rules(job_id, job["mode"], job["lead"], taken=[f["name"] for f in job["given"]]).one_step(job["goal"])
            self.planned(job_id, job["title"], None if steps else alone, jobs_plan.NOT_CHANGED if steps else jobs_plan.NOT_SPLIT)
            return
        if job["stage"] != GOING:
            return
        for step in steps if key is None else [s for s in steps if s["key"] == key]:
            if self.db.set_step(job_id, step["key"], frm=[WORKING, CHECKING], state=FAILED, why=BROKE, fresh=1, ended_at=now()):
                for t in self.db.tries(job_id).get(step["key"], []):
                    if t["state"] in {WORKING, CHECKING}:
                        self.db.set_try(job_id, step["key"], t["n"], state=FAILED, ended_at=now())
        if all(s["state"] == DONE for s in steps):  # the steps are done, and only the end is not
            self.db.set(job_id, part="unsure", why=END_BROKE, ended_at=now())
        self.ring(job_id)

    def after_restart(self) -> None:
        """Called once, when the server is up again: every job that was under way goes on."""
        self.here()
        self.crew.runtime.aside.add(asyncio.create_task(self._watch()))
        if not self.db.usable():
            log.error("jobs: %s cannot be opened, so there are no jobs until it can be", self.db.path)
            return
        for job in self.db.at(PLANNING, GOING):
            try:
                if self._waits(job):
                    run = self.crew.store.get_run(job["run"]) if job["run"] else None
                    self._resume(job, RESTARTED, job["run"] if run and run["status"] == "running" else "")
            except Exception:
                log.exception("jobs: a job could not go on after the restart")
        self._settle()

    def _settle(self) -> None:
        """A run that was cut off, and that nobody goes on with because its job had nothing more to do: what it used counts all the same."""
        store = self.crew.store
        for run in store.runs_with_status("running"):
            stats = run.get("stats") or {}
            if not stats.get("led") or self.crew.runtime.leads(run["id"]):
                continue
            store.update_run(run["id"], status="cancelled", stats=stats)
            if (job := self.db.in_room(run["space_id"])) is not None:
                self.db.add_up(job["id"], tokens=bots.tokens_used(stats), busy=0)
                if job["run"] == run["id"]:
                    self.db.set(job["id"], run="", changed_at=job["changed_at"])  # nothing of the job itself has changed

    async def _watch(self) -> None:
        """Nothing hangs: a job with something to do that nobody does, for whatever reason, is begun again."""
        alone, said = set[str](), ""
        while True:
            await asyncio.sleep(WATCH_S)
            try:
                alone, said = self._look_round(alone), ""
            except Exception as exc:
                if said != str(exc):  # once, and not every five seconds
                    log.exception("jobs: nobody could look after the jobs")
                said = str(exc)

    def _look_round(self, before: set[str]) -> set[str]:
        """The jobs that nobody leads. One that was found so ``before`` too is begun again. The first time somebody may be on the way."""
        alone = set()
        self._late()
        for job in self.db.at(PLANNING, GOING):
            try:
                if self._waits(job) and self._alone(job["id"]):
                    alone.add(job["id"])
                    if job["id"] in before:
                        self._heal(job["id"])
            except Exception:
                log.exception("jobs: nobody could look after a job")
        return alone

    def _alone(self, job_id: str) -> bool:
        run = self.runs.get(job_id)
        return run is None or run.ending or not self.crew.runtime.leads(run.number) or run.still() > STILL_S

    def _heal(self, job_id: str) -> None:
        """Somebody else leads it from here. After the third time a person looks."""
        n, run = self.healed.get(job_id, 0), self.runs.get(job_id)
        log.error("jobs: %s stood still. %s", job_id, "It is stopped" if n >= MOST_RESTARTS else "It is begun again")
        if run is not None:
            run.ending = True
            self.crew.runtime.cancel_run(run.number)
        if n >= MOST_RESTARTS:
            self.halt(job_id, STOOD_STILL)
            return
        self.healed[job_id] = n + 1
        self._resume(self._job(job_id), STILL)

    def _resume(self, job: Mapping[str, Any], what: str, again: str = "") -> None:
        """Whoever led it is gone. What was being done is begun again, and ``again`` is the run to go on with."""
        from CortexOS.crew.runtime import _resume_enabled

        store, job_id = self.crew.store, job["id"]
        jobs_asks.take_back(self.crew, job["room"], standing=True)  # nobody listens to that any more. Whoever asked asks again
        unsure = [effects.told(m["name"], _args(m["args"])) for m in store.tell_tool_marks(job["run"])] if job["run"] else []
        for agent in store.list_agents(job["room"]):
            if life.canonical_status(agent.get("status")) in life.WORKING:
                store.set_agent_status(agent["id"], life.park_status(agent))
        cut = []
        open_ = {team_room.shown_name(q["who"]) for q in self.questions.of(job["room"]) if q["state"] == "open"}
        for step in self.db.steps(job_id):
            if step["state"] not in {WORKING, CHECKING} or team_room.shown_name((store.get_agent(step["agent"]) or {}).get("name")) in open_:
                continue
            if step["restarts"] >= MOST_RESTARTS:
                self.db.set_step(job_id, step["key"], state=FAILED, why=RESTARTED_TOO_OFTEN, fresh=1, restarts=0, ended_at=now())
            else:
                self.db.set_step(job_id, step["key"], restarts=step["restarts"] + 1)
                cut.append(step["title"])
        person = self._person(job["started_by"] or job["by_id"])
        off = what == RESTARTED and not _resume_enabled()
        if off or (signin.enabled() and person is None):
            self.halt(job_id, NOT_RESUMED if off else LEFT)
            return
        said = f"{what} Begun again: {', '.join(cut)}." if cut else ""
        if why := " ".join(filter(None, [said, *unsure])):
            self.db.set(job_id, why=jobs_plan.short(why, 600))
        contextvars.copy_context().run(self._as, person, job_id, again)

    def _person(self, person_id: str) -> signin.Person | None:
        """The person behind a job, with the rights they have now."""
        if not signin.enabled():
            return None
        row = next((p for p in signin.SigninStore(self.crew.settings.data_dir).people() if p["id"] == person_id), None)
        return signin.Person(row["id"], row["name"], row["email"], row["role"], money=row["money"], activity=row["activity"]) if row else None

    def _as(self, person: signin.Person | None, job_id: str, again: str) -> None:
        signin._person.set(person)
        self.kick(job_id, again)

    # -- when its chat or its person goes -------------------------------------------------------------------------------------

    def chat_gone(self, chat: str) -> None:
        """A chat was deleted. What came out of a private thread goes with it. A job of the company stays: others work from it."""
        if not self.db.usable():
            log.error("jobs: a chat was deleted while the jobs could not be opened")
            return
        for job in self.db.jobs(companies.current(), self.data.room_of(chat), chat=chat):
            if job["private_to"]:
                self.halt(job["id"])
                self.db.set(job["id"], gone=1)
                self.crew.store.archive_space(job["room"])

    def person_gone(self, person_id: str) -> None:
        """Somebody leaves and all that is theirs alone is deleted. Nobody goes on working on it meanwhile."""
        if person_id:
            self._soon(lambda: [self.halt(job["id"]) for job in self.db.at(PLANNING, GOING) if job["private_to"] == person_id])

    # -- telling the page and the log ------------------------------------------------------------------------------------

    def ring(self, job_id: str) -> None:
        """Something changed. The bell says which job and in what state it is, and never what is in it."""
        job = self.db.job(job_id)
        if job is not None:
            told = {"id": job["id"], "state": self.board.state(job), "to": job["private_to"], "company": job["company"]}
            self._soon(self.crew.bus.emit, CHANNEL, "job", told)

    @staticmethod
    def _note(me: Person, what: str, job: Mapping[str, Any]) -> None:
        """Everybody reads that list, so of a private job not even the title."""
        activity.record(me.name or "person", what, "a private job" if job["private_to"] else job["title"], "ok", {})


# -- small parts -------------------------------------------------------------------------------------------


def _args(raw: str) -> dict[str, object]:
    from CortexOS.crew.runtime import _parse_mark

    return _parse_mark(raw)


def resting(steps: list[dict[str, Any]], keys: Iterable[str]) -> set[str]:
    """These steps, every one that uses one of them, and what uses that."""
    found = set(keys)
    while more := {s["key"] for s in steps if set(s["needs"]) & found} - found:
        found |= more
    return found


def _glance(name: str, path: Path) -> dict[str, Any]:
    """One file for whoever writes the plan: its name, and what is in it at a glance."""
    from CortexOS.crew import table_calc

    out: dict[str, Any] = {"name": name}
    try:
        if ending(name) in {"csv", "tsv"}:
            columns, rows = table_calc.read_csv(table_calc.decode(path.read_bytes()), "." + ending(name))
            return out | {"columns": [clean(c, 40) for c in columns[:20]], "rows": len(rows)}
        copies = readable(path, name)
        text = next(iter(copies.values()), b"") if copies else path.read_bytes()[:4000]
        said = text.decode("utf-8", "ignore")
        return out | {"begins": clean(said, 200)} if "\0" not in said else out
    except (OSError, ValueError, table_calc.TableCalcError):
        return out


# -- the tools of a lead --------------------------------------------------------------------------------------


def _tool(name: str, description: str, required: list[str], **props: Any) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {"type": "object", "properties": props, "required": required}}}


PLAN_JOB, JOB_STATE = "plan_job", "job_state"
TOOL_NAMES = frozenset({PLAN_JOB, JOB_STATE})
_STEP = {
    "type": "object",
    "properties": {
        "key": {"type": "string", "description": "One short word, different for each step."},
        "title": {"type": "string", "description": "What the step does, in 8 words at most."},
        "brief": {"type": "string", "description": "All that this helper needs, because it sees nothing else: what to find or make, the exact names of the files to read, and when it is done."},
        "who": {"type": "string", "description": "A name of one or two words that says what the helper does."},
        "needs": {"type": "array", "items": {"type": "string"}, "description": "The keys of the steps whose result it uses. Empty when it can begin at once."},
        "out": {"type": "string", "description": "The one file it saves, such as to-order.csv or summary.md."},
    },
    "required": ["key", "title", "brief", "who", "needs", "out"],
}
TOOLS = [
    _tool(
        PLAN_JOB,
        "Put a plan for work by two or more helpers in front of the person. Nothing starts: they read it, change it, and press Start. Every step is checked by somebody who did not do it, so do not plan a step that checks. It comes back at once with the number of the job. Then finish with one short line.",
        ["title", "goal", "steps"],
        title={"type": "string", "description": "What the whole job gives, in 8 words at most."},
        goal={"type": "string", "description": "What the person asked for, in their own words."},
        steps={"type": "array", "minItems": 1, "maxItems": jobs_plan.MOST_STEPS, "items": _STEP},
    ),
    _tool(JOB_STATE, "How a job is going: its state, each step, and the result with its files when there is one. Without a number: the last jobs of this chat.", [], id={"type": "string", "description": "The number of the job."}),
]
effects.stays(JOB_STATE)  # it only reads: crew/effects.py

_current: Jobs | None = None
_lock = threading.Lock()


def configure(crew: CrewApp) -> Jobs:
    """The jobs of this server. One server, one set."""
    global _current
    with _lock:
        _current = Jobs(crew)
        crew.runtime.after_restart.append(_current.after_restart)
        return _current


def current() -> Jobs | None:
    return _current


def specs() -> list[dict[str, Any]]:
    return TOOLS if _current is not None and bots.customer_mode() and _current.db.usable() else []


def run_tool(name: str, args: Mapping[str, Any], who: str) -> str:
    """The helper's side, from the thread its tools run in. It puts a plan there or reads a state, and does nothing else."""
    from CortexOS.crew import trail
    from CortexOS.crew.netie_brain import ALONE, Person

    if _current is None or name not in TOOL_NAMES or not bots.customer_mode():
        return "DENIED: there is no tool with that name"
    chat = trail._room.get()
    jobs, space = _current, _current.crew.store.get_space(chat) if chat else None
    if space is None or jobs.data.page_of(chat):
        return "DENIED: a job is planned from a chat"
    here, whose = signin.current(), jobs.data.room_of(chat)
    me = Person(here.id, here.name, here.role) if here else Person(whose if whose not in {"", "company"} else ALONE, ALONE)
    try:
        if name == JOB_STATE:
            return jobs.board.told(str(args.get("id") or "").strip(), chat, "" if whose == "company" else whose)
        plans = [j for j in jobs.db.jobs(companies.current(), "" if whose in {"", "company"} else whose, chat=chat) if j["stage"] == PLAN]
        if len(plans) >= MOST_PLANS:
            return f"DENIED: {MOST_PLANS} plans of this chat wait for the person already. They decide first."
        job = jobs.make(me, goal=args.get("goal"), chat=chat, title=str(args.get("title") or ""), steps=args.get("steps") or [], helper=who or "A helper")
    except jobs_plan.PlanError as exc:
        return "DENIED: no plan was made. " + " ".join(exc.reasons)
    except (JobError, sqlite3.Error, OSError) as exc:
        return f"DENIED: {exc}" if isinstance(exc, JobError) else "DENIED: the plan could not be kept. Say so."
    steps = jobs.db.steps(job["id"])
    return f'PLAN {job["id"]}: "{job["title"]}", {len(steps)} step{"" if len(steps) == 1 else "s"}, is in front of the person. Nothing has started: they press Start, and nobody can do that for them. Finish now with one short line.'


__all__ = ["CHANNEL", "GIVEN", "TOOLS", "TOOL_NAMES", "JobError", "Jobs", "configure", "current", "run_tool", "specs"]
