"""A made-up facility company and one month of its files, with mistakes planted in them. Every name and figure is invented.

``make(seed)`` gives the files as bytes, the clean truth they were written from, and the answer key. The checks never import
this file: only the "made-up company" button and the tests do.
"""

from __future__ import annotations

import csv
import io
import random
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

D = Decimal
MONTH = "2026-11"
CLIENTS = ["Menara Sinar", "Harbourlight Retail", "Kenanga Logistics Park", "Bukit Embun Residences", "Selasih Medical Centre", "Rimba Data Hall", "Pelangi College", "Jati Furniture Works", "Seri Mutiara Towers", "Nusa Cold Chain", "Anggerik Plaza", "Tembaga Industrial Park"]  # fmt: skip
PLACES = ["Tower A", "Tower B", "Warehouse", "North Gate", "Podium", "Block C"]
ROLES = {"Security Guard": D("14.50"), "Cleaner": D("11.00"), "Technician": D("26.00"), "Cleaning Supervisor": D("16.00")}
VENDORS = ["Gemilang Manpower", "Tiga Bintang Services", "Arus Guard Agency"]
FIRST = "Aiman Siti Kumar Mei Faizal Nurul Ravi Ling Hafiz Aisyah Suresh Jia Azlan Farah Ganesh Xin Danial Hana Vijay Yen Iskandar Liyana Prakash Qi Zul".split()
LAST = "Rahman Tan Kassim Lim Yusof Wong Ismail Lee Hamid Chong Osman Ng Salleh Goh Razak Teo Murad Yap Karim Ho".split()


def _days() -> list[date]:
    return [date(2026, 11, 1) + timedelta(days=i) for i in range(30)]


def _d(x: date) -> str:
    return f"{x.day}/{x.month}/{x.year}"


def _rm(x: Decimal) -> str:
    return f"RM {x:,.2f}"


