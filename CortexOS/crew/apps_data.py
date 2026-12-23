"""What a page can be made of: the company's own tables, its ready figures, and lists typed in with the request.

Everything comes out as one shape, ``Source``: a name, columns with a kind, and rows. A number stays the exact digits that
stood there, a cell that cannot be worked out is empty, and nothing here turns a gap into 0. ``also`` and ``shelves`` are the
two places where another part hangs itself in; the warehouse is read by itself where it is there.
"""

from __future__ import annotations

import importlib
import logging
import re
import sqlite3
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from CortexOS.crew import day as day_of
from CortexOS.crew import outputs_figures as of
from CortexOS.crew.outputs_figures import clean, number

log = logging.getLogger(__name__)

MOST_ROWS = 5000
NUM, MONEY, DATE, MONTH, YES, CHOICE, TEXT, LONG = "num", "money", "date", "month", "yes", "choice", "text", "long"
KINDS = (NUM, MONEY, DATE, MONTH, YES, CHOICE, TEXT, LONG)
FIGURES = frozenset({NUM, MONEY})
_FROM_TABLE = {"text": TEXT, "long": LONG, "number": NUM, "money": MONEY, "date": DATE, "yes": YES, "choice": CHOICE, "many": TEXT, "person": TEXT, "link": TEXT}
Cell = Any  # digits, words, YYYY-MM-DD, True or False, or None


@dataclass
class Column:
    name: str
    kind: str
    coin: str = ""
    options: list[str] = field(default_factory=list)


@dataclass
class Source:
    key: str
    name: str
    place: str  # where a person finds it: Tables, Numbers, Warehouse, this page
    columns: list[Column]
    rows: list[list[Cell]]
    day: str = ""  # YYYY-MM-DD the data runs to
    note: str = ""
    made_up: bool = False
    odd: int = 0  # cells that could not be worked out

    def column(self, name: Any) -> int:
        """Where a column stands, by its name as it is or nearly."""
        want = _flat(name)
        names = [_flat(c.name) for c in self.columns]
        return names.index(want) if want in names else -1

    def first(self, *kinds: str) -> int:
        return next((i for i, c in enumerate(self.columns) if c.kind in kinds), -1)

    def values(self, i: int) -> list[Cell]:
        return [r[i] for r in self.rows]


def _flat(name: Any) -> str:
    return re.sub(r"[\W_]+", " ", str(name or "")).strip().casefold()


# -- the company's tables ------------------------------------------------------------------------------------------------------------


def _tables() -> list[dict[str, Any]]:
    from CortexOS.crew import tables_store

    try:
        return tables_store.current().listing()
    except (sqlite3.Error, OSError):
        log.exception("apps: the tables could not be read")
        return []


def _table(table_id: str) -> Source | None:
    from CortexOS.crew import tables_store
    from CortexOS.crew.tables_store import TableError

    store = tables_store.current()
    try:
        store.sheets.warm(table_id)
        got = store.sheets.delta(table_id)
    except TableError:
        return None
    meta, names = got["meta"], got.get("names") or {}
    shown = [c for c in meta["columns"] if c["type"] in _FROM_TABLE or c["type"] == "formula"]
    raw = [r["c"] for r in got["rows"]]
    out = Source(f"table:{table_id}", str(meta["name"]), "Tables", [], [[] for _ in raw], day_of.today().isoformat(), str(meta.get("note") or ""))
    for c in shown:
        column, cells, odd = _take(c, [r.get(c["id"]) for r in raw], names.get(c.get("to"), {}))
        out.columns.append(column)
        out.odd += odd
        for row, cell in zip(out.rows, cells, strict=True):
            row.append(cell)
    out.rows = [r for r in out.rows if any(v not in (None, "", False) for v in r)]
    return out


