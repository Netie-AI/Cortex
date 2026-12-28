"""A job at work: code leads where a model would, and every step is a helper of the runtime that is there.

``Run`` is a ``runtime.Led``. ``start_led`` opens it like any job of a lead, and ``drive`` writes the plan or goes through the
steps: what can begin begins, never more than ``bots.MAX_AT_ONCE`` at the same time. A step goes out through ``_spawn`` with its
brief and a desk of its own (``jobs_files.py``) and comes back as a report through ``_collect``. Of that report only the words a
person reads are kept. The file on the desk is what counts, and whether it holds is asked in ``jobs_check.py``.

Everything is written to ``jobs.db`` at the moment it happens, so a restart goes on from what stands there. Nothing in here starts,
accepts, picks or passes for a person: those are routes, and what a helper or a file says is never read as one of them.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from CortexOS.crew import (
    a2a,
    bots,
    companies,
    computers,
    computers_tools,
    helper_chat,
    jobs_asks,
    jobs_check,
    jobs_plan,
    jobs_tools,
    outputs,
    prompts,
    questions,
    table_calc,
    team_room,
    web_find,
)
from CortexOS.crew.config import active_provider
from CortexOS.crew.jobs_files import Files, ending, free
from CortexOS.crew.jobs_store import (
    CHECKING,
    DONE,
    FAILED,
    GOING,
    NEEDS_YOU,
    PLANNING,
    READY,
    STOPPED,
    WAITING,
    WORKING,
    now,
)
from CortexOS.crew.llm import LLMError
from CortexOS.crew.outputs_figures import OutputError, clean
from CortexOS.crew.workspace import SpaceWorkspace

if TYPE_CHECKING:
    from CortexOS.crew.jobs import Jobs
    from CortexOS.crew.runtime import RunContext

log = logging.getLogger(__name__)
T = TypeVar("T")

#: Sent back so often by the checker. After that a person looks.
MOST_BACK = 2
#: A checker or a judge that says nothing for so long is sent home.
CHECK_S = 900.0
#: An approval inside a job waits for somebody who may be asleep. On a screen that changes meanwhile it does not.
PATIENCE_S = 12 * 3600.0
#: What happens inside a step rings at most so often.
BELL_S = 0.7
#: A helper that is at work and gives no sign for so long is not at work.
SILENT_S = 45 * 60.0
#: What a helper has open when it begins: small files as they are, so many letters in all. A turn for each file was most of a checker's time.
OPEN_ALL, OPEN_ONE, OPEN_LINES = 30_000, 7_500, 2000
WORDS_CHARS = 2000
#: The three of a race. Their names say how each works, and the judge is not told them.
WAYS = {
    "Quick": "Find the shortest way to a result that can be used today. Leave out what was not asked for.",
    "Careful": "Look at all there is before you write. Look up every figure and every name twice.",
    "Clear": "Think of the person who has one minute to read it. The most important thing first, in plain words.",
}
#: A job hands over by files. Its helpers do not write to each other, what they would note is gone with the room, and a step ends with its reply.
NOT_IN_A_JOB = frozenset({"send_to_agent", "ask_agent", "broadcast", "wait_for_replies", "remember", "recall", "forget", "finish"})

NOT_CHECKED = "The checker did not finish, so nobody has checked this."
NO_PICK = "The judge did not pick one. Compare them and pick yourself."
NONE_DONE = "None of the three finished."
ONLY_ONE = "The only one that finished."
BROKE = "Something broke here. Press Again to try once more."
YOU_STOPPED = "You stopped it."
NO_RESULT = "It ended without a result."
TOO_LONG = "This was too much work for one helper. Make it smaller, or split it."
NO_AI = "No AI is connected."
AT_LIMIT = "It reached its limit of tokens, and you stopped it there. What was made is kept."

#: The task of the step that is being worked on, also in what it begins itself, such as the three of a race.
_task: ContextVar[asyncio.Task[Any] | None] = ContextVar("task_of_a_step", default=None)


@dataclass(frozen=True)
class Report:
    """What a helper came back with. ``ended``: empty, or how it broke off: failed, stopped."""

    text: str
    ended: str = ""


class Run:
    """One job while it works. ``runtime.Led`` says what the runtime asks of it."""

    def __init__(self, jobs: Jobs, job: Mapping[str, Any]) -> None:
        self.jobs, self.db, self.rt = jobs, jobs.db, jobs.crew.runtime
        self.id, self.room = str(job["id"]), str(job["room"])
        self.files = Files(jobs.crew.settings.data_dir, self.room)
        self.calls = jobs.crew.settings.max_llm_calls_per_run * (jobs_plan.MOST_STEPS + 2)
        self.number = ""  # of the run in the runtime
        self.ctx: RunContext | None = None
        self.lead: dict[str, Any] = {}
        #: One task for each step at work, and one with an empty key for the end.
        self.work: dict[str, asyncio.Task[None]] = {}
        self.aside: list[asyncio.Task[None]] = []  # the mail, and the bell
        #: Tasks of steps that were dropped and have not ended yet, each with its step.
        self.leaving: dict[asyncio.Task[None], str] = {}
        #: It has nothing more to do. From here on nobody waits for it: the next press gets a run of its own.
        self.ending = self.counted = False
        self.at_work = self.sign = time.monotonic()
        self.nudge = asyncio.Event()
        self.hands: dict[str, set[str]] = {}  # step -> the helpers at work for it
        self.mail: dict[str, asyncio.Future[Report]] = {}  # helper -> who waits for its report
        self.early: dict[str, Report] = {}
        self.waited_for = asyncio.Event()
        self.sees: dict[str, dict[str, bool]] = {}  # checker or judge -> what it has to open, and whether it did
        self.heard: dict[str, dict[str, Any]] = {}  # checker or judge -> what it said in the fields of its tool
        self.told: set[str] = set()  # whoever was told, since its last brief, what it still owes
        self.could: dict[str, set[str]] = {}  # helper -> every tool it may use
        self.has: dict[str, set[str]] = {}  # helper -> what it has beside its desk: what it began with, and what it took out since
        self.opening: dict[str, list[dict[str, Any]]] = {}  # helper -> what is open in front of it when its brief comes
        self.latest: dict[str, tuple[str, dict[str, Any]]] = {}  # helper -> its last tool, for the line on the page
        self.thinking, self.reading, self.busy = 0, 0, 0.0

    # -- what the runtime asks -----------------------------------------------------------------

    async def drive(self, ctx: RunContext, lead: dict[str, Any]) -> None:
        from CortexOS.crew.runtime import end_tasks

        self.ctx, self.lead = ctx, lead
        _task.set(None)
        if self.ending:  # stopped before it began
            return
        self.rt.switch.mailbox(lead["id"]).drain()  # what came for whoever led before is no answer to anything asked from here
        self.aside = [asyncio.create_task(self._along(self._post)), asyncio.create_task(self._along(self._tick))]
        try:
            if self._stage() == PLANNING:
                await self._plan()
            await self._steps()
        finally:
            self.ending = True
            if await end_tasks([*self.aside, *self.work.values(), *self.leaving]):
                raise asyncio.CancelledError

    async def _along(self, do: Callable[[], Awaitable[None]]) -> None:
        """What goes along with a run ends with it and never before: without the mail no report would arrive."""
        while not self.ending:
            try:
                await do()
            except Exception:
                log.exception("jobs: something beside a job broke off and is begun again")
                await asyncio.sleep(0.5)

    def over(self, status: str) -> None:
        self.jobs.over(self, status)

    def tokens(self) -> int:
        return bots.tokens_used(self.ctx.stats) if self.ctx is not None else 0

    def drop(self, key: str) -> None:
        """Whoever works on this step stops now. What becomes of the step is said by whoever asked for it."""
        if (task := self.work.pop(key, None)) is not None:
            task.cancel()
            self.leaving[task] = key
        for helper in self.hands.pop(key, set()):
            self.rt.stop_for_person(helper)
        self.nudge.set()

    def fit(self, specs: list[dict[str, Any]], row: dict[str, Any]) -> list[dict[str, Any]]:
        """What this helper is offered: its desk, what it has beside it, and a way to the rest (``jobs_tools.py``). A checker and a judge
        only read; the lead of a job has no hands at all."""
        me, part = str(row["id"]), str(row.get("capability") or "")
        if row.get("name") == team_room.LEAD:
            return []
        reads, off = part in {jobs_check.CHECK, jobs_check.JUDGE}, self.rt.off_for(self.room)
        all_ = [s for s in specs if (_name(s) in jobs_check.READS if reads else _name(s) not in NOT_IN_A_JOB) and _name(s) not in off] + ([] if reads else [questions.SPEC])
        could = self.could[me] = {_name(s) for s in all_}
        has = jobs_tools.DESK | self.has.get(me, set())
        own = [jobs_check.VERDICT_SPEC if part == jobs_check.CHECK else jobs_check.PICK_SPEC] if reads else []
        more = jobs_tools.spec(could - has)
        return [*(s for s in all_ if _name(s) in has), *([more] if more else []), *own]

    def reach(self, row: dict[str, Any], name: str) -> bool:
        """A helper names a tool that it was not offered. When it may use it, it has it from now on, with the others of its kind."""
        me = str(row["id"])
        if name not in self.could.get(me, set()):
            return False
        self.has.setdefault(me, set()).update(jobs_tools.near([name], self.could[me]))
        return True

    def _used(self, helpers: Iterable[str]) -> set[str]:
        """The tools that these helpers used so far."""
        who = set(helpers)
        return {str((m.get("meta") or {}).get("tool") or "") for m in self.rt.store.list_messages(self.room, limit=100_000) if m["role"] == "tool" and m.get("agent_id") in who} - {""}

    def desk(self, agent_id: str) -> Path | None:
        """Everybody but the lead has a folder of its own. So nobody in the room can reach what is kept on the shelf."""
        return None if agent_id == self.lead.get("id") else self.files.desk(agent_id)

    def laid(self, agent_id: str) -> set[str]:
        """What was put on this desk for the helper to work from, in small letters. The rest there is its own."""
        return {name.casefold() for name in self.files.laid(agent_id)}

    def patience(self, tool: str) -> float | None:
        if tool == jobs_asks.COMPUTER_OUT:
            return computers.ASK_S  # the page may change, and somebody else may need the computer
        return None if tool.rsplit(".", 1)[-1] in jobs_asks.ON_SCREEN else PATIENCE_S

    async def around(self, row: dict[str, Any], name: str, args: dict[str, Any], do: jobs_asks.Do) -> str:
        """A tool of the company app. What it has to ask a person on its way is asked on the job."""
        ask = jobs_asks.online if name in web_find.TOOL_NAMES else jobs_asks.on_computer if name in computers_tools.TOOL_NAMES else None
        return await (ask(self, row, name, args, do) if ask is not None else do(args))

    def hear(self, row: dict[str, Any], name: str, args: dict[str, Any]) -> tuple[str, bool] | None:
        """The checker and the judge speak through a tool with fields, and only here. Nothing they write is read for a verdict."""
        me = str(row["id"])
        if name == jobs_tools.MORE:
            come, told = jobs_tools.take(args, self.could.get(me, set()) - jobs_tools.DESK - self.has.get(me, set()))
            self.has.setdefault(me, set()).update(come)
            return told, False
        self.latest[me] = (name, args)
        see = self.sees.get(me)
        if see is None:
            return None
        if name in jobs_check.OPENS:
            for one in self._opens(me, name, args):
                if one in see:
                    see[one] = True
            return None
        shut = self._shut(row)
        if name == jobs_check.VERDICT and row.get("capability") == jobs_check.CHECK:
            got, told = jobs_check.verdict(args, opened=not shut)
        elif name == jobs_check.PICK and row.get("capability") == jobs_check.JUDGE:
            numbers = {int(one.split("/", 1)[0]) for one in see}
            got, told = jobs_check.pick(args, numbers=numbers, opened=len(numbers) - len(shut))
        else:
            return None
        if got is not None:
            self.heard[me] = got
        return told, got is not None

    def _open(self, helper: str, names: Iterable[str]) -> None:
        """These files of its desk are open when this helper begins, in this order, as far as they are text and small. Each is whole or not
        open at all."""
        desk, left, out = self.files.desk(helper), OPEN_ALL, []
        for name in dict.fromkeys(names):
            path = desk / name
            if ending(name) not in jobs_check.TEXT or not path.is_file() or not 0 < (size := path.stat().st_size) <= min(OPEN_ONE, left):
                continue
            if (lines := path.read_bytes().count(b"\n") + 1) <= OPEN_LINES:
                out.append({"path": name} | ({"limit": OPEN_LINES} if lines > 200 else {}))
                left -= size
        self.opening[helper] = out

    def first(self, row: dict[str, Any]) -> list[dict[str, Any]]:
        return self.opening.pop(str(row["id"]), [])

    def last(self, row: dict[str, Any], left: int) -> tuple[str, str] | None:
        """Nobody runs out of turns without an answer. A checker or a judge that comes to the end of them gets nothing but its tool, and a
        step is told to save what it has."""
        me = str(row["id"])
        if me in self.sees and left <= 2:
            words, tool = jobs_check.call_it(_own(row), self._shut(row) if left > 1 else [])
            return jobs_check.few_turns(left, words), tool
        if left == 3 and me not in self.sees and (key := self._step_of(me)):
            return jobs_check.save_now(left, self._step(key)["out"]), ""
        return None

    def _step_of(self, helper: str) -> str:
        return next((k for k, hands in self.hands.items() if helper in hands), "")

    def _shut(self, row: Mapping[str, Any]) -> list[str]:
        """What this checker or judge has to open and did not: one file of the result at least, and one of each result for a judge."""
        see = self.sees[str(row["id"])]
        parts: dict[str, list[str]] = {}
        for one in see:
            parts.setdefault(one.split("/", 1)[0] if row.get("capability") == jobs_check.JUDGE else "", []).append(one)
        return [names[0] for names in parts.values() if not any(see[n] for n in names)]

    async def owes(self, row: dict[str, Any], text: str) -> tuple[str, str] | None:
        """A helper is about to end its turn. A checker or a judge that did not use its tool, and whoever made something that code can see to
        be wrong, is told so where all that it has read still stands. Once for each brief."""
        me, owed = str(row["id"]), None
        if me in self.told or me in self.heard:
            return None
        if me in self.sees:
            owed = jobs_check.call_it(_own(row), self._shut(row))
        elif (key := self._step_of(me)) and not self._asked(me):
            _task.set(self.work.get(key))  # this is the helper's own task, and it may have begun for an earlier go at the step
            try:
                seen = await self._look(self._job(), self._step(key), self.files.made(me) | self.files.paths(self._made(me)), text)
                owed = (jobs_check.not_yet(seen.wrong), "") if seen.wrong else None
            except Exception:  # it is looked at once more when the step has ended, and what breaks there is said
                log.exception("jobs: what a helper made could not be looked at")
        if owed:
            self.told.add(me)
        return owed

    async def _look(self, job: Mapping[str, Any], step: Mapping[str, Any], files: Mapping[str, Path], words: str) -> jobs_check.Look:
        """What code can see to be wrong with the result of a step."""
        asked = "\n".join([step["brief"], job["goal"], *self._person_said(step["key"])])
        return await self._code(jobs_check.look, files, words, out=step["out"], sources=list(self._parts(job, step).values()), asked=asked)

    def _opens(self, helper: str, name: str, args: Mapping[str, Any]) -> list[str]:
        """The files that this call looks into. A table is named in the question the way the tool names it."""
        if name == "ws_read":
            return ["/".join(p for p in str(args.get("path") or "").replace("\\", "/").split("/") if p not in {"", "."})]
        sql, tables = str(args.get("sql") or "").lower(), table_calc._tables(SpaceWorkspace(self.files.desk(helper)))
        names = [(t.name, t.path) for t in tables] + [(name, t.path) for name, t in table_calc.file_names(tables).items()]
        return [path for name, path in names if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", sql)]

    # -- the mail of the lead ------------------------------------------------------------------------

    async def _post(self) -> None:
        """The one reader of the lead's mailbox. Each report goes to whoever waits for that helper."""
        assert self.ctx is not None
        box = self.rt.switch.mailbox(self.lead["id"])
        while not self.ending:
            await self.waited_for.wait()
            got = await self.rt._collect(self.ctx, self.lead, 1.0, first=True)
            self._sort(got)
            for helper, waits in list(self.mail.items()):  # gone without a word. One that asked the person only rests
                if not waits.done() and box.empty() and not self.rt.is_running(helper) and not self._asked(helper):
                    waits.set_result(Report("", "failed"))
            if not self.mail:
                self.waited_for.clear()
            elif not got:
                await asyncio.sleep(0.25)

    def _sort(self, got: Iterable[a2a.Envelope]) -> None:
        for env in got:
            if env.kind not in {a2a.REPORT, a2a.REPLY}:
                continue
            ended = a2a.a2a_meta(self.rt.store.get_message(env.id) or {}).get("ended")
            report, waits = Report(env.text, str(ended or "")), self.mail.get(env.from_id)
            if waits is not None and not waits.done():
                waits.set_result(report)
            else:
                self.early[env.from_id] = report

    async def _report(self, helper: str) -> Report:
        if helper in self.early:
            return self.early.pop(helper)
        waits = self.mail[helper] = asyncio.get_running_loop().create_future()
        self.waited_for.set()
        try:
            said = await waits
            self._on()
            return said
        finally:
            if self.mail.get(helper) is waits:
                del self.mail[helper]

    async def _say(self, key: str, helper: Mapping[str, Any], brief: str) -> Report:
        """Give this helper its brief, and wait for what it comes back with."""
        assert self.ctx is not None
        while len(self.rt.running_ids(self.room)) >= bots.MAX_AT_ONCE:  # somebody brought one more in by hand
            await asyncio.sleep(0.5)
        self._on()
        self._sort(self.rt.switch.mailbox(self.lead["id"]).drain())
        self.early.pop(helper["id"], None)  # what it said before this brief is not the answer to it
        self.told.discard(helper["id"])
        self.jobs.back(helper["id"])
        self.ctx.held.discard(helper["id"])  # it was stopped because of something that has changed since
        self.hands.setdefault(key, set()).add(helper["id"])
        try:
            how = {k: helper.get(k) or "" for k in ("name", "capability", "model")}
            said = await self.rt._spawn(self.ctx, self.lead, {**how, "role": helper.get("role_prompt") or "", "brief": brief})
            if said.startswith("DENIED"):
                log.warning("jobs: a helper could not start: %s", said)
                return Report("", "failed")
            self.jobs.ring(self.id)
            return await self._report(helper["id"])
        finally:
            self.hands.get(key, set()).discard(helper["id"])

    def _asked(self, helper: str) -> bool:
        """Whether this helper waits for the person's answer."""
        name = team_room.shown_name((self.rt.store.get_agent(helper) or {}).get("name"))
        return any(team_room.shown_name(q["who"]) == name and (q["state"] == "open" or not q["told"]) for q in self.jobs.questions.of(self.room))

    async def _tick(self) -> None:
        """Rings for what happens inside a step, and counts the time in which somebody works and nobody waits for a person."""
        bus = self.jobs.crew.bus
        sub, before = bus.subscribe(self.room), time.monotonic()
        try:
            while not self.ending:
                await asyncio.sleep(BELL_S)
                heard, at = sub.take_loss() > 0, time.monotonic()
                while not sub.queue.empty():
                    heard = self._shows(*sub.queue.get_nowait()) or heard
                if heard:
                    self.sign = at
                    self.jobs.ring(self.id)
                self.busy += at - before if self._somebody_works() else 0.0
                before = at
        finally:
            bus.unsubscribe(self.room, sub)

    def _shows(self, event: str, data: Mapping[str, Any]) -> bool:
        """Whether a page can see the difference. The lead's own state changes each second while it waits."""
        return event in {"message", "confirm", "question"} or (event == "agent" and (data.get("agent") or {}).get("id") != self.lead["id"])

    def _somebody_works(self) -> bool:
        asks = self.rt.store.pending_confirms(self.room)
        if any(c["tool"] == bots.BUDGET_TOOL for c in asks):
            return False
        held = {c["agent_id"] for c in asks}
        return self.thinking > 0 or any(a not in held for a in self.rt.running_ids(self.room))

    def still(self) -> float:
        """For how many seconds nobody has been at work, and nothing waited for a person either. Looked at every few seconds."""
        at = time.monotonic()
        if (self._somebody_works() and at - self.sign < SILENT_S) or self.jobs.board.open_for(self._job()) or not companies.is_open(self.rt.store, self.room):
            self.at_work = at
        quiet = at - self.at_work
        return 0.0 if self.reading and quiet < CHECK_S else quiet

    def _on(self) -> None:
        """After every wait of a step. One that was dropped and did not hear the stop ends here, before it writes anything."""
        task = _task.get()
        if self.ending or (task is not None and task not in self.work.values()):
            raise asyncio.CancelledError

    # -- small parts --------------------------------------------------------------------------------------

    def _job(self) -> dict[str, Any]:
        job = self.db.job(self.id)
        assert job is not None
        return job

    def _step(self, key: str) -> dict[str, Any]:
        step = self.db.step(self.id, key)
        assert step is not None
        return step

    def _stage(self) -> str:
        return str((self.db.job(self.id) or {}).get("stage") or STOPPED)

    async def _think(self, system: str, asked: str) -> str:
        """One question to the lead's model, without tools."""
        assert self.ctx is not None
        self.thinking += 1
        try:
            said = await self.rt.ask_once(self.ctx, [{"role": "system", "content": system}, {"role": "user", "content": asked}])
        finally:
            self.thinking -= 1
        self._on()
        return said

    async def _code(self, do: Callable[..., T], *args: Any, **how: Any) -> T:
        """Files are copied and read beside the loop, so that everybody else goes on meanwhile."""
        self.reading += 1
        try:
            got = await asyncio.to_thread(do, *args, **how)
        finally:
            self.reading, self.at_work = self.reading - 1, time.monotonic()
        self._on()
        return got

    def _model(self) -> str:
        """The model that makes the work, so that another one can check it."""
        assert self.ctx is not None
        try:
            return self.rt._provider(self.ctx, self.rt.store.get_space(self.room) or {}, self.lead).model
        except LLMError:
            return ""

    def _hire(self, name: str, part: str, *, role: str = "", model: str = "", deny: Iterable[str] = ()) -> dict[str, Any]:
        """A new helper in this room, with a desk of its own. A second one of the same name gets a number, so that an answer reaches the one who asked."""
        from CortexOS.crew.runtime import _agent_name

        store, base = self.rt.store, _agent_name(name)
        if bots.taken_name(base, str((store.get_space(self.room) or {}).get("title") or "")) or not base.strip("_-"):
            base = "Helper"
        name, k = base, 2
        while store.get_agent_by_name(self.room, name) is not None:
            name, k = f"{base[:36]}_{k}", k + 1
        return store.upsert_agent(self.room, name, role_prompt=role, icon=name[:1].upper(), spawned_by=self.lead["id"], capability=part, model=model, deny_tools=list(deny))

    def _parts(self, job: Mapping[str, Any], step: Mapping[str, Any]) -> dict[str, Path]:
        """What this step works from: what came with the job, and what the steps before it made."""
        parts = self.files.paths(job["given"])
        for key in step["needs"]:
            for name, path in self.files.paths(self._step(key)["files"]).items():
                parts[free(name, parts)] = path
        return parts

    def _makers(self, key: str | None = None) -> set[str]:
        """Everybody who worked on this step, or on any, also whoever had it before somebody else began it anew."""
        return {t["agent"] for k, tries in self.db.tries(self.id).items() for t in tries if key in {None, k}} - {""}

    def _agreed(self, key: str | None = None) -> list[str]:
        """What was sent or done outside for this step, or for the whole job, with the yes of a person. What went out once is out, whatever
        became of the helper."""
        return jobs_asks.with_a_yes(self.jobs.crew, self.room, [str((self.rt.store.get_agent(a) or {}).get("name")) for a in self._makers(key)])

    def _log_of(self, helpers: Iterable[str]) -> list[str]:
        """What these helpers did, from what is written down and not from them: each thing once, and how often. Nothing for a step that only
        had its files."""
        who, seen, beyond = set(helpers), dict[tuple[str, bool], int](), False
        for m in self.rt.store.list_messages(self.room, limit=100_000):
            if m["role"] == "tool" and m.get("agent_id") in who:
                name, args = team_room._tool(m)
                if name == jobs_tools.MORE:
                    continue
                beyond = beyond or name not in jobs_tools.DESK
                one = (team_room.step_line(name, args), bool(team_room._FAILED.match(str(m["content"] or ""))))
                seen[one] = seen.get(one, 0) + 1
        return [line + (f", {n} times" if n > 1 else "") + (" (it did not work)" if bad else "") for (line, bad), n in seen.items()][:20] if beyond else []

    def _not_found(self, steps: Iterable[Mapping[str, Any]]) -> dict[str, str]:
        """step -> what it looked for and could not find, as its checker accepted it."""
        tries = self.db.tries(self.id)
        return {s["key"]: said for s in steps for t in tries.get(s["key"], []) if t["n"] == s["picked"] and (said := (t["checked"] or {}).get("missing"))}

    def _lost(self, steps: Iterable[Mapping[str, Any]]) -> list[str]:
        steps = list(steps)
        found = self._not_found(steps)
        return [f"{s['title']}: not found: {found[s['key']]}" for s in steps if s["key"] in found]

    def _part(self, job: Mapping[str, Any], key: str) -> list[str]:
        steps = self.db.steps(self.id)
        return jobs_check.part_of(job["goal"], [s["title"] for s in steps], [s["key"] for s in steps].index(key))

    def _before(self, step: Mapping[str, Any]) -> dict[str, str]:
        """The files of the steps this one rests on, with what each of those was."""
        return {f["name"]: p["title"] for p in (self._step(k) for k in step["needs"]) for f in p["files"]}

    def _person_said(self, key: str | None = None) -> list[str]:
        """What the person said about this step since the plan, or about anything in the job: comments, answers, and words to a helper.
        It counts more than the brief, so whoever checks the result has to know it too."""
        makers = self._makers(key)
        said = [m["content"] for m in self.rt.store.list_messages(self.room, limit=100_000) if m["role"] == "user" and m.get("to_agent_id") in makers]
        return [clean(x, 600) for x in [*said, *(n["text"] for n in self.db.notes(self.id) if n["told"] and key in {None, n["step"]})]]

    def _at_limit(self) -> bool:
        """The person said no to more tokens. The whole job stops where it is, and Start goes on from there."""
        if self.ctx is None or not self.ctx.stats.get("token_stop"):
            return False
        self.jobs.halt(self.id, AT_LIMIT)
        return True

    def _made(self, helper: str) -> list[dict[str, Any]]:
        """What it made with a tool of the company, such as slides. Of each kind the last one counts."""
        out: dict[str, dict[str, Any]] = {}
        for m in self.rt.store.list_messages(self.room, limit=100_000):
            made = team_room._made(m) if m["role"] == "tool" and m.get("agent_id") == helper else None
            if made and made.get("url"):
                with contextlib.suppress(OutputError):
                    row = outputs.current().file(made["url"].rsplit("/", 1)[-1])
                    out[row["kind"]] = {k: row[k] for k in ("name", "kind", "size", "url", "picture")}
        return list(out.values())

    @staticmethod
    def _why(report: Report) -> str:
        """Why a step broke off, in one line. The runtime's own words are for whoever runs the server."""
        if active_provider() is None:
            return NO_AI
        if not report.text:
            return NO_RESULT
        return TOO_LONG if report.text == "I reached my work limit before this was finished." else helper_chat.broke(report.text)

    # -- the plan ---------------------------------------------------------------------------------------------

    async def _plan(self) -> None:
        job = self._job()
        steps = self.db.steps(self.id) if job["wish"] else None
        rules, about = self.jobs.rules(job), self.jobs.known(job)
        title, made, why = await jobs_plan.write(self._think, rules, goal=job["goal"], steps=steps, title=job["title"] if steps else "", wish=job["wish"], **about)
        self.jobs.planned(self.id, title, made, why)

    # -- the steps ---------------------------------------------------------------------------------------------

    async def _steps(self) -> None:
        """Begin what can begin, wait until one is over, look again. The rest does not wait for one that broke off."""
        while not self.ending and self._stage() == GOING:
            self._begin()
            if not self.work and not self.leaving:
                if companies.is_open(self.rt.store, self.room):
                    break
                await asyncio.sleep(1)  # its company is not the open one. It goes on when that is opened again
                continue
            self.jobs.ring(self.id)
            bell = asyncio.create_task(self.nudge.wait())
            try:
                await asyncio.wait({*self.work.values(), *self.leaving, bell}, return_when=asyncio.FIRST_COMPLETED, timeout=1.0 if self.leaving else None)
            finally:
                bell.cancel()
            self.nudge.clear()
            self.work = {k: t for k, t in self.work.items() if not t.done()}
            self.leaving = {t: k for t, k in self.leaving.items() if not t.done()}
            for task in self.leaving:
                task.cancel()  # once more, in case it did not hear it
            self._at_limit()
        if not self.ending and self._stage() == GOING and self._job()["part"] != "unsure":  # at rest: a step waits for a person, or broke off
            self.db.set(self.id, part="")

    def _begin(self) -> None:
        if not companies.is_open(self.rt.store, self.room):
            return
        job, steps = self._job(), self.db.steps(self.id)
        state = {s["key"]: s["state"] for s in steps}
        if all(v == DONE for v in state.values()):
            if "" not in self.work and job["part"] != "unsure":
                self.work[""] = asyncio.create_task(self._guarded("", self._end))
            return
        if "" in self.work:  # a step was asked for again while the end was put together
            self.drop("")
        seats = {s["key"]: len(WAYS) if job["mode"] == jobs_plan.RACE and not s["agent"] else 1 for s in steps}
        busy = sum(seats.get(k, 0) for k in self.work)
        for s in steps:
            key = s["key"]
            if key in self.work or key in self.leaving.values() or s["state"] not in {WAITING, WORKING, CHECKING} or any(state[n] != DONE for n in s["needs"]) or busy + seats[key] > bots.MAX_AT_ONCE:
                continue
            busy += seats[key]
            if s["state"] == WAITING:
                self.db.set_step(self.id, key, state=WORKING, why="", started_at=now(), ended_at=None)
            self.work[key] = asyncio.create_task(self._guarded(key, partial(self._one, job, key)))
        if job["part"] != "steps":
            self.db.set(self.id, part="steps")

    async def _guarded(self, key: str, todo: Callable[[], Awaitable[None]]) -> None:
        """What breaks in one step stays in that step, and is said on it."""
        _task.set(asyncio.current_task())
        try:
            await todo()
            if key and self._stage() == GOING and self._step(key)["state"] in {WORKING, CHECKING}:
                raise RuntimeError("a step ended without an end")
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("jobs: a step broke off")
            self.jobs.broke(self.id, key)

    async def _one(self, job: Mapping[str, Any], key: str) -> None:
        """One step until it holds, breaks off, or a person has to look."""
        if job["mode"] == jobs_plan.RACE and not self._step(key)["agent"] and not await self._race(key):
            return
        while True:
            step = self._step(key)
            mine = self._tries_of(step)
            if not mine or mine[-1]["state"] != CHECKING:
                if not await self._make(step, mine):
                    return
            if await self._judged(key):
                return

    def _tries_of(self, step: Mapping[str, Any]) -> list[dict[str, Any]]:
        """The tries by the helper that has this step now."""
        return [t for t in self.db.tries(self.id).get(step["key"], []) if step["agent"] and t["agent"] == step["agent"]]

    @staticmethod
    def _back(mine: list[dict[str, Any]]) -> int:
        """How often in a row the checker has sent this helper back. Anything a person did in between begins it again."""
        n = 0
        for t in reversed(mine):
            if (t["checked"] or {}).get("state") != "sent_back":
                break
            n += 1
        return n

    @staticmethod
    def _found(tries: list[dict[str, Any]]) -> list[str]:
        """What was wrong with the last result, whoever made it, for whoever makes the step now. Nothing when it passed, when nobody could
        check it, and when the person has settled it since. In a race the one that was picked counts, before those that code sent back."""
        checked = [t for t in tries if t["checked"]][-len(WAYS) :]
        last = next((t for t in reversed(checked) if t["state"] != FAILED), checked[-1] if checked else None)
        if last is None or last["checked"]["state"] == "passed" or last["checked"].get("settled"):
            return []
        return [r for r in last["checked"]["reasons"] if r != NOT_CHECKED]

    async def _make(self, step: dict[str, Any], mine: list[dict[str, Any]]) -> bool:
        """The helper of this step makes it, or goes on with it. True when there is something to check."""
        job, key, store = self._job(), step["key"], self.rt.store
        last = mine[-1] if mine and not step["fresh"] else None
        helper = store.get_agent(step["agent"]) if last else None
        if helper is None:
            last, own = None, self.jobs.own_ways(step["who"])
            helper = self._hire(step["who"]["name"], jobs_check.STEP, role=own["role"], deny=own["deny"])
            self.db.set_step(self.id, key, agent=helper["id"], fresh=0)
        cut = last is not None and last["state"] == WORKING  # the service stopped in the middle of it
        if last:
            self.has.setdefault(helper["id"], set()).update(self._used([helper["id"]]))
        n = last["n"] if last and cut else self.db.open_try(self.id, key, step["who"], helper["id"], last["way"] if last else "")
        if cut and self._asked(helper["id"]):
            return await self._try(step, n, helper, "")
        notes = self.db.open_notes(self.id, key)
        there = await self._code(self.files.lay, helper["id"], self._parts(job, step))
        self.has.setdefault(helper["id"], set()).update(() if there else jobs_tools.FACTS)
        again = jobs_plan.again(
            reasons=self._found(self.db.tries(self.id)[key]), notes=notes, own=last is not None,
            changed=_flat(there) if last and step["changed"] else [], cut=last is not None and last["state"] in {WORKING, STOPPED},
        )  # fmt: skip
        self._open(helper["id"], [step["out"], *jobs_plan.to_read(step, there, self._before(step))[0]])  # its own file is there when it goes on
        self.db.mark_notes([x["id"] for x in notes], "told")
        self.db.set_step(self.id, key, changed=0)
        steps = self.db.steps(self.id)
        more = {"missing": self._lost(s for s in steps if s["key"] in step["needs"]), "titles": [s["title"] for s in steps], "at": [s["key"] for s in steps].index(key)}
        return await self._try(step, n, helper, again + jobs_plan.brief_for(job, step, there=there, before=self._before(step), way=WAYS.get(last["way"] if last else "", ""), **more))

    async def _try(self, step: Mapping[str, Any], n: int, helper: Mapping[str, Any], brief: str) -> bool:
        """One try: the brief goes out, and what comes back goes on the shelf. Without a brief: it only waits for an answer of the person."""
        key, me = step["key"], helper["id"]
        report = await self._say(key, helper, brief) if brief else await self._waiting(key, me)
        while not report.ended and self._asked(me):
            report = await self._waiting(key, me)
        files = await self._code(self.files.keep, me, key, n, step["out"])
        made = self._made(me)
        files = [*made, *files] if any(f["kind"] == step["out"].rpartition(".")[2] for f in made) else [*files, *made]
        words = jobs_plan.text(report.text, WORDS_CHARS) if not report.ended else ""
        if not report.ended:
            self.db.set_try(self.id, key, n, state=CHECKING, words=words, files=files)
            if self._step(key)["agent"] == me:  # in a race nothing is the step's before one is picked
                self.db.set_step(self.id, key, state=CHECKING, why="", files=files)
            self.jobs.ring(self.id)
            return True
        if self._at_limit():
            return False
        self.jobs.hush(self._job(), [me])  # a question of somebody who broke off is not worth an answer
        state, why = (STOPPED, YOU_STOPPED) if report.ended == "stopped" else (FAILED, self._why(report))
        self.db.set_try(self.id, key, n, state=state, files=files, ended_at=now())
        if self._step(key)["agent"] == me:
            self.db.set_step(self.id, key, state=state, why=why, files=files, fresh=1, ended_at=now())
        return False

    async def _waiting(self, key: str, helper: str) -> Report:
        """For a helper that asked the person. It rests, and wakes with the answer."""
        self.hands.setdefault(key, set()).add(helper)
        try:
            return await self._report(helper)
        finally:
            self.hands.get(key, set()).discard(helper)

    # -- whether it holds -------------------------------------------------------------------------------------

    def _check(self, state: str, looked: str, reasons: list[str], missing: str = "") -> dict[str, Any]:
        lost = {"missing": missing} if missing else {}  # for the steps after it and for the end
        return {"state": state, "by": self.jobs.checker(self.id), "looked": f"{looked}. Not found: {missing}" if missing else looked, "reasons": reasons, "at": now(), **lost}

    async def _judged(self, key: str) -> bool:
        """The last try is looked at. False when its helper has to go on."""
        job, step = self._job(), self._step(key)
        mine = self._tries_of(step)
        last, back = mine[-1], self._back(mine[:-1])
        files, sources = self.files.paths(last["files"]), self._parts(job, step)
        before = mine[-2]["checked"]["reasons"] if back else []
        did, out = self._log_of([last["agent"]]), await self._code(self._agreed, key)
        more = [*jobs_check.done_for_it(did), *jobs_check.agreed(out), *jobs_check.came_back(before), *self._part(job, key)]
        asked = jobs_check.asked_for(f"{step['title']}\n{step['brief']}\nThe file it had to make: {step['out']}", self._person_said(key))
        seen = await self._look(job, step, files, last["words"])
        if seen.wrong:
            found: dict[str, Any] | None = {"passed": False, "looked": "", "reasons": seen.wrong}
        else:
            found = await self._ask_checker(key, files, sources, lambda result, where: jobs_check.checker_brief(asked, result, where, more))
        if self._at_limit():
            return True
        looked = jobs_check.looked(seen, found["looked"] if found else "")
        if found and found["passed"]:
            missing = found.get("missing") or ""
            self.db.set_try(self.id, key, last["n"], state=DONE, ended_at=now(), checked=self._check("passed", looked, [], missing))
            notes = self.db.open_notes(self.id, key)
            self.db.mark_notes([x["id"] for x in notes if x["told"]], "done")
            if any(not x["told"] for x in notes):  # something was said while it was being checked
                self.db.set_step(self.id, key, state=WORKING)
                return False
            self.db.set_step(self.id, key, state=DONE, picked=last["n"], files=last["files"], why=f"Not found: {missing}." if missing else step["chose"], ended_at=now())
            return True
        reasons = found["reasons"] if found else [NOT_CHECKED]
        stuck = back > 0 and found is not None and (found.get("again") or jobs_check.same(reasons, before))  # a third go at the same thing helps nobody
        send = found is not None and back < MOST_BACK and not stuck
        self.db.set_try(self.id, key, last["n"], state=DONE, ended_at=now(), checked=self._check("sent_back" if send else "unsure", looked, reasons))
        if send:
            self.db.set_step(self.id, key, state=WORKING)
            self.jobs.ring(self.id)
            return False
        self.db.set_step(self.id, key, state=NEEDS_YOU, picked=None, files=last["files"], why=reasons[0], ended_at=now())
        return True

    async def _ask_checker(self, key: str, files: Mapping[str, Path | bytes], sources: Mapping[str, Path], brief: Callable[[list[str], list[str]], str]) -> dict[str, Any] | None:
        """A new helper with the result and the sources on its desk, and nothing from whoever made it. When it says nothing, one more is asked."""
        looked_at = self._used(t["agent"] for k, tries in self.db.tries(self.id).items() if key in {"", k} for t in tries)
        for model in (jobs_check.other_model(self._model()), ""):
            helper = self._hire("Checker", jobs_check.CHECK, model=model)
            self.has[helper["id"]] = jobs_tools.near(looked_at, jobs_check.READS)
            result = _flat(await self._code(self.files.lay, helper["id"], files))
            where = _flat(await self._code(self.files.lay, helper["id"], {f"sources/{name}": path for name, path in sources.items()}))
            self._open(helper["id"], [*result, *where])
            if (got := await self._ask_reader(key, helper, brief(result, where), result)) is not None:
                return got
        return None

    async def _ask_reader(self, key: str, helper: Mapping[str, Any], brief: str, must_open: list[str]) -> dict[str, Any] | None:
        """What a checker or a judge says in the fields of its tool. None when it says nothing there, or does not come back."""
        me = str(helper["id"])
        self.sees[me] = dict.fromkeys(must_open, False)
        try:
            async with asyncio.timeout(CHECK_S):
                await self._say(key, helper, brief)
        except TimeoutError:
            log.warning("jobs: a checker did not come back")
        finally:
            self.rt.stop_agent(me)  # its work is over either way
        return self.heard.pop(me, None)

    # -- a race -----------------------------------------------------------------------------------------------------

    async def _race(self, key: str) -> bool:
        """Three helpers do this step apart from each other, and one is picked. True when there is one to check."""
        step, job = self._step(key), self._job()
        if step["fresh"]:
            for way in WAYS:
                self.db.open_try(self.id, key, {"id": f"{self.id}.{way.lower()}", "name": way}, "", way)
            self.db.set_step(self.id, key, fresh=0, picked=None, chose="")
        round_ = self.db.tries(self.id)[key][-len(WAYS) :]
        await asyncio.gather(*(self._racer(step, t) for t in round_ if t["state"] == WORKING))
        round_ = self.db.tries(self.id)[key][-len(WAYS) :]
        good = [t for t in round_ if t["state"] == CHECKING]
        if not good:
            if self._stage() == GOING and self._step(key)["state"] == WORKING:
                stopped = all(t["state"] == STOPPED for t in round_)
                self.db.set_step(self.id, key, state=STOPPED if stopped else FAILED, why=YOU_STOPPED if stopped else NO_AI if active_provider() is None else NONE_DONE, fresh=1, ended_at=now())
            return False
        self.db.set_step(self.id, key, state=CHECKING)
        self.jobs.ring(self.id)
        best = {"n": good[0]["n"], "why": ONLY_ONE} if len(good) == 1 else await self._judge(job, step, good)
        if self._at_limit():
            return False
        for t in good:
            if best is None or t["n"] != best["n"]:
                self.db.set_try(self.id, key, t["n"], state=DONE, ended_at=now())
        if best is None:
            self.db.set_step(self.id, key, state=NEEDS_YOU, why=NO_PICK, ended_at=now())
            return False
        won = next(t for t in good if t["n"] == best["n"])
        self.db.set_step(self.id, key, agent=won["agent"], who=won["who"], files=won["files"], chose=best["why"])
        return True

    async def _racer(self, step: Mapping[str, Any], t: Mapping[str, Any]) -> None:
        """One of the three. What code can see to be wrong it may put right once. Nobody else says a word to it, but when the race before
        this one was sent back it hears why, as the other two do."""
        key, n, job = step["key"], t["n"], self._job()
        helper = self.rt.store.get_agent(t["agent"]) if t["agent"] else None
        cut = helper is not None
        if helper is None:
            own = self.jobs.own_ways(step["who"])
            helper = self._hire(t["who"]["name"], jobs_check.STEP, role=own["role"], deny=own["deny"])
            self.db.set_try(self.id, key, n, agent=helper["id"])
        parts = self._parts(job, step)
        there = await self._code(self.files.lay, helper["id"], parts)
        self.has.setdefault(helper["id"], set()).update(self._used([helper["id"]]) if cut else (), () if there else jobs_tools.FACTS)
        whole = jobs_plan.brief_for(job, step, there=there, before={}, way=WAYS[t["way"]])
        before = self._found(self.db.tries(self.id)[key][: -len(WAYS)])
        brief = "" if cut and self._asked(helper["id"]) else jobs_plan.again(cut=cut, reasons=before, own=False) + whole
        for left in (1, 0):
            self._open(helper["id"], [step["out"], *jobs_plan.to_read(step, there, ())[0]])
            if not await self._try(step, n, helper, brief):
                return
            now_ = next(x for x in self.db.tries(self.id)[key] if x["n"] == n)
            seen = await self._look(job, step, self.files.paths(now_["files"]), now_["words"])
            if not seen.wrong:
                return
            if not left:
                self.db.set_try(self.id, key, n, state=FAILED, ended_at=now(), checked=self._check("sent_back", jobs_check.looked(seen, ""), seen.wrong))
                return
            self.db.set_try(self.id, key, n, state=WORKING)
            brief = jobs_plan.again(reasons=seen.wrong) + whole

    async def _judge(self, job: Mapping[str, Any], step: Mapping[str, Any], good: list[dict[str, Any]]) -> dict[str, Any] | None:
        """Who picks sees the results by their numbers, never who made them."""
        sources = {f"sources/{name}": path for name, path in self._parts(job, step).items()}
        for model in (jobs_check.other_model(self._model()), ""):
            helper, results = self._hire("Judge", jobs_check.JUDGE, model=model), {}
            self.has[helper["id"]] = jobs_tools.near(self._used(t["agent"] for t in good), jobs_check.READS)
            for t in good:
                laid = {f"{t['n']}/{name}": path for name, path in self.files.paths(t["files"]).items()}
                results[t["n"]] = _flat(await self._code(self.files.lay, helper["id"], laid))
            where = _flat(await self._code(self.files.lay, helper["id"], sources))
            self._open(helper["id"], [*(name for names in results.values() for name in names), *where])
            brief = jobs_check.judge_brief(jobs_check.asked_for(f"{step['title']}\n{step['brief']}", self._person_said(step["key"])), results, where, self._part(job, step["key"]))
            if (got := await self._ask_reader(step["key"], helper, brief, [name for names in results.values() for name in names])) is not None:
                return got
        return None

    # -- the end --------------------------------------------------------------------------------------------------------

    async def _end(self) -> None:
        """What the person reads first, and a last look at the whole."""
        self._on()
        job, steps = self._job(), self.db.steps(self.id)
        if len(steps) == 1:  # the one step is the whole, and it was checked
            self.db.move(self.id, [GOING], READY, why="", ended_at=now())
            return
        there = [*self.files.paths(job["given"]).values(), *(p for s in steps for p in self.files.paths(s["files"]).values())]
        notes = self.db.open_notes(self.id, "")
        self.db.mark_notes([x["id"] for x in notes], "told")
        words, wrong, lost = job["words"], [x["text"] for x in notes], self._lost(steps)
        out = jobs_check.agreed(await self._code(self._agreed))
        goal = jobs_check.asked_for(job["goal"], self._person_said())
        found: dict[str, Any] | None = None
        seen = jobs_check.Look()
        for _ in range(2):
            self.db.set(self.id, part="words")
            self.jobs.ring(self.id)
            words = await self._words(goal, steps, words, wrong, there)
            if self._at_limit():
                return
            result = self.files.paths(result_files(steps, words, job["given"]))
            sources = self.files.paths(job["given"])
            for s in steps:
                for name, path in self.files.paths(s["files"]).items():
                    if path not in result.values():
                        sources[free(name, sources)] = path
            self.db.set(self.id, part="check", words=words, checked=None)
            self.jobs.ring(self.id)
            seen = await self._code(jobs_check.look, result, words, sources=list(sources.values()), asked=goal)
            if seen.wrong:
                found = {"passed": False, "looked": "", "reasons": seen.wrong}
            else:
                found = await self._ask_checker("", {ANSWER: words.encode("utf-8"), **result}, sources, lambda made, where: jobs_check.whole_brief(goal, ANSWER, [n for n in made if n != ANSWER], where, lost, out))
            if self._at_limit():
                return
            if found is None or found["passed"]:
                break
            wrong = found["reasons"]
        looked = jobs_check.looked(seen, found["looked"] if found else "")
        if found and found["passed"]:
            self.db.mark_notes([x["id"] for x in notes], "done")
            self.db.move(self.id, [GOING], READY, why="", checked=self._check("passed", looked, []), ended_at=now())
            return
        reasons = found["reasons"] if found else [NOT_CHECKED]
        self.db.set(self.id, part="unsure", why=reasons[0], checked=self._check("unsure", looked, reasons), ended_at=now())

    async def _words(self, goal: str, steps: list[dict[str, Any]], had: str, wrong: list[str], files: list[Path]) -> str:
        """The lead puts the end together from what the steps said. When it does not, their own words stand there."""
        tries = self.db.tries(self.id)
        lost = self._not_found(steps)
        came = [
            {"step": s["title"], "what came out": next((t["words"] for t in tries.get(s["key"], []) if t["n"] == s["picked"]), ""), "files": [f["name"] for f in s["files"]], **({"not found": lost[s["key"]]} if s["key"] in lost else {})}
            for s in steps
        ]  # fmt: skip
        body: dict[str, Any] = {"goal": goal, "steps": came}
        if agreed := await self._code(self._agreed):
            body["done with a yes"] = agreed
        if had and wrong:
            body |= {"your last words": had, "what has to change in them": wrong}
        pool = await self._code(jobs_check.pool_of, files, goal)
        for _ in range(2):
            try:
                said = jobs_plan.text(await self._think(prompts.read("end"), json.dumps(body, ensure_ascii=False)), WORDS_CHARS)
            except LLMError:
                break
            strange = jobs_check.figures(said, pool)[1]
            if said and not strange:
                return said
            body |= {"your last words": said, "what has to change in them": [f"{n} stands in no file." for n in strange] or ["You wrote nothing."]}
        return "\n\n".join(jobs_plan.short(c["what came out"], 400) for c in came if c["what came out"])


