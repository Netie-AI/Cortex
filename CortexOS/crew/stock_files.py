"""Stock from a file or from one of the company's own tables, and back out as CSV.

In: ``look`` reads it, says what it took each column for and what would change, and changes nothing. ``bring`` does it after a
person has seen that. A list of what is there is a count: for every row the difference to what the list says becomes one
move, so the same file twice changes nothing the second time. What is not in the file stays as it is.
"""

from __future__ import annotations

import csv
import io
import json
import re
import threading
import uuid
import zlib
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from typing import Any

from CortexOS.crew import gather_read, stock, tables_files, tables_formula, tables_store
from CortexOS.crew.stock import Stock, StockError, milli, plain, shown

MAX_FILE = tables_files.MAX_FILE
MAX_ROWS = 20_000
KEEP_LOOKS = 12
NO_PLACE = "No place yet"
#: role -> (what the page calls it, the headings it is known by)
ROLES: dict[str, tuple[str, str]] = {
    "name": ("Item", r"(?:item|product|goods|stock|material)?(?: ?(?:name|description))?|description|barang|nama(?: barang)?|produk|\u54c1\u540d|\u540d\u79f0|\u5546\u54c1"),
    "code": ("Item code", r"(?:item|product|stock|material)? ?(?:code|no|number|id)|sku|kod(?: barang)?|part (?:no|number)|\u7f16\u53f7|\u8d27\u53f7"),
    "qty": ("How many", r"qty|quantity|on hand|in stock|count|counted|balance|stock (?:on hand|balance|qty|quantity)|units|how many|kuantiti|baki|jumlah|\u6570\u91cf|\u5e93\u5b58"),
    "unit": ("Unit", r"units?(?: of measure)?|uom|unit ukuran|\u5355\u4f4d"),
    "place": ("Place", r"(?:storage )?(?:location|place|bin|slot|position|address)(?: ?(?:code|no|id))?|lokasi|tempat|\u5e93\u4f4d|\u8d27\u4f4d"),
    "building": ("Building", r"building|warehouse|site|zone|bangunan|gudang|\u4ed3\u5e93"),
    "aisle": ("Aisle", r"aisle|row|lane|lorong|\u901a\u9053"),
    "bay": ("Bay", r"bay|rack|column|section|rak"),
    "level": ("Level", r"level|shelf|tier|height|aras|tingkat|\u5c42"),
    "spot": ("Spot", r"spot|pallet (?:position|place)|pos"),
    "lot": ("Lot number", r"(?:lot|batch)(?: ?(?:no|number|code))?|kelompok|\u6279\u53f7"),
    "best": ("Best before", r"best before(?: date)?|bbd?|bbe|expir(?:y|es|ation)(?: ?(?:date|on))?|exp(?:iry)?(?: date)?|use by|tarikh luput|luput|\u5230\u671f\u65e5?"),
    "supplier": ("Supplier", r"supplier|vendor|pembekal|\u4f9b\u5e94\u5546"),
    "low": ("Order again at", r"(?:reorder|order again|min(?:imum)?)(?: ?(?:at|level|point|stock|qty))?|paras (?:pesanan|minimum)"),
    "fills": ("Fill one spot", r"(?:per|fills?)(?: ?(?:a|one))? ?(?:pallet|spot)|pallet (?:qty|quantity)|max(?:imum)?(?: ?(?:per spot|qty))?"),
    "pack": ("Come together", r"(?:case|pack)(?: ?(?:size|qty))|per (?:case|carton)|moq"),
    "lead": ("Days until it comes", r"lead ?time(?: ?days)?|days until it comes"),
    "scan": ("Code on the box", r"bar ?code|ean|upc|gtin|\u6761\u7801"),
}  # fmt: skip
_KNOWN = {role: re.compile(how) for role, (_, how) in ROLES.items()}
_LOOKS: OrderedDict[str, tuple[str, str, bytes]] = OrderedDict()
_lock = threading.Lock()
_PLACE = re.compile(r"(?P<a>[A-Za-z]{1,4}|\d{1,3}(?=[-./ ]\d+[-./ ]\d))[-./ ]?(?P<bay>\d{1,3})[-./ ](?P<l>\d{1,2})(?:[-./ ](?P<s>\d{1,2}))?")
_BUILDING = re.compile(r"(?P<b>[^\d\s-][^-]*?)\s+(?P<rest>\S+)")


