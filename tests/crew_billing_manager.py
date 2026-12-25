"""The papers of a property manager who pays guard and cleaning firms, in her own layout, with the answer key worked out here.

Nothing is taken from the code under test. A building has guards charged by the shift and cleaners charged by the month, so one
building has two ways of charging. The bill names the building only inside the description and has no column for the position.
``Papers(seed)`` draws the headings, the roster layout, the words and the mistakes; ``her_own()`` is the one a tester played by hand.
"""

from __future__ import annotations

import random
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
