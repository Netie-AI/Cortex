"""What the pages read of the jobs: one of them, the board with all of them, and the next thing that needs a person.

Nothing is decided here. A state is worked out from what is kept: the stage of the job, the states of its steps, and the questions and
approvals that are open in its room. So a page can never show a state that the work does not have. Campaigns, videos and
teams that work without a plan stand on the same board. They are read through their own code and changed only there.
"""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from CortexOS.crew import (
    activity,
    bots,
    companies,
    jobs_asks,
    jobs_plan,
    signin,
    team_room,
)
from CortexOS.crew.jobs_run import result_files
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
    now,
)

if TYPE_CHECKING:
    from CortexOS.crew.jobs import Jobs
    from CortexOS.crew.netie_brain import Person

STATES = (PLANNING, PLAN, WAITING, WORKING, CHECKING, NEEDS_YOU, READY, DONE, STOPPED, FAILED)
#: A card is a job without these of its steps.
NOT_ON_A_CARD = frozenset({"did", "brief", "tries", "notes"})
LISTED, TRAILS, DID = 500, 60, 80
#: What needs a person first. The page sorts the same way.
FIRST = (NEEDS_YOU, READY, PLAN)
_NO = {"edit": False, "start": False, "stop": False, "notes": False, "accept": False}


@dataclass(frozen=True)
class Open:
    """What waits for a person in a job. ``there``: what is answered where a computer is shown, and not on the job."""

    approvals: list[dict[str, Any]] = field(default_factory=list)
    asked: list[dict[str, Any]] = field(default_factory=list)
    there: list[dict[str, Any]] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.approvals or self.asked or self.there)