def role_of(heading: str, taken: Sequence[str]) -> str:
    low = " ".join(re.sub(r"[_./()#:*-]+", " ", heading.casefold()).split())
    if not low:
        return ""
    return next((r for r, how in _KNOWN.items() if r not in taken and how.fullmatch(low)), "")


def _keep(root: str, name: str, sheets: list[dict[str, Any]]) -> str:
    look_id = uuid.uuid4().hex
    with _lock:
        _LOOKS[look_id] = (root, name[:200], zlib.compress(json.dumps(sheets, ensure_ascii=False).encode(), 3))
        while len(_LOOKS) > KEEP_LOOKS:
            _LOOKS.popitem(last=False)
    return look_id


def _kept(store: Stock, look_id: Any, n: Any) -> tuple[str, dict[str, Any]]:
    with _lock:
        got = _LOOKS.get(str(look_id))
    if got is None or got[0] != str(store.root):
        raise StockError("This file was looked at too long ago. Choose it again.", 404)
    sheets = json.loads(zlib.decompress(got[2]))
    if isinstance(n, bool) or not isinstance(n, int) or not 0 <= n < len(sheets):
        raise StockError("Say which sheet of the file.")
    return got[1], sheets[n]


def look(store: Stock, filename: str, data: bytes) -> dict[str, Any]:
    """What is in a CSV or Excel file, and what would change."""
    if not data:
        raise StockError("This file is empty.")
    if len(data) > MAX_FILE:
        raise StockError(f"This file is too big. The limit is {MAX_FILE // 1048576} MB.", 413)
    try:
        if gather_read.kind_of(filename, data) not in {"csv", "xlsx"}:
            raise StockError("Choose a CSV or an Excel file (.xlsx).")
        got = gather_read.read(filename, data)
    except gather_read.ReadError as exc:
        raise StockError(str(exc)) from None
    return _looked(store, filename, [(s.name, [[tables_files._cell(c) for c in row] for row in s.rows]) for s in got.sheets], list(got.problems))


def look_table(store: Stock, table_id: Any) -> dict[str, Any]:
    """The same for a table that is here already."""
    tables = tables_store.current()
    try:
        name, columns, rows = tables_files.lines(tables, str(table_id))
    except tables_store.TableError as exc:
        raise StockError(str(exc), exc.code) from None
    text = [[c["name"] for c in columns], *(["" if v is None else tables_formula.shown(v) if not isinstance(v, str) else v for v in r] for r in rows)]
    return _looked(store, name, [(name, text)], [], heads=True)


def _looked(store: Stock, name: str, raw: list[tuple[str, list[list[str]]]], notes: list[str], *, heads: bool = False) -> dict[str, Any]:
    sheets = [tables_files._sheet(n, rows) for n, rows in raw]
    if heads and sheets and sheets[0]["no_head"] and len(raw[0][1]) > 1:  # a table knows its own headings, also when they look like values
        for c in sheets[0]["columns"]:
            c["name"] = raw[0][1][0][c["i"]] or c["name"]
        sheets[0]["rows"], sheets[0]["no_head"] = [r for r in sheets[0]["rows"] if r[0] != 1], False
    sheets = [s for s in sheets if s["columns"] and s["rows"]]
    if not sheets:
        raise StockError("There are no rows in it.")
    for s in sheets:
        if len(s["rows"]) > MAX_ROWS:
            raise StockError(f"{s['name']} has {len(s['rows']):,} rows. The most is {MAX_ROWS:,} at once: bring it in in parts.")
        taken: list[str] = []
        for c in s["columns"]:
            c["role"] = role_of(c["name"], taken)
            if c["role"]:
                taken.append(c["role"])
        if "name" not in taken and "code" in taken:
            next(c for c in s["columns"] if c["role"] == "code")["role"] = "name"
    return {
        "look": _keep(str(store.root), name, sheets), "file": name, "notes": notes, "roles": [{"id": k, "name": v[0]} for k, v in ROLES.items()],
        "sheets": [_told(store, s, {c["i"]: c["role"] for c in s["columns"]}) for s in sheets], "instead": store.made_up,
    }  # fmt: skip


