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
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from CortexOS.crew import billing_head, billing_read
from CortexOS.crew.billing_head import BASES, WHOLE_MONTH
from CortexOS.crew.billing_read import KINDS, LABEL, MAY, NEEDS, FileError, month_end

ZERO = Decimal(0)
CENT = Decimal("0.01")
CHECKS = {
    1: "Worked, not billed", 2: "Billed more than worked", 3: "Billed at another rate", 4: "Overtime billed as normal", 5: "No agreed rate", 6: "Subcontractor charged more",
    7: "Charged twice", 8: "Subcontractor rate too high", 9: "Hours that cannot be", 10: "Hours not approved", 11: "Worker paid for fewer hours",
    12: "Extra person not billed", 13: "Missed shifts not taken off", 14: "Charged for a post nobody filled", 15: "No invoice at all", 16: "Too much taken off", 17: "Overtime", 18: "Your call: leave", 19: "Penalties not taken off", 20: "Attendance missing or not signed",
}  # fmt: skip
SHEETS = {1: "1 Not billed", 2: "2 Billed too much", 3: "3 Other rate", 4: "4 Overtime", 5: "5 No rate", 6: "6 Sub hours", 7: "7 Twice", 8: "8 Sub rate", 9: "9 Impossible", 10: "10 Not approved", 11: "11 Pay", 12: "12 Extra person", 13: "13 Not taken off", 14: "14 Post not filled", 15: "15 No invoice", 16: "16 Too much off", 17: "17 Overtime", 18: "18 Leave", 19: "19 Penalties", 20: "20 Attendance"}
BUCKETS = ("bill", "back", "hold")
#: the same check read by the one who pays the bill
PAY_CHECKS = {1: "Billed below the contract", 2: "Billed for guards or cleaners who were not there", 3: "More than the contract", 12: "Extra people, not billed", 13: "Billed for people who were not there", 14: "Billed for guards who were not there", 15: "No invoice yet", 16: "Taken off too much", 19: "Penalties not taken off"}
SIDES = {"send": "I send these bills to my clients", "pay": "I pay them: guards or cleaners work for me"}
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

    Capitals, spaces and "Sdn Bhd" are offered ticked. A likely typing mistake is offered without a tick.
    """
    out: list[dict[str, Any]] = []
    for kind, places in _NAMED.items():
        seen: Counter[str] = Counter()
        order: dict[str, int] = {}
        for rank, (file, field) in enumerate(places):
            for r in data.get(file, ()):
                name = r.get(field)
                if name and name.strip() and not (field == "employer" and name.strip().lower() in OWN_WORDS):
                    seen[name] += 1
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
        for i, a in enumerate(keys):
            for b in keys[i + 1 :]:
                if near(a, b) and (kind + "?", f"{a}|{b}") not in known:
                    names = sorted(groups[a] + groups[b], key=best)
                    out.append({"kind": kind, "names": names, "to": to[a] if best(groups[a][0]) <= best(groups[b][0]) else to[b], "join": False, "near": f"{a}|{b}"})
    return out


# -- the checks -------------------------------------------------------------------


def _rows(*recs: Iterable[dict[str, Any]]) -> list[tuple[str, str, int, list[str], list[Any]]]:
    return [r["src"] for group in recs for r in group]


class Run:
    """One pass over the rows. ``known`` maps (kind, written name) to the name it stands for."""

    def __init__(self, data: dict[str, list[dict[str, Any]]], bad: list[dict[str, Any]], known: dict[tuple[str, str], str], *, open_names: Iterable[dict[str, Any]] = (), date_rule: str = "", columns: dict[str, set[str]] | None = None, typed: dict[tuple[str, str], dict[str, Any]] | None = None, basis: dict[str, str] | None = None, deduct: dict[str, Decimal] | None = None, leave: str = "", days: str = "", side: str = "") -> None:
        self.known, self.date_rule = known, date_rule
        self.typed = typed or {}
        self.approval_column = columns is None or "approved" in columns.get("attendance", ())
        self.overtime_column = columns is None or "ot_hours" in columns.get("attendance", ())
        self.open = {(p["kind"], key(n)) for p in open_names for n in p["names"]}
        self.bad = list(bad)
        self.findings: list[dict[str, Any]] = []
        self.outside: list[dict[str, Any]] = []
        self.not_done: list[str] = []
        self.data = {kind: [self._named(kind, r) for r in data.get(kind, ())] for kind in KINDS}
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
        self._tax_lines()
        for kind in ("invoices", "subs", "penalties"):
            self.data[kind] = self._sited(kind)
        by_key = basis or {}
        sites = {r["site"] for k in ("rates", "attendance", "invoices", "subs") for r in self.data[k] if r.get("site")}
        self.basis = {s: by_key.get(key(s), "hour") for s in sites}
        self.monthly = {s for s, b in self.basis.items() if b in WHOLE_MONTH}
        self.deduct = {s: deduct[key(s)] for s in sites if key(s) in (deduct or {})}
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
        self._sanity()
        self._wrong_client()
        self.not_done = list(dict.fromkeys(self.not_done))
        self.findings.sort(key=lambda f: (-f["money"], f["check"], f["site"], f["role"], f["month"], f["who"]))

    def _tax_lines(self) -> None:
        """A line that is only the tax is set aside and said on its own."""
        kept = []
        for r in self.data["invoices"]:
            if re.match(r"(?i)\s*(add\s*:?\s*)?(sst|service tax|cukai)\b", r.get("desc", "") or r.get("uom", "")):
                got = self._window(r) if r.get("period") or r.get("dated") else None
                self.tax.append((r.get("client", ""), got[0][0] if got and got[0] else self.main, r["amount"], False))
            else:
                kept.append(r)
        self.data["invoices"] = kept

    def _signed(self) -> None:
        unsigned = sorted({r["site"] for r in self.everyone if r.get("unsigned")})
        if not unsigned:
            return
        if not self.pay:
            self.not_done.append(f"The attendance for {', '.join(unsigned)} has a signature line that is empty in this file. Attach the signed copy to your claim.")
            return
        for site in unsigned:
            rows = [r for r in self.everyone if r["site"] == site]
            for month in sorted({month_of(r["date"]) for r in rows}):
                self.add(20, (month,), f"{site}, {month_name(month)}: the attendance is not signed. Ask for the signed copy before you pay.", None, "", client=self.client.get(site, ""), site=site, label="not signed", look=["The signature line in this file is empty."], rows={"Attendance": billing_head.proof([r for r in rows if month_of(r["date"]) == month])[:60]})

    def _sited(self, kind: str) -> list[dict[str, Any]]:
        """An invoice with no site column: the site named in its words, or the only site of that client."""
        known = {r["site"] for k in ("rates", "attendance") for r in self.data[k] if r.get("site")}
        theirs: dict[str, set[str]] = defaultdict(set)
        for r in self.data["rates"]:
            if r.get("client"):
                theirs[key(r["client"])].add(r["site"])
        out = []
        for r in self.data[kind]:
            if not r.get("site", "").strip():
                said = f" {key(r.get('desc', ''))} "
                hits = sorted((s for s in known if key(s) and f" {key(s)} " in said), key=lambda s: -len(key(s)))
                its = theirs.get(key(r.get("client", "")), set())
                site = hits[0] if hits else next(iter(its)) if len(its) == 1 else ""
                if not site:
                    self.bad.append({"src": r["src"], "why": "It is not clear which site this line is for. Add a Site column.", "kind": kind, "site": ""})
                    continue
                file, sheet, n, columns, cells = r["src"]
                r = {**r, "site": site, "src": (file, sheet, n, [*columns, "Site"], [*cells[: len(columns)], site])}
            out.append(r)
        return out

    def _shifts(self) -> None:
        """For the checks by hour or shift: only days at work, and a shift counts as one."""
        self.everyone = self.data["attendance"]
        kept = []
        for r in self.everyone:
            if r.get("mark", "present") != "present":
                continue
            if self.basis.get(r["site"]) == "shift":
                r = {**r, "hours": Decimal(r.get("shifts", 1))}
            elif r.get("no_hours") and self.basis.get(r["site"]) == "hour":
                self.bad.append({"src": r["src"], "why": "This mark has no number of hours, and this site is charged by the hour.", "kind": "attendance", "site": r["site"]})
                continue
            kept.append(r)
        self.data["attendance"] = kept

    def _by_month(self) -> None:
        """Sites charged per person or a fixed price per month."""
        work: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        seen: set[tuple[Any, ...]] = set()
        for r in self.everyone:
            same = (r["worker"].casefold(), r["date"], r["site"], r.get("role", ""), r.get("mark", "present"), r.get("hours"))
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
            billing_head.month_checks(self, site, month, self.basis[site], work.get((site, month), []), lines.get((site, month), []))
        for site, month, vendor, bills in self.month_bills:
            here = work.get((site, month), [])
            billing_head.sub_checks(self, site, month, vendor, [a for a in here if a.get("employer", "") == vendor], bills, here)

    def _units(self) -> None:
        for f in self.findings:
            if self.basis.get(f["site"]) == "shift" and f["check"] < 12:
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
        gap: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
        for f in self.findings:
            if f["bucket"] in ("bill", "back"):
                gap[f["client"], f["month"]] += f["money"] if f["bucket"] == "bill" else -f["money"]
        wrong = lambda paid, work: paid > 0 and (work > 5 * paid or work < paid / 5)  # noqa: E731
        seen = {(self.client.get(r["site"], ""), month_of(r["date"])) for r in self.everyone}
        stopped = {k for k, paid in billed.items() if k in seen and wrong(paid, paid + gap[k])}
        for month in {m for _, m in billed}:
            paid = sum((v for k, v in billed.items() if k[1] == month), ZERO)
            if any(m == month for _, m in seen) and wrong(paid, paid + sum((v for k, v in gap.items() if k[1] == month), ZERO)):
                stopped |= {k for k in set(billed) | set(gap) if k[1] == month}
        for client, month in sorted(stopped):
            sites = sorted({f["site"] for f in self.findings if f["client"] == client and f["month"] == month} | {s for s, c in self.client.items() if c == client})
            self.stops.append({"client": client, "month": month, "sites": sites, "keys": [key(s) for s in sites], "basis": self.basis.get(sites[0], "hour") if sites else "hour"})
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

    def name(self, kind: str, written: str) -> str:
        return self.known.get((kind, written)) or " ".join(written.split())

    def _named(self, kind: str, r: dict[str, Any]) -> dict[str, Any]:
        out = dict(r)
        for what, places in _NAMED.items():
            for file, field in places:
                if file == kind and field in out:
                    out[field] = self.name(what, out[field])
        return out

    def add(self, check: int, months: tuple[str, ...], text: str, money: Decimal | None, bucket: str, *, client: str = "", site: str = "", role: str = "", who: str = "", look: Iterable[str] = (), rows: dict[str, list[Any]] | None = None, lines: Iterable[dict[str, Any]] = (), label: str = "", hours: dict[str, Decimal] | None = None) -> None:
        why = list(dict.fromkeys(look))
        typed = self.typed.get((site, role)) if check in (1, 2, 3, 4) else None
        if typed:
            why.append(f"The rate was typed here by {typed['by']}. It is not from your rate file.")
        for kind, value in (("site", site), ("role", role), ("vendor", who)):
            if value and (kind, key(value)) in self.open:
                why.append(f"Another spelling of {value} is not decided yet.")
        money = q(money) if money is not None else ZERO
        self.findings.append(
            {
                "id": "|".join((str(check), label, site, role, ",".join(months), who)), "check": check, "month": months[-1], "months": months, "client": client, "site": site, "role": role, "who": who,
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
        self.two_clients = {s for s, c in clients.items() if len(c) > 1}
        self.invoice_rate: dict[tuple[str, str], dict[str, Any]] = {}
        if "rates" not in self.have:
            seen: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
            for r in self.data["invoices"]:
                if r["rate"] and not r["ot_hours"] and r["hours"] > 0:
                    seen[r["site"], r.get("role", "")].append(r)
            self.invoice_rate = {k: v[0] for k, v in seen.items() if len({x["rate"] for x in v}) == 1}
            self.not_done.append("No rate file: billing at another rate, overtime billed as normal and work with no agreed rate were not checked. Missing hours are priced at the rate on your own invoice.")

    def rate_on(self, site: str, role: str, on: date) -> tuple[Decimal | None, Decimal | None, dict[str, Any] | None, str]:
        """(rate, overtime rate, the row, why it is not certain)"""
        typed = self.typed.get((site, role))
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
            same = (r["worker"].casefold(), r["date"], r["site"], r["role"], r["hours"], r["ot_hours"], r["approved"], r.get("employer", ""))
            if same in seen:
                self.doubled[r["site"], r["role"], month_of(r["date"])] += [seen[same], r]
                continue
            seen[same] = r
            rows.append(r)
        self.att = rows
        for (site, role, month), twice in self.doubled.items():
            self.add(9, (month,), f"{site}: {len(twice) // 2} attendance {'row stands' if len(twice) == 2 else 'rows stand'} twice, same worker, day and hours. Counted once.", None, "", client=self.client.get(site, ""), site=site, role=role, label="twice", look=["The same row twice may be a copy, or two real shifts."], rows={"Attendance": _rows(twice)})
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
            place = f"at {' and '.join(sites)}" if len(sites) > 1 else f"at {sites[0]}"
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
            return None
        covered = months_between(*span)
        return [m for m in covered if m in self.months], [m for m in covered if m not in self.months]

    def _place(self, r: dict[str, Any], what: str) -> bool:
        r["role"] = r.get("role") or self.only_role.get(r["site"], "")
        got = self._window(r)
        if got is None:
            self.bad.append({"src": r["src"], "why": "There is no period or date on this line.", "kind": what, "site": r["site"]})
            return False
        if not got[0]:
            self.outside.append({"src": r["src"], "why": f"This is for {when(tuple(got[1]))}, and there is no attendance for that. It was not compared."})
            return False
        r["in"], r["missing"] = got
        return True

    def _invoices(self) -> None:
        placed = [r for r in self.data["invoices"] if self._place(r, "invoices")]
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
        at = f"{site}, {role or 'no role named'}, {when(months)}"
        base: dict[str, Any] = {"client": client, "site": site, "role": role}
        partial = [r for r in lines if r["missing"]]
        if partial:
            gone = tuple(sorted({m for r in partial for m in r["missing"]}))
            self.add(1, months, f"{at}: not compared. An invoice line also covers {when(gone)}, and that attendance is not here. Add it to compare.", None, "", look=["Part of the period has no attendance."], label="not compared", rows={"Invoice lines": _rows(partial), "Attendance": _rows(work)}, **base)
            return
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
        unread = [b for b in self.bad if b["kind"] == "invoices" and self.name("site", b.get("site", "")) in (site, "")]
        unread_work = [b for b in self.bad if b["kind"] == "attendance" and self.name("site", b.get("site", "")) in (site, "")]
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
                copies[x.get("invoice_no", ""), x["period"], x["hours"], x["ot_hours"], x["rate"], x["amount"]].append(x)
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
            paid = sum((x["amount"] for x in used), ZERO)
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

        rows = {"Attendance": _rows(work), "Invoice lines": _rows(lines), "Agreed rate": _rows([s["row"] for s in order if s["row"]])}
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
        if missing:
            none = not used
            self.add(1, months, f"{at}: {said(missing)} worked and not billed{', nothing at all was invoiced' if none else ''}.", sums(missing), "bill", look=for_missing, lines=missing, hours=by_word(missing), **more)
        if extra:
            self.add(2, months, f"{at}: {said(extra)} billed more than was worked. The client may dispute it.", sums(extra), "back", look=for_extra, hours=by_word(extra), **more)
        moved_hours = total("x")
        if moved_hours:
            lines4 = [{"what": "overtime difference", "hours": s["x"], "rate": s["ot"] - s["r"], "amount": q(s["x"] * (s["ot"] - s["r"]))} for s in order if s["x"]]
            self.add(4, months, f"{at}: {hrs(moved_hours)} of overtime billed as normal hours.", sums(lines4), "bill", look=for_missing + for_extra, lines=lines4, **more)
        if waiting[0]:
            self.add(10, months, f"{at}: {hrs(waiting[0])} not approved yet, worth {rm(waiting[1])}. Get them approved before you bill them.", waiting[1], "", look=["Not approved, so it is in no total."], label="waiting", **more)
        if early[0]:
            self.add(10, months, f"{at}: {hrs(early[0])} already billed but not approved, worth {rm(early[1])}. Get the approval in writing.", early[1], "", look=["Billed before approval."], label="billed", **more)

        # 3 another rate than agreed
        paid = sum((x["amount"] for x in used), ZERO)
        gap = paid - q(expected)
        if "rates" in self.have and abs(gap) > CENT * max(1, len(used)) and any(s["r"] is not None for s in order):
            agreed = " then ".join(rm(s["r"]) for s in order if s["r"] is not None)
            got = ", ".join(dict.fromkeys(rm(x["rate"]) for x in used if x["rate"]))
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

    # subcontractors

    def _subs(self) -> None:
        self.month_bills: list[tuple[str, str, str, list[dict[str, Any]]]] = []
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
            at = f"{vendor}, {site}, {role or 'no role named'}, {when(months)}"
            base: dict[str, Any] = {"client": self.client.get(site, ""), "site": site, "role": role, "who": vendor}
            look: list[str] = []
            if vendor not in vendors:
                look.append(f"No attendance row anywhere names {vendor} as the employer. The name may be written another way.")
            if any(b["kind"] == "attendance" and self.name("site", b.get("site", "")) in (site, "") for b in self.bad):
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
ANSWERS = ("agree", "no", "later", "")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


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


class Book:
    """One company's billing check: ``billing.db``. The made-up company has its own file, so nothing of it mixes with yours."""

    def __init__(self, folder: Path, name: str = "billing.db") -> None:
        self.path = Path(folder) / name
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
        if not any(t["kind"] for t in tables):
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
        self._parsed.clear()

    def _tables(self, db: sqlite3.Connection) -> list[tuple[int, str, list[dict[str, Any]]]]:
        out = []
        pays = bool(db.execute("SELECT 1 FROM settings WHERE name = 'side' AND value = 'pay'").fetchone())
        chosen = {(f, s): (k, json.loads(m)) for f, s, k, m in db.execute("SELECT file, sheet, kind, map FROM maps")}
        for fid, name in db.execute("SELECT id, name FROM files ORDER BY id").fetchall():
            if fid not in self._parsed:
                raw = db.execute("SELECT data FROM files WHERE id = ?", (fid,)).fetchone()[0]
                self._parsed[fid] = (name, billing_read.tables(name, raw))
            tables = []
            for t in self._parsed[fid][1]:
                if (fid, t["sheet"]) in chosen:
                    kind, mapping = chosen[fid, t["sheet"]]
                    t = {**t, "kind": kind, "map": mapping, "unsure": []}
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
        side = settings.get("side", "")
        codes: dict[str, str] = json.loads(settings.get("codes") or "{}")
        unknown: dict[str, dict[str, Any]] = {}
        for fid, name, tables in self._tables(db):
            sheets = []
            for t in tables:
                missing = [f for f in NEEDS.get(t["kind"], ()) if f not in t["map"]]
                sheets.append(
                    {
                        "sheet": t["sheet"], "kind": t["kind"], "header_row": t["header_row"], "rows": len(t["rows"]), "columns": t["columns"], "map": t["map"], "missing": missing, "unsure": t["unsure"],
                        "example": [said_value(v) for v in (t["rows"][0][1] if t["rows"] else [])], "grid": {k: v for k, v in t.get("grid", {}).items() if k != "legend"},
                    }
                )  # fmt: skip
                if not t["kind"]:
                    skipped.append(f"{name}, sheet {t['sheet']}: not one of the five kinds of file, so it was not used.")
                    continue
                if missing or t["unsure"]:
                    ready = False
                    continue
                if t["totals"]:
                    skipped.append(f"{name}, sheet {t['sheet']}: rows of totals were left out (row {', '.join(str(n) for n in t['totals'][:8])}{' and more' if len(t['totals']) > 8 else ''}).")
                skipped += t.get("notes", [])
                if t.get("grid") and t["kind"] == "attendance":
                    for n, cells in t["rows"]:
                        code, meaning = billing_read.mark_of(cells[t["map"]["mark"]], {**t["grid"]["legend"], **codes})[:2]
                        if not meaning:
                            found = unknown.setdefault(code, {"code": code, "count": 0, "example": f"{t['sheet']}, row {n}, {cells[1]}"})
                            found["count"] += 1
                good, not_read = billing_read.rows(t, name, codes)
                data[t["kind"]] += good
                bad += not_read
                columns[t["kind"]] |= set(t["map"])
                if t["kind"] in ("invoices", "subs") and any(not r["period"] and r["dated"] for r in good):
                    asks_date = True
            files.append({"id": fid, "name": name, "sheets": sheets})
        asked = proposals(data, known)
        have = sorted(k for k in KINDS if data.get(k))
        ready = ready and "attendance" in have and "invoices" in have and not unknown
        chosen: dict[str, str] = json.loads(settings.get("basis") or "{}")
        sites = self._bases(data, known, chosen)
        basis = {k: chosen.get(k) or v["guess"] for v in sites for k in v["keys"]}
        answered = all(v["sure"] or v["chosen"] for v in sites)
        out: dict[str, Any] = {
            "files": files, "have": have, "asks": asked, "ready": ready, "asks_date": asks_date, "date_rule": settings.get("date_rule", ""), "confirmed": bool(settings.get("confirmed")) and ready and answered,
            "side": side, "sides": SIDES, "basis": sites, "codes": list(unknown.values())[:20], "bases": BASES, "meanings": billing_read.MEANINGS, "leave": settings.get("leave", ""),
            "not_read": [{"file": b["src"][0], "sheet": b["src"][1], "row": b["src"][2], "why": b["why"]} for b in bad], "skipped": skipped,
            "remembered": sum(1 for (k, v), c in known.items() if c and v != c), "run": None, "answers": answers, "typed": [{"site": s, "role": r, "rate": str(t["rate"]), "ot_rate": str(t["ot_rate"] or ""), "by": t["by"]} for (s, r), t in sorted(typed.items())],
        }  # fmt: skip
        if out["confirmed"]:
            deduct = {k: Decimal(v) for k, v in json.loads(settings.get("deduct") or "{}").items()}
            run = Run(data, bad, known, open_names=asked, date_rule=settings.get("date_rule", ""), columns=columns, typed=typed, basis=basis, deduct=deduct, leave=settings.get("leave", ""), days=settings.get("days", ""), side=side)
            out["run"] = run
            history = json.loads(settings.get("runs") or "{}")
            for m in run.months:
                history[m] = {k: str(v) for k, v in totals(run.findings, answers, m).items()}
            self._set(db, "runs", json.dumps(history))
            out["history"] = history
        return out

    def _bases(self, data: dict[str, list[dict[str, Any]]], known: dict[tuple[str, str], str], chosen: dict[str, str]) -> list[dict[str, Any]]:
        """How each site seems to be charged, sites with the same answer together."""
        name = lambda r: known.get(("site", r.get("site", ""))) or r.get("site", "")  # noqa: E731
        rates: dict[str, list[dict[str, Any]]] = defaultdict(list)
        lines: dict[str, list[dict[str, Any]]] = defaultdict(list)
        names: dict[str, str] = {}
        theirs: dict[str, set[str]] = defaultdict(set)
        for r in data.get("rates", ()):
            rates[key(name(r))].append(r)
            theirs[key(r.get("client", ""))].add(key(name(r)))
        for r in data.get("attendance", ()):
            names.setdefault(key(name(r)), " ".join(name(r).split()))
        loose = []
        for r in data.get("invoices", ()):
            its = theirs.get(key(r.get("client", "")), set()) if r.get("client") else set()
            said = f" {key(r.get('desc', ''))} "
            k = key(name(r)) or next((n for n in sorted(names, key=len, reverse=True) if n and f" {n} " in said), "") or (next(iter(its)) if len(its) == 1 else "")
            (lines[k] if k else loose).append(r)
        for k, rows in rates.items():
            names.setdefault(k, " ".join(name(rows[0]).split()))
        for k, rows in lines.items():
            names.setdefault(k, " ".join(name(rows[0]).split()) or k)
        groups: dict[tuple[str, bool, str, str], list[str]] = defaultdict(list)
        for k in sorted(names):
            guess, sure, why = billing_head.guess(rates.get(k, []), lines.get(k) or ([] if rates.get(k) else loose))
            groups[guess, sure, why, chosen.get(k, "")].append(k)
        return [{"guess": g, "sure": s, "why": w, "chosen": c, "keys": keys, "sites": [names[k] for k in keys]} for (g, s, w, c), keys in sorted(groups.items())]

    def set_basis(self, keys: list[str], basis: str) -> None:
        if basis not in BASES:
            raise BillingError("Choose per hour, per shift, per person or a fixed price.")
        with self.db() as db:
            had = json.loads(dict(db.execute("SELECT name, value FROM settings")).get("basis") or "{}")
            self._set(db, "basis", json.dumps({**had, **dict.fromkeys(keys[:500], basis)}))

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

    def set_leave(self, value: str) -> None:
        if value not in ("yes", "no", ""):
            raise BillingError("Answer yes or no.")
        with self.db() as db:
            self._set(db, "leave", value)

    def confirm(self, body: dict[str, Any]) -> None:
        with self.db() as db:
            files = {fid: {t["sheet"]: t for t in tables} for fid, _, tables in self._tables(db)}
            for one in body.get("sheets") or []:
                t = files.get(one.get("file"), {}).get(one.get("sheet"))
                kind, mapping = one.get("kind"), one.get("map")
                if t is None or kind not in ("", *KINDS) or not isinstance(mapping, dict):
                    raise BillingError("That file is not here any more. Reload the page.", 409)
                fields = {*NEEDS.get(kind, ()), *MAY.get(kind, ())}
                kept = {f: i for f, i in mapping.items() if f in fields and type(i) is int and 0 <= i < len(t["columns"])}
                if len({i for f, i in kept.items() if f != "mark"}) != len(kept) - ("mark" in kept):  # a grid's mark is its hours
                    raise BillingError("One column was chosen for two things. Choose another for one of them.")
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
                had = json.loads(dict(db.execute("SELECT name, value FROM settings")).get("basis") or "{}")
                self._set(db, "basis", json.dumps({**had, **{str(k)[:200]: v for k, v in body["basis"].items() if v in BASES}}))
            if isinstance(body.get("codes"), dict):
                had = json.loads(dict(db.execute("SELECT name, value FROM settings")).get("codes") or "{}")
                self._set(db, "codes", json.dumps({**had, **{str(k)[:20].upper(): v for k, v in body["codes"].items() if v in billing_read.MEANINGS}}))
            if body.get("side") in SIDES:
                self._set(db, "side", body["side"])
            if body.get("date_rule") in ("before", "same"):
                self._set(db, "date_rule", body["date_rule"])
            self._set(db, "confirmed", "1")
        state = self.state()
        if not state["ready"]:
            if state["codes"]:
                raise BillingError(f"Say what these attendance marks mean: {', '.join(c['code'] for c in state['codes'])}.")
            message = missing_file({sh["kind"] for f in state["files"] for sh in f["sheets"]})
            raise BillingError(message if "missing" in message else "Choose the columns that are still open.")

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


