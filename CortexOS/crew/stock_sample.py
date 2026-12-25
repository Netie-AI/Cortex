"""A made-up warehouse to try: a food distributor with 60 items, 400 spots and twelve weeks of moves.

Every name is invented. It is written with the same moves as a real one, so everything the pages say about it is worked out,
not written down here. It lies in a file of its own and goes with one press (``stock.end_try``).
"""

from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta
from typing import Any

from CortexOS.crew import stock

WEEKS = 12
PEOPLE = ("Farid", "Mei", "Jonas", "Aina")
CUSTOMERS = ("Northgate Foods (made up)", "Selat Kitchen (made up)", "Hillside Grocer (made up)")
P, K, S, T = "Pantai Trading (made up)", "Kinta Mills (made up)", "Straits Dairy (made up)", "Timur Harvest (made up)"
#: name, code, unit, home aisle, how many fill a spot, used in a week, days it keeps, supplier. A week of 0 is an item nobody picks.
ITEMS: list[tuple[str, str, str, str, int, int, int, str]] = [
    ("Sunflower oil 5 L", "OIL-SUN-5", "tin", "A", 60, 74, 420, P), ("Sunflower oil 1 L", "OIL-SUN-1", "box", "A", 48, 40, 420, P), ("Palm oil 17 kg", "OIL-PLM-17", "tin", "A", 36, 44, 500, P), ("Olive oil 1 L", "OIL-OLV-1", "box", "A", 40, 15, 540, P),
    ("Coconut oil 500 ml", "OIL-COC-05", "box", "A", 54, 18, 480, P), ("Sesame oil 250 ml", "OIL-SES-25", "box", "A", 60, 12, 480, P), ("Vegetable ghee 2 kg", "GHEE-2", "tin", "A", 48, 20, 360, P), ("White vinegar 5 L", "VIN-WHT-5", "tin", "A", 40, 16, 720, P),
    ("Soy sauce 5 L", "SOY-5", "tin", "A", 40, 34, 540, P), ("Soy sauce 640 ml", "SOY-064", "box", "A", 60, 38, 540, P), ("Oyster sauce 510 g", "OYS-051", "box", "A", 60, 26, 400, P), ("Chilli sauce 1 kg", "CHI-1", "box", "A", 48, 36, 300, P),
    ("Jasmine rice 10 kg", "RICE-JAS-10", "bag", "B", 50, 96, 360, K), ("Jasmine rice 25 kg", "RICE-JAS-25", "bag", "B", 40, 58, 360, K), ("Basmati rice 5 kg", "RICE-BAS-5", "bag", "B", 80, 60, 360, K), ("Brown rice 5 kg", "RICE-BRN-5", "bag", "B", 80, 22, 240, K),
    ("Wheat flour 25 kg", "FLR-WHT-25", "bag", "B", 40, 52, 180, K), ("Wheat flour 1 kg", "FLR-WHT-1", "box", "B", 60, 40, 180, K), ("Corn starch 400 g", "STA-CRN-04", "box", "B", 72, 18, 540, K), ("Tapioca flour 500 g", "FLR-TAP-05", "box", "B", 72, 16, 420, K),
    ("Rice noodles 400 g", "NDL-RIC-04", "box", "B", 60, 44, 360, K), ("Egg noodles 500 g", "NDL-EGG-05", "box", "B", 60, 36, 240, K), ("Spaghetti 500 g", "PAS-SPA-05", "box", "B", 64, 34, 720, K), ("Rolled oats 1 kg", "OAT-1", "box", "B", 60, 14, 270, K),
    ("Coconut milk 400 ml", "COC-MLK-04", "box", "C", 72, 82, 540, T), ("Chopped tomatoes 2.5 kg", "TOM-CHP-25", "box", "C", 48, 32, 720, T), ("Tomato paste 800 g", "TOM-PST-08", "box", "C", 60, 24, 600, T), ("Sweet corn 425 g", "CORN-0425", "box", "C", 72, 30, 720, T),
    ("Baked beans 420 g", "BEAN-BKD-04", "box", "C", 72, 34, 720, T), ("Chickpeas 400 g", "CHICK-04", "box", "C", 72, 20, 720, T), ("Tuna in oil 185 g", "TUNA-0185", "box", "C", 80, 42, 900, T), ("Sardines 425 g", "SARD-0425", "box", "C", 72, 38, 900, T),
    ("Pineapple rings 565 g", "PINE-0565", "box", "C", 60, 18, 720, T), ("Lychees in syrup 565 g", "LYCH-0565", "box", "C", 60, 14, 720, T), ("Mushrooms 425 g", "MUSH-0425", "box", "C", 72, 0, 720, T), ("Red kidney beans 400 g", "BEAN-RED-04", "box", "C", 72, 16, 720, T),
    ("White sugar 1 kg", "SUG-WHT-1", "box", "D", 60, 62, 900, K), ("Brown sugar 500 g", "SUG-BRN-05", "box", "D", 72, 22, 540, K), ("Fine salt 500 g", "SALT-05", "box", "D", 80, 26, 1000, K), ("Black pepper 500 g", "PEP-BLK-05", "box", "D", 90, 14, 540, K),
    ("Curry powder 1 kg", "CUR-1", "box", "D", 70, 24, 300, K), ("Turmeric 500 g", "TUR-05", "box", "D", 90, 10, 420, K), ("Cinnamon sticks 250 g", "CIN-025", "box", "D", 90, 0, 540, K), ("Black tea 100 bags", "TEA-BLK-100", "box", "D", 80, 30, 600, T),
    ("Green tea 50 bags", "TEA-GRN-50", "box", "D", 80, 18, 540, T), ("Ground coffee 1 kg", "COF-GRD-1", "box", "D", 60, 40, 200, T), ("Instant coffee 200 g", "COF-INS-02", "box", "D", 72, 26, 600, T), ("Condensed milk 505 g", "MLK-CND-05", "box", "D", 72, 66, 300, S),
    ("Fresh milk 1 L", "MLK-FRS-1", "crate", "K", 30, 58, 18, S), ("Yoghurt 1 kg", "YOG-1", "crate", "K", 36, 34, 32, S), ("Butter 250 g", "BUT-025", "box", "K", 60, 36, 120, S), ("Cheddar 2 kg", "CHE-2", "box", "K", 48, 22, 110, S),
    ("Mozzarella 2.5 kg", "MOZ-25", "box", "K", 44, 30, 60, S), ("Cream cheese 2 kg", "CRM-CHE-2", "box", "K", 48, 16, 75, S), ("Whipping cream 1 L", "CRM-WHP-1", "crate", "K", 36, 28, 45, S), ("Eggs, 30 in a tray", "EGG-30", "tray", "K", 60, 88, 35, S),
    ("Firm tofu 400 g", "TOF-04", "crate", "K", 40, 32, 30, S), ("Chicken stock 1 L", "STK-CHK-1", "box", "K", 60, 20, 150, S), ("Kimchi 1 kg", "KIM-1", "box", "K", 48, 12, 90, S), ("Orange juice 1 L", "JUI-ORG-1", "crate", "K", 40, 26, 50, S),
]  # fmt: skip
#: code -> days it still lasts from today. Their supplier is late, so they run low.
LATE = {"OIL-SUN-5": 4, "COC-MLK-04": 6, "RICE-JAS-10": 5, "EGG-30": 3, "MLK-CND-05": 6, "SOY-064": 9, "CHI-1": 11, "FLR-WHT-25": 12, "TUNA-0185": 13}
GONE = {"PINE-0565": 6, "TEA-GRN-50": 3}  # code -> for how many days there has been nothing
NEW = {"OAT-1": 9, "KIM-1": 13}  # came for the first time so many days ago
OLD = {"CUR-1": 12, "CRM-CHE-2": 19, "FLR-WHT-1": 26, "TUR-05": 23, "RICE-BRN-5": 58, "YOG-1": -2}  # a lot that came cheap ends so many days from today


