"""Orders, deliveries and supplier invoices held against each other. Exact decimals, fixed rules, no model.

A line of an invoice is put to a line of an order by the item code on the order it names. Without a code on the invoice it is the
order and exactly the same description. Anything weaker is a suggestion: it is shown, a person says "the same", and until then
the line counts as not checked. The money of one ringgit is counted once, whichever ways it is wrong:

1. an invoice that came twice counts whole, and nothing else is said of it;
2. so does a line that was never ordered;
3. what was billed above what came, or above what was ordered, counts at the billed price;
4. a price that is too high counts for the rest of the quantity;
5. a wrong sum counts only by what the total says above its own lines.

Credit notes are taken off what they belong to. Currencies are never added together.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from difflib import SequenceMatcher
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

    @property
    def called(self) -> str:
        return f"{'Credit note' if self.credit else 'Invoice'} {self.no}" if self.no else f"The {'credit note' if self.credit else 'invoice'} without a number in {self.doc['name']}"

    def sum(self) -> Decimal | None:
        got = [amount(x) for x in self.lines]
        return sum((g for g in got if g is not None), ZERO) if got and all(g is not None for g in got) else None


@dataclass
class Group:
    """One item of one order, with everything that says something about it."""

    po: str
    item: str
    orders: list[tuple[bl.Doc, bl.Line]] = field(default_factory=list)
    came: list[tuple[bl.Doc, bl.Line]] = field(default_factory=list)
    billed: list[tuple[Bill, bl.Line]] = field(default_factory=list)


def number(line: Mapping[str, Any], name: str) -> Decimal | None:
    return bl.decimal(line.get(name))


def amount(line: Mapping[str, Any]) -> Decimal | None:
    got = number(line, "amount")
    if got is not None:
        return got
    qty, price = number(line, "qty"), number(line, "price")
    return (qty * price).quantize(CENT, ROUND_HALF_UP) if qty is not None and price is not None else None


def paid_price(line: Mapping[str, Any]) -> Decimal | None:
    """What one unit really costs on this line: with a discount, or a price for 100, the amount says it."""
    qty, price, whole = number(line, "qty"), number(line, "price"), number(line, "amount")
    if qty and whole is not None and (price is None or line.get("discount") or _by_the(line)):
        return whole / qty
    return price


def _by_the(line: Mapping[str, Any]) -> int:
    """100 or 1000 when the unit price is for that many: the amount shows it."""
    qty, price, whole = number(line, "qty"), number(line, "price"), number(line, "amount")
    if not qty or not price or not whole:
        return 0
    return next((n for n in (100, 1000) if abs(qty * price / n - whole) < CENT), 0)


def _wrong_product(line: Mapping[str, Any]) -> Decimal | None:
    """How much the amount of a line is above quantity times price. Rounded to the cent either way, with its tax or its discount is right."""
    qty, price, whole = number(line, "qty"), number(line, "price"), number(line, "amount")
    if qty is None or price is None or whole is None or line.get("discount") or _by_the(line):
        return None
    right = qty * price
    tax, rate = number(line, "tax"), number(line, "tax_rate")
    allowed = [right, *([right + tax] if tax is not None else []), *([right * (100 + rate) / 100] if rate is not None else [])]
    return None if any(abs(whole - a) < CENT for a in allowed) else whole - right


# -- putting lines to orders ---------------------------------------------------------------------


class Match:
    def __init__(self, docs: Sequence[bl.Doc], settings: Mapping[str, Any]) -> None:
        self.docs, self.home = list(docs), str(settings.get("home") or "MYR")
        self.tolerance = bl.decimal(settings.get("tolerance")) or ZERO
        self.same: Mapping[str, str] = settings.get("same") or {}
        self.findings: list[dict[str, Any]] = []
        self.counted_once: list[str] = []
        self.groups: dict[tuple[str, str], Group] = {}
        self.loose: list[tuple[bl.Doc, bl.Line]] = []
        self.linked: dict[str, tuple[str, str]] = {}  # line id -> group
        self._orders()
        self.has_orders = bool(self.groups)
        self._codes_in_words()
        self.known = self._suppliers()
        self._came()
        self.has_came = any(d["kind"] == bl.DELIVERY and d["lines"] for d in self.docs)
        self.bills = self._bills()

    # orders

    def _orders(self) -> None:
        self.by_po: dict[str, dict[str, Group]] = defaultdict(dict)
        self.by_item: dict[str, list[Group]] = defaultdict(list)
        self.by_what: dict[tuple[str, str], list[Group]] = defaultdict(list)
        self.by_alt: dict[tuple[str, str], list[Group]] = defaultdict(list)
        self.loose_codes: dict[str, list[Group]] = defaultdict(list)
        self.called: dict[str, str] = {}
        self.prices: dict[str, list[tuple[bl.Doc, bl.Line]]] = defaultdict(list)
        seen: dict[tuple[str, str], str] = {}
        for doc, line in bl.lines_of(self.docs, bl.PRICES):
            if line.get("item"):
                self.prices[bl.code_key(line["item"])].append((doc, line))
        for doc, line in bl.lines_of(self.docs, bl.ORDER):
            po = line.get("po") or doc["number"] or doc["po"]
            key, item = po_key(po), item_of(line)
            if line.get("again"):
                self.counted_once.append(f"{doc['name']}, row {line['row']} repeats row {line['again']} exactly and was counted once.")
                continue
            if seen.setdefault((key, item), doc["id"]) != doc["id"] and po:
                first = self.groups[(key, item)].orders[0]
                if any(number(line, f) != number(first[1], f) for f in ("qty", "price")):
                    self._find("unmatched", (key, item, "two orders"), f"{po}: {name_of(line)} stands in two places with different figures. The one in {first[0]['name']} was used.", orders=[first, (doc, line)], po=po, line=line)
                continue
            group = self.groups.get((key, item))
            if group is None:
                group = self.groups[(key, item)] = Group(po, item)
                self.by_po[key][item] = group
                self.by_item[item].append(group)
                if line.get("item"):
                    self.loose_codes[bl.squeeze(line["item"])].append(group)
                if line.get("what"):
                    self.by_what[(key, bl.what_key(line["what"]))].append(group)
                if line.get("alt"):
                    self.by_alt[(key, bl.code_key(line["alt"]))].append(group)
            group.orders.append((doc, line))
            self.called.setdefault(key, po)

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
            on_page = [v for k, v in self.known.items() if len(k) >= 6 and k in doc.get("said", "")]
            if len(on_page) == 1:
                return on_page[0]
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
        seen: dict[tuple[str, str], tuple[bl.Doc, bl.Line]] = {}
        self.do_po: dict[str, set[str]] = defaultdict(set)
        for doc, line in bl.lines_of(self.docs, bl.DELIVERY):
            do = line.get("do") or doc["number"]
            if line.get("again"):
                self.counted_once.append(f"{doc['name']}, row {line['row']} repeats row {line['again']} exactly and was counted once.")
                continue
            if do:
                first = seen.setdefault((bl.squeeze(do), item_of(line)), (doc, line))
                if first[0]["id"] != doc["id"]:
                    if number(line, "got") != number(first[1], "got"):
                        self._find("unmatched", (bl.squeeze(do), item_of(line), "two deliveries"), f"{do}: {name_of(line)} stands in two places with different quantities. The one in {first[0]['name']} was used.", came=[first, (doc, line)], line=line)
                    else:
                        self.counted_once.append(f"{do} stands in {first[0]['name']} and in {doc['name']}. It was counted once.")
                    continue
                if po := line.get("po") or doc["po"]:
                    self.do_po[bl.squeeze(do)].add(po)
            group, _, _ = self._link(doc, line, [line["po"]] if line.get("po") else doc["pos"], self.supplier_of(doc, line))
            if group is None:
                self.loose.append((doc, line))
            else:
                group.came.append((doc, line))
                self.linked[line["id"]] = (po_key(group.po), group.item)

    # invoices

    def _bills(self) -> list[Bill]:
        out: dict[tuple[str, str, str], Bill] = {}
        for doc in self.docs:
            if doc["kind"] not in {bl.INVOICE, bl.CREDIT}:
                continue
            if not doc["lines"]:
                bill = Bill(doc["id"], doc, doc["number"], self.supplier_of(doc), doc["date"], doc["currency"] or self.home, credit=doc["kind"] == bl.CREDIT)
                out[(doc["id"], "", "")] = bill
            for line in doc["lines"]:
                no, supplier = (line.get("invoice") if doc["list"] else doc["number"] or line.get("invoice")) or "", self.supplier_of(doc, line)
                key = (doc["id"], bl.squeeze(no) or (f"row{line['row']}" if doc["list"] else ""), bl.name_key(supplier))
                if key not in out:
                    out[key] = Bill("|".join(key), doc, no, supplier, line.get("date") or doc["date"], line.get("currency") or doc["currency"] or self.home, credit=doc["kind"] == bl.CREDIT)
                out[key].lines.append(line)
        return sorted(out.values(), key=lambda b: (b.date or "9999", b.no, b.key))

    # one line to one item of one order

    def _link(self, doc: bl.Doc, line: bl.Line, pos: Sequence[str], supplier: str) -> tuple[Group | None, str, list[Group]]:
        """(the item of the order, how or why not, what it may be)."""
        if said := self.same.get(line["id"]):
            po, _, item = said.partition("|")
            if group := self.groups.get((po, item)):
                return group, "You said that it is the same.", []
        code, what = bl.code_key(line.get("item", "")), bl.what_key(line.get("what", ""))
        keys = [k for p in pos if (k := po_key(p)) in self.by_po]
        named = ", ".join(pos)
        if pos and not keys:
            may = [g for g in self.by_item.get(code, []) if code] or [g for g in self.loose_codes.get(bl.squeeze(line.get("item", "")), []) if code]
            return None, f"Order {named} is not in these files.", may[:5]
        if keys:
            for found, how in (
                ([self.by_po[k][code] for k in keys if code and code in self.by_po[k]], ""), ([g for k in keys if code for g in self.by_alt.get((k, code), [])], "Matched by the supplier's code on the order."),
                ([g for k in keys if what for g in self.by_what.get((k, what), [])], "Matched by the order number and the same description."),
            ):  # fmt: skip
                if len(found) == 1:
                    return found[0], how, []
                if len(found) > 1:
                    return None, f"{name_of(line)} is on {len(found)} lines of {named}.", found[:5]
            may = self._like(line, keys)
            elsewhere = [g for g in self.by_item.get(code, []) if code and self._may_be(g, supplier)]
            if elsewhere:
                return None, f"{name_of(line)} is not on {named}, but it is on {listed(g.po for g in elsewhere)}.", elsewhere[:5]
            return None, f"{name_of(line)} is not on {named}, but something like it is." if may else "", may
        mine = [g for g in self.by_item.get(code, []) if code and self._may_be(g, supplier)]
        if len(mine) == 1:
            return mine[0], f"No order number stands there. {mine[0].po or 'One order'} is the only order with this item.", []
        if mine:
            return None, f"No order number stands there, and {name_of(line)} is on {listed(g.po for g in mine)}.", mine[:5]
        others = self.by_item.get(code, []) if code else []
        if others:
            return None, f"No order number stands there, and {name_of(line)} was ordered from another supplier.", others[:5]
        may = self.loose_codes.get(bl.squeeze(line.get("item", "")), []) if code else []
        return None, "No order number stands there, but something like it was ordered." if may else "", may[:5]

    def _may_be(self, group: Group, supplier: str) -> bool:
        """False only when both suppliers are known and are not one."""
        doc, line = group.orders[0]
        theirs = self.supplier_of(doc, line)
        return not supplier or not theirs or bl.name_key(theirs) == bl.name_key(supplier)

    def _like(self, line: bl.Line, keys: Sequence[str]) -> list[Group]:
        """What is close, the closest first. Only ever shown."""
        code, what, out = bl.squeeze(line.get("item", "")), bl.what_key(line.get("what", "")), []
        for key in keys:
            for item, group in list(self.by_po[key].items())[:400]:
                there = bl.what_key(group.orders[0][1].get("what", ""))
                score = 1.0 if code and bl.squeeze(item) == code else 0.0
                if what and there:
                    score = max(score, SequenceMatcher(None, what, there, autojunk=False).ratio(), 0.8 if min(len(what), len(there)) > 3 and (what in there or there in what) else 0.0)
                if code and len(code) > 3:
                    score = max(score, SequenceMatcher(None, code, bl.squeeze(item), autojunk=False).ratio() - 0.1)
                if score >= 0.72:
                    out.append((score, group))
        return [g for _, g in sorted(out, key=lambda x: -x[0])[:3]]

    # -- findings -------------------------------------------------------------------------

    def _find(self, kind: str, key: Iterable[str], say: str, *, stake: Decimal | None = None, currency: str = "", supplier: str = "", invoice: str = "", po: str = "", line: Mapping[str, Any] | None = None, bills: Sequence[tuple[Any, bl.Line]] = (), orders: Sequence[tuple[bl.Doc, bl.Line]] = (), came: Sequence[tuple[bl.Doc, bl.Line]] = (), notes: Iterable[str] = (), may: Sequence[Group] = (), docs: Sequence[bl.Doc] = (), facts: Mapping[str, str] | None = None) -> dict[str, Any]:
        sides = {"invoice": [evidence(b.doc if isinstance(b, Bill) else b, x) for b, x in bills[:MOST_SHOWN]] + [evidence(d, None) for d in docs], "order": [evidence(d, x) for d, x in orders[:MOST_SHOWN]], "delivery": [evidence(d, x) for d, x in came[:MOST_SHOWN]]}
        found = {
            "id": hashlib.sha256("\n".join([kind, *key]).encode()).hexdigest()[:16], "kind": kind, "say": say, "money": "" if stake is None else str(stake.quantize(CENT, ROUND_HALF_UP)), "currency": currency if stake is not None else "", "supplier": supplier, "invoice": invoice, "po": po, "item": (line or {}).get("item", ""), "what": (line or {}).get("what", ""),
            "sides": sides, "notes": [n for n in notes if n], "may": [{"key": f"{po_key(g.po)}|{g.item}", "say": f"{g.po}: {name_of(g.orders[0][1])}"} for g in may], "line": (line or {}).get("id", ""), "facts": dict(facts or {}), "more": max(0, len(bills) - MOST_SHOWN) + max(0, len(orders) - MOST_SHOWN) + max(0, len(came) - MOST_SHOWN),
            "check": any(e["check"] for side in sides.values() for e in side),
        }  # fmt: skip
        self.findings.append(found)
        return found

    def run(self) -> dict[str, Any]:
        self._same_number()
        for bill in self.bills:
            if not bill.credit and not bill.out:
                self._place(bill)
        self._same_lines()
        for group in self.groups.values():
            if group.billed:
                self._weigh(group)
        for bill in self.bills:
            if not bill.credit and not bill.out:
                self._add_up(bill)
        self._not_billed()
        self._credits()
        return self._answer()

    def _same_number(self) -> None:
        by_no: dict[str, list[Bill]] = defaultdict(list)
        for bill in self.bills:
            for x in [x for x in bill.lines if x.get("again") and not bill.credit]:
                bill.lines.remove(x)
                self._find("twice", (bl.name_key(bill.supplier), bl.squeeze(bill.no), str(x["row"])), f"{bill.called} has {name_of(x)} on two rows that are exactly the same, {x['again']} and {x['row']}.", stake=amount(x), currency=x.get("currency") or bill.currency, supplier=bill.supplier, invoice=bill.no, po=x.get("po", ""), line=x, facts={"rows": f"{x['again']}, {x['row']}"}, bills=[(bill, next((y for y in bill.lines if y["row"] == x["again"]), x)), (bill, x)])
            if bill.no:
                by_no[bl.squeeze(bill.no)].append(bill)
        for same in by_no.values():
            for n, bill in enumerate(same):
                first = next((b for b in same[:n] if not b.out and b.credit == bill.credit and (bl.name_key(b.supplier) == bl.name_key(bill.supplier) or not b.supplier or not bill.supplier)), None)
                if first is None or bill.credit and first.doc["file"] == bill.doc["file"]:
                    continue
                if first.doc["list"] or bill.doc["list"]:  # a list of invoices beside the invoice itself is one invoice seen twice, not two
                    self._list_and_paper(first, bill)
                elif bill.credit:
                    bill.out = True
                else:
                    bill.out = True
                    whole = _total(bill)
                    self._find("twice", (bl.name_key(bill.supplier), bl.squeeze(bill.no), "same number"), f"{bill.called} came twice: in {first.doc['name']} and in {bill.doc['name']}." if first.doc["file"] != bill.doc["file"] else f"{bill.called} stands twice in {bill.doc['name']}.", stake=whole, currency=bill.currency, supplier=bill.supplier or first.supplier, invoice=bill.no, po=bill.doc["po"], docs=[first.doc, bill.doc], facts={"first": bill.no},
                               notes=["Their lines are not the same. It may be a corrected invoice, so ask which one counts."] if _lines_key(first) != _lines_key(bill) else ["If these are two pictures of one paper, tick it as fine."])  # fmt: skip

    def _list_and_paper(self, first: Bill, bill: Bill) -> None:
        keep, drop = (bill, first) if first.doc["list"] and not bill.doc["list"] else (first, bill)
        a, b = _total(keep), _total(drop)
        drop.out = True
        if a is not None and b is not None and a != b and keep.sum() != b:
            self._find("unmatched", (bl.name_key(keep.supplier), bl.squeeze(keep.no), "two sums"), f"{keep.called} is {money(a, keep.currency)} in {keep.doc['name']} and {money(b, drop.currency)} in {drop.doc['name']}. The first was used.", supplier=keep.supplier, invoice=keep.no, docs=[keep.doc], bills=[(drop, x) for x in drop.lines])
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

    def _place(self, bill: Bill) -> None:
        if not bill.lines:
            total = bl.decimal(bill.doc["total"])
            self._find("unmatched", (bl.name_key(bill.supplier), bl.squeeze(bill.no) or bill.doc["file"], "no lines"), f"{bill.called} was not checked, because no line with an item could be read in it.", stake=total, currency=bill.currency, supplier=bill.supplier, invoice=bill.no, docs=[bill.doc])
            return
        for line in bill.lines:
            whole, cur = amount(line), line.get("currency") or bill.currency
            say = {"supplier": bill.supplier, "invoice": bill.no, "line": line, "bills": [(bill, line)], "currency": cur}
            if not self.has_orders:
                continue
            pos, via = self._pos(bill, line)
            group, how, may = self._link(bill.doc, line, pos, bill.supplier)
            if group is not None:
                group.billed.append((bill, line))
                self.linked[line["id"]] = (po_key(group.po), group.item)
                line["matched"] = " ".join(x for x in (via, how) if x)
                continue
            key = (bl.name_key(bill.supplier), bl.squeeze(bill.no) or bill.doc["file"], item_of(line), str(line["row"]))
            if how:
                self._find("unmatched", key, f"{bill.called}: {how}", stake=whole, po=listed(pos), may=may, notes=[via], **say)  # type: ignore[arg-type]
            elif whole is not None and whole < 0:
                self._find("credit", key, f"{bill.called} takes off {money(-whole, cur)} for {name_of(line)}, which stands on no order.", po=listed(pos), **{**say, "currency": ""})  # type: ignore[arg-type]
            else:
                self._find("not_ordered", key, f"{bill.called} has {name_of(line)}, which is not on {listed(pos) or 'any order in these files'}.", stake=whole, po=listed(pos), notes=[via], **say)  # type: ignore[arg-type]

    def _same_lines(self) -> None:
        """Another number, the same supplier, the same lines and the same money. Part deliveries look the same too, so it only counts
        when nothing that was ordered and came is left for the second one."""
        seen: dict[Any, Bill] = {}
        for bill in self.bills:
            if bill.out or bill.credit or not bill.lines or not bill.supplier or (_total(bill) or ZERO) <= 0:
                continue
            key = (bl.name_key(bill.supplier), bill.currency, po_key(listed(self._pos(bill, bill.lines[0])[0])), _lines_key(bill))
            first = seen.setdefault(key, bill)
            if first is bill or first.no == bill.no and first.doc["id"] == bill.doc["id"]:
                continue
            groups = [self.groups[self.linked[x["id"]]] for x in bill.lines if x["id"] in self.linked]
            if groups and not all(_all_above(g, bill, self.has_came) for g in groups):
                continue
            bill.out = True
            for group in groups:
                group.billed = [(b, x) for b, x in group.billed if b is not bill]
            mine = {x["id"] for x in bill.lines}
            self.findings = [f for f in self.findings if f["line"] not in mine]
            unsure = [] if groups else ["No order or delivery says whether both are right."]
            self._find("twice", (bl.name_key(bill.supplier), bl.squeeze(first.no), bl.squeeze(bill.no)), f"Invoices {first.no or 'without a number'} and {bill.no or 'without a number'} have the same lines and the same amount" + (f", both for {bill.doc['po']}." if bill.doc["po"] else "."), stake=_total(bill), currency=bill.currency, supplier=bill.supplier, invoice=bill.no, po=bill.doc["po"], docs=[first.doc, bill.doc], notes=unsure, facts={"first": first.no})

    def _weigh(self, g: Group) -> None:
        order_doc, order = g.orders[0]
        supplier, called = g.billed[0][0].supplier, name_of(order)
        base: dict[str, Any] = {"supplier": supplier, "po": g.po, "line": order, "orders": g.orders, "came": g.came}
        key = (po_key(g.po), g.item)
        no = listed(b.no for b, _ in g.billed)
        units = lambda rows: {bl.unit_key(x["unit"]) for _, x in rows if x.get("unit")}  # noqa: E731
        ordered_in, billed_in, came_in = units(g.orders), units(g.billed), units(g.came)
        told = [x["matched"] for _, x in g.billed if x.get("matched")]
        theirs = self.supplier_of(order_doc, order)
        if theirs and supplier and bl.name_key(theirs) != bl.name_key(supplier):
            told.append(f"The order names {theirs}, the invoice {supplier}.")
        unit = order.get("unit") or next((x["unit"] for _, x in g.billed if x.get("unit")), "")
        priced, counted = True, True
        if ordered_in and billed_in and ordered_in != billed_in:
            priced = counted = False
            self._find("differs", (*key, "unit"), f"{called} on {g.po or 'the order'} is in {listed(sorted(ordered_in))} and on invoice {no} in {listed(sorted(billed_in))}, so quantity and price were not compared.", invoice=no, bills=g.billed, notes=told, **base)
        qtys = [number(x, "qty") for _, x in g.billed]
        if any(q is None for q in qtys):
            counted = False
            self._find("unmatched", (*key, "no quantity"), f"Invoice {no} gives no quantity for {called}, so it was not held against the order and the deliveries.", invoice=no, bills=g.billed, notes=told, **base)
        billed = sum((q for q in qtys if q is not None), ZERO)
        excess_came = excess_ordered = ZERO
        if counted and self.has_came:
            if came_in and billed_in and came_in != billed_in:
                self._find("differs", (*key, "unit came"), f"{called} came in {listed(sorted(came_in))} and was billed in {listed(sorted(billed_in))}, so the quantities were not compared.", invoice=no, bills=g.billed, notes=told, **base)
            else:
                excess_came = max(ZERO, billed - _came_sum(g))
        ordered = [number(x, "qty") for _, x in g.orders]
        if counted and all(q is not None for q in ordered):
            excess_ordered = max(ZERO, billed - sum((q for q in ordered if q is not None), ZERO))
        above = max(excess_came, excess_ordered)
        parts = _last(g.billed, above)
        by_currency = {x.get("currency") or b.currency for b, x in g.billed}
        currency = by_currency.pop() if len(by_currency) == 1 else ""
        worth = lambda n: sum((q * (paid_price(x) or ZERO) for (_, x), q in _last(g.billed, n)), ZERO) if currency else None  # noqa: E731
        tipped = listed(dict.fromkeys(b.no for (b, _), q in parts if q))
        if excess_came:
            came, maybe = _came_sum(g), [x for _, x in self.loose if item_of(x) == g.item]
            say = f"{called}: billed {count(billed, unit)}, but {f'only {count(came, unit)} came' if came else 'no delivery of it is in these files'}." + (f" The order was for {count(billed - excess_ordered, unit)}." if excess_ordered else "")
            if maybe:
                told = [*told, f"Another delivery of {count(sum((number(x, 'got') or ZERO for x in maybe), ZERO), unit)} could not be put to an order. It may be this one."]
            self._find("over_delivered", key, say, facts={"billed": count(billed, unit), "came": count(came, unit), "above": count(excess_came, unit)}, stake=worth(excess_came), currency=currency, invoice=tipped or no, bills=g.billed, notes=told, **base)
        if excess_ordered > excess_came:
            rest = excess_ordered - excess_came
            self._find("over_ordered", key, f"{called}: billed {count(billed, unit)}, but {count(billed - excess_ordered, unit)} were ordered.", facts={"billed": count(billed, unit), "ordered": count(billed - excess_ordered, unit), "above": count(rest, unit)}, stake=worth(excess_ordered) - worth(excess_came) if currency else None, currency=currency, invoice=tipped or no, bills=g.billed, notes=[*told, f"The money is for the {count(rest, unit)} that are not counted above as not come." if excess_came else ""], **base)  # type: ignore[operator]
        if priced:
            self._prices(g, {id(x): q for (_, x), q in parts}, unit, told, base)

    def _prices(self, g: Group, above: Mapping[int, Decimal], unit: str, told: list[str], base: Mapping[str, Any]) -> None:
        key, called = (po_key(g.po), g.item), name_of(g.orders[0][1])
        asked = [(p, x.get("currency") or d["currency"] or self.home) for d, x in g.orders if (p := paid_price(x)) is not None]
        source = ""
        if not asked:
            asked = [(p, x.get("currency") or d["currency"] or self.home) for d, x in self.prices.get(g.item, []) if (p := number(x, "price")) is not None and self._may_be(g, x.get("supplier") or d["supplier"])]
            source = "The order has no price, so the price list was used." if asked else ""
        for bill, line in g.billed:
            price, cur, qty = paid_price(line), line.get("currency") or bill.currency, number(line, "qty")
            if price is None or qty is not None and qty <= 0:
                continue
            mine = {**base, "bills": [(bill, line)], "invoice": bill.no, "notes": [*told, source, f"The unit price on the invoice is for {_by_the(line)}." if _by_the(line) else ""]}
            here = [p for p, c in asked if c == cur]
            if not asked:
                self._find("differs", (*key, bl.squeeze(bill.no), "no price"), f"{called}: the order has no price, so {_price(price)} on {bill.called[0].lower() + bill.called[1:]} was not checked.", **mine)
            elif not here:
                self._find("differs", (*key, bl.squeeze(bill.no), "currency"), f"{called} was ordered in {listed(sorted({SIGN.get(c, c) for _, c in asked}))} and is billed in {SIGN.get(cur, cur)} on {bill.no or 'the invoice'}, so the prices were not compared.", **mine)
            elif price > max(here):
                rest = (qty or ZERO) - above.get(id(line), ZERO)
                stake = (price - max(here)) * rest if qty is not None else None
                self._find("price", (*key, bl.squeeze(bill.no), str(line["row"])), f"{called}: {_price(price)} on {bill.no or 'the invoice'}, but {_price(max(here))} was ordered." + (f" That is {_price(price - max(here))} too much for {count(rest, unit)}." if stake is not None else ""), stake=stake, currency=cur, facts={"price": _price(price), "ordered": _price(max(here)), "qty": count(rest, unit)}, **mine)

    def _add_up(self, bill: Bill) -> None:
        doc, cur = bill.doc, bill.currency
        for line in bill.lines:
            wrong = _wrong_product(line)
            if wrong is not None:
                right = (number(line, "qty") or ZERO) * (number(line, "price") or ZERO)
                self._find("sum", (bl.name_key(bill.supplier), bl.squeeze(bill.no) or doc["file"], str(line["row"])), f"{bill.called}, {name_of(line)}: {count(number(line, 'qty') or ZERO)} times {_price(number(line, 'price') or ZERO)} is {money(right, cur)}, but the line says {money(number(line, 'amount') or ZERO, cur)}." + ("" if wrong > 0 else " That is in your favour."),
                           stake=max(wrong, ZERO), currency=line.get("currency") or cur, supplier=bill.supplier, invoice=bill.no, po=line.get("po") or doc["po"], line=line, bills=[(bill, line)], facts={"said": money(number(line, "amount") or ZERO, cur), "right": money(right, cur)})  # fmt: skip
        total, lines = bl.decimal(doc["total"]), bill.sum()
        if doc["list"] or total is None or lines is None or not bill.lines or any("could not be read as an item" in p for p in doc["problems"]):
            return
        tax, more = bl.decimal(doc["tax"]) or ZERO, sum((bl.decimal(doc[k]) or ZERO for k in ("extra", "rounding")), ZERO)
        off = abs(bl.decimal(doc["discount"]) or ZERO)
        line_tax = sum((number(x, "tax") or ZERO for x in bill.lines), ZERO)
        right = {lines + t + m - o for t in (ZERO, tax, line_tax) for m in (ZERO, more) for o in (ZERO, off)}
        if total in right or any(abs(total - r) < CENT for r in right):
            return
        full = lines + (tax or line_tax) + more - off
        if cur == "MYR" and abs(total - full) <= Decimal("0.02") and total % Decimal("0.05") == 0:
            doc["rounded"] = f"The total is rounded to 5 sen, by {total - full:+}."
            return
        parts = [f"lines {money(lines, cur)}", *([f"tax {money(tax or line_tax, cur)}"] if tax or line_tax else []), *([f"other charges {money(more, cur)}"] if more else []), *([f"discount {money(-off, cur)}"] if off else [])]
        self._find("sum", (bl.name_key(bill.supplier), bl.squeeze(bill.no) or doc["file"], "total"), f"{bill.called} says {money(total, cur)}, but it adds up to {money(full, cur)}" + (f" ({', '.join(parts)})" if len(parts) > 1 else "") + ("." if total > full else ". That is in your favour."),
                   stake=max(total - full, ZERO), currency=cur, supplier=bill.supplier, invoice=bill.no, po=doc["po"], docs=[doc], bills=[(bill, x) for x in bill.lines], facts={"said": money(total, cur), "right": money(full, cur)}, notes=["" if tax or line_tax else "No tax was found on it. If tax is part of the total, it is written in a way that was not read."])  # fmt: skip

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
            _, why, may = self._link(doc, line, [line["po"]] if line.get("po") else doc["pos"], self.supplier_of(doc, line))
            do = line.get("do") or doc["number"]
            self._find("unmatched", (bl.squeeze(do), item_of(line), str(line["row"]), doc["file"]), f"Delivery {do or 'without a number'}: {why or f'{name_of(line)} is not on any order in these files.'}", supplier=self.supplier_of(doc, line), po=line.get("po") or doc["po"], line=line, came=[(doc, line)], may=may)

    def _credits(self) -> None:
        for bill in self.bills:
            if not bill.credit or bill.out:
                continue
            given = [(x, abs(amount(x) or ZERO)) for x in bill.lines] or [({}, abs(bl.decimal(bill.doc["total"]) or ZERO))]
            left = ZERO
            for line, whole in given:
                ref, item = bl.squeeze(bill.doc.get("for_invoice", "")), item_of(line) if line else ""
                cur, rest = line.get("currency") or bill.currency, whole
                mine = [f for f in self.findings if KINDS[f["kind"]][1] and f["money"] and f["currency"] == cur and (not bill.supplier or not f["supplier"] or bl.name_key(f["supplier"]) == bl.name_key(bill.supplier))]
                hits = [f for f in mine if item and item_of(f) == item and (not ref or ref in bl.squeeze(f["invoice"]))] or [f for f in mine if ref and ref in bl.squeeze(f["invoice"]) and (not item or not f["item"])]
                for f in hits:
                    take = min(rest, Decimal(f["money"]))
                    if take <= 0:
                        continue
                    rest -= take
                    f["money"], f["credited"] = str((Decimal(f["money"]) - take).quantize(CENT)), str(Decimal(f.get("credited") or 0) + take)
                    f["notes"].append(f"{bill.called} gives back {money(take, cur)} of it.")
                    f["sides"]["invoice"].append(evidence(bill.doc, line or None))
                left += rest
            if left > 0:
                whole = sum((w for _, w in given), ZERO)
                self._find("credit", (bl.name_key(bill.supplier), bl.squeeze(bill.no) or bill.doc["file"]), f"{bill.called} gives back {money(whole, bill.currency)}" + (f", and {money(left, bill.currency)} of it belongs to nothing found here." if left != whole else ", and it belongs to nothing found here.") + " Make sure that it is taken off a payment.", stake=left, currency=bill.currency, supplier=bill.supplier, invoice=bill.no, docs=[bill.doc], bills=[(bill, x) for x in bill.lines])

    def _answer(self) -> dict[str, Any]:
        rank = {k: n for n, k in enumerate(KINDS)}
        small: dict[str, list[Decimal]] = defaultdict(list)
        kept = []
        for f in self.findings:
            risk = KINDS[f["kind"]][1]
            if risk and f["money"] and ZERO < Decimal(f["money"]) <= self.tolerance and not f.get("credited"):
                small[f["currency"]].append(Decimal(f["money"]))
                continue
            f["risk"] = bool(risk and (not f["money"] or Decimal(f["money"]) > 0))
            kept.append(f)
        kept.sort(key=lambda f: (not f["risk"], not KINDS[f["kind"]][1], -Decimal(f["money"] or 0), rank[f["kind"]], f["say"]))
        bills = [b for b in self.bills if not b.credit]
        lines = [x for b in bills for x in b.lines]
        return {
            "findings": kept, "small": [{"currency": c, "count": len(v), "money": str(sum(v, ZERO))} for c, v in sorted(small.items())], "once": list(dict.fromkeys(self.counted_once)),
            "counts": {"orders": len({g.po for g in self.groups.values()}), "order_lines": sum(len(g.orders) for g in self.groups.values()), "deliveries": sum(1 for _ in bl.lines_of(self.docs, bl.DELIVERY)), "invoices": len({(bl.name_key(b.supplier), bl.squeeze(b.no) or b.key) for b in bills}), "invoice_lines": len(lines), "matched": sum(1 for x in lines if x["id"] in self.linked), "credits": sum(1 for b in self.bills if b.credit)},
            "billed": [{"currency": c, "money": str(m)} for c, m in sorted(_by_currency((b.currency, _total(b)) for b in bills if not b.out).items())], "not_checked": [*([] if self.has_orders else ["There are no orders among these files, so prices and what was ordered were not checked."]), *([] if self.has_came else ["There are no deliveries among these files, so what came was not checked."]), *([] if bills else ["There is no supplier invoice among these files, so there is nothing to check yet."])],
        }  # fmt: skip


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


def _came_sum(g: Group) -> Decimal:
    return sum(((number(x, "got") or ZERO) - (number(x, "rejected") or ZERO) for _, x in g.came), ZERO)


def _all_above(g: Group, bill: Bill, came: bool) -> bool:
    """The other invoices take all that was ordered, or all that came."""
    others = sum((number(x, "qty") or ZERO for b, x in g.billed if b is not bill), ZERO)
    ordered = sum((number(x, "qty") or ZERO for _, x in g.orders), ZERO)
    return others >= (min(ordered, _came_sum(g)) if came else ordered)


def _last(rows: Sequence[tuple[Bill, bl.Line]], above: Decimal) -> list[tuple[tuple[Bill, bl.Line], Decimal]]:
    """Whose quantity is above: the newest invoices, from the last one back."""
    out = []
    for bill, line in reversed(rows):
        take = min(above, max(number(line, "qty") or ZERO, ZERO))
        if take > 0:
            out.append(((bill, line), take))
            above -= take
    return out


def _total(bill: Bill) -> Decimal | None:
    total = None if bill.doc["list"] else bl.decimal(bill.doc["total"])
    return total if total is not None else bill.sum()


def _lines_key(bill: Bill) -> Any:
    return tuple(sorted((item_of(x), str(number(x, "qty")), str(amount(x))) for x in bill.lines))


def _by_currency(rows: Iterable[tuple[str, Decimal | None]]) -> dict[str, Decimal]:
    out: dict[str, Decimal] = defaultdict(Decimal)
    for c, m in rows:
        if m is not None:
            out[c] += m
    return out


_SHOWN = (("item", "Item code"), ("what", "Description"), ("po", "Order"), ("do", "Delivery"), ("invoice", "Invoice"), ("date", "Date"), ("qty", "Quantity"), ("got", "Came"), ("rejected", "Sent back"), ("unit", "Unit"), ("price", "Unit price"), ("discount", "Discount"), ("amount", "Amount"), ("currency", "Currency"))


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
