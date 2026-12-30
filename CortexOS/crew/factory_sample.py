"""The made-up factory's warehouse: a small rubber parts maker whose orders wait on the made-up plant's machines.

Every name is invented. The machines are those of ``machines_sample`` and the orders here carry the numbers and customers
its machines wait for, so a stopped press, a short order and a guard bill belong to one company.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

from CortexOS.crew import stock

NAME = "Tanjung Rubber Parts (made up)"
HARBOUR, NORTHGATE = "Harbour Fittings (made up)", "Northgate Stores (made up)"
MILLS, STEEL = "Seri Polymer (made up)", "Teguh Steel (made up)"
MOUNT = "MNT-E22"
#: name, code, unit, aisle, how many fill a spot, used in a week, supplier, on the shelf today
ITEMS: list[tuple[str, str, str, str, int, int, str, int]] = [
    ("Steel insert for mount", "INS-E22", "pcs", "A", 2000, 1800, STEEL, 5200), ("Steel washer 40 mm", "WSH-40", "pcs", "A", 5000, 2500, STEEL, 9000),
    ("Bonding agent 18 L", "BND-18", "tin", "A", 24, 6, MILLS, 20), ("Carton, medium", "CTN-M", "pcs", "A", 500, 320, "", 1400),
    ("Engine mount E22", MOUNT, "pcs", "B", 400, 1100, "", 400), ("Suspension bush 18 mm", "BSH-18", "pcs", "B", 600, 700, "", 1500),
    ("Gasket 90 mm", "GSK-90", "pcs", "B", 2000, 1900, "", 3600), ("Door seal 40", "SEAL-40", "pcs", "B", 500, 300, "", 900),
    ("Rubber compound NR 60", "RUB-NR60", "kg", "K", 200, 450, MILLS, 160), ("Rubber compound EPDM 70", "RUB-EP70", "kg", "K", 200, 150, MILLS, 520),
]  # fmt: skip
#: n, way, party, days from today, note, {code: how many}
ORDERS: list[tuple[int, str, str, int, str, dict[str, int]]] = [
    (118, "out", HARBOUR, 1, "Their line needs the mounts", {MOUNT: 1200, "BSH-18": 300}),
    (121, "out", NORTHGATE, 3, "", {"GSK-90": 2000, "SEAL-40": 200}),
    (57, "in", MILLS, 4, "", {"RUB-NR60": 600}),
]
WEEKS = 6


def fill(store: stock.Stock) -> None:
    """Six weeks of moves that end with exactly what ``ITEMS`` says is on the shelf."""
    today, zone = store.today(), stock._zone()
    with store.change() as db:
        store._say("name", NAME)
        store._say("many buildings", "1")
        free: dict[str, list[str]] = {}
        for building, aisle in (("Main", "A"), ("Main", "B"), ("Cold room", "K")):
            for bay in range(1, 7):
                for level in range(1, 4):
                    free.setdefault(aisle, []).append(store.add_place({"building": building, "aisle": aisle, "bay": bay, "level": level, "spot": 1, "code": store.place_code(aisle, bay, level, 1)}))
        dock = store.add_place({"code": "Dock", "building": "Main"})
        ids: dict[str, str] = {}
        jobs = 0

        def write(days_ago: int, hour: int, who: str, **move: object) -> None:
            nonlocal jobs
            jobs += 1
            store._put(who=who, job=f"made-up-{jobs}", at=datetime.combine(today - timedelta(days=days_ago), time(hour, jobs % 60), zone), **move)  # type: ignore[arg-type]

        for n, (name, code, unit, aisle, fills, week, supplier, left) in enumerate(ITEMS):
            item = ids[code] = store._insert_item({"name": name, "code": code, "unit": unit, "fills": fills, "low": week, "pack": 1, "lead": 7 if supplier else 0, "supplier": supplier, "scan": f"95501{n:07d}"})
            lot = store.lot_of(item, f"L{n + 1:02d}", "")
            spot = free[aisle].pop(0)
            start = left + week * WEEKS  # came in before the six weeks, so every week's use comes off it
            write(WEEKS * 7 + 2, 8, "Farid", kind=stock.RECEIVED, item=item, lot=lot, qty=start * 1000, src=None, dst=dock)
            write(WEEKS * 7 + 2, 9, "Farid", kind=stock.PUT_AWAY, item=item, lot=lot, qty=start * 1000, src=dock, dst=spot)
            for back in range(WEEKS, 0, -1):
                write(back * 7 - 3, 10, "Mei", kind=stock.PICKED, item=item, lot=lot, qty=week * 1000, src=spot, dst=None)

        for n, way, party, days, note, lines in ORDERS:
            key = f"o{n:010x}"
            db.execute("INSERT INTO orders (id, n, way, party, due, note, at, who) VALUES (?, ?, ?, ?, ?, ?, ?, 'Aina')", (key, n, way, party, (today + timedelta(days=days)).isoformat(), note, datetime.combine(today - timedelta(days=2), time(11, 0), zone).isoformat()))
            store._lines(key, [{"item": ids[c], "qty": q} for c, q in lines.items()])

    # Not inside the change above: a suggestion is tried on the shelves as they stand. One tub is too little for a day, so there is a number to put right.
    compound = store.one("SELECT h.place, h.lot FROM held h JOIN lots l ON l.id = h.lot WHERE l.item = ? AND h.qty > 0", (ids["RUB-NR60"],))
    assert compound is not None
    store.suggest("moves", [{"kind": "moved", "lot": compound["lot"], "from": compound["place"], "to": dock, "qty": 40}],
                  "The presses need rubber compound NR 60 tomorrow. One tub holds 40 kg. A day uses about 64 kg, so look at the number", "helper:Stock Keeper")  # fmt: skip