def _roles(sheet: Mapping[str, Any], given: Any) -> dict[int, str]:
    known = {c["i"] for c in sheet["columns"]}
    out: dict[int, str] = {}
    for g in given if isinstance(given, list) else []:
        if not isinstance(g, Mapping) or g.get("i") not in known:
            raise StockError("That column is not in the file.")
        role = str(g.get("role") or "")
        if role and role not in ROLES:
            raise StockError("Say what each column holds.")
        if role and role in out.values():
            raise StockError(f"Two columns are {ROLES[role][0]}. Choose one.")
        out[g["i"]] = role
    return out


def again(store: Stock, look_id: Any, n: Any, given: Any) -> dict[str, Any]:
    """The same look after the person changed what a column holds."""
    _, sheet = _kept(store, look_id, n)
    return _told(store, sheet, _roles(sheet, given))


def _told(store: Stock, sheet: Mapping[str, Any], roles: Mapping[int, str]) -> dict[str, Any]:
    rows = [r for n, r in sheet["rows"] if n not in sheet["totals"]]
    columns = []
    for c in sheet["columns"]:
        seen = list(dict.fromkeys(r[c["i"]].replace("\n", " ")[:40] for r in rows if r[c["i"]]))
        columns.append({"i": c["i"], "name": c["name"], "role": roles.get(c["i"], ""), "examples": seen[:3], "day_first": c.get("day_first", True), "unsure": c.get("unsure", "")})
    out = {"name": sheet["name"], "columns": columns, "rows": len(rows), "above": sheet["above"], "blank": sheet["blank"], "no_head": sheet["no_head"], "totals": len(sheet["totals"])}
    have = set(roles.values())
    if not have & {"name", "code"} and not have & {"place", "aisle"}:
        return {**out, "ready": False, "why": "Say which column is the item, or the place."}
    if have & {"name", "code"} and "qty" not in have and have & {"place", "aisle", "lot", "best"}:
        return {**out, "ready": False, "why": "Say which column holds how many there are."}
    read = _read(sheet, roles)
    return {**out, "ready": bool(read["rows"]), "why": "" if read["rows"] else "No row could be read.", **_would(store, read), "wrong": read["wrong"][:12], "wrong_count": len(read["wrong"]), "joined": read["joined"]}


def place_of(text: str) -> dict[str, Any]:
    """The parts of a code such as A-03-2-1. What has no such parts is a place on the floor with that name."""
    m, building = _PLACE.fullmatch(text.strip()), ""
    if m is None and (two := _BUILDING.fullmatch(text.strip())):  # Cold K-01-1-2
        m, building = _PLACE.fullmatch(two["rest"]), two["b"]
    if m and int(m["bay"]) and 0 < int(m["l"]) <= 20 and int(m["s"] or 1) in range(1, 21):
        return {"code": text.strip(), "building": building, "aisle": m["a"].upper(), "bay": int(m["bay"]), "level": int(m["l"]), "spot": int(m["s"] or 1)}
    return {"code": text.strip()}


def _number(text: str, what: str) -> int:
    got = tables_store.read_number(text, None)  # also 1.234,5 and 1'234
    return milli(got, what, zero=True)


