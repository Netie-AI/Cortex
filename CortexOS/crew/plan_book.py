"""The company's plan: the tasks of the record, timed by ``plan.py``.

There is no second list of work. A plan is worked out from the tasks each time it is read, all
projects at once, so the same task has the same dates on every page. A project's page is a
view of that one result, with the linked tasks of other projects shown beside it.

Nothing here changes a date by itself. A change is tried first (``what_if``), and kept only
when a person says so. A helper can only leave a proposal: it names plan fields and
nothing else, every change in it is listed from the record itself, and a yes counts only for
the list that was shown (``seen``).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime
from typing import Any

from CortexOS.crew import activity, company, plan, plan_files, secret_mask
from CortexOS.crew.company import CompanyError

log = logging.getLogger(__name__)

MAX_CHANGES = 2000
MAX_HOLIDAYS = 400
MAX_BASELINES = 30
MAX_WAITING = 20
#: The fields a plan change may carry. ``owner`` and ``title`` are for tasks that are new.
CHANGE_FIELDS = frozenset({"days", "start_on", "due_on", "milestone", "links", "progress", "title", "owner", "project_id"})
ADD_FIELDS = CHANGE_FIELDS | {"due_time", "steps", "detail", "priority", "status", "account_id", "deal_id", "source"}
#: What a helper may put in ``plan_propose``. Who does it, how far it is and what it is called are not the plan's.
HELPER_CHANGE = frozenset({"days", "start_on", "due_on", "milestone", "links"})
HELPER_ADD = HELPER_CHANGE | {"title"}
#: Task fields that a helper can also reach through ``save_record`` and ``add_task``, and that can move the plan.
MOVERS = frozenset({"blocked_by", "project_id", "due_on"})
_STATES = {"todo": "to do", "doing": "doing", "waiting": "waiting", "done": "done"}
_LABELS = {
    "title": "Name", "project_id": "Project", "days": "Days", "milestone": "Milestone", "start_on": "Not before", "due_on": "Must finish by", "due_time": "At",
    "links": "Waits for", "owner": "Who", "status": "State", "progress": "Done", "priority": "Priority", "detail": "Detail",
    "account_id": "Customer", "deal_id": "Deal", "source": "Written by",
}  # fmt: skip


def _today() -> date:
    from CortexOS.crew import bots

    return datetime.now(bots.zone(bots.DEFAULT_TZ)).date()


def _date(value: Any, what: str) -> date:
    day = date.fromisoformat(company._day(value, what))
    if not plan.FIRST <= day <= plan.LAST:
        raise CompanyError(f"{what} must be between {plan.FIRST.year} and {plan.LAST.year}.")
    return day


class PlanBook:
    """``store`` may be ``company.live``: then it follows the company that is open."""

    def __init__(self, store: Any, today: Callable[[], date] = _today) -> None:
        self.store = store
        self.today = today

    # -- settings ------------------------------------------------------------

    def _setting(self, name: str) -> Any:
        rows = self.store._all("SELECT value FROM plan_settings WHERE name = ?", (name,))
        return json.loads(rows[0]["value"]) if rows else None

    def _keep_setting(self, name: str, value: Any) -> None:
        self.store._db.execute(
            "INSERT INTO plan_settings VALUES (?, ?) ON CONFLICT (name) DO UPDATE SET value = excluded.value",
            (name, json.dumps(value)),
        )

    def calendar_rows(self) -> dict[str, Any]:
        kept = self._setting("calendar") or {}
        return {"workdays": kept.get("workdays", [0, 1, 2, 3, 4]), "holidays": kept.get("holidays", []), "worked": kept.get("worked", [])}

    @staticmethod
    def _calendar(rows: Mapping[str, Any]) -> plan.Calendar:
        return plan.Calendar(
            rows["workdays"],
            [date.fromisoformat(h["on"]) for h in rows["holidays"]],
            [date.fromisoformat(h["on"]) for h in rows["worked"]],
        )

    def _checked_calendar(self, given: Mapping[str, Any]) -> dict[str, Any]:
        out = self.calendar_rows()
        unknown = set(given) - set(out)
        if unknown:
            raise CompanyError(f"There is no field named {sorted(unknown)[0][:60]!r} here.")
        if "workdays" in given:
            days = given["workdays"]
            if not isinstance(days, list) or not days or any(isinstance(d, bool) or d not in range(7) for d in days):
                raise CompanyError("Please choose at least one working day of the week.")
            out["workdays"] = sorted(set(days))
        for name in ("holidays", "worked"):
            if name not in given:
                continue
            rows = given[name]
            if not isinstance(rows, list) or len(rows) > MAX_HOLIDAYS or not all(isinstance(r, Mapping) for r in rows):
                raise CompanyError(f"'{name}' must be a list of up to {MAX_HOLIDAYS} days.")
            by_day = {_date(r.get("on"), "A day").isoformat(): company._text(r.get("name") or "", "The name of a day", 80) for r in rows}
            out[name] = [{"on": on, "name": by_day[on]} for on in sorted(by_day)]
        return out

    def set_calendar(self, given: Mapping[str, Any], who: str) -> dict[str, Any]:
        rows = self._checked_calendar(given)
        with self.store._change():
            self._keep_setting("calendar", rows)
        self._log(who, "plan.calendar", "working days")
        return rows

    def set_start(self, project_id: str, start: Any, who: str) -> None:
        scope = self._project(project_id)
        day = _date(start, "The start of the plan").isoformat()
        with self.store._change():
            self._keep_setting(f"start:{scope}", day)
        self._log(who, "plan.start", scope or "work without a project")

    def _log(self, who: str, action: str, subject: str, detail: Mapping[str, Any] | None = None) -> None:
        try:
            self.store.activity.record(who, action, subject, "ok", dict(detail or {}))
        except (activity.ActivityError, sqlite3.Error) as exc:
            log.warning("activity line for %s was not written: %s", action, exc)

    def _project(self, project_id: Any) -> str:
        if project_id in (None, ""):
            return ""
        return str(self.store.get("projects", project_id)["id"])

    # -- reading the work -------------------------------------------------------

    def _rows(self) -> tuple[dict[str, dict[str, Any]], dict[str, str], set[str]]:
        """Tasks by id, project names by id, and the ids of tasks that were deleted."""
        store = self.store
        with store._lock:
            links = store._links_of_all()
            tasks, gone = {}, set()
            for r in store._all("SELECT * FROM tasks ORDER BY num"):
                if r["deleted_at"]:
                    gone.add(r["id"])
                    continue
                row = {k: r[k] for k in r.keys() if k != "num"}
                row["milestone"] = bool(row["milestone"])
                row["links"] = links.get(r["id"], [])
                tasks[r["id"]] = row
            names = {r["id"]: r["title"] for r in store._all("SELECT id, title FROM projects WHERE deleted_at IS NULL ORDER BY num")}
        return tasks, names, gone

    @staticmethod
    def _planned(tasks: Mapping[str, Mapping[str, Any]]) -> set[str]:
        """A task is in the plan when it has a project, a length, a date to start, or a link."""
        waited = {k["task"] for t in tasks.values() for k in t["links"]}
        return {
            i for i, t in tasks.items()
            if t["project_id"] or t["days"] is not None or t["start_on"] or t["links"] or i in waited
        }  # fmt: skip

    def _work(
        self,
        tasks: Mapping[str, Mapping[str, Any]],
        calendar: plan.Calendar,
        starts: Mapping[str, date],
        today: date,
    ) -> plan.Plan:
        inside = self._planned(tasks)
        acts, links, first = [], [], {}
        for i in inside:
            t = tasks[i]
            group = t["project_id"] or ""
            begin = date.fromisoformat(t["start_on"]) if t["start_on"] else None
            if begin and (group not in first or begin < first[group]):
                first[group] = begin
            acts.append(
                plan.Activity(
                    i, t["title"], 0 if t["milestone"] else 1 if t["days"] is None else t["days"],
                    begin, date.fromisoformat(t["due_on"]) if t["due_on"] else None, group,
                )
            )  # fmt: skip
            links += [plan.Link(k["task"], i, k["type"], k["lag"]) for k in t["links"] if k["task"] in inside]
        acts.sort(key=lambda a: int(a.id[2:]) if a.id[2:].isdigit() else 10**12)
        groups = {a.group for a in acts} | {""}
        return plan.schedule(acts, links, calendar, {g: starts.get(g) or first.get(g) or today for g in groups})

    def _starts(self) -> dict[str, date]:
        rows = self.store._all("SELECT name, value FROM plan_settings WHERE name LIKE 'start:%'")
        return {r["name"][6:]: date.fromisoformat(json.loads(r["value"])) for r in rows}

    # -- one page --------------------------------------------------------------------

    def view(self, project_id: Any = "", baseline: int | None = None) -> dict[str, Any]:
        """The plan of one project, or of all work when no project is given."""
        scope = self._project(project_id)
        with self.store._lock:
            tasks, names, gone = self._rows()
            calendar = self.calendar_rows()
            starts = self._starts()
            made = self._work(tasks, self._calendar(calendar), starts, self.today())
            out = self._page(scope, tasks, names, gone, made, calendar)
            out["start_chosen"] = scope in starts
            out["baselines"] = self.baselines(scope)
            out["baseline"] = self._baseline(baseline, scope) if baseline else None
            out["proposals"] = [p for p in self.proposals("waiting") if not scope or p["project_id"] in {"", scope}]
        return out

    def _scope(self, scope: str, tasks: Mapping[str, Mapping[str, Any]], made: plan.Plan) -> list[str]:
        return [i for i in made.order if not scope or tasks[i]["project_id"] == scope]

    def _page(
        self,
        scope: str,
        tasks: Mapping[str, Mapping[str, Any]],
        names: Mapping[str, str],
        gone: set[str],
        made: plan.Plan,
        calendar: dict[str, Any],
    ) -> dict[str, Any]:
        today = self.today()
        mine = self._scope(scope, tasks, made)
        inside = set(mine)
        beside = {k.pred for k in made.links if k.succ in inside} | {k.succ for k in made.links if k.pred in inside}
        shown = [i for i in made.order if i in inside or i in beside]
        shown.sort(key=lambda i: (made.timed[i].es, made.timed[i].ef))  # equal ones stay in network order
        into: dict[str, list[plan.Link]] = {}
        for k in made.links:
            into.setdefault(k.succ, []).append(k)
        rows = []
        for i in shown:
            t, a, row = made.timed[i], made.activities[i], tasks[i]
            start, finish = made.dates(i)
            late_start, late_finish = made.dates(i, late=True)
            progress = 100 if row["status"] == "done" else row["progress"] or 0
            rows.append(
                {
                    "id": i, "version": row["version"], "name": row["title"], "status": row["status"], "owner": row["owner"],
                    "project_id": row["project_id"], "outside": i not in inside,
                    "days": a.days, "guessed": row["days"] is None and not row["milestone"], "milestone": row["milestone"],
                    "start_on": row["start_on"], "due_on": row["due_on"], "progress": progress, "links": row["links"],
                    "start": start.isoformat(), "finish": finish.isoformat(),
                    "late_start": late_start.isoformat(), "late_finish": late_finish.isoformat(),
                    "total_float": t.total_float, "free_float": t.free_float, "critical": t.critical, "at_end": t.at_end,
                    "late": progress < 100 and finish < today, "should_have_begun": progress == 0 and row["status"] == "todo" and start <= today <= finish,
                    "misses_date": bool(a.finish_by and t.ef > made.calendar.end_index(a.finish_by)),
                    "why": self._why(made, i),
                }
            )  # fmt: skip
        problems = [
            f"{t['title']} ({i}) waits for {k['task']}, which was deleted. The plan leaves that link out."
            for i, t in tasks.items()
            for k in t["links"]
            if k["task"] in gone and (i in inside)
        ]
        finish = made.finish_day(mine)
        first = min((made.dates(i)[0] for i in mine), default=None)
        begin = made.calendar.day(made.start.get(scope, made.start[""]))
        return {
            "project_id": scope,
            "project": names.get(scope, ""),
            "projects": [{"id": i, "title": n} for i, n in names.items()],
            "today": today.isoformat(),
            "start": begin.isoformat(),
            "first": first.isoformat() if first else None,
            "finish": finish.isoformat() if finish else None,
            "calendar": calendar,
            "tasks": rows,
            "links": [
                {
                    "pred": k.pred, "succ": k.succ, "type": k.type, "lag": k.lag,
                    "slack": made.slack[k], "critical": made.critical_link(k),
                }
                for k in made.links
                if k.pred in inside or k.succ in inside
            ],
            "path": made.path(mine),
            "not_planned": len(tasks) - len(made.timed) if not scope else 0,
            "problems": problems,
        }  # fmt: skip

    @staticmethod
    def _why(made: plan.Plan, i: str) -> str:
        """What holds the start, in one plain sentence."""
        t = made.timed[i]
        if t.held_by_date:
            return "Starts on its own date, 'not before'."
        if not t.held_by:
            return "Starts with the plan. Nothing holds it."
        said = []
        for k in t.held_by[:3]:
            name = made.activities[k.pred].name
            gap = f" plus {plan.some(k.lag, 'day')}" if k.lag > 0 else f" less {plan.some(-k.lag, 'day')}" if k.lag < 0 else ""
            said.append(
                {
                    "FS": f"starts when {name} is finished{gap}",
                    "SS": f"starts when {name} has started{gap}",
                    "FF": f"finishes when {name} is finished{gap}",
                    "SF": f"finishes when {name} has started{gap}",
                }[k.type]
            )
        text = ", and ".join(said) + "."
        return text[0].upper() + text[1:]

    # -- trying and keeping a change -----------------------------------------------------

    def _checked_change(self, change: Any, allowed: frozenset[str]) -> dict[str, Any]:
        if not isinstance(change, Mapping):
            raise CompanyError("Each change must be one JSON object.")
        extra = set(change) - allowed - {"id", "version", "key"}
        if extra:
            raise CompanyError(f"{sorted(map(str, extra))[0][:60]!r} cannot be changed here. Use: {', '.join(sorted(allowed))}.")
        return {k: v for k, v in change.items() if k in allowed}

    def _try(self, changes: Any, adds: Any) -> tuple[Any, ...]:
        """The work as it would be. Nothing is written."""
        store = self.store
        changes, adds = changes or [], adds or []
        if not isinstance(changes, list) or not isinstance(adds, list) or len(changes) + len(adds) > MAX_CHANGES:
            raise CompanyError(f"Please send up to {MAX_CHANGES} changes as a list.")
        tasks, names, gone = self._rows()
        after = {i: dict(t) for i, t in tasks.items()}
        made: dict[str, str] = {}
        blank = {n: f.default for n, f in company.KINDS["tasks"].items()}
        for n, add in enumerate(adds):
            fields = self._checked_change(add, ADD_FIELDS)
            key = str(add.get("key") or f"new{n + 1}")
            if key in made:
                raise CompanyError(f"Two new tasks share the key {key[:40]!r}.")
            made[key] = f"+-{n + 1}"
            links = fields.pop("links", None)
            fields = company._settle(None, store._checked("tasks", fields))
            if not fields.get("title"):
                raise CompanyError("Please give each new task a name ('title').")
            if fields.get("project_id"):
                self._project(fields["project_id"])
            after[made[key]] = {**blank, "blocked_by": [], **fields, "id": made[key], "version": 0, "links": links or []}

        def links_of(rid: str, given: Any) -> list[dict[str, Any]]:
            if not isinstance(given, (list, tuple)) or not all(isinstance(k, Mapping) for k in given):
                raise CompanyError("'links' must be a list of links.")
            back = {f"T-{10**11 + n}": new for n, new in enumerate(made.values())}
            there = {new: stand for stand, new in back.items()}
            rows = company._links([{**k, "task": there.get(made.get(str(k.get("task")), ""), k.get("task"))} for k in given], "'links'")
            for k in rows:
                k["task"] = back.get(k["task"], k["task"])
                if k["task"] not in after:
                    raise CompanyError(f"There is no task {k['task']}.")
                if k["task"] == rid:
                    raise CompanyError(f"{after[rid]['title']} cannot wait for itself.")
            return rows

        for rid in made.values():
            after[rid]["links"] = links_of(rid, after[rid]["links"])
        for change in changes:
            fields = self._checked_change(change, CHANGE_FIELDS)
            rid = company._record_id(change.get("id"), "tasks")
            if rid not in after:
                raise CompanyError(f"There is no task {rid}.", code=404)
            if change.get("version") is not None:
                store._same_version(store.get("tasks", rid), company._version(change["version"]))
            links = links_of(rid, fields.pop("links")) if "links" in fields else None
            settled = company._settle(after[rid], store._checked("tasks", fields))
            after[rid].update(settled)
            if links is not None:
                after[rid]["links"] = links
        return tasks, after, names, gone, made

    def what_if(
        self,
        project_id: Any = "",
        changes: Any = None,
        adds: Any = None,
        start: Any = None,
        calendar: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """What the plan becomes, and in plain words what moves. Nothing is kept."""
        scope = self._project(project_id)
        today = self.today()
        with self.store._lock:
            tasks, after, names, gone, made = self._try(changes, adds)
            starts, rows = self._starts(), self.calendar_rows()
            before = self._work(tasks, self._calendar(rows), starts, today)
            # The start stands still while a change is tried, also when nobody chose one yet.
            fixed = {g: before.calendar.day(n) for g, n in before.start.items()} | starts
            if start not in (None, ""):
                fixed[scope] = _date(start, "The start of the plan")
            new_rows = self._checked_calendar(calendar) if calendar else rows
            planned = self._work(after, self._calendar(new_rows), fixed, today)
        page = self._page(scope, after, names, gone, planned, new_rows)
        ids = {i for i in {**before.timed, **planned.timed} if not scope or after[i]["project_id"] == scope}
        return {"plan": page, "diff": plan.compare(before, planned, ids), "made": made}

    def keep(
        self, who: str, project_id: Any = "", changes: Any = None, adds: Any = None, start: Any = None, action: str = "update"
    ) -> dict[str, Any]:
        """Write a change that was tried. A task somebody changed meanwhile refuses all of it."""
        for change in changes if isinstance(changes, (list, tuple)) else [changes] if changes else []:
            if not isinstance(change, Mapping) or change.get("version") is None:
                raise CompanyError("Please send 'version' with each change, the number on the task you saw.")
        scope = self._project(project_id)
        tried = self.what_if(project_id, changes, adds, start)  # refuses loops and bad values in the same words
        done = self.store.change_tasks(changes or [], adds or [], who, action) if changes or adds else {"history_ids": [], "ids": [], "made": {}}
        if start not in (None, "") or scope not in self._starts():
            # From now on the plan does not drift with the calendar.
            self.set_start(scope, tried["plan"]["start"], who)
        return {**done, "diff": tried["diff"]}

    # -- baselines: the plan as it was, to compare against --------------------------------

    def baselines(self, scope: str) -> list[dict[str, Any]]:
        rows = self.store._all("SELECT id, name, made_at, made_by FROM plan_baselines WHERE project_id = ? ORDER BY id DESC", (scope,))
        return [dict(r) for r in rows]

    def _baseline(self, baseline_id: Any, scope: str) -> dict[str, Any]:
        rows = self.store._all("SELECT * FROM plan_baselines WHERE id = ? AND project_id = ?", (int(baseline_id), scope))
        if not rows:
            raise CompanyError("That kept plan is not here any more.", code=404)
        r = rows[0]
        return {"id": r["id"], "name": r["name"], "made_at": r["made_at"], **json.loads(r["body"])}

    def keep_baseline(self, project_id: Any, name: Any, who: str) -> dict[str, Any]:
        scope = self._project(project_id)
        page = self.view(scope)
        mine = [t for t in page["tasks"] if not t["outside"]]
        if not mine:
            raise CompanyError("There is nothing in this plan to keep yet.")
        if len(page["baselines"]) >= MAX_BASELINES:
            raise CompanyError(f"There are already {MAX_BASELINES} kept plans here. Delete one first.")
        label = secret_mask.kept(company._text(name or f"Plan of {self.today().isoformat()}", "The name", 80))
        body = {"finish": page["finish"], "tasks": {t["id"]: [t["start"], t["finish"]] for t in mine}}
        with self.store._change():
            cursor = self.store._db.execute(
                "INSERT INTO plan_baselines (project_id, name, made_at, made_by, body) VALUES (?, ?, ?, ?, ?)",
                (scope, label, activity.now(), company._who(who), json.dumps(body)),
            )
        self._log(who, "plan.baseline", scope or "all work", {"tasks": len(mine)})
        return self._baseline(cursor.lastrowid, scope)

    def drop_baseline(self, baseline_id: int, who: str) -> dict[str, Any]:
        with self.store._change():
            gone = self.store._db.execute("DELETE FROM plan_baselines WHERE id = ?", (int(baseline_id),)).rowcount
        if not gone:
            raise CompanyError("That kept plan is not here any more.", code=404)
        self._log(who, "plan.baseline_deleted", str(baseline_id))
        return {"ok": True}

    # -- proposals: from a helper, or read from a file ----------------------------------------

    def _propose(self, who: str, scope: str, kind: str, title: str, why: str, changes: list[Any], adds: list[Any], **more: Any) -> int:
        body = secret_mask.kept({"kind": kind, "title": title, "why": why, "changes": changes, "adds": adds, **more})
        with self.store._change():
            waiting = self.store._all("SELECT COUNT(*) AS n FROM plan_proposals WHERE status = 'waiting'")[0]["n"]
            if waiting >= MAX_WAITING:
                raise CompanyError(f"{waiting} plan proposals are already waiting for an answer. Those come first.")
            cursor = self.store._db.execute(
                "INSERT INTO plan_proposals (project_id, made_at, made_by, status, body) VALUES (?, ?, ?, 'waiting', ?)",
                (scope, activity.now(), company._who(who), json.dumps(body)),
            )
        self._log(who, "plan.proposed", scope or "all work", {"changed": len(changes), "new": len(adds), "from": kind})
        return int(cursor.lastrowid or 0)

    def propose(self, who: str, project_id: Any, title: Any, why: Any, changes: Any, adds: Any) -> dict[str, Any]:
        """A helper's idea, with plan fields only. Anything else in it refuses all of it, by name."""
        for rows, allowed, what in ((changes, HELPER_CHANGE, "a task"), (adds, HELPER_ADD, "a new task")):
            for row in rows if isinstance(rows, list) else []:
                extra = sorted(str(k) for k, v in row.items() if k not in allowed | {"id", "key", "version"} and v is not None) if isinstance(row, Mapping) else []
                if extra:
                    raise CompanyError(f"{extra[0][:60]!r} of {what} cannot be proposed. A proposal may hold only: {', '.join(sorted(allowed))}.")
        return self._leave(who, project_id, title, why, changes, adds)

    def _leave(self, who: str, project_id: Any, title: Any, why: Any, changes: Any, adds: Any) -> dict[str, Any]:
        """Leave a proposal. It is tried once, so a wrong one is refused now and not in front of the person."""
        scope = self._project(project_id)
        changes, adds = list(changes or []), list(adds or [])
        if not changes and not adds:
            raise CompanyError("Please give 'changes' or 'adds'.")
        if len(changes) + len(adds) > 200:
            raise CompanyError("Please propose at most 200 changes at once.")
        adds = [{**a, "project_id": a.get("project_id") or scope or None} if isinstance(a, Mapping) else a for a in adds]
        tried = self.what_if(scope, changes, adds)
        pinned = [{**c, "id": company._record_id(c["id"], "tasks"), "version": self.store.get("tasks", c["id"])["version"]} for c in changes]
        label = company._text(title or "A change to the plan", "The title", 120)
        number = self._propose(who, scope, "helper", label, company._text(why or "", "The reason", 1000, lines=True), pinned, adds)
        return {"proposal_id": number, "diff": tried["diff"]}

    # -- a helper's edit of the record that would move the plan ---------------------------------

    def _moves(self, changes: list[Any], adds: list[Any]) -> bool:
        """Whether this touches what the plan already says: a date, a finish, a link, a deadline, or the project of planned work."""
        today = self.today()
        with self.store._lock:
            tasks, after, _names, _gone, _made = self._try(changes, adds)
            calendar, starts = self._calendar(self.calendar_rows()), self._starts()
            old, new = self._work(tasks, calendar, starts, today), self._work(after, calendar, starts, today)
        for i in old.timed:
            if i not in new.timed or old.dates(i) != new.dates(i) or any(tasks[i][k] != after[i][k] for k in ("links", "due_on", "project_id")):
                return True
        ends = [{g: work.finish_day([i for i, a in work.activities.items() if a.group == g]) for g in {a.group for a in work.activities.values()}} for work in (old, new)]
        return any(day != ends[1].get(group) for group, day in ends[0].items())

    def hold(self, who: str, record_id: Any, version: Any, fields: Mapping[str, Any]) -> dict[str, Any] | None:
        """A helper's ``save_record`` or ``add_task``. None: it leaves the plan alone and may be saved as it is.

        Otherwise the part that moves the plan becomes a proposal, and the rest of the edit is saved.
        """
        store = self.store
        if not MOVERS & set(fields):
            return None
        checked = store._checked("tasks", fields)
        try:
            if record_id is None:
                new = company._settle(None, checked)
                add = {"key": "new", **{k: v for k, v in new.items() if k != "blocked_by"}}
                if not self._moves([], [add]):
                    return None
                got = self._leave(who, new.get("project_id"), "A new task", "", [], [add])
                return self._held(got, {}, sorted(new))
            row = store.get("tasks", record_id)
            store._same_version(row, company._version(version))
            part = {k: v for k, v in checked.items() if k in MOVERS and (set(v or ()) != set(row[k] or ()) if k == "blocked_by" else v != row[k])}
            if "blocked_by" in part:
                part["links"] = company._settle(row, {"blocked_by": part.pop("blocked_by")})["links"]
            if not part or not self._moves([{"id": row["id"], **part}], []):
                return None
            scope = row["project_id"] or part.get("project_id") or ""
            self.what_if(scope, [{"id": row["id"], **part}], [])  # a refusal comes before anything is saved
            rest = {k: v for k, v in checked.items() if k not in MOVERS}
            saved = {"saved": store.update("tasks", row["id"], rest, row["version"], who)} if rest else {}
            got = self._leave(who, scope, f"A change to {row['title']}"[:120], "", [{"id": row["id"], **part}], [])
        except plan.PlanError as exc:
            raise CompanyError(str(exc)) from exc
        return self._held(got, saved, sorted(MOVERS & set(checked)))

    @staticmethod
    def _held(got: Mapping[str, Any], saved: Mapping[str, Any], fields: list[str]) -> dict[str, Any]:
        return {
            **saved, "not_saved": fields, "proposal_id": got["proposal_id"],
            "state": "This would change the plan, so it waits for the person's yes on the Plan page. That part was not saved.",
            "what_it_would_do": f"{got['diff']['sentence']} {got['diff']['more']}".strip(),
        }  # fmt: skip

    def propose_file(self, filename: str, data: bytes, project_id: Any, who: str) -> dict[str, Any]:
        """Read a plan from a file and show what it would change. Nothing is added yet."""
        scope = self._project(project_id)
        got = plan_files.read(filename, data)
        tasks, _names, _gone = self._rows()
        xml = filename.lower().endswith(".xml")
        here: dict[str, dict[str, Any]] = {}
        for row in got.rows:
            known = tasks.get(row.task_id or f"T-{row.no}" if xml or row.task_id else "")
            # Project keeps our number as its own; with the same name it is the same task.
            if known and (known["project_id"] or "") == scope and (not xml or known["title"] == row.name):
                here[row.no] = known
            elif row.task_id:
                got.problems.append(f"{row.name[:60]}: {row.task_id} is not a task of this plan, so it is read as a new one.")
        at = {row.no: here[row.no]["id"] if row.no in here else f"row{row.no}" for row in got.rows}
        changes, adds, same = [], [], 0
        for row in got.rows:
            fields: dict[str, Any] = {
                "title": row.name, "milestone": row.milestone, "start_on": row.start_on, "due_on": row.due_on,
                "links": [{"task": at[no], "type": kind, "lag": lag} for no, kind, lag in row.links],
            }  # fmt: skip
            if not row.milestone:
                fields["days"] = row.days
            if row.progress is not None:
                fields["progress"] = row.progress
            if row.owner is not None:
                fields["owner"] = row.owner
            known = here.get(row.no)
            if known is None:
                new = {k: v for k, v in fields.items() if v not in (None, [], False, "")}
                adds.append({"key": at[row.no], **new, "project_id": scope or None, "days": row.days or (0 if row.milestone else 1)})
                continue
            fields = {k: v for k, v in fields.items() if k == "title" or k in got.has}
            now = {**known, "progress": 100 if known["status"] == "done" else known["progress"] or 0}
            fields = {k: v for k, v in fields.items() if (sorted(v, key=str) if k == "links" else v) != (sorted(now[k], key=str) if k == "links" else now[k])}
            if "progress" in fields and not fields["progress"] and not now["progress"]:
                del fields["progress"]
            if known["days"] is None and fields.get("days") == 1 and not known["milestone"]:
                del fields["days"]  # a length nobody gave was written as 1
            if fields:
                changes.append({"id": known["id"], "version": known["version"], **fields})
            else:
                same += 1
        if not changes and not adds:
            return {"proposal": None, "same": same, "problems": got.problems, "left_out": got.left_out}
        start = got.start if xml and scope not in self._starts() and not any(t["project_id"] == (scope or None) for t in tasks.values()) else None
        self.what_if(scope, changes, adds, start)  # a loop in the file is refused here, with its names
        name = company._text(filename.replace("\\", "/").rsplit("/", 1)[-1], "The file name", 120)
        number = self._propose(who, scope, "file", name, "", changes, adds, same=same, problems=got.problems, left_out=got.left_out, start=start)
        return {"proposal": self.proposal(number), "same": same, "problems": got.problems, "left_out": got.left_out}

    @staticmethod
    def _head(r: Mapping[str, Any], body: Mapping[str, Any]) -> dict[str, Any]:
        return {
            **{k: r[k] for k in ("id", "project_id", "made_at", "made_by", "status")},
            **{k: body.get(k) for k in ("kind", "title", "why", "same", "problems", "left_out")},
            "changed": len(body["changes"]), "new": len(body["adds"]),
        }  # fmt: skip

    def proposals(self, status: str = "waiting") -> list[dict[str, Any]]:
        rows = self.store._all("SELECT * FROM plan_proposals WHERE status = ? ORDER BY id DESC LIMIT 50", (status,))
        return [self._head(r, json.loads(r["body"])) for r in rows]

    def _proposal(self, number: int) -> tuple[Any, dict[str, Any]]:
        rows = self.store._all("SELECT * FROM plan_proposals WHERE id = ?", (int(number),))
        if not rows:
            raise CompanyError("That proposal is not here.", code=404)
        return rows[0], json.loads(rows[0]["body"])

    def _names_of(self, kind: str) -> dict[str, str]:
        return {r["id"]: r["title" if kind != "accounts" else "name"] for r in self.store._all(f"SELECT * FROM {kind}")}

    def _lines(self, scope: str, body: Mapping[str, Any], begin: str) -> list[dict[str, Any]]:
        """Every change in a proposal, field by field, read from the record. Never from what the helper wrote about it."""
        tasks, after, _names, _gone, made = self._try(body["changes"], body["adds"])
        known = {k: self._names_of(k) for k in ("projects", "accounts", "deals")}
        blank, today = {n: f.default for n, f in company.KINDS["tasks"].items()}, self.today()

        def say(name: str, value: Any) -> str:
            if name == "links":
                return ", ".join(self._say_link(k, after) for k in value or ())
            if value in (None, "") or (name == "milestone" and not value):
                return ""
            if name in {"start_on", "due_on"}:
                return plan.say_day(date.fromisoformat(value), today)
            if name in {"project_id", "account_id", "deal_id"}:
                return known[{"project_id": "projects", "account_id": "accounts", "deal_id": "deals"}[name]].get(value, value)
            if name in {"owner", "source"}:
                return f"{value[7:]} (helper)" if str(value).startswith("helper:") else "You" if value in {"me", "person"} else str(value)
            return {"milestone": "yes", "status": _STATES.get(str(value), ""), "progress": f"{value}%"}.get(name) or str(value)

        out = []
        starts = self._starts()
        if body.get("start") or scope not in starts:
            was = say("start_on", starts[scope].isoformat()) if scope in starts else ""
            if was != (now := say("start_on", begin)):
                out.append({"id": "", "name": "The plan itself", "new": False, "fields": [{"field": "start", "label": "Starts on", "from": was or "not fixed yet", "to": now}]})
        for change in body["changes"]:
            i = company._record_id(change["id"], "tasks")
            rows = [
                {"field": k, "label": label, "from": say(k, tasks[i][k]) or "nothing", "to": say(k, after[i][k]) or "nothing"}
                for k, label in _LABELS.items()
                if (tasks[i][k] or None) != (after[i][k] or None) or (k == "days" and tasks[i][k] != after[i][k])
            ]
            out.append({"id": i, "name": tasks[i]["title"], "new": False, "fields": rows})
        for i in made.values():
            rows = [{"field": k, "label": label, "from": "", "to": say(k, after[i][k])} for k, label in _LABELS.items() if k != "title" and after[i][k] not in (None, "", [], ()) and after[i][k] != blank[k]]
            if after[i]["days"] is None and not after[i]["milestone"]:
                rows.append({"field": "days", "label": "Days", "from": "", "to": "1, because no length was given"})
            out.append({"id": "", "name": after[i]["title"], "new": True, "fields": rows})
        return out

    @staticmethod
    def _say_link(k: Mapping[str, Any], tasks: Mapping[str, Mapping[str, Any]]) -> str:
        name = tasks[k["task"]]["title"] if k["task"] in tasks else "a deleted task"
        ref = "new" if k["task"].startswith("+") else k["task"]
        how = {"FS": "its finish", "SS": "its start", "FF": "its finish, to finish", "SF": "its start, to finish"}[k["type"]]
        gap = f" plus {plan.some(k['lag'], 'day')}" if k["lag"] > 0 else f" less {plan.some(-k['lag'], 'day')}" if k["lag"] < 0 else ""
        return f"{name} ({ref}), {how}{gap}"

    def proposal(self, number: int) -> dict[str, Any]:
        """With what it would do to the plan as it is today, or why it no longer fits.

        ``lines`` is every change. ``seen`` stands for all that is shown: a yes must bring it back.
        """
        with self.store._lock:
            row, body = self._proposal(number)
            out = {**self._head(row, body), "changes": body["changes"], "adds": body["adds"], "plan": None, "diff": None, "refused": "", "lines": [], "seen": ""}
            if row["status"] == "waiting":
                try:
                    out |= {k: v for k, v in self.what_if(row["project_id"], body["changes"], body["adds"], body.get("start")).items() if k != "made"}
                    out["lines"] = self._lines(row["project_id"], body, out["plan"]["start"])
                    touched = {str(c["id"]): self.store.get("tasks", c["id"])["version"] for c in body["changes"]}
                    shown = json.dumps([row["id"], body, touched, out["lines"], out["diff"]], sort_keys=True, default=str)
                    out["seen"] = hashlib.sha256(shown.encode("utf-8", "replace")).hexdigest()[:32]
                except (CompanyError, plan.PlanError) as exc:
                    out["refused"] = str(exc)
        return out

    def answer(self, number: int, yes: bool, who: str, seen: Any = "") -> dict[str, Any]:
        """Only a person's route calls this. No tool reaches it. A yes is for what was shown, and for nothing else."""
        with self.store._lock:
            row, body = self._proposal(number)
            if yes and row["status"] == "waiting":
                now = self.proposal(number)
                if now["refused"]:
                    raise CompanyError(f"This proposal no longer fits. {now['refused']}", code=409)
                if not isinstance(seen, str) or not seen:
                    raise CompanyError("Look at what the proposal changes first, then say yes to that ('seen').")
                if not hmac.compare_digest(seen.encode(), now["seen"].encode()):
                    raise CompanyError("The plan changed after this was shown, so nothing was added. This is what it would do now.", code=409)
            return self._answered(row, body, yes, who)

    def _answered(self, row: Any, body: Mapping[str, Any], yes: bool, who: str) -> dict[str, Any]:
        with self.store._change():
            taken = self.store._db.execute(
                "UPDATE plan_proposals SET status = ? WHERE id = ? AND status = 'waiting'", ("accepted" if yes else "refused", row["id"])
            ).rowcount
        if not taken:
            raise CompanyError("This proposal was already answered.", code=409)
        done: dict[str, Any] = {"history_ids": []}
        if yes:
            try:
                done = self.keep(who, row["project_id"], body["changes"], body["adds"], body.get("start"))
            except BaseException:
                with self.store._change():
                    self.store._db.execute("UPDATE plan_proposals SET status = 'waiting' WHERE id = ?", (row["id"],))
                raise
        self._log(who, "plan.accepted" if yes else "plan.refused", f"proposal {row['id']}")
        return {"ok": True, **done}

    # -- out -------------------------------------------------------------------------------------

    def export(self, project_id: Any, form: str) -> tuple[bytes, str, str]:
        """(bytes, file name, media type)."""
        page = self.view(project_id)
        name = page["project"] or "Plan"
        safe = "".join(c if c.isascii() and (c.isalnum() or c in " -_") else " " for c in name)
        stem = " ".join(safe.split())[:60] or "Plan"
        if form == "csv":
            return plan_files.write_csv(page), f"{stem}.csv", "text/csv; charset=utf-8"
        if form == "xlsx":
            return plan_files.write_xlsx(page), f"{stem}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if form == "xml":
            return plan_files.write_mspdi(page, self._calendar(page["calendar"]), name), f"{stem}.xml", "application/xml"
        raise CompanyError("A plan can be saved as xlsx, csv or xml.")


