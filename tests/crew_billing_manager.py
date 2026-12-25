"""The papers of a property manager who pays guard and cleaning firms, in her own layout, with the answer key worked out here.

Nothing is taken from the code under test. A building has guards charged by the shift and cleaners charged by the month, so one
building has two ways of charging. The bill names the building only inside the description and has no column for the position.
``Papers(seed)`` draws the headings, the roster layout, the words and the mistakes; ``her_own()`` is the one a tester played by hand.
"""

from __future__ import annotations

import random
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from tests.crew_billing_gen import book

D = Decimal
DAYS = range(1, 31)  # November 2026
WORK = [d for d in DAYS if date(2026, 11, d).weekday() != 6]
NAMES = [
    "Cempaka Indah",
    "Teratai Emas",
    "Kenanga Point",
    "Melur Heights",
    "Dahlia Court",
    "Seroja Park",
]
#: the headings of the price list, as different people write them
HEADS = [
    [
        "Property",
        "Contractor",
        "Position",
        "Shift",
        "Strength",
        "Rate (RM)",
        "Charged per",
        "Deduction per absent day (RM)",
    ],
    [
        "Building",
        "Service Provider",
        "Post",
        "Shift",
        "No. of Staff",
        "Unit Rate (RM)",
        "Unit",
        "Absent deduction (RM)",
    ],
    [
        "Bangunan",
        "Kontraktor",
        "Jawatan",
        "Syif",
        "Bilangan",
        "Kadar (RM)",
        "Dikira setiap",
        "Potongan tidak hadir sehari (RM)",
    ],
    [
        "Premises",
        "Vendor",
        "Position",
        "Shift",
        "Headcount",
        "Price (RM)",
        "Basis",
        "Penalty per absent day (RM)",
    ],
    [
        "Tower",
        "Contractor",
        "Designation",
        "Shift",
        "Manpower",
        "Rate",
        "Charge basis",
        "Deduction per day",
    ],
    [
        "Lokasi",
        "Syarikat",
        "Jawatan",
        "Syif",
        "Bil. Pekerja",
        "Harga (RM)",
        "Caj setiap",
        "Potongan (RM)",
    ],
    ["Project", "Supplier", "Service", "Shift", "Pax", "Rate RM", "Per", "Deduction (RM)"],
    [
        "Block",
        "Contractor",
        "Role",
        "Shift",
        "Strength",
        "Contract rate (RM)",
        "Billing basis",
        "Absent deduction",
    ],
]
PER_SHIFT = ["shift", "Per shift", "syif", "guard per shift", "shift (12 hours)"]
PER_MONTH = ["month", "cleaner per month", "Per person per month", "orang sebulan", "head / month"]
#: (in the price list, in the roster, in the bill)
GUARD = [
    ("Security Guard", "Guard", "Security guards"),
    ("Guard", "Guard", "Guard service"),
    ("Pengawal Keselamatan", "Pengawal", "Khidmat kawalan keselamatan"),
    ("Security guard", "Security Guard", "Provision of security personnel"),
]
CLEAN = [
    ("Cleaner", "Cleaner", "Cleaners"),
    ("Cleaning", "Cleaner", "Cleaning service"),
    ("Pembersih", "Pembersih", "Perkhidmatan pembersihan"),
    ("Cleaner", "Cleaners", "Housekeeping and cleaning"),
]
FAULTS = ("rate", "vacant", "double", "absent_cleaner", "absent_guard", "sum")


@dataclass
class Building:
    name: str
    guards: int
    guard_price: Decimal
    guard_off: Decimal
    cleaners: int
    clean_price: Decimal
    clean_off: Decimal
    faults: tuple[str, ...] = ()


