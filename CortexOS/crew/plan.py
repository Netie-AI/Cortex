"""The arithmetic of a plan: when each task can start, must start, and how far it can slip.

The precedence diagram method, whole: a task is a box, a link joins two boxes and is one of
FS, SS, FF or SF with a lag (or a lead, when it is below zero) in working days. Pure functions
over plain values: no clock, no database, no model.

Time is counted in working days. ``Calendar.index(day)`` is the number of working days before
that day, so weekends and holidays take no room at all, and a lag never counts them. A task that
starts at ``s`` and takes ``d`` days ends at ``s + d``: its last day is ``day(s + d - 1)``. With
ends counted this way each link is one line, with no "+ 1" to forget:

    FS  start(b)  >= finish(a) + lag        SS  start(b)  >= start(a) + lag
    FF  finish(b) >= finish(a) + lag        SF  finish(b) >= start(a) + lag

A task is worked without a break, so its start and its finish can slip by the same amount.
"Must finish by" does not move a task: it takes float away, below zero when it cannot be met.
"""

from __future__ import annotations

import heapq
from bisect import bisect_left
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date

LINK_TYPES = ("FS", "SS", "FF", "SF")
MAX_DAYS = 3650
MAX_LAG = 3650
FIRST, LAST = date(1990, 1, 1), date(2199, 12, 31)
_ORIGIN = date(1990, 1, 1).toordinal()  # a Monday


class PlanError(ValueError):
    """The plan cannot be worked out. The text is plain words for the person."""


class PlanLoop(PlanError):
    def __init__(self, ids: Sequence[str], names: Mapping[str, str]) -> None:
        self.ids = list(ids)
        said = [f"{names.get(i) or i} ({i})" for i in ids]
        super().__init__(f"These tasks would wait for each other in a loop: {', then '.join(said)}, then {said[0]} again.")


# -- working days ----------------------------------------------------------------


class Calendar:
    """Which days are worked. ``workdays`` are 0 for Monday to 6 for Sunday."""

    def __init__(
        self,
        workdays: Iterable[int] = (0, 1, 2, 3, 4),
        holidays: Iterable[date] = (),
        worked: Iterable[date] = (),
    ) -> None:
        self.workdays = frozenset(workdays)
        if not self.workdays or not self.workdays <= set(range(7)):
            raise PlanError("Please choose at least one working day of the week.")
        self.holidays = frozenset(holidays)
        self.worked = frozenset(worked) - self.holidays
        self._before = [sum(1 for w in self.workdays if w < k) for k in range(7)]
        self._off = sorted(d.toordinal() for d in self.holidays if d.weekday() in self.workdays)
        self._on = sorted(d.toordinal() for d in self.worked if d.weekday() not in self.workdays)
        self._days: dict[int, date] = {}

    def works(self, day: date) -> bool:
        return day not in self.holidays and (day.weekday() in self.workdays or day in self.worked)

    def _count(self, ordinal: int) -> int:
        weeks, rest = divmod(ordinal - _ORIGIN, 7)
        plain = weeks * len(self.workdays) + self._before[rest]
        return plain - bisect_left(self._off, ordinal) + bisect_left(self._on, ordinal)

    def index(self, day: date) -> int:
        """Working days before ``day``. A day off has the number of the next working day."""
        if not FIRST <= day <= LAST:
            raise PlanError(f"The plan can only hold dates from {FIRST.year} to {LAST.year}.")
        return self._count(day.toordinal())

    def end_index(self, day: date) -> int:
        """Where a task ends when ``day`` is the last day it may use."""
        return self.index(day) + (1 if self.works(day) else 0)

    def day(self, index: int) -> date:
        """The working day with this number."""
        kept = self._days.get(index)
        if kept is not None:
            return kept
        low, high = FIRST.toordinal(), LAST.toordinal()
        if not 0 <= index < self._count(high):
            raise PlanError(f"The plan runs outside the years {FIRST.year} to {LAST.year}. Check the days and the lags.")
        while low < high:  # the last day with no more than ``index`` working days before it
            middle = (low + high + 1) // 2
            if self._count(middle) <= index:
                low = middle
            else:
                high = middle - 1
        self._days[index] = found = date.fromordinal(low)
        return found


# -- the network -------------------------------------------------------------------


@dataclass(frozen=True)
class Activity:
    id: str
    name: str
    days: int = 1
    not_before: date | None = None
    finish_by: date | None = None
    #: tasks of one group share a start and are measured against that group's own finish
    group: str = ""


@dataclass(frozen=True)
class Link:
    pred: str
    succ: str
    type: str = "FS"
    lag: int = 0


@dataclass(frozen=True)
class Timed:
    """Where one task lies. All in working-day numbers; the finish is the end, not the last day."""

    es: int
    ef: int
    ls: int
    lf: int
    total_float: int
    free_float: int
    critical: bool
    #: a milestone is told on the day the work before it ends, else on the day it opens
    at_end: bool = False
    #: what holds the early start: links, the date "not before", or the start of the plan
    held_by: tuple[Link, ...] = ()
    held_by_date: bool = False