# -- tools for helpers ------------------------------------------------------------------------------

_S = {"type": "string"}
_LINKS = {
    "type": "array",
    "description": "All links of the task, not only the new ones: what it waits for.",
    "items": {
        "type": "object",
        "properties": {"task": _S, "type": {"type": "string", "enum": list(plan.LINK_TYPES)}, "lag": {"type": "integer", "description": "Working days; below zero is a lead."}},
        "required": ["task"],
    },
}  # fmt: skip
_FIELDS = {
    "title": _S, "days": {"type": "integer", "minimum": 0, "maximum": plan.MAX_DAYS}, "start_on": {"type": "string", "description": "Not before, YYYY-MM-DD"},
    "due_on": {"type": "string", "description": "Must finish by, YYYY-MM-DD"}, "milestone": {"type": "boolean"}, "links": _LINKS,
}  # fmt: skip

TOOLS: list[dict[str, Any]] = [
    company._spec(
        "plan_read",
        "Read the plan: when each task starts and finishes, how far it can slip (float), what holds the finish (the "
        "critical path), and what is late. Dates are worked out from days and links, never typed.",
        [],
        project={"type": "string", "description": "A project id such as J-3, or its exact name. Empty for all work."},
        only={"type": "string", "enum": ["all", "critical", "late"]},
    ),
    company._spec(
        "plan_propose",
        "Propose a change to the plan: other days, dates or links, or new tasks. Nothing changes until the person accepts "
        "it on the Plan page. You get back what it would move. Read the plan first. A link in 'adds' may name another "
        "new task by its key.",
        ["why"],
        project=_S,
        title={"type": "string", "description": "A few words"},
        why={"type": "string", "description": "Why, in one or two plain sentences"},
        changes={"type": "array", "items": {"type": "object", "properties": {"id": _S, **_FIELDS}, "required": ["id"]}},
        adds={"type": "array", "items": {"type": "object", "properties": {"key": _S, **_FIELDS}, "required": ["key", "title"]}},
    ),
]
TOOL_NAMES = frozenset(t["function"]["name"] for t in TOOLS)


