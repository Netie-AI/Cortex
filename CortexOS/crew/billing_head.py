"""Billing by the head: how a site is charged, and the check of a month for a price per person or a fixed price per month.

Guard and cleaning contracts often charge a price per person per month, with money taken off for a post nobody filled. Hours say
nothing about that money, so ``billing.py`` hands those sites here. Pure code and ``Decimal``, like the rest of the check.

One group is one site and one month::

    should have been billed = people x price - missed shifts x deduction + overtime
    should have been billed - was billed = you can bill - you may have to give back

and each ringgit stands in one finding only.
"""

from __future__ import annotations

import calendar
import re
from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, Any

from CortexOS.crew import billing_lines

if TYPE_CHECKING:
    from CortexOS.crew.billing import Run

ZERO = Decimal(0)
BASES = {"post": "Guard posts: hours x days x price per hour", "hour": "Per hour", "shift": "Per shift or day", "head": "Per person per month", "fixed": "Fixed price per month for a site"}
WHOLE_MONTH = ("head", "fixed", "post")
ONE = {"hour": "hour", "shift": "shift", "head": "person", "fixed": "month"}


# -- how is this site charged? ----------------------------------------------------


def guess(rates: list[dict[str, Any]], lines: list[dict[str, Any]], marks_only: bool = False) -> tuple[str, bool, str]:
    """(basis, certain, why). Certain only when a heading or a unit says it in words. ``marks_only``: the attendance has no hours."""
    basis, sure, why = _guess(rates, lines)
    if basis == "hour" and marks_only and (not sure or "says" not in why):  # a mark for a day is no hour
        price = max((r["rate"] for r in [*rates, *lines] if r.get("rate")), default=ZERO)
        return ("shift", False, "The attendance has a mark for each day and no hours, so it seems to be a price for a shift or day.") if price > 50 or not price else ("hour", False, why)
    return basis, sure, why


def _guess(rates: list[dict[str, Any]], lines: list[dict[str, Any]]) -> tuple[str, bool, str]:
    heads = sum((r["heads"] or ZERO for r in rates), ZERO)
    said = " ".join(dict.fromkeys(str(r.get("rate_head", "")) for r in rates)).lower()
    said = " ".join(re.sub(r"[^a-z\u4e00-\u9fff]+", " ", said).split())
    price = max((r["rate"] for r in [*rates, *lines] if r.get("rate")), default=ZERO)
    qty_head = " ".join(dict.fromkeys(str(x.get("hours_head", "")) for x in lines)).lower()
    qtys = [x["hours"] for x in lines if x["hours"] > 0]
    # the line that is about this price: a call-out for RM 350 on the same bill says nothing about it
    its = [x for x in lines if x.get("rate") and x["hours"] > 0]
    one_line = next((x for x in its if price and price < x["rate"] * 2 and x["rate"] < price * 2), max(its, key=lambda x: x["amount"], default=None))
    ways = [(billing_lines.way(r.get("per", ""), r.get("role", "")), str(r["per"]).strip()) for r in rates if r.get("per", "").strip()]
    if ways and len({w for (w, _), _ in ways}) == 1 and ways[0][0][0]:
        (basis, certain), word = ways[0]
        price = max(r["rate"] for r in rates)
        many = [x for x in lines if x["hours"] > 1 and x.get("rate") and price < x["rate"] * 2 and x["rate"] < price * 2]
        if basis == "head" and not certain and price <= 500 and re.search(r"(?i)guard|pengawal", str(rates[0].get("role", ""))) is None and not many:
            return "head", False, f'The price list says "{word}".'
        if basis == "head" and not certain and heads > 1 and one_line and one_line["hours"] == 1 and one_line["amount"] < price * Decimal("1.5"):
            return "fixed", False, f'The price list says "{word}", and the bill has one price for the month.'
        return basis, certain or bool(many) or basis == "head" and heads == 1, f'The price list says "{word}"' + (" and the bill counts people." if basis == "head" and not certain and many else ".")
    quoted = f'"{next(str(r["rate_head"]) for r in rates if r.get("rate_head"))}"' if said else ""
    if heads and price <= 500 and any(r.get("shift_hours") for r in rates):
        return "post", True, "The contract gives the guards in each shift, the hours in a shift and a price per hour."
    if heads and price <= 100 and any(re.search(r"(?i)guard|pengawal|kawalan", f"{r.get('role', '')} {r.get('shift', '')}") for r in rates):
        return "post", False, "The contract gives a number of guards and a price per hour."
    if re.search(r"\b(sejam|per hour|hourly|rate hr|per jam)\b", said):
        return "hour", True, f"The rate file says {quoted}."
    if re.search(r"\b(sehari|per day|per shift|shift rate|day rate|per syif)\b", said) and not re.search(r"sebulan|month|bulan", said):
        return "shift", True, f"The rate file says {quoted}."
    if re.search(r"\b(seorang|per head|per guard|per cleaner|per pax|per person|per worker)\b", said) and re.search(r"sebulan|bulanan|month", said):
        return "head", True, f"The rate file says {quoted}."
    if re.search(r"\b(fixed|lump|contract price|harga kontrak|monthly fee)\b", said):
        return "fixed", True, f"The rate file says {quoted}."
    units = {str(x.get("uom", "")).strip().lower() for x in lines} - {""}
    if re.search(r"sebulan|bulanan|month", said):
        if one_line and heads > 1 and one_line["hours"] == 1 and one_line["amount"] >= price:
            return "fixed", False, f"The rate file says {quoted} and your invoice has a quantity of 1."
        return "head", bool(heads), f"The rate file says {quoted}" + (" and gives the number of people." if heads else ".")
    if units & {"pax", "orang", "org", "person", "guard", "head", "heads"}:
        return "head", False, "Your invoice counts people."
    if units & {"hr", "hrs", "hour", "hours", "jam"} and price <= 500:
        return "hour", True, "Your invoice counts hours."
    if units & {"shift", "shifts", "day", "days", "hari", "syif"}:
        return "shift", False, "Your invoice counts days or shifts."
    if re.search(r"hour|hrs|\bjam\b|\u5de5\u65f6", qty_head):  # the column is headed hours
        return "hour", True, "Your invoice counts hours."
    if units & {"month", "months", "bulan", "mth"} and price > 500 and qtys and max(qtys) > 1:
        return "head", False, "Your invoice has a price for a month and a quantity above 1, so it seems to count people."
    if units & {"lot", "month", "bulan", "ls", "job"}:
        return "fixed", False, "Your invoice charges one amount for the month."
    if price > 500:
        if heads or qtys and max(qtys) > 1 and max(qtys) <= 50:
            return "head", False, "A price this high with a small quantity is usually a price per person per month."
        return "fixed", False, "A price this high is usually a price for the whole month."
    if price > 100:
        return "shift", False, "A price this size is usually for one shift or day."
    if not price:
        return "hour", True, ""
    return "hour", not qtys or max(qtys) > 50, "A price this size is usually for one hour."


