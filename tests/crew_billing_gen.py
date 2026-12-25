"""Made-up companies for the billing check, one mistake at most per site, with the answer key worked out here.

Nothing is taken from ``billing.py`` or ``billing_sample.py``: each figure in the key is plain arithmetic on what was planted.
A company is some sites, each charged one of five ways: by the hour, by the shift, per person a month, a fixed price a month,
or guard posts (guards a shift x hours x days x price an hour).

Other layouts (the building in the description, two ways of charging in one building, day and night lines, other headings, no price
list) are drawn by ``crew_billing_manager``, which uses ``book`` from here.
"""

from __future__ import annotations

import io
import random
from datetime import date
from decimal import Decimal
from typing import Any

from openpyxl import Workbook

D = Decimal
BASES = ("hour", "shift", "head", "fixed", "post")
FAULTS = {
    "hour": ("none", "short", "over", "cheap", "no_invoice"),
    "shift": ("none", "short", "over", "cheap", "no_invoice"),
    "head": ("none", "absent", "replaced", "leave", "extra", "joiner", "vacant", "dear", "cheap", "no_invoice", "deducted", "overtime"),
    "fixed": ("none", "absent", "replaced", "vacant", "dear", "cheap", "no_invoice", "deducted"),
    "post": ("none", "absent", "replaced", "late", "extra", "fined", "dear", "cheap", "no_invoice", "sst", "sst_inside", "deducted"),
}
DAYS = range(1, 31)  # November 2026
WORK = [d for d in DAYS if date(2026, 11, d).weekday() != 6]


def cents(x: Decimal) -> Decimal:
    return x.quantize(D("0.01"))


def book(sheets: list[tuple[str, list[list[Any]]]]) -> bytes:
    out, made = io.BytesIO(), Workbook()
    made.remove(made.active)
    for name, rows in sheets:
        ws = made.create_sheet(name)
        for row in rows:
            ws.append(row)
    made.save(out)
    return out.getvalue()


