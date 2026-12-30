"""Billing check: what was worked and not billed, what may have to be given back, and what to hold from a subcontractor.

**Pure code.** No model reads a file, chooses a match or works out a figure here. Money is ``Decimal`` from the cell to the screen.

One group is one site, one role, one month. With A the approved hours, L the hours on the invoices and r the agreed rate::

    should have been billed - was billed  =  you can bill  -  you may have to give back  -  billed but not yet approved

and each ringgit stands in one finding only:

* overtime billed as normal hours (check 4) is moved first: those hours count as billed, and only the difference between the
  overtime rate and the normal rate is money;
* what is then left between worked and billed hours is check 1 (worked, not billed) or check 2 (billed more than worked);
* what is left after that, between the amounts on the invoice and the billed hours at the agreed rate, is check 3 (other rate);
* an invoice line that stands twice (check 7) is taken out before all of this.

For a subcontractor: hours beyond the attendance are check 6, a bill that stands twice is taken out first (check 7), and a rate
above the agreed one (check 8) is counted only on the hours that are not already held.
"""

from __future__ import annotations

import difflib
import io
import json
import re
import sqlite3
import threading
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from itertools import pairwise
from pathlib import Path
from typing import Any

from CortexOS.crew import billing_head, billing_lines, billing_read
from CortexOS.crew.billing_head import BASES, WHOLE_MONTH
from CortexOS.crew.billing_read import KINDS, LABEL, MAY, NEEDS, FileError, month_end

ZERO = Decimal(0)
CENT = Decimal("0.01")
CHECKS = {
    1: "Worked, not billed", 2: "Billed more than worked", 3: "Billed at another rate", 4: "Overtime billed as normal", 5: "No agreed rate", 6: "Subcontractor charged more",
    7: "Charged twice", 8: "Subcontractor rate too high", 9: "Hours that cannot be", 10: "Hours not approved", 11: "Worker paid for fewer hours",
    12: "Extra person not billed", 13: "Missed shifts not taken off", 14: "Charged for a post nobody filled", 15: "No invoice at all", 16: "Too much taken off", 17: "Overtime", 18: "Your call: leave", 19: "Penalties not taken off", 20: "Attendance missing or not signed", 21: "The line does not add up", 22: "Another price on some days", 23: "Shifts that were cut short",
}  # fmt: skip
SHEETS = {1: "1 Not billed", 2: "2 Billed too much", 3: "3 Other rate", 4: "4 Overtime", 5: "5 No rate", 6: "6 Sub hours", 7: "7 Twice", 8: "8 Sub rate", 9: "9 Impossible", 10: "10 Not approved", 11: "11 Pay", 12: "12 Extra person", 13: "13 Not taken off", 14: "14 Post not filled", 15: "15 No invoice", 16: "16 Too much off", 17: "17 Overtime", 18: "18 Leave", 19: "19 Penalties", 20: "20 Attendance", 21: "21 Does not add up", 22: "22 Other days", 23: "23 Short shifts"}
BUCKETS = ("bill", "back", "hold")
#: the same check read by the one who pays the bill
PAY_CHECKS = {1: "Billed below the contract", 2: "Billed for guards or cleaners who were not there", 3: "Another price than the contract", 7: "Billed twice", 12: "Extra people, not billed", 13: "Billed for people who were not there", 14: "Billed for a post nobody filled", 15: "No invoice yet", 16: "Taken off too much", 19: "Penalties not taken off"}
PAY_KINDS = {"rates": "Contract price list", "invoices": "Bills you receive"}
#: the same sentence for the one who pays
PAY_WORDS = (
    ("The client was charged", "You were charged"), (" The client may dispute it.", " Ask about it before you pay."), (", the client may ask for it back.", "."), ("the one on your invoice", "the one on the bill"), ("Check that the client agreed to", "Check whether you agreed to"),
    ("Your files hold no invoice line", "Your files hold no bill"), ("Get the approval in writing.", "Check who approved them."), ("Get them approved before you bill them.", "They should not be on a bill yet."), ("has not been billed", "is not on a bill yet"), ("there is no rate file", "there is no contract price list"), ("may have to come off", "may have to come off the bill"),
)  # fmt: skip
SIDES = {"send": "I send these bills to my clients", "pay": "I pay them: guards or cleaners work for me"}
#: the name of the place when no file names one
ONE_PLACE = "Your site"
#: words for a day that is a holiday for everybody. "Amir on holiday" is his leave, and says nothing about the day
_PUBLIC = r"public holidays?|cuti umum|cuti am|hari kelepasan(?: am)?|cny|chinese new year|hari raya\w*|aidil\w+|deepavali|christmas|krismas|merdeka|malaysia day|labour day|hari pekerja"
_PUBLIC_DAY = re.compile(rf"(?i:\b(?:{_PUBLIC})\b)|\bP\.?H\b\.?")
#: on a bill, where the word is about the price
_HOLIDAY = re.compile(rf"(?i:\b(?:{_PUBLIC}|holidays?|rest days?|hari rehat|ph rate|on ph)\b)|\bP\.?H\b\.?")
OWN_WORDS = {"", "own", "own staff", "in house", "inhouse", "direct", "company", "self", "permanent", "-"}


class BillingError(ValueError):
    """One plain sentence for the person."""

    def __init__(self, text: str, code: int = 422) -> None:
        super().__init__(text)
        self.code = code


def missing_file(have: Iterable[str]) -> str:
    gone = [word for kind, word in (("attendance", "attendance"), ("invoices", "invoices")) if kind not in set(have)]
    if not gone:
        return "Choose the columns that are still open."
    return f"The {' file and the '.join(gone)} file {'is' if len(gone) == 1 else 'are'} missing. Add {'it' if len(gone) == 1 else 'them'}, then check again."


def q(x: Decimal) -> Decimal:
    return x.quantize(CENT, ROUND_HALF_UP)


def rm(x: Decimal) -> str:
    x = q(x)
    whole = f"{abs(x):,.2f}"
    return ("-" if x < 0 else "") + "RM " + (whole[:-3] if whole.endswith(".00") else whole)


def hrs(x: Decimal) -> str:
    text = f"{x.normalize():,f}"
    return f"{text} {'hour' if x == 1 else 'hours'}"