def _take(c: Mapping[str, Any], raw: list[Any], names: Mapping[str, str]) -> tuple[Column, list[Cell], int]:
    """One column of a table: what it holds, its cells, and how many could not be worked out."""
    kind = _FROM_TABLE.get(c["type"], TEXT)
    if c["type"] == "formula":
        seen = {next(iter(v)) if len(v) == 1 else "n" for v in raw if isinstance(v, dict) and "e" not in v and "w" not in v}
        coins = {v.get("c") for v in raw if isinstance(v, dict) and v.get("c")}
        kind = {frozenset("n"): MONEY if len(coins) == 1 else NUM, frozenset("y"): YES, frozenset("d"): DATE}.get(frozenset(seen), TEXT)
        cells = [None if not isinstance(v, dict) or "e" in v or "w" in v else v.get("n") or v.get("d") or v.get("t") if "y" not in v else v["y"] for v in raw]
        if len(coins) > 1:  # two currencies in one column are no figure
            kind, cells = TEXT, [f"{v['c']} {v['n']}" if isinstance(v, dict) and v.get("c") else x for v, x in zip(raw, cells, strict=True)]
        return Column(clean(c["name"], 60), kind, next(iter(coins), "") if kind == MONEY else ""), cells, sum(isinstance(v, dict) and "e" in v for v in raw)
    options = {o["id"]: o["name"] for o in c.get("options") or []}
    cells = []
    for v in raw:
        if kind in {CHOICE} or c["type"] == "many":
            v = ", ".join(options[i] for i in (v if isinstance(v, list) else [v]) if i in options)
        elif c["type"] == "link":
            v = ", ".join(names.get(i, "") for i in v) if isinstance(v, list) else ""
        elif kind in FIGURES:
            v = _digits(v)
        elif kind == YES:
            v = v is True if v is not None else None
        elif v is not None:
            v = str(v)
        cells.append(v if v != "" else None)
    return Column(clean(c["name"], 60), kind, str(c.get("currency") or "") if kind == MONEY else "", list(options.values()) if kind == CHOICE else []), cells, 0


def _digits(value: Any) -> str | None:
    got = number(value) if not isinstance(value, str) else _decimal(value)
    return None if got is None else digits(got)


def _decimal(text: str) -> Decimal | None:
    try:
        got = Decimal(text.replace(",", "").strip())
    except ArithmeticError:
        return None
    return got if got.is_finite() and abs(got) < Decimal(10) ** 24 else None


def digits(value: Decimal) -> str:
    text = format(value, "f")
    return (text.rstrip("0").rstrip(".") if "." in text else text) or "0"


# -- the ready figures ------------------------------------------------------------------------------------------------------------------

_COINS = {"rm", "myr", "sgd", "usd", "eur", "gbp", "cny"}


def _nice(name: str) -> str:
    """``sales_rm`` as a person would write it over a column: Sales."""
    parts = [w for w in re.split(r"[\s_]+", str(name)) if w] or ["Value"]
    kept = [w for w in parts if w.casefold() not in _COINS] or parts
    text = " ".join(kept)
    return clean(text[:1].upper() + text[1:], 60)


def _figure(f: of.Figure) -> Source:
    money = {f.money()} if f.money() and f.currency else set()
    amounts, columns = set(f.figures()), []
    for name in f.columns:
        seen = [r.get(name) for r in f.rows if r.get(name) not in (None, "")]
        if name in amounts:
            columns.append(Column(_nice(name), MONEY if name in money or (f.currency and f._names_money(name)) else NUM, f.currency if name in money or f._names_money(name) else ""))
        elif f.every == "month" and seen and all(of.month(v) for v in seen):
            columns.append(Column(_nice(name), MONTH))
        elif seen and all(of.day(v) and len(str(v)) >= 10 for v in seen):
            columns.append(Column(_nice(name), DATE))
        else:
            columns.append(Column(_nice(name), TEXT))
    taken: set[str] = set()
    for c in columns:
        base, n = c.name, 2
        while _flat(c.name) in taken:
            c.name, n = f"{base} {n}", n + 1
        taken.add(_flat(c.name))
    rows = [[_figure_cell(c, r.get(name)) for c, name in zip(columns, f.columns, strict=True)] for r in f.rows]
    return Source(f"figure:{f.id}", f.title, "Numbers", columns, rows, f.as_of.isoformat() if f.as_of else "", f.question)


def _figure_cell(c: Column, value: Any) -> Cell:
    if value in (None, ""):
        return None
    if c.kind in FIGURES:
        return _digits(value)
    if c.kind == MONTH:
        return of.month(value)
    return str(value)[:10] if c.kind == DATE else clean(value, 200)


# -- hung in by others ---------------------------------------------------------------------------------------------------------------------

#: fn() -> sources of another part. The warehouse is read without it
_ALSO: dict[str, Callable[[], Iterable[Source]]] = {}
#: fn() -> one mapping for each spot: aisle, bay, level, spot, item, have, full (0 to 1), and tone (ok, low, late or empty)
_SHELVES: list[Callable[[], Sequence[Mapping[str, Any]]]] = []