@dataclass
class Papers:
    buildings: list[Building]
    head: list[str] = field(default_factory=lambda: list(HEADS[0]))
    words: tuple[tuple[str, str, str], tuple[str, str, str]] = (GUARD[0], CLEAN[0])
    per: tuple[str, str] = ("shift", "month")
    roster: str = "status"  # status, hours or grid
    prefix: str = "Pangsapuri "  # how the roster writes the building in front of its name
    contract: bool = True
    site_column: bool = False
    stray: bool = False  # a line with no building on it
    rebate: bool = False  # the firm took its absent guard off by itself
    sst: str = "SST 8%"
    rnd: random.Random = field(default_factory=lambda: random.Random(1))

    def __post_init__(self) -> None:
        self.key: list[tuple[int, str, str, Decimal]] = []
        self.price: list[list[Any]] = []
        self.bill: list[list[Any]] = []
        self.list: list[list[Any]] = []
        self.grids: list[tuple[str, list[list[Any]]]] = []
        self.n = 0
        for b in self.buildings:
            self._building(b)
        if self.stray:
            self._line(
                "PS-900",
                "Additional manpower as requested - Nov 2026",
                "",
                3,
                "shift",
                D(115),
                D(345),
            )

    # -- the papers -----------------------------------------------------------------

    def fault(self, check: int, b: Building, role: str, money: Decimal | int) -> None:
        self.key.append((check, b.name, role, D(money).quantize(D("0.01"))))

    def _line(
        self,
        no: str,
        words: str,
        site: str,
        qty: Any,
        unit: Any,
        rate: Any,
        amount: Decimal,
        firm: str = "Perisai Setia",
    ) -> None:
        n = lambda v: None if v is None else v if isinstance(v, str) else float(v)  # noqa: E731
        self.bill.append(
            [
                no,
                "30/11/2026",
                firm,
                words,
                *([site] if self.site_column else []),
                n(qty),
                unit,
                n(rate),
                float(amount),
            ]
        )

    def _person(self) -> str:
        self.n += 1
        return f"Person {self.n:03d}"

    def _building(self, b: Building) -> None:
        (guard, g_roster, g_bill), (clean, c_roster, c_bill) = self.words
        for shift in ("Day", "Night"):
            self.price.append(
                [
                    b.name,
                    "Perisai Setia",
                    guard,
                    shift,
                    b.guards,
                    float(b.guard_price),
                    self.per[0],
                    float(b.guard_off),
                ]
            )
        self.price.append(
            [
                b.name,
                "Kilat Bersih",
                clean,
                "Day",
                b.cleaners,
                float(b.clean_price),
                self.per[1],
                float(b.clean_off),
            ]
        )

        people: list[
            tuple[str, str, str, dict[int, str]]
        ] = []  # name, role in the roster, shift, day: status
        for shift in ("Day", "Night"):
            people += [
                (self._person(), g_roster, shift, dict.fromkeys(DAYS, "Present"))
                for _ in range(b.guards)
            ]
        heads = b.cleaners - ("vacant" in b.faults)
        people += [
            (self._person(), c_roster, "Day", {d: "Present" if d in WORK else "Off" for d in DAYS})
            for _ in range(heads)
        ]
        no, no2 = f"PS-{100 + self.n}", f"KB-{100 + self.n}"
        at = f"{b.name}, "

        night, extra = b.guard_price, []
        if "rate" in b.faults:
            night = b.guard_price + self.rnd.randrange(3, 12)
            self.fault(3, b, "guard", (night - b.guard_price) * b.guards * 30)
        off = D(0)
        if "absent_guard" in b.faults or self.rebate:
            people[0][3][self.rnd.choice(WORK[:12])] = (
                "Absent"  # never on the open day, when two more would hide it
            )
            if self.rebate:
                off = b.guard_off
            else:
                self.fault(
                    13 if self.contract else 2,
                    b,
                    "guard",
                    b.guard_off if self.contract else b.guard_price,
                )  # without a contract: one shift too many, at the price on the bill
        if (
            "double" in b.faults
        ):  # two guards more on one day, on the roster, and the line for them twice
            day = self.rnd.choice(WORK[12:])
            people += [(self._person(), g_roster, "Day", {day: "Present"}) for _ in range(2)]
            extra = [(f"{g_bill} at {b.name}, extra for open day {day} Nov 2026", 2)] * 2
            self.fault(7, b, "guard", 2 * b.guard_price)
        for shift, price in (("day", b.guard_price), ("night", night)):
            self._line(
                no,
                f"{g_bill}, {at}{shift} shift, Nov 2026",
                b.name,
                b.guards * 30,
                "shift",
                price,
                b.guards * 30 * price,
            )
        for words, qty in extra:
            self._line(no, words, b.name, qty, "shift", b.guard_price, qty * b.guard_price)
        if off:
            self._line(
                no, f"Less: absent guard at {b.name}, 1 shift", b.name, None, None, None, -off
            )

        if "vacant" in b.faults:
            self.fault(14, b, "clean", b.clean_price)
        if "absent_cleaner" in b.faults:
            people[2 * b.guards][3][self.rnd.choice(WORK)] = "Absent"
            if self.contract:  # without a contract nobody can say what comes off
                self.fault(13, b, "clean", b.clean_off)
        amount = b.cleaners * b.clean_price
        if "sum" in b.faults:
            wrong = D(270) if amount == 9250 else D(self.rnd.choice([270, 180, 45, 630]))
            wrong += (
                D(17) if (wrong * 100) % amount == 0 else D(0)
            )  # an exact percentage is a question of its own, with its own test
            amount += wrong
            self.fault(21, b, "clean", wrong)
        self._line(
            no2,
            f"{c_bill} - {b.name} - Nov 2026",
            b.name,
            b.cleaners,
            "month",
            b.clean_price,
            amount,
            "Kilat Bersih",
        )
        for number, firm in ((no, "Perisai Setia"), (no2, "Kilat Bersih")):
            total = sum(D(str(r[-1])) for r in self.bill if r[0] == number)
            self._line(
                number,
                self.sst,
                "",
                "8%" if self.sst == "SST 8%" else None,
                None,
                None,
                (total * D("0.08")).quantize(D("0.01")),
                firm,
            )
        self._roster(self.prefix + b.name, people)

    def _roster(self, site: str, people: list[tuple[str, str, str, dict[int, str]]]) -> None:
        if self.roster == "grid":
            code = {"Present": "P", "Absent": "A", "Off": "OFF"}
            rows: list[list[Any]] = [
                [f"Attendance - {site}"],
                ["Month: November 2026"],
                [],
                ["No", "Name", "Position", *DAYS],
            ]
            rows += [
                [
                    i,
                    name,
                    role,
                    *[
                        code.get(marks.get(d, ""), None)
                        if not (role == people[0][1] and marks.get(d) == "Present")
                        else shift[0]
                        for d in DAYS
                    ],
                ]
                for i, (name, role, shift, marks) in enumerate(people, 1)
            ]
            rows += [[], ["Legend: P=Present, D=Day shift, N=Night shift, A=Absent, OFF=Day off"]]
            self.grids.append((site[:31], rows))
            return
        for name, role, shift, marks in people:
            for d, said in marks.items():
                if self.roster == "status":
                    self.list.append([f"{d}/11/2026", site, name, role, shift, said])
                elif said == "Present":
                    self.list.append(
                        [f"{d}/11/2026", site, name, role, shift, 12 if role == people[0][1] else 8]
                    )

    def files(self) -> list[tuple[str, bytes]]:
        roster = self.grids or [
            (
                "Roster",
                [
                    [
                        "Date",
                        self.head[0],
                        "Name",
                        "Position",
                        "Shift",
                        "Status" if self.roster == "status" else "Hours",
                    ],
                    *self.list,
                ],
            )
        ]
        out = [
            ("duty roster.xlsx", book(roster)),
            (
                "bills.xlsx",
                book(
                    [
                        (
                            "Bills",
                            [
                                [
                                    "Invoice No",
                                    "Invoice Date",
                                    "Contractor",
                                    "Description",
                                    *(["Building"] if self.site_column else []),
                                    "Qty",
                                    "Unit",
                                    "Rate (RM)",
                                    "Amount (RM)",
                                ],
                                *self.bill,
                            ],
                        )
                    ]
                ),
            ),
        ]
        if self.contract:
            out.insert(0, ("price list.xlsx", book([("Prices", [self.head, *self.price])])))
        return out