def _read(sheet: Mapping[str, Any], roles: Mapping[int, str]) -> dict[str, Any]:
    """Every row in its parts. A row that cannot be read is named with its number and why, and never guessed at."""
    at = {role: i for i, role in roles.items() if role}
    first = {c["i"]: c.get("day_first", True) for c in sheet["columns"]}
    items: dict[str, dict[str, Any]] = {}
    places: dict[str, dict[str, Any]] = {}
    held: OrderedDict[tuple[str, str, str, str], int] = OrderedDict()
    wrong: list[dict[str, Any]] = []
    good = joined = 0
    from CortexOS.crew import day

    for n, r in sheet["rows"]:
        if n in sheet["totals"]:
            continue
        cell = {role: " ".join(r[i].split()) for role, i in at.items()}
        try:
            name, code = cell.get("name", ""), cell.get("code", "")
            place: dict[str, Any] = {}
            if cell.get("aisle") and cell.get("bay"):
                place = {"code": cell.get("place", ""), "building": cell.get("building", ""), "aisle": cell["aisle"]}
                for part, what in (("bay", "Bay"), ("level", "Level"), ("spot", "Spot")):
                    text = re.sub(r"^\D+", "", cell.get(part, ""))
                    place[part] = stock._whole(text, what, 999 if part == "bay" else 20) if text else 1
                place["code"] = place["code"] or Stock.place_code(place["aisle"], place["bay"], place["level"], place["spot"], place["building"])
            elif cell.get("place") or cell.get("aisle"):
                place = place_of(cell.get("place") or cell["aisle"])
                place["building"] = cell.get("building") or place.get("building", "")
            if not name and not code:
                if not place:
                    raise StockError("There is no item and no place in this row.")
                places.setdefault(place["code"].casefold(), place)
                good += 1
                continue
            key = (code or name).casefold()
            qty = _number(cell["qty"], "How many") if cell.get("qty") else 0
            best = ""
            if cell.get("best"):
                best = tables_store.read_day(cell["best"], day.today(), day_first=first.get(at["best"], True))[0].isoformat()
            it = items.setdefault(key, {"name": stock._word(name or code, 120, "The name of the item"), "code": code})
            for part in ("unit", "supplier", "scan"):
                if cell.get(part) and not it.get(part):
                    it[part] = cell[part]
            for part in ("low", "fills", "pack"):
                if cell.get(part) and part not in it:
                    it[part] = plain(_number(cell[part], ROLES[part][0]))
            if cell.get("lead") and "lead" not in it:
                it["lead"] = stock._whole(cell["lead"], ROLES["lead"][0], 365, least=0)
            if place:
                places.setdefault(place["code"].casefold(), place)
            if qty or (place and cell.get("qty")):
                spot = (place["code"] if place else NO_PLACE).casefold()
                if not place:
                    places.setdefault(spot, {"code": NO_PLACE})
                one = (spot, key, cell.get("lot", ""), best)
                joined += one in held
                held[one] = held.get(one, 0) + qty
            good += 1
        except (StockError, tables_store.Unread, tables_store.TableError) as exc:
            wrong.append({"row": n, "what": (cell.get("name") or cell.get("code") or cell.get("place") or "")[:60], "why": str(exc)})
    return {"items": items, "places": places, "held": held, "wrong": wrong, "rows": good, "joined": joined}


def _there(store: Stock) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for r in store.all("SELECT * FROM items ORDER BY gone_at IS NOT NULL"):
        for k in (r["code"], r["scan"], r["name"]):
            if k:
                out.setdefault(k.casefold(), dict(r))
    return out