#: The words of the whole lie on the last checker's desk under this name.
ANSWER = "answer.md"


def _own(row: Mapping[str, Any]) -> str:
    """The one tool in which this checker or judge answers."""
    return jobs_check.VERDICT if row.get("capability") == jobs_check.CHECK else jobs_check.PICK


def _name(spec: Mapping[str, Any]) -> str:
    return str(spec["function"]["name"])


def _flat(there: Mapping[str, list[str]]) -> list[str]:
    return [one for names in there.values() for one in names]


def result_files(steps: Iterable[Mapping[str, Any]], words: str = "", given: Iterable[Mapping[str, Any]] = ()) -> list[dict[str, Any]]:
    """What the person opens at the end: the files of the steps that no other step works from, and whatever the last words send them to by
    its name. "Open `owner-page.md`, the table is `customers.csv`" came with one file, although the table was asked for too. When two steps
    made a file of that name, it is the newer one: the second one put the first one right. ``given``: what came with the job, so that
    its names are known too. "Your price list.csv" is not the list.csv of a step."""
    steps = list(steps)
    used = {k for s in steps for k in s["needs"]}
    last = [f for s in steps if s["key"] not in used for f in s["files"]]
    there = {f["name"].lower() for f in last}
    before = {f["name"].lower(): f for s in sorted(steps, key=lambda s: (s["ended_at"] or "", s["wave"])) if s["key"] in used for f in s["files"]}
    named = _named(words, before.keys() | there | {f["name"].lower() for f in given})
    return last + [f for name, f in before.items() if name in named - there]


def _named(words: str, files: Iterable[str]) -> set[str]:
    """Which of these files the words name. "all customers.csv" is not customers.csv, so the longest name is looked for first. Letters of
    Chinese or Tamil may stand right beside one."""
    out = set()
    for name in sorted(set(files), key=len, reverse=True):
        words, times = re.subn(rf"(?<![A-Za-z0-9_.-]){re.escape(name)}(?![A-Za-z0-9_/-]|\.[A-Za-z0-9])", "\0", words, flags=re.IGNORECASE)
        out |= {name} if times else set()
    return out