def fill(store: stock.Stock) -> None:
    """Twelve weeks of a warehouse, up to yesterday evening, in one change."""
    dice, today = random.Random(20261223), store.today()
    zone = stock._zone()
    with store.change() as db:
        store._say("name", "Tembusu Food Supply (made up)")
        store._say("many buildings", "1")
        free: dict[str, list[tuple[int, int, int, str]]] = {}
        for building, aisles in (("Main", "ABCD"), ("Cold room", "K")):
            for aisle in aisles:
                for bay in range(1, 11):
                    for level in range(1, 5):
                        for spot in (1, 2):
                            pid = store.add_place({"building": building, "aisle": aisle, "bay": bay, "level": level, "spot": spot, "code": store.place_code(aisle, bay, level, spot)})
                            free.setdefault(aisle, []).append((bay, level, spot, pid))
        dock = store.add_place({"code": "Dock", "building": "Main"})
        ids: dict[str, str] = {}
        for name, code, unit, _aisle, fills, week, _keeps, supplier in ITEMS:
            ids[code] = store._insert_item({"name": name, "code": code, "unit": unit, "fills": fills, "low": round(week * 1.4) or None, "pack": 10 if fills >= 40 else 6, "lead": 3 if supplier == S else 7 if supplier != P else 10, "supplier": supplier, "scan": f"95500{len(ids):07d}"})
        where: dict[str, list[list[Any]]] = {c: [] for c in ids}  # code -> [best, place, spot, lot, qty]
        jobs = 0

        def write(at: datetime, who: str, **m: Any) -> int:
            nonlocal jobs
            jobs += 1
            return store._put(who=who, job=f"made-up-{jobs}", at=at, **m)

        def bring(code: str, qty: int, best: date, day: date, home: tuple[str, int], fills: int) -> None:
            """It comes to the dock and is put away a little later, a full spot at a time."""
            who, item = dice.choice(PEOPLE), ids[code]
            lot = store.lot_of(item, f"L{day:%y%m%d}{len(where[code]) % 9 + 1}", best.isoformat())
            came = datetime.combine(day, time(8, dice.randrange(60)), zone)
            write(came, who, kind=stock.RECEIVED, item=item, lot=lot, qty=qty * 1000, src=None, dst=dock)
            k = 0
            while qty:
                n, k = min(qty, fills), k + 1
                aisle, bay = home
                spot = min(free[aisle], key=lambda s: (abs(s[0] - bay) * 2 + s[1], s))
                free[aisle].remove(spot)
                write(came + timedelta(minutes=20 + 7 * k), who, kind=stock.PUT_AWAY, item=item, lot=lot, qty=n * 1000, src=dock, dst=spot[3])
                where[code].append([best, spot[3], (aisle, spot), lot, n])
                qty -= n

        homes: dict[str, tuple[str, int]] = {}
        count: dict[str, int] = {}
        for row in ITEMS:
            count[row[3]] = count.get(row[3], 0) + 1
            homes[row[1]] = (row[3], (count[row[3]] - 1) % 10 + 1)
        for back in range(WEEKS * 7, 0, -1):
            day = today - timedelta(days=back)
            if day.weekday() == 6:
                continue
            for _name, code, _unit, _aisle, fills, week, keeps, _supplier in ITEMS:
                if code in NEW and back > NEW[code]:
                    continue
                there = sum(r[4] for r in where[code])
                use = week / 6
                if code in GONE and back <= 21:
                    want = max(0, round(week * (21 - GONE[code]) / 7) - there) if back in {21, 20} else 0
                elif code in LATE and back <= 28:  # small deliveries, then a last one that ends when it should
                    want = max(0, round(week * (9 + LATE[code]) / 7) - there) if back in {9, 8} else round(week * 1.2) - there if back > 9 and there < week * 0.8 else 0
                    want = want if want > week / 6 else 0
                else:
                    level = (1.1, 1.8) if keeps <= 35 else (3.0, 4.9)
                    want = round(week * level[1]) - there if there < week * level[0] else 0
                    if not week and not there and back > 60:
                        want = fills * 2
                    if code in NEW and back == NEW[code]:
                        want = fills * 2
                if want:
                    bring(code, want, day + timedelta(days=round(keeps * dice.uniform(0.72, 1))), day, homes[code], fills)
                if code in OLD and back in {6, 7} and not any(r[0] == today + timedelta(days=OLD[code]) for r in where[code]):
                    bring(code, round(week * (max(0, OLD[code]) / 7 * 1.25 + 1.6)), today + timedelta(days=OLD[code]), day, homes[code], fills)
                if week and dice.random() < 0.62:  # three or four picks a week
                    qty = max(1, round(use / 0.62 * dice.uniform(0.55, 1.45)))
                    at = datetime.combine(day, time(9 + dice.randrange(8), dice.randrange(60)), zone)
                    who = dice.choice(PEOPLE)
                    for r in sorted(where[code], key=lambda r: (r[0], r[4])):
                        if not qty or r[0] < day:
                            continue
                        n = min(qty, r[4])
                        write(at, who, kind=stock.PICKED, item=ids[code], lot=r[3], qty=n * 1000, src=r[1], dst=None)
                        r[4] -= n
                        qty -= n
                for r in where[code]:
                    if r[4] and (r[0] < day and code not in OLD or back <= GONE.get(code, 0)):
                        ended = back <= GONE.get(code, 0)
                        write(datetime.combine(day, time(18, dice.randrange(30)), zone), "Mei", kind=stock.PICKED if ended else stock.WRITTEN_OFF, item=ids[code], lot=r[3], qty=r[4] * 1000, src=r[1], dst=None, why="" if ended else "Past its best-before date")
                        r[4] = 0
                for r in [r for r in where[code] if not r[4]]:
                    where[code].remove(r)
                    free[r[2][0]].append(r[2][1])
            if back in {50, 17}:  # a count with small differences, and one mistake put right
                for code in dice.sample(sorted(c for c in where if where[c] and c not in LATE), 7):
                    r = where[code][0]
                    diff = dice.choice((-2, -1, 0, 0, 0, 1))
                    said = max(1, r[4] + diff)
                    at = datetime.combine(day, time(17, dice.randrange(60)), zone)
                    write(at, "Mei", kind=stock.COUNTED, item=ids[code], lot=r[3], qty=abs(said - r[4]) * 1000, src=r[1] if said < r[4] else None, dst=r[1] if said >= r[4] else None, said=said * 1000, was=r[4] * 1000)
                    r[4] = said
        r = where["SARD-0425"][-1]
        at = datetime.combine(today - timedelta(days=1), time(16, 41), zone)
        wrong = write(at, "Jonas", kind=stock.PICKED, item=ids["SARD-0425"], lot=r[3], qty=min(12, r[4]) * 1000, src=r[1], dst=None)
        write(at + timedelta(minutes=9), "Jonas", kind=stock.PUT_RIGHT, item=ids["SARD-0425"], lot=r[3], qty=min(12, r[4]) * 1000, src=None, dst=r[1], fixes=wrong, why="That was the tuna, not the sardines")
        r = where["TOM-PST-08"][0]
        write(at + timedelta(minutes=20), "Aina", kind=stock.WRITTEN_OFF, item=ids["TOM-PST-08"], lot=r[3], qty=min(3, r[4]) * 1000, src=r[1], dst=None, why="Three boxes were crushed")
        lot = store.lot_of(ids["SUG-WHT-1"], f"L{today:%y%m%d}1", (today + timedelta(days=700)).isoformat())
        write(at + timedelta(minutes=30), "Farid", kind=stock.RECEIVED, item=ids["SUG-WHT-1"], lot=lot, qty=120_000, src=None, dst=dock)
        lot = store.lot_of(ids["SARD-0425"], f"L{today:%y%m%d}2", (today + timedelta(days=640)).isoformat())
        write(at + timedelta(minutes=34), "Farid", kind=stock.RECEIVED, item=ids["SARD-0425"], lot=lot, qty=72_000, src=None, dst=dock)

        def order(n: int, way: str, party: str, days: int, note: str, lines: dict[str, int]) -> None:
            db.execute("INSERT INTO orders (id, n, way, party, due, note, at, who) VALUES (?, ?, ?, ?, ?, ?, ?, 'Aina')", (f"o{n:010x}", n, way, party, (today + timedelta(days=days)).isoformat(), note, datetime.combine(today - timedelta(days=2), time(11, n), zone).isoformat()))
            store._lines(f"o{n:010x}", [{"item": ids[c], "qty": q} for c, q in lines.items()])

        order(1, "out", CUSTOMERS[0], 1, "Back door, before ten", {"OIL-SUN-5": 40, "RICE-JAS-10": 60, "SOY-5": 20, "EGG-30": 48})
        order(2, "out", CUSTOMERS[1], 3, "", {"COC-MLK-04": 90, "CHI-1": 24, "TOF-04": 18, "PINE-0565": 12})
        order(3, "out", CUSTOMERS[2], 6, "Call before you leave", {"OIL-SUN-5": 30, "TEA-BLK-100": 20, "COF-GRD-1": 25, "SUG-WHT-1": 40})
        order(4, "in", T, 9, "They said the ship is late", {"PINE-0565": 60, "TUNA-0185": 160})
        order(5, "in", S, 2, "", {"EGG-30": 180})