def also(name: str, fn: Callable[[], Iterable[Source]]) -> None:
    _ALSO[name] = fn


def shelves(fn: Callable[[], Sequence[Mapping[str, Any]]] | None) -> None:
    _SHELVES[:] = [fn] if fn else []


def _stock() -> Any:
    """What the warehouse part knows now, or None: this copy may not have that part, or nothing may lie in it."""
    try:
        store = importlib.import_module("CortexOS.crew.stock").current()
        now = store.read()
    except ModuleNotFoundError:
        return None
    except Exception:  # noqa: BLE001 - another part. Without it a page is made without the warehouse
        log.exception("apps: the warehouse could not be read")
        return None
    return (now, bool(store.made_up)) if now.places and now.items else None


def _amount(milli: int) -> str:
    return digits(Decimal(milli) / 1000)  # the warehouse counts in thousandths


def _low(now: Any, item: str) -> bool:
    low = now.items[item]["low"]
    return now.runs[item].state in {"out", "soon"} or (low is not None and now.on_hand.get(item, 0) <= low)


def warehouse() -> list[Source]:
    """The levels and the places of the warehouse part as two sources."""
    if not (got := _stock()):
        return []
    now, made_up = got
    day = now.today.isoformat()
    levels = Source("stock:levels", "Stock in the warehouse", "Warehouse", [Column("Item", TEXT), Column("Code", TEXT), Column("Left", NUM), Column("Order again at", NUM), Column("Supplier", TEXT), Column("Runs out on", DATE), Column("Still to go out", NUM), Column("On its way in", NUM)], [
        [clean(it["name"], 200), clean(it["code"], 60), _amount(now.on_hand.get(i, 0)), None if it["low"] is None else _amount(it["low"]), clean(it["supplier"], 120) or None, now.runs[i].on.isoformat() if now.runs[i].on else None, _amount(now.waiting.get(i, 0)), _amount(now.coming.get(i, 0))]
        for i, it in now.items.items()], day, "", made_up)  # fmt: skip
    places = Source("stock:places", "What lies where", "Warehouse", [Column("Place", TEXT), Column("Item", TEXT), Column("Pieces", NUM), Column("Best before", DATE)], [
        [clean(now.places[p]["code"], 60), clean(now.items[i]["name"], 200), _amount(qty), now.lots.get(lot, {}).get("best") or None] for p, lot, i, qty in now.held], day, "", made_up)  # fmt: skip
    return [levels, places]


def _from_stock() -> list[dict[str, Any]]:
    """Every place of the racks, also the empty ones. Where several things lie in one place the worst of them gives the colour."""
    if not (got := _stock()):
        return []
    now, held = got[0], dict[str, list[tuple[str, str, int]]]()
    for p, lot, i, qty in now.held:
        held.setdefault(p, []).append((lot, i, qty))
    many = len({p["building"] for p in now.places.values()}) > 1
    out = []
    for pid, p in now.places.items():
        if p["kind"] != "rack":
            continue
        here = held.get(pid, [])
        late = any((best := of.day(now.lots.get(lot, {}).get("best"))) and best < now.today for lot, _i, _q in here)
        full = sum(q / now.fills[i][0] for _l, i, q in here if now.fills[i][0])
        out.append({
            "aisle": f"{p['building']} {p['aisle']}".strip() if many else p["aisle"], "bay": f"{p['bay']:02d}", "level": p["level"], "spot": p["spot"] or "", "item": ", ".join(dict.fromkeys(now.items[i]["name"] for _l, i, _q in here)),
            "have": ", ".join(f"{_amount(q)} {now.items[i]['unit']}" for _l, i, q in here), "full": full if here else 0, "tone": "empty" if not here else "late" if late else "low" if any(_low(now, i) for _l, i, _q in here) else "ok",
        })  # fmt: skip
    return out


def made_up_shelves() -> bool:
    return not _SHELVES and bool((got := _stock()) and got[1])


def spots() -> list[dict[str, Any]]:
    """Every spot of the warehouse. Empty when there is none here."""
    out = []
    try:
        for s in list(_SHELVES[0]() if _SHELVES else _from_stock())[:MOST_ROWS]:
            full = s.get("full")
            out.append({
                **{k: clean(s.get(k), 40) for k in ("aisle", "bay", "level", "spot")}, "item": clean(s.get("item"), 80), "have": clean(s.get("have"), 24),
                "full": round(min(1.0, max(0.0, float(full))), 3) if isinstance(full, int | float) and not isinstance(full, bool) else None,
                "tone": s.get("tone") if s.get("tone") in {"ok", "low", "late", "empty"} else "ok",
            })  # fmt: skip
    except Exception:  # noqa: BLE001 - the warehouse is another part. Without it the page is made without the picture
        log.exception("apps: the shelves could not be read")
        return []
    return out


