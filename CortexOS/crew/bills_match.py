"""Orders, deliveries and supplier invoices held against each other. Exact decimals, fixed rules, no model.

A line of an invoice is put to a line of an order by the item code on the order it names. Without a code on the invoice it is the
order and exactly the same description. Anything weaker is a suggestion: it is shown, a person says "the same", and until then
the line counts as not checked. The money of one ringgit is counted once, whichever ways it is wrong:

1. an invoice that came twice counts whole, and nothing else is said of it;
2. so does a line that was never ordered;
3. what was billed above what came, or above what was ordered, counts at the billed price;
4. a price that is too high counts for the rest of the quantity;
5. a wrong sum counts only by what the total says above its own lines.

**Proven, or to look at.** Wrongly accusing an honest supplier is worse than showing a finding as open. So a finding is in the money
(``risk``) only when the papers here prove it. When something else may explain it (a paper that is missing here, a supplier who is not
named, a picture that was not clear, a number that reads two ways), it is ``look``: shown with its amount and the reason (``why``),
outside the total and outside every message until a person takes it in. When a part is proven and a part is not, they are two findings.

Credit notes are taken off what they belong to. Currencies are never added together: what is in two currencies is two findings.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Any

from CortexOS.crew import bills_lines as bl

CENT, ZERO = Decimal("0.01"), Decimal(0)
#: What can be wrong, in the order it is shown, and whether its money is at stake.
KINDS: dict[str, tuple[str, bool]] = {
    "twice": ("Billed twice", True), "over_delivered": ("Billed more than came", True), "over_ordered": ("Billed more than ordered", True), "price": ("Price higher than ordered", True), "not_ordered": ("Billed, never ordered", True), "sum": ("Sum on the invoice is wrong", True),
    "unmatched": ("Could not be matched", False), "differs": ("Currency or unit differs", False), "credit": ("Credit note to use", False), "not_billed": ("Came, not billed yet", False),
}  # fmt: skip
DO_THIS = {
    "twice": "Pay one of them and ask the supplier to cancel the other.", "over_delivered": "Pay for what came. Ask for a credit note, or for the missing goods.", "over_ordered": "Ask who agreed to more than the order, or ask for a credit note.", "price": "Ask for a credit note down to the ordered price, or for the paper that says the price changed.",
    "not_ordered": "Ask who ordered it before it is paid.", "sum": "Ask for a corrected invoice.", "unmatched": "Say what it belongs to, or add the missing order.", "differs": "Compare these by hand.", "credit": "Take it off the next payment to this supplier.", "not_billed": "Expect an invoice. Nothing to pay yet.",
}  # fmt: skip
SIGN = {"MYR": "RM", "SGD": "S$", "USD": "US$"}
_TAXES = (5, 6, 8, 9, 10, 13)  # rates that an amount may hold without a word that says so
MOST_SHOWN = 40  # pieces of evidence under one finding; the Excel has all lines


def money(value: Decimal, currency: str) -> str:
    return f"{SIGN.get(currency, currency)} {value.quantize(CENT, ROUND_HALF_UP):,.2f}".strip()


def count(value: Decimal, unit: str = "") -> str:
    return f"{Decimal(bl.plain(value)):,f}" + (f" {unit}" if unit else "")


def _price(value: Decimal) -> str:
    """At least cents, and more places when the price has them."""
    text = f"{Decimal(bl.plain(value)):,f}"
    whole, _, part = text.partition(".")
    return f"{whole}.{part[:6]:0<2}"


@dataclass
class Bill:
    key: str
    doc: bl.Doc
    no: str
    supplier: str
    date: str
    currency: str
    lines: list[bl.Line] = field(default_factory=list)
    credit: bool = False
    out: bool = False  # came twice: not counted again
    twice: bool = False  # left out because a finding says it came twice, so what is to pay still starts from it
    doubt: str = ""  # why nothing on it can be proven yet
    told: str = ""  # what to know about who sent it
    cut: Decimal = ZERO  # the share that a discount under its lines takes off every one of them
    split: bool = False  # another file has lines of its own under the same number

    @property
    def called(self) -> str:
        return f"{'Credit note' if self.credit else 'Invoice'} {self.no}" if self.no else f"The {'credit note' if self.credit else 'invoice'} without a number in {self.doc['name']}"

    def money_of(self, line: Mapping[str, Any]) -> str:
        return line.get("currency") or self.currency

    def sum(self) -> Decimal | None:
        """The lines together, or nothing when one has no amount or they are in two currencies."""
        got = [amount(x) for x in self.lines]
        if not got or len({self.money_of(x) for x in self.lines}) > 1:
            return None
        return sum((g for g in got if g is not None), ZERO) if all(g is not None for g in got) else None

    def whole(self) -> dict[str, Decimal]:
        """What it asks for, by currency: its total, and without one its lines."""
        total, mine = bl.decimal(self.doc["total"]) if not self.doc["list"] else None, {self.money_of(x) for x in self.lines}
        if total is not None and len(mine) < 2 and (self.doc.get("total_currency") or self.currency) in (mine or {self.currency}):
            return {self.currency if not mine else mine.pop(): total}
        return _by_currency((self.money_of(x), amount(x)) for x in self.lines)


@dataclass
class Group:
    """One item of one order, with everything that says something about it."""

    po: str
    item: str
    key: str = ""  # the order, and its supplier when two suppliers have an order of that number
    ordered: Decimal | None = None  # nothing when the order gives no quantity
    ordered_most: Decimal | None = None  # when two papers of this order differ, what both together would be
    orders: list[tuple[bl.Doc, bl.Line]] = field(default_factory=list)
    came: list[tuple[bl.Doc, bl.Line]] = field(default_factory=list)
    billed: list[tuple[Bill, bl.Line]] = field(default_factory=list)


def number(line: Mapping[str, Any], name: str) -> Decimal | None:
    return bl.decimal(line.get(name))


def amount(line: Mapping[str, Any]) -> Decimal | None:
    """What the line asks for."""
    for f in ("amount", "gross"):
        if (got := number(line, f)) is not None:
            return got
    qty, unit = number(line, "qty"), reckon(line).unit
    return (qty * unit).quantize(CENT, ROUND_HALF_UP) if qty is not None and unit is not None else None


@dataclass(frozen=True)
class Reckoned:
    """One line worked out again from its quantity, its price, its discount and its tax."""

    unit: Decimal | None  # what one costs before tax, with the discount taken off
    right: Decimal | None = None  # what the line should say, when it says something else
    over: Decimal = ZERO  # how much more it says; below 0 when it says less
    why: str = ""  # what else may explain that


def reckon(line: Mapping[str, Any]) -> Reckoned:
    """Tax may stand in the amount or not, and a discount may be a share, an amount or an amount for one. What fits any of these is right."""
    return _reckon(*(line.get(f) for f in _RECKONS))


_RECKONS = ("qty", "price", "amount", "gross", "discount", "tax", "tax_rate", "by")


@lru_cache(maxsize=200_000)
def _reckon(*cells: Any) -> Reckoned:
    line = {k: v for k, v in zip(_RECKONS, cells, strict=True) if v is not None}
    qty, price, tax, rate = (number(line, f) for f in ("qty", "price", "tax", "tax_rate"))
    said = number(line, "amount")
    if said is None:
        said = number(line, "gross")
    share = (100 + rate) / 100 if rate is not None and rate > 0 else None
    if qty is None or price is None:
        if not qty or said is None:
            return Reckoned(price)
        least = min([said, *([said - tax] if tax else []), *([said / share] if share else [])], key=abs)
        return Reckoned(least / qty)
    by = int(line.get("by") or 1)
    full, off = qty * price / by, str(line.get("discount") or "")
    cut = abs(bl.decimal(off.rstrip("%")) or ZERO)
    if not cut:
        bases = [full]
        if said is not None and by == 1 and not off and (by := _by_the(line)):
            bases = [full / by]
    elif off.endswith("%"):
        bases = [full * (100 - cut) / 100]
    else:
        bases = sorted({b for b in (full - cut, qty * (price - cut), full * (100 - cut) / 100) if b > 0 or full <= 0} or {full})
    unit = lambda base: base / qty if qty else price  # noqa: E731
    if said is None:
        return Reckoned(unit(bases[0]))
    allowed = [(b, a) for b in bases for a in (b, *([b + tax] if tax is not None else []), *([b * share] if share else []))]
    for base, a in allowed:
        if abs(said - a) < CENT:
            return Reckoned(unit(base))
    top = max(allowed, key=lambda x: x[1])
    if said >= top[1]:
        return Reckoned(unit(bases[-1]), top[1], said - top[1], _explained(line, said, top[1], qty, price, share is not None or tax is not None))
    low = min(allowed, key=lambda x: x[1])
    if said <= low[1]:  # they ask for less than their own price says, so the price is what they ask for
        return Reckoned(said / qty if qty else price, low[1], said - low[1])
    return Reckoned(unit(low[0]), low[1], said - low[1], "It is not clear how the discount or the tax is meant.")


def _explained(line: Mapping[str, Any], said: Decimal, right: Decimal, qty: Decimal, price: Decimal, taxed: bool) -> str:
    """An honest reason why an amount may be above quantity times price."""
    if not taxed and (rate := next((r for r in _TAXES if abs(said - right * (100 + r) / 100) <= Decimal("0.02")), 0)):
        return f"That is exactly {rate}% more, so it may be tax."
    places = max(2, len(bl.plain(price).partition(".")[2]))
    if qty and not line.get("discount") and abs(said - right) / abs(qty) <= Decimal(5).scaleb(-places - 1):
        return "The price may be rounded on the paper, and the amount worked out with the full one."
    return ""


def paid_price(line: Mapping[str, Any]) -> Decimal | None:
    """What one unit really costs on this line, before tax."""
    return reckon(line).unit


def _by_the(line: Mapping[str, Any]) -> int:
    """100 or 1000 when the unit price is for that many: the amount shows it."""
    if line.get("by"):
        return int(line["by"])
    qty, price, whole = number(line, "qty"), number(line, "price"), number(line, "amount")
    if not qty or not price or not whole:
        return 0
    return next((n for n in (100, 1000) if abs(qty * price / n - whole) < CENT), 0)


@dataclass(frozen=True)
class Link:
    """Where a line belongs: the item of the order, or why it could not be put to one and what it may be."""

    group: Group | None
    how: str = ""
    may: Sequence[Group] = ()
    doubt: str = ""


# -- putting lines to orders ---------------------------------------------------------------------

UNCLEAR = "The picture is not clear there, so look at the paper first."
TWO_WAYS = "A number in it can be read as a decimal or as a thousand."
#: Words of a charge that is no goods, by what it is for. The second is looked for in the words of an order, where "delivery date" says nothing.
_CHARGES = {
    "freight": (re.compile(r"freight|transport|delivery|shipping|courier|postage|pengangkutan|penghantaran|运费", re.I), re.compile(r"freight|transport(?:ation)?(?:charge|cost|fee)|delivery(?:charge|cost|fee)|shipping(?:charge|cost|fee)|courier|运费")),
    "handling": (re.compile(r"handling|手续费", re.I), re.compile(r"handling|手续费")),
    "insurance": (re.compile(r"insurance|insurans|保险", re.I), re.compile(r"insurance|insurans|保险")),
    "packing": (re.compile(r"\bpacking|\bpackaging|包装费", re.I), re.compile(r"pack(?:ing|aging)(?:charge|cost|fee)|包装费")),
}
#: what may stand beside such a word when the line is the charge itself. "Transport belt" is goods
_BESIDE = frozenset("charge charges cost costs fee fees caj kos to from our your the and of by for per trip trips lorry van truck tail lift factory site store warehouse office local agreed order kilang ke tapak lori sehala one way return".split())


def is_charge(name: str) -> bool:
    """"Transport to factory" and "Delivery charge": a thing nobody writes on a delivery note."""
    said = re.findall(r"[a-z]+|[\u4e00-\u9fff]+", name.lower())
    left = [w for w in said if w not in _BESIDE and not any(rx.fullmatch(w) or rx.fullmatch(w.removesuffix("ation")) for rx, _ in _CHARGES.values())]
    return bool(said) and not left and any(rx.search(name) for rx, _ in _CHARGES.values())


_CREDIT_NO = re.compile(r"(?:cn|crn|cr|nk)[-/ ]?\d|credit", re.I)


def _charge(label: str) -> str:
    return next((k for k, (find, _) in _CHARGES.items() if find.search(label)), "") or "=" + bl.what_key(label)


class Match:
    def __init__(self, docs: Sequence[bl.Doc], settings: Mapping[str, Any]) -> None:
        self.docs, self.home = list(docs), str(settings.get("home") or "MYR")
        self.tolerance = bl.decimal(settings.get("tolerance")) or ZERO
        self.same: Mapping[str, str] = settings.get("same") or {}
        self.findings: list[dict[str, Any]] = []
        self.counted_once: list[str] = []
        self.repeats: list[str] = []
        self.groups: dict[tuple[str, str], Group] = {}
        self.loose: list[tuple[bl.Doc, bl.Line]] = []
        self.linked: dict[str, tuple[str, str]] = {}  # line id -> group
        self.doubts: dict[str, str] = {}  # line id -> why it is not sure that the line belongs there
        self.again: dict[str, str] = {}  # line id -> what is known of a row that stands there twice
        self._orders()
        self.has_orders = bool(self.groups)
        self._codes_in_words()
        self.known = self._suppliers()
        self._came()
        self.has_came = any(d["kind"] == bl.DELIVERY and d["lines"] for d in self.docs)
        self.bills = self._bills()

    def _repeat(self, doc: bl.Doc, line: Mapping[str, Any]) -> None:
        if line.get("again"):
            self.repeats.append(f"{doc['name']}: rows {line['again']} and {line['row']} are exactly the same. Both were counted.")
            self.again[line["id"]] = f"Rows {line['again']} and {line['row']} of {doc['name']} are exactly the same. Both were counted."

    # orders

    def _orders(self) -> None:
        self.by_po: dict[str, dict[str, Group]] = defaultdict(dict)
        self.by_item: dict[str, list[Group]] = defaultdict(list)
        self.by_what: dict[tuple[str, str], list[Group]] = defaultdict(list)
        self.by_alt: dict[tuple[str, str], list[Group]] = defaultdict(list)
        self.loose_codes: dict[str, list[Group]] = defaultdict(list)
        self.called: dict[str, str] = {}
        self.prices: dict[str, list[tuple[bl.Doc, bl.Line]]] = defaultdict(list)
        self.sides: dict[str, dict[str, str]] = defaultdict(dict)  # the number of an order -> supplier -> the order
        self.order_docs: dict[str, dict[str, bl.Doc]] = defaultdict(dict)
        self.order_from: dict[str, str] = {}
        for doc, line in bl.lines_of(self.docs, bl.PRICES):
            if line.get("item"):
                self.prices[bl.code_key(line["item"])].append((doc, line))
        rows = []
        for doc, line in bl.lines_of(self.docs, bl.ORDER):
            po, supplier = line.get("po") or doc["number"] or doc["po"], line.get("supplier") or doc["supplier"]
            rows.append((doc, line, po, supplier))
            self.sides[po_key(po)].setdefault(bl.name_key(supplier) if supplier else "", "")
        for number_, sides in self.sides.items():  # two suppliers may each have an order of one number, as when every site counts for itself
            many = len([s for s in sides if s]) > 1 and number_ != ""
            for s in sides:
                sides[s] = f"{number_}~{s}" if many and s else number_
        found: dict[tuple[str, str], dict[str, list[tuple[bl.Doc, bl.Line]]]] = defaultdict(lambda: defaultdict(list))
        for doc, line, po, supplier in rows:
            key, item = self.sides[po_key(po)][bl.name_key(supplier) if supplier else ""], item_of(line)
            self._repeat(doc, line)
            self.called.setdefault(key, po)
            self.order_docs[key][doc["id"]] = doc
            if supplier:
                self.order_from.setdefault(key, supplier)
            if (key, item) not in self.groups:
                group = self.groups[(key, item)] = Group(po, item, key)
                self.by_po[key][item] = group
                self.by_item[item].append(group)
                if line.get("item"):
                    self.loose_codes[bl.squeeze(line["item"])].append(group)
                if line.get("what"):
                    self.by_what[(key, bl.what_key(line["what"]))].append(group)
                if line.get("alt"):
                    self.by_alt[(key, bl.code_key(line["alt"]))].append(group)
            found[(key, item)][doc["id"] if po else ""].append((doc, line))
        for (key, item), versions in found.items():
            self._versions(self.groups[(key, item)], list(versions.values()))

    def _versions(self, group: Group, versions: list[list[tuple[bl.Doc, bl.Line]]]) -> None:
        """One order may stand in several files. When they agree it is one order. When they do not, the higher figure counts until a person says which is right."""
        def qty(rows: Sequence[tuple[bl.Doc, bl.Line]]) -> Decimal | None:
            got = [number(x, "qty") for _, x in rows]
            return None if any(q is None for q in got) else sum((q for q in got if q is not None), ZERO)

        group.orders, sums = versions[0], [qty(v) for v in versions]
        group.ordered = group.ordered_most = None if any(q is None for q in sums) else max(q for q in sums if q is not None)
        if len(versions) == 1:
            return
        alike = lambda rows: sorted((str(number(x, "qty")), str(number(x, "price"))) for _, x in rows)  # noqa: E731
        other = next((v for v in versions[1:] if alike(v) != alike(versions[0])), None)
        if other is None:
            self.counted_once.append(f"{group.po}: {name_of(group.orders[0][1])} stands in {versions[0][0][0]['name']} and in {versions[1][0][0]['name']}. It was counted once.")
            return
        dearest = lambda rows: max((p for _, x in rows if (p := paid_price(x)) is not None), default=ZERO)  # noqa: E731
        group.orders = max(versions, key=dearest)
        if group.ordered is not None:
            group.ordered_most = sum((q for q in sums if q is not None), ZERO)
        first = versions[0][0]
        self._find("unmatched", (group.key, group.item, "two orders"), f"{group.po}: {name_of(first[1])} stands in {first[0]['name']} and in {other[0][0]['name']} with different figures. The higher ones count until you say which is right.", orders=[*versions[0], *other], po=group.po, line=first[1])

    def _suppliers(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for doc, line in bl.lines_of(self.docs, bl.ORDER, bl.DELIVERY):
            if name := line.get("supplier") or doc["supplier"]:
                out.setdefault(bl.name_key(name), name)
        return {k: v for k, v in out.items() if len(k) >= 4}

    def supplier_of(self, doc: bl.Doc, line: Mapping[str, Any] | None = None) -> str:
        """The name as the orders have it when it stands on the page, so that one supplier is one."""
        name = (line or {}).get("supplier") or doc["supplier"]
        key = bl.name_key(name) if name else ""
        if key in self.known:
            return self.known[key]
        if not (line or {}).get("supplier") and doc.get("supplier_why") != "you wrote it":
            if "_on_page" not in doc:
                on_page = [v for k, v in self.known.items() if len(k) >= 6 and k in doc.get("said", "")] if doc.get("said") else []
                doc["_on_page"] = on_page[0] if len(on_page) == 1 else ""
            if doc["_on_page"]:
                return str(doc["_on_page"])
        return str(name or "")

    def _codes_in_words(self) -> None:
        """An invoice without a column for codes often begins its description with one. Only a code that an order has, letter for letter, and only when there is one."""
        for _doc, line in bl.lines_of(self.docs, bl.INVOICE, bl.CREDIT, bl.DELIVERY):
            if line.get("item") or not line.get("what"):
                continue
            words = line["what"].split()
            hits = [n for n, w in enumerate(words) if len(w) > 2 and re.search(r"[\d-]", w) and bl.code_key(w.strip(",;:()")) in self.by_item]
            if len(hits) == 1:
                line["item"] = words[hits[0]].strip(",;:()")
                line["what"] = " ".join(words[: hits[0]] + words[hits[0] + 1 :]) or line["what"]

    # deliveries

    def _came(self) -> None:
        self.do_po: dict[str, set[str]] = defaultdict(set)
        #: delivery number and item -> what each file says of it. Two suppliers may use one number, and so may two orders.
        seen: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        drop: set[int] = set()
        self.loose_link: dict[str, Link] = {}
        every = list(bl.lines_of(self.docs, bl.DELIVERY))
        for doc, line in every:
            self._repeat(doc, line)
            do = bl.squeeze(line.get("do") or doc["number"] or "")
            if not do:
                continue
            pos = {po_key(p) for p in ([line["po"]] if line.get("po") else doc["pos"])}
            if line.get("po") or doc["po"]:
                self.do_po[do].add(line.get("po") or doc["po"])
            who = bl.name_key(s) if (s := self.supplier_of(doc, line)) else ""
            one = next((c for c in seen[(do, item_of(line))] if not (pos and c["pos"] and not pos & c["pos"]) and not (who and c["who"] and who != c["who"])), None)
            if one is None:
                one = {"pos": pos, "who": who, "in": defaultdict(list), "do": line.get("do") or doc["number"]}
                seen[(do, item_of(line))].append(one)
            one["in"][doc["id"]].append((doc, line))
        for ones in seen.values():
            for one in ones:
                if len(one["in"]) < 2:
                    continue
                sums = {d: sum((_got(x) for _, x in rows), ZERO) for d, rows in one["in"].items()}
                keep = max(sums, key=lambda d: sums[d])  # the first of the highest
                rows, first, other = one["in"][keep], next(iter(one["in"].values()))[0], next(v for d, v in one["in"].items() if d != keep)[0]
                if len(set(sums.values())) > 1:
                    self._find("unmatched", (bl.squeeze(one["do"]), item_of(first[1]), "two deliveries"), f"{one['do']}: {name_of(first[1])} stands in {rows[0][0]['name']} and in {other[0]['name']} with different quantities. The higher one counts until you say which is right.", came=[*rows, other], line=first[1])
                else:
                    self.counted_once.append(f"{one['do']} stands in {rows[0][0]['name']} and in {other[0]['name']}. It was counted once.")
                drop |= {id(x) for d, mine in one["in"].items() if d != keep for _, x in mine}
        for doc, line in every:
            if id(line) in drop:
                continue
            link = self._link(doc, line, [line["po"]] if line.get("po") else doc["pos"], self.supplier_of(doc, line))
            if link.group is None:
                self.loose.append((doc, line))
                self.loose_link[line["id"]] = link
            else:
                link.group.came.append((doc, line))
                self.linked[line["id"]] = (link.group.key, link.group.item)
        self.do_known = {bl.squeeze(x.get("do") or d["number"] or "") for d, x in every} - {""}
        days = [x.get("date") or d["date"] for d, x in every]
        self.came_from = min(days) if days and all(days) else ""  # the first day that the deliveries here tell of
        self.loose_items: dict[str, list[tuple[bl.Doc, bl.Line]]] = defaultdict(list)
        for d, x in self.loose:
            self.loose_items[item_of(x)].append((d, x))
        self.loose_by_po: dict[str, list[tuple[bl.Doc, bl.Line]]] = defaultdict(list)
        for d, x in self.loose:
            if item_of(x) not in self.by_item:  # a name that no order has, for an order that is here
                for k in self._keys([x["po"]] if x.get("po") else d["pos"], self.supplier_of(d, x)):
                    self.loose_by_po[k].append((d, x))
        self.loose_left = {x["id"]: _got(x) for _, x in self.loose}

    # invoices

    def _bills(self) -> list[Bill]:
        parts: dict[tuple[str, str], dict[str, list[tuple[bl.Line, str, str]]]] = {}
        docs = {d["id"]: d for d in self.docs}
        out: list[Bill] = []
        for doc in self.docs:
            if doc["kind"] not in {bl.INVOICE, bl.CREDIT}:
                continue
            credit = doc["kind"] == bl.CREDIT
            if not doc["lines"]:
                out.append(Bill(doc["id"], doc, doc["number"], self.supplier_of(doc), doc["date"], doc.get("total_currency") or doc["currency"] or self.home, credit=credit))
            for line in doc["lines"]:
                mine = line.get("credit") or line.get("invoice") if credit else line.get("invoice")
                no, supplier = (mine if doc["list"] else doc["number"] or mine) or "", self.supplier_of(doc, line)
                key = bl.squeeze(no) or (f"row{line['row']}" if doc["list"] else "")
                parts.setdefault((doc["id"], key), {}).setdefault(bl.name_key(supplier), []).append((line, no, supplier))
                self._repeat(doc, line)
        for (doc_id, key), by_supplier in parts.items():
            if "" in by_supplier and len(by_supplier) == 2:  # one row of the invoice does not name the supplier, the others do
                rest = by_supplier.pop("")
                next(iter(by_supplier.values())).extend(rest)
            doc = docs[doc_id]
            for who, rows in by_supplier.items():
                rows.sort(key=lambda r: r[0]["row"])
                _, no, supplier = next((r for r in rows if r[2]), rows[0])
                lines = [x for x, _, _ in rows]
                bill = Bill("|".join((doc_id, key, who)), doc, no, supplier, lines[0].get("date") or doc["date"], lines[0].get("currency") or doc["currency"] or self.home, lines, doc["kind"] == bl.CREDIT)
                self._who(bill)
                self._discount(bill)
                if not bill.credit:
                    self._signs(bill)
                out.append(bill)
        return sorted(out, key=lambda b: (b.date or "9999", b.no, b.key))

    def _who(self, bill: Bill) -> None:
        """An invoice that does not name its supplier is from the one of the order that it names, when that order has only one."""
        if bill.supplier or not bill.lines:
            return
        names = {bl.name_key(n): n for x in bill.lines for k in self._keys(self._pos(bill, x)[0], "") if (n := self.order_from.get(k))}
        if len(names) == 1:
            bill.supplier = next(iter(names.values()))
            bill.told = f"{bill.called} does not name its supplier. The order it names is from {bill.supplier}."

    def _signs(self, bill: Bill) -> None:
        """Money given back in a list of invoices: the amount is below 0, and then so is the quantity, however it is written."""
        for x in bill.lines:
            if x.get("foot") == "discount" and (off := number(x, "amount")) is not None:
                x["amount"] = bl.plain(-abs(off))
            whole, qty, price = amount(x), number(x, "qty"), number(x, "price")
            if whole is not None and whole < 0:
                if qty is not None and qty > 0:
                    x["qty"] = bl.plain(-qty)
                if price is not None and price < 0:
                    x["price"] = bl.plain(-price)
        if _CREDIT_NO.match(bill.no) and all((amount(x) or ZERO) > 0 for x in bill.lines) and not all(_CREDIT_NO.match(str(x.get("invoice") or bill.no)) for x in bill.doc["lines"]):
            bill.doubt = f"{bill.no} looks like the number of a credit note."

    # one line to one item of one order

    def _keys(self, pos: Sequence[str], supplier: str) -> list[str]:
        """The orders of these numbers. When two suppliers have an order of one number, the one of this supplier."""
        out: list[str] = []
        for p in pos:
            sides = self.sides.get(po_key(p))
            if sides:
                mine = sides.get(bl.name_key(supplier)) if supplier else None
                out += [mine] if mine else list(sides.values())
        return list(dict.fromkeys(out))

    def _link(self, doc: bl.Doc, line: bl.Line, pos: Sequence[str], supplier: str) -> Link:
        if said := self.same.get(line["id"]):
            po, _, item = said.partition("|")
            if group := self.groups.get((po, item)):
                return Link(group, "You said that it is the same.")
        code, what = bl.code_key(line.get("item", "")), bl.what_key(line.get("what", ""))
        keys = self._keys(pos, supplier)
        named = listed(pos)
        if pos and not keys:
            may = [g for g in self.by_item.get(code, []) if code] or [g for g in self.loose_codes.get(bl.squeeze(line.get("item", "")), []) if code]
            return Link(None, f"Order {named} is not in these files.", may[:5])
        if keys:
            for found, how in (
                ([self.by_po[k][code] for k in keys if code and code in self.by_po[k]], ""), ([g for k in keys if code for g in self.by_alt.get((k, code), [])], "Matched by the supplier's code on the order."),
                ([g for k in keys if what for g in self.by_what.get((k, what), [])], "Matched by the order number and the same description."),
            ):  # fmt: skip
                if len(found) == 1:
                    return Link(found[0], how, doubt=self._stranger(found[0], supplier))
                if len(found) > 1:
                    return Link(None, f"{name_of(line)} is on {listed(self._named(g) for g in found)}." if any("~" in g.key for g in found) else f"{name_of(line)} is on {len(found)} lines of {named}.", found[:5])
            may = self._like(line, keys)
            elsewhere = [g for g in self.by_item.get(code, []) if code and (self._may_be(g, supplier) or po_key(g.po) in {po_key(p) for p in pos})]
            if elsewhere:
                return Link(None, f"{name_of(line)} is not on {named}, but it is on {listed(self._named(g) for g in elsewhere)}.", elsewhere[:5])
            return Link(None, f"{name_of(line)} is not on {named}, but something like it is." if may else "", may)
        mine = [g for g in self.by_item.get(code, []) if code and self._may_be(g, supplier)]
        if len(mine) == 1:
            theirs = self.order_from.get(mine[0].key, "")
            sure = supplier and theirs or len(self.by_item.get(code, [])) == 1 and not theirs
            return Link(mine[0], f"No order number stands there. {mine[0].po or 'One order'} is the only order with this item.", doubt="" if sure else "It names neither its order nor its supplier.")
        if mine:
            return Link(None, f"No order number stands there, and {name_of(line)} is on {listed(self._named(g) for g in mine)}.", mine[:5])
        others = self.by_item.get(code, []) if code else []
        if others:
            return Link(None, f"No order number stands there, and {name_of(line)} was ordered from another supplier.", others[:5])
        may = self.loose_codes.get(bl.squeeze(line.get("item", "")), []) if code else []
        return Link(None, "No order number stands there, but something like it was ordered." if may else "", may[:5])

    def _named(self, group: Group) -> str:
        """An order as a person would name it: with its supplier when two have one of that number."""
        return f"{group.po} of {self.order_from.get(group.key, 'another supplier')}" if "~" in group.key else group.po

    def _stranger(self, group: Group, supplier: str) -> str:
        theirs = self.order_from.get(group.key, "")
        if not supplier or not theirs or bl.name_key(theirs) == bl.name_key(supplier):
            return ""
        return f"The order names {theirs}, and this names {supplier}."

    def _may_be(self, group: Group, supplier: str) -> bool:
        """False only when both suppliers are known and are not one."""
        return not self._stranger(group, supplier)

    def _like(self, line: bl.Line, keys: Sequence[str]) -> list[Group]:
        """What is close, the closest first. Only ever shown."""
        code, what, out = bl.squeeze(line.get("item", "")), bl.what_key(line.get("what", "")), []
        for key in keys:
            for item, group in list(self.by_po[key].items())[:400]:
                there = bl.what_key(group.orders[0][1].get("what", ""))
                score = 1.0 if code and bl.squeeze(item) == code else 0.0
                if what and there:
                    score = max(score, _ratio(what, there), 0.8 if min(len(what), len(there)) > 3 and (what in there or there in what) else 0.0)
                if code and len(code) > 3:
                    score = max(score, _ratio(code, bl.squeeze(item)) - 0.1)
                if score >= 0.72:
                    out.append((score, group))
        return [g for _, g in sorted(out, key=lambda x: -x[0])[:3]]

    # -- findings -------------------------------------------------------------------------

    def _find(self, kind: str, key: Iterable[str], say: str, *, stake: Decimal | None = None, look: str = "", currency: str = "", supplier: str = "", invoice: str = "", po: str = "", line: Mapping[str, Any] | None = None, bills: Sequence[tuple[Any, bl.Line]] = (), orders: Sequence[tuple[bl.Doc, bl.Line]] = (), came: Sequence[tuple[bl.Doc, bl.Line]] = (), notes: Iterable[str] = (), may: Sequence[Group] = (), docs: Sequence[bl.Doc] = (), facts: Mapping[str, str] | None = None) -> dict[str, Any]:
        """``look``: why the papers here do not prove it. Then it stays out of the money until a person takes it in."""
        sides = {"invoice": [evidence(b.doc if isinstance(b, Bill) else b, x) for b, x in bills[:MOST_SHOWN]] + [evidence(d, None) for d in docs], "order": [evidence(d, x) for d, x in orders[:MOST_SHOWN]], "delivery": [evidence(d, x) for d, x in came[:MOST_SHOWN]]}
        about = [x for _, x in [*bills, *orders, *came] if x is not None and x.get("id") in self.again] if self.again else []
        found = {
            "id": hashlib.sha256("\n".join([kind, *key]).encode()).hexdigest()[:16], "kind": kind, "say": say, "money": "" if stake is None else str(stake.quantize(CENT, ROUND_HALF_UP)), "currency": currency if stake is not None else "", "supplier": supplier, "invoice": invoice, "po": po, "item": (line or {}).get("item", ""), "what": (line or {}).get("what", ""),
            "look": bool(look), "why": look, "sides": sides, "notes": list(dict.fromkeys([n for n in notes if n] + [self.again[x["id"]] for x in about[:3]])), "may": [{"key": f"{g.key}|{g.item}", "say": f"{self._named(g)}: {name_of(g.orders[0][1])}"} for g in may], "line": (line or {}).get("id", ""), "facts": dict(facts or {}), "more": max(0, len(bills) - MOST_SHOWN) + max(0, len(orders) - MOST_SHOWN) + max(0, len(came) - MOST_SHOWN),
            "check": any(e["check"] for side in sides.values() for e in side),
        }  # fmt: skip
        self.findings.append(found)
        return found

    def _doubt(self, bill: Bill, line: Mapping[str, Any], *fields: str) -> str:
        """Why nothing about this line can be proven yet. ``fields``: the cells that the finding rests on."""
        return bill.doubt or self.doubts.get(line["id"], "") or _shaky(line, *fields)

    def run(self) -> dict[str, Any]:
        self._same_number()
        self.strange: list[tuple[Any, ...]] = []  # lines that are on no order: weighed when all others have found their place
        for bill in self.bills:
            if not bill.credit and not bill.out:
                self._place(bill)
        for one in self.strange:
            self._never_ordered(*one)
        self._same_lines()
        self.given: list[tuple[Bill, list[bl.Line]]] = []  # money given back by a line in a list of invoices
        self.charged: dict[tuple[tuple[str, ...], str], Decimal] = defaultdict(Decimal)
        for group in self.groups.values():
            if group.billed:
                self._weigh(group)
        for bill in self.bills:
            if not bill.credit and not bill.out:
                self._add_up(bill)
        self._not_billed()
        self._credits()
        return self._answer()

    # the same invoice again

    def _same_number(self) -> None:
        by_no: dict[str, list[Bill]] = defaultdict(list)
        for bill in self.bills:
            if bill.no:
                by_no[bl.squeeze(bill.no)].append(bill)
        for same in by_no.values():
            for n, bill in enumerate(same):
                for first in same[:n]:
                    if first.out or first.credit != bill.credit or bill.credit and first.doc["file"] == bill.doc["file"]:
                        continue
                    one = self._one_paper(first, bill)
                    if one == "parts":
                        first.split = bill.split = True
                    if one in {"other", "parts"}:
                        continue
                    if first.doc["list"] or bill.doc["list"]:  # a list of invoices beside the invoice itself is one invoice seen twice, not two
                        self._list_and_paper(first, bill)
                    elif bill.credit:
                        bill.out = True
                    else:
                        self._came_twice(first, bill, one)
                    break

    def _one_paper(self, first: Bill, bill: Bill) -> str:
        """Two invoices with one number: "same" when they are one, "other" when they are two, "parts" when each has lines of its own, and "maybe" when it cannot be told."""
        if first.supplier and bill.supplier and bl.name_key(first.supplier) != bl.name_key(bill.supplier):
            return "other"
        if not first.lines or not bill.lines:
            return "same" if first.supplier and bill.supplier and first.whole() == bill.whole() and first.whole() else "maybe"
        alike = _lines_key(first) == _lines_key(bill)
        items = {item_of(x) for x in first.lines} & {item_of(x) for x in bill.lines}
        a, b = ({po_key(p) for x in y.lines for p in self._pos(y, x)[0]} for y in (first, bill))
        if a and b and not a & b:
            return "other"
        if first.doc["list"] != bill.doc["list"]:  # a list often has one row for an invoice, with words of its own
            return "same"
        if not items:  # the two sheets of a long invoice, or two suppliers of whom one is not named
            return "parts"
        if not alike:
            return "maybe"
        if first.supplier and bill.supplier or a & b:
            if not first.date or not bill.date or first.date == bill.date or self.has_orders and a & b:
                return "same"
        return "maybe"

    def _came_twice(self, first: Bill, bill: Bill, one: str) -> None:
        bill.out = bill.twice = True
        look = first.doubt or bill.doubt
        if one == "maybe":
            if _lines_key(first) != _lines_key(bill):
                look = "Their lines are not the same. It may be a corrected invoice, so ask which one counts."
                later = max((first, bill), key=lambda b: b.date) if first.date and bill.date and first.date != bill.date else None
                if later is first or later is None:
                    first.doubt = first.doubt or (f"{first.called} came twice with different lines, so it is not sure which one counts." if later is None else "")
                else:  # the newer one is the one to hold against the orders
                    first.out = first.twice = True
                    bill.out = bill.twice = False
            else:
                look = look or ("They have different dates, so it may be a number that is used again." if first.supplier and bill.supplier else "One of them does not name its supplier, so it may be from somebody else.")
        out, stay = (first, bill) if first.out else (bill, first)
        supplier = bill.supplier or first.supplier
        if one == "maybe" and not (first.supplier and bill.supplier):  # it may be from somebody else, so no name is written on it
            supplier = ""
        whole = out.whole() or {bill.currency: None}
        for n, (currency, money_) in enumerate(sorted(whole.items())):
            self._find("twice", (bl.name_key(bill.supplier), bl.squeeze(bill.no), "same number", *([currency] if n else [])), f"{bill.called} came twice: in {first.doc['name']} and in {bill.doc['name']}." if first.doc["file"] != bill.doc["file"] else f"{bill.called} stands twice in {bill.doc['name']}.", stake=money_, look=look, currency=currency, supplier=supplier, invoice=bill.no, po=bill.doc["po"], docs=[stay.doc, out.doc], facts={"first": bill.no},
                       notes=["If these are two pictures of one paper, tick it as fine."] if _lines_key(first) == _lines_key(bill) else [])  # fmt: skip

    def _list_and_paper(self, first: Bill, bill: Bill) -> None:
        keep, drop = (bill, first) if first.doc["list"] and not bill.doc["list"] else (first, bill)
        a, b = keep.whole(), drop.whole()
        drop.out = True
        if a and b and a != b and (len(b) > 1 or keep.sum() != next(iter(b.values()))):
            self._find("unmatched", (bl.name_key(keep.supplier), bl.squeeze(keep.no), "two sums"), f"{keep.called} is {_sums(a)} in {keep.doc['name']} and {_sums(b)} in {drop.doc['name']}. The first was used.", supplier=keep.supplier, invoice=keep.no, docs=[keep.doc], bills=[(drop, x) for x in drop.lines])
        else:
            self.counted_once.append(f"{keep.called} stands in {keep.doc['name']} and in {drop.doc['name']}. It was counted once.")

    def _pos(self, bill: Bill, line: bl.Line) -> tuple[list[str], str]:
        if line.get("po"):
            return [line["po"]], ""
        if bill.doc["pos"]:
            return bill.doc["pos"], ""
        do = line.get("do") or bill.doc["do"]
        if do and len(found := self.do_po.get(bl.squeeze(do), set())) == 1:
            po = next(iter(found))
            return [po], f"The invoice names delivery {do}, which was for {po}."
        return [], ""

    # each line to its order

    def _place(self, bill: Bill) -> None:
        if not bill.lines:
            for currency, total in (bill.whole() or {bill.currency: None}).items():
                self._find("unmatched", (bl.name_key(bill.supplier), bl.squeeze(bill.no) or bill.doc["file"], "no lines"), f"{bill.called} was not checked, because no line with an item could be read in it.", stake=total, currency=currency, supplier=bill.supplier, invoice=bill.no, docs=[bill.doc])
            return
        for line in bill.lines:
            whole, cur = amount(line), bill.money_of(line)
            say = {"supplier": bill.supplier, "invoice": bill.no, "line": line, "bills": [(bill, line)], "currency": cur}
            if not self.has_orders or line.get("foot") in {"tax", "discount", "rounding"}:  # not goods, and no order names them
                continue
            pos, via = self._pos(bill, line)
            link = self._link(bill.doc, line, pos, bill.supplier)
            if link.group is not None:
                link.group.billed.append((bill, line))
                self.linked[line["id"]] = (link.group.key, link.group.item)
                line["matched"] = " ".join(x for x in (via, link.how) if x)
                if link.doubt:
                    self.doubts[line["id"]] = link.doubt
                continue
            key = (bl.name_key(bill.supplier), bl.squeeze(bill.no) or bill.doc["file"], item_of(line), str(line["row"]))
            if not line.get("item") and not line.get("what"):
                self._find("unmatched", key, f"{bill.called} has {money(whole or ZERO, cur)} on a line that names no item, so it was not held against an order.", stake=whole, po=listed(pos), notes=[via], **say)  # type: ignore[arg-type]
            elif link.how:
                self._find("unmatched", key, f"{bill.called}: {link.how}", stake=whole, po=listed(pos), may=link.may, notes=[via], **say)  # type: ignore[arg-type]
            elif whole is not None and whole < 0:
                self._find("credit", key, f"{bill.called} takes off {money(-whole, cur)} for {name_of(line)}, which stands on no order.", po=listed(pos), **{**say, "currency": ""})  # type: ignore[arg-type]
            else:
                self.strange.append((bill, key, line, whole, pos, via, say))

    def _never_ordered(self, bill: Bill, key: Sequence[str], line: bl.Line, whole: Decimal | None, pos: Sequence[str], via: str, say: Mapping[str, Any]) -> None:
        okeys, name = self._keys(pos, bill.supplier), line.get("what") or ""
        allowed, mentioned = self._charge_ordered(okeys, name) if not line.get("item") else (ZERO, False)
        if allowed and whole is not None:
            if whole - allowed <= 0:
                return
            whole -= allowed
        look = self._not_sure(bill, line, pos, okeys) or self._left_over(bill, line, okeys) or (f"The order speaks of {name[:1].lower() + name[1:]} and gives no amount for it." if mentioned else "")
        self._find("not_ordered", key, f"{bill.called} has {name_of(line)}, which is not on {listed(pos) or 'any order in these files'}." if not allowed else f"{bill.called} has {name_of(line)} for {money(whole + allowed, bill.money_of(line))}, and the order allows {money(allowed, bill.money_of(line))}.", stake=whole, look=look, po=listed(pos), notes=[via, bill.told], facts={"shape": "charge", "price": money(whole + allowed, bill.money_of(line)), "ordered": money(allowed, bill.money_of(line))} if allowed and whole is not None else {}, **say)  # type: ignore[arg-type, operator]

    def _not_sure(self, bill: Bill, line: Mapping[str, Any] | None, pos: Sequence[str], okeys: Sequence[str]) -> str:
        """Why it is not proven that something was never ordered."""
        if not pos:
            return "The invoice names no order, so the order for it may be missing here."
        if line is not None and (doubt := self._doubt(bill, line, "amount")):
            return doubt
        if line is not None and line.get("filled"):
            return "The order number was taken from the row above, so it may belong to another order."
        if lost := [p for p in pos if po_key(p) not in self.sides]:
            return f"The invoice also names {listed(lost)}, which is not in these files."
        if any(d.get("lost") or d["how"] == "scan" and any("not clear" in p for p in d["problems"]) for k in okeys for d in self.order_docs[k].values()):
            return "Not every line of the order could be read, so it may be on it."
        if len(okeys) > len({po_key(p) for p in pos}):
            return "Two suppliers have an order of that number."
        return next((s for k in okeys if (theirs := self.order_from.get(k)) and (s := self._stranger_name(theirs, bill.supplier))), "") or bill.doubt

    def _left_over(self, bill: Bill, line: Mapping[str, Any], okeys: Sequence[str]) -> str:
        """Suppliers write codes and words of their own. As long as the order has an item that nobody billed and that this could be, it may be that one."""
        if _charge(line.get("what") or "") in _CHARGES:
            return ""
        unit, price, cur = bl.unit_key(line.get("unit") or ""), paid_price(line), bill.money_of(line)
        for k in okeys:
            for g in self.by_po[k].values():
                doc, x = g.orders[0]
                theirs, asked = bl.unit_key(x.get("unit") or ""), paid_price(x)
                if g.billed or unit and theirs and unit != theirs:
                    continue
                if price and asked and (x.get("currency") or doc["currency"] or self.home) == cur and not asked / 2 <= price <= asked * 2:
                    continue
                return f"Nobody billed {name_of(x)} of that order yet, and this may be it under another name."
        return ""

    @staticmethod
    def _stranger_name(theirs: str, supplier: str) -> str:
        return f"The order names {theirs}, and this names {supplier}." if supplier and bl.name_key(theirs) != bl.name_key(supplier) else ""

    def _charge_ordered(self, okeys: Sequence[str], label: str) -> tuple[Decimal, bool]:
        """(what the orders allow for a charge such as freight, whether they speak of it without an amount)."""
        kind = _charge(label)
        allowed, mentioned = ZERO, False
        for k in okeys:
            mine = [amount(x) or ZERO for g in self.by_po[k].values() for _, x in g.orders if not x.get("item") and _charge(x.get("what") or "") == kind]
            docs = self.order_docs[k].values()
            under = [Decimal(v) for d in docs if len(d["pos"]) < 2 and not any(x.get("po") for x in d["lines"]) for name, v in d.get("extras", []) if _charge(name) == kind]
            allowed += max(sum(mine, ZERO), sum(under, ZERO))
            mentioned = mentioned or kind in _CHARGES and any(_CHARGES[kind][1].search(d.get("said", "")) for d in docs if not any(x.get("po") for x in d["lines"]))
        return allowed, mentioned and not allowed

    def _same_lines(self) -> None:
        """Another number, the same supplier, the same lines and the same money. Rent and part deliveries look like that too, so it only
        counts when the orders and deliveries leave nothing for the second one. Where nothing here can say it, it is to look at."""
        seen: dict[Any, Bill] = {}
        for bill in self.bills:
            whole = bill.whole()
            if bill.out or bill.credit or not bill.lines or not bill.supplier or not whole or min(whole.values()) <= 0:
                continue
            key = (bl.name_key(bill.supplier), po_key(listed(self._pos(bill, bill.lines[0])[0])), _lines_key(bill))
            first = seen.setdefault(key, bill)
            if first is bill or first.no == bill.no and first.doc["id"] == bill.doc["id"]:
                continue
            a, b = ({bl.squeeze(d) for d in (y.doc["do"] if not y.doc["list"] else "", *(x.get("do", "") for x in y.lines)) if d} for y in (first, bill))
            if a and b and a != b:  # each for a delivery of its own
                continue
            groups = [self.groups[self.linked[x["id"]]] for x in bill.lines if x["id"] in self.linked]
            look = first.doubt or bill.doubt or next((d for y in (first, bill) for x in y.lines if (d := self._doubt(y, x, "qty", "price", "amount"))), "")
            if groups:
                if not all(self._all_above(g, bill) for g in groups):
                    continue
            else:
                if self._room_for_both(bill):
                    continue
                look = look or ("The order for them is not sure, so both may be right." if self.has_orders else "No order or delivery here says whether both are right. Rent and other monthly bills look like this.")
            mine = {x["id"] for x in bill.lines}
            told = [f for f in self.findings if f["kind"] == "not_ordered" and f["line"] in mine]
            if len(told) == len(bill.lines):  # all its money is shown already, and it is not shown twice
                for f in told:
                    f["notes"].append(f"Invoice {first.no or 'without a number'} has the same lines and the same amount.")
                continue
            if groups:
                bill.out = bill.twice = True
                for group in groups:
                    group.billed = [(b_, x) for b_, x in group.billed if b_ is not bill]
                self.findings = [f for f in self.findings if f["line"] not in mine]
            for n, (currency, money_) in enumerate(sorted(whole.items())):
                self._find("twice", (bl.name_key(bill.supplier), bl.squeeze(first.no), bl.squeeze(bill.no), *([currency] if n else [])), f"Invoices {first.no or 'without a number'} and {bill.no or 'without a number'} have the same lines and the same amount" + (f", both for {bill.doc['po']}." if bill.doc["po"] else "."), stake=money_, look=look, currency=currency, supplier=bill.supplier, invoice=bill.no, po=bill.doc["po"], docs=[first.doc, bill.doc], facts={"first": first.no}, notes=[bill.told])

    def _all_above(self, g: Group, bill: Bill) -> bool:
        """The other invoices take all that was ordered, or all that came."""
        others = sum((number(x, "qty") or ZERO for b, x in g.billed if b is not bill), ZERO)
        if g.ordered_most is not None and others >= g.ordered_most:
            return True
        early = lambda b, x: bool(self.came_from) and "" < (x.get("date") or b.date) < self.came_from  # noqa: E731
        if not self.has_came or not g.came or any(early(b, x) for b, x in g.billed if b is bill):
            return False
        return sum((number(x, "qty") or ZERO for b, x in g.billed if b is not bill and not early(b, x)), ZERO) >= _came_sum(g) + self._loose_of(g)

    def _room_for_both(self, bill: Bill) -> bool:
        """All orders and deliveries of these items together leave room for every invoice of them."""
        for x in bill.lines:
            mine = [g for g in self.by_item.get(item_of(x), []) if self._may_be(g, bill.supplier)]
            if not mine or any(g.ordered is None for g in mine):
                return False
            billed = sum((number(y, "qty") or ZERO for b in self.bills if not b.credit and not b.out and bl.name_key(b.supplier) == bl.name_key(bill.supplier) for y in b.lines if item_of(y) == item_of(x)), ZERO)
            came = sum((_came_sum(g) for g in mine), ZERO) + sum((_got(y) for _, y in self.loose_items.get(item_of(x), [])), ZERO)
            if billed > sum((g.ordered or ZERO for g in mine), ZERO) or self.has_came and came and billed > came:
                return False
        return True

    def _loose_for(self, g: Group) -> list[bl.Line]:
        """What came with a paper that could not be put to an item of an order, and may be this one."""
        units = {bl.unit_key(x["unit"]) for _, x in g.orders if x.get("unit")}
        mine = {x["id"]: x for d, x in self.loose_items.get(g.item, []) if self._may_be(g, self.supplier_of(d, x))}
        mine |= {x["id"]: x for _, x in self.loose_by_po.get(g.key, []) if not units or not x.get("unit") or bl.unit_key(x["unit"]) in units}
        return list(mine.values())

    def _loose_of(self, g: Group) -> Decimal:
        return sum((_got(x) for x in self._loose_for(g)), ZERO)

    # one item of one order: how many, and at which price

    def _weigh(self, g: Group) -> None:
        order = g.orders[0][1]
        supplier, called = g.billed[0][0].supplier, name_of(order)
        base: dict[str, Any] = {"supplier": supplier, "po": g.po, "line": order, "orders": g.orders, "came": g.came}
        key = (g.key, g.item)
        self._money_back(g)
        if not g.billed:
            return
        no = listed(b.no for b, _ in g.billed)
        units = lambda rows: {bl.unit_key(x["unit"]) for _, x in rows if x.get("unit")}  # noqa: E731
        ordered_in, billed_in, came_in = units(g.orders), units(g.billed), units(g.came)
        told = [*(x["matched"] for _, x in g.billed if x.get("matched")), *(b.told for b, _ in g.billed)]
        unit = order.get("unit") or next((x["unit"] for _, x in g.billed if x.get("unit")), "")
        if ordered_in and billed_in and ordered_in != billed_in:
            self._find("differs", (*key, "unit"), f"{called} on {g.po or 'the order'} is in {listed(sorted(ordered_in))} and on invoice {no} in {listed(sorted(billed_in))}, so quantity and price were not compared.", invoice=no, bills=g.billed, notes=told, **base)
            return
        above: dict[int, Decimal] = {}
        if any(number(x, "qty") is None for _, x in g.billed):
            self._no_quantity(g, no, called, told, base)
        else:
            above = self._too_many(g, unit, called, told, base, compare_came=not (came_in and billed_in and came_in != billed_in))
            if self.has_came and came_in and billed_in and came_in != billed_in:
                self._find("differs", (*key, "unit came"), f"{called} came in {listed(sorted(came_in))} and was billed in {listed(sorted(billed_in))}, so the quantities were not compared.", invoice=no, bills=g.billed, notes=told, **base)
        self._prices(g, above, unit, told, base)

    def _money_back(self, g: Group) -> None:
        """A line below 0 at another price than the goods gives money back, and not goods: it is a credit note in the list of invoices."""
        prices = [p for _, x in [*g.billed, *g.orders] if (number(x, "qty") or ZERO) >= 0 and (p := paid_price(x)) is not None]
        for bill, x in [(b, x) for b, x in g.billed if (amount(x) or ZERO) < 0]:
            price = paid_price(x)
            if price is None or number(x, "qty") is None or all(abs(price - p) >= CENT for p in prices):
                g.billed.remove((bill, x))
                self.given.append((bill, [x]))

    def _no_quantity(self, g: Group, no: str, called: str, told: Sequence[str], base: Mapping[str, Any]) -> None:
        """Without a quantity only one thing can be said: whether they ask for more than all of it was ordered for."""
        whole = _by_currency((x.get("currency") or d["currency"] or self.home, q * p if (q := number(x, "qty")) is not None and (p := paid_price(x)) is not None else None) for d, x in g.orders)
        asked = _by_currency((b.money_of(x), amount(x)) for b, x in g.billed)
        for currency, much in asked.items():
            if len(asked) == len(whole) == 1 and currency in whole and much > whole[currency] > 0:
                self._find("over_ordered", (g.key, g.item, "whole"), f"{called}: invoice {no} gives no quantity. It asks for {money(much, currency)}, and the whole order of it is {money(whole[currency], currency)}.", stake=much - whole[currency], look="No quantity stands on the invoice, so tax or something else may be in the amount.", currency=currency, invoice=no, bills=g.billed, notes=told, facts={"shape": "whole", "said": money(much, currency), "right": money(whole[currency], currency)}, **base)  # type: ignore[arg-type]
                return
        self._find("unmatched", (g.key, g.item, "no quantity"), f"Invoice {no} gives no quantity for {called}, so it was not held against the order and the deliveries.", invoice=no, bills=g.billed, notes=told, **base)  # type: ignore[arg-type]

    def _too_many(self, g: Group, unit: str, called: str, told: Sequence[str], base: Mapping[str, Any], *, compare_came: bool) -> dict[int, Decimal]:
        """What was billed above what came and above what was ordered. (line -> how many of it are above, as far as that is proven)"""
        key, rows = (g.key, g.item), g.billed
        maybe = self._loose_for(g)
        came, loose, left = _came_sum(g), sum((_got(x) for x in maybe), ZERO), sum((self.loose_left[x["id"]] for x in maybe), ZERO)
        qty = lambda some: sum((number(x, "qty") or ZERO for _, x in some), ZERO)  # noqa: E731
        why: dict[str, str] = {}

        def sure(which: str) -> list[tuple[Bill, bl.Line]]:
            out = []
            for bill, x in rows:
                doubt = self._doubt(bill, x, "qty")
                if not doubt and x.get("again") and (number(x, "qty") or ZERO) > 0 and not self._adds_up(bill):
                    doubt = f"Rows {x['again']} and {x['row']} of {bill.doc['name']} are the same, and no total says whether both count."
                if not doubt and which == "came" and (do := x.get("do") or bill.doc["do"]) and self.do_known and bl.squeeze(do) not in self.do_known:
                    doubt = f"The invoice names delivery {do}, which is not in these files."
                if not doubt and which == "came" and self.came_from and "" < (x.get("date") or bill.date) < self.came_from:
                    doubt = f"The invoice is from before the first delivery in these files, {self.came_from}."
                if doubt:
                    why.setdefault(which, doubt)
                else:
                    out.append((bill, x))
            return out

        def above(which: str, seen: Decimal, most: Decimal) -> tuple[Decimal, Decimal, list[tuple[Bill, bl.Line]]]:
            """(what looks too many, what is proven, the lines it is proven for)"""
            mine = sure(which)
            return max(ZERO, qty(rows) - seen), max(ZERO, qty(mine) - most), mine

        c_seen = c_sure = o_seen = o_sure = ZERO
        c_rows = o_rows = rows
        # a charge that stands on the order and has no delivery note of its own. It was earned when goods of that order came
        charge = not g.came and bool(g.orders) and is_charge(g.orders[0][1].get("what") or g.orders[0][1].get("item") or "") and any(o.came for o in self.groups.values() if o.key == g.key)
        if self.has_came and compare_came and not charge:
            c_seen, c_sure, c_rows = above("came", came + left, came + loose)
            if left and qty(rows) > came:
                need = qty(rows) - came
                for x in maybe:
                    take = min(need, self.loose_left[x["id"]])
                    self.loose_left[x["id"]] -= take
                    need -= take
            if c_sure and not g.came:
                c_sure, why["came"] = ZERO, "No delivery of it is in these files. The paper may be missing here."
            elif c_sure and (shaky := next((s for _, x in g.came if (s := _shaky(x, "got", "rejected") or ("" if x.get("got") else "One of its deliveries gives no quantity."))), "")):
                c_sure, why["came"] = ZERO, shaky
        if g.ordered is not None and g.ordered_most is not None:
            o_seen, o_sure, o_rows = above("order", g.ordered, g.ordered_most)
            if g.ordered != g.ordered_most:
                why["order"] = "Two files give different figures for this order."
            if o_sure and (shaky := next((s for _, x in g.orders if (s := _shaky(x, "qty"))), "")):
                o_sure, why["order"] = ZERO, shaky
        billed = qty(rows)
        if maybe and (c_seen or c_sure):
            told = [*told, f"Another delivery of {count(sum((_got(x) for x in maybe), ZERO), unit)} could not be put to an order. It may be this one."]
        ordered_text = f" The order was for {count(g.ordered, unit)}." if g.ordered is not None and o_seen else ""

        def say_came() -> str:
            return f"{called}: billed {count(billed, unit)}, but {f'only {count(came, unit)} came' if g.came else 'no delivery of it is in these files'}.{ordered_text}"

        def tell(kind: str, parts: Mapping[int, Decimal], n: Decimal, look: str, notes: Iterable[str], at: Mapping[int, Decimal] | None = None) -> None:
            """One finding for each currency."""
            by: dict[str, Decimal | None] = {}
            numbers: dict[str, list[str]] = defaultdict(list)
            for bill, x in rows:
                if q := parts.get(id(x)):
                    cur, price = bill.money_of(x), (at or {}).get(id(x), self._paid(bill, x))
                    worth = by.get(cur, ZERO)
                    by[cur] = None if price is None or worth is None else worth + q * price
                    numbers[cur].append(bill.no)
            same = any(f["id"] == self._id(kind, key) for f in self.findings[-6:])
            for k, (cur, stake) in enumerate(sorted(by.items())):
                came_kind = kind == "over_delivered"
                facts = {"billed": count(billed, unit), "above": count(n, unit), **({"came": count(came, unit)} if came_kind else {"ordered": count(g.ordered or ZERO, unit)})}
                if len(across := list(dict.fromkeys(b.no for b, _ in rows))) > 1:  # "billed" is all of them together, so a letter has to name them all
                    facts["across"] = listed(no_ or "one without a number" for no_ in across)
                self._find(kind, (*key, *(["look"] if same else []), *([cur] if k else [])), say_came() if came_kind else f"{called}: billed {count(billed, unit)}, but {count(g.ordered or ZERO, unit)} were ordered.", stake=stake, look=look, facts=facts, currency=cur, invoice=listed(numbers[cur]), bills=rows, notes=notes, **base)  # type: ignore[arg-type]

        c_parts, o_parts = _last(c_rows, c_sure), _last(o_rows, o_sure)
        proven = dict(c_parts)
        if c_sure:
            tell("over_delivered", c_parts, c_sure, "", told)
        if o_sure > c_sure:
            rest = {i: q - c_parts.get(i, ZERO) for i, q in o_parts.items() if q > c_parts.get(i, ZERO)}
            tell("over_ordered", rest, o_sure - c_sure, "", [*told, f"The money is for the {count(o_sure - c_sure, unit)} that are not counted above as not come." if c_sure else ""])
            for i, q in rest.items():
                proven[i] = proven.get(i, ZERO) + q
        seen, done = max(c_seen, o_seen), max(c_sure, o_sure)
        if seen > done:
            kind = "over_delivered" if c_seen >= o_seen else "over_ordered"
            ask = max((p for d, x in g.orders if (p := paid_price(x)) is not None), default=None)
            rest = {i: q - proven.get(i, ZERO) for i, q in _last(rows, seen).items() if q > proven.get(i, ZERO)}
            # What is too dear on these is said with the price, so here they count at the ordered price at most.
            at = {id(x): min(p, ask) if ask is not None and b.money_of(x) == (g.orders[0][1].get("currency") or g.orders[0][0]["currency"] or self.home) else p for b, x in rows if (p := self._paid(b, x)) is not None}
            reason = why.get("came" if kind == "over_delivered" else "order") or "Another delivery of it could not be put to an order."
            tell(kind, rest, sum(rest.values(), ZERO), reason, told, at)
        return proven

    @staticmethod
    def _paid(bill: Bill, line: Mapping[str, Any]) -> Decimal | None:
        """What one unit costs with every discount taken off, also the one under the lines."""
        price = paid_price(line)
        return None if price is None else price * (1 - bill.cut)

    def _adds_up(self, bill: Bill) -> bool:
        """The total of this invoice says that every row of it was charged."""
        total, lines = bl.decimal(bill.doc["total"]) if not bill.doc["list"] else None, bill.sum()
        return total is not None and lines is not None and total >= lines

    def _prices(self, g: Group, above: Mapping[int, Decimal], unit: str, told: Sequence[str], base: Mapping[str, Any]) -> None:
        """What is dearer than ordered. When the order has the item at several prices, the invoices get the dearest of them first, so what is
        left over is too much however they are put together."""
        key, called = (g.key, g.item), name_of(g.orders[0][1])
        asked = [(p, number(x, "qty"), x.get("currency") or d["currency"] or self.home) for d, x in g.orders if (p := _dearest(x)) is not None]
        source, look = "", next((s for _, x in g.orders if (s := _shaky(x, "price", "amount"))), "")
        if not asked:
            asked = [(p, None, x.get("currency") or d["currency"] or self.home) for d, x in self.prices.get(g.item, []) if (p := number(x, "price")) is not None and not self._stranger(g, x.get("supplier") or d["supplier"])]
            source = look = "The order has no price, so the price list was used." if asked else ""
        lines: dict[str, list[tuple[Decimal, Decimal | None, Bill, bl.Line]]] = defaultdict(list)
        for bill, line in g.billed:
            price, cur, qty = paid_price(line), bill.money_of(line), number(line, "qty")
            if price is None or qty is not None and qty <= 0:
                continue
            if not asked:
                self._find("differs", (*key, bl.squeeze(bill.no), "no price"), f"{called}: the order has no price, so {_price(price)} on {bill.called[0].lower() + bill.called[1:]} was not checked.", invoice=bill.no, bills=[(bill, line)], notes=told, **base)  # type: ignore[arg-type]
            elif not any(c == cur for _, _, c in asked):
                self._find("differs", (*key, bl.squeeze(bill.no), "currency"), f"{called} was ordered in {listed(sorted({SIGN.get(c, c) for _, _, c in asked}))} and is billed in {SIGN.get(cur, cur)} on {bill.no or 'the invoice'}, so the prices were not compared.", invoice=bill.no, bills=[(bill, line)], notes=told, **base)  # type: ignore[arg-type]
            else:
                lines[cur].append((price, None if qty is None else qty - above.get(id(line), ZERO), bill, line))
        for cur, mine in lines.items():
            tiers = sorted(((p, q) for p, q, c in asked if c == cur), key=lambda t: -t[0])
            tiered = len({p for p, _ in tiers}) > 1 and all(q is not None and q > 0 for _, q in tiers) and all(q is not None for _, q, _, _ in mine)
            room = [[p, q] for p, q in tiers] if tiered else []
            for price, qty, bill, line in sorted(mine, key=lambda m: -m[0]):
                limit, over, at, taken = tiers[0][0], ZERO, list[str](), list[tuple[Decimal, Decimal]]()
                rest = qty or ZERO
                for tier in room:
                    take = min(rest, tier[1])  # type: ignore[type-var]
                    if take > 0:  # type: ignore[operator]
                        tier[1] -= take  # type: ignore[operator]
                        rest -= take  # type: ignore[operator]
                        over += max(ZERO, price - tier[0]) * take  # type: ignore[operator]
                        taken.append((tier[0], take))  # type: ignore[arg-type]
                        at.append(f"{count(take, unit)} at {_price(tier[0])}")  # type: ignore[arg-type]
                taken.append((limit, rest))
                over += max(ZERO, price - limit) * rest
                if price <= limit and not over:
                    continue
                lower = sum((max(ZERO, price * (1 - bill.cut) - t) * q for t, q in taken), ZERO) if bill.cut else over
                off = "" if lower == over else "A discount under the lines of the invoice makes up for it, at least in part."
                doubt = look or self._doubt(bill, line, "qty", "price", "amount") or off or next((f"The price is {n} times the one of the order, so it may be for {n}." for n in (100, 1000) if number(line, "amount") is None and price == limit * n), "")
                share = next((r for r in _TAXES if limit * (100 + r) / 100 == price), 0)
                notes = [*told, source if not doubt else "", f"The unit price on the invoice is for {_by_the(line)}." if _by_the(line) else "", f"It is exactly {share}% more, so ask whether tax is in the price." if share and not tiered else ""]
                where = bill.no or "the invoice"
                if tiered:
                    text = f"{called}: {count(qty or ZERO, unit)} at {_price(price)} on {where}. The order leaves {listed(at) or 'nothing'} for them, so {money(over, cur)} is too much."
                    ordered = listed(at)
                else:
                    text = f"{called}: {_price(price)} on {where}, but {_price(limit)} was ordered." + (f" That is {_price(price - limit)} too much for {count(qty, unit)}." if qty is not None else "")
                    ordered = _price(limit)
                self._find("price", (*key, bl.squeeze(bill.no), str(line["row"])), text, stake=over if qty is not None else None, look=doubt, currency=cur, facts={"price": _price(price), "ordered": ordered, "qty": count(qty or ZERO, unit)}, invoice=bill.no, bills=[(bill, line)], notes=notes, **base)  # type: ignore[arg-type]

    # the sums of one invoice

    def _add_up(self, bill: Bill) -> None:
        doc, cur = bill.doc, bill.currency
        who = (bl.name_key(bill.supplier), bl.squeeze(bill.no) or doc["file"])
        asked = self._asked(bill)
        for line in bill.lines:
            got = reckon(line)
            if got.right is None:
                continue
            of, said = bill.money_of(line), number(line, "amount") if number(line, "amount") is not None else number(line, "gross")
            less = f" less {line['discount']}" if line.get("discount") else ""
            price = number(line, "price") or ZERO
            self._find("sum", (*who, str(line["row"])), f"{bill.called}, {name_of(line)}: {count(number(line, 'qty') or ZERO)} times {_price(price)}{less} is {money(got.right, of)}, but the line says {money(said or ZERO, of)}." + ("" if got.over > 0 else " That is in your favour."),
                       stake=max(got.over, ZERO), look=self._doubt(bill, line, "qty", "price", "amount") or ("The total of the invoice does not ask for it." if asked else got.why), currency=of, supplier=bill.supplier, invoice=bill.no, po=line.get("po") or doc["po"], line=line, bills=[(bill, line)], notes=[bill.told], facts={"said": money(said or ZERO, of), "right": money(got.right, of), **({"shape": "cut", "off": str(line["discount"])} if less else {})})  # fmt: skip
        self._under_the_table(bill, who, cur if not bill.lines else bill.money_of(bill.lines[0]))

    @staticmethod
    def _way(bill: Bill, total: Decimal, lines: Decimal) -> tuple[tuple[Decimal, Decimal, Decimal] | None, list[tuple[Decimal, Decimal, Decimal]], list[tuple[str, Decimal]], list[tuple[Decimal | None, Decimal]], Decimal, Decimal, Decimal, Decimal]:
        """How the lines lead to the total: with which tax, charges and discount. Nothing when they do not. With all that stands under the table."""
        doc = bill.doc
        num = lambda k: bl.decimal(doc[k]) or ZERO  # noqa: E731
        rates = [(Decimal(r) if r else None, Decimal(v)) for r, v in doc.get("taxes", [])]
        taxes = [v for _, v in rates]
        line_tax = sum((number(x, "tax") or ZERO for x in bill.lines), ZERO)
        tax = sum(taxes, ZERO) if len(set(taxes)) == len(taxes) > 1 and taxes[-1] != sum(taxes[:-1], ZERO) else num("tax") or line_tax
        named = {bl.what_key(x.get("what", "")) for x in bill.lines}  # a charge that is a line of the table too is one charge
        charges = [(n, Decimal(v)) for n, v in doc.get("extras", []) if bl.what_key(n) not in named]
        more, rounding, off = sum((v for _, v in charges), ZERO), num("rounding"), abs(num("discount"))
        ways = [(t, m, o) for o in (off, ZERO) for m in (more, ZERO) for t in dict.fromkeys((tax, line_tax, *taxes, ZERO))]
        way = next(((t, m, o) for t, m, o in ways for r in (rounding, ZERO) if abs(total - (lines + t + m + r - o)) < CENT), None)
        return way, ways, charges, rates, tax, more, rounding, off

    def _discount(self, bill: Bill) -> None:
        """A discount under the lines that the total takes off belongs to every line, so nothing on it costs its full price."""
        total, lines = bl.decimal(bill.doc["total"]), bill.sum()
        if bill.doc["list"] or total is None or not lines or lines <= 0 or not bl.decimal(bill.doc["discount"]):
            return
        way = self._way(bill, total, lines)[0]
        if way and way[2]:
            bill.cut = min(way[2] / lines, Decimal(1))

    def _asked(self, bill: Bill) -> bool:
        """Whether the total counts the lines as they should be, and not as they are written."""
        total = bl.decimal(bill.doc["total"]) if not bill.doc["list"] else None
        if total is None:
            return False
        got = [(amount(x) or ZERO, reckon(x)) for x in bill.lines]
        if not any(r.over > 0 for _, r in got):
            return False
        tax, off = bl.decimal(bill.doc["tax"]) or ZERO, abs(bl.decimal(bill.doc["discount"]) or ZERO)
        should = sum((r.right if r.right is not None and r.over > 0 else a for a, r in got), ZERO)
        return any(abs(total - (should + t - o)) < CENT for t in (ZERO, tax) for o in (ZERO, off))

    def _under_the_table(self, bill: Bill, who: tuple[str, str], cur: str) -> None:
        """The total against the lines, the tax, the discount and the charges that stand under them."""
        doc = bill.doc
        total, lines = bl.decimal(doc["total"]), bill.sum()
        if self._asked(bill) or doc["list"] or total is None or lines is None or doc.get("total_currency") and doc["total_currency"] != cur:
            return
        way, ways, charges, rates, tax, more, rounding, off = self._way(bill, total, lines)
        taxes = [v for _, v in rates]
        full = lines + tax + more + rounding - off
        say: dict[str, Any] = {"currency": cur, "supplier": bill.supplier, "invoice": bill.no, "po": doc["po"], "docs": [doc], "bills": [(bill, x) for x in bill.lines]}
        doubt = bill.doubt or ("Not every line of the invoice could be read." if doc.get("lost") else "") or ("Another file has this invoice number with other lines, so it may be one invoice on two sheets." if bill.split else "") or (UNCLEAR if "total" in doc.get("unsure", []) else "") or next((s for x in bill.lines if (s := _shaky(x, "amount"))), "")
        if way is None:
            if cur == "MYR" and total % Decimal("0.05") == 0 and any(abs(total - (lines + t + m - o)) <= Decimal("0.02") for t, m, o in ways if o == off and m == more):
                doc["rounded"] = f"The total is rounded to 5 sen, by {total - full:+}."
                return
            if old := next((n for n, v in doc.get("others", []) if bl.OLD_DEBT.search(n) and abs(full + Decimal(v) - total) < CENT), ""):
                doc["rounded"] = f"{money(total - full, cur)} of the total is from before: {old}."
                return
            if charge := next(((n, Decimal(v)) for n, v in doc.get("others", []) if v and abs(full + Decimal(v) - total) < CENT and Decimal(v) > 0), None):
                self._charges(bill, [charge], cur, say, "No fixed word says what this is. Look at the invoice.")
                return
            hidden = next((r for r in _TAXES if not tax and total > full and abs(total - full * (100 + r) / 100) <= Decimal("0.02")), 0)
            parts = [f"lines {money(lines, cur)}", *([f"tax {money(tax, cur)}"] if tax else []), *([f"other charges {money(more, cur)}"] if more else []), *([f"rounding {money(rounding, cur)}"] if rounding else []), *([f"discount {money(-off, cur)}"] if off else [])]
            self._find("sum", (*who, "total"), f"{bill.called} says {money(total, cur)}, but it adds up to {money(full, cur)}" + (f" ({', '.join(parts)})" if len(parts) > 1 else "") + ("." if total > full else ". That is in your favour."),
                       stake=max(total - full, ZERO), look=doubt or (f"That is exactly {hidden}% more, so it may be tax that was not read." if hidden else ""), facts={"said": money(total, cur), "right": money(full, cur)}, notes=[bill.told, "" if tax else "No tax was found on it. If tax is part of the total, it is written in a way that was not read."], **say)  # fmt: skip
            return
        t, m, o = way
        under = bl.decimal(doc["subtotal"])
        taken = under is not None and abs(under + t + m + rounding - off - total) < CENT  # its own sums take it off: the prices of the lines have it in them
        if off and not o and not taken and not any(x.get("discount") for x in bill.lines) and not any(reckon(x).right is not None or number(x, "price") is None for x in bill.lines):
            self._find("sum", (*who, "discount"), f"{bill.called} names a discount of {money(off, cur)}, and its total of {money(total, cur)} does not take it off.", stake=off, look=doubt, facts={"shape": "discount", "off": money(off, cur), "said": money(total, cur), "right": money(total - off, cur)}, notes=[bill.told], **say)
        if t and taxes and all(r is not None and 0 < r <= 30 for r, _ in rates):
            rate = max(r for r, _ in rates if r is not None)
            on, slack = max(lines + more, under or ZERO), CENT * (len(bill.lines) + 1)
            right = (on * rate / 100).quantize(CENT, ROUND_HALF_UP)
            if t - right > slack:
                self._find("sum", (*who, "tax"), f"{bill.called} adds {money(t, cur)} tax. {bl.plain(rate)}% of {money(on, cur)} is {money(right, cur)}.", stake=t - right, look=doubt, facts={"shape": "tax", "said": money(t, cur), "right": money(right, cur), "rate": f"{bl.plain(rate)}%"}, notes=[bill.told], **say)
        if m:
            self._charges(bill, charges, cur, say, "")

    def _charges(self, bill: Bill, charges: Sequence[tuple[str, Decimal]], cur: str, say: Mapping[str, Any], look: str) -> None:
        """Freight, handling and the like under the table: in the total, and on no order."""
        if not self.has_orders:
            return
        pos = self._pos(bill, bill.lines[0])[0] if bill.lines else bill.doc["pos"]
        okeys = self._keys(pos, bill.supplier)
        by_kind: dict[str, list[tuple[str, Decimal]]] = defaultdict(list)
        for name, v in charges:
            by_kind[_charge(name)].append((name, v))
        for kind, mine in by_kind.items():
            name, whole = mine[0][0], sum((v for _, v in mine), ZERO)
            allowed, mentioned = self._charge_ordered(okeys, name)
            if whole <= allowed:
                if allowed and self.charged[(tuple(okeys), kind)] + whole > allowed:
                    look, allowed = "The order allows it once, and an earlier invoice has it too.", ZERO
                else:
                    self.charged[(tuple(okeys), kind)] += whole
                    continue
            else:
                self.charged[(tuple(okeys), kind)] += allowed
            doubt = look or self._not_sure(bill, None, pos, okeys) or (UNCLEAR if "total" in bill.doc.get("unsure", []) else "") or (f"The order speaks of {kind} and gives no amount for it." if mentioned else "")
            text = f"{bill.called} has {name} of {money(whole, cur)} under its lines, " + (f"and the order allows {money(allowed, cur)}." if allowed else f"which is not on {listed(pos) or 'any order in these files'}.")
            self._find("not_ordered", (bl.name_key(bill.supplier), bl.squeeze(bill.no) or bill.doc["file"], "charge", kind), text, stake=whole - allowed, look=doubt, line={"what": name}, facts={"shape": "charge", "price": money(whole, cur), "ordered": money(allowed, cur)} if allowed else {}, notes=[bill.told], **{**say, "po": listed(pos), "bills": []})  # type: ignore[arg-type]

    # what is left

    def _not_billed(self) -> None:
        if any(not b.credit for b in self.bills):
            by_po: dict[str, list[tuple[Group, Decimal]]] = defaultdict(list)
            for key, g in self.groups.items():
                rest = _came_sum(g) - sum((number(x, "qty") or ZERO for _, x in g.billed), ZERO)
                if g.came and rest > 0 and all(number(x, "qty") is not None for _, x in g.billed):
                    by_po[key[0]].append((g, rest))
            waiting = {f["item"] for f in self.findings if f["kind"] == "unmatched" and f["item"]}
            for po, rows in by_po.items():
                worth: dict[str, Decimal] = defaultdict(Decimal)
                for g, rest in rows:
                    d, x = g.orders[0]
                    if (p := paid_price(x)) is not None:
                        worth[x.get("currency") or d["currency"] or self.home] += p * rest
                first = rows[0][0]
                what = listed([f"{count(rest, g.orders[0][1].get('unit', ''))} {name_of(g.orders[0][1])}" for g, rest in rows[:4]] + ([f"{len(rows) - 4} more items"] if len(rows) > 4 else []))
                one = next(iter(worth.items())) if len(worth) == 1 else None
                self._find("not_billed", (po,), f"{first.po or 'Without an order number'}: {what} came and {'is' if len(rows) == 1 else 'are'} not billed yet." + (f" At the ordered price that is {money(one[1], one[0])}." if one else ""), stake=one[1] if one else None, currency=one[0] if one else "", supplier=self.supplier_of(*first.orders[0]), po=first.po, line=first.orders[0][1], orders=[g.orders[0] for g, _ in rows], came=[c for g, _ in rows for c in g.came],
                           notes=["An invoice line that could not be matched may be for this."] if any(g.orders[0][1].get("item") in waiting for g, _ in rows) else [])  # fmt: skip
        for doc, line in self.loose if self.has_orders else []:
            link = self._link(doc, line, [line["po"]] if line.get("po") else doc["pos"], self.supplier_of(doc, line))
            do = line.get("do") or doc["number"]
            self._find("unmatched", (bl.squeeze(do), item_of(line), str(line["row"]), doc["file"]), f"Delivery {do or 'without a number'}: {link.how or f'{name_of(line)} is not on any order in these files.'}", supplier=self.supplier_of(doc, line), po=line.get("po") or doc["po"], line=line, came=[(doc, line)], may=link.may)

    def _credits(self) -> None:
        given = [(b, b.lines) for b in self.bills if b.credit and not b.out] + self.given
        if not given:
            return
        open_ = [f for f in self.findings if KINDS[f["kind"]][1] and f["money"]]
        open_.sort(key=lambda f: f["look"])  # first off what is proven
        by_item, by_no = defaultdict(list), defaultdict(list)
        for f in open_:
            by_item[item_of(f)].append(f)
            for no in {bl.squeeze(c[1]) for e in f["sides"]["invoice"] for c in e["cells"] if c[0] == "Invoice" or c[0] == "Number"} | {bl.squeeze(f["invoice"])}:
                by_no[no].append(f)
        for bill, lines in given:
            rows = [(x, bill.money_of(x), abs(amount(x) or ZERO)) for x in lines] or [({}, c, abs(m)) for c, m in bill.whole().items()]
            left: dict[str, Decimal] = defaultdict(Decimal)
            whole: dict[str, Decimal] = defaultdict(Decimal)
            for line, cur, much in rows:
                rest = much
                whole[cur] += much
                ref = bl.squeeze((line.get("invoice") if "credit" in bill.doc["columns"] or bill.doc["list"] and bill.credit else "") or bill.doc.get("for_invoice", "") or "")
                item = item_of(line) if line else ""
                fits = lambda f, cur=cur, bill=bill: f["currency"] == cur and (not bill.supplier or not f["supplier"] or bl.name_key(f["supplier"]) == bl.name_key(bill.supplier))  # noqa: E731
                of_ref = by_no.get(ref, []) if ref else []
                hits = [f for f in by_item.get(item, []) if item and fits(f) and (not ref or any(f is x for x in of_ref))] or [f for f in of_ref if fits(f) and (not item or not f["item"])]
                for f in hits:
                    take = min(rest, Decimal(f["money"]))
                    if take <= 0:
                        continue
                    rest -= take
                    f["money"], f["credited"] = str((Decimal(f["money"]) - take).quantize(CENT)), str(Decimal(f.get("credited") or 0) + take)
                    f["notes"].append(f"{'Credit note' if bill.credit else 'Line'} {bill.no} gives back {money(take, cur)} of it." if bill.no else f"{bill.called} gives back {money(take, cur)} of it.")
                    f["sides"]["invoice"].append(evidence(bill.doc, line or None))
                left[cur] += rest
            for n, (cur, much) in enumerate((c, m) for c, m in left.items() if m > 0):
                self._find("credit", (bl.name_key(bill.supplier), bl.squeeze(bill.no) or bill.doc["file"], *([cur] if n else [])), f"{bill.called} gives back {money(whole[cur], cur)}" + (f", and {money(much, cur)} of it belongs to nothing found here." if much != whole[cur] else ", and it belongs to nothing found here.") + " Make sure that it is taken off a payment.", stake=much, currency=cur, supplier=bill.supplier, invoice=bill.no, docs=[bill.doc], bills=[(bill, x) for x in lines if bill.money_of(x) == cur])

    @staticmethod
    def _id(kind: str, key: Iterable[str]) -> str:
        return hashlib.sha256("\n".join([kind, *key]).encode()).hexdigest()[:16]

    def _answer(self) -> dict[str, Any]:
        rank = {k: n for n, k in enumerate(KINDS)}
        small: dict[str, list[Decimal]] = defaultdict(list)
        kept = []
        for f in self.findings:
            risk = KINDS[f["kind"]][1]
            if risk and f["money"] and ZERO < Decimal(f["money"]) <= self.tolerance and not f.get("credited"):
                small[f["currency"]].append(Decimal(f["money"]))
                continue
            wrong = bool(risk and (not f["money"] or Decimal(f["money"]) > 0))
            f["risk"], f["look"] = wrong and not f["look"], wrong and f["look"]
            kept.append(f)
        kept.sort(key=lambda f: (not f["risk"], not f["look"], not KINDS[f["kind"]][1], -Decimal(f["money"] or 0), rank[f["kind"]], f["say"]))
        bills = [b for b in self.bills if not b.credit]
        lines = [x for b in bills for x in b.lines]
        billed: dict[str, Decimal] = defaultdict(Decimal)
        for b in bills:
            for c, m in b.whole().items() if not b.out else ():
                billed[c] += m
        return {
            "suppliers": self._per_supplier(kept), "findings": kept, "small": [{"currency": c, "count": len(v), "money": str(sum(v, ZERO))} for c, v in sorted(small.items())], "once": list(dict.fromkeys(self.counted_once)), "repeats": list(dict.fromkeys(self.repeats)),
            "counts": {"orders": len({g.key for g in self.groups.values()}), "order_lines": sum(len(g.orders) for g in self.groups.values()), "deliveries": sum(1 for _ in bl.lines_of(self.docs, bl.DELIVERY)), "invoices": len({(bl.name_key(b.supplier), bl.squeeze(b.no) or b.key) for b in bills}), "invoice_lines": len(lines), "matched": sum(1 for x in lines if x["id"] in self.linked), "credits": sum(1 for b in self.bills if b.credit)},
            "billed": [{"currency": c, "money": str(m)} for c, m in sorted(billed.items())], "not_checked": [*([] if self.has_orders else ["There are no orders among these files, so prices and what was ordered were not checked."]), *([] if self.has_came else ["There are no deliveries among these files, so what came was not checked."]), *([] if bills else ["There is no supplier invoice among these files, so there is nothing to check yet."])],
        }  # fmt: skip


    def _per_supplier(self, findings: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """For each supplier and currency: what their invoices ask for, what their credit notes give back, and how much of it could not
        be read or held against anything. ``bills_make.to_pay`` takes off what is in dispute."""
        rows: dict[tuple[str, str], dict[str, Any]] = {}
        said = {f["line"] for f in findings if f["kind"] == "not_ordered"}
        for b in self.bills:
            if b.out and (b.credit or not b.twice):
                continue
            whole = b.whole()
            for currency in whole or {b.currency: ZERO}:
                row = rows.setdefault((bl.name_key(b.supplier), currency), {"supplier": b.supplier, "currency": currency, "billed": ZERO, "credits": ZERO, "unread": 0, "unchecked": 0, "numbers": []})
                much = whole.get(currency)
                if b.credit:
                    row["credits"] += abs(much or ZERO)
                else:
                    row["billed"] += much or ZERO
                    if b.no and b.no not in row["numbers"] and len(row["numbers"]) < 200:
                        row["numbers"].append(b.no)
                    row["unchecked"] += sum(1 for x in b.lines if b.money_of(x) == currency and x["id"] not in self.linked and x["id"] not in said)
                no_total = b.doc["list"] or bl.decimal(b.doc["total"]) is None
                if much is None or no_total and any(amount(x) is None for x in b.lines if b.money_of(x) == currency):
                    row["unread"] += 1
        return [{**r, "billed": str(r["billed"].quantize(CENT, ROUND_HALF_UP)), "credits": str(r["credits"].quantize(CENT, ROUND_HALF_UP))} for _, r in sorted(rows.items())]


# -- small pieces ------------------------------------------------------------------------------------


def po_key(po: str) -> str:
    """PO-2601, PO 2601 and 2601 are one order: "PO" is the word for it."""
    key = bl.squeeze(po)
    return key[2:] if key.startswith("po") and key[2:3].isdigit() else key


def item_of(line: Mapping[str, Any]) -> str:
    return bl.code_key(line.get("item") or "") or ("=" + bl.what_key(line.get("what") or ""))


def name_of(line: Mapping[str, Any]) -> str:
    return f"{line['item']} ({line['what']})" if line.get("item") and line.get("what") else line.get("item") or line.get("what") or "an item without a name"


def listed(names: Iterable[str]) -> str:
    got = [n for n in dict.fromkeys(names) if n]
    return got[0] if len(got) == 1 else f"{', '.join(got[:-1])} and {got[-1]}" if len(got) < 7 and got else f"{', '.join(got[:5])} and {len(got) - 5} more" if got else ""


def _got(line: Mapping[str, Any]) -> Decimal:
    return (number(line, "got") or ZERO) - (number(line, "rejected") or ZERO)


def _came_sum(g: Group) -> Decimal:
    return sum((_got(x) for _, x in g.came), ZERO)


def _shaky(line: Mapping[str, Any], *fields: str) -> str:
    """Why one of these cells, or what says which item and order the line is of, cannot be relied on."""
    if set(line.get("unsure") or ()) & {*fields, "item", "po"}:
        return UNCLEAR
    return TWO_WAYS if set(line.get("open") or ()) & set(fields) else ""


def _dearest(line: Mapping[str, Any]) -> Decimal | None:
    """The price of a line of an order. When its amount shows that the price was rounded, the amount says it."""
    got, qty, whole = reckon(line), number(line, "qty"), number(line, "amount")
    if got.unit is not None and got.over > 0 and qty and whole is not None and not line.get("discount"):
        return max(got.unit, whole / qty) if abs(whole / qty - got.unit) < Decimal("0.01") else got.unit
    return got.unit


@lru_cache(maxsize=50_000)
def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def _last(rows: Sequence[tuple[Bill, bl.Line]], above: Decimal) -> dict[int, Decimal]:
    """Whose quantity is above: the newest invoices, from the last one back."""
    out: dict[int, Decimal] = {}
    for _, line in reversed(rows):
        take = min(above, max(number(line, "qty") or ZERO, ZERO))
        if take > 0:
            out[id(line)] = take
            above -= take
    return out


def _sums(whole: Mapping[str, Decimal]) -> str:
    return listed(money(m, c) for c, m in whole.items())


def _lines_key(bill: Bill) -> Any:
    return tuple(sorted((item_of(x), str(_plain(number(x, "qty"))), str(_plain(amount(x))), bill.money_of(x)) for x in bill.lines))


def _plain(value: Decimal | None) -> str:
    return "" if value is None else bl.plain(value)


def _by_currency(rows: Iterable[tuple[str, Decimal | None]]) -> dict[str, Decimal]:
    out: dict[str, Decimal] = defaultdict(Decimal)
    for c, m in rows:
        if m is not None:
            out[c] += m
    return out


_SHOWN = (("item", "Item code"), ("what", "Description"), ("po", "Order"), ("do", "Delivery"), ("invoice", "Invoice"), ("credit", "Credit note"), ("date", "Date"), ("qty", "Quantity"), ("got", "Came"), ("rejected", "Sent back"), ("unit", "Unit"), ("price", "Unit price"), ("discount", "Discount"), ("amount", "Amount"), ("currency", "Currency"))


def evidence(doc: Mapping[str, Any], line: Mapping[str, Any] | None) -> dict[str, Any]:
    """One source as the page shows it: the file, the place in it, and what was read there."""
    kind = doc["kind"]
    if line is None:
        cells = [["Number", doc["number"]], ["Supplier", doc["supplier"]], ["Order", doc["po"]], ["Date", doc["date"]], ["Total", doc["total"]], ["Currency", doc["currency"]]]
        check = [n for n, k in (("Number", "number"), ("Order", "po"), ("Date", "date"), ("Total", "total")) if k in doc.get("unsure", [])]
    else:
        full = {**line, "po": line.get("po") or (doc["number"] if kind == bl.ORDER else doc["po"]), "do": line.get("do") or (doc["number"] if kind == bl.DELIVERY else doc["do"]), "invoice": line.get("invoice") or (doc["number"] if kind in {bl.INVOICE, bl.CREDIT} else ""), "date": line.get("date") or doc["date"], "currency": line.get("currency") or doc["currency"]}
        cells = [[n, str(full.get(k) or "")] for k, n in _SHOWN]
        check = [n for k, n in _SHOWN if k in line.get("unsure", [])]
    return {"doc": doc["id"], "file": doc["file"], "name": doc["name"], "kind": kind, "where": bl.where(doc, line) if line else doc["place"], "page": (line or {}).get("page") or (doc["pages"][0] if doc["pages"] else 0), "how": doc["how"], "line": (line or {}).get("id", ""), "cells": [c for c in cells if c[1]], "check": check}


def run(docs: Sequence[bl.Doc], settings: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """``settings``: ``home`` (the currency where none is written), ``tolerance`` (an amount, 0 when not set) and ``same``
    ({id of a line: item of an order} as a person confirmed)."""
    return Match(docs, settings or {}).run()


def at_stake(findings: Iterable[Mapping[str, Any]]) -> dict[str, Decimal]:
    return _by_currency((f["currency"], bl.decimal(f["money"])) for f in findings if f.get("risk") and f["money"])