def her_own(contract: bool = True, faults: bool = True, **how: Any) -> Papers:
    """Six mistakes, 3,485.00 before SST: 540 + 1,800 + 230 + 345 at one building, 300 + 270 at the other."""
    one = Building(
        "Cempaka Indah",
        2,
        D(115),
        D(345),
        4,
        D(1800),
        D(300),
        ("rate", "vacant", "double", "absent_guard") if faults else (),
    )
    two = Building(
        "Teratai Emas",
        2,
        D(112),
        D(336),
        5,
        D(1850),
        D(300),
        ("absent_cleaner", "sum") if faults else (),
    )

    class Nine(random.Random):
        def randrange(self, *a: Any) -> int:  # type: ignore[override]
            return 9

    return Papers([one, two], contract=contract, rnd=Nine(4), **how)


def drawn(seed: int, contract: bool = True) -> Papers:
    rnd = random.Random(seed)
    buildings = []
    for name in rnd.sample(NAMES, rnd.randrange(1, 4)):
        price, clean = (
            D(rnd.choice([98, 112, 115, 128, 140])),
            D(rnd.choice([1650, 1800, 1850, 2100])),
        )
        faults = tuple(f for f in FAULTS if rnd.random() < 0.3)
        buildings.append(
            Building(
                name,
                rnd.randrange(1, 4),
                price,
                price * rnd.choice([1, 3]),
                rnd.randrange(3, 7),
                clean,
                D(rnd.choice([70, 100, 300])),
                faults,
            )
        )
    rebate = (
        rnd.random() < 0.2 and not any("absent_guard" in b.faults for b in buildings) and contract
    )
    return Papers(
        buildings, head=list(rnd.choice(HEADS)), words=(rnd.choice(GUARD), rnd.choice(CLEAN)), per=(rnd.choice(PER_SHIFT), rnd.choice(PER_MONTH)), roster=rnd.choice(["status", "hours", "grid"]),
        prefix=rnd.choice(["", "Pangsapuri ", "Residensi "]), contract=contract, site_column=rnd.random() < 0.3, stray=rnd.random() < 0.2, rebate=rebate,
        sst=rnd.choice(["SST 8%", "Add: SST 8%", "Service tax @ 8%", "8% SST on the above", "Cukai perkhidmatan 8%"]), rnd=rnd,
    )  # fmt: skip