class Company:
    def __init__(self, seed: int, bases: list[str]) -> None:
        self.rnd = random.Random(seed)
        self.n = 0
        self.key: list[tuple[int, str, str, Decimal]] = []
        self.planted: list[tuple[str, str]] = []
        self.rates: dict[str, list[list[Any]]] = {b: [] for b in BASES}
        self.grids: list[tuple[str, list[list[Any]]]] = []
        self.invoices: list[list[Any]] = []
        self.fines: list[list[Any]] = []
        for i, basis in enumerate(bases):
            self.site(f"SITE {chr(65 + i)} {basis.upper()}", f"Client {chr(65 + i)}", basis, self.rnd.choice(FAULTS[basis]))

    def person(self, marks: dict[int, Any], ot: int = 0) -> dict[str, Any]:
        self.n += 1
        return {"name": f"WORKER {self.n:03d}", "marks": marks, "ot": ot}

    def fault(self, check: int, bucket: str, site: str, amount: Decimal | int) -> None:
        self.key.append((check, bucket, site, cents(D(amount))))

    def grid(self, site: str, people: list[dict[str, Any]]) -> None:
        rows: list[list[Any]] = [["Made-up firm"], [f"JADUAL KEHADIRAN PEKERJA - {site}"], ["BULAN: NOVEMBER 2026"], [], ["BIL", "NAMA PEKERJA", *DAYS, "OT (JAM)"]]
        rows += [[i, p["name"], *[p["marks"].get(d) for d in DAYS], p["ot"]] for i, p in enumerate(people, 1)]
        rows += [[], ["PETUNJUK: P=HADIR, D=SYIF SIANG, N=SYIF MALAM, A=TIDAK HADIR, MC=CUTI SAKIT, OFF=CUTI MINGGUAN"]]
        self.grids.append((site[:31], rows))

    def invoice(self, client: str, site: str, what: str, qty: Any, uom: str, price: Any, amount: Decimal) -> None:
        self.invoices.append([f"I{len(self.invoices) + 1}", "30/11/2026", client, f"{what} - Nov 2026", site, None if qty is None else float(qty), uom or None, None if price is None else float(price), float(amount)])

    def site(self, site: str, client: str, basis: str, fault: str) -> None:
        self.planted.append((basis, fault))
        getattr(self, basis)(site, client, fault)

    # -- by the hour and by the shift -----------------------------------------------

    def hour(self, site: str, client: str, fault: str) -> None:
        self.units(site, client, fault, "hour", D(self.rnd.choice(["11.00", "14.50", "26.00"])), 8, "HR")

    def shift(self, site: str, client: str, fault: str) -> None:
        self.units(site, client, fault, "shift", D(self.rnd.choice(["110", "135", "160"])), 1, "SHIFT")

    def units(self, site: str, client: str, fault: str, basis: str, rate: Decimal, each: int, uom: str) -> None:
        mark: Any = each if basis == "hour" else "P"
        people = [self.person({d: mark if d in WORK else "OFF" for d in DAYS}) for _ in range(self.rnd.randrange(3, 7))]
        self.rates[basis].append([client, site, float(rate)])
        self.grid(site, people)
        worked = D(len(people) * len(WORK) * each)
        k = D(self.rnd.randrange(3, 20))
        billed, price = worked, rate
        if fault == "short":
            billed -= k
            self.fault(1, "bill", site, k * rate)
        elif fault == "over":
            billed += k
            self.fault(2, "back", site, k * rate)
        elif fault == "cheap":
            price = rate - 1
            self.fault(3, "bill", site, billed)
        if fault == "no_invoice":
            self.fault(1, "bill", site, worked * rate)
        else:
            self.invoice(client, site, "Services", billed, uom, price, billed * price)

    # -- per person and fixed price a month ---------------------------------------------

    def head(self, site: str, client: str, fault: str) -> None:
        self.monthly(site, client, fault, "head")

    def fixed(self, site: str, client: str, fault: str) -> None:
        self.monthly(site, client, fault, "fixed")

    def monthly(self, site: str, client: str, fault: str, basis: str) -> None:
        heads = self.rnd.randrange(4, 9)
        price = D(self.rnd.choice([2400, 2600, 2850, 3000]))
        off = D(self.rnd.choice([90, 100, 115]))
        ot_price = D(18)
        people = [self.person({d: "P" if d in WORK else "OFF" for d in DAYS}) for _ in range(heads)]
        total = price * heads if basis == "head" else price * heads - 500  # a fixed price is one figure for the site
        deducted = D(0)
        billed_heads, unit = heads, price
        absent = lambda who, n: [people[who]["marks"].__setitem__(d, "A") for d in self.rnd.sample(WORK, n)]  # noqa: E731
        if fault == "absent":
            n = self.rnd.randrange(1, 5)
            absent(0, n)
            self.fault(13, "back", site, n * off)
        elif fault == "replaced":
            for d in self.rnd.sample(WORK, 3):
                people[0]["marks"][d] = self.rnd.choice(["A", "MC"])
                people.append(self.person({d: "P"}))
        elif fault == "leave":
            people[1]["marks"][self.rnd.choice(WORK)] = "MC"
        elif fault == "extra":
            people.append(self.person({d: "P" if d in WORK else "OFF" for d in DAYS}))
            self.fault(12, "bill", site, price)
        elif fault == "joiner":
            people.append(self.person({d: "P" if d in WORK else "OFF" for d in DAYS if d >= 16}))
            self.fault(12, "bill", site, price * 15 / 30)
        elif fault == "vacant":
            people.pop(0)
            share = price if basis == "head" else total / heads
            self.fault(14, "back", site, share)
        elif fault == "deducted":
            absent(2, 1)
            deducted = off
        elif fault == "overtime":
            hours = self.rnd.randrange(5, 30)
            people[0]["ot"] = hours
            self.fault(17, "bill", site, hours * ot_price)
        if basis == "head":
            self.rates[basis].append([client, site, heads, float(price), float(off), float(ot_price)])
        else:
            self.rates[basis].append([client, site, heads, float(total), float(off)])
        self.grid(site, people)
        gap = D(0)
        if fault in ("dear", "cheap"):
            step = D(50) if fault == "dear" else D(-50)
            unit = price + step
            gap = step * heads if basis == "head" else step
            total_billed = total + gap
            self.fault(3, "back" if fault == "dear" else "bill", site, abs(gap))
        else:
            total_billed = total
        if fault == "no_invoice":
            self.fault(15, "bill", site, total)
            return
        if basis == "head":
            self.invoice(client, site, "Cleaning", billed_heads, "PAX", unit, unit * billed_heads)
        else:
            self.invoice(client, site, "Cleaning, fixed price", 1, "LOT", total_billed, total_billed)
        if deducted:
            self.invoice(client, site, "Less: absent", None, "", None, -deducted)

    # -- guard posts ----------------------------------------------------------------------------

    def post(self, site: str, client: str, fault: str) -> None:
        by_shift = {"D": self.rnd.randrange(1, 4), "N": self.rnd.randrange(1, 4)}
        rate = D(self.rnd.choice(["9.40", "9.80", "10.50"]))
        people = []
        for code, posts in by_shift.items():
            people += [self.person({d: "OFF" if (d + i) % (posts + 1) == 0 else code for d in DAYS}) for i in range(posts + 1)]
        contract = {code: cents(D(posts) * 12 * D("30.5") * rate) for code, posts in by_shift.items()}
        whole = sum(contract.values(), D(0))
        on = lambda p, code: [d for d, m in p["marks"].items() if m == code and d > 2]  # noqa: E731
        add, credit, extra_amount = D(0), D(0), D(0)
        first = people[0]
        if fault in ("absent", "deducted"):
            days = self.rnd.sample(on(first, "D"), self.rnd.randrange(1, 4))
            for d in days:
                first["marks"][d] = "A"
            worth = cents(len(days) * 12 * rate)
            if fault == "absent":
                self.fault(13, "back", site, worth)
            else:
                credit = worth
        elif fault == "replaced":
            d = self.rnd.choice(on(first, "D"))
            resting = next(p for p in people[: by_shift["D"] + 1] if p["marks"][d] == "OFF")
            first["marks"][d], resting["marks"][d] = "A", "D"
        elif fault == "late":
            d, late = self.rnd.choice(on(first, "D")), self.rnd.randrange(1, 6)
            first["marks"][d] = 12 - late
            self.fault(13, "back", site, late * rate)
        elif fault == "extra":
            people.append(self.person({d: "N" for d in DAYS}))
            extra_amount = cents(30 * 12 * rate)
            self.fault(12, "bill", site, extra_amount)
        elif fault == "fined":
            amounts = [self.rnd.choice([50, 100]) for _ in range(self.rnd.randrange(1, 4))]
            self.fines += [[f"{4 + i}/11/2026", site, first["name"], "Late", a] for i, a in enumerate(amounts)]
            self.fault(19, "back", site, sum(amounts))
        elif fault == "dear":
            add = D(self.rnd.randrange(100, 900))
            self.fault(3, "back", site, add)
        elif fault == "cheap":
            add = -D(self.rnd.randrange(100, 900))
            self.fault(1, "bill", site, -add)
        for code, posts in by_shift.items():
            self.rates["post"].append([client, site, "Siang" if code == "D" else "Malam", posts, 12, 30.5, float(rate)])
        self.grid(site, people)
        if fault == "no_invoice":
            self.fault(15, "bill", site, whole)
            return
        for i, (code, posts) in enumerate(by_shift.items()):
            amount = contract[code] + (add if i == 0 else 0)
            if fault == "sst_inside":
                amount = cents(amount * D("1.08"))
            self.invoice(client, site, f"Security guards, {'day' if code == 'D' else 'night'} shift", posts * 12 * D("30.5"), "HR", rate, amount)
        if fault == "sst":
            self.invoice(client, site, "SST 8%", None, "", None, cents(whole * D("0.08")))
        if credit:
            self.invoice(client, site, "Less: absent hours", None, "", None, -credit)

    def files(self) -> list[tuple[str, bytes]]:
        heads = {
            "hour": ["Client", "Site", "Rate per hour"],
            "shift": ["Client", "Site", "Rate per shift"],
            "head": ["NAMA PELANGGAN", "LOKASI", "BIL. PEKERJA (KONTRAK)", "KADAR SEORANG / SEBULAN (RM)", "POTONGAN TIDAK HADIR SEHARI (RM)", "KADAR OT SEJAM (RM)"],
            "fixed": ["Client", "Site", "Heads", "Fixed price per month (RM)", "Deduction per missed shift"],
            "post": ["NAMA PELANGGAN", "LOKASI", "SYIF", "BIL. PEKERJA (KONTRAK)", "JAM SESYIF", "HARI", "KADAR SEJAM (RM)"],
        }
        out = [
            ("contract.xlsx", book([(b, [heads[b], *rows]) for b, rows in self.rates.items() if rows])),
            ("attendance.xlsx", book(self.grids)),
        ]
        if self.invoices:
            out.append(("invoices.xlsx", book([("Invoices", [["Invoice No", "Date", "Debtor Name", "Description", "Site", "Qty", "UOM", "Unit Price", "Amount (RM)"], *self.invoices])])))
        if self.fines:
            out.append(("penalties.xlsx", book([("Penalties", [["Date", "Site", "Guard Name", "Kesalahan", "Denda (RM)"], *self.fines])])))
        return out


def companies() -> list[tuple[str, int, list[str], str]]:
    """(group, seed, the sites' ways of charging, side): 60 for each way, 40 mixed, every second one read by the payer."""
    out = []
    for b, basis in enumerate(BASES):
        out += [(basis, 1000 * b + i, [basis] * 3, "pay" if i % 2 else "send") for i in range(60)]
    for i in range(40):
        rnd = random.Random(9000 + i)
        out.append(("mixed", 9000 + i, [rnd.choice(BASES) for _ in range(5)], "pay" if i % 2 else "send"))
    return out