def _would(store: Stock, read: Mapping[str, Any]) -> dict[str, Any]:
    """What ``bring`` would change, counted without changing anything."""
    if store.made_up:  # it would go into an empty warehouse of your own
        known: dict[str, Any] = {}
        spots: dict[str, str] = {}
        now: dict[tuple[str, str, str, str], int] = {}
    else:
        known, spots, now = _there(store), {r["code"].casefold(): r["id"] for r in store.all("SELECT * FROM places")}, _now(store)
    more = less = same = 0
    for (spot, key, lot, best), qty in read["held"].items():
        it = known.get(key) or known.get(read["items"][key]["name"].casefold())
        was = now.get((spots.get(spot, ""), it["id"] if it else "", lot.casefold(), best), 0)
        more, less, same = more + (qty > was), less + (qty < was), same + (qty == was)
    sample = [{"name": read["items"][k]["name"], "at": read["places"][s]["code"], "qty": shown(q), "lot": lot, "best": best} for (s, k, lot, best), q in list(read["held"].items())[:5]]
    return {
        "items_new": sum(1 for k, i in read["items"].items() if k not in known and i["name"].casefold() not in known), "items": len(read["items"]), "places_new": sum(1 for k in read["places"] if k not in spots), "places": len(read["places"]),
        "more": more, "less": less, "same": same, "no_place": sum(1 for s, *_ in read["held"] if s == NO_PLACE.casefold()), "sample": sample, "moment": 0 if store.made_up else (store.one("SELECT COALESCE(MAX(seq), 0) AS n FROM moves") or {"n": 0})["n"],
    }  # fmt: skip


def _now(store: Stock) -> dict[tuple[str, str, str, str], int]:
    return {(r["place"], r["item"], r["code"].casefold(), r["best"]): r["qty"] for r in store.all("SELECT h.*, l.code, l.best FROM held h JOIN lots l ON l.id = h.lot")}


def bring(store: Stock, body: Mapping[str, Any], who: str) -> dict[str, Any]:
    """Do what the look said. All of it or nothing. A made-up warehouse goes first, when the person said so."""
    name, sheet = _kept(store, body.get("look"), body.get("sheet", 0))
    read = _read(sheet, _roles(sheet, body.get("columns")))
    if not read["rows"]:
        raise StockError("No row could be read, so nothing was brought in.")
    if read["wrong"] and body.get("leave_out") is not True:
        raise StockError(f"{len(read['wrong'])} rows cannot be read. Put them right in the file, or say that they stay out.", wrong=read["wrong"][:12])
    if store.made_up:
        if body.get("instead") is not True:
            raise StockError("The made-up warehouse is open. Take it away first.", 409)
        store = stock.end_try(who)
    key = str(body.get("key") or "")
    made = {"items": 0, "places": 0, "moves": 0}
    with store.change():
        key, said, before = store._once(key, ["bring", dict(body)])
        if before is not None:
            return before
        if not body.get("instead") and body.get("moment") != (store.one("SELECT COALESCE(MAX(seq), 0) AS n FROM moves") or {"n": 0})["n"]:
            raise StockError("Something was moved since you looked. Look at the file again, so that nothing is counted twice.", 409, look_again=True)
        known, ids = _there(store), {}
        fresh = [k for k, i in read["items"].items() if k not in known and i["name"].casefold() not in known]
        if len(known) + len(fresh) > stock.MAX_ITEMS * 3 or len(fresh) > stock.MAX_ITEMS:
            raise StockError(f"The warehouse holds {stock.MAX_ITEMS:,} items. Nothing was brought in.")
        for k, it in read["items"].items():
            old = known.get(k) or known.get(it["name"].casefold())
            if old is None:
                ids[k] = store._insert_item(it)
                made["items"] += 1
            else:
                ids[k] = old["id"]
                if old["gone_at"]:
                    store._db.execute("UPDATE items SET gone_at = NULL WHERE id = ?", (old["id"],))
        if len({p.get("building", "").casefold() for p in read["places"].values() if p.get("aisle")}) > 1:
            store._say("many buildings", "1")
        spots = {r["code"].casefold(): r["id"] for r in store.all("SELECT * FROM places WHERE gone_at IS NULL")}
        for k, p in read["places"].items():
            if k not in spots:
                spots[k] = store.add_place(p)
                made["places"] += 1
        now = _now(store)
        for (spot, k, lot, best), qty in read["held"].items():
            was = now.get((spots[spot], ids[k], lot.casefold(), best), 0)
            if qty == was:
                continue
            lot_id = store.lot_of(ids[k], lot, best)
            store._put(kind=stock.COUNTED, who=who, job=key, item=ids[k], lot=lot_id, qty=abs(qty - was), src=spots[spot] if qty < was else None, dst=spots[spot] if qty > was else None, why=f"From {name}"[:300], said=qty, was=was)
            made["moves"] += 1
        answer = store._did(key, said, {**made, "left_out": len(read["wrong"])})
    store.told(who, "stock.import", "stock", **made)
    return answer