def month_of(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def month_name(m: str) -> str:
    return date(int(m[:4]), int(m[5:7]), 1).strftime("%B %Y")


def wording(r: dict[str, Any]) -> str:
    """The words of a line. A day line and a night line with the same figures are two lines."""
    return " ".join(f"{r.get('desc', '')} {r.get('shift', '')}".lower().split())


def when(months: tuple[str, ...]) -> str:
    return " and ".join(month_name(m) for m in months)


def months_between(a: date, b: date) -> list[str]:
    out, y, m = [], a.year, a.month
    while (y, m) <= (b.year, b.month):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


# -- names ----------------------------------------------------------------------

_DROP = {"sdn", "bhd", "pte", "ltd", "plt", "llp", "co", "company", "inc", "m", "s", "berhad", "limited"}


def key(name: str) -> str:
    words = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", name.lower()).split()
    while len(words) > 1 and words[-1] in _DROP:
        words.pop()
    return " ".join(words)


#: where each kind of name stands: (kind of file, field)
_NAMED = {
    "client": (("rates", "client"), ("invoices", "client")), "site": (("rates", "site"), ("attendance", "site"), ("invoices", "site"), ("subs", "site")),
    "role": (("rates", "role"), ("attendance", "role"), ("invoices", "role"), ("subs", "role")), "vendor": (("subs", "vendor"), ("attendance", "employer")),
    "worker": (("attendance", "worker"), ("pay", "worker")),
}  # fmt: skip
NAME_WORD = {"client": "client", "site": "site", "role": "role", "vendor": "subcontractor", "worker": "worker"}


def near(a: str, b: str) -> bool:
    """Two keys that may be one name typed wrongly. "Tower A" and "Tower B" are not: a short word or a number that differs is meant."""
    if a.replace(" ", "") == b.replace(" ", ""):
        return True
    x, y = a.split(), b.split()
    if len(x) != len(y) or re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return False
    differ = [(i, j) for i, j in zip(x, y, strict=True) if i != j]
    return len(differ) == 1 and min(map(len, differ[0])) >= 4 and difflib.SequenceMatcher(None, *differ[0]).ratio() >= 0.8


def proposals(data: dict[str, list[dict[str, Any]]], known: dict[tuple[str, str], str]) -> list[dict[str, Any]]:
    """Names that look like one and are written differently. ``join`` is the tick as it is offered; the person presses.

    Capitals, spaces and "Sdn Bhd" are offered ticked, and so is "Pangsapuri Cempaka Indah" for "Cempaka Indah" when there is only one
    such pair. A likely typing mistake is offered without a tick.
    """
    out: list[dict[str, Any]] = []
    same = {"site": billing_lines.same_place, "role": billing_lines.same_role}
    for kind, places in _NAMED.items():
        seen: Counter[str] = Counter()
        files: dict[str, set[str]] = defaultdict(set)
        order: dict[str, int] = {}
        for rank, (file, field) in enumerate(places):
            for r in data.get(file, ()):
                name = r.get(field)
                if name and name.strip() and not (field == "employer" and name.strip().lower() in OWN_WORDS):
                    seen[name] += 1
                    files[name].add(file)
                    order.setdefault(name, rank)
        groups: dict[str, list[str]] = defaultdict(list)
        for name in seen:
            groups[key(known.get((kind, name), name))].append(name)
        best = lambda n: (order[n], n != " ".join(n.split()), n.isupper() or n.islower(), -seen[n], n)  # noqa: B023, E731
        to: dict[str, str] = {}
        for k, names in groups.items():
            names.sort(key=best)
            to[k] = next((known[kind, n] for n in names if (kind, n) in known), " ".join(names[0].split()))
            if len(names) > 1 and any((kind, n) not in known for n in names):
                out.append({"kind": kind, "names": names, "to": to[k], "join": True, "near": ""})
        if kind == "worker":
            continue
        keys = sorted(groups)
        pairs: list[tuple[str, str, bool]] = []
        for i, a in enumerate(keys):
            for b in keys[i + 1 :]:
                if (kind + "?", f"{a}|{b}") in known:
                    continue
                if kind in same and same[kind](a, b):
                    pairs.append((a, b, True))
                elif near(a, b):
                    pairs.append((a, b, False))
        times = Counter(k for a, b, _ in pairs for k in (a, b))
        lists: dict[str, set[str]] = defaultdict(set)
        for k, names in groups.items():
            for n in names:
                lists[k] |= files[n]
        for a, b, sure in pairs:
            names = sorted(groups[a] + groups[b], key=best)
            # offered ticked only when it can be no other pair, and no single list has both names side by side
            ticked = sure and times[a] == times[b] == 1 and not lists[a] & lists[b]
            out.append({"kind": kind, "names": names, "to": to[a] if best(groups[a][0]) <= best(groups[b][0]) else to[b], "join": ticked, "near": f"{a}|{b}"})
    return out


# -- the checks -------------------------------------------------------------------


def _rows(*recs: Iterable[dict[str, Any]]) -> list[tuple[str, str, int, list[str], list[Any]]]:
    return [src for group in recs for r in group for src in (r["src"], *r.get("also", ()))]


def tidy(data: dict[str, list[dict[str, Any]]], known: dict[tuple[str, str], str]) -> dict[str, list[dict[str, Any]]]:
    """The rows with each name as the person decided it."""
    fields = {kind: [(field, what) for what, places in _NAMED.items() for file, field in places if file == kind] for kind in KINDS}
    cache: dict[tuple[str, str], str] = {}

    def name(what: str, written: str) -> str:
        k = (what, written)
        if k not in cache:
            cache[k] = known.get(k) or " ".join(written.split())
        return cache[k]

    return {kind: [{**r, **{f: name(what, r[f]) for f, what in fields[kind] if f in r}} for r in data.get(kind, ())] for kind in KINDS}


class Run:
    """One pass over the rows. ``known`` maps (kind, written name) to the name it stands for."""

    def __init__(self, data: dict[str, list[dict[str, Any]]], bad: list[dict[str, Any]], known: dict[tuple[str, str], str], *, open_names: Iterable[dict[str, Any]] = (), date_rule: str = "", columns: dict[str, set[str]] | None = None, typed: dict[tuple[str, str], dict[str, Any]] | None = None, basis: dict[str, str] | None = None, deduct: dict[str, Decimal] | None = None, leave: str = "", days: str = "", side: str = "", undated: dict[str, str] | None = None) -> None:
        self.known, self.date_rule = known, date_rule
        self.undated = undated or {}
        self.no_date: dict[str, dict[int, str]] = defaultdict(dict)  # file and sheet: the rows without a date, and the month they were taken for
        self.typed = typed or {}
        self.approval_column = columns is None or "approved" in columns.get("attendance", ())
        self.overtime_column = columns is None or "ot_hours" in columns.get("attendance", ())
        self.open = {(p["kind"], key(n)) for p in open_names for n in p["names"]}
        self.bad = list(bad)
        self.findings: list[dict[str, Any]] = []
        self.outside: list[dict[str, Any]] = []
        self.not_done: list[str] = []
        self.data = tidy(data, known)
        self.leave, self.days, self.pay = leave, days, side == "pay"
        self.tax: list[tuple[str, str, Decimal, bool]] = []
        self.ask_days = False
        self.stops: list[dict[str, Any]] = []
        self.ask_deduct: dict[str, Decimal] = {}
        self.ask_leave = False
        self.have = {kind for kind in KINDS if data.get(kind)}
        if not {"attendance", "invoices"} <= self.have:
            raise BillingError(missing_file(self.have))
        self.months: list[str] = sorted({month_of(r["date"]) for r in self.data["attendance"]})
        busy = Counter(month_of(r["date"]) for r in self.data["attendance"])
        self.main = max(busy, key=lambda m: (busy[m], m))
        self.unchecked: list[dict[str, str]] = []
        self.compared: set[tuple[str, str]] = set()
        self.nights = any(r.get("overnight") for r in self.data["attendance"])
        #: days that the attendance itself calls a holiday
        self.holidays = {r["date"] for r in self.data["attendance"] if _PUBLIC_DAY.search(r.get("note", ""))}
        self._tax_lines()
        self.lines = billing_lines.Placed(self.data, key)
        self.data = self.lines.data
        self._ways(basis or {})
        self._folded()
        sites = {r["site"] for k in ("rates", "attendance", "invoices", "subs") for r in self.data[k] if r.get("site")}
        self.monthly = {s for s, b in self.basis.items() if b in WHOLE_MONTH}
        off = deduct or {}
        self.deduct = {s: off[key(self.real(s))] for s in sites if key(self.real(s)) in off}
        self._strangers()
        self._rates()
        self._shifts()
        self._attendance()
        self._invoices()
        self._subs()
        self._pay()
        self._skipped()
        self._by_month()
        self._signed()
        self._units()
        self._cut_short()
        self._withheld()
        self._sanity()
        self._no_hours()
        self._wrong_client()
        self.not_done = list(dict.fromkeys(self.not_done))
        self.findings.sort(key=lambda f: (-f["money"], f["check"], f["site"], f["role"], f["month"], f["who"]))

    def _tax_lines(self) -> None:
        """A line that is only the tax is set aside and said on its own."""
        kept = []
        for r in self.data["invoices"]:
            if r.get("tax_line"):
                got = self._window(r)
                self.tax.append((r.get("client", ""), got[0][0] if got and got[0] else self.main, r["amount"], False))
            else:
                kept.append(r)
        self.data["invoices"] = kept

    # which line is charged how

    def real(self, site: str) -> str:
        """The building itself: a building with two ways of charging is worked out as two places, "Cempaka Indah, Cleaner" being one."""
        return self.virtual[site][0] if site in self.virtual else site

    def at(self, site: str, role: str = "") -> str:
        return site if site in self.virtual else f"{site}, {role}" if role else site

    def _ways(self, chosen: dict[str, str]) -> None:
        self.virtual: dict[str, tuple[str, str]] = {}
        self.keys: dict[str, list[str]] = {}
        self.basis: dict[str, str] = {}
        split: dict[str, dict[str, str]] = {}
        for site, roles in self.lines.roles.items():
            each = {r: self.lines.key_of(site, r, key) for r in roles}
            ways = {r: chosen.get(k) or chosen.get(key(site)) or "hour" for r, k in each.items()}
            if len(set(ways.values())) == 1:
                self.basis[site], self.keys[site] = next(iter(ways.values())), list(each.values())
                continue
            split[site] = {}
            for r, way in ways.items():
                place = split[site][r] = f"{site}, {r}"
                self.virtual[place], self.basis[place], self.keys[place] = (site, r), way, [each[r]]
        # nobody can say which service these rows are for
        self.blank: Counter[str] = Counter(r["site"] for r in self.data["attendance"] if not r.get("role", "").strip() and len(self.lines.roles.get(r["site"], ())) > 1)
        whole = {s for s, b in self.basis.items() if b in ("post", "fixed")}
        for s in {r["site"] for r in self.data["rates"]} - whole:
            if self.basis.get(s) == "head" and len({r["rate"] for r in self.data["rates"] if r["site"] == s}) == 1:
                whole.add(s)
        for kind in ("invoices", "subs"):
            kept: list[dict[str, Any]] = []
            for x in self.data[kind]:
                if x.get("loose") and x["site"] not in whole:
                    self.lines.no_place(x, kind, x["site"], x["loose"])
                else:
                    kept.append(x)
            self.data[kind] = kept
        if not split:
            return
        for kind in ("rates", "attendance", "invoices", "subs", "penalties"):
            out: list[dict[str, Any]] = []
            for x in self.data[kind]:
                mine = split.get(x["site"])
                if mine is None:
                    out.append(x)
                    continue
                role = x.get("role", "")
                if kind == "penalties":
                    role = next((w for w in mine if self.basis[mine[w]] == "post"), "")
                if role not in mine:
                    if not role.strip():
                        continue  # counted in ``blank``: those places are said not to be checked
                    mine[role] = f"{x['site']}, {role}"
                    self.virtual[mine[role]], self.basis[mine[role]], self.keys[mine[role]] = (x["site"], role), "shift", []
                out.append({**x, "site": mine[role], "role": ""})
            self.data[kind] = out

    def _folded(self) -> None:
        """A price list with a day row and a night row for one service. One price: the two are one line with the guards of both.
        Two prices: two lines, when the attendance and the bills say which shift, and otherwise it is said that they do not."""
        self.gated: dict[tuple[str, str], str] = {}
        groups: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
        for r in self.data["rates"]:
            if self.basis.get(r["site"]) != "post" and r.get("shift", "").strip():
                groups[r["site"], r.get("role", ""), r["from"], r["to"]].append(r)
        gone: set[int] = set()
        merged: dict[int, dict[str, Any]] = {}
        for (site, role, *_), rows in groups.items():
            if len(rows) < 2 or len({" ".join(r["shift"].lower().split()) for r in rows}) < len(rows):
                continue
            if len({(r["rate"], r["deduct"], r["ot_rate"]) for r in rows}) == 1:
                heads = [r["heads"] for r in rows]
                merged[id(rows[0])] = {**rows[0], "heads": sum(heads, ZERO) if all(heads) else None, "also": [r["src"] for r in rows[1:]]}
                gone |= {id(r) for r in rows[1:]}
                continue
            stood = lambda r: billing_lines.shift_said(r.get("shift", "")) or billing_head.shift_of(r.get("shift") or r.get("code"))  # noqa: E731
            its = lambda kind: [r for r in self.data[kind] if r["site"] == site and r.get("role", "") == role]  # noqa: B023, E731
            sides = {id(r): stood(r) for r in rows}
            work = {id(r): stood(r) for r in its("attendance")}
            unsaid = any(not work[id(r)] and r.get("mark", "present") == "present" for r in its("attendance"))
            bills = {id(r): billing_lines.shift_said(f"{r.get('shift', '')} {r.get('desc', '')}") for r in its("invoices")}
            if len(set(sides.values())) < len(rows) or not all(sides.values()) or unsaid or not all(bills.values()):
                who = "price list" if not all(sides.values()) else "attendance" if unsaid else "bill"
                self.gated[site, role] = f"The day price and the night price are different, and the {who} does not say which shift it is."
                continue
            for half, word in (("D", "day shift"), ("N", "night shift")):
                real, label = self.virtual.get(site, (site, role))
                place = f"{real}, {label or 'guards'}, {word}"
                self.virtual[place], self.basis[place], self.keys[place] = (real, f"{label or 'guards'}, {word}"), self.basis[site], self.keys[site]
                for kind, known in (("rates", sides), ("invoices", bills), ("attendance", work)):
                    self.data[kind] = [{**r, "site": place, "role": ""} if known.get(id(r)) == half else r for r in self.data[kind]]
            self.data["attendance"] = [r for r in self.data["attendance"] if r["site"] != site or r.get("role", "") != role]
        self.data["rates"] = [merged.get(id(r), r) for r in self.data["rates"] if id(r) not in gone]

    def _strangers(self) -> None:
        """Names that stand in one kind of file only. They may be another spelling, so nothing is concluded from their absence."""
        there = {k: {self.real(r["site"]) for r in self.data[k] if r.get("site")} for k in ("rates", "attendance", "invoices")}
        self._days_seen: dict[str, set[date]] = {}
        self.only_worked = there["attendance"] - there["rates"] - there["invoices"]
        self.only_billed = there["invoices"] - there["rates"] - there["attendance"]
        told = self.lines
        self.other_roles = {s: [r for r in rs if r not in told.agreed.get(s, ()) and r not in told.billed.get(s, ())] for s, rs in told.seen.items()}

    def doubt(self, site: str, role: str, work: Iterable[Any], lines: Iterable[Any]) -> str:
        """Why the attendance and the bill of this line cannot be set against each other, or nothing."""
        real = self.real(site)
        label = role or (self.virtual[site][1] if site in self.virtual else "")
        if (site, role) in self.gated:
            return self.gated[site, role]
        if self.blank[real] and (label or len(self.lines.agreed.get(real, ())) > 1):
            return f"{self.blank[real]:,} rows of the attendance do not say who is who (guard, cleaner) at this building."
        if not work and (n := sum(v for (s, r), v in self.no_hours.items() if s == site and r in ("", role) or s == site and not role)):
            return f"The attendance has {n:,} {'row' if n == 1 else 'rows'} for this, with marks and no hours, and it is set to be charged per hour. Say below how it is charged."
        if self.pay and work and (days := self.part_only(real, work)):
            return days
        if not work and label and self.other_roles.get(real):
            return f"The attendance has {', '.join(self.other_roles[real])} here and no {label}. Is it the same work under another name?"
        if label and work and not lines and label in self.other_roles.get(real, ()) and (self.pay or site in self.virtual):
            return f"The attendance has {label} here, and no price and no bill does. Is it the same work under another name?"
        apart = lambda s: key(s) == key(real) or ("site?", "|".join(sorted((key(s), key(real))))) in self.known  # noqa: E731 - the person said so
        other = lambda s: self.pay or billing_lines.alike(s, real) and not apart(s)  # noqa: E731
        if not work and (names := [s for s in sorted(self.only_worked) if other(s)]):
            return f"The attendance has nothing under this name, and it has {', '.join(names[:3])}, which is in no other file. Is it the same building?"
        if self.pay and lines and not work:
            here = sum(1 for r in self.everyone if self.real(r["site"]) == real)
            unread = sum(1 for b in self.bad if b["kind"] == "attendance" and self.name("site", b.get("site", "")) == real)
            if unread:
                return f"{unread:,} {'row' if unread == 1 else 'rows'} of the attendance at this building could not be read, so it was not compared. See the rows below."
            if here:
                return f"The attendance has {here:,} {'row' if here == 1 else 'rows'} at this building, and none of somebody at work as {label or 'this service'} in this month."
            return "The attendance has nothing at all for this. A sheet may be missing."
        if not lines and (names := [s for s in sorted(self.only_billed) if other(s)]):
            return f"No bill has this name, and there is a bill for {', '.join(names[:3])}, which is in no other file. Is it the same building?"
        return ""

    def part_only(self, real: str, work: Iterable[dict[str, Any]]) -> str:
        """A roster that stops in the middle of the month, or has a hole of days with no row for anybody, shows nobody away."""
        if real not in self._days_seen:
            self._days_seen[real] = {r["date"] for r in self.data["attendance"] if self.real(r["site"]) == real}
        for month in sorted({month_of(r["date"]) for r in work}):
            first = date(int(month[:4]), int(month[5:]), 1)
            billed = [r for r in self.data["invoices"] if self.real(r["site"]) == real and month in r.get("in", (month,))]
            days = [r["day"].day for r in billed if r.get("day")]
            # a bill for one week, with the day on every line, needs the attendance of that week only
            start, end = (min(days) - 1, max(days) + 1) if days and len(days) == len(billed) else (0, month_end(first).day + 1)
            seen = [start, *sorted(d.day for d in self._days_seen[real] if month_of(d) == month and start < d.day < end), end]
            for a, b in pairwise(seen):
                if b - a > 5:
                    return f"The attendance has no row at all for day {a + 1} to {b - 1} of {month_name(month)} at this building. Add those days to compare."
        return ""

    def stand_in(self, f: dict[str, Any]) -> str:
        """People at the same building under a role that no price list and no bill has, and who may have stood in: "Relief Guard"."""
        mine = billing_lines.role_core(f["role"]) & billing_lines.SERVICES
        for other in self.other_roles.get(f["site"], ()):
            said = billing_lines.role_core(other)
            if other != f["role"] and (said & mine or said & {"relief", "reliever", "replacement", "ganti", "gantian", "supervisor", "penyelia"}):
                return other
        return ""

    def leave_out(self, what: str, why: str, month: str) -> None:
        one = {"what": what, "why": why, "month": month}
        if one not in self.unchecked:
            self.unchecked.append(one)

    def _withheld(self) -> None:
        """While a line of a bill has no place, nobody can say that a service was not billed, or that nothing was taken off."""
        self.unplaced: list[dict[str, Any]] = []
        for u in self.lines.unplaced:
            got = self._window(u["r"])
            month = got[0][0] if got and got[0] else "" if got is None else got[1][0]
            self.unplaced.append({**u, "month": month, "client": u["r"].get("client", ""), "amount": u["r"]["amount"] or ZERO})
        open_ = [u for u in self.unplaced if not u["other"] and u["kind"] == "invoices"]
        if self.pay:  # a row of the bills that could not be read is a line without a place too
            open_ += [{"site": self.name("site", b.get("site", "")), "client": "", "month": "", "amount": sign} for b in self.bad if b["kind"] == "invoices" for sign in (Decimal(1), Decimal(-1))]
        kept = []
        for f in self.findings:
            mine = [u for u in open_ if u["month"] in ("", *f["months"]) and (u["site"] == f["site"] or not u["site"] and (not u["client"] or not f["client"] or key(u["client"]) in key(f["client"]) or u["client"] not in self.known_clients))]
            missing = f["check"] in (1, 12, 15, 17) and f["bucket"] == "bill" and any(u["amount"] > 0 for u in mine)
            credit = f["check"] in (2, 13, 14, 19) and f["bucket"] == "back" and any(u["amount"] < 0 for u in mine)
            if self.pay and f["check"] in (2, 13, 14) and f["bucket"] == "back" and (other := self.stand_in(f)):
                self.leave_out(self.at(f["line"], f["role"] if f["line"] not in self.virtual else ""), f"The attendance also has {other} here, who may have stood in for somebody away. Join the two names to compare.", f["month"])
                continue
            unread = [b for b in self.bad if b["kind"] == "attendance" and self.name("site", b.get("site", "")) in (f["site"], "")]
            if self.pay and unread and f["check"] in (2, 13, 14) and f["bucket"] == "back":
                self.leave_out(self.at(f["line"], f["role"] if f["line"] not in self.virtual else ""), f"{len(unread):,} {'row' if len(unread) == 1 else 'rows'} of the attendance here could not be read, and may show the people who seem to be away. See the rows below.", f["month"])
                continue
            if not (missing or credit):
                kept.append(f)
                continue
            why = "It cannot be said whether all of this was billed, because a line of the bills has no place or could not be read. It may be for this." if missing else "Something was taken off a bill, and it is not clear for what. It may be for this."
            self.leave_out(self.at(f["line"], f["role"] if f["line"] not in self.virtual else ""), why, f["month"])
        self.findings = kept

    def _signed(self) -> None:
        unsigned = sorted({self.real(r["site"]) for r in self.everyone if r.get("unsigned")})
        if not unsigned:
            return
        if not self.pay:
            self.not_done.append(f"The attendance for {', '.join(unsigned)} has a signature line that is empty in this file. Attach the signed copy to your claim.")
            return
        for site in unsigned:
            rows = [r for r in self.everyone if self.real(r["site"]) == site]
            for month in sorted({month_of(r["date"]) for r in rows}):
                self.add(20, (month,), f"{site}, {month_name(month)}: the attendance is not signed. Ask for the signed copy before you pay.", None, "", client=self.client.get(site, "") or " / ".join(sorted({self.client.get(r["site"], "") for r in rows} - {""})), site=site, label="not signed", look=["The signature line in this file is empty."], rows={"Attendance": billing_head.proof([r for r in rows if month_of(r["date"]) == month])[:60]})

    def _shifts(self) -> None:
        """For the checks by hour or shift: only days at work, and a shift counts as one."""
        self.everyone = self.data["attendance"]
        self.no_hours: Counter[tuple[str, str]] = Counter()
        timed = {(r["site"], r.get("role", "")) for r in self.everyone if r.get("mark", "present") == "present" and not r.get("no_hours")}
        kept = []
        for r in self.everyone:
            if r.get("mark", "present") != "present":
                continue
            if self.basis.get(r["site"]) == "shift":
                r = {**r, "hours": Decimal(r.get("shifts", 1))}
            elif r.get("no_hours") and self.basis.get(r["site"]) == "hour" and (r["site"], r.get("role", "")) not in timed:
                self.no_hours[r["site"], r.get("role", "")] += 1  # they were read. It is the way of charging that does not fit
                continue
            elif r.get("no_hours") and self.basis.get(r["site"]) == "hour":
                self.bad.append({"src": r["src"], "why": "It has no number of hours, and this is charged by the hour.", "kind": "attendance", "site": self.real(r["site"])})
                continue
            kept.append(r)
        self.data["attendance"] = kept

    def _by_month(self) -> None:
        """Sites charged per person or a fixed price per month."""
        work: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        seen: set[tuple[Any, ...]] = set()
        for r in self.everyone:
            same = (r["worker"].casefold(), r["date"], r["site"], r.get("role", ""), r.get("mark", "present"), r.get("hours"), r.get("shift", ""))
            if r["site"] in self.monthly and same not in seen:
                seen.add(same)
                work[r["site"], month_of(r["date"])].append(r)
        lines: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for r in self.month_lines:
            if len(r["in"]) + len(r["missing"]) > 1:
                self.outside.append({"src": r["src"], "why": "This line covers more than one month, so it was not compared."})
                continue
            lines[r["site"], r["in"][0]].append(r)
        self.billed_months |= {m for _, m in lines}
        for site, month in sorted(set(work) | set(lines)):
            if why := self.doubt(site, "", work.get((site, month), []), lines.get((site, month), [])):
                self.price_only(site, "", (month,), lines.get((site, month), []), why)
                continue
            billing_head.month_checks(self, site, month, self.basis[site], work.get((site, month), []), lines.get((site, month), []))
        for site, month, vendor, bills in self.month_bills:
            here = work.get((site, month), [])
            billing_head.sub_checks(self, site, month, vendor, [a for a in here if a.get("employer", "") == vendor], bills, here)

    def _no_hours(self) -> None:
        """Marks and no hours at a price by the hour: the way of charging is asked, with the same buttons as for figures far apart."""
        for (site, role), n in sorted(self.no_hours.items()):
            keys = [self.lines.key_of(site, role, key)] if role and site not in self.virtual else self.keys.get(site, [])
            months = sorted({month_of(r["date"]) for r in self.everyone if r["site"] == site and r.get("role", "") == role})
            for month in months:
                self.stops.append({"client": self.client.get(site, ""), "month": month, "sites": [self.at(site, role)], "keys": keys, "basis": "hour", "why": f"The attendance has {n:,} {'mark' if n == 1 else 'marks'} here and no hours, so nothing can be compared per hour."})

    def _cut_short(self) -> None:
        """At a price for a shift, 6 of 12 hours is a shift. The money is for the person to decide, and it is not left unsaid."""
        turns: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for a in self.everyone:
            if a.get("clocked") and self.basis.get(a["site"]) == "shift" and a.get("mark", "present") == "present":
                turns[a["site"], a.get("role", "")].append(a)
        for (site, role), its in sorted(turns.items()):
            whole, often = Counter(a["hours"] for a in its).most_common(1)[0]
            if often * 2 <= len(its) or len(its) < 5:
                continue  # they have no usual length
            for month in sorted({month_of(a["date"]) for a in its}):
                short = sorted((a for a in its if month_of(a["date"]) == month and a["hours"] * 10 < whole * 9), key=lambda a: a["date"])
                if short:
                    said = "; ".join(f"{a['date'].day} {a['date'].strftime('%b')}, {a['worker']}, {hrs(a['hours'])}" for a in short[:6]) + (f" and {len(short) - 6} more" if len(short) > 6 else "")
                    self.add(23, (month,), f"{self.at(site, role)}, {month_name(month)}: {len(short)} {'shift was' if len(short) == 1 else 'shifts were'} shorter than the usual {hrs(whole)} ({said}). Decide whether the whole shift is paid.", None, "", look=["Your price is for a shift, so it was counted as one.", "It is in no total."], client=self.client.get(site, ""), site=site, role=role, label="short", rows={"Attendance": _rows(short)})

    def _units(self) -> None:
        for f in self.findings:
            if self.basis.get(f["line"]) == "shift" and (f["check"] < 12 or f["check"] == 13):
                f["text"] = re.sub(r"\bhours\b", "shifts", f["text"]).replace("an hour", "a shift")
                f["text"] = re.sub(r"\b1 (normal |overtime )?hour\b", r"1 \1shift", f["text"])
                f["lines"] = [{**x, "unit": "shift" if x["what"] == "normal" else "hour"} for x in f["lines"]]

    def _sanity(self) -> None:
        """Work done and invoices of one client more than five times apart cannot both be right: ask, and show no money."""
        billed: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
        for r in self.data["invoices"]:
            got = self._window(r)
            if got and got[0]:
                billed[self.client.get(r["site"], ""), got[0][0]] += r["amount"]
        wrong = lambda paid, work: paid > 0 and (work > 5 * paid or work < paid / 5)  # noqa: E731
        # one line far apart, while the rest of the same firm is right: only that line is asked
        role_of = lambda place, role: role if self.basis.get(place) in ("hour", "shift") else ""  # noqa: E731
        its_bill: dict[tuple[str, str, str], Decimal] = defaultdict(Decimal)
        its_gap: dict[tuple[str, str, str], Decimal] = defaultdict(Decimal)
        for r in self.data["invoices"]:
            got = self._window(r)
            if got and got[0]:
                its_bill[r["site"], role_of(r["site"], r.get("role", "")), got[0][0]] += r["amount"]
        for f in self.findings:
            if f["bucket"] in ("bill", "back"):
                its_gap[f["line"], role_of(f["line"], "" if f["line"] in self.virtual else f["role"]), f["month"]] += f["money"] if f["bucket"] == "bill" else -f["money"]
        there = {(r["site"], role_of(r["site"], r.get("role", "")), month_of(r["date"])) for r in self.data["attendance"]} | {(r["site"], "", month_of(r["date"])) for r in self.everyone}
        for (place, role, month), paid in sorted(its_bill.items()):
            if (place in self.virtual or self.pay) and (place, role, month) in there and wrong(paid, paid + its_gap[place, role, month]):
                keys = [self.lines.key_of(place, role, key)] if role and place not in self.virtual else self.keys.get(place, [])
                self.stops.append({"client": "", "month": month, "sites": [self.at(place, role)], "keys": keys, "basis": self.basis[place]})
                self.findings = [f for f in self.findings if (f["line"], role_of(f["line"], "" if f["line"] in self.virtual else f["role"]), f["month"]) != (place, role, month)]
                self.compared.discard((place, month))
                billed[self.client.get(place, ""), month] -= paid
        gap: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
        for f in self.findings:
            if f["bucket"] in ("bill", "back"):
                gap[f["client"], f["month"]] += f["money"] if f["bucket"] == "bill" else -f["money"]
        seen = {(self.client.get(r["site"], ""), month_of(r["date"])) for r in self.everyone}
        stopped = {k for k, paid in billed.items() if k in seen and wrong(paid, paid + gap[k])}
        for month in {m for _, m in billed}:
            paid = sum((v for k, v in billed.items() if k[1] == month), ZERO)
            if any(m == month for _, m in seen) and wrong(paid, paid + sum((v for k, v in gap.items() if k[1] == month), ZERO)):
                stopped |= {k for k in set(billed) | set(gap) if k[1] == month}
        for client, month in sorted(stopped):
            sites = sorted({f["line"] for f in self.findings if f["client"] == client and f["month"] == month} | {s for s, c in self.client.items() if c == client})
            self.stops.append({"client": client, "month": month, "sites": sites, "keys": [k for s in sites for k in self.keys.get(s, [])], "basis": self.basis.get(sites[0], "hour") if sites else "hour"})
            self.compared -= {(s, month) for s in sites}
        self.findings = [f for f in self.findings if (f["client"], f["month"]) not in stopped]

    def _wrong_client(self) -> None:
        """Exactly as many hours of one role missing at one site as too many at another, in the same period: probably one invoice
        went to the wrong place. It is only said on both. No figure and no total changes."""
        def shape(f: dict[str, Any]) -> tuple[Any, ...]:
            return f["role"], f["months"], tuple(sorted(f["hours"].items()))

        short: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
        long: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
        for f in self.findings:
            if f["check"] in (1, 2) and f["role"] and f["hours"]:
                (short if f["check"] == 1 else long)[shape(f)].append(f)
        for k, ones in short.items():
            others = long.get(k, [])
            if len(ones) != 1 or len(others) != 1 or ones[0]["site"] == others[0]["site"]:
                continue
            a, b = ones[0], others[0]
            for f, other, word in ((a, b, "too many"), (b, a, "missing")):
                f["status"], f["pair"] = "look", other["id"]
                f["why"].append(f"This may be billed to the wrong client: {other['site']} has exactly the same {f['role']} hours {word} in {when(f['months'])}.")

    def month_has_bills(self, month: str) -> bool:
        return month in self.billed_months

    def name(self, kind: str, written: str) -> str:
        return self.known.get((kind, written)) or " ".join(written.split())

    def add(self, check: int, months: tuple[str, ...], text: str, money: Decimal | None, bucket: str, *, client: str = "", site: str = "", role: str = "", who: str = "", look: Iterable[str] = (), rows: dict[str, list[Any]] | None = None, lines: Iterable[dict[str, Any]] = (), label: str = "", hours: dict[str, Decimal] | None = None) -> None:
        line = site
        if site in self.virtual:
            site, role = self.virtual[site]
        if self.pay:
            for was, now in PAY_WORDS:
                text, look = text.replace(was, now), [w.replace(was, now) for w in look]
        why = list(dict.fromkeys(look))
        if self.no_date and any(n in self.no_date.get(f"{file}|{sheet}", ()) for file, sheet, n, *_ in (rows or {}).get("Invoice lines", ())):
            why.append(f"There is no date on this bill. It was taken as {when(months)}.")
        typed = self.typed.get((site, role)) if check in (1, 2, 3, 4) else None
        if typed:
            why.append(f"The rate was typed here by {typed['by']}. It is not from your rate file.")
        for kind, value in (("site", site), ("role", role), ("vendor", who)):
            if value and (kind, key(value)) in self.open:
                why.append(f"Another spelling of {value} is not decided yet.")
        money = q(money) if money is not None else ZERO
        self.findings.append(
            {
                "id": "|".join((str(check), label, site, role, ",".join(months), who)), "check": check, "month": months[-1], "months": months, "client": client, "line": line, "site": site, "role": role, "who": who,
                "text": text, "money": money, "bucket": bucket, "status": "look" if why else "sure", "why": why, "rows": rows or {}, "lines": list(lines), "hours": hours or {}, "pair": "", "typed": bool(typed),
            }
        )  # fmt: skip

    # rates

    def _rates(self) -> None:
        self.rates: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        clients: dict[str, set[str]] = defaultdict(set)
        roles: dict[str, set[str]] = defaultdict(set)
        for r in self.data["rates"]:
            self.rates[r["site"], r.get("role", "")].append(r)
            if r.get("role"):
                roles[r["site"]].add(r["role"])
            if r.get("client"):
                clients[r["site"]].add(r["client"])
        for r in self.data["invoices"]:
            if r.get("client") and not clients.get(r["site"]):
                clients[r["site"]].add(r["client"])
            if r.get("role"):
                roles[r["site"]].add(r["role"])
        for r in self.data["attendance"]:
            if r.get("role"):
                roles[r["site"]].add(r["role"])
        self.client = {s: " / ".join(sorted(c)) for s, c in clients.items()}
        self.only_role = {s: next(iter(v)) for s, v in roles.items() if len(v) == 1}
        self.known_clients = {r["client"] for r in self.data["rates"] if r.get("client")}
        self.invoice_rate: dict[tuple[str, str], dict[str, Any]] = {}
        if "rates" not in self.have:
            seen: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
            for r in self.data["invoices"]:
                if r["rate"] and not r["ot_hours"] and r["hours"] > 0:
                    seen[r["site"], r.get("role", "")].append(r)
            # the one who pays gets the lowest price on the bill, so that no figure is larger than it can be
            self.invoice_rate = {k: min(v, key=lambda x: x["rate"]) for k, v in seen.items() if self.pay or len({x["rate"] for x in v}) == 1}
            self.not_done.append("There is no contract price list, so no price was checked, and nobody can say what the contract takes off for an absent guard or cleaner. What was checked: whether each line adds up, lines that stand twice, and people billed who are not in the attendance." if self.pay else "No rate file: billing at another rate, overtime billed as normal and work with no agreed rate were not checked. Missing hours are priced at the rate on your own invoice.")

    def rate_on(self, site: str, role: str, on: date) -> tuple[Decimal | None, Decimal | None, dict[str, Any] | None, str]:
        """(rate, overtime rate, the row, why it is not certain)"""
        typed = self.typed.get(self.virtual.get(site, (site, role)))
        if typed and not any(r["from"] <= on <= r["to"] for r in self.rates.get((site, role), ())):
            row = {"src": ("typed on this page", "", 0, ["Rate", "Overtime rate", "Typed by"], [str(typed["rate"]), str(typed["ot_rate"] or ""), typed["by"]])}
            return typed["rate"], typed["ot_rate"], row, ""
        if "rates" not in self.have:
            line = self.invoice_rate.get((site, role))
            return (line["rate"], None, line, "The price is the one on your invoice, because there is no rate file.") if line else (None, None, None, "")
        fits = [r for r in self.rates.get((site, role)) or self.rates.get((site, ""), ()) if r["from"] <= on <= r["to"]]
        if not fits:
            return None, None, None, ""
        newest = max(r["from"] for r in fits)
        top = [r for r in fits if r["from"] == newest]
        unsure = "The rate file gives two different rates for this day." if len({(r["rate"], r["ot_rate"]) for r in top}) > 1 else ""
        return top[-1]["rate"], top[-1]["ot_rate"], top[-1], unsure

    # attendance

    def _attendance(self) -> None:
        rows: list[dict[str, Any]] = []
        seen: dict[tuple[Any, ...], dict[str, Any]] = {}
        self.doubled: dict[tuple[str, str, str], list[Any]] = defaultdict(list)
        for r in self.data["attendance"]:
            r["role"] = r.get("role") or self.only_role.get(r["site"], "")
            same = (r["worker"].casefold(), r["date"], r["site"], r["role"], r["hours"], r["ot_hours"], r["approved"], r.get("employer", ""), r.get("shift", ""))
            if same in seen:
                self.doubled[r["site"], r["role"], month_of(r["date"])] += [seen[same], r]
                continue
            seen[same] = r
            rows.append(r)
        self.att = rows
        for (site, role, month), twice in self.doubled.items():
            self.add(9, (month,), f"{self.real(site)}: {len(twice) // 2} attendance {'row stands' if len(twice) == 2 else 'rows stand'} twice, same worker, day and hours. Counted once.", None, "", client=self.client.get(site, ""), site=site, role=role, label="twice", look=["The same row twice may be a copy, or two real shifts."], rows={"Attendance": _rows(twice)})
        days: dict[tuple[str, date], list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            days[r["worker"].casefold(), r["date"]].append(r)
        self.odd_days: set[tuple[str, str, str]] = set()
        self.odd_workers: set[tuple[str, str]] = {(r["worker"].casefold(), month) for (_, _, month), twice in self.doubled.items() for r in twice}
        for (_, on), its in days.items():
            total = sum((r["hours"] + (ZERO if r.get("grid") else r["ot_hours"]) for r in its), ZERO)  # a grid's overtime is the month's
            sites = sorted({r["site"] for r in its})
            if total <= 24 and not (len(sites) > 1 and total > 16):
                continue
            self.odd_workers.add((its[0]["worker"].casefold(), month_of(on)))
            for r in its:
                self.odd_days.add((r["site"], r["role"], month_of(r["date"])))
            places = list(dict.fromkeys(self.real(s) for s in sites))
            place = f"at {' and '.join(places)}"
            worker = its[0]["worker"]
            self.add(9, (month_of(on),), f"{worker} has {hrs(total)} on {on.day} {on.strftime('%B')} {place}. That cannot all be right.", None, "", client=self.client.get(sites[0], ""), site=sites[0], who=worker, label=on.isoformat(), look=[] if total > 24 else ["Two sites on one day can be right with a long shift."], rows={"Attendance": _rows(its)})
        if not self.approval_column:
            self.not_done.append("The attendance has no column for approval, so every hour was taken as approved.")

    # invoices

    def _window(self, r: dict[str, Any]) -> tuple[list[str], list[str]] | None:
        """(months it covers that have attendance, months it covers that have none), or None when no period is known."""
        span = r["period"]
        if not span and r["dated"]:
            d = r["dated"]
            before = f"{d.year - (d.month == 1):04d}-{(d.month - 2) % 12 + 1:02d}"
            # "the month before" is only ever for a paper dated in the first half of a month
            rule = "before" if self.date_rule != "same" and d.day <= 15 and before in self.months else "same"
            m = before if rule == "before" else month_of(d)
            first = date(int(m[:4]), int(m[5:]), 1)
            span = r["period"] = (first, month_end(first))
        if not span:
            file, sheet, n, *_ = r["src"]
            place = f"{file}|{sheet}"
            m = self.undated.get(place) or self.main
            if word := r.get("month_word"):  # "November": the year is the one of the attendance
                m = max((x for x in self.months if int(x[5:]) == word), default=f"{self.main[:4]}-{word:02d}")
            else:
                self.no_date[place][n] = m
            if m == "none":
                return None
            first = date(int(m[:4]), int(m[5:]), 1)
            span = r["period"] = (first, month_end(first))
            r["guessed_month"] = not word
        if r.get("day") and r["day"].day == 1 and month_of(r["day"]) not in self.months and (self.nights or billing_lines.shift_said(f"{r.get('shift', '')} {r.get('role', '')} {r.get('desc', '')}") == "night"):
            eve = r["day"] - timedelta(days=1)  # a night that ends on 1 January is the last night of December
            span = (eve, eve)
        covered = months_between(*span)
        return [m for m in covered if m in self.months], [m for m in covered if m not in self.months]

    def _place(self, r: dict[str, Any], what: str) -> bool:
        r["role"] = r.get("role") or self.only_role.get(r["site"], "")
        got = self._window(r)
        if got is None:
            self.bad.append({"src": r["src"], "why": "There is no date on this line, and you said it is not for a month of this attendance.", "kind": what, "site": self.real(r["site"])})
            return False
        if not got[0]:
            self.outside.append({"src": r["src"], "why": f"This is for {when(tuple(got[1]))}, and there is no attendance for that. It was not compared."})
            return False
        r["in"], r["missing"] = got
        return True

    def _invoices(self) -> None:
        placed = [r for r in self.data["invoices"] if self._place(r, "invoices")]
        placed = self._add_up(self._services_only(placed))
        self.month_lines = [r for r in placed if r["site"] in self.monthly]
        lines = [r for r in placed if r["site"] not in self.monthly]
        att: dict[tuple[str, str], dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
        for r in self.att:
            if r["site"] not in self.monthly:
                att[r["site"], r["role"]][month_of(r["date"])].append(r)
        billed: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for r in lines:
            billed[r["site"], r["role"]].append(r)
        self.billed_months = {m for r in lines for m in r["in"]}
        for place in sorted(set(att) | set(billed)):
            # months that one line covers together are compared together
            joined: list[set[str]] = [{m} for m in att.get(place, {})]
            for r in billed.get(place, ()):
                hit = [g for g in joined if g & set(r["in"])]
                new = set(r["in"]).union(*hit)
                joined = [g for g in joined if g not in hit] + [new]
            for months in sorted(tuple(sorted(g)) for g in joined):
                work = [a for m in months for a in att.get(place, {}).get(m, ())]
                its = [r for r in billed.get(place, ()) if set(r["in"]) <= set(months)]
                self._group(place[0], place[1], months, work, its)

    def _group(self, site: str, role: str, months: tuple[str, ...], work: list[dict[str, Any]], lines: list[dict[str, Any]]) -> None:
        client = self.client.get(site, "")
        at = f"{self.at(site, role or 'no role named')}, {when(months)}"
        base: dict[str, Any] = {"client": client, "site": site, "role": role}
        partial = [r for r in lines if r["missing"]]
        if partial:
            gone = tuple(sorted({m for r in partial for m in r["missing"]}))
            self.add(1, months, f"{at}: not compared. An invoice line also covers {when(gone)}, and that attendance is not here. Add it to compare.", None, "", look=["Part of the period has no attendance."], label="not compared", rows={"Invoice lines": _rows(partial), "Attendance": _rows(work)}, **base)
            return
        if why := self.doubt(site, role, work, lines):
            self.price_only(site, role, months, lines, why)
            return
        if lines and work:
            self.compared |= {(site, m) for m in months}
        # an amount taken off on a line of its own
        credits = [r for r in lines if r["amount"] < 0 and not r["hours"] and not r["ot_hours"]]
        taken = -sum((r["amount"] for r in credits), ZERO)
        everything, lines = lines, [r for r in lines if not any(r is c for c in credits)]
        # the price of each day
        segs: dict[tuple[Any, Any], dict[str, Any]] = {}
        unsure: list[str] = []
        for a in sorted(work, key=lambda a: a["date"]):
            r, ot, row, why = self.rate_on(site, role, a["date"])
            if why:
                unsure.append(why)
            s = segs.get((r, ot)) or segs.setdefault((r, ot), {"r": r, "ot": ot, "row": row, "first": a["date"], "last": a["date"], "W": ZERO, "Wo": ZERO, "U": ZERO, "Uo": ZERO, "a": ZERO, "ao": ZERO, "x": ZERO, "work": []})
            s["last"] = a["date"]
            s["work"].append(a)
            s["W" if a["approved"] else "U"] += a["hours"]
            s["Wo" if a["approved"] else "Uo"] += a["ot_hours"]
        if not segs:
            first = date(int(months[0][:4]), int(months[0][5:]), 1)
            r, ot, row, why = self.rate_on(site, role, max([first, *[x["period"][0] for x in lines]]))
            segs[r, ot] = {"r": r, "ot": ot, "row": row, "first": first, "last": month_end(first), "W": ZERO, "Wo": ZERO, "U": ZERO, "Uo": ZERO, "a": ZERO, "ao": ZERO, "x": ZERO, "work": []}
        order = list(segs.values())
        total = lambda k: sum((s[k] for s in order), ZERO)  # noqa: E731
        unread = [b for b in self.bad if b["kind"] == "invoices" and self.name("site", b.get("site", "")) in (self.real(site), "")]
        unread_work = [b for b in self.bad if b["kind"] == "attendance" and self.name("site", b.get("site", "")) in (self.real(site), "")]
        for_missing = list(unsure)
        for_extra = list(unsure)
        if unread:
            for_missing.append("Some invoice rows could not be read, and one of them may bill these hours.")
        if unread_work:
            for_extra.append("Some attendance rows could not be read, and one of them may show these hours.")
        if not any(m in self.billed_months for m in months):
            for_missing.append(f"Your files hold no invoice line at all for {when(months)}.")
        if not work:
            for_extra.append("There is no attendance at all for this. A sheet may be missing.")
        for m in months:
            if (site, role, m) in self.odd_days or (site, role, m) in self.doubled:
                for_missing.append("Some attendance rows here look wrong. See hours that cannot be.")
                for_extra.append("Some attendance rows here look wrong. See hours that cannot be.")

        # an invoice line that stands twice, and billed more than was there to bill
        copies: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
        for x in lines:
            if x["hours"] + x["ot_hours"] > 0:
                copies[x.get("invoice_no", ""), x["period"], x["hours"], x["ot_hours"], x["rate"], x["amount"], wording(x)].append(x)
        spare = sum((x["hours"] + x["ot_hours"] for x in lines), ZERO) - total("W") - total("Wo") - total("U") - total("Uo")
        dropped: set[int] = set()
        for k, same in copies.items():
            size = same[0]["hours"] + same[0]["ot_hours"]
            n = min(len(same) - 1, int(spare // size)) if spare > 0 else 0
            if n <= 0:
                continue
            spare -= n * size
            dropped |= {id(x) for x in same[len(same) - n :]}
            self.add(7, months, f"{at}: the same invoice line stands {len(same)} times ({'invoice ' + k[0] if k[0] else 'no invoice number'}). The client was charged {rm(n * same[0]['amount'])} twice.", n * same[0]["amount"], "back", look=[] if k[0] else ["The lines carry no invoice number."], label="client " + k[0], rows={"Invoice lines": _rows(same), "Attendance": _rows(work)}, **base)
        used = [x for x in lines if id(x) not in dropped]
        if not work:
            paid = sum((x["amount"] for x in used), ZERO) - taken
            billed_h = sum((x["hours"] + x["ot_hours"] for x in used), ZERO)
            if paid > 0:
                self.add(2, months, f"{at}: {rm(paid)} billed for {hrs(billed_h)}, and there is no attendance at all.", paid, "back", look=for_extra, rows={"Invoice lines": _rows(lines)}, **base)
            return

        # overtime billed as normal hours
        Ln = {id(x): x["hours"] for x in used}
        Lo = {id(x): x["ot_hours"] for x in used}
        over_normal = sum(Ln.values(), ZERO) - total("W") - total("U")
        short_ot = total("Wo") - sum(Lo.values(), ZERO)
        swap = max(ZERO, min(over_normal, short_ot)) if "rates" in self.have else ZERO
        moved: dict[int, Decimal] = {}
        left = swap
        for x in reversed(used):
            take = min(left, max(ZERO, Ln[id(x)]))
            Ln[id(x)] -= take
            moved[id(x)] = take
            left -= take

        # which price each billed hour answers to: the same days and rate first, then the rest
        unknown = ZERO
        expected = ZERO
        for x in used:
            span = x["period"]
            pref = sorted(order, key=lambda s: (not (s["first"] <= span[1] and s["last"] >= span[0]), x["rate"] not in (s["r"], s["ot"]), s["first"]))
            for hours, got, cap, spare_cap, price in ((Ln[id(x)], "a", "W", "U", "r"), (Lo[id(x)], "ao", "Wo", "Uo", "ot")):
                take_from = (lambda s: s[got]) if hours < 0 else None  # noqa: B023
                rest = abs(hours)
                sign = 1 if hours >= 0 else -1
                passes = (take_from,) if take_from else (lambda s: s[cap] - s[got], lambda s: s[cap] + s[spare_cap] - s[got])  # noqa: B023
                shares: list[tuple[dict[str, Any], Decimal]] = []
                for room in passes:
                    for s in pref:
                        part = min(rest, max(ZERO, room(s)))
                        if part:
                            s[got] += sign * part
                            rest -= part
                            shares.append((s, part))
                if rest:
                    pref[0][got] += sign * rest
                    shares.append((pref[0], rest))
                for s, share in shares:
                    if s[price] is None:
                        unknown += sign * share
                        expected += sign * share * (x["rate"] or (x["amount"] / (x["hours"] + x["ot_hours"]) if x["hours"] + x["ot_hours"] else ZERO))
                    else:
                        expected += sign * share * s[price]
        left = swap
        for s in order:
            take = min(left, max(ZERO, s["Wo"] - s["ao"])) if s["ot"] is not None and s["r"] is not None else ZERO
            s["x"] = take
            left -= take
            expected += take * (s["r"] or ZERO)

        rows = {"Attendance": _rows(work), "Invoice lines": _rows(everything), "Agreed rate": _rows([s["row"] for s in order if s["row"]])}
        more: dict[str, Any] = {"rows": rows, **base}

        # 1 worked and not billed, 2 billed more than worked, 4 overtime as normal, 10 not approved
        missing, extra, unpriced, waiting, early = [], [], [ZERO, ZERO], [ZERO, ZERO, ZERO], [ZERO, ZERO, ZERO]
        for s in order:
            cov, covo = min(max(ZERO, s["a"] - s["W"]), s["U"]), min(max(ZERO, s["ao"] - s["Wo"]), s["Uo"])
            for worked, billed, swapped, c, price, unapproved, word in ((s["W"], s["a"], ZERO, cov, s["r"], s["U"], "normal"), (s["Wo"], s["ao"], s["x"], covo, s["ot"], s["Uo"], "overtime")):
                short = worked - billed - swapped
                if short > 0:
                    if price is None:
                        unpriced[word == "overtime"] += short
                    else:
                        missing.append({"what": word, "hours": short, "rate": price, "amount": q(short * price)})
                over = billed - worked - c
                if over > 0:
                    extra.append({"what": word, "hours": over, "rate": price, "amount": q(over * price) if price is not None else ZERO})
                if c:
                    early[0] += c
                    early[1] += c * (price or ZERO)
                if unapproved - c > 0:
                    waiting[0] += unapproved - c
                    waiting[1] += (unapproved - c) * (price or ZERO)
        said = lambda items: " and ".join(hrs(sum((i['hours'] for i in items if i['what'] == w), ZERO)).replace(" ", f" {w} ") for w in ("normal", "overtime") if any(i["what"] == w for i in items))  # noqa: E731
        sums = lambda items: sum((i["amount"] for i in items), ZERO)  # noqa: E731
        by_word = lambda items: {w: sum((i["hours"] for i in items if i["what"] == w), ZERO) for w in {i["what"] for i in items}}  # noqa: E731
        short_hours = sum((i["hours"] for i in missing), ZERO)
        stood = sum(1 for a in work if a.get("clocked"))
        if missing and used and stood and self.basis.get(site) == "hour" and short_hours <= stood * 2:
            self.leave_out(self.at(site, role), f"Time in to time out is {hrs(short_hours)} more than what was billed, about {hrs(q(short_hours / stood))} for each of {stood:,} shifts. The file does not say how long the breaks were, so this may be breaks, and no money is worked out for it.", months[-1])
            missing = []
        if missing:
            none = not used
            self.add(1, months, f"{at}: {said(missing)} worked and not billed{', nothing at all was invoiced' if none else ''}.", sums(missing), "bill", look=for_missing, lines=missing, hours=by_word(missing), **more)
        on_days = ""
        if extra and used and all(x.get("day") for x in used):
            by_day: Counter[date] = Counter()
            for x in used:
                by_day[x["day"]] += x["hours"]
            for a in work:
                by_day[a["date"]] -= a["hours"]
            if days := [d for d in sorted(by_day) if by_day[d] > 0]:
                on_days = f" ({', '.join(_short(d) for d in days)})" if len(days) <= 3 else ""
                for_extra.insert(0, "By the dates on the bill: " + "; ".join(f"{d.day} {d.strftime('%b')}, {billing_head.some(by_day[d])} too many" for d in days[:8]) + (f" and {len(days) - 8} days more" if len(days) > 8 else "") + ".")
        # what the contract takes off for a missed shift stands in the place of its price
        absent, off = self._absences(site, work, extra, order) if extra else (ZERO, ZERO)
        rest = [{**i, "hours": i["hours"] - (absent if i["what"] == "normal" else ZERO)} for i in extra] if absent else extra
        rest = [{**i, "amount": q(i["hours"] * i["rate"]) if absent and i["rate"] is not None else i["amount"]} for i in rest if i["hours"] > 0]
        paid = sum((x["amount"] for x in used), ZERO)
        gap = paid - q(expected)
        if off + sums(rest) > taken and gap < 0:  # taken off inside the line itself: 60 x 115 and a smaller amount
            inside = min(sum((max(ZERO, q(x["hours"] * x["rate"]) - x["amount"]) for x in used if x["rate"] and not x["ot_hours"]), ZERO), off + sums(rest) - taken, -gap)
            taken, gap = taken + inside, gap + inside
        left_off, taken = max(ZERO, off - taken), max(ZERO, taken - off)
        if left_off:
            self.add(13, months, f"{at}: {hrs(absent)} billed and nobody was there. The contract takes off {rm(off / absent)} for each{f', {rm(left_off)} of it is not taken off' if left_off < off else ''}.", left_off, "back", look=for_extra, **more)
        if rest:
            back = max(ZERO, sums(rest) - taken)
            taken = max(ZERO, taken - sums(rest))
            due = max((s["row"]["deduct"] for s in order if s["row"] and s["row"].get("deduct")), default=ZERO)
            dear = [f"If somebody was missing, the contract takes off {rm(due)} for each missed shift. The attendance does not say who was away, so only the price of the shift is counted."] if self.basis.get(site) == "shift" and any(i["rate"] is not None and due > i["rate"] for i in rest) else []
            if back or not sums(rest):
                self.add(2, months, f"{at}: {said(rest)} billed more than was worked{on_days}. The client may dispute it.", back, "back", look=[*for_extra, *dear], hours=by_word(rest), **more)
        if taken >= 1:
            self.add(16, months, f"{at}: {rm(taken)} was taken off, and the attendance does not show for what.", taken, "bill", look=[*for_missing, "It may be a discount or a penalty."], lines=[{"what": "taken off", "hours": None, "rate": None, "amount": q(taken)}], **more)
        moved_hours = total("x")
        if moved_hours:
            lines4 = [{"what": "overtime difference", "hours": s["x"], "rate": s["ot"] - s["r"], "amount": q(s["x"] * (s["ot"] - s["r"]))} for s in order if s["x"]]
            self.add(4, months, f"{at}: {hrs(moved_hours)} of overtime billed as normal hours.", sums(lines4), "bill", look=for_missing + for_extra, lines=lines4, **more)
        if waiting[0]:
            self.add(10, months, f"{at}: {hrs(waiting[0])} not approved yet, worth {rm(waiting[1])}. Get them approved before you bill them.", waiting[1], "", look=["Not approved, so it is in no total."], label="waiting", **more)
        if early[0]:
            self.add(10, months, f"{at}: {hrs(early[0])} already billed but not approved, worth {rm(early[1])}. Get the approval in writing.", early[1], "", look=["Billed before approval."], label="billed", **more)

        # 3 another rate than agreed
        if "rates" in self.have and abs(gap) > CENT * max(1, len(used)) and any(s["r"] is not None for s in order):
            agreed = " then ".join(rm(s["r"]) for s in order if s["r"] is not None)
            rates, right = list(dict.fromkeys(x["rate"] for x in used if x["rate"])), {s["r"] for s in order} | {s["ot"] for s in order}
            got = " and ".join(rm(r) for r in [r for r in rates if r not in right] or rates)  # only the price that is not the agreed one
            how = f"at {got} an hour, agreed {agreed}" if got else f"for {rm(paid)}, at the agreed rate it is {rm(expected)}"
            if gap < 0:
                self.add(3, months, f"{at}: billed {how}. {rm(-gap)} too little.", -gap, "bill", look=for_missing, lines=[{"what": "rate difference", "hours": None, "rate": None, "amount": q(-gap)}], **more)
            else:
                self.add(3, months, f"{at}: billed {how}. {rm(gap)} too much, the client may ask for it back.", gap, "back", look=for_extra, **more)

        # 5 no agreed rate
        if unpriced[0] or unpriced[1] or unknown > 0 and "rates" in self.have:
            hours = unpriced[0] + unpriced[1]
            text = f"{at}: {hrs(hours)} worked and not billed, and there is no agreed {'overtime ' if not unpriced[0] else ''}rate to price {'it' if hours == 1 else 'them'}." if hours else f"{at}: billed, but there is no agreed rate to check the price against."
            self.add(5, months, text, None, "", label="no rate", hours={"normal": unpriced[0], "overtime": unpriced[1]} if hours else None, **more)
        elif "rates" in self.have and any(s["r"] is None for s in order) and work:
            self.add(5, months, f"{at}: work at a site or role with no agreed rate.", None, "", label="no rate", **more)

    # what needs no attendance, and what needs no contract

    def _absences(self, site: str, work: list[dict[str, Any]], extra: list[dict[str, Any]], order: list[dict[str, Any]]) -> tuple[Decimal, Decimal]:
        """(missed shifts among those billed and not worked, what the contract takes off for them). Only for a price by the shift."""
        priced = [s["row"] for s in order if s["row"] and s["row"].get("deduct") is not None]
        if self.basis.get(site) != "shift" or not priced:
            return ZERO, ZERO
        over = sum((i["hours"] for i in extra if i["what"] == "normal"), ZERO)
        heads = max((r["heads"] or ZERO for r in priced), default=ZERO)
        its = lambda a: a.get("role") or self.only_role.get(site, "")  # noqa: E731
        marked = [a for a in self.everyone if a["site"] == site and its(a) == (work[0]["role"] if work else "") and a.get("mark") == "absent" and (a.get("grid") or a.get("marked"))]
        # a day on which only this post was empty has no row for it at all, and rows for the others in the building
        there: dict[date, Decimal] = dict.fromkeys((a["date"] for a in self.everyone if self.real(a["site"]) == self.real(site) and month_of(a["date"]) in {month_of(w["date"]) for w in work}), ZERO)
        for a in work:
            there[a["date"]] += a["hours"]
        missed = max(sum((max(ZERO, heads - n) for n in there.values()), ZERO), Decimal(len(marked)))
        n = max(ZERO, min(over, missed))
        return n, q(n * max(r["deduct"] for r in priced))

    def _services_only(self, lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """A line whose price is nowhere near the agreed one is for something else. It is shown, and compared with nothing."""
        out = []
        agreed: dict[tuple[str, str], list[Decimal]] = defaultdict(list)
        for r in self.data["rates"]:
            agreed[r["site"], r.get("role", "")] += [r["rate"], *([r["ot_rate"]] if r["ot_rate"] else [])]
        month_sum: dict[str, Decimal] = defaultdict(Decimal)
        for r in lines:
            month_sum[r["site"]] += max(ZERO, r["amount"])
        heads: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
        for r in self.data["rates"]:
            heads[r["site"], r.get("role", "")] += r["heads"] or ZERO
        holiday = {(r["site"], r.get("role", "")): r["holiday"] for r in self.data["rates"] if r.get("holiday")}
        dear: dict[tuple[str, str, str, Decimal, Decimal], list[dict[str, Any]]] = defaultdict(list)
        worked: Counter[tuple[str, str, str]] = Counter()
        for a in self.data["attendance"]:
            worked[a["site"], a.get("role", ""), month_of(a["date"])] += a["hours"]
        charged: Counter[tuple[str, str, str]] = Counter()
        for r in lines:
            for m in r["in"][:1]:
                charged[r["site"], r["role"], m] += r["hours"]
        for r in lines:
            basis, size = self.basis.get(r["site"], "hour"), r["hours"] + r["ot_hours"]
            many = heads.get((r["site"], r["role"]), ZERO)
            price = agreed.get((r["site"], r["role"]), [ZERO])[0]
            if basis == "head" and size in (0, 1) and many > 1 and price and many * price * 4 <= r["amount"] * 5 <= many * price * 6:
                r = {**r, "hours": many, "rate": r["amount"] / many}  # one price for all the cleaners: 1 x 7,200 is 4 x 1,800
                size = many
            if basis in ("hour", "shift", "head") and not size and r["amount"] > 0 and not billing_head.is_ot(r):
                self.lines.no_place(r, "invoices", self.real(r["site"]), "It has no quantity, so it cannot be set against the attendance.")
                continue
            prices = agreed.get((r["site"], r["role"])) or agreed.get((r["site"], "")) or []
            if basis == "head" and not r["role"]:
                prices = [x for (s, _), v in agreed.items() if s == r["site"] for x in v]
            odd = False
            if basis in ("hour", "shift") and len(set(prices)) == 1 and r["amount"] > 0 and size > 0 and not r["ot_hours"] and not billing_head.is_ot(r):
                each, at_, now = r["rate"] or r["amount"] / size, (r["site"], r["role"], r["in"][0]), prices[0]
                agreed_ = holiday.get((r["site"], r["role"]))
                named = bool(_HOLIDAY.search(r.get("desc", ""))) or r.get("day") in self.holidays
                if each > now and (each == agreed_ or named and each / now in (Decimal("1.5"), 2, 3)):
                    # the shift counts as one shift, and the higher price is no overcharge. It is asked when nobody wrote why
                    if not (each == agreed_ and named):
                        dear[(*at_, each, now)].append(r)
                    out.append({**r, "rate": now, "amount": q(size * now)})
                    continue
                if size == 1 and each % now == 0 and each >= 2 * now and basis == "shift" and billing_lines.words(r.get("desc", "")) == billing_lines.words(r["role"]):
                    # the very service, once, at twice its price: one dear shift, or two in one line. What fits the attendance is taken, and it is asked
                    n = min(max(worked[at_] - (charged[at_] - size), Decimal(1)), each / now)
                    dear[(*at_, each, now)].append(r)
                    out.append({**r, "hours": n, "rate": now, "amount": q(n * now)})
                    continue
            if r["amount"] > 0 and prices and not billing_head.is_ot(r):
                if basis == "fixed":
                    whole = sum(prices, ZERO)
                    odd = r["amount"] * 3 < whole and month_sum[r["site"]] > whole + 1 and month_sum[r["site"]] - r["amount"] >= whole * Decimal("0.7")
                elif basis != "post" and size > 0 and not r["ot_hours"]:
                    each = r["rate"] or r["amount"] / size
                    # 1 x 230 at a price of 115 is one sum for two shifts, and not one shift at twice the price
                    odd = billing_lines.far_off(each, prices, 3 if basis == "hour" else 2) or size == 1 and any(each >= 2 * x and each % x == 0 for x in prices)
            if odd:
                self.lines.no_place(r, "invoices", self.real(r["site"]), "Its price is nowhere near the agreed one, so it is for something else or charged in another way.")
            else:
                out.append(r)
        for (site, role, month, each, now), its in sorted(dear.items(), key=lambda x: x[0]):
            n = sum((r["hours"] for r in its), ZERO)
            more = sum((r["amount"] - q(r["hours"] * now) for r in its), ZERO)
            on = ", ".join(f"{d.day} {d.strftime('%b')}" for d in sorted({r["day"] for r in its if r.get("day")}))
            self.add(22, (month,), f"{self.at(site, role)}, {month_name(month)}: {billing_head.some(n)} billed at {rm(each)}, and the agreed price is {rm(now)}{f' ({on})' if on else ''}. Ask what the other {rm(more)} is for.", None, "", look=["It may be the price for a public holiday, or more than one shift in one line.", "It is in no total."], client=self.client.get(site, "") or its[0].get("client", ""), site=site, role=role, label=f"dear {each}", rows={"Invoice lines": _rows(its)})
        return out

    def _add_up(self, lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Quantity x price against the amount of the same line. It needs no contract and no attendance, so lines without a place are
        looked at too. Afterwards the line goes on with quantity x price, so that no ringgit is counted again."""
        out: list[dict[str, Any]] = []
        loose = [u["r"] for u in self.lines.unplaced if u["kind"] == "invoices"]
        apart = {c for c, _, _, inside in self.tax if not inside}  # the firms whose tax stands on a line of its own
        inside: dict[str, set[Decimal]] = defaultdict(set)  # and those whose lines carry it
        for r in (*lines, *loose):
            if r["rate"] and r["hours"] > 0 and not r["ot_hours"]:
                inside[r.get("client", "")] |= {k for k in billing_head.SST_RATES if abs(q(r["hours"] * r["rate"] * k) - r["amount"]) <= 1}
        for i, r in enumerate([*lines, *loose]):
            aside: list[dict[str, Any]] = []
            keep = (out if i < len(lines) else aside).append
            site = r.get("site", "")
            if not r["rate"] or r["hours"] <= 0 or r["ot_hours"] or r["amount"] <= 0 or self.basis.get(site) == "post" and "rates" in self.have:
                keep(r)
                continue
            got = self._window(r)
            month = r["in"][0] if r.get("in") else got[0][0] if got and got[0] else self.main
            if i < len(lines):
                r = {**billing_head.without_sst(self, site, month, [r], [], "")[0], "tax": None}
            units, firm = q(r["hours"] * r["rate"]), r.get("client", "")
            if len(inside[firm]) == 1 and r["amount"] > units + 1:  # the other lines of this firm have the tax inside, so this one has too
                r = {**r, "amount": q(r["amount"] / next(iter(inside[firm])))}
            over = r["amount"] - units
            if over <= max(Decimal(1), units / 5000):
                keep(r)
                continue
            if any(abs(q(units * k) - r["amount"]) <= 1 for k in billing_head.SST_RATES):
                keep(r)
                continue
            if self.basis.get(site) == "shift" and i < len(lines) and r["amount"] % r["rate"] == 0:
                # 3 x 85 written as 340 charges four. What is paid is what counts against the attendance
                n = r["amount"] / r["rate"]
                self.add(21, (month,), f"{self.at(site, r.get('role', ''))}, {month_name(month)}: {billing_head.some(r['hours'])} x {rm(r['rate'])} is {rm(units)}, and the line says {rm(r['amount'])}. That is {billing_head.some(n)}, and {billing_head.some(n)} were compared with the attendance.", None, "", look=["Any money for it stands with the shifts, so it is not counted twice."], client=self.client.get(site, "") or r.get("client", ""), site=site, role=r.get("role", ""), label=f"{r.get('invoice_no', '')} {r['src'][2]}", rows={"Invoice lines": [r["src"]]})
                keep({**r, "hours": n})
                continue
            percent = over * 100 / units
            whole = q(units * percent.to_integral_value() / 100)
            taxed = percent > Decimal("5.9") and firm not in apart and not inside[firm]
            plain = percent < 50 and abs(over - whole) > Decimal("0.5") and not taxed
            name = f"{self.at(site, r.get('role', ''))}, {month_name(month)}" if site else r.get("desc", "").strip() or "A line"
            sum_said = f"{billing_head.some(r['hours'])} x {rm(r['rate'])} is {rm(units)}, and the line says {rm(r['amount'])}"
            base: dict[str, Any] = {"client": self.client.get(site, "") or r.get("client", ""), "site": site, "role": r.get("role", ""), "label": f"{r.get('invoice_no', '')} {r['src'][2]}", "rows": {"Invoice lines": [r["src"]]}}
            if plain:
                self.add(21, (month,), f"{name}: {sum_said}. {rm(over)} too much.", over, "back", **base)
            else:
                why = "Tax may be inside this amount. No other line of the bill shows it." if taxed and percent < 50 else "The difference is an exact percentage. It may be a charge both sides know." if percent < 50 else "The line may count something more, such as hours or days."
                self.add(21, (month,), f"{name}: {sum_said}. Ask what the other {rm(over)} is for.", None, "", look=[why, "It is in no total."], **base)
            keep({**r, "amount": units})
        self._copies_of(loose, "", "", "It could not be placed, so it was not set against the attendance.")
        return out

    def _copies_of(self, lines: list[dict[str, Any]], site: str, role: str, why: str) -> list[dict[str, Any]]:
        """Lines that are the same in every word and figure on one invoice, where no attendance can say whether both were worked."""
        same: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
        for r in lines:
            if r["amount"] > 0 and r.get("invoice_no", "").strip():
                same[r["invoice_no"], str(r["period"]), str(r["dated"]), r["hours"], r["ot_hours"], r["rate"], r["amount"], wording(r)].append(r)
        gone: set[int] = set()
        given = site
        for (number, *_), its in same.items():
            if len(its) < 2:
                continue
            site = given
            got = self._window(its[0])
            month = got[0][0] if got and got[0] else self.main
            gone |= {id(r) for r in its[1:]}
            name = self.at(site, role) if site else its[0].get("desc", "").strip() or "A line"
            site = site or its[0].get("site", "")
            extra = (len(its) - 1) * its[0]["amount"]
            words = its[0].get("desc", "")
            # "Security guards, Hall" twice may be the day and the night. With a shift or a day in its words it is one thing.
            told = billing_lines.shift_said(f"{its[0].get('shift', '')} {words}") or re.search(r"(?i)\b\d{1,2}\s*(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|mei|jun|jul|aug|ogos|sep|oct|okt|nov|dec|dis)|\b\d{1,2}[/.-]\d{1,2}\b", words)
            more: dict[str, Any] = {"client": self.client.get(site, "") or its[0].get("client", ""), "site": site, "role": role, "label": f"same {number} {its[0]['src'][2]}", "rows": {"Invoice lines": _rows(its)}}
            same_said = f"{name}, {month_name(month)}: the same line stands {len(its)} times on invoice {number}."
            if told:
                self.add(7, (month,), f"{same_said} The client was charged {rm(extra)} twice.", extra, "back", look=[why, "Ask whether both are meant."], **more)
            else:
                self.add(7, (month,), f"{same_said} It is {rm(its[0]['amount'])} each time. Ask whether they are for different shifts or places.", None, "", look=[why, "It is in no total."], **more)
        return [r for r in lines if id(r) not in gone]

    def price_only(self, site: str, role: str, months: tuple[str, ...], lines: list[dict[str, Any]], why: str) -> None:
        """The attendance cannot be used for this line. The price still can be, and it is said what was not checked."""
        for m in months:
            self.leave_out(self.at(site, role), why, m)
        lines = self._copies_of(lines, site, role, "It was not set against the attendance.")
        first = date(int(months[0][:4]), int(months[0][5:]), 1)
        last = month_end(date(int(months[-1][:4]), int(months[-1][5:]), 1))
        fits = [r for r in self.rates.get((site, role)) or self.rates.get((site, ""), ()) if r["from"] <= last and r["to"] >= first]
        if not fits or self.basis.get(site) not in ("hour", "shift", "head"):
            return
        low, high = min(r["rate"] for r in fits), max(r["rate"] for r in fits)
        for word, wrong, agreed, bucket in (("too much", [r for r in lines if r["rate"] and r["hours"] > 0 and r["rate"] > high], high, "back"), ("too little", [r for r in lines if r["rate"] and r["hours"] > 0 and r["rate"] < low], low, "bill")):
            wrong = [r for r in wrong if not billing_head.is_ot(r)]
            money = sum((q(r["hours"] * abs(r["rate"] - agreed)) for r in wrong), ZERO)
            if money >= 1:
                got = ", ".join(dict.fromkeys(rm(r["rate"]) for r in wrong))
                self.add(3, months, f"{self.at(site, role)}, {when(months)}: billed at {got}, agreed {rm(agreed)}. {rm(money)} {word}.", money, bucket, look=["Only the price was compared, not the quantity."], client=self.client.get(site, ""), site=site, role=role, label=word, lines=[{"what": "rate difference", "hours": None, "rate": None, "amount": q(money)}] if bucket == "bill" else [], rows={"Invoice lines": _rows(wrong), "Agreed rate": _rows(fits)})

    # subcontractors

    def _subs(self) -> None:
        self.month_bills: list[tuple[str, str, str, list[dict[str, Any]]]] = []
        if self.pay and "subs" not in self.have:
            return
        if "subs" not in self.have:
            self.not_done.append("No subcontractor bills: their hours, their rates and bills sent twice were not checked.")
            return
        shown: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
        vendors = set()
        for a in self.att:
            who = a.get("employer", "")
            vendors.add(who)
            m = month_of(a["date"])
            shown[who, a["site"], a["role"], m].append(a)
            shown[who, a["site"], "*", m].append(a)
        groups: dict[tuple[str, str, str, tuple[str, ...]], list[dict[str, Any]]] = defaultdict(list)
        for r in self.data["subs"]:
            if not self._place(r, "subs"):
                continue
            if r["missing"]:
                self.outside.append({"src": r["src"], "why": f"This bill also covers {when(tuple(r['missing']))}, and there is no attendance for that. It was not compared."})
                continue
            groups[r["vendor"], r["site"], "" if r["site"] in self.monthly else r["role"], tuple(r["in"])].append(r)
        agreed_any = any(r["agreed"] is not None for r in self.data["subs"])
        if not agreed_any:
            self.not_done.append("The subcontractor bills carry no agreed rate, so their rates were not checked.")
        for (vendor, site, role, months), bills in sorted(groups.items()):
            if site in self.monthly:
                self.month_bills.append((site, months[0], vendor, bills))
                continue
            work = [a for m in months for a in shown.get((vendor, site, role or "*", m), ())]
            have = sum((a["hours"] + a["ot_hours"] for a in work), ZERO)
            at = f"{vendor}, {self.at(site, role or 'no role named')}, {when(months)}"
            base: dict[str, Any] = {"client": self.client.get(site, ""), "site": site, "role": role, "who": vendor}
            look: list[str] = []
            if vendor not in vendors:
                look.append(f"No attendance row anywhere names {vendor} as the employer. The name may be written another way.")
            if any(b["kind"] == "attendance" and self.name("site", b.get("site", "")) in (self.real(site), "") for b in self.bad):
                look.append("Some attendance rows could not be read, and one of them may show these hours.")
            copies: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
            for b in bills:
                if b["hours"] + b["ot_hours"] > 0:
                    copies[b["period"], b["hours"], b["ot_hours"], b["amount"]].append(b)
            spare = sum((b["hours"] + b["ot_hours"] for b in bills), ZERO) - have
            dropped: set[int] = set()
            for same in copies.values():
                size = same[0]["hours"] + same[0]["ot_hours"]
                n = min(len(same) - 1, int(spare // size)) if spare > 0 else 0
                if n <= 0:
                    continue
                spare -= n * size
                dropped |= {id(b) for b in same[len(same) - n :]}
                numbers = sorted({b.get("bill_no", "") for b in same})
                self.add(7, months, f"{at}: the same bill line was sent {len(same)} times ({', '.join(x for x in numbers if x) or 'no bill number'}). Hold {rm(n * same[0]['amount'])}.", n * same[0]["amount"], "hold", look=look + ([] if len(numbers) == 1 and numbers[0] else ["The two carry different bill numbers. Ask which is meant."]), label="sub " + numbers[0], rows={"Subcontractor bill": _rows(same), "Attendance": _rows(work)}, **base)
            kept = [b for b in bills if id(b) not in dropped]
            excess = max(ZERO, sum((b["hours"] + b["ot_hours"] for b in kept), ZERO) - have)
            left, held, over, over_hours, dearest = excess, ZERO, ZERO, ZERO, []
            for b in reversed(kept):
                size = b["hours"] + b["ot_hours"]
                rate = b["amount"] / size if size else ZERO
                take = min(left, max(ZERO, size))
                left -= take
                held += take * rate
                if b["agreed"] is not None and size and rate - b["agreed"] > CENT / 2:
                    over += q((size - take) * (rate - b["agreed"]))
                    over_hours += size - take
                    dearest.append(b)
            rows = {"Subcontractor bill": _rows(bills), "Attendance": _rows(work)}
            if excess > 0:
                self.add(6, months, f"{at}: charged {hrs(excess + have)}, attendance shows {hrs(have)}. Hold {rm(held)}.", held, "hold", look=look, rows=rows, **base)
            if over > 0:
                b = dearest[0]
                self.add(8, months, f"{at}: charged {rm(b['amount'] / (b['hours'] + b['ot_hours']))} an hour, agreed {rm(b['agreed'])}. Hold {rm(over)} on {hrs(over_hours)}.", over, "hold", rows=rows, **base)

    # pay

    def _pay(self) -> None:
        if self.pay and "pay" not in self.have:
            return
        if "pay" not in self.have:
            self.not_done.append("No pay list: whether each worker was paid for every hour was not checked.")
            return
        paid: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for r in self.data["pay"]:
            got = self._window(r) if r["period"] or r["dated"] else ([self.main], [])
            if got and got[0]:
                paid[r["worker"].casefold(), got[0][0]].append(r)
        months = {m for _, m in paid}
        worked: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        if any(a.get("grid") or a["site"] in self.monthly or self.basis.get(a["site"]) == "shift" for a in self.att):
            self.not_done.append("Pay was not checked for sites with an attendance grid or a price by shift or month: they have no hours to set against the pay list.")
        for a in self.att:
            if a["approved"] and not a.get("grid") and a["site"] not in self.monthly and self.basis.get(a["site"]) != "shift":
                worked[a["worker"].casefold(), month_of(a["date"])].append(a)
        listed = {w for w, _ in paid}
        unread = [b for b in self.bad if b["kind"] == "pay"]
        for (who, m), work in sorted(worked.items()):
            its = paid.get((who, m), [])
            own = work[0].get("employer", "").strip().lower() in OWN_WORDS
            if m not in months or not its and not own and who not in listed:
                continue
            did = sum((a["hours"] + a["ot_hours"] for a in work), ZERO)
            was_paid = sum((p["hours"] + p["ot_hours"] for p in its), ZERO)
            if was_paid >= did:
                continue
            name, site = work[0]["worker"], work[0]["site"]
            look = ["Some pay rows could not be read."] if unread else []
            if not its:
                look.append("This worker is not on the pay list at all. The list may leave some people out.")
            if (who, m) in self.odd_workers:
                look.append("Some attendance rows of this worker look wrong.")
            self.add(11, (m,), f"{name} worked {hrs(did)} in {month_name(m)} and was paid for {hrs(was_paid)}. {hrs(did - was_paid)} not paid.", None, "", hours={"unpaid": did - was_paid}, client=self.client.get(site, ""), site=site, who=name, label="pay", look=look, rows={"Pay list": _rows(its), "Attendance": _rows(work)})

    def _skipped(self) -> None:
        if any(a.get("clocked") for a in self.att) and any(b == "hour" for b in self.basis.values()):
            self.not_done.append("The hours were worked out from time in and time out. The file does not say how long the breaks were, so they are counted as hours worked.")
        if not self.overtime_column:
            self.not_done.append("The attendance has no overtime column, so overtime was not checked.")


def totals(findings: Iterable[dict[str, Any]], answers: dict[str, Any], month: str) -> dict[str, Decimal]:
    out = dict.fromkeys(BUCKETS, ZERO)
    for f in findings:
        if f["month"] == month and f["bucket"] and (answers.get(f["id"]) or {}).get("answer") != "no":
            out[f["bucket"]] += f["money"]
    return out


# -- the book: files, what the person confirmed, and what she said about each finding ----------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, data BLOB NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS maps (file INTEGER NOT NULL, sheet TEXT NOT NULL, kind TEXT NOT NULL, map TEXT NOT NULL, PRIMARY KEY (file, sheet));
CREATE TABLE IF NOT EXISTS names (kind TEXT NOT NULL, variant TEXT NOT NULL, canon TEXT NOT NULL, PRIMARY KEY (kind, variant));
CREATE TABLE IF NOT EXISTS answers (id TEXT PRIMARY KEY, answer TEXT NOT NULL, reason TEXT NOT NULL, money TEXT NOT NULL, by TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS typed (site TEXT NOT NULL, role TEXT NOT NULL, rate TEXT NOT NULL, ot_rate TEXT NOT NULL, by TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (site, role));
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
MOST_FILES = 40
FILE, TRY = "billing.db", "billing-try.db"
ANSWERS = ("agree", "no", "later", "")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _short(d: date) -> str:
    return f"{d.day} {d.strftime('%b')}"


def said_value(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        v = v.date() if not (v.hour or v.minute) else v
    if isinstance(v, date) and not isinstance(v, datetime):
        return f"{v.day} {v.strftime('%b %Y')}"
    if isinstance(v, float):
        return f"{v:,.4f}".rstrip("0").rstrip(".")
    return str(v)


def source(src: tuple[str, str, int, list[str], list[Any]]) -> dict[str, Any]:
    file, sheet, n, columns, cells = src
    return {"file": file, "sheet": sheet, "row": n, "cells": [[c, said_value(v)] for c, v in zip(columns, cells, strict=False) if said_value(v) != ""]}


#: what the one who writes the bill is called in the papers of the one who pays it, and the other way round
_THEY_BILL = set("contractor|contractor name|service provider|provider|guard company|security company|cleaning company|firm|kontraktor|nama kontraktor|syarikat|nama syarikat|syarikat kawalan|vendor|vendor name|supplier|supplier name|pembekal".split("|"))
_I_BILL = set("client|client name|customer|customer name|bill to|debtor|debtor name|account name|pelanggan|nama pelanggan|nama klien".split("|"))


def guess_side(tables: list[dict[str, Any]]) -> str:
    """"pay" when the price list or the bills name a contractor, "send" when they name a client, nothing when they do not say."""
    heads = {billing_read.head_key(c) for t in tables if t["kind"] in ("rates", "invoices") for c in t["columns"]}
    kinds = {t["kind"] for t in tables}
    pay, send = bool(heads & _THEY_BILL) or "subs" in kinds and "invoices" not in kinds, bool(heads & _I_BILL)
    return "" if pay == send else "pay" if pay else "send"


def one_place(tables: list[dict[str, Any]], said: bool) -> str:
    """The name of the only place these files are about, when some of them do not name it. Nothing when they name more than one,
    or when a column nobody knows may be the place: then the page asks. ``said``: the person said that it is all one place."""
    used = [t for t in tables if t["kind"] in ("rates", "attendance", "invoices", "subs")]
    without = [t for t in used if t["kind"] in ("rates", "attendance") and "site" in billing_read.missing(t["kind"], t["map"], t.get("above", ()))]
    if not without:
        return ""
    names: dict[str, str] = {}
    for t in used:
        at = t["map"].get("site")
        for name in [cells[at] for _, cells in t["rows"] if at is not None and at < len(cells)] + [above.get("site") for _, above in t.get("above", ())]:
            if name and str(name).strip():
                names.setdefault(key(str(name)), " ".join(str(name).split()))
    if not said and (len(names) > 1 or names and any(t["kind"] == "attendance" for t in without)):
        return ""  # one roster says "Factory" and another says nothing: that may be the Store, so it is asked
    if not said:
        for t in without:
            for i, head in enumerate(t["columns"]):
                if i in t["map"].values() or billing_read.head_key(head) in _NO_PLACE:
                    continue
                values = [str(cells[i]).strip() for _, cells in t["rows"] if i < len(cells) and cells[i] is not None and str(cells[i]).strip()]
                if values and not any(re.fullmatch(r"[\d.,:/\s-]+", v) for v in values) and 1 < len(set(values)) <= max(2, len(values) // 2):
                    return ""
    return next(iter(names.values())) if len(names) == 1 else ONE_PLACE


#: columns with words in them that are never the building
_NO_PLACE = {billing_read.head_key(w) for w in "remarks|remark|note|notes|comment|catatan|ulasan|supervisor|signature|sign|signed by|tandatangan|bank|approved by|contact|phone|gender|race|nationality|id|ic no|day|hari|currency".split("|")}


def may_be_asked(t: dict[str, Any]) -> bool:
    """A table whose headings we do not know, but which can be one of the papers: the person is asked instead of refused."""
    return bool(t["rows"]) and len(t["columns"]) >= 4


def unread_rows(bad: list[dict[str, Any]], of: int) -> dict[str, Any]:
    """How many rows of a sheet could not be read, and why, with one example for each reason."""
    kinds: dict[str, dict[str, Any]] = {}
    for b in bad:
        _, _, n, columns, cells = b["src"]
        why = b["why"].rstrip(".")
        one = kinds.setdefault(re.sub(r"['\"\d].*", "", why), {"why": why, "count": 0, "row": n, "example": ", ".join(f"{c} {said_value(v)}" for c, v in zip(columns, cells, strict=False) if said_value(v).strip())[:140]})
        one["count"] += 1
    return {"count": len(bad), "of": of, "why": sorted(kinds.values(), key=lambda k: -k["count"])[:4]}


class Book:
    """One company's billing check: ``billing.db``. The made-up company has its own file, so nothing of it mixes with yours.

    Each company has its own folder. Two companies never share a billing file.
    """

    def __init__(self, folder: Path, name: str = FILE) -> None:
        self.root = Path(folder)
        self.path = self.root / name
        self.lock = threading.RLock()
        self._parsed: dict[int, tuple[str, list[dict[str, Any]]]] = {}
        self._cache: dict[str, Any] | None = None

    @contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.path, timeout=30)
            try:
                with conn:
                    conn.executescript(_SCHEMA)
                    yield conn
                    if conn.total_changes:
                        self._cache = None
            finally:
                conn.close()

    @property
    def any(self) -> bool:
        if not self.path.exists():
            return False
        with self.db() as db:
            return bool(db.execute("SELECT 1 FROM files LIMIT 1").fetchone())

    def _set(self, db: sqlite3.Connection, name: str, value: str) -> None:
        db.execute("INSERT INTO settings VALUES (?, ?) ON CONFLICT (name) DO UPDATE SET value = excluded.value", (name, value))

    def add_file(self, name: str, data: bytes) -> dict[str, Any]:
        name = re.split(r"[/\\]", name)[-1].strip()[:120] or "file"
        try:
            tables = billing_read.tables(name, data)
        except FileError as exc:
            raise BillingError(f"{name}: {exc}") from None
        unknown = not any(t["kind"] for t in tables)
        if unknown and not any(may_be_asked(t) for t in tables):
            raise BillingError(f"{name} does not look like rates, attendance, invoices, subcontractor bills or a pay list, so it was not added. It needs headings such as Site, Date, Hours, Amount.")
        with self.db() as db:
            if db.execute("SELECT COUNT(*) FROM files").fetchone()[0] >= MOST_FILES:
                raise BillingError("There are too many files already. Start the month again.")
            same = db.execute("SELECT name FROM files WHERE data = ?", (data,)).fetchone()
            if same:
                raise BillingError(f"{name} is the same file as {same[0]}, which is already here. It was not added twice.")
            db.execute("DELETE FROM maps WHERE file IN (SELECT id FROM files WHERE name = ?)", (name,))
            replaced = db.execute("DELETE FROM files WHERE name = ?", (name,)).rowcount > 0  # a corrected copy takes the old one's place
            fid = db.execute("INSERT INTO files (name, data, at) VALUES (?, ?, ?)", (name, data, _now())).lastrowid
            self._set(db, "confirmed", "")
        self._parsed[int(fid or 0)] = (name, tables)
        said = f"{name} took the place of the earlier file with the same name. If they are two halves of the month, give them different names and add both." if replaced else ""
        if unknown:
            said = " ".join(x for x in (said, f"The headings of {name} are new here. Say on the page what it is and which column is which.") if x)
        return {"id": fid, "name": name, "kinds": [KINDS[t["kind"]] for t in tables if t["kind"]], "note": said}

    def remove_file(self, fid: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM files WHERE id = ?", (fid,))
            db.execute("DELETE FROM maps WHERE file = ?", (fid,))
            self._set(db, "confirmed", "")
        self._parsed.pop(fid, None)

    def clear(self) -> None:
        """Start again. What was said about names and findings is kept for next month."""
        with self.db() as db:
            db.execute("DELETE FROM files")
            db.execute("DELETE FROM maps")
            self._set(db, "confirmed", "")
            self._set(db, "leave", "")
            self._set(db, "date_rule", "")
            self._set(db, "undated", "")
            self._set(db, "one_place", "")
            self._set(db, "no_use", "")
        self._parsed.clear()

    def _tables(self, db: sqlite3.Connection) -> list[tuple[int, str, list[dict[str, Any]]]]:
        out = []
        said = db.execute("SELECT value FROM settings WHERE name = 'side'").fetchone()
        chosen = {(f, s): (k, json.loads(m)) for f, s, k, m in db.execute("SELECT file, sheet, kind, map FROM maps")}
        for fid, name in db.execute("SELECT id, name FROM files ORDER BY id").fetchall():
            if fid not in self._parsed:
                raw = db.execute("SELECT data FROM files WHERE id = ?", (fid,)).fetchone()[0]
                self._parsed[fid] = (name, billing_read.tables(name, raw))
        pays = (said[0] if said and said[0] else guess_side([t for _, ts in self._parsed.values() for t in ts])) == "pay"
        for fid, name in db.execute("SELECT id, name FROM files ORDER BY id").fetchall():
            tables = []
            for t in self._parsed[fid][1]:
                if (fid, t["sheet"]) in chosen:
                    kind, mapping = chosen[fid, t["sheet"]]
                    t = {**t, "kind": kind, "map": mapping, "unsure": [], "said": True}
                if pays and t["kind"] == "subs":  # for the one who pays, the guard firm's bill is the invoice
                    renamed = {"vendor": "client", "bill_no": "invoice_no"}
                    fields = {*NEEDS["invoices"], *MAY["invoices"]}
                    head = [billing_read.head_key(c) for c in t["columns"]]
                    guessed, unsure = billing_read.guess_map(head, "invoices")
                    mine = {renamed.get(f, f): i for f, i in t["map"].items() if renamed.get(f, f) in fields}
                    t = {**t, "kind": "invoices", "map": {**{f: i for f, i in guessed.items() if i not in mine.values()}, **mine}, "unsure": [u for u in unsure if u not in mine]}
                tables.append(t)
            out.append((fid, name, tables))
        return out

    def state(self) -> dict[str, Any]:
        """Everything the page needs, worked out once and kept until something changes."""
        with self.lock:
            if self._cache is None:
                with self.db() as db:
                    state = self._state(db)
                self._cache = state
            return self._cache

    def _state(self, db: sqlite3.Connection) -> dict[str, Any]:
        settings = dict(db.execute("SELECT name, value FROM settings"))
        known = {(k, v): c for k, v, c in db.execute("SELECT kind, variant, canon FROM names")}
        typed = {(s, r): {"rate": Decimal(a), "ot_rate": Decimal(o) if o else None, "by": b} for s, r, a, o, b, _ in db.execute("SELECT * FROM typed")}
        answers = {i: {"answer": a, "reason": r, "money": m, "by": b} for i, a, r, m, b, _ in db.execute("SELECT * FROM answers")}
        data: dict[str, list[dict[str, Any]]] = defaultdict(list)
        bad: list[dict[str, Any]] = []
        columns: dict[str, set[str]] = defaultdict(set)
        files, skipped, asks_date, ready = [], [], False, True
        dates_from: Counter[str] = Counter()
        codes: dict[str, str] = json.loads(settings.get("codes") or "{}")
        unknown: dict[str, dict[str, Any]] = {}
        read = self._tables(db)
        side = settings.get("side", "") or guess_side([t for _, ts in self._parsed.values() for t in ts])
        same_place = settings.get("one_place") == "yes"
        only = one_place([t for _, _, ts in read for t in ts], same_place)
        for fid, name, tables in read:
            sheets = []
            strange = not any(t["kind"] or t.get("said") for t in tables)
            for t in tables:
                if only and same_place:  # what stands under Site is a gate or a floor, the person says
                    t = {**t, "one_place": only, "map": {f: i for f, i in t["map"].items() if f != "site"}, "above": [(n, {k: v for k, v in said.items() if k != "site"}) for n, said in t.get("above", ())]}
                elif only and "site" not in t["map"]:
                    t = {**t, "one_place": only}
                missing = billing_read.missing(t["kind"], t["map"], t.get("above", ()), only)
                sheets.append(
                    {
                        "sheet": t["sheet"], "kind": t["kind"], "header_row": t["header_row"], "rows": len(t["rows"]), "columns": t["columns"], "map": t["map"], "missing": missing, "unsure": t["unsure"], "ask": strange and may_be_asked(t),
                        "guesses": {k: billing_read.guess_map(t["columns"], k)[0] for k in KINDS if k != t["kind"]},
                        "example": [said_value(v) for v in (t["rows"][0][1] if t["rows"] else [])], "grid": {k: v for k, v in t.get("grid", {}).items() if k != "legend"},
                    }
                )  # fmt: skip
                if strange and may_be_asked(t):
                    ready = False
                    continue
                if not t["kind"]:
                    skipped.append(f"{name}, sheet {t['sheet']}: not one of the five kinds of file, so it was not used.")
                    continue
                if missing or t["unsure"]:
                    ready = False
                    continue
                if t["totals"]:
                    skipped.append(f"{name}, sheet {t['sheet']}: rows of totals were left out (row {', '.join(str(n) for n in t['totals'][:8])}{' and more' if len(t['totals']) > 8 else ''}).")
                skipped += t.get("notes", [])
                if t["kind"] == "attendance" and "mark" in t["map"]:
                    legend = t["grid"]["legend"] if t.get("grid") else {}
                    for n, cells in t["rows"]:
                        mark = cells[t["map"]["mark"]]
                        if not t.get("grid") and mark in (None, ""):
                            continue
                        code, meaning = billing_read.mark_of(mark, {**legend, **codes})[:2]
                        if not meaning:
                            found = unknown.setdefault(code, {"code": code, "count": 0, "example": f"{t['sheet']}, row {n}, {cells[t['map']['worker']]}"})
                            found["count"] += 1
                aside: list[str] = []
                good, not_read = billing_read.rows(t, name, codes, aside)
                skipped += aside
                sheets[-1]["unread"] = unread_rows(not_read, len(t["rows"]))
                for r in good:
                    if r.get("taken") and not r.get("tax_line"):
                        dates_from[f"{name}, sheet {t['sheet']}: the lines have no date of their own. It was taken from {r['taken']}."] += 1
                data[t["kind"]] += good
                bad += not_read
                columns[t["kind"]] |= set(t["map"])
                if t["kind"] in ("invoices", "subs") and any(not r["period"] and r["dated"] for r in good):
                    asks_date = True
            files.append({"id": fid, "name": name, "sheets": sheets})
        skipped += list(dates_from)[:20]
        asked = proposals(data, known)
        have = sorted(k for k in KINDS if data.get(k))
        ready = ready and "attendance" in have and "invoices" in have and not unknown
        chosen: dict[str, str] = json.loads(settings.get("ways") or "{}")
        left = {**json.loads(settings.get("basis") or "{}"), **json.loads(settings.get("ways_left") or "{}")}
        sites = self._bases(data, known, chosen, left)
        basis = {k: v["chosen"] or v["guess"] for v in sites for k in v["keys"]}
        answered = all(v["sure"] or v["chosen"] or v["left"] for v in sites)
        out: dict[str, Any] = {
            "one_place": only, "files": files, "have": have, "asks": asked, "ready": ready, "asks_date": asks_date, "date_rule": settings.get("date_rule", ""), "confirmed": bool(settings.get("confirmed")) and ready and answered,
            "side": side, "side_said": bool(settings.get("side")), "sides": SIDES, "basis": sites, "codes": list(unknown.values())[:20], "bases": BASES, "meanings": billing_read.MEANINGS, "leave": settings.get("leave", ""),
            "not_read": [{"file": b["src"][0], "sheet": b["src"][1], "row": b["src"][2], "why": b["why"]} for b in bad], "skipped": skipped,
            "remembered": sum(1 for (k, v), c in known.items() if c and v != c), "run": None, "answers": answers, "typed": [{"site": s, "role": r, "rate": str(t["rate"]), "ot_rate": str(t["ot_rate"] or ""), "by": t["by"]} for (s, r), t in sorted(typed.items())],
        }  # fmt: skip
        if out["confirmed"]:
            deduct = {k: Decimal(v) for k, v in json.loads(settings.get("deduct") or "{}").items()}
            run = Run(data, bad, known, open_names=asked, date_rule=settings.get("date_rule", ""), columns=columns, typed=typed, basis=basis, deduct=deduct, leave=settings.get("leave", ""), days=settings.get("days", ""), side=side, undated=json.loads(settings.get("undated") or "{}"))
            if only:
                run.not_done.insert(0, (f"You said that all of it is one place, {only}." if same_place else f"The price list names no building, so it was taken for {only}.") if only != ONE_PLACE else "You said that all of it is one place, so names of buildings in the files were not used." if same_place else "No file names a building, so all of them were taken as one place.")
            out["run"] = run
            history = json.loads(settings.get("runs") or "{}")
            for m in run.months:
                history[m] = {k: str(v) for k, v in totals(run.findings, answers, m).items()}
            self._set(db, "runs", json.dumps(history))
            out["history"] = history
        return out

    def _bases(self, data: dict[str, list[dict[str, Any]]], known: dict[tuple[str, str], str], chosen: dict[str, str], left: dict[str, str]) -> list[dict[str, Any]]:
        """How each line (a service at a building) seems to be charged, lines with the same answer together.

        ``chosen`` is what a person picked, and it wins. ``left`` is a suggestion a person saw and did not touch: it only counts as
        long as the suggestion is still the same. When the columns are read better and the suggestion changes, it is gone."""
        ticked = {(a["kind"], n): a["to"] for a in proposals(data, known) if a["join"] for n in a["names"]}  # as the page offers them
        rows = tidy(data, {**known, **ticked})
        rows["invoices"] = [r for r in rows["invoices"] if not r.get("tax_line")]
        placed = billing_lines.Placed(rows, key)
        rates: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        lines: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for r in placed.data["rates"]:
            rates[r["site"], r.get("role", "")].append(r)
        for r in placed.data["invoices"]:
            lines[r["site"], r.get("role", "")].append(r)
        loose = [u["r"] for u in placed.unplaced if u["kind"] == "invoices" and not u["site"]]
        groups: dict[tuple[str, bool, str, str, bool], list[tuple[str, str, str]]] = defaultdict(list)
        marks: set[str] = set()
        timed: set[str] = set()
        for r in placed.data["attendance"]:
            if r.get("mark", "present") == "present":
                (marks if r.get("no_hours") else timed).add(r["site"])
        for site, roles in sorted(placed.roles.items()):
            for role in roles:
                k = placed.key_of(site, role, key)
                price = rates.get((site, role)) or rates.get((site, ""), [])
                its = lines.get((site, role)) or lines.get((site, ""), []) if len(roles) > 1 else [r for (s, _), v in lines.items() if s == site for r in v]
                if not price and not its and (rates or not loose) and len(placed.roles) > 1:
                    continue  # it stands in the attendance only: there is nothing to say how it is charged
                guess, sure, why = billing_head.guess(price, its or ([] if price else loose), site in marks - timed)
                groups[guess, sure, why, chosen.get(k) or chosen.get(key(site), ""), (left.get(k) or left.get(key(site))) == guess].append((site, role, k))
        out = []
        for (guess, sure, why, said, seen_), same_way in sorted(groups.items()):
            count = Counter(site for site, _, _ in same_way)
            whole = {site for site, n in count.items() if n == len(placed.roles[site])}  # every service of the building is charged this way
            names = [site if len(placed.roles[site]) == 1 else f"{site}, {role}" for site, role, _ in same_way]
            shown = list(dict.fromkeys(site if site in whole else name for (site, _, _), name in zip(same_way, names, strict=True)))
            out.append({"guess": guess, "sure": sure, "why": why, "chosen": said, "left": seen_, "keys": [k for *_, k in same_way], "sites": shown, "lines": [{"key": k, "name": n} for (*_, k), n in zip(same_way, names, strict=True)]})
        return out

    def set_basis(self, keys: list[str], basis: str) -> None:
        if basis not in BASES:
            raise BillingError("Choose per hour, per shift, per person or a fixed price.")
        with self.db() as db:
            had = json.loads(dict(db.execute("SELECT name, value FROM settings")).get("ways") or "{}")
            self._set(db, "ways", json.dumps({**had, **dict.fromkeys(keys[:500], basis)}))

    def set_deduct(self, value: str) -> None:
        """What comes off for one missed shift, for the sites whose contract file does not say."""
        try:
            got = billing_read.number(value, "The amount")
        except billing_read.Bad as exc:
            raise BillingError(str(exc)) from None
        run = self.state().get("run")
        if run is None or got is None or not 0 <= got <= 100_000:
            raise BillingError("Type the amount for one missed shift as a number, such as 100.")
        with self.db() as db:
            had = json.loads(dict(db.execute("SELECT name, value FROM settings")).get("deduct") or "{}")
            self._set(db, "deduct", json.dumps({**had, **{key(s): str(got) for s in run.ask_deduct}}))

    def set_days(self, value: str) -> None:
        if value not in ("30.5", "real", ""):
            raise BillingError("Choose 30.5 days or the days of the month.")
        with self.db() as db:
            self._set(db, "days", value)

    def set_undated(self, places: dict[str, str]) -> None:
        """The month of the lines that carry no date: a month of the attendance, or "none" for another month."""
        if not places or not all(re.fullmatch(r"none|\d{4}-(0[1-9]|1[0-2])", v) for v in places.values()):
            raise BillingError("Choose the month of these lines.")
        with self.db() as db:
            had = json.loads(dict(db.execute("SELECT name, value FROM settings")).get("undated") or "{}")
            self._set(db, "undated", json.dumps({**had, **{k[:400]: v for k, v in list(places.items())[:100]}}))

    def set_leave(self, value: str) -> None:
        if value not in ("yes", "no", ""):
            raise BillingError("Answer yes or no.")
        with self.db() as db:
            self._set(db, "leave", value)

    def confirm(self, body: dict[str, Any]) -> None:
        shown = {k: g["guess"] for g in self.state()["basis"] if not g["chosen"] for k in g["keys"]}
        with self.db() as db:
            read = self._tables(db)
            files = {fid: {t["sheet"]: t for t in tables} for fid, _, tables in read}
            files_named = {fid: name for fid, name, _ in read}
            for one in body.get("sheets") or []:
                t = files.get(one.get("file"), {}).get(one.get("sheet"))
                kind, mapping = one.get("kind"), one.get("map")
                if t is not None and kind == "?":
                    continue  # not answered yet, and said below
                if t is None or kind not in ("", *KINDS) or not isinstance(mapping, dict):
                    raise BillingError("That file is not here any more. Reload the page.", 409)
                fields = {*NEEDS.get(kind, ()), *MAY.get(kind, ())}
                kept = {f: i for f, i in mapping.items() if f in fields and type(i) is int and 0 <= i < len(t["columns"])}
                used: dict[int, list[str]] = defaultdict(list)
                for f, i in kept.items():
                    used[i].append(f)
                for i, fs in used.items():
                    # a grid's mark is its hours, and one column often says both the service and the rest
                    if len(fs) > 1 and not (t.get("grid") and set(fs) == {"mark", "hours"}) and set(fs) != {"role", "desc"}:
                        raise BillingError(f'In {files_named[one["file"]]}, the column "{t["columns"][i]}" was chosen for {" and for ".join(billing_read.LABEL[f] for f in fs)}. Choose another column for one of them, or "Not in this file".')
                db.execute("INSERT OR REPLACE INTO maps VALUES (?, ?, ?, ?)", (one["file"], one["sheet"], kind, json.dumps(kept)))
            for one in sorted(body.get("names") or [], key=lambda o: bool(o.get("near"))):  # a joined pair has the last word
                kind, names, to = one.get("kind"), one.get("names"), one.get("to")
                if kind not in _NAMED or not isinstance(names, list) or not isinstance(to, str) or not all(isinstance(n, str) for n in names):
                    raise BillingError("Those names could not be read.")
                pair = one.get("near")
                if pair and one.get("join") is not True:
                    db.execute("INSERT OR REPLACE INTO names VALUES (?, ?, '')", (kind + "?", str(pair)))  # two different things, remembered
                    continue
                for n in names[:100]:
                    db.execute("INSERT OR REPLACE INTO names VALUES (?, ?, ?)", (kind, n, to if one.get("join") is True else " ".join(n.split())))
            if isinstance(body.get("basis"), dict):
                said = {str(k)[:200]: v for k, v in body["basis"].items() if v in BASES}
                # the same as the suggestion on the page is no choice of the person
                left = {k: v for k, v in said.items() if shown.get(k) == v}
                for name, now in (("ways", {k: v for k, v in said.items() if k not in left}), ("ways_left", left)):
                    had = json.loads(dict(db.execute("SELECT name, value FROM settings")).get(name) or "{}")
                    self._set(db, name, json.dumps({**had, **now}))
            if isinstance(body.get("codes"), dict):
                had = json.loads(dict(db.execute("SELECT name, value FROM settings")).get("codes") or "{}")
                self._set(db, "codes", json.dumps({**had, **{str(k)[:20].upper(): v for k, v in body["codes"].items() if v in billing_read.MEANINGS}}))
            if body.get("side") in SIDES:
                self._set(db, "side", body["side"])
            if body.get("one_place") is True:
                self._set(db, "one_place", "yes")
            if body.get("date_rule") in ("before", "same"):
                self._set(db, "date_rule", body["date_rule"])
            self._set(db, "confirmed", "1")
        state = self.state()
        if not state["ready"]:
            if state["codes"]:
                raise BillingError(f"Say what these attendance marks mean: {', '.join(c['code'] for c in state['codes'])}.")
            strange = [f["name"] for f in state["files"] if any(sh["ask"] for sh in f["sheets"])]
            if strange:
                raise BillingError(f"Say what {' and '.join(strange)} {'is' if len(strange) == 1 else 'are'}, or choose not to use {'it' if len(strange) == 1 else 'them'}.")
            message = missing_file({sh["kind"] for f in state["files"] for sh in f["sheets"]})
            open_ = [f"{billing_read.LABEL[c]} in {f['name']}" for f in state["files"] for sh in f["sheets"] for c in dict.fromkeys([*sh["missing"], *sh["unsure"]])]
            if "missing" in message or open_:
                raise BillingError(message if "missing" in message else f"Choose the columns that are still open: {', '.join(open_[:4])}{f' and {len(open_) - 4} more' if len(open_) > 4 else ''}.")
            empty = [f"{f['name']}: none of its {sh['unread']['of']:,} rows could be read. {sh['unread']['why'][0]['why']}, as in row {sh['unread']['why'][0]['row']} ({sh['unread']['why'][0]['example']})." for f in state["files"] for sh in f["sheets"] if sh.get("unread") and sh["unread"]["count"] == sh["unread"]["of"]]
            raise BillingError(" ".join(empty[:3]) + " Check which column is which." if empty else "No row of the attendance or of the bills could be read. Check which column is which.")
        # a sheet that was only understood now brings names and ways of charging nobody has seen yet
        new = bool(state["asks"]) and "names" in body
        if body.get("sheets") and (new or state["run"] is None):
            with self.db() as db:
                self._set(db, "confirmed", "")
            raise BillingError(f"Thank you, the files are clear now. Look at {'the names and at ' if new else ''}how each service is charged, then go on.")

    def set_side(self, side: str) -> None:
        if side not in SIDES:
            raise BillingError("Say whether you send these bills or pay them.")
        with self.db() as db:
            self._set(db, "side", side)

    def type_rate(self, site: str, role: str, rate: str, ot: str, who: str) -> None:
        """A person says what a post costs where no rate is agreed in the files. An empty rate takes it away."""
        if not rate.strip():
            with self.db() as db:
                db.execute("DELETE FROM typed WHERE site = ? AND role = ?", (site, role))
            return
        run = self.state().get("run")
        if run is None or not any(f["check"] == 5 and f["site"] == site and f["role"] == role for f in run.findings):
            raise BillingError("There are no unpriced hours there any more. Reload the page.", 409)
        try:
            price, over = billing_read.number(rate, "The rate"), billing_read.number(ot, "The overtime rate")
        except billing_read.Bad as exc:
            raise BillingError(str(exc)) from None
        if price is None or not 0 < price <= 100_000 or over is not None and not 0 < over <= 100_000:
            raise BillingError("Type the rate per hour as a number above 0, such as 14.50.")
        if over is not None and over <= 5:
            over = (price * over).quantize(Decimal("0.0001"))
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO typed VALUES (?, ?, ?, ?, ?, ?)", (site, role, str(price), "" if over is None else str(over), who, _now()))

    def forget_names(self) -> None:
        with self.db() as db:
            db.execute("DELETE FROM names")
            self._set(db, "confirmed", "")

    def answer(self, finding: str, answer: str, reason: str, who: str) -> None:
        run = self.state().get("run")
        found = next((f for f in run.findings if f["id"] == finding), None) if run else None
        if found is None:
            raise BillingError("That finding is not here any more. Reload the page.", 404)
        if answer not in ANSWERS:
            raise BillingError("Answer agree, no or later.")
        reason = " ".join(reason.split())[:300]
        if answer == "no" and not reason:
            raise BillingError("Say in a few words why it is not a problem. It is remembered.")
        with self.db() as db:
            if answer:
                db.execute("INSERT OR REPLACE INTO answers VALUES (?, ?, ?, ?, ?, ?)", (finding, answer, reason if answer == "no" else "", str(found["money"]), who, _now()))
            else:
                db.execute("DELETE FROM answers WHERE id = ?", (finding,))


# -- the one in use: the open company's folder, never another company's -----------------

_CURRENT: tuple[Book, Book] | None = None
_guard = threading.Lock()


def prepare(folder: Path) -> tuple[Book, Book]:
    """Another company's books, ready to use. Nothing changes until ``put``."""
    folder = Path(folder)
    if _CURRENT is not None and _CURRENT[0].root == folder:
        return _CURRENT
    return Book(folder), Book(folder, TRY)


def put(both: tuple[Book, Book]) -> None:
    global _CURRENT
    with _guard:
        _CURRENT = both


def configure(folder: Path) -> tuple[Book, Book]:
    both = prepare(folder)
    put(both)
    return both


def current() -> tuple[Book, Book]:
    """Yours, and the made-up one to try, for the company that is open now."""
    with _guard:
        if _CURRENT is not None:
            return _CURRENT
    from CortexOS.crew.config import load_settings

    return configure(load_settings().data_dir)


def before(answers: dict[str, Any], f: dict[str, Any]) -> str:
    """What was said about the same thing in an earlier month."""
    mine = f["id"].split("|")
    for other, a in sorted(answers.items(), reverse=True):
        theirs = other.split("|")
        if a["answer"] == "no" and len(theirs) == 6 and theirs[:4] == mine[:4] and theirs[5] == mine[5] and theirs[4] < mine[4]:
            return f"For {month_name(theirs[4].split(',')[-1])} you said this is not a problem: {a['reason']}"
    return ""


def checked(run: Run, month: str) -> str:
    """How much of the month was really compared: "all", "part" or "none". A sum that is wrong in itself needs no comparing."""
    if not any(m == month for _, m in run.compared):
        return "none"
    asked = any(u["month"] in ("", month) for u in (*run.unchecked, *run.unplaced)) or any(s["month"] == month for s in run.stops)
    unpriced = any(f["check"] == 5 and f["month"] == month for f in run.findings)
    return "part" if asked or unpriced or "rates" not in run.have else "all"


def headline(run: Run, month: str, t: dict[str, Decimal], shown: list[dict[str, Any]], unread: int) -> str:
    name = month_name(month)
    how = checked(run, month)
    loose = sum(1 for u in run.unplaced if u["month"] in ("", month))
    left = sum(1 for u in run.unchecked if u["month"] in ("", month))
    lines = lambda n: f"{n} {'line' if n == 1 else 'lines'}"  # noqa: E731
    if run.pay and t["back"] + t["hold"] > 0:
        return f"Do not pay {rm(t['back'] + t['hold'])} of the {name} bills yet"
    if not (t["bill"] or t["back"] or t["hold"]) and any(s["month"] == month for s in run.stops):
        return f"The figures for {name} need one answer first"
    if how == "none" and not (t["bill"] or t["back"] or t["hold"]):
        why = f"{lines(loose)} of the bills could not be placed" if loose else "the attendance and the bills could not be set against each other" if left else "there is no bill for it" if not run.month_has_bills(month) else "nothing in the files could be compared"
        return f"{name} could not be checked: {why}"
    if t["bill"] > 0 and run.pay:
        return f"Nothing to hold back in {name}. The bills are {rm(t['bill'])} below {'the contract' if 'rates' in run.have else 'the work in the attendance'}"
    if t["bill"] > 0:
        return f"{rm(t['bill'])} of work done in {name} has not been billed"
    if t["back"] > 0:
        return f"{rm(t['back'])} was billed for {name} that you may have to give back"
    if t["hold"] > 0:
        return f"Hold {rm(t['hold'])} from your subcontractors for {name}"
    look = f"{len(shown)} {'thing needs' if len(shown) == 1 else 'things need'} a look"
    if "rates" not in run.have:
        return f"The prices for {name} could not be checked, because there is no contract price list" + (f". {look[0].upper()}{look[1:]}" if shown else "")
    if loose or left:
        said = " and ".join(x for x in (f"{lines(loose)} of the bills could not be placed" if loose else "", f"{left} {'service' if left == 1 else 'services'} could not be compared" if left else "") if x)
        return f"Nothing wrong was found in the part of {name} that could be checked, but {said}" + (f", and {look}" if shown else "")
    if shown:
        return f"{'Nothing to hold back' if run.pay else 'No money is missing'} in {name}, but {look}"
    if unread:
        return f"Nothing wrong was found in {name}, but {unread} {'row' if unread == 1 else 'rows'} could not be read"
    return f"Nothing is wrong in {name}: what was worked matches what was billed"


def shown_line(u: dict[str, Any]) -> dict[str, Any]:
    r = u["r"]
    file, sheet, n, *_ = r["src"]
    said = r.get("desc", "").strip() or " ".join(x for x in (r.get("vendor", ""), r.get("invoice_no", "") or r.get("bill_no", "")) if x).strip()
    return {"file": file, "sheet": sheet, "row": n, "site": u["site"], "text": said or f"Row {n}", "amount": str(u["amount"]), "client": u["client"]}


def view(state: dict[str, Any], month: str = "") -> dict[str, Any]:
    """The state as JSON for the page."""
    out = {k: v for k, v in state.items() if k not in ("run", "answers", "history", "not_read")}
    out["not_read"], out["not_read_count"] = state["not_read"][:200], len(state["not_read"])
    out["kinds"] = {k: {"label": label, "fields": [[f, LABEL[f], f in NEEDS[k]] for f in (*NEEDS[k], *MAY[k])]} for k, label in KINDS.items()}
    if state["side"] == "pay":
        for k, label in PAY_KINDS.items():
            out["kinds"][k]["label"] = label
        for k in out["kinds"].values():
            k["fields"] = [[f, "Guard or cleaning firm" if f == "client" else label, need] for f, label, need in k["fields"]]
    out["asks"] = [{**a, "word": NAME_WORD[a["kind"]]} for a in state["asks"]]
    run: Run | None = state["run"]
    if run is None:
        return out
    answers, history = state["answers"], state["history"]
    month = month if month in run.months else run.main
    mine = [f for f in run.findings if f["month"] == month]
    t = totals(run.findings, answers, month)
    live = [f for f in mine if (answers.get(f["id"]) or {}).get("answer") != "no"]
    look = sum((f["money"] for f in live if f["bucket"] == "bill" and f["status"] == "look"), ZERO)
    earlier = max((m for m in history if m < month), default="")
    unpriced = [f for f in mine if f["check"] == 5 and f["hours"]]
    out["result"] = {
        "checked": checked(run, month), "unchecked": [{"what": u["what"], "why": u["why"]} for u in run.unchecked if u["month"] in ("", month)], "no_prices": "rates" not in run.have,
        "unplaced": [{**shown_line(u), "why": u["why"]} for u in run.unplaced if u["month"] in ("", month)],
        "monthly": bool(run.monthly), "side": "pay" if run.pay else "send", "ask_days": run.ask_days and not run.days,
        "sst": [{"client": c, "amount": str(q(sum((a for x, m, a, i in run.tax if (x, m, i) == (c, month, inside)), ZERO))), "inside": inside} for c, inside in sorted({(c, i) for c, m, _, i in run.tax if m == month})],
        "unpriced": [{"site": f["site"], "role": f["role"], "client": f["client"], "hours": str(sum(f["hours"].values(), ZERO))} for f in unpriced],
        "no_date": [{"place": place, "file": place.split("|")[0], "sheet": place.split("|")[1], "lines": len(rows), "month": run.undated.get(place) or run.main, "month_name": "another month" if run.undated.get(place) == "none" else month_name(run.undated.get(place) or run.main)} for place, rows in sorted(run.no_date.items())],
        "stops": [s for s in run.stops if s["month"] == month], "ask_deduct": [{"site": s, "value": str(v)} for s, v in sorted(run.ask_deduct.items())], "ask_leave": run.ask_leave and not state["leave"],
        "month": month, "month_name": month_name(month), "months": [[m, month_name(m)] for m in run.months], "headline": headline(run, month, t, live, len(state["not_read"])),
        "totals": {k: str(v) for k, v in t.items()}, "look_money": str(look), "not_done": run.not_done, "outside": [{"file": o["src"][0], "sheet": o["src"][1], "row": o["src"][2], "why": o["why"]} for o in run.outside[:200]],
        "clients": sorted({f["client"] for f in mine if f["client"]}), "last": {"month_name": month_name(earlier), "totals": history[earlier]} if earlier else None,
        "findings": [
            {
                **{k: f[k] for k in ("id", "check", "text", "bucket", "status", "why", "client", "site", "role", "pair", "typed")}, "money": str(f["money"]), "title": PAY_CHECKS.get(f["check"], CHECKS[f["check"]]) if run.pay else CHECKS[f["check"]], "unpaid": str(f["hours"].get("unpaid", "")),
                "answer": (answers.get(f["id"]) or {}).get("answer", ""), "reason": (answers.get(f["id"]) or {}).get("reason", ""), "before": before(answers, f),
            }
            for f in mine
        ],
    }  # fmt: skip
    return out


def detail(state: dict[str, Any], finding: str, most: int = 100) -> dict[str, Any]:
    run = state["run"]
    f = next((f for f in run.findings if f["id"] == finding), None) if run else None
    if f is None:
        raise BillingError("That finding is not here any more. Reload the page.", 404)
    return {
        "rows": [{"title": title, "count": len(rows), "rows": [source(s) for s in rows[:most]]} for title, rows in f["rows"].items() if rows],
        "lines": [{"what": x["what"], "hours": None if x["hours"] is None else str(q(x["hours"])), "rate": None if x["rate"] is None else str(q(x["rate"])), "amount": str(x["amount"]), "unit": x.get("unit", "hour")} for x in f["lines"]],
    }


# -- the Excel file ---------------------------------------------------------------


def row_ranges(rows: dict[str, list[Any]]) -> str:
    """"attendance.xlsx rows 4 to 9, 12; rates.xlsx row 6", from the rows behind a finding."""
    seen: dict[str, set[int]] = defaultdict(set)
    for sources in rows.values():
        for file, _, n, _, _ in sources:
            seen[file].add(n)
    out = []
    for file, numbers in seen.items():
        spans: list[list[int]] = []
        for n in sorted(numbers):
            if spans and n == spans[-1][1] + 1:
                spans[-1][1] = n
            else:
                spans.append([n, n])
        if not any(numbers):
            out.append(file)
            continue
        said = ", ".join(str(a) if a == b else f"{a} to {b}" for a, b in spans[:40])
        out.append(f"{file} {'row' if len(numbers) == 1 else 'rows'} {said}" + (" and more" if len(spans) > 40 else ""))
    return "; ".join(out)


def excel(state: dict[str, Any], month: str = "", made_up: bool = False) -> bytes:
    """Summary, one sheet per check with the rows behind, and the lines to invoice. Totals are live formulas."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Font

    run: Run | None = state["run"]
    if run is None:
        raise BillingError("Check the month first.", 409)
    answers = state["answers"]
    month = month if month in run.months else run.main
    mine = [f for f in run.findings if f["month"] == month]
    checks = sorted({f["check"] for f in mine})
    book = Workbook(write_only=True)
    bold, money = Font(bold=True), "#,##0.00"

    def sheet(name: str, widths: list[int]) -> Any:
        ws = book.create_sheet(name)
        for i, w in enumerate(widths):
            ws.column_dimensions["ABCDEFGHIJKL"[i]].width = w
        return ws

    def cell(ws: Any, value: Any, *, strong: bool = False, wrap: bool = False) -> Any:
        if isinstance(value, Decimal):
            c = WriteOnlyCell(ws, value=float(value))
            c.number_format = money
        elif isinstance(value, str) and not value.startswith("=SUM(") and not value.startswith(("=ROUND(", "='")):
            c = WriteOnlyCell(ws, value=ILLEGAL_CHARACTERS_RE.sub("", value)[:32000])
            c.data_type = "s"  # words from a file are never a formula
        else:
            c = WriteOnlyCell(ws, value=value)
            c.number_format = money
        if strong:
            c.font = bold
        if wrap:
            c.alignment = Alignment(wrap_text=True, vertical="top")
        return c

    def row(ws: Any, values: list[Any], **how: Any) -> None:
        ws.append([None if v is None else cell(ws, v, **how) for v in values])

    lines = [(f, x) for f in mine if f["bucket"] == "bill" and (answers.get(f["id"]) or {}).get("answer") != "no" for x in f["lines"]]
    ws = sheet("Below contract" if run.pay else "Lines to invoice", [24, 34, 20, 16, 10, 12, 14, 60, 70])
    qty = "Quantity" if any(x.get("unit", "hour") != "hour" for _, x in lines) else "Hours"
    row(ws, ["Client", "Site", "Role", "Period", qty, "Rate (RM)", "Amount (RM)", "Reason", "Source rows"], strong=True)
    for i, (f, x) in enumerate(lines, 2):
        amount = f"=ROUND(E{i}*F{i},2)" if x["hours"] is not None and x["rate"] is not None and q(x["hours"] * x["rate"]) == x["amount"] else x["amount"]
        unit = x.get("unit", "hour")
        why = CHECKS[f["check"]] + (f", {x['what']}" if x["what"] != "rate difference" else ", difference in price") + (f" (per {unit})" if unit not in ("hour", "") else "") + (". Please look first." if f["status"] == "look" else "") + (" Rate typed by a person." if f["typed"] else "") + (" MADE-UP, not real." if made_up else "")
        row(ws, [f["client"], f["site"], f["role"], when(f["months"]), None if x["hours"] is None else float(x["hours"]), x["rate"], amount, why, row_ranges(f["rows"])])

    summary = sheet("Summary", [44, 18, 18, 18])
    ends = {n: 2 + sum(1 for f in mine if f["check"] == n) for n in checks}  # the last finding row of each check's sheet
    title = f"Billing check, {month_name(month)}" + (" (MADE-UP COMPANY, not real figures)" if made_up else "")
    row(summary, [title], strong=True)
    row(summary, [])
    row(summary, ["", "Billed below the contract", "Do not pay, or ask back", "Hold from subcontractors"] if run.pay else ["", "You can bill", "May give back", "Hold from subcontractors"], strong=True)

    def total(col: str) -> str:
        return "=SUM(" + ",".join(f"'{SHEETS[n]}'!{col}{ends[n] + 1}" for n in checks) + ")" if checks else "=SUM(0)"

    row(summary, ["Total (the three are never set against each other)", total("G"), total("H"), total("I")], strong=True)
    row(summary, [])
    row(summary, ["By check"], strong=True)
    for n in checks:
        row(summary, [CHECKS[n], f"='{SHEETS[n]}'!G{ends[n] + 1}", f"='{SHEETS[n]}'!H{ends[n] + 1}", f"='{SHEETS[n]}'!I{ends[n] + 1}"])
    row(summary, [])
    first = "Below contract" if run.pay else "Lines to invoice"
    row(summary, [f"{first}, total", f"=SUM('{first}'!G2:G{1 + max(1, len(lines))})"])
    row(summary, [])
    for line in run.not_done:
        row(summary, ["Not checked: " + line])
    for u in run.unchecked:
        if u["month"] in ("", month):
            row(summary, [f"Not checked: {u['what']}. {u['why']}"])
    for u in run.unplaced:
        if u["month"] in ("", month):
            loose = shown_line(u)
            row(summary, [f"Could not place: {loose['text']}, {rm(Decimal(u['amount']))} ({loose['file']} row {loose['row']}). {u['why']}"])
    for c, m, amount, inside in run.tax:
        if m == month:
            row(summary, [f"SST {c}: {rm(amount)}, {'was inside the invoice amount and is taken out' if inside else 'on its own line and not compared'}."])
    for s in run.stops:
        if s["month"] == month:
            row(summary, [f"Left out: {s['client'] or ', '.join(s['sites'])}. Work and invoices are too far apart. Say how it is charged on the page."])
    for line in state["skipped"]:
        row(summary, [line])
    for t in state["typed"]:
        row(summary, [f"Rate typed by {t['by']}: {t['site']}, {t['role']}, RM {t['rate']} an hour" + (f", overtime RM {t['ot_rate']}" if t["ot_rate"] else "")])

    for n in checks:
        ws = sheet(SHEETS[n], [6, 26, 8, 26, 10, 70, 14, 14, 14, 16, 34])
        its = [f for f in mine if f["check"] == n]
        row(ws, [CHECKS[n]], strong=True)
        row(ws, ["No", "Guard or cleaning firm" if run.pay else "Client", "Month", "Site", "Role", "What was found", "Below contract" if run.pay else "Can bill", "Do not pay" if run.pay else "Give back", "Hold", "How sure", "Your answer"], strong=True)
        for i, f in enumerate(its, 1):
            a = answers.get(f["id"]) or {}
            out = a.get("answer") == "no"
            cells = [f["money"] if f["bucket"] == b and not out else None for b in BUCKETS]
            said = f"Not a problem: {a['reason']} ({rm(f['money'])})" if out else {"agree": "Agreed", "later": "Later"}.get(a.get("answer", ""), "")
            row(ws, [str(i), f["client"], f["month"], f["site"], f["role"], f["text"], *cells, "Sure" if f["status"] == "sure" else "Please look", said], wrap=True)
        last = 2 + len(its)
        row(ws, ["", "Total", None, None, None, None, f"=SUM(G3:G{last})", f"=SUM(H3:H{last})", f"=SUM(I3:I{last})"], strong=True)
        row(ws, [])
        row(ws, ["No", "File", "Row", "Sheet", "From", "What the row says"], strong=True)
        written = 0
        for i, f in enumerate(its, 1):
            for kind, sources in f["rows"].items():
                for s in sources:
                    if written >= 50_000:
                        break
                    written += 1
                    got = source(s)
                    row(ws, [str(i), got["file"], str(got["row"]), got["sheet"], kind, "; ".join(f"{k}: {v}" for k, v in got["cells"])])
        if written >= 50_000:
            row(ws, ["Only the first 50,000 rows are listed here."])

    if state["not_read"]:
        ws = sheet("Not read", [30, 20, 8, 80])
        row(ws, ["File", "Sheet", "Row", "Why it was not read"], strong=True)
        for b in state["not_read"]:
            row(ws, [b["file"], b["sheet"], str(b["row"]), b["why"]])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def deck(state: dict[str, Any], month: str, company: str, made_up: bool) -> dict[str, Any]:
    """A short deck for the deck engine: the money, and the biggest findings."""
    got = view(state, month)["result"]
    title = f"Billing check, {got['month_name']}"
    t = {k: rm(Decimal(v)) for k, v in got["totals"].items()}
    words = ("Below the contract", "Do not pay yet", "Hold") if got["side"] == "pay" else ("You can bill", "May give back", "Hold")
    top = [f for f in got["findings"] if f["answer"] != "no"][:8]
    slides = [
        {"layout": "cover", "kicker": "Made-up company" if made_up else "Month end", "title": title, "subtitle": got["headline"], "meta": [{"value": t[k], "label": w} for k, w in zip(BUCKETS, words, strict=True)]},
    ]
    if top:
        slides.append(
            {
                "layout": "table", "kicker": "Findings", "title": "The largest findings", "source": f"attendance, invoices and bills for {got['month_name']}",
                "blocks": [{"type": "table", "columns": [{"key": "what", "label": "What was found", "width": 0.7}, {"key": "money", "label": "Money", "width": 0.16}, {"key": "sure", "label": "How sure", "width": 0.14}], "rows": [{"what": f["text"][:150], "money": rm(Decimal(f["money"])) if Decimal(f["money"]) else "", "sure": "Sure" if f["status"] == "sure" else "Please look"} for f in top]}],
                "visual_exempt": "a list of findings",
            }
        )  # fmt: skip
    return {"kind": "deck", "meta": {"title": title, "org": company, "lang": "en"}, "style": {"pack": "consult", "seed": 3}, "slides": slides}