# -- the people of one site in one month ------------------------------------------


def people(rows: list[dict[str, Any]], month: str, contracted: Decimal | None) -> dict[str, Any]:
    """Who stood where. From the marks: how many people were on the books each day, and which missed shifts nobody filled."""
    year, mon = int(month[:4]), int(month[5:])
    dim = calendar.monthrange(year, mon)[1]
    by: dict[str, dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        by[r["worker"].casefold()][r["date"].day].append(r)
    grid = any(r.get("grid") or r.get("marked") for r in rows)
    mark = lambda recs: "present" if any(x.get("mark", "present") == "present" for x in recs) else recs[0]["mark"]  # noqa: E731
    marks = {w: {d: mark(recs) for d, recs in days.items()} for w, days in by.items()}
    working = sorted({d for m in marks.values() for d, k in m.items() if k != "off"})
    full = {w for w, m in marks.items() if sum(1 for k in m.values() if k != "off") * 2 >= len(working)}
    away = {d for w in full for d, k in marks[w].items() if k in ("absent", "leave")}
    # somebody who only came on days that somebody else was away stood in for them, and is not one more person in the contract
    stand_ins = set()
    for w, m in marks.items():
        came = [d for d, k in m.items() if k == "present"]
        if w not in full and came and (grid and sum(1 for d in came if d in away) * 5 >= len(came) * 4):
            stand_ins.add(w)
    core = [w for w in marks if w not in stand_ins]
    span = {}
    for w in core:
        first, last = min(marks[w]), max(marks[w])
        span[w] = (1 if first <= 7 and not grid else first, dim if last >= dim - 6 and not grid else last)
    on_books = {d: sum(1 for w in core if span[w][0] <= d <= span[w][1]) for d in range(1, dim + 1)}
    rostered = {d: sum(1 for w in core if marks[w].get(d, "off") != "off") for d in range(1, dim + 1)}
    present = {d: sum(x.get("shifts", 1) for w in marks for x in by[w].get(d, ()) if x.get("mark", "present") == "present") for d in range(1, dim + 1)}
    blocks = [range(1, 8), range(8, 15), range(15, 22), range(22, dim + 1)]
    most = {d: max(rostered[x] for x in block) for block in blocks for d in block}
    heads = {d: min(on_books[d], most[d]) for d in range(1, dim + 1)}

    def usual(d: int, count: dict[int, int]) -> int:
        same = sorted(count[x] for x in working if date(year, mon, x).weekday() == date(year, mon, d).weekday() and on_books[x] == on_books[d])
        return same[(len(same) - 1) // 2] if same else count[d]

    missed: list[tuple[int, int, int]] = []  # (day, absent shifts nobody filled, leave shifts nobody filled)
    for d in working:
        if grid:
            need = min(rostered[d], usual(d, rostered))
            gap = max(0, need - present[d])
            absent = min(gap, sum(1 for w in core if marks[w].get(d) == "absent"))
            leave = min(gap - absent, sum(1 for w in core if marks[w].get(d) == "leave"))
        else:  # a list of days worked: a missing person is all that can be seen
            need = min(heads[d], int(contracted) if contracted else heads[d], usual(d, present))
            absent, leave = max(0, need - present[d]), 0
        if absent or leave:
            missed.append((d, absent, leave))
    return {"dim": dim, "heads": heads, "missed": missed, "grid": grid, "by": by, "marks": marks, "core": core, "span": span, "part": len({heads[d] for d in heads}) > 1, "ot": sum((r["ot_hours"] for r in rows if r.get("mark", "present") == "present"), ZERO)}


def proof(rows: list[dict[str, Any]]) -> list[tuple[str, str, int, list[str], list[Any]]]:
    """A grid gives one line per person (their row of the sheet); a list of days keeps every row."""
    out: list[tuple[str, str, int, list[str], list[Any]]] = []
    seen: dict[tuple[str, str, int], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if r.get("grid"):
            seen[r["src"][0], r["src"][1], r["src"][2]].append(r)
        else:
            out.append(r["src"])
    for (file, sheet, n), mine in seen.items():
        on = lambda kind: ", ".join(str(r["date"].day) for r in mine if r["mark"] == kind)  # noqa: B023, E731
        out.append((file, sheet, n, ["Site", "Name", "Days at work", "Absent on", "Leave on"], [mine[0]["site"], mine[0]["worker"], sum(1 for r in mine if r["mark"] == "present"), on("absent"), on("leave")]))
    return out


def q(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), ROUND_HALF_UP)


def some(x: Decimal) -> str:
    return f"{x.quantize(Decimal('0.01'), ROUND_HALF_UP).normalize():,f}"


def is_ot(line: dict[str, Any]) -> bool:
    return str(line.get("uom", "")).strip().lower() in ("hr", "hrs", "hour", "hours", "jam") or bool(re.search(r"(?i)\bot\b|over ?time|lebih masa", line.get("desc", "")))


# -- the checks of one site and month ------------------------------------------------


def month_checks(run: Run, site: str, month: str, basis: str, work: list[dict[str, Any]], lines: list[dict[str, Any]]) -> None:
    if basis == "post":
        posts(run, site, month, work, lines)
        return
    rates_here = [(role, rows) for (s, role), rows in run.rates.items() if s == site]
    first = date(int(month[:4]), int(month[5:]), 1)
    priced: dict[str, dict[str, Any]] = {}
    for role, rows in rates_here:
        fits = [r for r in rows if r["from"] <= date(first.year, first.month, calendar.monthrange(first.year, first.month)[1]) and r["to"] >= first]
        if fits:
            priced[role] = max(fits, key=lambda r: r["from"])
    split = len(priced) > 1 and basis == "head" and all(a["role"] in priced for a in work) and all(x.get("role") in priced for x in lines)
    if split:
        for role, row in priced.items():
            one(run, site, role, month, basis, [a for a in work if a["role"] == role], [x for x in lines if x["role"] == role], [row])
        return
    if len({r["rate"] for r in priced.values()}) > 1 and basis == "head":
        run.add(5, (month,), f"{run.at(site)}, {_month(month)}: there are several prices for this site, and the attendance or the invoice does not say who is which. Not compared.", None, "", client=run.client.get(site, ""), site=site, label="several prices", rows={"Agreed price": [r["src"] for r in priced.values()]})
        return
    one(run, site, "", month, basis, work, lines, list(priced.values()))


def _month(month: str) -> str:
    return date(int(month[:4]), int(month[5:]), 1).strftime("%B %Y")


def one(run: Run, site: str, role: str, month: str, basis: str, work: list[dict[str, Any]], lines: list[dict[str, Any]], priced: list[dict[str, Any]]) -> None:
    from CortexOS.crew.billing import rm

    at = f"{run.at(site, role)}, {_month(month)}"
    client = run.client.get(site, "")
    months = (month,)
    rows = {"Attendance": proof(work), "Invoice lines": [x["src"] for x in lines], "Agreed price": [x for r in priced for x in (r["src"], *r.get("also", ()))]}
    base: dict[str, Any] = {"client": client, "site": site, "role": role, "rows": rows}
    lines = without_sst(run, site, month, lines, priced, basis)
    rows["Invoice lines"] = [x["src"] for x in lines]
    bills = [x for x in lines if x["amount"] >= 0 and not is_ot(x)]
    ot_bills = [x for x in lines if x["amount"] >= 0 and is_ot(x)]
    credits = -sum((x["amount"] for x in lines if x["amount"] < 0), ZERO)
    paid = sum((x["amount"] for x in lines), ZERO)
    agreed_heads = sum((r["heads"] or ZERO for r in priced), ZERO) or None
    price = priced[0]["rate"] if priced else None
    if basis == "fixed" and priced:
        price = sum((r["rate"] for r in priced), ZERO)
    look: list[str] = []
    if price is None:  # no rate file: the price on your own invoice
        seen = {x["rate"] for x in bills if x["rate"]}
        price = min(seen) if len(seen) == 1 or seen and run.pay else None  # the lowest, so that no figure is larger than it can be
        if price is None:
            if work or paid:
                run.add(5, months, f"{at}: there is no agreed price for this site, so it was not compared.", None, "", client=client, site=site, role=role, label="no price", rows=rows)
            return
        look.append("The price is the one on your invoice, because there is no rate file.")
    unread = [b for b in run.bad if run.name("site", b.get("site", "")) in (run.real(site), "")]
    if any(b["kind"] == "attendance" for b in unread):
        look.append("Some attendance rows could not be read.")
    if any(b["kind"] == "invoices" for b in unread):
        look.append("Some invoice rows could not be read.")
    if basis == "fixed" and priced and (one_ := next((x for x in bills if x["rate"] and x["hours"] > 1 and abs(x["rate"] - price) * 5 < price), None)):
        run.stops.append({"client": "", "month": month, "sites": [run.at(site, role)], "keys": run.keys.get(site, []), "basis": basis, "why": f"The bill counts {some(one_['hours'])} at {rm(one_['rate'])} each, and the price list has {rm(price)}. That looks like a price for each person, not one price for the month."})
        return
    if not work:
        if paid > 0:
            run.add(2, months, f"{at}: {rm(paid)} was billed, and there is no attendance at all.", paid, "back", look=[*look, "There is no attendance at all. A sheet may be missing."], **base)
        return

    run.compared.add((site, month))
    got = people(work, month, agreed_heads)
    dim = got["dim"]
    contract = agreed_heads or sum((x["hours"] for x in bills), ZERO) or Decimal(max(got["heads"].values()))
    supplied = Decimal(sum(got["heads"].values())) / dim
    if basis == "fixed":
        short_fte = max(ZERO, contract - Decimal(sum(min(int(contract), h) for h in got["heads"].values())) / dim)
    part = ["Someone started or left during the month, so it was counted by calendar days. Your call."] if got["part"] else []
    listed = [] if got["grid"] else ["The attendance is a list of days worked, so it cannot show who was on leave."]

    each = price / contract if basis == "fixed" else price
    deducts = {r["deduct"] for r in priced if r["deduct"] is not None}
    assumed = ""
    if deducts:
        ded = max(deducts)
    elif run.deduct.get(site) is not None:
        ded = run.deduct[site]
    else:
        ded = q(each / dim)
        assumed = f"The contract file does not say what comes off for a missed shift. We took the monthly price divided by {dim} days, {rm(ded)}. That is our assumption."
        if got["missed"]:
            run.ask_deduct[run.real(site)] = ded
    absent = sum(n for _, n, _ in got["missed"])
    leave = sum(n for _, _, n in got["missed"])
    if leave and run.leave == "yes":
        absent += leave
        leave = 0
    off = q(absent * ded)

    ot_price = next((r["ot_rate"] for r in priced if r["ot_rate"]), None)
    ot_due = q(got["ot"] * ot_price) if ot_price else ZERO
    ot_paid = sum((x["amount"] for x in ot_bills), ZERO)
    if got["ot"] and not ot_price:
        run.not_done.append(f"{site}: {some(got['ot'])} overtime hours and no overtime price in the rate file, so overtime was not checked.")

    def line(what: str, qty: Decimal | None, rate: Decimal | None, amount: Decimal, unit: str) -> dict[str, Any]:
        return {"what": what, "hours": qty, "rate": rate, "amount": amount, "unit": unit}

    due_people = q(price - short_fte * each) if basis == "fixed" else q(supplied * price)
    if not lines:
        total = max(ZERO, due_people - off) + ot_due
        if total > 0:
            made = [line("month at the fixed price", Decimal(1), None, due_people, "")] if basis == "fixed" else [line("people", supplied, price, due_people, "")]
            if off:
                made.append(line("missed shifts taken off", Decimal(-absent), ded, -off, "shift"))
            if ot_due:
                made.append(line("overtime", got["ot"], ot_price, ot_due, "hour"))
            none = [] if month in run.billed_months else [f"Your files hold no invoice line at all for {_month(month)}."]
            what = "" if basis == "fixed" else f" {some(supplied)} {'person' if supplied == 1 else 'people'} at {rm(price)} a month."
            run.add(15, months, f"{at}: no invoice at all.{what} {rm(total)} has not been billed.", total, "bill", look=look + part + none + ([assumed] if assumed and off else []), lines=made, **base)
    else:
        drop: list[dict[str, Any]] = []
        copies: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
        for x in bills:
            copies[x.get("invoice_no", ""), x["hours"], x["amount"], " ".join(f"{x.get('desc', '')} {x.get('shift', '')}".lower().split())].append(x)
        billed_q = sum((x["hours"] for x in bills), ZERO)
        limit = contract if basis == "head" else Decimal(1)
        for (number, qty, amount, _), same in copies.items():
            spare = billed_q - max(limit, supplied) if basis == "head" else Decimal(len(bills)) - 1
            step = qty if basis == "head" else Decimal(1)
            n = min(len(same) - 1, int(spare // step)) if step > 0 and spare > 0 else 0
            if n > 0 and amount > 0:
                billed_q -= n * qty
                drop += same[:n]
                run.add(7, months, f"{at}: the same invoice line stands {len(same)} times ({'invoice ' + number if number else 'no invoice number'}). The client was charged {rm(n * amount)} twice.", n * amount, "back", look=[] if number else ["The lines carry no invoice number."], label="client " + number, **base)
        bills = [x for x in bills if not any(x is d for d in drop)]
        gross, netted, listed_price = ZERO, credits, ZERO
        for x in bills:
            unit = x["rate"]
            if basis == "head":
                full = q(x["hours"] * unit) if unit else x["amount"]
                if not unit and x["amount"] < x["hours"] * price:
                    back = min(off, q(x["hours"] * price) - x["amount"])
                    full = x["amount"] + back
                netted += max(ZERO, full - x["amount"])
                gross += min(full, x["amount"]) + max(ZERO, full - x["amount"])
                listed_price += q(x["hours"] * price)
            else:
                full = unit * x["hours"] if unit and x["hours"] else x["amount"]
                netted += max(ZERO, full - x["amount"])
                gross += max(full, x["amount"])
        if basis == "head":
            diff = supplied - billed_q
            money = q(abs(diff) * price)
            small = money < 1
            if not small and diff > 0:
                extra = Decimal(sum(max(0, h - int(contract)) for h in got["heads"].values())) / dim if agreed_heads else ZERO
                over = min(diff, extra)
                if over > 0:
                    amount = q(over * price)
                    run.add(12, months, f"{at}: {some(contract + extra)} people worked and the contract says {some(contract)}. {some(billed_q)} were billed. {some(over)} extra at {rm(price)} a month is not billed.", amount, "bill", look=look + part + ["Check that the client agreed to the extra person."] * (not _noted(priced)), lines=[line("extra person", over, price, amount, "")], **base)
                    money -= amount
                if money >= 1:
                    run.add(1, months, f"{at}: {some(supplied)} people at work and {some(billed_q)} billed. {some(diff - over)} not billed at {rm(price)} a month.", money, "bill", look=look + part, lines=[line("people", diff - over, price, money, "")], **base)
            elif not small:
                run.add(14, months, f"{at}: billed for {some(billed_q)} people and only {some(supplied)} worked. {rm(money)} is charged for a post nobody filled.", money, "back", look=look + part, **base)
            gap = gross - listed_price
        else:
            if short_fte:
                amount = q(short_fte * each)
                run.add(14, months, f"{at}: the price is for {some(contract)} people and only {some(contract - short_fte)} worked. {rm(amount)} may have to come off.", amount, "back", look=look + part + ["A fixed price may not allow this. Your call."], **base)
            gap = gross - price
        if abs(gap) >= 1:
            unit = "a month" if basis == "fixed" else "a person"
            rates = list(dict.fromkeys(x["rate"] for x in bills if x["rate"]))
            charged = " and ".join(rm(r) for r in [r for r in rates if r != price] or rates) or rm(gross)  # a line at the agreed price is not what is wrong
            if basis == "fixed":
                charged, unit = rm(gross), "for the month"
            if gap < 0:
                run.add(3, months, f"{at}: billed at {charged} {unit}, agreed {rm(price)}. {rm(-gap)} too little.", -gap, "bill", look=look, lines=[line("difference in price", None, None, -gap, "")], **base)
            else:
                then = "Do not pay the difference." if run.pay else "the client may ask for it back."
                run.add(3, months, f"{at}: billed at {charged} {unit}, agreed {rm(price)}. {rm(gap)} too much{'. ' if run.pay else ', '}{then}", gap, "back", look=look, **base)
        days = ", ".join(str(d) for d, n, m in got["missed"] if n or m and run.leave == "yes")
        why = look + listed + ([assumed] if assumed else [])
        if off - netted >= 1:
            said = f"{absent} {'shift was' if absent == 1 else 'shifts were'} missed with nobody standing in (day {days})" if absent else "nothing was missed"
            if assumed and (run.pay or not priced):  # the shifts are a fact, the money is not: it is asked, and no figure is made up
                gone = "The price list does not say what comes off for that." if priced else "Without the contract nobody can say what comes off for that."
                run.add(13, months, f"{at}: {said}. {gone}", None, "", look=[*look, *listed, "It is in no total. Type what the contract takes off for one missed shift."], **base)
            else:
                run.add(13, months, f"{at}: {said}. {rm(off)} should come off at {rm(ded)} a shift, and {rm(netted) if netted else 'nothing'} did.", off - netted, "back", look=why, **base)
        elif netted - off >= 1:
            run.add(16, months, f"{at}: {rm(netted)} was taken off and {rm(off)} is due for {absent} missed {'shift' if absent == 1 else 'shifts'}. {rm(netted - off)} too much was taken off.", netted - off, "bill", look=why, lines=[line("taken off too much", None, None, netted - off, "")], **base)
        if ot_price and ot_due - ot_paid >= 1:
            run.add(17, months, f"{at}: {some(got['ot'])} overtime hours at {rm(ot_price)}, and {rm(ot_paid) if ot_paid else 'nothing'} billed for them.", ot_due - ot_paid, "bill", look=look, lines=[line("overtime", (ot_due - ot_paid) / ot_price, ot_price, ot_due - ot_paid, "hour")], **base)
        elif ot_paid - ot_due >= 1 and ot_price:
            run.add(17, months, f"{at}: {rm(ot_paid)} of overtime billed, and the attendance shows {rm(ot_due)}. The client may dispute it.", ot_paid - ot_due, "back", look=look, **base)
    if leave:
        money = q(leave * ded)
        days = ", ".join(str(d) for d, _, n in got["missed"] if n)
        run.add(18, months, f"{at}: {leave} {'shift' if leave == 1 else 'shifts'} on leave or sick with nobody standing in (day {days}). If your contract takes money off for that too, it is {rm(money)}.", money, "", look=["Your call. It is in no total until you say."], label="leave", **base)
        run.ask_leave = True


def _noted(priced: Iterable[dict[str, Any]]) -> bool:
    return any(re.search(r"(?i)tambah|additional|extra|add", " ".join(str(c) for c in r["src"][4] if isinstance(c, str))) for r in priced)


# -- subcontractors at a site charged by the month --------------------------------


def sub_checks(run: Run, site: str, month: str, vendor: str, work: list[dict[str, Any]], bills: list[dict[str, Any]], everyone: list[dict[str, Any]]) -> None:
    from CortexOS.crew.billing import rm

    at = f"{vendor}, {run.at(site)}, {_month(month)}"
    rows = {"Subcontractor bill": [b["src"] for b in bills], "Attendance": proof(work)}
    base: dict[str, Any] = {"client": run.client.get(site, ""), "site": site, "who": vendor}
    dearest = max((b["amount"] / b["hours"] for b in bills if b["hours"] > 0), default=ZERO)
    by_month = dearest > 500  # a price this high is for a person for the month, a low one for a shift
    if by_month and everyone:
        got = people(everyone, month, None)
        days = {r["worker"].casefold() for r in work}
        have = Decimal(sum(1 for w in got["core"] if w in days for d in range(1, got["dim"] + 1) if got["span"][w][0] <= d <= got["span"][w][1])) / got["dim"]
        word = "people"
    else:
        have = Decimal(sum(r.get("shifts", 1) for r in work if r.get("mark", "present") == "present"))
        word = "shifts"
    look = [] if work else [f"No attendance row names {vendor} as the employer here. The name may be written another way."]
    copies: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    for b in bills:
        if b["hours"] > 0:
            copies[b["hours"], b["amount"]].append(b)
    spare = sum((b["hours"] for b in bills), ZERO) - have
    kept = list(bills)
    for (qty, amount), same in copies.items():
        n = min(len(same) - 1, int(spare // qty)) if spare > 0 else 0
        if n <= 0:
            continue
        spare -= n * qty
        for b in same[len(same) - n :]:
            kept.remove(b)
        numbers = sorted({b.get("bill_no", "") for b in same})
        run.add(7, (month,), f"{at}: the same bill line was sent {len(same)} times ({', '.join(x for x in numbers if x) or 'no bill number'}). Hold {rm(n * amount)}.", n * amount, "hold", look=look, label="sub " + numbers[0], rows=rows, **base)
    excess = max(ZERO, sum((b["hours"] for b in kept), ZERO) - have)
    left, held, over = excess, ZERO, ZERO
    for b in reversed(kept):
        rate = b["amount"] / b["hours"] if b["hours"] else ZERO
        take = min(left, max(ZERO, b["hours"]))
        left -= take
        held += take * rate
        if b["agreed"] is not None and b["hours"] and rate - b["agreed"] > Decimal("0.005"):
            over += q((b["hours"] - take) * (rate - b["agreed"]))
    if q(held) >= 1:
        run.add(6, (month,), f"{at}: charged for {some(excess + have)} {word}, attendance shows {some(have)}. Hold {rm(held)}.", held, "hold", look=look, rows=rows, **base)
    if over >= 1:
        run.add(8, (month,), f"{at}: charged above the agreed price. Hold {rm(over)}.", over, "hold", rows=rows, **base)


# -- SST stands on its own, never inside a figure ------------------------------------------

SST_RATES = (Decimal("1.06"), Decimal("1.08"))


def without_sst(run: Run, site: str, month: str, lines: list[dict[str, Any]], priced: list[dict[str, Any]], basis: str) -> list[dict[str, Any]]:
    """Invoice amounts that already carry SST, taken back to the amount before tax. It is only done when the figures show it."""
    out = []
    for x in lines:
        amount, tax = x["amount"], x.get("tax")
        units = q(x["hours"] * x["rate"]) if x.get("rate") and x["hours"] else None
        wholes: list[Decimal] = []  # a guard invoice may give one line a shift, or one for the site
        if basis == "post" and priced:
            total, each, _ = contracted(run, month, priced)
            wholes = [total, *(c["amount"] for c in each)]
        if tax:
            if any(abs(base + tax - amount) <= 1 for base in (units, *wholes) if base):
                run.tax.append((run.client.get(site, ""), month, tax, True))
                amount -= tax
            else:
                run.tax.append((run.client.get(site, ""), month, tax, False))
        else:
            for base in (units, *wholes):
                over = next((k for k in SST_RATES if base and abs(q(base * k) - amount) <= 1), None)
                if over:
                    run.tax.append((run.client.get(site, ""), month, amount - base, True))
                    amount = base
                    break
        out.append(x if amount == x["amount"] else {**x, "amount": amount})
    return out


# -- guard posts: guards a shift x hours a shift x days x price an hour -------------------------


def shift_of(text: Any) -> str:
    t = str(text or "").strip().lower()
    if re.match(r"(n\b|ns\b|night|malam|s2\b|petang)|.*\b(night|malam)\b|.*7\s*pm\s*(-|to)", t):
        return "N"
    if re.match(r"(d\b|ds\b|day|pagi|siang|s1\b)|.*\b(day|siang|pagi)\b|.*7\s*am\s*(-|to)", t):
        return "D"
    return ""


def contracted(run: Run, month: str, priced: list[dict[str, Any]]) -> tuple[Decimal, list[dict[str, Any]], str]:
    """(the month's contract amount, one entry per contract line, how the days were found)."""
    real = Decimal(calendar.monthrange(int(month[:4]), int(month[5:]))[1])
    out, days_from = [], "file"
    for r in priced:
        days = r.get("days")
        if not days:
            days_from = run.days or "assumed"
            days = Decimal("30.5") if run.days == "30.5" else real
        hours = r.get("shift_hours") or Decimal(12)
        heads = r["heads"] or Decimal(1)
        out.append({"shift": shift_of(r.get("shift") or r.get("role")), "heads": heads, "hours": hours, "days": days, "rate": r["rate"], "amount": q(heads * hours * days * r["rate"]), "row": r})
    return sum((x["amount"] for x in out), ZERO), out, days_from


def posts(run: Run, site: str, month: str, work: list[dict[str, Any]], lines: list[dict[str, Any]]) -> None:
    from CortexOS.crew.billing import rm

    year, mon = int(month[:4]), int(month[5:])
    dim = calendar.monthrange(year, mon)[1]
    at = f"{run.at(site)}, {_month(month)}"
    client = run.client.get(site, "")
    fits: dict[tuple[str, str], dict[str, Any]] = {}
    for (s, role), rows_ in run.rates.items():
        for r in rows_:
            if s == site and r["from"] <= date(year, mon, dim) and r["to"] >= date(year, mon, 1):
                k = (role, shift_of(r.get("shift") or role))
                if k not in fits or r["from"] >= fits[k]["from"]:
                    fits[k] = r
    priced = list(fits.values())
    months = (month,)
    rows: dict[str, list[Any]] = {"Attendance": proof(work), "Invoice lines": [x["src"] for x in lines], "Contract": [r["src"] for r in priced]}
    base: dict[str, Any] = {"client": client, "site": site, "rows": rows}
    if not priced:
        run.add(5, months, f"{at}: there is no contract line for this site, so it was not compared.", None, "", client=client, site=site, label="no price", rows=rows)
        return
    lines = without_sst(run, site, month, lines, priced, "post")
    whole, contract, days_from = contracted(run, month, priced)
    if days_from == "assumed":
        named = next((x["days"] for x in lines if x.get("days")), None) or next((Decimal(m[1]) for x in lines if (m := re.search(r"(\d\d(?:\.\d)?)\s*(?:days|hari)", x.get("desc", ""), re.I))), None)
        if named and 28 <= named <= 31:
            for c in contract:
                c["days"], c["amount"] = named, q(c["heads"] * c["hours"] * named * c["rate"])
            whole, days_from = sum((c["amount"] for c in contract), ZERO), "file"
    look: list[str] = []
    if days_from == "assumed":
        run.ask_days = True
        look.append(f"Neither the contract nor the invoice says how many days a month is. We used the {dim} days of this month. That is our assumption.")
    if any(not c["row"].get("shift_hours") for c in contract):
        look.append("The contract does not say how long a shift is. We took 12 hours. That is our assumption.")
    unread = [b for b in run.bad if run.name("site", b.get("site", "")) in (run.real(site), "")]
    if any(b["kind"] == "attendance" for b in unread):
        look.append("Some attendance rows could not be read.")
    paid = sum((x["amount"] for x in lines), ZERO)
    if not work:
        if paid > 0:
            text = f"{at}: {rm(paid)} {'is on the invoice' if run.pay else 'was billed'}, and there is no attendance at all."
            run.add(2, months, text, paid, "back", look=[*look, "There is no attendance at all. A sheet may be missing."], **base)
        return

    run.compared.add((site, month))
    # which shift each person stood
    codes: dict[str, list[str]] = defaultdict(list)
    for r in work:
        s = shift_of(r.get("shift") or r.get("code"))
        if s:
            codes[r["worker"].casefold()].append(s)
    usual = {w: max(set(v), key=v.count) for w, v in codes.items()}
    split = len(contract) > 1 and {c["shift"] for c in contract} == {"D", "N"} and usual
    if len(contract) > 1 and not split and len({(c["rate"], c["hours"]) for c in contract}) > 1:
        run.add(5, months, f"{at}: the contract has several lines and the attendance does not say who is on which. Not compared.", None, "", client=client, site=site, label="several lines", rows=rows)
        return
    groups = [(c["shift"], c["heads"], c) for c in contract] if split else [("", sum((c["heads"] for c in contract), ZERO), contract[0])]
    seen_days = {r["date"].day for r in work}
    gone = [d for d in range(1, dim + 1) if d not in seen_days]
    short_hours, extra_hours = [], []
    for shift, heads, c in groups:
        manned: dict[int, Decimal] = defaultdict(Decimal)
        for r in work:
            if r.get("mark", "present") != "present":
                continue
            stood = shift_of(r.get("shift") or r.get("code")) or usual.get(r["worker"].casefold(), "D")
            both = r.get("shifts", 1) > 1
            if split and stood != shift and not both:
                continue
            worked = r["hours"] + r["ot_hours"] if not r.get("grid") or r["hours"] else c["hours"]
            manned[r["date"].day] += min(worked or c["hours"], c["hours"]) * (1 if split or not both else 2)
        need = heads * c["hours"]
        gaps = {d: need - manned[d] for d in seen_days if manned[d] < need}
        over = sorted(max(ZERO, manned[d] - need) // c["hours"] for d in seen_days)
        more = over[(len(over) - 1) // 2]
        if gaps:
            short_hours.append((shift, sum(gaps.values(), ZERO), c, sorted(gaps)))
        if more:
            extra_hours.append((shift, sum((min(max(ZERO, manned[d] - need), more * c["hours"]) for d in seen_days), ZERO), c, more))

    missed = q(sum((h * c["rate"] for _, h, c, _ in short_hours), ZERO))
    extra = q(sum((h * c["rate"] for _, h, c, _ in extra_hours), ZERO))
    fines = [p for p in run.data.get("penalties", ()) if p["site"] == site and (not p["dated"] or (p["dated"].year, p["dated"].month) == (year, mon))]
    fined = sum((p["amount"] for p in fines), ZERO)
    if fines:
        rows["Penalty list"] = [p["src"] for p in fines]
    credits = -sum((x["amount"] for x in lines if x["amount"] < 0), ZERO)
    gross = sum((x["amount"] for x in lines if x["amount"] >= 0), ZERO)
    due = missed + fined
    netted = credits
    billed_extra = max(ZERO, min(extra, gross - whole))
    if gross < whole + billed_extra and due > netted:
        take = min(whole + billed_extra - gross, due - netted)
        netted += take
        gross += take

    def line(what: str, qty: Decimal | None, price: Decimal | None, amount: Decimal, unit: str = "hour") -> dict[str, Any]:
        return {"what": what, "hours": qty, "rate": price, "amount": amount, "unit": unit}

    def shifts_said(found: list[tuple[str, Decimal, dict[str, Any], Any]]) -> str:
        return " and ".join(f"{some(h)} {'day ' if s == 'D' else 'night ' if s == 'N' else ''}guard-hours" for s, h, _, _ in found)

    if gone:
        worth = q(sum((heads * c["hours"] * c["rate"] * len(gone) for _, heads, c in groups), ZERO))
        said = ", ".join(str(d) for d in gone)
        run.add(20, months, f"{at}: the attendance has nothing at all for day {said}. Get those days before you {'pay' if run.pay else 'claim'} them. They are worth {rm(worth)}.", worth, "", label="days missing", look=["In no total until you have the attendance."], **base)
    if not lines:
        total = whole + extra - due
        if total > 0:
            made = [line("guard-hours in the contract", c["heads"] * c["hours"] * c["days"], c["rate"], c["amount"], "") for c in contract]
            made += [line("missed, taken off", -h, c["rate"], -q(h * c["rate"])) for _, h, c, _ in short_hours]
            made += [line("extra guards", h, c["rate"], q(h * c["rate"])) for _, h, c, _ in extra_hours]
            if fined:
                made.append(line("penalties taken off", None, None, -fined, ""))
            run.add(15, months, f"{at}: no invoice at all. {rm(total)} has not been billed.", total, "bill", look=look, lines=made, **base)
        return
    if extra - billed_extra >= 1:
        people_ = sum((m for _, _, _, m in extra_hours), ZERO)
        run.add(12, months, f"{at}: {some(people_)} more {'guard' if people_ == 1 else 'guards'} than the contract stood each day. {rm(extra - billed_extra)} for them is not billed.", extra - billed_extra, "bill", look=[*look, "Check that the client agreed to the extra guard."], lines=[line("extra guards", (extra - billed_extra) / contract[0]["rate"], contract[0]["rate"], extra - billed_extra)], **base)
    gap = gross - whole - billed_extra
    how = " + ".join(f"{some(c['heads'])} x {some(c['hours'])} hours x {some(c['days'])} days x {rm(c['rate'])}" for c in contract)
    if gap >= 1:
        run.add(3, months, f"{at}: the contract comes to {rm(whole)} ({how}). The invoice has {rm(gap)} more.", gap, "back", look=look, **base)
    elif gap <= -1:
        run.add(1, months, f"{at}: the contract comes to {rm(whole)} ({how}). The invoice has {rm(-gap)} less.", -gap, "bill", look=look, lines=[line("short of the contract", None, None, -gap, "")], **base)
    off_left = max(ZERO, missed - netted)
    if off_left >= 1:
        days = ", ".join(str(d) for d in sorted({d for *_, ds in short_hours for d in ds})[:20])
        run.add(13, months, f"{at}: {shifts_said(short_hours)} had nobody there (day {days}). {rm(off_left)} {'was charged for them' if run.pay else 'should come off and did not'}.", off_left, "back", look=look, **base)
    fine_left = max(ZERO, fined - max(ZERO, netted - missed))
    if fine_left >= 1:
        run.add(19, months, f"{at}: {len(fines)} {'penalty' if len(fines) == 1 else 'penalties'} on the list come to {rm(fined)}. {rm(fine_left)} of that is not taken off the invoice.", fine_left, "back", look=look, **base)
    if netted - due >= 1:
        run.add(16, months, f"{at}: {rm(netted)} was taken off and {rm(due)} is due. {rm(netted - due)} too much was taken off.", netted - due, "bill", look=look, lines=[line("taken off too much", None, None, netted - due, "")], **base)
