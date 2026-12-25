"""The plan's arithmetic: worked examples with known answers, and a second, slow method."""

from __future__ import annotations

import random
from datetime import date, timedelta

import pytest

from CortexOS.crew import plan
from CortexOS.crew.plan import Activity, Calendar, Link, schedule

EVERY = Calendar(range(7))
WEEK = Calendar()
MON = date(2027, 1, 4)


def _run(days: dict[str, int], links: str, calendar: Calendar = EVERY, start: date = MON, **more: Activity) -> plan.Plan:
    acts = [more.get(i) or Activity(i, i, n) for i, n in days.items()]
    made = []
    for text in links.split():
        pred, kind, succ = text.split(":")
        made.append(Link(pred, succ, kind[:2], int(kind[2:] or 0)))
    return schedule(acts, made, calendar, {"": start})


def _table(p: plan.Plan) -> dict[str, tuple[int, int, int, int, int, int]]:
    """ES, EF, LS, LF as day numbers from 0 (EF and LF are ends), then total and free float."""
    z = p.start[""]
    return {i: (t.es - z, t.ef - z, t.ls - z, t.lf - z, t.total_float, t.free_float) for i, t in p.timed.items()}


# -- worked by hand ----------------------------------------------------------------


def test_example_1_finish_to_start_two_ways_through() -> None:
    p = _run({"A": 3, "B": 5, "C": 2, "D": 4}, "A:FS:B A:FS:C B:FS:D C:FS:D")
    assert _table(p) == {"A": (0, 3, 0, 3, 0, 0), "B": (3, 8, 3, 8, 0, 0), "C": (3, 5, 6, 8, 3, 3), "D": (8, 12, 8, 12, 0, 0)}
    assert p.path() == ["A", "B", "D"]
    assert p.dates("D") == (date(2027, 1, 12), date(2027, 1, 15))


def test_example_2_every_kind_of_link_with_lags_and_a_lead() -> None:
    # A 0-5. B: SS+2 starts 2, ends 8. C: FF+3 ends 8, starts 4. D: SF+9 ends 9, starts 6.
    # E: after B less 1 day 7, after C 8, after D+1 10, so 10-14.
    p = _run({"A": 5, "B": 6, "C": 4, "D": 3, "E": 4}, "A:SS2:B A:FF3:C A:SF9:D B:FS-1:E C:FS:E D:FS1:E")
    assert _table(p) == {
        "A": (0, 5, 0, 5, 0, 0),
        "B": (2, 8, 5, 11, 3, 3),
        "C": (4, 8, 6, 10, 2, 2),
        "D": (6, 9, 6, 9, 0, 0),
        "E": (10, 14, 10, 14, 0, 0),
    }
    assert p.path() == ["A", "D", "E"]


def test_example_3_total_float_is_shared_free_float_is_not() -> None:
    p = _run({"A": 2, "B": 3, "C": 4, "D": 10, "E": 1}, "A:FS:B B:FS:C A:FS:D C:FS:E D:FS:E")
    assert _table(p)["B"] == (2, 5, 5, 8, 3, 0)
    assert _table(p)["C"] == (5, 9, 8, 12, 3, 3)
    assert _table(p)["E"] == (12, 13, 12, 13, 0, 0)


def test_example_4_must_finish_by_takes_float_below_zero_and_moves_nothing() -> None:
    late = Activity("B", "B", 5, finish_by=date(2027, 1, 9))  # the end of day 6
    p = _run({"A": 3, "B": 5, "C": 2}, "A:FS:B B:FS:C", B=late)
    assert _table(p) == {"A": (0, 3, -2, 1, -2, 0), "B": (3, 8, 1, 6, -2, 0), "C": (8, 10, 8, 10, 0, 0)}
    assert all(t.critical for t in p.timed.values())