def before(answers: dict[str, Any], f: dict[str, Any]) -> str:
    """What was said about the same thing in an earlier month."""
    mine = f["id"].split("|")
    for other, a in sorted(answers.items(), reverse=True):
        theirs = other.split("|")
        if a["answer"] == "no" and len(theirs) == 6 and theirs[:4] == mine[:4] and theirs[5] == mine[5] and theirs[4] < mine[4]:
            return f"For {month_name(theirs[4].split(',')[-1])} you said this is not a problem: {a['reason']}"
    return ""


def headline(run: Run, month: str, t: dict[str, Decimal], shown: list[dict[str, Any]], unread: int) -> str:
    name = month_name(month)
    if run.pay and t["back"] + t["hold"] > 0:
        return f"Do not pay {rm(t['back'] + t['hold'])} of the {name} bills yet"
    if not (t["bill"] or t["back"] or t["hold"]) and any(s["month"] == month for s in run.stops):
        return f"The figures for {name} need one answer first"
    if t["bill"] > 0 and run.pay:
        return f"Nothing to hold back in {name}. The bills are {rm(t['bill'])} below the contract"
    if t["bill"] > 0:
        return f"{rm(t['bill'])} of work done in {name} has not been billed"
    if t["back"] > 0:
        return f"{rm(t['back'])} was billed for {name} that you may have to give back"
    if t["hold"] > 0:
        return f"Hold {rm(t['hold'])} from your subcontractors for {name}"
    if shown:
        return f"No money is missing in {name}, but {len(shown)} {'thing needs' if len(shown) == 1 else 'things need'} a look"
    if unread:
        return f"Nothing wrong was found in {name}, but {unread} {'row' if unread == 1 else 'rows'} could not be read"
    return f"Nothing is wrong in {name}: what was worked matches what was billed"


def view(state: dict[str, Any], month: str = "") -> dict[str, Any]:
    """The state as JSON for the page."""
    out = {k: v for k, v in state.items() if k not in ("run", "answers", "history", "not_read")}
    out["not_read"], out["not_read_count"] = state["not_read"][:200], len(state["not_read"])
    out["kinds"] = {k: {"label": label, "fields": [[f, LABEL[f], f in NEEDS[k]] for f in (*NEEDS[k], *MAY[k])]} for k, label in KINDS.items()}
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
        "monthly": bool(run.monthly), "side": "pay" if run.pay else "send", "ask_days": run.ask_days and not run.days,
        "sst": [{"client": c, "amount": str(q(sum((a for x, m, a, i in run.tax if (x, m, i) == (c, month, inside)), ZERO))), "inside": inside} for c, inside in sorted({(c, i) for c, m, _, i in run.tax if m == month})],
        "unpriced": [{"site": f["site"], "role": f["role"], "client": f["client"], "hours": str(sum(f["hours"].values(), ZERO))} for f in unpriced],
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