# -- out ----------------------------------------------------------------------------------


def _csv(head: Sequence[str], rows: Sequence[Sequence[Any]]) -> bytes:
    out = io.StringIO()
    write = csv.writer(out, lineterminator="\r\n")
    write.writerow(head)
    write.writerows([tables_files.safe(c) if isinstance(c, str) else "" if c is None else c for c in r] for r in rows)
    return b"\xef\xbb\xbf" + out.getvalue().encode("utf-8")


OUT = ("stock", "items", "moves", "buy", "short")


def out(store: Stock, what: str) -> tuple[str, bytes]:
    """(file name, CSV). Cells that a sheet could take for a formula are text. ``stock`` can be brought in again."""
    now = store.read()
    mark = " (made up)" if store.made_up else ""
    if what == "stock":
        rows = [
            [now.items[i]["code"], now.items[i]["name"], now.places[p]["code"], now.places[p]["building"], plain(q), now.items[i]["unit"], now.lots[lot]["code"], now.lots[lot]["best"], now.items[i]["supplier"]]
            for p, lot, i, q in sorted(now.held, key=lambda h: (stock.natural(now.places[h[0]]["code"]), now.items[h[2]]["name"]))
        ]  # fmt: skip
        return f"Stock {now.today}{mark}.csv", _csv(["Item code", "Item", "Place", "Building", "Quantity", "Unit", "Lot", "Best before", "Supplier"], rows)
    if what == "items":
        rows = [
            [it["code"], it["name"], plain(now.on_hand.get(i, 0)), it["unit"], it["supplier"], plain(it["low"]) if it["low"] is not None else None, now.runs[i].on.isoformat() if now.runs[i].on else "", now.runs[i].why, plain(now.waiting.get(i, 0)), plain(now.coming.get(i, 0))]
            for i, it in sorted(now.items.items(), key=lambda kv: kv[1]["name"].casefold())
        ]  # fmt: skip
        return f"Items {now.today}{mark}.csv", _csv(["Item code", "Item", "Quantity", "Unit", "Supplier", "Order again at", "Runs out", "Rests on", "Customers wait for", "Coming"], rows)
    if what == "buy":
        rows = [[b["supplier"], b["code"], b["name"], b["qty"], b["unit"], b["there"], b["waiting"], b["coming"], b["on"] or "", b["why"]] for b in store.buy()]
        return f"To buy {now.today}{mark}.csv", _csv(["Supplier", "Item code", "Item", "Get", "Unit", "Quantity", "Customers wait for", "Coming", "Runs out", "Why"], rows)
    if what == "short":
        rows = [[r["supplier"], r["n"], r["code"], r["name"], r["ordered"], r["came"], r["short"], r["unit"], r["day"], r["who"], r["note"]] for r in store.shorts(10_000)]
        return f"Short deliveries {now.today}{mark}.csv", _csv(["Supplier", "Order", "Item code", "Item", "Ordered", "Came", "Short", "Unit", "Day", "Taken in by", "Note"], rows)
    if what == "moves":
        rows, before = [], None
        while len(rows) < 100_000:
            got = store.moves(before=before, limit=200)
            rows += [[m["seq"], m["at"], m["who"], m["kind"], m["name"], m["qty"], m["unit"], m["from_code"] or "", m["to_code"] or "", m["lot_code"], m["best"], m["why"], m["party"], m["fixes"]] for m in got["moves"]]
            if not got["more"]:
                break
            before = got["moves"][-1]["seq"]
        return f"Moves {now.today}{mark}.csv", _csv(["Move", "When (UTC)", "Who", "What", "Item", "Quantity", "Unit", "From", "To", "Lot", "Best before", "Why", "For", "Puts right"], rows)
    raise StockError("Choose stock, items, moves, buy or short.", 404)