def test_example_5_not_before_and_a_milestone() -> None:
    held = Activity("B", "B", 2, not_before=date(2027, 1, 11))
    p = _run({"A": 3, "B": 2, "M": 0, "C": 1}, "A:FS:B B:FS:M M:FS:C", B=held)
    assert _table(p) == {"A": (0, 3, 4, 7, 4, 4), "B": (7, 9, 7, 9, 0, 0), "M": (9, 9, 9, 9, 0, 0), "C": (9, 10, 9, 10, 0, 0)}
    assert p.timed["B"].held_by_date and not p.timed["B"].held_by
    assert p.dates("M")[0] == date(2027, 1, 12), "told on the day the work before it ends"
    assert p.dates("C")[0] == date(2027, 1, 13)


def test_example_6_figures_somebody_else_published() -> None:
    # Day numbers from Mosaic Projects, "Schedule Calculations": a 4-day task that follows
    # one ending on day 7 starts on 8 and ends on 11; with a lag of 2 it starts on day 10.
    first = date(2027, 1, 1)
    p = _run({"A": 7, "B": 4}, "A:FS:B", start=first)
    assert [d.day for d in p.dates("B")] == [8, 11]
    assert _run({"A": 7, "B": 4}, "A:FS2:B", start=first).dates("B")[0].day == 10


def test_example_7_a_ladder_two_links_between_the_same_two_tasks() -> None:
    p = _run({"Dig": 10, "Lay": 4}, "Dig:SS2:Lay Dig:FF1:Lay")
    assert _table(p) == {"Dig": (0, 10, 0, 10, 0, 0), "Lay": (7, 11, 7, 11, 0, 0)}


def test_example_8_a_lead_never_starts_work_before_the_plan() -> None:
    assert _table(_run({"A": 1, "B": 2}, "A:FS-5:B"))["B"][:2] == (0, 2)


# -- days that are not worked ---------------------------------------------------------


def test_weekends_and_holidays_take_no_room() -> None:
    cal = Calendar(holidays=[date(2027, 1, 1)])
    p = _run({"A": 3, "B": 2}, "A:FS:B", cal, start=date(2026, 12, 30))
    assert p.dates("A") == (date(2026, 12, 30), date(2027, 1, 4)), "Wed, Thu, then Mon: Fri is a holiday"
    assert p.dates("B") == (date(2027, 1, 5), date(2027, 1, 6))


def test_a_lag_counts_working_days_across_a_weekend_and_a_holiday() -> None:
    thu = date(2027, 1, 7)
    assert _run({"A": 2, "B": 1}, "A:FS1:B", WEEK, start=thu).dates("B")[0] == date(2027, 1, 12), "ends Fri, Mon is the lag"
    cal = Calendar(holidays=[date(2027, 1, 11)])
    assert _run({"A": 2, "B": 1}, "A:FS1:B", cal, start=thu).dates("B")[0] == date(2027, 1, 13)
    assert _run({"A": 5, "B": 2}, "A:FS-2:B", WEEK, start=thu).dates("B") == (date(2027, 1, 12), date(2027, 1, 13))


def test_a_saturday_that_is_worked_counts_and_other_weeks_do_not() -> None:
    cal = Calendar(worked=[date(2027, 1, 9)])
    assert _run({"A": 6}, "", cal).dates("A")[1] == date(2027, 1, 9)
    assert _run({"A": 7}, "", cal).dates("A")[1] == date(2027, 1, 11)


def test_a_date_on_a_day_off_means_the_next_working_day_or_the_one_before() -> None:
    sat = date(2027, 1, 9)
    p = _run({"A": 1}, "", WEEK, A=Activity("A", "A", 1, not_before=sat))
    assert p.dates("A")[0] == date(2027, 1, 11)
    p = _run({"A": 5}, "", WEEK, A=Activity("A", "A", 5, finish_by=sat))
    assert p.timed["A"].total_float == 0