def run_tool(name: str, args: Any, who: str) -> str:
    """Run one helper tool. ``who`` is the helper's name. A refusal starts with ``DENIED:``."""
    from CortexOS.crew import bots

    if not bots.customer_mode() or name not in TOOL_NAMES:
        return f"DENIED: there is no tool named {str(name)[:60]!r} here"
    args = args if isinstance(args, Mapping) else {}
    book = PlanBook(company.default_store())
    try:
        scope = _named_project(book, args.get("project"))
        if name == "plan_read":
            return company._marked(_told(book.view(scope), str(args.get("only") or "all")))
        label = company._who(who)
        helper = label if label.startswith("helper:") else f"helper:{label}"[:80]
        got = book.propose(helper, scope, args.get("title"), args.get("why"), args.get("changes"), args.get("adds"))
        diff = got["diff"]
        return company._marked(
            {
                "proposal_id": got["proposal_id"],
                "state": "waiting for the person on the Plan page. Nothing has changed yet.",
                "what_it_would_do": f"{diff['sentence']} {diff['more']}".strip(),
                "moves": diff["moved"],
            }
        )
    except (CompanyError, plan.PlanError) as exc:
        return f"DENIED: {exc}"
    except sqlite3.Error as exc:
        log.warning("plan tool %s failed: %s", name, exc)
        return "DENIED: the plan could not be used just now"