@dataclass
class Plan:
    calendar: Calendar
    activities: dict[str, Activity]
    links: list[Link]
    timed: dict[str, Timed]
    order: list[str]
    start: dict[str, int]
    finish: dict[str, int]
    slack: dict[Link, int] = field(default_factory=dict)

    def dates(self, task_id: str, late: bool = False) -> tuple[date, date]:
        """First and last day of a task. For a milestone both are its one day."""
        t = self.timed[task_id]
        start, end = (t.ls, t.lf) if late else (t.es, t.ef)
        if start == end:
            one = self.calendar.day(start - 1 if t.at_end else start)
            return one, one
        return self.calendar.day(start), self.calendar.day(end - 1)

    def finish_day(self, ids: Iterable[str] | None = None) -> date | None:
        """The last day of the work in ``ids`` (all of it when left out)."""
        wanted = list(self.timed if ids is None else ids)
        return max((self.dates(i)[1] for i in wanted), default=None)

    def driving(self, link: Link) -> bool:
        return self.slack[link] == 0

    def critical_link(self, link: Link) -> bool:
        return self.driving(link) and self.timed[link.pred].critical and self.timed[link.succ].critical

    def path(self, ids: Iterable[str] | None = None) -> list[str]:
        """One unbroken chain that holds the finish, first task first."""
        wanted = set(self.timed if ids is None else ids)
        ends = [i for i in self.order if i in wanted and self.timed[i].critical]
        if not ends:
            return []
        into: dict[str, list[str]] = {}
        for link in self.links:
            if self.critical_link(link):
                into.setdefault(link.succ, []).append(link.pred)
        at = max(reversed(ends), key=lambda i: self.timed[i].ef)
        chain = [at]
        while into.get(at):
            at = min(into[at], key=lambda i: (self.timed[i].es, i))
            chain.append(at)
        return chain[::-1]


def order(ids: Iterable[str], links: Iterable[Link], names: Mapping[str, str] | None = None) -> list[str]:
    """Every task after all it waits for. A loop is refused with the tasks in it."""
    ids = list(ids)
    place = {i: n for n, i in enumerate(ids)}
    after: dict[str, list[str]] = {i: [] for i in ids}
    waits = dict.fromkeys(ids, 0)
    for link in links:
        after[link.pred].append(link.succ)
        waits[link.succ] += 1
    ready = [place[i] for i in ids if not waits[i]]
    out: list[str] = []
    while ready:
        at = ids[heapq.heappop(ready)]
        out.append(at)
        for succ in after[at]:
            waits[succ] -= 1
            if not waits[succ]:
                heapq.heappush(ready, place[succ])
    if len(out) == len(ids):
        return out
    left = {i for i in ids if waits[i]}
    before = {succ: pred for pred in ids if pred in left for succ in after[pred]}
    # Each task left over waits for another one left over, so walking back must come round.
    at, seen = min(left, key=place.__getitem__), []
    while at not in seen:
        seen.append(at)
        at = before[at]
    raise PlanLoop(seen[seen.index(at) :][::-1], names or {})


def _start_from(link: Link, pred_start: int, pred_days: int, succ_days: int) -> int:
    """The earliest start ``link`` allows."""
    if link.type == "FS":
        return pred_start + pred_days + link.lag
    if link.type == "SS":
        return pred_start + link.lag
    if link.type == "FF":
        return pred_start + pred_days + link.lag - succ_days
    return pred_start + link.lag - succ_days