def test_the_calendar_agrees_with_walking_day_by_day() -> None:
    rng = random.Random(7)
    for _ in range(40):
        week = rng.sample(range(7), rng.randint(1, 7))
        near = [MON + timedelta(days=rng.randint(0, 90)) for _ in range(12)]
        cal = Calendar(week, near[:8], near[8:])
        at, n = MON, cal.index(MON)
        for _ in range(120):
            assert cal.index(at) == n
            if cal.works(at):
                assert cal.day(n) == at
                n += 1
            at += timedelta(days=1)


# -- loops, and what a change does -----------------------------------------------------


def test_a_loop_is_refused_with_the_names_in_it() -> None:
    acts = [Activity(i, n, 1) for i, n in {"T-1": "Dig", "T-2": "Pour", "T-3": "Frame", "T-4": "Sweep"}.items()]
    links = [Link("T-1", "T-2"), Link("T-2", "T-3", "SS"), Link("T-3", "T-1", "FF"), Link("T-3", "T-4")]
    with pytest.raises(plan.PlanLoop) as caught:
        schedule(acts, links, WEEK, {"": MON})
    assert sorted(caught.value.ids) == ["T-1", "T-2", "T-3"]
    assert all(n in str(caught.value) for n in ("Dig (T-1)", "Pour (T-2)", "Frame (T-3)"))
    assert "Sweep" not in str(caught.value)
    turn = caught.value.ids
    assert {(turn[k - 1], turn[k]) for k in range(3)} == {("T-1", "T-2"), ("T-2", "T-3"), ("T-3", "T-1")}


def test_a_what_if_says_the_finish_in_plain_words() -> None:
    before = _run({"A": 4, "B": 5, "C": 1}, "A:FS:B", WEEK)
    after = _run({"A": 4, "B": 6, "C": 1}, "A:FS:B", WEEK)
    told = plan.compare(before, after)
    assert told["sentence"] == "This moves the finish from 14 Jan to 15 Jan."
    assert told["more"] == "1 task moves."
    same = plan.compare(before, _run({"A": 4, "B": 5, "C": 2}, "A:FS:B", WEEK))
    assert same["sentence"] == "The finish stays on 14 Jan."
    long = plan.compare(before, _run({"A": 4, "B": 260, "C": 1}, "A:FS:B", WEEK))
    assert long["sentence"] == "This moves the finish from 14 Jan 2027 to 6 Jan 2028."


def test_a_plan_too_long_for_any_calendar_is_refused_in_words() -> None:
    with pytest.raises(plan.PlanError, match="years"):
        p = _run({f"A{n}": 3650 for n in range(30)}, " ".join(f"A{n}:FS:A{n + 1}" for n in range(29)), WEEK)
        p.dates("A29")


# -- the second, slow method --------------------------------------------------------------


class Slow:
    """Works on real dates, one day at a time. Shares no code with ``schedule``.

    Early dates: every task sits at the start; while any rule is broken, the task that breaks
    it moves one day later. Total float: hold one task back a day more and more until the
    finish moves. Free float: the same, until any other task moves.
    """

    def __init__(self, days: dict[str, int], links: list[tuple[str, str, str, int]], off: set[date], first: date) -> None:
        self.days, self.links = days, links
        self.line = []  # the working days, in order
        at = first
        while len(self.line) < 400:
            if at.weekday() < 5 and at not in off:
                self.line.append(at)
            at += timedelta(days=1)

    def settle(self, floor: dict[str, int]) -> dict[str, int]:
        at = dict(floor)
        moved = True
        while moved:
            moved = False
            for pred, succ, kind, lag in self.links:
                edge = at[pred] + (self.days[pred] if kind[0] == "F" else 0) + lag
                while at[succ] + (self.days[succ] if kind[1] == "F" else 0) < edge:
                    at[succ] += 1
                    moved = True
        return at

    def finish(self, at: dict[str, int]) -> int:
        return max(at[i] + self.days[i] for i in at)

    def answers(self, floor: dict[str, int]) -> dict[str, tuple[int, int, int]]:
        early = self.settle(floor)
        end = self.finish(early)
        out = {}
        for i in early:
            free = total = None
            slip = 0
            while total is None:
                slip += 1
                now = self.settle({**floor, i: early[i] + slip})
                others = any(now[k] != early[k] for k in now if k != i)
                if free is None and (others or self.finish(now) > end):
                    free = slip - 1
                if self.finish(now) > end:
                    total = slip - 1
            out[i] = (early[i], total, free)
        return out


