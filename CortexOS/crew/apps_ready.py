"""Pages that are ready without a model: ten starts for a small company, and the changes that plain words can ask for.

A start looks for a table or a figure that fits it and names the columns itself. Where none fits, it shows a few made-up
lines, marked on the page, and the check does not let them out. Nothing here guesses a price, a phone number or an hour:
those are read out of what the person wrote, or left open.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from CortexOS.crew import apps_data as data
from CortexOS.crew.apps_data import (
    CHOICE,
    DATE,
    FIGURES,
    LONG,
    MONEY,
    MONTH,
    NUM,
    TEXT,
    YES,
    Source,
)
from CortexOS.crew.apps_spec import KINDS, LOOKS, NAMES, Given, Refused, label_of, part, words
from CortexOS.crew.outputs_figures import clean

Raw = dict[str, Any]
_THERE = re.compile(r"\b(?:left|in stock|stock|on hand|have|there|quantity|qty|pieces|balance|baki|stok)\b|\u5e93\u5b58|\u6570\u91cf", re.I)
_AT = re.compile(r"\b(?:again|reorder|minimum|min|least|low|order at|threshold)\b|\u6700\u4f4e", re.I)
_LOW = re.compile(r"\b(?:order now|runs? low|low|reorder|to order|short)\b", re.I)
_SUPPLIER = re.compile(r"\b(?:supplier|vendor|from|pembekal)\b|\u4f9b\u5e94\u5546", re.I)
_STATE = re.compile(r"\b(?:state|status|stage|where|progress|keadaan)\b|\u72b6\u6001", re.I)
_ENDS = re.compile(r"\b(?:runs? out|ends?|expir\w*|due|until|valid|renew\w*|permit|best before|tamat)\b|\u5230\u671f", re.I)


@dataclass(frozen=True)
class Start:
    id: str
    name: str
    about: str
    asked: re.Pattern[str]
    build: Callable[[Given, Source | None, str], Raw]
    fits: Callable[[Source], int]  # 0: not at all. The highest wins
    needs: str = ""


def _named(source: Source, pattern: re.Pattern[str], *kinds: str) -> str:
    return next((c.name for c in source.columns if c.kind in kinds and pattern.search(c.name)), "")


def _label(source: Source) -> str:
    return next((c.name for c in source.columns if c.kind == TEXT), source.columns[0].name if source.columns else "")


def _some(source: Source, *first: str, most: int = 6) -> list[str]:
    """The columns worth showing, those named first."""
    rest = [c.name for c in source.columns if c.kind != LONG]
    return list(dict.fromkeys([c for c in first if c] + rest))[:most]


# -- the starts --------------------------------------------------------------------------------------------------------------------------------


def _fits_low(s: Source) -> int:
    if s.place not in {"Tables", "Warehouse"}:
        return 0
    flag, there, at = _named(s, _LOW, YES), _named(s, _THERE, NUM), _named(s, _AT, NUM)
    return 3 if flag and there else 2 if there and at else 0


def _low(given: Given, s: Source | None, ask: str) -> Raw:
    own: Raw = {}
    if s is None:
        own = {"stock": {"name": "Made-up stock", "made_up": True, "columns": [{"name": "Item", "kind": TEXT}, {"name": "Left", "kind": NUM}, {"name": "Order again at", "kind": NUM}, {"name": "Supplier", "kind": TEXT}], "rows": [["Packing tape", "40", "100", "Supplier one"], ["Box, small", "900", "300", "Supplier two"], ["Stretch film", "12", "40", "Supplier one"], ["Labels", "5000", "1000", "Supplier three"]]}}
        s = data.own("stock", own["stock"])
    flag, there, at, who = _named(s, _LOW, YES), _named(s, _THERE, NUM), _named(s, _AT, NUM), _named(s, _SUPPLIER, TEXT, CHOICE)
    test = {"column": there, "test": "most", "other": at} if there and at and there != at else {"column": flag, "test": "is", "to": True}
    kind = next((c.name for c in s.columns if c.kind == CHOICE), "")
    return {"own": own, "title": "What runs low", "lead": "Everything that is down to the point where we order again, with what is left.", "look": "clear", "parts": [
        {"kind": "figures", "items": [{"label": "To order now", "from": s.key, "how": "count", "where": [test]}, {"label": "Items in the list", "from": s.key, "how": "count"}]},
        {"kind": "list", "title": "Order these", "from": s.key, "columns": _some(s, _label(s), there, at, who), "where": [test], "sort": {"column": there, "down": False} if there else None},
        {"kind": "list", "title": "Everything we keep", "from": s.key, "columns": _some(s, _label(s), there, at, who, kind), "filters": [c for c in (kind, who) if c], "mark": {**test, "word": "Order"}},
    ]}  # fmt: skip


def _fits_price(s: Source) -> int:
    money = [c for c in s.columns if c.kind == MONEY]
    if s.place == "Numbers" or not money or s.first(TEXT) < 0:
        return 0
    return 3 if any(re.search(r"\b(?:price|rate|fee|harga|unit price)\b|\u4ef7", c.name, re.I) for c in money) else 1


_PRICE = re.compile(r"(?P<name>[^\W\d_][\w /&'-]{1,44}?)\s*(?:is|are|at|for|costs?|:|=|-)?\s*(?P<coin>RM|MYR|S\$|SGD|US\$|USD|\$)?\s*(?P<n>\d[\d,]*(?:\.\d{1,2})?)(?![\d%])\s*(?:(?:/|per|a|each|every|an)\s*(?P<per>[a-z]{2,14}))?", re.I)
#: Names, debts and costs: a page never takes them by itself. A person can still ask for them.
_OURS = re.compile(r"overdue|owe|debt|customer|client|cost|spend|salar|wage|profit|margin|late|supplier|deal|lead\b|person|quiet", re.I)
_DROP = re.compile(r"^(?:(?:a|an|the|and|with|our|my|make|me|page|price|prices|calculator|for|of|quote|quotation|where|sales\w*|customers?|is|are|at|from|per)\b\s*)+", re.I)


def prices_in(ask: str) -> tuple[list[list[str]], str]:
    """``dry 42, frozen RM 88 a pallet`` as rows of a price list, and their currency."""
    out, coin = [], ""
    ask = _HOURS.sub(" ", _PHONE.sub(" ", ask))
    for piece in re.split(r"[,;\n]|\band\b", ask.split(":", 1)[-1]):
        m = _PRICE.search(piece.strip())
        if not m:
            continue
        name = _DROP.sub("", m["name"].strip()).strip(" -:")
        if len(name) < 2 or re.search(r"\b(?:phone|tel|call|open|from|until|day|days|week)\b", name, re.I):
            continue
        coin = coin or data_coin(m["coin"] or "")
        out.append([name[:1].upper() + name[1:] + (f", per {m['per'].lower()}" if m["per"] else ""), m["n"].replace(",", "")])
    return out[:40], coin


def data_coin(sign: str) -> str:
    return {"RM": "MYR", "MYR": "MYR", "S$": "SGD", "SGD": "SGD", "US$": "USD", "USD": "USD"}.get(sign.upper(), "")


def _price_source(given: Given, s: Source | None, ask: str) -> tuple[Source, str, str, Raw]:
    """(the list, the column with the price, its currency, what is typed into the page)."""
    typed, coin = prices_in(ask)
    if len(typed) >= 2:
        own = {"prices": {"name": "Prices", "columns": [{"name": "Item", "kind": TEXT}, {"name": "Price", "kind": MONEY if coin else NUM, "coin": coin}], "rows": typed}}
    elif s is None:
        own = {"prices": {"name": "Made-up prices", "made_up": True, "columns": [{"name": "Item", "kind": TEXT}, {"name": "Price", "kind": MONEY, "coin": "MYR"}], "rows": [["Dry storage, per pallet", "40"], ["Cold storage, per pallet", "80"], ["Delivery, per trip", "50"]]}}
    else:
        column = next((c for c in s.columns if c.kind == MONEY and re.search(r"price|rate|fee|harga|\u4ef7", c.name, re.I)), None) or next(c for c in s.columns if c.kind == MONEY)
        return s, column.name, column.coin, {}
    return data.own("prices", own["prices"]), "Price", coin or ("MYR" if s is None and len(typed) < 2 else ""), own


def _quote(given: Given, s: Source | None, ask: str) -> Raw:
    source, price, coin, own = _price_source(given, s, ask)
    return {"own": own, "title": "Price calculator", "lead": "Pick what the customer wants and how many. The total is worked out as you type.", "look": "clear", "parts": [
        {"kind": "calc", "lines": True, "inputs": [
            {"label": "Item", "kind": "row", "from": source.key, "show": _label(source)}, {"label": "How many", "kind": "number", "start": "1", "least": "0"},
            {"label": "Discount", "kind": "number", "unit": "%", "start": "0", "least": "0", "most": "100", "each": False}],
         "results": [{"label": "Line", "sum": f"[Item].[{price}] * [How many]", "each": True, "coin": coin}, {"label": "Before discount", "sum": "sum([Line])", "coin": coin}, {"label": "Total", "sum": "round([Before discount] * (1 - [Discount]%), 2)", "coin": coin}]},
        {"kind": "list", "title": "All prices", "from": source.key, "columns": _some(source, _label(source), price, most=4), "search": True},
    ]}  # fmt: skip


def _prices(given: Given, s: Source | None, ask: str) -> Raw:
    source, price, _coin, own = _price_source(given, s, ask)
    kind = next((c.name for c in source.columns if c.kind == CHOICE), "")
    return {"own": own, "title": "Price list", "lead": "What we offer, and what it costs.", "look": "paper", "parts": [{"kind": "list", "from": source.key, "columns": _some(source, _label(source), price, kind, most=5), "filters": [kind] if kind else [], "search": True}, *_ways(ask)]}


def _lookup(given: Given, s: Source | None, ask: str) -> Raw:
    if s is None:
        return _prices(given, s, ask)
    filters = [c.name for c in s.columns if c.kind == CHOICE][:2]
    return {"title": s.name, "lead": "Search it, or press a heading to sort.", "look": "clear", "parts": [{"kind": "list", "from": s.key, "columns": _some(s, _label(s), most=8), "filters": filters, "search": True}]}


def _fits_month(s: Source) -> int:
    return 3 if s.place == "Numbers" and s.first(MONTH) >= 0 and s.first(MONEY, NUM) >= 0 else 0


def _month(given: Given, s: Source | None, ask: str) -> Raw:
    parts: list[Raw] = []
    top: list[Raw] = []
    own: Raw = {}
    timed = [x for k in given.sources.figures() if (x := given.sources.get(f"figure:{k}")) and _fits_month(x)][:4]
    if not timed:
        own = {"sales": {"name": "Made-up sales", "made_up": True, "columns": [{"name": "Month", "kind": MONTH}, {"name": "Sales", "kind": MONEY, "coin": "MYR"}], "rows": [[f"2026-{m:02d}", str(v)] for m, v in zip(range(5, 12), (90000, 96000, 91000, 104000, 99000, 112000, 118000), strict=True)]}}
        timed = [data.own("sales", own["sales"])]
    for x in timed:
        value = x.columns[x.first(MONEY, NUM)].name
        top.append({"label": x.name.replace(" by month", ""), "from": x.key, "column": value, "how": "last"})
        parts.append({"kind": "chart", "title": x.name, "from": x.key, "label": x.columns[x.first(MONTH)].name, "value": value, "shape": "column" if len(parts) % 2 == 0 else "line"})
    for k in given.sources.figures():
        x = given.sources.get(f"figure:{k}")
        if x and not _fits_month(x) and x.first(TEXT) >= 0 and x.first(MONEY, NUM) >= 0 and len(parts) < 6 and not _OURS.search(x.name):
            parts.append({"kind": "chart", "title": x.name, "from": x.key, "label": x.columns[x.first(TEXT)].name, "value": x.columns[x.first(MONEY, NUM)].name, "shape": "bar"})
    return {"own": own, "title": "The month in figures", "lead": "The last full month, and how it came about.", "look": "bold", "parts": [{"kind": "figures", "items": top[:4]}, *parts]}


def _fits_status(s: Source) -> int:
    choices = [c for c in s.columns if c.kind == CHOICE]
    return 0 if s.place != "Tables" or not choices else 3 if any(_STATE.search(c.name) for c in choices) else 1


def _status(given: Given, s: Source | None, ask: str) -> Raw:
    own: Raw = {}
    if s is None:
        own = {"jobs": {"name": "Made-up jobs", "made_up": True, "columns": [{"name": "Job", "kind": TEXT}, {"name": "State", "kind": CHOICE}, {"name": "Customer", "kind": TEXT}], "rows": [["Pack pallet 1", "Doing", "Customer A"], ["Deliver boxes", "To do", "Customer B"], ["Repair the ramp", "Done", "Our own"], ["Count bay 2", "To do", "Our own"]]}}
        s = data.own("jobs", own["jobs"])
    state = _named(s, _STATE, CHOICE) or next(c.name for c in s.columns if c.kind == CHOICE)
    held = list(dict.fromkeys(v for v in s.values(s.column(state)) if v))[:4]
    return {"own": own, "title": f"{s.name if not own else 'Jobs'}: where things stand", "lead": "Press a state to see only those.", "look": "clear", "parts": [
        {"kind": "figures", "items": [{"label": v, "from": s.key, "how": "count", "where": [{"column": state, "test": "is", "to": v}]} for v in held]},
        {"kind": "list", "from": s.key, "columns": _some(s, _label(s), state, most=7), "filters": [state], "search": True},
    ]}  # fmt: skip


def _fits_dates(s: Source) -> int:
    return 0 if s.place != "Tables" else 3 if _named(s, _ENDS, DATE) else 0


def _dates(given: Given, s: Source | None, ask: str) -> Raw:
    if s is None:
        own = {"papers": {"name": "Made-up papers", "made_up": True, "columns": [{"name": "What", "kind": TEXT}, {"name": "Ends on", "kind": DATE}], "rows": [["Shop licence", "2027-01-15"], ["Van insurance", "2027-03-01"], ["Fire certificate", "2026-12-01"]]}}
        s = data.own("papers", own["papers"])
    else:
        own = {}
    at = _named(s, _ENDS, DATE) or next(c.name for c in s.columns if c.kind == DATE)
    soon = {"column": at, "test": "within", "to": "30"}
    return {"own": own, "title": "What runs out soon", "lead": "What ends in the next 30 days, and what is past its day already.", "look": "clear", "parts": [
        {"kind": "figures", "items": [{"label": "In the next 30 days", "from": s.key, "how": "count", "where": [soon]}, {"label": "Past its day", "from": s.key, "how": "count", "where": [{"column": at, "test": "past"}]}]},
        {"kind": "list", "title": "Next to end", "from": s.key, "columns": _some(s, _label(s), at), "where": [{"column": at, "test": "filled"}], "sort": {"column": at, "down": False}, "mark": {**soon, "word": "Soon"}, "filters": [c.name for c in s.columns if c.kind == CHOICE][:1]},
    ]}  # fmt: skip


def _how(given: Given, s: Source | None, ask: str) -> Raw:
    steps = [clean(re.sub(r"^\s*(?:\d+[.)]|[-*\u2022])\s*", "", x), 300) for x in re.split(r"\n+|(?<=[.!?])\s+(?=\d+[.)])|;\s*|\bthen\b,?\s*", ask.split(":", 1)[1] if ":" in ask else "") if x.strip()]
    items = [{"title": (t := x.partition(". "))[0][:88].rstrip(".")[:1].upper() + t[0][:88].rstrip(".")[1:], "text": t[2]} for x in steps if len(x) > 2]
    if len(items) < 2:
        items = [{"title": "Write the first step here", "text": "One thing to do, and how to know that it is done."}, {"title": "Write the second step here", "text": ""}, {"title": "Write what to do when something is wrong", "text": "Say who to ask."}]
    topic = re.search(r"\bhow (?:we|to|do we)\s+([^:.\n]{3,60})", ask, re.I)
    return {"title": f"How we {topic[1].strip()}" if topic else "How we do it", "lead": "The same way every time, for whoever does it today.", "look": "paper", "parts": [{"kind": "steps", "items": items}, *_ways(ask)]}


_PHONE = re.compile(r"(?<![\w.])\+?\d[\d ()-]{6,18}\d(?![\w])")
_MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_DAY = r"(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*"
_HOURS = re.compile(rf"\b(?:{_DAY}(?:\s*(?:-|to|until|and|,)\s*{_DAY})*|daily|every ?day|weekdays|weekends)\b[ ,:]*(?:from\s+)?(?:closed|\d{{1,2}}(?:[:.]\d\d)?\s*(?:am|pm)?\s*(?:-|to|until)\s*\d{{1,2}}(?:[:.]\d\d)?\s*(?:am|pm)?)", re.I)
_PLACE = re.compile(r"\b(?:address|we are at|find us at|located at|alamat)\s*(?:is|:)?\s*([^\n;]{6,140})", re.I)


def contact_in(ask: str) -> list[Raw]:
    """Phone numbers, addresses and opening hours that stand in a sentence, as they stand there."""
    out: list[Raw] = [{"kind": "hours", "value": clean(m[0], 120)} for m in _HOURS.finditer(ask)][:7]
    rest = _HOURS.sub(" ", ask)
    out = [{"kind": "phone", "value": m[0].strip()} for m in _PHONE.finditer(rest)][:4] + [{"kind": "mail", "value": m[0]} for m in _MAIL.finditer(rest)][:4] + out
    return out + [{"kind": "place", "value": clean(re.split(r",?\s+(?:phone|tel|email|open)\b", m[1], maxsplit=1, flags=re.I)[0], 140).rstrip(" .")} for m in _PLACE.finditer(rest)][:2]


def _ways(ask: str) -> list[Raw]:
    found = contact_in(ask)
    return [{"kind": "contact", "title": "Ask us", "items": found}] if found else []


def _contact(given: Given, s: Source | None, ask: str) -> Raw:
    found = contact_in(ask)
    name = given.names.split("\n")[0].strip()
    return {"title": name or "How to reach us", "lead": "How to reach us, and when we are there.", "look": "bold", "parts": [{"kind": "contact", "title": "", "items": found}] if found else [{"kind": "text", "paras": ["Say how people can reach you: a phone number, an email address, where you are and when you are open. Write it in the box on the right."]}]}


def _gallery(given: Given, s: Source | None, ask: str) -> Raw:
    parts: list[Raw] = [{"kind": "gallery", "pictures": [{"file": k, "words": v} for k, v in given.pictures.items()]}] if given.pictures else [{"kind": "text", "paras": ["Add your pictures and they come here, with their names under them."]}]
    return {"title": "Our work in pictures", "lead": "", "look": "paper", "parts": [*parts, *_ways(ask)]}


def _pack(given: Given, s: Source | None, ask: str) -> Raw:
    return {"title": "How many pallets", "lead": "From pieces to boxes to pallets, always rounded up to whole ones.", "look": "clear", "parts": [
        {"kind": "calc", "inputs": [{"label": "Pieces", "kind": "number", "least": "0", "note": "How many the customer wants"}, {"label": "Pieces in a box", "kind": "number", "least": "1"}, {"label": "Boxes on a pallet", "kind": "number", "least": "1"}],
         "results": [{"label": "Boxes", "sum": "roundup([Pieces] / [Pieces in a box])", "places": 0}, {"label": "Pieces in the last box", "sum": "[Pieces] - [Pieces in a box] * rounddown([Pieces] / [Pieces in a box])", "places": 0}, {"label": "Pallets", "sum": "roundup([Boxes] / [Boxes on a pallet])", "places": 0}]},
    ]}  # fmt: skip


def _warehouse(given: Given, s: Source | None, ask: str) -> Raw:
    return {"title": "Our warehouse today", "lead": "Every shelf, seen from the front.", "look": "clear", "parts": [{"kind": "warehouse"}]}


def _no(_s: Source) -> int:
    return 0


STARTS: tuple[Start, ...] = (
    Start("low", "What runs low", "What is down to the point where you order again. For whoever buys", re.compile(r"run(?:s|ning)? (?:low|out of stock)|low stock|re-?order|out of stock|order again|habis stok|\u7f3a\u8d27|\u8865\u8d27", re.I), _low, _fits_low, "A table with what is there and when to order again"),
    Start("quote", "Price calculator", "Pick items and pieces, take off a discount, copy the total", re.compile(r"calculat|quot(?:e|ation)|work out (?:a |the )?price|kira|kalkulator|\u8ba1\u7b97|\u62a5\u4ef7", re.I), _quote, _fits_price, "A table with prices, or type them in your sentence"),
    Start("prices", "Price list", "All prices to search through, good on a phone", re.compile(r"price ?list|prices?\b|rates\b|senarai harga|\u4ef7\u683c", re.I), _prices, _fits_price, "A table with prices, or type them in your sentence"),
    Start("month", "The month in figures", "The last full month, with a chart of how it came about", re.compile(r"\bmonth|sales|figures|numbers|dashboard|report|how (?:are|is) (?:we|the business)|bulan|\u9500\u552e|\u6708\u62a5", re.I), _month, _fits_month, "The figures of the Numbers page"),
    Start("status", "Where things stand", "How many are in each state, and the list to press through", re.compile(r"\bstat(?:us|e)|where (?:do |are )?(?:the )?(?:things|jobs|orders)|how far\b|progress|tracker|board\b|\u8fdb\u5ea6|\u72b6\u6001", re.I), _status, _fits_status, "A table with a column of choices"),
    Start("dates", "What runs out soon", "Permits, contracts and papers before they end", re.compile(r"expir|runs? out|permit|licen[cs]e|contract|insurance|renew|due|best before|tamat|\u5230\u671f", re.I), _dates, _fits_dates, "A table with a date"),
    Start("how", "How we do it", "Steps with numbers, for new people and for a bad day", re.compile(r"\bhow (?:we|to|do we)\b|steps?\b|guide|instruction|procedure|checklist|training|cara\b|\u6b65\u9aa4|\u6d41\u7a0b", re.I), _how, _no),
    Start("contact", "Contact and opening hours", "Phone, email, address and hours on one clear page", re.compile(r"contact|opening hours|reach us|phone|address|hubungi|\u8054\u7cfb|\u8425\u4e1a\u65f6\u95f4", re.I), _contact, _no),
    Start("pictures", "Pictures of your work", "Your photos, large, with a line under each", re.compile(r"picture|photo|gallery|catalog|portfolio|gambar|\u56fe\u7247|\u7167\u7247", re.I), _gallery, _no, "Your own pictures"),
    Start("pack", "How many pallets", "Pieces to boxes to pallets, always whole ones", re.compile(r"pallet|how many box|cartons?\b|packing|\u6258\u76d8", re.I), _pack, _no),
    Start("warehouse", "The warehouse in a picture", "Every shelf from the front, with what runs low", re.compile(r"warehouse|shel(?:f|ves)|racks?\b|gudang|\u4ed3\u5e93", re.I), _warehouse, _no, "The warehouse of this copy"),
)  # fmt: skip


def offered() -> list[dict[str, str]]:
    return [{"id": s.id, "name": s.name, "about": s.about, "needs": s.needs} for s in STARTS if s.id != "warehouse" or data.spots()]


def choose(ask: str, sources: Iterable[Source]) -> tuple[Start, Source | None]:
    """The start a sentence means, and the table that fits it best. A list to search is what stays when nothing is meant."""
    sources = list(sources)
    found = [s for s in STARTS if s.asked.search(ask) and (s.id != "warehouse" or data.spots())]
    if not found and len(prices_in(ask)[0]) >= 2:
        found = [next(s for s in STARTS if s.id == "prices")]
    low = ask.casefold()
    if found and found[0].id in {"quote", "prices"} and len(prices_in(ask)[0]) >= 2:
        return found[0], None
    for n, s in enumerate(found):
        best = _best(s, sources, low)
        if best or (s.fits is _no and n == 0):
            return s, best
    if found:  # nothing here fits the data: one that needs none, or the first with made-up lines
        return next((s for s in found if s.fits is _no and s.id != "pack"), found[0]), None
    named = [x for x in sources if x.name.casefold() in low]
    return LOOKUP, (named or sources or [None])[0]


def _best(start: Start, sources: Iterable[Source], low: str) -> Source | None:
    scored = [(start.fits(x) + 4 * (x.name.casefold() in low) * (start.fits(x) > 0), -n, x) for n, x in enumerate(sources)]
    top = max(scored, key=lambda t: t[:2], default=None)
    return top[2] if top and top[0] > 0 else None


LOOKUP = Start("lookup", "A list to look things up", "Any table, to search and filter", re.compile(r"(?!)"), _lookup, lambda s: 1)


# -- changes in plain words, without a model -----------------------------------------------------------------------------------------------------------

UNDERSTOOD = 'Without a connected AI model Netie understands plain orders for one thing at a time: "make the chart a list", "add our opening hours: Mon-Fri 9-6", "take out the steps", "call it Prices for 2027", "sort by price", "without the column Worth", "move the chart to the top", "make it bold".'
_WHICH = {
    "chart": r"charts?|graphs?|bars?|diagram", "list": r"lists?|tables?", "figures": r"(?:key )?figures|numbers", "calc": r"calculators?", "text": r"texts?|words|paragraphs?", "steps": r"steps", "contact": r"contacts?(?: lines?| part)?|phone|opening hours|hours",
    "gallery": r"pictures|photos|gallery", "warehouse": r"warehouse|shelves",
}  # fmt: skip


def which(ask: str, parts: list[Raw]) -> Raw | None:
    """The part a sentence speaks of: by its heading first, then by its kind."""
    low = ask.casefold()
    for b in sorted(parts, key=lambda b: -len(b["title"])):
        if b["title"] and b["title"].casefold() in low:
            return b
    hits = [(m.start(), k) for k, p in _WHICH.items() if (m := re.search(rf"\b(?:{p})\b", low))]
    for _, kind in sorted(hits):
        if one := next((b for b in parts if b["kind"] == kind), None):
            return one
    return None


def change(spec: Mapping[str, Any], ask: str, given: Given) -> tuple[dict[str, Any], str] | None:
    """(the plan with that one change, what was done), or None when these rules do not know the order."""
    new = copy.deepcopy(dict(spec))
    parts: list[Raw] = new["parts"]
    low = ask.casefold().strip()

    def swap(old: Raw, raw: Raw) -> Raw:
        made = part({**raw, "id": old["id"]}, given, {b["id"] for b in parts if b is not old})
        parts[parts.index(old)] = made
        return made

    if m := re.search(r"\b(?:call it|(?:change|set) the title to|title(?: is|:)|rename (?:it|the page) (?:to )?)\s*[\"']?(.{2,80}?)[\"']?\s*$", ask, re.I):
        new["title"] = words(m[1], 80, given)
        return new, f'The title is "{new["title"]}" now.'
    if m := re.search(rf"\b(?:make it|look|style)\b.*\b({'|'.join(LOOKS)})\b", low):
        new["look"] = m[1]
        return new, f"The look is {m[1]} now."
    if new.get("own") and (m := re.search(r"(?P<n>\d[\d,]*(?:\.\d+)?)\s*(?:RM|MYR|now|please|\.)*\s*$", ask, re.I)):
        for one in new["own"].values():
            at = next((i for i, c in enumerate(one["columns"]) if c["kind"] in FIGURES), -1)
            row = max((r for r in one["rows"] if r[0] and str(r[0]).split(",")[0].casefold() in low), key=lambda r: len(str(r[0])), default=None)
            if at >= 0 and row:
                row[at] = m["n"].replace(",", "")
                given.sources = data.Sources(given.sources.view, new["own"])
                return new, f"{row[0]} is {m['n']} now."
    found = contact_in(ask)
    if found and re.search(r"\badd|\bput|with our|\bshow", low):
        old = next((b for b in parts if b["kind"] == "contact"), None)
        if old:
            swap(old, {**old, "items": [*old["items"], *(f for f in found if f["value"] not in {i["value"] for i in old["items"]})]})
        else:
            parts.append(part({"kind": "contact", "title": "Opening hours" if all(f["kind"] == "hours" for f in found) else "Ask us", "items": found}, given, {b["id"] for b in parts}))
        return new, "Added: " + ", ".join(f["value"] for f in found) + "."
    one = which(ask, parts)
    if m := re.search(r"\b(?:add|with) (?:the |a )?column ([\w /()%.-]{2,60})$", ask, re.I) or re.search(r"\b(?:add|show) (?:the )?([\w /()%.-]{2,60}?) column\b", ask, re.I):
        old = one if one and one["kind"] == "list" else next((b for b in parts if b["kind"] == "list"), None)
        if old:
            swap(old, {**old, "columns": [*old["columns"], m[1].strip()]})
            return new, f"The list shows {m[1].strip()} too."
    if m := re.search(r"\b(?:without|remove|hide|take out|drop) (?:the )?column ([\w /()%.-]{2,60})$", ask, re.I) or re.search(r"\b(?:remove|hide|drop|take out) (?:the )?([\w /()%.-]{2,60}?) column\b", ask, re.I):
        for old in [b for b in parts if b["kind"] == "list"]:
            keep = [c for c in old["columns"] if c.casefold() != m[1].strip().casefold()]
            if keep and len(keep) < len(old["columns"]):
                swap(old, {**old, "columns": keep})
                return new, f"The list is without {m[1].strip()} now."
    if m := re.search(r"\bsort(?:ed)? (?:it |the list )?by (?:the )?([\w /()%.-]{2,60}?)(,? (?:largest|highest|newest|most) first|,? down(?:wards)?|,? descending)?$", ask, re.I):
        old = one if one and one["kind"] == "list" else next((b for b in parts if b["kind"] == "list"), None)
        if old:
            swap(old, {**old, "sort": {"column": m[1].strip(), "down": bool(m[2])}})
            return new, f"The list is sorted by {m[1].strip()}."
    if one is None:
        return None
    name = label_of(one)
    if re.search(r"\b(?:remove|delete|take out|take away|drop|without|no more)\b", low):
        if len(parts) == 1:
            raise Refused("This is the only part of the page, so it stays")
        parts.remove(one)
        return new, f"Taken out: {name}."
    if re.search(r"\b(?:move|put)\b", low) and (m := re.search(r"\b(top|first|up|down|bottom|end|last)\b", low)):
        at = parts.index(one)
        parts.remove(one)
        to = {"top": 0, "first": 0, "up": max(0, at - 1), "down": at + 1}.get(m[1], len(parts))
        parts.insert(min(to, len(parts)), one)
        return new, f"Moved: {name}."
    if one["kind"] == "chart":
        if re.search(r"\b(?:a|as|into a|to a) (?:list|table)\b", low):
            source = given.sources.get(one["from"])
            timed = source is not None and source.columns[source.column(one["label"])].kind in {MONTH, DATE}
            made = swap(one, {"kind": "list", "title": one["title"], "note": one["note"], "from": one["from"], "columns": [one["label"], *([one["value"]] if one.get("value") else [])], "where": one["where"], "sort": {"column": one["label"] if timed or not one.get("value") else one["value"], "down": True}})
            return new, f"{name[:1].upper()}{name[1:]} is a {NAMES[made['kind']]} now."
        if m := re.search(r"\b(line|column|bar)s?\b(?! chart is)", low):
            made = swap(one, {**one, "shape": m[1]})
            return new, f"{name[:1].upper()}{name[1:]} is drawn with {'a line' if made['shape'] == 'line' else 'standing bars' if made['shape'] == 'column' else 'lying bars'} now."
    if one["kind"] == "list" and re.search(r"\b(?:a|as|into a|to a) (?:chart|graph)\b", low):
        source = given.sources.get(one["from"])
        if source and (value := next((c for c in one["columns"] if source.columns[source.column(c)].kind in FIGURES), "")):
            label = next(c for c in one["columns"] if source.columns[source.column(c)].kind not in FIGURES)
            swap(one, {"kind": "chart", "title": one["title"], "note": one["note"], "from": one["from"], "label": label, "value": value, "where": one["where"]})
            return new, f"{name[:1].upper()}{name[1:]} is a chart now."
    return None


assert set(_WHICH) == set(KINDS)