def _named_project(book: PlanBook, wanted: Any) -> str:
    text = company._text(wanted or "", "The project", 200)
    if not text or company.re.fullmatch(r"[Jj]-[0-9]+", text):
        return book._project(text)
    rows = book.store._all("SELECT id, title FROM projects WHERE deleted_at IS NULL")
    same = [r["id"] for r in rows if company.name_key(r["title"]) == company.name_key(text)]
    if len(same) != 1:
        raise CompanyError("There is no project with exactly that name." if not same else f"More than one project has that name: {', '.join(same)}.")
    return str(same[0])


def _told(page: Mapping[str, Any], only: str) -> dict[str, Any]:
    """The plan as a helper reads it: short rows, late work first, then by start."""
    tasks: Iterable[Mapping[str, Any]] = [t for t in page["tasks"] if not t["outside"]]
    whole = list(tasks)
    if only == "critical":
        tasks = [t for t in whole if t["critical"]]
    elif only == "late":
        tasks = [t for t in whole if t["late"] or t["misses_date"]]
    return {
        "project": page["project"] or "all work",
        "today": page["today"],
        "starts": page["first"],
        "finishes": page["finish"],
        "tasks_in_plan": len(whole),
        "critical_path": page["path"],
        "problems": page["problems"],
        "tasks": [
            {
                "id": t["id"], "name": t["name"], "days": t["days"], "start": t["start"], "finish": t["finish"],
                "can_slip_days": t["total_float"], "waits_for": ", ".join(plan_files.say_link(k["task"], k["type"], k["lag"]) for k in t["links"]),
                "owner": t["owner"], "progress": t["progress"], "late": t["late"] or None, "must_finish_by": t["due_on"],
                "misses_its_date": t["misses_date"] or None, "length_not_given": t["guessed"] or None,
            }
            for t in sorted(tasks, key=lambda t: (not t["late"], t["start"]))
        ],
    }  # fmt: skip