def test_300_random_networks_agree_with_the_slow_method() -> None:
    rng = random.Random(20261222)
    kinds = {k: 0 for k in plan.LINK_TYPES}
    floats = leads = 0
    for _ in range(300):
        ids = [f"T{n}" for n in range(rng.randint(2, 14))]
        days = {i: rng.choice([0, 1, 1, 2, 3, 4, 5, 8]) for i in ids}
        links = []
        for b in range(1, len(ids)):
            for a in rng.sample(range(b), min(b, rng.randint(0, 3))):
                kind = rng.choice(plan.LINK_TYPES)
                links.append((ids[a], ids[b], kind, rng.randint(-3, 5)))
                kinds[kind] += 1
                leads += links[-1][3] < 0
        off = {MON + timedelta(days=rng.randint(0, 60)) for _ in range(rng.randint(0, 6))}
        slow = Slow(days, links, off, MON)
        held = {i: rng.randint(0, 12) for i in ids if rng.random() < 0.2}
        acts = [Activity(i, i, days[i], not_before=slow.line[held[i]] if i in held else None) for i in ids]
        shuffled = acts[:]
        rng.shuffle(shuffled)
        fast = schedule(shuffled, [Link(*k) for k in links], Calendar(holidays=off), {"": MON})
        want = slow.answers({i: held.get(i, 0) for i in ids})
        zero = fast.start[""]
        assert {i: (t.es - zero, t.total_float, t.free_float) for i, t in fast.timed.items()} == want
        for i in ids:
            start, end = fast.dates(i)
            if days[i]:
                assert start == slow.line[want[i][0]] and end == slow.line[want[i][0] + days[i] - 1]
            assert fast.timed[i].free_float <= fast.timed[i].total_float
            floats += want[i][1] > 0
        chain = fast.path()
        assert chain and all(fast.timed[i].total_float == 0 for i in chain)
        assert fast.timed[chain[-1]].ef == fast.finish[""]
    assert min(kinds.values()) > 100 and floats > 100 and leads > 100, "the networks must be worth comparing"


def _latest(i: str, days: dict[str, int], links: list[Link], end: dict[str, int]) -> int:
    best = end[i] - days[i]
    for k in links:
        if k.pred == i:
            step = (days[i] if k.type[0] == "F" else 0) + k.lag - (days[k.succ] if k.type[1] == "F" else 0)
            best = min(best, _latest(k.succ, days, links, end) - step)
    return best


def test_must_finish_by_agrees_with_every_path_to_the_end() -> None:
    """Late starts with limits, found by walking every path instead of a backward pass."""
    rng = random.Random(5)
    below = 0
    for _ in range(200):
        ids = [f"T{n}" for n in range(rng.randint(2, 9))]
        days = {i: rng.randint(0, 6) for i in ids}
        links = [Link(ids[a], ids[b], rng.choice(plan.LINK_TYPES), rng.randint(-2, 4)) for b in range(1, len(ids)) for a in range(b) if rng.random() < 0.35]
        limit = {i: rng.randint(1, 25) for i in ids if rng.random() < 0.3}
        acts = [Activity(i, i, days[i], finish_by=MON + timedelta(days=limit[i] - 1) if i in limit else None) for i in ids]
        p = schedule(acts, links, EVERY, {"": MON})
        zero = p.start[""]
        end = p.finish[""] - zero

        want = {i: _latest(i, days, links, {n: min(end, limit.get(n, end)) for n in ids}) for i in ids}
        assert {i: t.ls - zero for i, t in p.timed.items()} == want
        below += any(t.total_float < 0 for t in p.timed.values())
    assert below > 20