# -- the same papers as another firm would write them ------------------------------------------------

#: headings of a bill: number, building, service, quantity, unit, price, amount
BILL_HEADS = [
    ("Invoice No", "Building", "Service", "Quantity", "", "Unit Rate", "Line Total"),
    ("Invoice No", "Site", "Role", "Qty", "", "Rate", "Amount"),
    ("Inv No.", "Property", "Particulars", "Qty", "Unit", "Price (RM)", "Amount (RM)"),
    ("Tax Invoice No", "Premises", "Service Description", "No. of units", "UOM", "Unit Price RM", "Total (RM)"),
    ("No. Invois", "Bangunan", "Butiran", "Kuantiti", "Unit", "Harga (RM)", "Jumlah (RM)"),
    ("No Inbois", "Lokasi", "Jawatan", "Bilangan", "", "Kadar (RM)", "Amaun (RM)"),
    ("Ref No", "Location", "Description of services", "Qty", "Unit", "Price RM", "Value RM"),
]  # fmt: skip
#: headings of a price list: building, service, guards or cleaners, price, charged per, taken off
PRICE_HEADS = [
    ("Building", "Service", "", "Price RM", "Unit", "Less per missed day RM"),
    ("Site", "Particulars", "No. of persons", "Price (RM)", "Unit", "Less per missed day (RM)"),
    ("Property", "Description", "Pax", "Rate RM", "Charged by", "Deduct per no-show RM"),
    ("Bangunan", "Jawatan", "Bilangan", "Harga (RM)", "Unit", "Tolak setiap hari tidak hadir (RM)"),
    ("Lokasi", "Butiran", "", "Kadar RM", "Setiap", "Potongan (RM)"),
    ("Premises", "Type of service", "Strength", "Contract price RM", "Basis", "Penalty per absence RM"),
]  # fmt: skip
#: headings of a list of days: date, building, name, service, then in and out
ROSTER_HEADS = [
    ("Date", "Building", "Name", "Role", "Time in", "Time out"),
    ("Tarikh", "Bangunan", "Nama", "Jawatan", "Masa masuk", "Masa keluar"),
    ("Duty date", "Site", "Guard name", "Position", "Clock in", "Clock out"),
    ("Date", "Location", "Staff name", "Post", "In", "Out"),
]
DATED = ("column", "period", "above", "above, cell beside", "first line", "sheet", "file", "nowhere")
ROSTERS = ("grid", "status", "hours", "times")
CLOCKS = [("07:00", "19:00", "19:00", "07:00", "08:00", "17:00"), ("7.00 am", "7.00 pm", "7.00 pm", "7.00 am", "8.00 am", "5.00 pm"), ("0700", "1900", "1900", "0700", "0800", "1700")]


@dataclass
class Look:
    """How one firm writes its files. The figures and the mistakes stay those of the ``Papers`` it is made from."""

    bill: tuple[str, ...] = BILL_HEADS[0]
    price: tuple[str, ...] = PRICE_HEADS[0]
    roster: tuple[str, ...] = ROSTER_HEADS[0]
    dated: str = "column"
    clocks: tuple[str, ...] = CLOCKS[0]
    kind: str = "grid"
    call_out: bool = False  # one more line for RM 350 that no price list knows, and it stands twice