class Board:
    def __init__(self, jobs: Jobs) -> None:
        self.jobs, self.db, self.store, self.runtime = jobs, jobs.db, jobs.crew.store, jobs.crew.runtime
        self._teams: dict[str, tuple[Any, dict[str, Any] | None]] = {}

    # -- the state ------------------------------------------------------------------------------

    def _open(self, job: Mapping[str, Any], waiting: Iterable[Mapping[str, Any]] | None = None, there: Iterable[Mapping[str, Any]] | None = None) -> Open:
        """What is open in this job's room. Only a job at work has any. ``waiting`` and ``there``: read already, for many jobs at once."""
        room = job["room"]
        if job["stage"] not in {GOING, PLANNING}:
            return Open()
        rows = self.jobs.questions.of(room) if waiting is None else [q for q in waiting if q["space_id"] == room]
        shown = jobs_asks.on_computers([room]) if there is None else [c for c in there if c["space"] == room]
        return Open(self.store.pending_confirms(room), [dict(q) for q in rows if q["state"] == "open" or not q["told"]], [dict(c) for c in shown])

    def open_for(self, job: Mapping[str, Any]) -> bool:
        """Whether something waits for a person. An answer that its helper has not read yet does not."""
        open_ = self._open(job)
        return bool(open_.approvals) or any(x["state"] == "open" for x in [*open_.asked, *open_.there])

    def _asks(self, job: Mapping[str, Any], tries: Mapping[str, list[dict[str, Any]]], open_: Open) -> tuple[list[dict[str, Any]], dict[str, str]]:
        """Each question and approval with the step it belongs to. "" is about the whole, such as the limit of tokens. And the steps that
        wait for something which is answered on another page, each with the words that say where."""
        if not open_:
            return [], {}
        of = {t["agent"]: (key, t["who"]["name"]) for key, rows in tries.items() for t in rows if t["agent"]}
        names = {team_room.shown_name((self.store.get_agent(a) or {}).get("name")): at for a, at in of.items()}
        lead, out = ("", job["lead"]["name"]), []
        for c in open_.approvals:
            key, who = lead if c["tool"] == bots.BUDGET_TOOL else of.get(str(c.get("agent_id")), lead)
            out.append({"kind": "approval", "step": key, "card": team_room.ask_view(c, who)})
        for q in open_.asked:
            key, who = names.get(team_room.shown_name(q["who"]), lead)
            out.append({"kind": "question", "step": key, "card": {**q, "who": who, "go": f"jobs/{job['id']}"}})
        there = [names.get(team_room.shown_name(c["who"]), lead) for c in open_.there]
        return out, {key: f"{who} waits for your yes on the page Computers." for key, who in there}

    @staticmethod
    def _whole(job: Mapping[str, Any], states: Iterable[str], asks: bool) -> str:
        """The state of a job in the words of the page."""
        stage, part, have = job["stage"], job["part"], set(states)
        if stage != GOING:
            return str(stage)
        if asks or NEEDS_YOU in have or part == "unsure":
            return NEEDS_YOU
        if WORKING in have:
            return WORKING
        if CHECKING in have or part == "check":
            return CHECKING
        return WORKING if part in {"steps", "words"} else next((x for x in (FAILED, STOPPED) if x in have), WORKING)

    def state(self, job: Mapping[str, Any]) -> str:
        return self._whole(job, (s["state"] for s in self.db.steps(job["id"])), bool(self._open(job)))

    def at_rest(self, job: Mapping[str, Any], steps: Iterable[Mapping[str, Any]] | None = None) -> bool:
        """Nobody works on it and nobody will, before a person does something."""
        if job["stage"] != GOING:
            return job["stage"] in {READY, DONE, STOPPED}
        return job["part"] in {"", "unsure"} and not {s["state"] for s in (self.db.steps(job["id"]) if steps is None else steps)} & {WORKING, CHECKING}

    # -- one job --------------------------------------------------------------------------------------

    def view(self, job: dict[str, Any], me: Person) -> dict[str, Any]:
        """All of it, for its own page."""
        steps, tries = self.db.steps(job["id"]), self.db.tries(job["id"])
        return self._shape(job, me, steps, tries, self._open(job), self._faces([job], {job["id"]: steps}, tries), self.db.notes(job["id"]))

    def _faces(self, rows: Iterable[Mapping[str, Any]], steps: Mapping[str, list[dict[str, Any]]], tries: Mapping[str, list[dict[str, Any]]] | None = None) -> dict[str, dict[str, str]]:
        ids: dict[str, None] = {}
        for job in rows:
            ids.update(dict.fromkeys([job["lead"]["id"], *(s["who"]["id"] for s in steps.get(job["id"], []))]))
            if tries is not None or job["checked"] or job["stage"] in {READY, DONE}:
                ids.update(dict.fromkeys([self.jobs.checker(job["id"])["id"], *(t["who"]["id"] for one in (tries or {}).values() for t in one)]))
        ids.pop("netie", None)
        return self.jobs.faces.of(ids)

    def _shape(
        self, job: dict[str, Any], me: Person, steps: list[dict[str, Any]], tries: Mapping[str, list[dict[str, Any]]],
        open_: Open, faces: Mapping[str, dict[str, str]], notes: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:  # fmt: skip
        """``notes`` None makes a card of it."""

        def who(one: Mapping[str, Any]) -> dict[str, Any]:
            return {"id": one["id"], "name": one["name"], "face": faces.get(str(one["id"]))}

        def check(one: Mapping[str, Any] | None) -> dict[str, Any] | None:
            return {k: who(one[k]) if k == "by" else one[k] for k in ("state", "by", "looked", "reasons", "at")} if one else None

        full, run = notes is not None, self.jobs.runs.get(job["id"])
        asks, there = self._asks(job, tries, open_)
        asked = {a["step"] for a in asks} | set(there)
        rested = {s["key"]: s for s in steps}
        did = self._did(job, tries) if full else {}
        shown = []
        for s in steps:
            key, state = s["key"], NEEDS_YOU if s["key"] in asked and s["state"] in {WORKING, CHECKING} else s["state"]
            one = {
                "key": key, "title": s["title"], "brief": s["brief"], "out": s["out"], "needs": s["needs"], "wave": s["wave"], "who": who(s["who"]), "state": state,
                "now": self._now(run, key, s, tries) if state in {WORKING, CHECKING} else "", "why": s["why"] or there.get(key) or self._blocked(s, rested), "started_at": s["started_at"], "ended_at": s["ended_at"],
                "files": [_file(f) for f in s["files"]], "picked": s["picked"],
            }  # fmt: skip
            if full:
                one["tries"] = [
                    {
                        "n": t["n"], "who": who(t["who"]), "state": STOPPED if t["state"] in {WORKING, CHECKING} and s["state"] == STOPPED else t["state"], "words": t["words"],
                        "files": [_file(f) for f in t["files"]], "check": check(t["checked"]), "started_at": t["started_at"], "ended_at": t["ended_at"],
                    }
                    for t in tries.get(key, [])
                ]  # fmt: skip
                lines = did.get(key, [])
                one |= {"did": lines[-DID:], "did_total": len(lines), "notes": [_note(n) for n in notes or [] if n["step"] == key]}
            shown.append(one)
        state = self._whole(job, (s["state"] for s in steps), bool(asks or there))
        chat = self.store.get_space(job["chat"]) if job["chat"] else None
        ended = job["ended_at"] or (max(filter(None, (s["ended_at"] for s in steps)), default=None) if state in {FAILED, STOPPED} else None)
        return {
            "id": job["id"], "title": job["title"], "goal": job["goal"], "mode": job["mode"], "state": state, "room": job["room"], "chat": job["chat"] if chat and not chat["archived"] else "", "private": bool(job["private_to"]), "seal": job["seal"],
            "now": self._line(job, state, shown), "why": self._why(job, state, shown), "by": {"id": job["by_id"], "name": job["by_name"]}, "lead": who(job["lead"]),
            "made_at": job["made_at"], "started_at": job["started_at"], "ended_at": ended, "changed_at": job["changed_at"],
            "steps": shown, "progress": {"done": sum(s["state"] == DONE for s in shown), "all": len(shown)}, "asks": asks, "given": [_file(f) for f in job["given"]],
            "result": self._result(job, steps, tries, check), "can": self._can(job, me, state, steps),
            "cost": self.jobs.cost(job, now_=full),
            "kind": "job", "open": f"jobs/{job['id']}",
        }  # fmt: skip

    # -- the lines in plain words -------------------------------------------------------------------------

    def _now(self, run: Any, key: str, step: Mapping[str, Any], tries: Mapping[str, list[dict[str, Any]]]) -> str:
        """What is done for this step at this moment. Between two tools the last one is still the news."""
        if run is None:
            return ""
        hands = [a for a in run.hands.get(key, set()) if self.runtime.is_running(a)]
        for agent in sorted(hands):
            handle = self.runtime._handles.get(agent)
            if (doing := (handle.doing if handle else None) or run.latest.get(agent)) is not None:
                return team_room.step_line(*doing)
        return "Reading the result" if step["state"] == CHECKING else "Reading the brief"

    def _line(self, job: Mapping[str, Any], state: str, shown: list[dict[str, Any]]) -> str:
        """One line for the whole job."""
        lead = job["lead"]["name"]
        if state == PLANNING:
            return f"{lead} is writing the plan"
        if job["stage"] != GOING or state in {FAILED, STOPPED}:
            return ""
        for s in shown:
            if s["state"] == WORKING and s["now"]:
                return f"{s['who']['name']} is {_low(s['now'])}"
        for s in shown:
            if s["state"] == CHECKING:
                return f"The checker is {_low(s['now'])}" if s["now"] else "The checker is reading it"
        return {"words": f"{lead} is putting it together", "check": "The checker is reading all of it"}.get(job["part"], "")

    @staticmethod
    def _blocked(step: Mapping[str, Any], steps: Mapping[str, dict[str, Any]]) -> str:
        """Why a step cannot begin, when what it rests on will not come by itself."""
        if step["state"] != WAITING:
            return ""
        for key in step["needs"]:
            before = steps[key]
            if before["state"] in {FAILED, STOPPED, NEEDS_YOU}:
                return f"Waits for {before['title']}, which {'did not finish' if before['state'] == FAILED else 'was stopped' if before['state'] == STOPPED else 'needs you'}."
            if why := Board._blocked(before, steps):
                return why
        return ""

    @staticmethod
    def _why(job: Mapping[str, Any], state: str, shown: list[dict[str, Any]]) -> str:
        """One line. A reason that several steps have is said once, and which steps they are stands at the steps."""
        said: dict[str, str] = {}
        for s in shown if state in {FAILED, NEEDS_YOU} else []:
            if s["state"] == state and s["why"]:
                said[s["why"]] = "" if s["why"] in said or len(shown) == 1 else f"{s['title']}: "
        return " ".join(title + why for why, title in list(said.items())[:2]) or str(job["why"])

    def _did(self, job: Mapping[str, Any], tries: Mapping[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
        """What the helpers of each step did, and what the person said to them, in the order it happened."""
        of = {t["agent"]: (key, t["way"]) for key, rows in tries.items() for t in rows if t["agent"]}
        hidden, out = self.jobs.questions.answer_messages(job["room"]), {}
        for m in self.store.list_messages(job["room"], limit=100_000) if of else []:
            if m["role"] == "tool" and m.get("agent_id") in of:
                key, way = of[m["agent_id"]]
                line = team_room.step_line(*team_room._tool(m))
                one = {"at": m["created_at"], "text": f"{way}: {_low(line)}" if way else line, "bad": bool(team_room._FAILED.match(str(m["content"] or "")))}
                rows = out.setdefault(key, [])
                if rows and (rows[-1].get("same"), rows[-1]["bad"]) == (one["text"], one["bad"]):  # the same once more is no new line
                    n = rows[-1]["times"] + 1
                    rows[-1] |= {"at": one["at"], "times": n, "text": f"{one['text']}, {n} times"}
                else:
                    rows.append({**one, "same": one["text"], "times": 1})
            elif m["role"] == "user" and m.get("to_agent_id") in of:
                said = team_room._said(m["content"])[0]
                key, _way = of[m["to_agent_id"]]
                out.setdefault(key, []).append({"at": m["created_at"], "text": said if m["id"] in hidden else f"You said: {said}", "bad": False})
        return {key: [{k: r[k] for k in ("at", "text", "bad")} for r in rows] for key, rows in out.items()}

    # -- the result, and what can be done ---------------------------------------------------------------------

    @staticmethod
    def _result(job: Mapping[str, Any], steps: list[dict[str, Any]], tries: Mapping[str, list[dict[str, Any]]], check: Any) -> dict[str, Any] | None:
        if not steps or not (job["stage"] in {READY, DONE} or job["part"] == "unsure"):
            return None
        if len(steps) == 1:  # the one step is the whole
            words, checked = job["words"], job["checked"]
            for t in tries.get(steps[0]["key"], []):
                if t["n"] == steps[0]["picked"]:
                    words, checked = t["words"], t["checked"]
        else:
            words, checked = job["words"], job["checked"]
        return {"words": words, "files": [_file(f) for f in result_files(steps)], "check": check(checked)}

    def _can(self, job: Mapping[str, Any], me: Person, state: str, steps: list[dict[str, Any]]) -> dict[str, bool]:
        if me.role == "viewer":
            return dict(_NO)
        stage, rest = job["stage"], self.at_rest(job, steps)
        return {
            "edit": stage == PLAN, "start": stage in {PLAN, STOPPED}, "stop": stage in {PLANNING, PLAN, GOING} and state not in {FAILED, STOPPED},
            "notes": rest and any(s["files"] for s in steps), "accept": stage == READY or (stage == GOING and job["part"] == "unsure"),
        }  # fmt: skip

    # -- the board ------------------------------------------------------------------------------------------------

    def _cards(self, me: Person, chat: str = "") -> list[dict[str, Any]]:
        rows = self.db.jobs(companies.current(), me.id, chat=chat, limit=LISTED)
        steps, waiting = self.db.steps_of([j["id"] for j in rows]), self.jobs.questions.waiting()
        there = jobs_asks.on_computers(j["room"] for j in rows)
        faces, acts, nobody = self._faces(rows, steps), self._acts(rows), {}
        out = []
        for job in rows:
            open_ = self._open(job, waiting, there)
            # A card needs the tries only to know whose question it is, or what the one step of a finished job said.
            tries = self.db.tries(job["id"]) if open_ or (len(steps[job["id"]]) == 1 and job["stage"] in {READY, DONE}) else nobody
            card = self._shape(job, me, steps[job["id"]], tries, open_, faces)
            for s in card["steps"]:
                del s["brief"]
                s["did_total"] = acts[(job["id"], s["key"])]
            out.append(card)
        return out

    def _acts(self, rows: list[dict[str, Any]]) -> Counter[tuple[str, str]]:
        """How many things the helpers of each step did and were told, for all these jobs in one look."""
        whose, rooms, out = {agent: (job, key) for job, key, agent in self.db.hands([j["id"] for j in rows])}, [j["room"] for j in rows], Counter()
        with self.store._lock:
            for n in range(0, len(rooms), 400):
                part = rooms[n : n + 400]
                sql = f"SELECT CASE role WHEN 'tool' THEN agent_id ELSE to_agent_id END AS who, COUNT(*) AS n FROM messages WHERE space_id IN ({', '.join('?' * len(part))}) AND role IN ('tool', 'user') GROUP BY 1"  # noqa: S608 - only question marks
                for r in self.store._db.execute(sql, part):
                    if r["who"] in whose:
                        out[whose[r["who"]]] += r["n"]
        return out

    def listing(self, me: Person, *, state: str = "", q: str = "", chat: str = "") -> dict[str, Any]:
        """Newest first. The counts are of everything this person may see, whatever is asked for."""
        cards = self._cards(me, chat) + self._others(me, chat)
        cards.sort(key=lambda c: str(c["changed_at"] or c["made_at"] or ""), reverse=True)
        counts, low = Counter(c["state"] for c in cards), " ".join(q.split()).casefold()
        shown = [c for c in cards if (not state or c["state"] == state) and (not low or low in " ".join([c["title"], c["goal"], *(s["title"] for s in c["steps"])]).casefold())]
        return {"jobs": shown, "counts": {s: counts[s] for s in STATES if counts[s]}, "read_at": now()}

    def next(self, me: Person) -> dict[str, Any] | None:
        """The next thing that needs this person: of the jobs they asked for or started, what waits longest."""
        if me.role == "viewer":
            return None
        rows = self.db.jobs(companies.current(), me.id, limit=LISTED)
        mine = {j["id"] for j in rows if not signin.enabled() or me.id in {j["by_id"], j["started_by"]}}
        waits = [c for c in self._cards(me) if c["id"] in mine and c["state"] in FIRST]
        if not waits:
            return None
        one = min(waits, key=lambda c: (FIRST.index(c["state"]), str(c["changed_at"])))
        kind = one["asks"][0]["kind"] if one["asks"] else one["state"]
        if kind == NEEDS_YOU:
            kind = "approval" if self.open_for(self.jobs._job(one["id"])) else "unsure"
        return {"ref": f"job/{one['id']}", "title": one["title"], "kind": kind, "open": one["open"]}

    # -- what is no job of ours, on the same board ------------------------------------------------------------------

    def _others(self, me: Person, chat: str) -> list[dict[str, Any]]:
        here = signin.current()
        if here is not None and not here.activity:
            return []  # who made which campaign is the activity log's, and that is switched off for them
        try:
            return [*self._trails(chat), *self._team_runs(chat)]
        except sqlite3.Error:
            return []

    def _trails(self, chat: str) -> list[dict[str, Any]]:
        from CortexOS.crew import campaign, trail
        from CortexOS.crew.netie_routes import may_know

        out = []
        for one in trail.current().find(room=chat, limit=TRAILS):
            if one["kind"] in {"campaign", "video"}:
                seen = campaign.shown(one)
                room = str(seen.get("room") or "")
                out.append(self._foreign(seen, f"trail/{one['id']}", room if may_know(self.store, room) else ""))
        return out

    def _team_runs(self, chat: str) -> list[dict[str, Any]]:
        """Chats where several helpers worked without a plan. A finished one is read once and kept."""
        from CortexOS.crew.netie_routes import may_know
        from CortexOS.crew.trail_routes import team_trail

        with self.store._lock:
            rows = self.store._db.execute(
                "SELECT s.id, (SELECT MAX(r.rowid) FROM runs r WHERE r.space_id = s.id) AS run, (SELECT MAX(m.seq) FROM messages m WHERE m.space_id = s.id) AS seq FROM spaces s"
                " LEFT JOIN bot_profiles p ON p.space_id = s.id WHERE s.archived = 0 AND COALESCE(p.page, '') = '' AND COALESCE(p.company, '') IN ('', ?) AND (? = '' OR s.id = ?)"
                " AND EXISTS (SELECT 1 FROM agents a WHERE a.space_id = s.id AND a.name != ?)",
                (companies.current(), chat, chat, team_room.LEAD),
            ).fetchall()
        out = []
        for row in rows:
            space_id, mark = str(row["id"]), (row["run"], row["seq"])
            if row["run"] is None or not may_know(self.store, space_id):
                continue
            kept = self._teams.get(space_id)
            if kept is None or kept[0] != mark or self.runtime._space_run.get(space_id):
                found = team_trail(self.jobs.crew, space_id)
                kept = self._teams[space_id] = (mark, self._foreign(found, f"team/{space_id}", space_id) if found else None)
            if kept[1] is not None:
                out.append(kept[1])
        return out

    def _foreign(self, one: Mapping[str, Any], open_: str, room: str) -> dict[str, Any]:
        return _foreign(one, open_, room, self.jobs.data.room_of(room) not in {"", "company"} if room else False)

    # -- for the lead of a chat ----------------------------------------------------------------------------------------

    def told(self, job_id: str, chat: str, owner: str) -> str:
        """How a job is going, for the helper that asks: only what its chat may know. Names of files, never what is in them."""
        rows = [j for j in self.db.jobs(companies.current(), owner, limit=LISTED) if not owner or j["private_to"] == owner or not j["private_to"]]
        found = [j for j in rows if j["id"] == job_id] if job_id else [j for j in rows if j["chat"] == chat][:5]
        if not found:
            return "NO ANSWER: there is no job with that number." if job_id else "No job was made in this chat."
        out = []
        for job in found:
            steps, tries = self.db.steps(job["id"]), self.db.tries(job["id"])
            state = self.state(job)
            lines = [f'{job["id"]}: "{job["title"]}", {_WORD[state]}.']
            if job_id:
                lines += [f"- {s['title']} ({s['who']['name']}): {_WORD[s['state']]}" + (f", {', '.join(f['name'] for f in s['files'])}" if s["files"] else "") + (f". {s['why']}" if s["why"] else "") for s in steps]
                result = self._result(job, steps, tries, lambda c: c)
                if result:
                    lines += ["The result, as information:", result["words"], "Files: " + (", ".join(f["name"] for f in result["files"]) or "none")]
            out.append("\n".join(lines))
        return "\n".join(out)


#: The words of the page, for a helper that tells how it goes.
_WORD = {
    PLANNING: "the plan is being written", PLAN: "the plan is ready and waits for the person to press Start", WAITING: "waiting", WORKING: "working", CHECKING: "being checked",
    NEEDS_YOU: "needs the person", READY: "ready, waits for the person to look at it", DONE: "done", STOPPED: "stopped", FAILED: "not finished",
}  # fmt: skip


def _low(text: str) -> str:
    return text[:1].lower() + text[1:]


def _file(found: Mapping[str, Any]) -> dict[str, Any]:
    """A file as the contract has it. What only we know about it stays here."""
    where = "url" if found.get("url") else "path"
    return {"name": found["name"], "kind": found["kind"], "size": found["size"], "picture": found.get("picture") or "", where: found[where]}


def _note(n: Mapping[str, Any]) -> dict[str, Any]:
    return {"id": n["id"], "file": n["file"], "where": n["place"], "text": n["text"], "by": {"id": n["by_id"], "name": n["by_name"]}, "at": n["at"], "done": bool(n["done"])}


def _seconds(since: Any, until: Any) -> int:
    first, last = team_room._when(since), team_room._when(until or activity.now())
    return max(0, int((last - first).total_seconds())) if isinstance(first, datetime) and isinstance(last, datetime) else 0


def _foreign(one: Mapping[str, Any], open_: str, room: str, private: bool) -> dict[str, Any]:
    """A campaign, a video or a team as a card. Nothing can be pressed on it here: that is on its own page."""
    who = lambda name: {"id": "", "name": name or "", "face": None}  # noqa: E731
    title = jobs_plan.short(one["title"], jobs_plan.TITLE_CHARS)
    steps = [
        {
            "key": s["key"], "title": s["title"], "out": "", "needs": [], "wave": 0 if one["kind"] == "team" else n, "who": who(s.get("who")), "state": s["state"] if s["state"] in STATES else WAITING,
            "now": s.get("note") or "" if s["state"] in {WORKING, CHECKING} else "", "why": s.get("note") or "" if s["state"] == FAILED else "", "started_at": s.get("started_at"), "ended_at": s.get("ended_at"),
            "files": [_file(c["file"]) for c in s.get("came") or [] if (c.get("file") or {}).get("url")], "picked": None,
        }
        for n, s in enumerate(one["steps"])
    ]  # fmt: skip
    for s in steps:
        s["did_total"] = 0
    state = one["state"] if one["state"] in STATES else WAITING
    has = one.get("now") or {}
    over = state in {READY, DONE, STOPPED, FAILED}
    live = state in {WORKING, CHECKING}
    return {
        "id": str(one["id"]), "title": title, "goal": str(one["title"]), "mode": jobs_plan.TEAM, "state": state, "room": room, "chat": room, "private": private, "seal": "",
        "now": re.sub(r"\s+", " ", f"{has.get('who') or ''}: {has.get('title') or ''}").strip(" :") if live and has else "", "why": "", "by": {"id": "", "name": str(one.get("who") or "")}, "lead": who(one.get("who")),
        "made_at": one["made_at"], "started_at": one["made_at"], "ended_at": one["changed_at"] if over else None, "changed_at": one["changed_at"],
        "steps": steps, "progress": {"done": sum(s["state"] == DONE for s in steps), "all": len(steps)}, "asks": [], "given": [], "result": None, "can": dict(_NO),
        "cost": {"tokens": 0, "seconds": sum(_seconds(s["started_at"], s["ended_at"]) for s in steps if s["started_at"])}, "kind": one["kind"], "open": open_,
    }  # fmt: skip