# -- the made-up factory ----------------------------------------------------------------------
#
# The warehouse of the factory demo: it goes with the made-up plant (machines_sample) and its two waiting orders.

FACTORY = "Pelita Metal Parts (made up)"
STEEL, COAT, SPARES = "Bayu Steel Supply (made up)", "Cahaya Coatings (made up)", "Utara Industrial (made up)"
#: name, code, unit, aisle, used in a week, on the shelf today, lead days, supplier
PARTS: list[tuple[str, str, str, str, int, int, int, str]] = [
    ("Steel coil 1.2 mm", "STL-12", "coil", "A", 14, 6, 10, STEEL), ("Steel sheet 2 mm", "SHT-20", "sheet", "A", 220, 640, 7, STEEL),
    ("Powder paint black 25 kg", "PNT-BLK", "box", "B", 12, 40, 14, COAT), ("Powder paint white 25 kg", "PNT-WHT", "box", "B", 8, 26, 14, COAT),
    ("Press oil 20 L", "OIL-PRS", "drum", "B", 3, 9, 7, SPARES), ("Carton 400 mm", "CTN-40", "piece", "B", 900, 2400, 5, SPARES), ("Screw M6 x 16", "SCR-M6", "box", "B", 30, 110, 5, SPARES),
    ("Wall bracket 250 mm", "BRK-250", "piece", "C", 700, 380, 1, ""), ("Wall bracket 150 mm", "BRK-150", "piece", "C", 600, 900, 1, ""),
    ("Hinge plate", "HNG-01", "piece", "C", 500, 850, 1, ""), ("Junction box cover", "JBC-01", "piece", "C", 300, 520, 1, ""),
]  # fmt: skip
#: number, way, party, days from today, note, lines. 118 and 121 are what the made-up plant waits for (machines_sample.WAITS).
FACTORY_ORDERS: list[tuple[int, str, str, int, str, dict[str, int]]] = [
    (118, "out", "Harbour Fittings (made up)", 1, "Lorry comes at two", {"BRK-250": 600, "HNG-01": 400}),
    (121, "out", "Northgate Stores (made up)", 3, "", {"BRK-150": 500, "JBC-01": 200}),
    (122, "out", "Selat Hardware (made up)", 8, "", {"BRK-150": 300, "HNG-01": 300}),
    (123, "in", STEEL, 6, "Coil for the presses", {"STL-12": 20}),
]