def other_firm(p: Papers, look: Look) -> tuple[list[tuple[str, bytes]], list[tuple[int, str, str, Decimal]]]:
    """The files and the answer key. A day guard and a night guard are two services here, as many firms write them."""
    clean = p.words[1][0]
    assert p.roster == "status" and p.words[0] == GUARD[0], "made from the plain papers"
    key = list(p.key)
    service = lambda role, shift: f"{shift} Guard" if "uard" in role else clean  # noqa: E731
    keep = [i for i, h in enumerate(look.price) if h]
    prices = []
    for site, _firm, role, shift, heads, rate, per, off in p.price:
        prices.append([[site, service(role, shift), heads, rate, f"per {per}" if per in ("shift", "month") else per, off][i] for i in keep])

    lines: list[list[Any]] = []
    for number, day, _firm, words, qty, unit, rate, amount in p.bill:
        at = next((b.name for b in p.buildings if b.name in words), "")
        tax = not at
        what = words
        if at:
            shift = "Night" if "night" in words else "Day"
            what = service("Guard" if "uard" in words else clean, shift)
            if "extra for open day" in words:
                what += ", extra for open day " + words.split("open day ")[1]
        lines.append([number, day, at, what, None if tax else qty, unit if not tax else None, rate, amount])
    if look.call_out:
        first = p.buildings[0].name
        at = next(i for i, x in enumerate(lines) if not x[2])
        lines[at:at] = [[lines[0][0], "30/11/2026", first, "Deep cleaning of the lift lobby, 14 Nov 2026", 1, "job", 350.0, 350.0] for _ in range(2)]
        lines[at + 2][7] = round(lines[at + 2][7] + 56, 2)
        key.append((7, first, "clean", D("350.00")))

    if look.kind == "hours" and not look.price[2]:  # nobody says how many guards there should be, so a missed shift is a shift too many
        price = {b.name: b.guard_price for b in p.buildings}
        key = [(2, b, role, price[b]) if (check, role) == (13, "guard") else (check, b, role, money) for check, b, role, money in key]

    head, rows = [h for h in look.bill if h], []
    for x in lines:
        rows.append([v for h, v in zip(look.bill, [x[0], *x[2:]], strict=True) if h])
    name, sheet = "bills.xlsx", "Bills"
    sheets: list[tuple[str, list[list[Any]]]]
    if look.dated == "column":
        head.insert(1, "Invoice Date")
        rows = [[r[0], "30/11/2026", *r[1:]] for r in rows]
    elif look.dated == "period":
        head.insert(1, "Period")
        rows = [[r[0], "Nov 2026", *r[1:]] for r in rows]
    elif look.dated == "first line":  # the number and the date on the first line of each bill only
        head.insert(1, "Date")
        seen: set[str] = set()
        out = []
        for r in rows:
            out.append([None, None, *r[1:]] if r[0] in seen else [r[0], "30/11/2026", *r[1:]])
            seen.add(r[0])
        rows = out
    sheets = [(sheet, [head, *rows])]
    if look.dated in ("above", "above, cell beside"):
        # one sheet for each bill, with its number and its date written once above the table
        sheets = []
        for number in dict.fromkeys(r[0] for r in rows):
            top: list[list[Any]] = [["TAX INVOICE"], [f"Invoice No: {number}"], ["Invoice Date: 30/11/2026"], []] if look.dated == "above" else [["TAX INVOICE"], ["Invoice No", number], ["Invoice Date", date(2026, 11, 30)], ["Due date", date(2026, 12, 30)], []]
            sheets.append((number, [*top, head[1:], *[r[1:] for r in rows if r[0] == number], [], ["Thank you for your business"]]))
    elif look.dated == "sheet":
        sheets = [("Nov 2026", sheets[0][1])]
    elif look.dated == "file":
        name = "bills Nov 2026.xlsx"

    files = [("price list.xlsx", book([("Prices", [[look.price[i] for i in keep], *prices])])), (name, book(sheets))]
    if look.kind == "grid":
        grids = []
        for site in dict.fromkeys(r[1] for r in p.list):
            people: dict[tuple[str, str], dict[int, str]] = {}
            for day, where, who, role, shift, said in p.list:
                if where == site:
                    people.setdefault((who, service(role, shift)), {})[int(day.split("/")[0])] = {"Present": "P", "Absent": "A", "Off": "OFF"}[said]
            grids.append((site[:31], [[f"Attendance - {site}"], ["Month: November 2026"], [], ["No", "Name", "Role", *DAYS], *[[i, who, role, *[marks.get(d) for d in DAYS]] for i, ((who, role), marks) in enumerate(people.items(), 1)]]))
        files.insert(0, ("attendance.xlsx", book(grids)))
    else:
        out = []
        for day, where, who, role, shift, said in p.list:
            mine = service(role, shift)
            at = 0 if mine.startswith("Day") else 2 if mine.startswith("Night") else 4
            if look.kind == "status":
                out.append([day, where, who, mine, said])
            elif look.kind == "hours":
                if said == "Present":
                    out.append([day, where, who, mine, 8 if at == 4 else 12])
            else:
                out.append([day, where, who, mine, *(look.clocks[at : at + 2] if said == "Present" else [said, None])])
        last = {"status": ["Status"], "hours": ["Hours"], "times": list(look.roster[4:])}[look.kind]
        files.insert(0, ("attendance.xlsx", book([("Attendance", [[*look.roster[:4], *last], *out])])))
    return files, key