def make(seed: int = 1, *, faults: bool = True, workers: int = 220) -> dict[str, Any]:
    rnd = random.Random(seed)
    sites: list[tuple[str, str]] = []  # (site, client)
    for i, client in enumerate(CLIENTS):
        for place in rnd.sample(PLACES, 3 if i < 6 else 2):
            sites.append((f"{client} {place}", client))
    groups: list[dict[str, Any]] = []
    for site, client in sites:
        for role in rnd.sample(list(ROLES), rnd.choice([1, 2, 2, 3])):
            groups.append({"site": site, "client": client, "role": role, "rate": ROLES[role] + D(rnd.choice([0, 1, 2])) * D("0.50"), "vendor": "", "change": False})
    for g in rnd.sample(groups, len(groups) // 3):
        g["vendor"] = rnd.choice(VENDORS)
    for g in rnd.sample([g for g in groups if not g["vendor"]], 3):
        g["change"] = True
    for g in groups:
        g["ot"] = g["rate"] * D("1.5")
        g["new"] = g["rate"] + D("1.00") if g["change"] else g["rate"]
        g["cost"] = g["rate"] - D("3.00")

    # who works where: everybody has one post, every post has somebody
    names = rnd.sample([f"{a} {b}" for a in FIRST for b in LAST], workers)
    posts = [groups[i % len(groups)] for i in range(workers)]
    att: list[dict[str, Any]] = []
    for worker, g in zip(names, posts, strict=True):
        off = rnd.randrange(7)
        for on in _days():
            if on.day % 7 == off:
                continue
            ot = rnd.choice([0, 0, 0, 0, 2, 3]) if on.day % 9 else 2
            att.append({"date": on, "worker": worker, "site": g["site"], "role": g["role"], "n": D(8), "o": D(ot), "ok": True, "employer": g["vendor"], "g": g})

    key: list[dict[str, Any]] = []
    free = rnd.sample(groups, len(groups))

    def take(want: Any = lambda g: True) -> dict[str, Any]:
        g = next(g for g in free if want(g))
        free.remove(g)
        return g

    plain = lambda g: not g["change"]  # noqa: E731
    own = lambda g: not g["vendor"] and not g["change"]  # noqa: E731
    subbed = lambda g: bool(g["vendor"])  # noqa: E731
    planted: dict[str, dict[str, Any]] = {}
    if faults:
        for what in ("sub_hours", "sub_twice", "sub_rate"):
            planted[what] = take(subbed)
        for what in ("over24", "unapproved"):
            planted[what] = take(own)
        for what in ("short_normal", "short_ot", "missing", "over", "rate_low", "rate_high", "ot_as_normal", "combo", "client_twice", "no_rate"):
            planted[what] = take(plain)

    def fault(check: int, bucket: str, g: dict[str, Any] | None, amount: Decimal = D(0), who: str = "", what: str = "") -> None:
        key.append({"check": check, "bucket": bucket, "site": g["site"] if g else "", "role": g["role"] if g else "", "who": who, "amount": amount, "what": what})

    if faults:
        g = planted["over24"]
        row = next(a for a in att if a["g"] is g and a["date"].day == 12)
        att.append({**row, "n": D(8), "o": D(10)})
        fault(9, "", g, who=row["worker"], what="over24")
        g = planted["unapproved"]
        mine = [a for a in att if a["g"] is g][:4]
        for a in mine:
            a["ok"] = False
        fault(10, "", g, sum((a["n"] * g["rate"] + a["o"] * g["ot"] for a in mine), D(0)), what="unapproved")

    # what should be invoiced, then what was
    hours: dict[int, dict[int, list[Decimal]]] = defaultdict(lambda: defaultdict(lambda: [D(0), D(0)]))
    for a in att:
        if a["ok"]:
            h = hours[id(a["g"])][1 if a["g"]["change"] and a["date"].day >= 16 else 0]
            h[0] += a["n"]
            h[1] += a["o"]
    lines: list[dict[str, Any]] = []
    for i, g in enumerate(groups):
        for half, (n, o) in sorted(hours[id(g)].items()):
            rate = g["new"] if half else g["rate"]
            span = (date(2026, 11, 1), date(2026, 11, 30))
            if g["change"]:
                span = (date(2026, 11, 16), span[1]) if half else (span[0], date(2026, 11, 15))
            lines.append({"no": f"INV-{2600 + i}", "g": g, "n": n, "o": o, "rate": rate, "amount": n * rate + o * rate * D("1.5"), "span": span})

    def line(g: dict[str, Any]) -> dict[str, Any]:
        return next(x for x in lines if x["g"] is g)

    def reprice(x: dict[str, Any], rate: Decimal | None = None) -> None:
        x["rate"] = rate if rate is not None else x["rate"]
        x["amount"] = x["n"] * x["rate"] + x["o"] * x["g"]["ot"]

    if faults:
        k = D(rnd.randrange(8, 40))
        g = planted["short_normal"]
        line(g)["n"] -= k
        reprice(line(g))
        fault(1, "bill", g, k * g["rate"], what="short_normal")
        g = planted["short_ot"]
        k = min(D(rnd.randrange(2, 9)), line(g)["o"])
        line(g)["o"] -= k
        reprice(line(g))
        fault(1, "bill", g, k * g["ot"], what="short_ot")
        g = planted["missing"]
        fault(1, "bill", g, line(g)["amount"], what="missing")
        lines.remove(line(g))
        g = planted["over"]
        k = D(rnd.randrange(8, 40))
        line(g)["n"] += k
        reprice(line(g))
        fault(2, "back", g, k * g["rate"], what="over")
        for what, step in (("rate_low", D("-1.00")), ("rate_high", D("0.50"))):
            g = planted[what]
            reprice(line(g), g["rate"] + step)
            fault(3, "bill" if step < 0 else "back", g, abs(step) * line(g)["n"], what=what)
        g = planted["ot_as_normal"]
        k = min(D(rnd.randrange(4, 20)), line(g)["o"])
        line(g)["n"] += k
        line(g)["o"] -= k
        reprice(line(g))
        fault(4, "bill", g, k * (g["ot"] - g["rate"]), what="ot_as_normal")
        g = planted["combo"]
        x = line(g)
        gone, moved = min(D(4), x["o"]), min(D(6), max(D(0), x["o"] - 4))
        x["n"] += moved
        x["o"] -= gone + moved
        reprice(x, g["rate"] - D("0.50"))
        fault(1, "bill", g, gone * g["ot"], what="combo")
        fault(4, "bill", g, moved * (g["ot"] - g["rate"]), what="combo")
        fault(3, "bill", g, x["n"] * D("0.50"), what="combo")
        g = planted["client_twice"]
        lines.append(dict(line(g)))
        fault(7, "back", g, line(g)["amount"], what="client_twice")
        g = planted["no_rate"]
        lines.remove(line(g))
        g["no_rate"] = True
        fault(5, "", g, what="no_rate")

    bills: list[dict[str, Any]] = []
    shown: dict[int, Decimal] = defaultdict(D)
    for a in att:
        shown[id(a["g"])] += a["n"] + a["o"]
    for i, g in enumerate(g for g in groups if g["vendor"]):
        bills.append({"no": f"{g['vendor'][:2].upper()}-{700 + i}", "g": g, "hours": shown[id(g)], "rate": g["cost"], "amount": shown[id(g)] * g["cost"]})

    def bill(g: dict[str, Any]) -> dict[str, Any]:
        return next(b for b in bills if b["g"] is g)

    if faults:
        g = planted["sub_hours"]
        k = D(rnd.randrange(8, 48))
        b = bill(g)
        b["hours"] += k
        b["amount"] = b["hours"] * b["rate"]
        fault(6, "hold", g, k * g["cost"], who=g["vendor"], what="sub_hours")
        g = planted["sub_twice"]
        bills.append(dict(bill(g)))
        fault(7, "hold", g, bill(g)["amount"], who=g["vendor"], what="sub_twice")
        g = planted["sub_rate"]
        b = bill(g)
        b["rate"] += D("1.00")
        b["amount"] = b["hours"] * b["rate"]
        fault(8, "hold", g, b["hours"] * D("1.00"), who=g["vendor"], what="sub_rate")

    pay: dict[str, Decimal] = defaultdict(D)
    for a in att:
        if not a["employer"]:
            pay[a["worker"]] += a["n"] + a["o"]
    if faults:
        for who in rnd.sample(sorted(pay), 2):
            pay[who] -= D(rnd.randrange(4, 20))
            g = next(a["g"] for a in att if a["worker"] == who)
            fault(11, "", g, who=who, what="underpaid")

    # harmless things that real files have: a credit note that cancels a mistake, and an old month billed late
    g = take(plain)
    x = line(g)
    for sign, no in ((1, "INV-2990"), (-1, "CN-014")):
        lines.append({**x, "no": no, "n": D(sign * 16), "o": D(0), "amount": D(sign * 16) * g["rate"]})
    late = {**line(take(plain)), "no": "INV-2991", "n": D(8), "o": D(0), "span": (date(2026, 10, 1), date(2026, 10, 31))}
    late["amount"] = D(8) * late["rate"]

    files = _files(rnd, groups, att, lines + [late], bills, pay)
    truth = {"groups": groups, "att": att, "lines": lines, "late": late, "bills": bills, "pay": dict(pay)}
    return {"files": files, "key": key, "truth": truth}


def _book(sheets: list[tuple[str, list[list[Any]], list[str]]]) -> bytes:
    from openpyxl import Workbook

    book = Workbook()
    book.remove(book.active)
    for name, rows, merges in sheets:
        ws = book.create_sheet(name)
        for r in rows:
            ws.append(r)
        for m in merges:
            ws.merge_cells(m)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _files(rnd: random.Random, groups: list[dict[str, Any]], att: list[dict[str, Any]], lines: list[dict[str, Any]], bills: list[dict[str, Any]], pay: dict[str, Decimal]) -> list[tuple[str, bytes]]:
    # one client and two sites are typed differently in the accounting system and by one supervisor
    other = {c: f"{c} Sdn Bhd" for c in CLIENTS[:3]}
    loud = {g["site"] for g in rnd.sample(groups, 2)}
    rates: list[list[Any]] = [["SERIMAS FACILITY SERVICES (made-up company)"], ["Contract rates 2026"], [], ["Client", "Site", "Role", "Bill Rate (RM)", "OT Multiplier", "From", "To"]]
    merges, first, last = [], len(rates) + 1, ""
    for g in sorted((g for g in groups if not g.get("no_rate")), key=lambda g: (g["client"], g["site"], g["role"])):
        if g["site"] != last and last and len(rates) > first:
            merges.append(f"B{first}:B{len(rates)}")
        if g["site"] != last:
            first, last = len(rates) + 1, g["site"]
        head = [g["client"], g["site"] if len(rates) + 1 == first else None, g["role"]]
        if g["change"]:
            rates.append([*head, float(g["rate"]), 1.5, date(2026, 1, 1), date(2026, 11, 15)])
            rates.append([g["client"], None, g["role"], float(g["new"]), 1.5, date(2026, 11, 16), None])
        else:
            rates.append([*head, float(g["rate"]), 1.5, date(2026, 1, 1), date(2026, 12, 31)])
    merges.append(f"B{first}:B{len(rates)}")

    work: list[list[Any]] = [["Attendance, November 2026 (made up)"], [], ["Date", "Worker Name", "Site", "Position", "Normal Hours", "OT Hours", "Approved", "Subcontractor"]]
    for a in sorted(att, key=lambda a: (a["site"], a["date"], a["worker"])):
        site = a["site"].upper() + " " if a["site"] in loud and a["date"].day > 20 else a["site"]
        work.append([_d(a["date"]), a["worker"], site, a["role"], float(a["n"]) if rnd.random() < 0.5 else str(int(a["n"])), float(a["o"]) or None, "Yes" if a["ok"] else "No", a["employer"] or None])
    total = sum((a["n"] for a in att), D(0))
    work += [[], ["TOTAL", None, None, None, float(total)]]

    inv: list[list[Any]] = [["Sales by line, exported from accounts"], ["Invoice No", "Period", "Customer", "Site", "Role", "Hours", "OT Hours", "Rate", "Amount (RM)"]]
    for x in lines:
        g, (a, b) = x["g"], x["span"]
        period = a.strftime("%b %Y") if a.day == 1 and b.day >= 30 else f"{_d(a)} - {_d(b)}"
        inv.append([x["no"], period, other.get(g["client"], g["client"]), g["site"], g["role"], float(x["n"]), float(x["o"]), float(x["rate"]), _rm(x["amount"]) if x["amount"] >= 0 else f"-{_rm(-x['amount'])}"])
    inv += [[], ["Grand Total", None, None, None, None, None, None, None, _rm(sum((x["amount"] for x in lines), D(0)))]]

    sub: list[list[Any]] = [["Subcontractor bills received"], ["Vendor", "Bill No", "Period", "Site", "Role", "Hours", "Rate", "Amount", "Agreed Rate"]]
    for b in bills:
        g = b["g"]
        sub.append([b["g"]["vendor"], b["no"], "November 2026", g["site"], g["role"], float(b["hours"]), float(b["rate"]), _rm(b["amount"]), float(g["cost"])])

    paid = io.StringIO()
    write = csv.writer(paid, lineterminator="\r\n")
    write.writerow(["Employee Name", "Period", "Hours Paid"])
    for who in sorted(pay):
        write.writerow([who, "11/2026", f"{pay[who]}"])
    return [
        ("contract rates (made up).xlsx", _book([("Rates", rates, merges)])),
        ("attendance November (made up).xlsx", _book([("Attendance", work, [])])),
        ("invoices November (made up).xlsx", _book([("Invoice lines", inv, [])])),
        ("subcontractor bills (made up).xlsx", _book([("Bills", sub, [])])),
        ("pay list November (made up).csv", paid.getvalue().encode("utf-8")),
    ]


# -- guards charged by the guard-hour and cleaners by the person --------------------------------------
#
# The guard contracts are priced as Malaysian tenders price them: guards a shift x 12 hours x 30.5 days x a price an hour, day and
# night on their own lines. The cleaning contracts are a price a person a month with money off for a missed day.

DAYS_IN_CONTRACT = D("30.5")
GUARD_SITES = [  # site, client, guards by day, guards by night, price an hour
    ("RESIDENSI MENARA SINAR", "JMB Residensi Menara Sinar", 3, 3, D("9.80")),
    ("RIMBA DATA HALL", "Rimba Data Services", 2, 2, D("10.60")),
    ("KENANGA LOGISTICS PARK", "Kenanga Logistics", 3, 2, D("9.50")),
    ("NUSA COLD CHAIN", "Nusa Cold Chain", 0, 3, D("9.90")),
]
CLEAN_SITES = [  # site, client, people, price a person a month, off a missed day
    ("HARBOURLIGHT MALL", "Harbourlight Retail", 12, 2500, 96),
    ("KLINIK BUKIT EMBUN", "Bukit Embun Healthcare", 9, 2600, 100),
    ("SEKOLAH SERI PELANGI", "Pelangi Education", 8, 2400, 92),
    ("WISMA ANGGERIK", "Anggerik Property", 6, 2450, 94),
]
HEAD_VENDOR = "Arus Guard Agency"
GIVEN = "Aminah Rohana Kumari Farah Rahim Lina Zainab Dewi Parames Hasnah Sumi Fatimah Mariam Govindan Azlan Siti Nurul Ravi Hafiz Aisyah Suresh Danial Hana Vijay Liyana Prakash".split()


def _cents(x: Decimal) -> Decimal:
    return x.quantize(D("0.01"))


def _person(names: Any, marks: dict[int, Any]) -> dict[str, Any]:
    return {"name": next(names), "marks": marks, "ot": 0, "employer": ""}


def _guards(names: Any, site: str, client: str, day: int, night: int, rate: Decimal, firm: str = "") -> dict[str, Any]:
    """One more guard than posts on each shift, so that somebody rests each day and every post is manned."""
    people = []
    for code, posts in (("D", day), ("N", night)):
        for i in range(posts + 1 if posts else 0):
            people.append(_person(names, {d.day: "OFF" if (d.day + i) % (posts + 1) == 0 else code for d in _days()}))
    return {"site": site, "client": client, "kind": "guard", "day": day, "night": night, "rate": rate, "people": people, "firm": firm}


def _cleaners(names: Any, site: str, client: str, heads: int, price: int, off: int, firm: str = "") -> dict[str, Any]:
    people = [_person(names, {d.day: "OFF" if d.weekday() == 6 else "P" for d in _days()}) for _ in range(heads)]
    return {"site": site, "client": client, "kind": "clean", "heads": heads, "price": price, "off": off, "ot": 0, "people": people, "firm": firm}


def _on(p: dict[str, Any], code: str, at_least: int = 3) -> list[int]:
    return [d for d, m in p["marks"].items() if m == code and d >= at_least]


def _contract(s: dict[str, Any], shift: str) -> Decimal:
    return _cents(s[shift] * 12 * DAYS_IN_CONTRACT * s["rate"])


def _month(seed: int, sites: list[dict[str, Any]], names: Any, rnd: random.Random, plant: dict[str, dict[str, Any]], pay: bool) -> dict[str, Any]:
    key: list[dict[str, Any]] = []
    fines: list[list[Any]] = []

    def fault(check: int, bucket: str, site: str, amount: Decimal | int, who: str = "") -> None:
        key.append({"check": check, "bucket": bucket, "site": site, "amount": D(amount), "who": who})

    def stand_in(s: dict[str, Any]) -> None:
        """A cleaner is away and a reliever stands in: nothing comes off."""
        p = s["people"][1]
        day = rnd.choice(_on(p, "P"))
        p["marks"][day] = "MC"
        s["people"].append({**_person(names, {day: "P"}), "reliever": True})

    if plant:
        stand_in([s for s in sites if s["kind"] == "clean"][-1])
        if s := plant.get("replaced"):  # a guard away, and the one who rests that day comes in
            day = rnd.choice(_on(s["people"][0], "D"))
            resting = next(p for p in s["people"] if p["marks"][day] == "OFF" and "D" in p["marks"].values())
            s["people"][0]["marks"][day] = "A"
            resting["marks"][day] = "D"
        if s := plant.get("absent"):
            days = rnd.sample(_on(s["people"][0], "D"), rnd.randrange(2, 5))
            for day in days:
                s["people"][0]["marks"][day] = "A"
            fault(13, "back", s["site"], _cents(len(days) * 12 * s["rate"]))
        if s := plant.get("late"):  # the replacement came three hours into the shift
            p = next(p for p in s["people"] if "N" in p["marks"].values())
            p["marks"][rnd.choice(_on(p, "N"))] = 9
            fault(13, "back", s["site"], _cents(3 * s["rate"]))
        if s := plant.get("extra_guard"):
            s["people"].append(_person(names, {d.day: "N" for d in _days()}))
            fault(12, "bill", s["site"], _cents(30 * 12 * s["rate"]))
        if s := plant.get("fined"):
            listed = [(3, "Late more than 10 minutes", 50), (11, "Asleep on duty", 50), (19, "Incident report sent late", 100)]
            fines += [[f"{d}/11/2026", s["site"], s["people"][i]["name"], what, amount] for i, (d, what, amount) in enumerate(listed)]
            fault(19, "back", s["site"], 200)
        if s := plant.get("missed_day"):
            p = s["people"][0]
            days = rnd.sample(_on(p, "P"), rnd.randrange(3, 6))
            for day in days:
                p["marks"][day] = "A"
            fault(13, "back", s["site"], len(days) * s["off"])
        if s := plant.get("extra"):
            s["people"].append(_person(names, {d.day: "OFF" if d.weekday() == 6 else "P" for d in _days()}))
            fault(12, "bill", s["site"], s["price"])
        if s := plant.get("vacant"):
            s["people"].pop(0)
            fault(14, "back", s["site"], s["price"])
        if s := plant.get("deducted"):
            p = s["people"][2]
            p["marks"][rnd.choice(_on(p, "P"))] = "A"
            s["credit"] = s["off"]
        if s := plant.get("price"):
            s["billed_price"] = s["price"] + (50 if pay else -50)
            fault(3, "back" if pay else "bill", s["site"], 50 * s["heads"])
        if s := plant.get("overtime"):
            s["ot"] = 18
            s["people"][0]["ot"] = hours = rnd.randrange(12, 40)
            fault(17, "bill", s["site"], hours * 18)
        if s := plant.get("sub"):
            for p in s["people"][:3]:
                p["employer"] = HEAD_VENDOR
            fault(6, "hold", s["site"], 1900, HEAD_VENDOR)

    none = plant.get("no_invoice")
    if none:
        fault(15, "bill", none["site"], _contract(none, "day") + _contract(none, "night"))

    guard_rows: list[list[Any]] = [["NAMA PELANGGAN", "LOKASI", "SYIF", "BIL. PEKERJA (KONTRAK)", "JAM SESYIF", "HARI", "KADAR SEJAM (RM)"]]
    clean_rows: list[list[Any]] = [["NAMA PELANGGAN", "LOKASI", "BIL. PEKERJA (KONTRAK)", "KADAR SEORANG / SEBULAN (RM)", "POTONGAN TIDAK HADIR SEHARI (RM)", "KADAR OT SEJAM (RM)"]]
    for s in sites:
        who = s["firm"] if pay else s["client"]
        if s["kind"] == "guard":
            guard_rows += [[who, s["site"], word, s[shift], 12, float(DAYS_IN_CONTRACT), float(s["rate"])] for shift, word in (("day", "Siang"), ("night", "Malam")) if s[shift]]
        else:
            clean_rows.append([who, s["site"], s["heads"], s["price"], s["off"], s["ot"] or None])
    title = [["SENARAI KADAR KONTRAK (syarikat rekaan / made up)"], []]

    sheets = []
    for s in sites:
        grid: list[list[Any]] = [["REKOD KEHADIRAN (made up)"], [f"JADUAL KEHADIRAN PEKERJA - {s['site']}"], ["BULAN: NOVEMBER 2026"], [], ["BIL", "NAMA PEKERJA", "MAJIKAN", *range(1, 31), "OT (JAM)"]]
        grid += [[i, p["name"], p["employer"] or None, *[p["marks"].get(d) for d in range(1, 31)], p["ot"]] for i, p in enumerate(s["people"], 1)]
        grid += [[], ["PETUNJUK: P=HADIR, D=SYIF SIANG, N=SYIF MALAM, A=TIDAK HADIR, MC=CUTI SAKIT, OFF=CUTI MINGGUAN"]]
        if pay:
            grid.append(["Disahkan oleh (Property Manager): ____________" if s is plant.get("unsigned") else "Disahkan oleh (Property Manager): signed, 2 Dec 2026"])
        sheets.append((s["site"][:31], grid, ["A2:K2"]))

    firm_head = "Supplier Name" if pay else "Debtor Name"
    inv: list[list[Any]] = [["Invoices received (made up)" if pay else "Sales invoice listing (made up)"], ["Invoice No", "Date", firm_head, "Description", "Site", "Qty", "UOM", "Unit Price", "Amount (RM)"]]
    number = 3100
    taxed = plant.get("absent")
    for s in sites:
        if s is none:
            continue
        number += 1
        no = f"INV-{number}"
        who = s["firm"] if pay else s["client"]
        if s["kind"] == "guard":
            total = D(0)
            for shift, word in (("day", "Day shift 7am to 7pm"), ("night", "Night shift 7pm to 7am")):
                if s[shift]:
                    amount = _contract(s, shift)
                    total += amount
                    inv.append([no, "30/11/2026", who, f"Security guards, {word} - Nov 2026", s["site"], float(s[shift] * 12 * DAYS_IN_CONTRACT), "HR", float(s["rate"]), float(amount)])
            if s is taxed:
                inv.append([no, "30/11/2026", who, "SST 8% - Nov 2026", s["site"], None, None, None, float(_cents(total * D("0.08")))])
        else:
            unit = s.get("billed_price", s["price"])
            inv.append([no, "30/11/2026", who, "Cleaning services - Nov 2026", s["site"], s["heads"], "PAX", unit, s["heads"] * unit])
            if s.get("credit"):
                inv.append([f"CN-{number}", "30/11/2026", who, "Less: absent 1 day - Nov 2026", s["site"], None, None, None, -s["credit"]])
    files = [
        ("senarai kadar (made up).xlsx", _book([("Pengawal", title + guard_rows, []), ("Pembersihan", title + clean_rows, [])])),
        ("kehadiran November (made up).xlsx", _book(sheets)),
        ("invoices November (made up).xlsx", _book([("Invoices", inv, [])])),
    ]
    if fines:
        files.append(("senarai denda (made up).xlsx", _book([("Denda", [["Date", "Site", "Guard Name", "Kesalahan", "Denda (RM)"], *fines], [])])))
    if s := plant.get("sub"):  # the agency's three people, and a bill for one more person than came
        files.append(("subcontractor bills (made up).xlsx", _book([("Bills", [["Vendor", "Bill No", "Period", "Site", "Hours", "Rate", "Amount"], [HEAD_VENDOR, "AR-551", "November 2026", s["site"], 4, 1900, 7600]], [])])))
    return {"files": files, "key": key, "sites": sites, "people": sum(len(s["people"]) for s in sites), "side": "pay" if pay else "send"}


def make_heads(seed: int = 1, *, faults: bool = True) -> dict[str, Any]:
    """A guard and cleaning firm that sends the bills: about 60 people and 8 clients."""
    rnd = random.Random(seed)
    names = iter(rnd.sample([f"{a} {b}".upper() for a in GIVEN for b in LAST], 90))
    guards = [_guards(names, *row) for row in GUARD_SITES]
    cleans = [_cleaners(names, *row) for row in CLEAN_SITES]
    plant: dict[str, dict[str, Any]] = {}
    if faults:
        condo, hall, park, cold = guards
        a, b, c, d = rnd.sample(cleans, 4)
        plant = {"absent": condo, "replaced": condo, "fined": park, "late": park, "extra_guard": hall, "no_invoice": cold, "missed_day": a, "deducted": a, "extra": b, "vacant": c, "overtime": c, "sub": d, "price": d}
    return _month(seed, guards + cleans, names, rnd, plant, False)


def make_payer(seed: int = 1, *, faults: bool = True) -> dict[str, Any]:
    """A building manager with 6 buildings, 2 guard firms and 1 cleaning firm, who pays the bills."""
    rnd = random.Random(seed)
    names = iter(rnd.sample([f"{a} {b}".upper() for a in GIVEN for b in LAST], 90))
    firms = ("Perisai Setia Security", "Gagah Bina Guards", "Kilat Bersih Services")
    guards = [
        _guards(names, "PANGSAPURI SERI MELUR", "", 2, 2, D("9.60"), firms[0]),
        _guards(names, "RESIDENSI BAYU", "", 3, 2, D("9.80"), firms[0]),
        _guards(names, "MENARA CEMPAKA", "", 2, 2, D("10.20"), firms[1]),
        _guards(names, "PLAZA KEMBOJA", "", 2, 1, D("9.90"), firms[1]),
    ]
    cleans = [_cleaners(names, "DESA KENANGA", "", 6, 2300, 88, firms[2]), _cleaners(names, "VILLA TERATAI", "", 5, 2400, 92, firms[2])]
    plant: dict[str, dict[str, Any]] = {}
    if faults:
        a, b, c, d = guards
        x, y = cleans
        plant = {"absent": a, "fined": b, "late": c, "replaced": d, "unsigned": d, "missed_day": x, "price": y}
    return _month(seed, guards + cleans, names, rnd, plant, True)


def make_factory(seed: int = 1, *, faults: bool = True) -> dict[str, Any]:
    """The factory demo: a made-up factory that pays a guard firm and a cleaning firm. Only the guard bill does not match."""
    rnd = random.Random(seed)
    names = iter(rnd.sample([f"{a} {b}".upper() for a in GIVEN for b in LAST], 20))
    guard = _guards(names, "KILANG PELITA", "", 2, 2, D("9.60"), "Perisai Setia Security (made up)")
    clean = _cleaners(names, "KILANG PELITA OFFICE", "", 3, 2300, 88, "Kilat Bersih Services (made up)")
    return _month(seed, [guard, clean], names, rnd, {"absent": guard} if faults else {}, True)