# -- all of them ---------------------------------------------------------------------------------------------------------------------------------

View = Callable[[], Mapping[str, Any] | None]


class Sources:
    """What is there now, read once for one piece of work."""

    def __init__(self, view: View | None = None, own: Mapping[str, Any] | None = None) -> None:
        self.view, self.own = view, own or {}
        self._got: dict[str, Source | None] = {}
        self._figures: dict[str, of.Figure] | None = None

    def figures(self) -> dict[str, of.Figure]:
        if self._figures is None:
            try:
                got = self.view() if self.view else None
            except of.OutputError:
                got = None
            self._figures = {k: f for k, f in of.read(got).items() if f.ok and not f.mixed} if got else {}
        return self._figures

    def get(self, key: Any) -> Source | None:
        key = str(key or "")
        if key not in self._got:
            self._got[key] = self._read(key)
        return self._got[key]

    def _read(self, key: str) -> Source | None:
        kind, _, rest = key.partition(":")
        if kind == "table":
            return _table(rest)
        if kind == "figure":
            found = self.figures().get(rest)
            return _figure(found) if found else None
        if kind == "own" and isinstance(self.own.get(rest), Mapping):
            return own(rest, self.own[rest])
        return next((s for s in self._more() if s.key == key), None)

    def _more(self) -> list[Source]:
        out: list[Source] = warehouse()
        for name, fn in _ALSO.items():
            try:
                out += list(fn())
            except Exception:  # noqa: BLE001 - one part that fails must not take the others along
                log.exception("apps: %s could not be read", name)
        return out

    def listing(self) -> list[dict[str, Any]]:
        """What a person can choose from, without the rows."""
        out = [{"key": f"table:{t['id']}", "name": t["name"], "place": "Tables", "rows": t["rows"]} for t in _tables()]
        out += [{"key": f"figure:{k}", "name": f.title, "place": "Numbers", "rows": len(f.rows)} for k, f in self.figures().items()]
        return out + [{"key": s.key, "name": s.name, "place": s.place, "rows": len(s.rows)} for s in self._more()]


def own(name: str, given: Mapping[str, Any]) -> Source:
    """A small list typed in with the request, kept in the page itself."""
    columns = [Column(str(c["name"]), str(c["kind"]), str(c.get("coin") or "")) for c in given["columns"]]
    return Source(f"own:{name}", str(given.get("name") or "List"), "this page", columns, [list(r) for r in given["rows"]], "", "", bool(given.get("made_up")))


# -- how a value is written -----------------------------------------------------------------------------------------------------------------------

SIGNS = {"MYR": "RM", "SGD": "S$", "USD": "US$", "EUR": "\u20ac", "GBP": "\u00a3"}


def places(kind: str, values: Iterable[Cell]) -> int:
    """How many digits stand behind the point, for a whole column alike."""
    most = 0
    for v in values:
        if isinstance(v, str) and "." in v:
            most = max(most, len(v.split(".")[1]))
    return (2 if most else 0) if kind == MONEY else min(most, 3)


def show(value: Cell, kind: str, coin: str = "", digits_: int = 0) -> str:
    """A value as it stands on the page. ``ui/app-run.js`` writes them the same way."""
    if value is None or value == "":
        return ""
    if kind == YES:
        return "Yes" if value else "No"
    if kind in FIGURES:
        got = Decimal(str(value)).quantize(Decimal(1).scaleb(-digits_), rounding="ROUND_HALF_UP")
        sign = SIGNS.get(coin, coin)
        return ("-" if got < 0 else "") + (f"{sign}\u00a0" if sign and kind == MONEY else "") + f"{abs(got):,.{digits_}f}"
    if kind == MONTH:
        return of.month_name(str(value))
    if kind == DATE:
        at = of.day(value)
        return of.day_name(at, short=True) if at else str(value)
    return str(value)


def nice_day(text: str) -> str:
    at = of.day(text)
    return of.day_name(at) if at else ""


def is_past(text: Any, today: date) -> bool:
    at = of.day(text)
    return bool(at and at < today)