def two_buildings() -> Papers:
    """RM 5,410 billed wrongly: 1,850 + 690 + 420 at one building, 1,600 + 500 + 350 at the other, whose guard costs less than RM 100."""
    one = Building("Cempaka Indah", 2, D(118), D(690), 4, D(1850), D(300), ("vacant", "absent_guard", "rate"))
    two = Building("Teratai Emas", 2, D(95), D(285), 3, D(1600), D(200), ("vacant",))

    class Seven(random.Random):
        def randrange(self, *a: Any) -> int:  # type: ignore[override]
            return 7

    return Papers([one, two], rnd=Seven(4), prefix="")


def looks(seed: int) -> tuple[Papers, Look]:
    """One manager with papers of another firm: headings, dates and roster drawn, and mistakes drawn too."""
    rnd = random.Random(70_000 + seed)
    buildings = []
    for name in rnd.sample(NAMES, rnd.randrange(1, 4)):
        price = D(rnd.choice([84, 95, 98, 112, 118, 140]))
        faults = tuple(f for f in FAULTS if rnd.random() < 0.35)
        buildings.append(Building(name, rnd.randrange(1, 4), price, price * rnd.choice([1, 3]), rnd.randrange(3, 7), D(rnd.choice([1600, 1800, 1850, 2100])), D(rnd.choice([70, 100, 300])), faults))
    look = Look(rnd.choice(BILL_HEADS), rnd.choice(PRICE_HEADS), rnd.choice(ROSTER_HEADS), rnd.choice(DATED), rnd.choice(CLOCKS), rnd.choice(ROSTERS), rnd.random() < 0.3)
    return Papers(buildings, prefix="", rnd=rnd), look


def tally(key: list[tuple[int, str, str, Decimal]], got: dict[str, Any]) -> tuple[Counter[str], list[str]]:
    """planted, found, named (the page says that this line was not checked, or asks about it), silent (missed without a word) and
    wrong (money the page asks for and nobody planted), and the words for the last two."""
    family = lambda text: "guard" if re.search(r"(?i)guard|pengawal", text) else "clean" if re.search(r"(?i)clean|pembersih", text) else ""  # noqa: E731
    short = lambda name: re.sub(r"^(Pangsapuri|Residensi) ", "", name)  # noqa: E731
    want = Counter((site, role, money) for _, site, role, money in key)
    have = Counter((short(f["site"]), family(f["role"]), D(f["money"])) for f in got["findings"] if D(f["money"]))
    n: Counter[str] = Counter(planted=sum(want.values()))
    words: list[str] = []
    spare = have - want
    for (site, role, money), k in (want - have).items():
        # the same money on a line of which the page could not say the building: found, and shown without a place
        loose = min(k, spare["", "", money] + spare[site, "", money])
        for one in (("", "", money), (site, "", money)):
            take = min(loose, spare[one])
            spare[one] -= take
        n["found"] += loose
        if k == loose:
            continue
        mine = lambda text, what=role, where=site: where in text and family(text.replace(where, "")) in ("", what)  # noqa: E731
        said = [u["what"] for u in got["unchecked"] if mine(u["what"])] + [u["text"] for u in got["unplaced"] if site in u["text"] + u["site"] and family(u["text"]) in ("", role)]
        said += [x for s in got["stops"] for x in s["sites"] if mine(x)] + [f["text"] for f in got["findings"] if not D(f["money"]) and short(f["site"]) == site and family(f["role"]) in ("", role)]
        n["named" if said else "silent"] += k - loose
        if not said:
            words.append(f"silent: {site}, {role}, {money}. {got['headline']}")
    n["found"] += sum((want & have).values())
    n["wrong"] = sum(spare.values())
    words += [f"wrong: {x}" for x in spare.elements()]
    return n, words