def fill_factory(store: stock.Stock) -> None:
    """Eight weeks of a small metal factory's stores, up to yesterday, in one change."""
    today, zone = store.today(), stock._zone()
    with store.change() as db:
        store._say("name", FACTORY)
        store._say("many buildings", "0")
        dock = store.add_place({"code": "Dock", "building": "Main"})
        free: dict[str, list[int]] = {}
        for aisle in "ABC":
            for bay in range(1, 9):
                for level in range(1, 4):
                    free.setdefault(aisle, []).append(store.add_place({"building": "Main", "aisle": aisle, "bay": bay, "level": level, "spot": 1, "code": store.place_code(aisle, bay, level, 1)}))
        jobs = 0

        def write(day: date, hour: int, who: str, **m: Any) -> None:
            nonlocal jobs
            jobs += 1
            store._put(who=who, job=f"made-up-{jobs}", at=datetime.combine(day, time(hour, jobs % 60), zone), **m)

        ids: dict[str, str] = {}
        for n, (name, code, unit, aisle, week, left, lead, supplier) in enumerate(PARTS):
            item = ids[code] = store._insert_item({"name": name, "code": code, "unit": unit, "fills": max(week, left) * 2, "low": week, "pack": 1, "lead": lead, "supplier": supplier, "scan": f"95501{n:07d}"})
            home, spare = free[aisle].pop(0), free[aisle].pop(0)
            first = today - timedelta(days=57)
            lot = store.lot_of(item, f"F{first:%y%m%d}", "")
            write(first, 8, "Farid", kind=stock.RECEIVED, item=item, lot=lot, qty=left * 1000, src=None, dst=dock)
            write(first, 9, "Farid", kind=stock.PUT_AWAY, item=item, lot=lot, qty=left * 1000, src=dock, dst=home)
            for back in range(8, 0, -1):  # every week as much comes as goes, so today's shelf is what the table says
                came = today - timedelta(days=back * 7)
                new = store.lot_of(item, f"F{came:%y%m%d}", "")
                write(came, 8, "Farid", kind=stock.RECEIVED, item=item, lot=new, qty=week * 1000, src=None, dst=dock)
                write(came, 10, "Aina", kind=stock.PUT_AWAY, item=item, lot=new, qty=week * 1000, src=dock, dst=spare)
                for later, qty in ((1, week // 2), (3, week - week // 2)):
                    write(came + timedelta(days=later), 11, "Mei", kind=stock.PICKED, item=item, lot=new, qty=qty * 1000, src=spare, dst=None)
        for n, way, party, days, note, lines in FACTORY_ORDERS:
            db.execute("INSERT INTO orders (id, n, way, party, due, note, at, who) VALUES (?, ?, ?, ?, ?, ?, ?, 'Aina')", (f"o{n:010x}", n, way, party, (today + timedelta(days=days)).isoformat(), note, datetime.combine(today - timedelta(days=2), time(11), zone).isoformat()))
            store._lines(f"o{n:010x}", [{"item": ids[c], "qty": q} for c, q in lines.items()])