def schedule(
    activities: Iterable[Activity],
    links: Iterable[Link],
    calendar: Calendar,
    starts: Mapping[str, date],
) -> Plan:
    """Forward pass, backward pass, floats. ``starts`` holds the start day of each group.

    No task starts before its group's start, also when a lead would allow it. A task with
    nothing after it may slip until its group's own finish.
    """
    todo = {a.id: a for a in activities}
    links = list(dict.fromkeys(links))
    for a in todo.values():
        if not 0 <= a.days <= MAX_DAYS:
            raise PlanError(f"{a.name} ({a.id}) needs a number of days from 0 to {MAX_DAYS}.")
    for link in links:
        if link.type not in LINK_TYPES or abs(link.lag) > MAX_LAG:
            raise PlanError(f"The link from {link.pred} to {link.succ} is not one we can work out.")
        if link.pred not in todo or link.succ not in todo:
            raise PlanError(f"The link from {link.pred} to {link.succ} points at a task that is not in the plan.")
    line = order(todo, links, {a.id: a.name for a in todo.values()})
    into: dict[str, list[Link]] = {i: [] for i in todo}
    out: dict[str, list[Link]] = {i: [] for i in todo}
    for link in links:
        into[link.succ].append(link)
        out[link.pred].append(link)

    start = {g: calendar.index(d) for g, d in starts.items()}
    es: dict[str, int] = {}
    own: dict[str, int] = {}
    for i in line:
        a = todo[i]
        own[i] = start[a.group]
        if a.not_before is not None:
            own[i] = max(own[i], calendar.index(a.not_before))
        es[i] = max([own[i], *(_start_from(k, es[k.pred], todo[k.pred].days, a.days) for k in into[i])])

    finish: dict[str, int] = {}
    for i, a in todo.items():
        finish[a.group] = max(finish.get(a.group, start[a.group]), es[i] + a.days)

    ls: dict[str, int] = {}
    slack: dict[Link, int] = {}
    timed: dict[str, Timed] = {}
    for i in reversed(line):
        a = todo[i]
        end = finish[a.group]
        if a.finish_by is not None:
            end = min(end, calendar.end_index(a.finish_by))
        late = [end - a.days]
        for k in out[i]:
            # How much later this task could start before the link pushes the next one.
            slack[k] = es[k.succ] - _start_from(k, es[i], a.days, todo[k.succ].days)
            late.append(es[i] + slack[k] + ls[k.succ] - es[k.succ])
        ls[i] = min(late)
    for i in line:
        a = todo[i]
        held = tuple(k for k in into[i] if slack[k] == 0 and es[i] > own[i])
        # Also bounded by the finish: after an SS link this task may itself be the last to end.
        free = min([finish[a.group] - es[i] - a.days, *(slack[k] for k in out[i])])
        total = ls[i] - es[i]
        timed[i] = Timed(
            es=es[i], ef=es[i] + a.days, ls=ls[i], lf=ls[i] + a.days,
            total_float=total, free_float=free, critical=total <= 0,
            at_end=a.days == 0 and es[i] > own[i],
            held_by=held, held_by_date=a.not_before is not None and es[i] == own[i] > start[a.group],
        )  # fmt: skip
    return Plan(calendar, todo, links, timed, line, start, finish, slack)


# -- what a change does --------------------------------------------------------------


def say_day(day: date, beside: date | None = None) -> str:
    """14 Jan, with the year when the other date has another one."""
    text = f"{day.day} {day:%b}"
    return text if beside is None or beside.year == day.year else f"{text} {day.year}"


def some(count: int, one: str) -> str:
    return f"{count} {one}" if count == 1 else f"{count} {one}s"


def compare(before: Plan, after: Plan, ids: Iterable[str] | None = None) -> dict[str, object]:
    """What changed between two plans of the same work, first in one plain sentence.

    ``ids`` narrows the finish to the work on the page. Every moved task is listed, also
    outside it: a change must not reach other work unseen.
    """
    scope = None if ids is None else set(ids)

    def last(plan: Plan) -> date | None:
        return plan.finish_day([i for i in plan.timed if scope is None or i in scope])

    old, new = last(before), last(after)
    moved = []
    for i in after.order:
        if i not in before.timed:
            continue
        (s0, f0), (s1, f1) = before.dates(i), after.dates(i)
        if (s0, f0) != (s1, f1):
            moved.append(
                {
                    "id": i, "name": after.activities[i].name,
                    "start_before": s0.isoformat(), "start_after": s1.isoformat(),
                    "finish_before": f0.isoformat(), "finish_after": f1.isoformat(),
                    "days": after.timed[i].ef - before.timed[i].ef,
                }
            )  # fmt: skip

    def late(plan: Plan) -> set[str]:
        limits = {i: a.finish_by for i, a in plan.activities.items() if a.finish_by}
        return {i for i, day in limits.items() if plan.timed[i].ef > plan.calendar.end_index(day)}

    if old and new and old != new:
        sentence = f"This moves the finish from {say_day(old, new)} to {say_day(new, old)}."
    elif new:
        sentence = f"The finish stays on {say_day(new)}."
    else:
        sentence = "There is nothing in the plan yet."
    broken = sorted(late(after) - late(before))
    more = []
    if moved:
        more.append(f"{some(len(moved), 'task')} {'moves' if len(moved) == 1 else 'move'}.")
    for i in broken[:2]:
        limit = after.activities[i].finish_by
        if limit:
            more.append(f"{after.activities[i].name} would miss its date, {say_day(limit)}.")
    if len(broken) > 2:
        more.append(f"{len(broken) - 2} more would miss their date.")
    hot = {i for i, t in after.timed.items() if t.critical}
    was = {i for i, t in before.timed.items() if t.critical}
    return {
        "sentence": sentence,
        "more": " ".join(more),
        "finish_before": old.isoformat() if old else None,
        "finish_after": new.isoformat() if new else None,
        "moved": moved,
        "now_critical": sorted((hot - was) & set(before.timed)),
        "no_longer_critical": sorted((was - hot) & set(after.timed)),
        "misses_date": broken,
    }
