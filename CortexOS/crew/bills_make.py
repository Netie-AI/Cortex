"""What a check of bills becomes: one Excel, and a message for each supplier. Nothing here sends anything."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from decimal import Decimal
from typing import Any

from CortexOS.crew import bills_lines as bl
from CortexOS.crew import bills_match as bm
from CortexOS.crew.file_tools import _Book, _widths

AGREED, IGNORED = "agreed", "ignore"
TICKS = {AGREED: "Agreed, to be put right", IGNORED: "Fine as it is", "": "Not looked at yet"}
LOOK = "To look at"
MOST_POINTS = 100  #: lines of one message; all of them are in the Excel
MOST_LINES = 5000  #: more lines than this, and the Excel lists only the orders that an invoice names
EXAMPLE = "Invented example. No real company, price or invoice."
NO_PHOTO = "The photo of an invoice in this example was left out: pictures of pages cannot be read on this computer yet."


def open_findings(findings: Iterable[Mapping[str, Any]], ticks: Mapping[str, Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Without those that a person said are fine."""
    return [f for f in findings if ticks.get(f["id"], {}).get("state") != IGNORED]


def counts(f: Mapping[str, Any], ticks: Mapping[str, Mapping[str, Any]]) -> bool:
    """Whether a finding is in the total and in the messages: what the papers prove, until a person says it is fine, and what is to look at
    only when a person took it in."""
    said = ticks.get(f["id"], {}).get("state")
    return bool(f["risk"] and said != IGNORED or f.get("look") and said == AGREED)


def totals(findings: Iterable[Mapping[str, Any]], ticks: Mapping[str, Mapping[str, Any]]) -> list[dict[str, str]]:
    worth: dict[str, Decimal] = defaultdict(Decimal)
    for f in findings:
        if f["money"] and counts(f, ticks):
            worth[f["currency"]] += Decimal(f["money"])
    return [{"currency": c, "money": str(m)} for c, m in sorted(worth.items(), key=lambda x: (x[0] != "MYR", x[0]))]


def by_kind(findings: Iterable[Mapping[str, Any]], ticks: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One line for each kind and currency: first what is in the total, then what is to look at."""
    rows: dict[tuple[bool, str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for f in findings:
        in_total = counts(f, ticks)
        rows[(in_total, f["kind"] if in_total or f.get("look") or not bm.KINDS[f["kind"]][1] else "settled", f["currency"])].append(f)
    order = [*bm.KINDS, "settled"]
    out = []
    for (in_total, kind, currency), mine in sorted(rows.items(), key=lambda x: (not x[0][0], order.index(x[0][1]), x[0][2])):
        worth = [Decimal(f["money"]) for f in mine if f["money"]]
        out.append({"kind": kind, "title": bm.KINDS[kind][0] if kind in bm.KINDS else "Settled, or in your favour", "currency": currency, "count": len(mine), "money": str(sum(worth, Decimal(0))) if worth else "", "risk": in_total, "do": bm.DO_THIS.get(kind, "Nothing to do.")})
    return out


def to_pay(suppliers: Sequence[Mapping[str, Any]], findings: Sequence[Mapping[str, Any]], ticks: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """What is left to pay to each supplier: their invoices, less their credit notes, less what is in dispute. Where that cannot be
    worked out, ``pay`` is empty and ``why`` says so. It knows nothing of payments already made."""
    disputed: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    look: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    stop: dict[str, str] = {}  # supplier -> why no figure can be given
    known = {(bl.name_key(r["supplier"]), r["currency"]) for r in suppliers}
    nameless: set[str] = set()  # currencies with money in dispute that belongs to no supplier in the list
    for f in findings:
        who, at = bl.name_key(f["supplier"]), (bl.name_key(f["supplier"]), f["currency"])
        answer = ticks.get(f["id"], {}).get("state")
        # an invoice number that came twice is owed once or twice, and only a person knows which
        same = f.get("same_number") or f["kind"] == "twice" and f.get("facts", {}).get("first") == f.get("invoice")
        if counts(f, ticks):
            if not f["money"]:
                stop[who] = "Something in dispute has no amount."
            elif at in known:
                disputed[at] += Decimal(f["money"])
            else:
                nameless.add(f["currency"])
        elif f["kind"] == "twice" and (same or answer != IGNORED):
            stop[who] = "An invoice may have come twice. Check it by hand."
        elif f.get("look") and f["money"] and answer != IGNORED:
            look[at] += Decimal(f["money"])
    out = []
    held = {who: " ".join(f.get("invoice", "") for f in findings if bl.name_key(f["supplier"]) == who and counts(f, ticks)) for who, _ in known}
    # an invoice with something still to look at is in neither list
    open_ = {who: " ".join(f.get("invoice", "") for f in findings if bl.name_key(f["supplier"]) == who and (f["risk"] or f.get("look")) and ticks.get(f["id"], {}).get("state") != IGNORED) for who, _ in known}
    for r in suppliers:
        who, at = bl.name_key(r["supplier"]), (bl.name_key(r["supplier"]), r["currency"])
        left = Decimal(r["billed"]) - Decimal(r["credits"]) - disputed[at]
        why = "An amount on their invoices could not be read." if r["unread"] else stop.get(who) or ("Something in dispute names no supplier." if r["currency"] in nameless else "")
        notes = [
            *([f"{r['unchecked']:,} {'line was' if r['unchecked'] == 1 else 'lines were'} not held against any order or delivery."] if r["unchecked"] else []),
            *([f"{bm.money(look[at], r['currency'])} more is to look at and is not taken off."] if look[at] else []),
        ]
        out.append({"supplier": r["supplier"], "currency": r["currency"], "billed": r["billed"], "credits": r["credits"], "disputed": str(disputed[at].quantize(bm.CENT)), "pay": "" if why else str(left.quantize(bm.CENT)), "why": why, "notes": notes, "hold": (hold := [n for n in r.get("numbers", ()) if _names(held[who], n)]), "fine": [n for n in r.get("numbers", ()) if n not in hold and not _names(open_[who], n)]})
    return out


def _names(text: str, number: str) -> bool:
    """Whether the words name this invoice, and not a longer number that it is a part of."""
    return re.search(rf"(?<![\w/-]){re.escape(number)}(?![\w/-])", text) is not None


PAY_NOTE = "Their invoices in these files, less their credit notes and what is in dispute. Payments already made are not known, and tax on a disputed amount is not taken off."


def _wide(sheet: Any) -> Any:
    """Printed lying down, as wide as the paper."""
    sheet.page_setup.orientation, sheet.page_setup.paperSize, sheet.page_setup.fitToHeight, sheet.sheet_properties.pageSetUpPr.fitToPage = "landscape", 9, 0, True
    return sheet


# -- the Excel --------------------------------------------------------------------------------------


def workbook(check: Mapping[str, Any], docs: Sequence[bl.Doc], result: Mapping[str, Any], ticks: Mapping[str, Mapping[str, Any]], day: str) -> bytes:
    """First the answer, then each finding, all lines with the place they came from, and what was read and not read."""
    from openpyxl.styles import Font

    book = _Book(None)
    book.bold = Font(name="Calibri", size=11, bold=True)
    findings = sorted(result["findings"], key=lambda f: not (f["risk"] or counts(f, ticks)))
    left = open_findings(findings, ticks)

    def sheet(title: str, heads: Sequence[str], rows: Sequence[Sequence[Any]], numbers: Sequence[int] = (), marked: Iterable[int] = (), places: int = 2) -> None:
        page = _wide(book.sheet(title)[0])
        page.freeze_panes = "A2"
        _widths(page, heads, rows)
        page.append([book.cell(page, h, bold=True) for h in heads])
        yellow = set(marked)
        for n, row in enumerate(rows):
            page.append([book.cell(page, v, kind="number" if i in numbers else "date" if isinstance(v, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", v) else "text", places=min(6, max(places, len(str(v).partition(".")[2]))) if i in numbers and v != "" else 0, check=n in yellow) for i, v in enumerate(row)])
        if rows:
            from openpyxl.utils import get_column_letter

            page.auto_filter.ref = f"A1:{get_column_letter(len(heads))}{len(rows) + 1}"

    front = _wide(book.sheet("Answer")[0])
    for column, wide in zip("ABCDE", (50, 12, 16, 11, 78), strict=True):
        front.column_dimensions[column].width = wide
    put = lambda *cells: front.append([book.cell(front, v, **more) for v, more in cells])  # noqa: E731
    put((check["title"], {"bold": True}))
    put((f"Checked on {day} by fixed rules: {result['counts']['invoices']} invoices against {result['counts']['orders']} orders and {result['counts']['deliveries']} delivery lines.", {}))
    if check.get("example"):
        put((EXAMPLE, {"bold": True}))
    put()
    put(("Looks wrong", {"bold": True}), ("Currency", {"bold": True}), ("Amount", {"bold": True}))
    for t in totals(findings, ticks) or [{"currency": "", "money": ""}]:
        put(("Total" if t["money"] else "Nothing was found that costs money.", {"bold": True}), (bm.SIGN.get(t["currency"], t["currency"]), {}), (t["money"], {"kind": "number", "places": 2, "bold": True}))
    put(("Amounts in different currencies are never added together.", {}))
    put()
    for risk, title in ((True, "What is wrong"), (False, f"{LOOK}. This money is not in the total")):
        rows = [r for r in by_kind(left, ticks) if r["risk"] == risk]
        if not rows:
            continue
        put((title, {"bold": True}), ("Currency", {"bold": True}), ("Amount", {"bold": True}), ("How many", {"bold": True}), ("What to do", {"bold": True}))
        for r in rows:
            put((r["title"], {}), (bm.SIGN.get(r["currency"], r["currency"]), {}), (r["money"], {"kind": "number", "places": 2}), (r["count"], {}), (r["do"], {}))
        put()
    if pay := to_pay(result["suppliers"], findings, ticks):
        put(("To pay, by supplier", {"bold": True}), ("Currency", {"bold": True}), ("Invoiced", {"bold": True}), ("Credit notes", {"bold": True}), ("In dispute, then left to pay", {"bold": True}))
        for r in pay:
            left_ = f"left to pay {bm.money(Decimal(r['pay']), r['currency'])}" if r["pay"] else f"not worked out: {r['why']}"
            put((r["supplier"] or "Supplier not named", {}), (bm.SIGN.get(r["currency"], r["currency"]), {}), (r["billed"], {"kind": "number", "places": 2}), (r["credits"], {"kind": "number", "places": 2}), (" ".join([f"{bm.money(Decimal(r['disputed']), r['currency'])} in dispute, {left_}.", *r["notes"]]), {}))
        put((PAY_NOTE, {}))
        put()
    fine = len(findings) - len(left)
    notes = [f"Differences up to {check['tolerance']} are left out, as set." if Decimal(check["tolerance"] or 0) else "No difference is left out: the limit is 0.", f"Where no currency is written, {bm.SIGN.get(check['home'], check['home'])} was taken.", *(f"{s['count']} small differences of {bm.money(Decimal(s['money']), s['currency'])} together are left out." for s in result["small"]), *([f"{fine} {'was' if fine == 1 else 'were'} marked as fine by a person and {'is' if fine == 1 else 'are'} not counted above."] if fine else []), *result["not_checked"], *([NO_PHOTO] if check.get("example") and not any(d["name"].endswith(".jpg") for d in docs) else []), *result["once"][:40], *result["repeats"][:40], "Yellow lines rest on a picture that was not clear there. Look at the paper first."]
    put(("To know", {"bold": True}))
    for n in notes:
        put((n, {}))

    said = lambda side: "\n".join(f"{e['name']}{', ' + e['where'] if e['where'] else ''}: " + "; ".join(f"{k} {v}" for k, v in e["cells"] if k in {"Quantity", "Came", "Unit price", "Amount", "Total", "Number"}) for e in side)  # noqa: E731
    sheet("Findings", ["No", "What", "In one sentence", "Currency", "Amount", "In the total", "Supplier", "Invoice", "Order", "Item code", "Description", "On the invoice", "On the order", "What came", "Notes", "Your answer", "Reason", "By", "Why it is only to look at"], [
        [n, bm.KINDS[f["kind"]][0], f["say"], bm.SIGN.get(f["currency"], f["currency"]), f["money"], "yes" if counts(f, ticks) else "no", f["supplier"], f["invoice"], f["po"], f["item"], f["what"], said(f["sides"]["invoice"]), said(f["sides"]["order"]), said(f["sides"]["delivery"]), " ".join(f["notes"]), TICKS[ticks.get(f["id"], {}).get("state", "")], ticks.get(f["id"], {}).get("reason", ""), ticks.get(f["id"], {}).get("who", ""), f.get("why", "")]
        for n, f in enumerate(findings, 1)], numbers=(4,), marked=[n for n, f in enumerate(findings) if f["check"]])  # fmt: skip
    rows, unsure = [], []
    long = sum(len(d["lines"]) for d in docs) > MOST_LINES
    billed = [(po_, bm.item_of(x)) for d, x in bl.lines_of(docs, bl.INVOICE, bl.CREDIT) for po_ in [bm.po_key(x.get("po") or d["po"])]] if long else []
    named, loose = {po_ for po_, _ in billed} | {bm.po_key(f["po"]) for f in findings if f["kind"] != "not_billed"}, {i for po_, i in billed if not po_}
    away: dict[str, int] = defaultdict(int)
    for d in docs:
        if d["kind"] in {bl.UNSURE, bl.COMPANY, bl.PRODUCTS, bl.APPROVED, bl.PARTS}:
            continue
        for x in d["lines"]:
            if long and d["kind"] in {bl.ORDER, bl.DELIVERY} and bm.po_key(x.get("po") or d["po"]) not in named and bm.item_of(x) not in loose:
                away[d["id"]] += 1
                continue
            e = dict(bm.evidence(d, x)["cells"])
            if x.get("unsure"):
                unsure.append(len(rows))
            rows.append([bl.KINDS[d["kind"]], e.get("Order", ""), e.get("Delivery", ""), e.get("Invoice", ""), e.get("Date", ""), x.get("supplier") or d["supplier"], e.get("Item code", ""), e.get("Description", ""), e.get("Quantity", e.get("Came", "")), e.get("Unit", ""), e.get("Unit price", ""), e.get("Amount", ""), e.get("Currency", ""), d["name"], bl.where(d, x), x.get("matched", ""), "Not clear in the picture: " + ", ".join(bl._LABELS.get(u, u).lower() for u in x["unsure"]) if x.get("unsure") else "Read from a picture" if d["how"] == "scan" else ""])
    sheet("All lines", ["What it is", "Order", "Delivery", "Invoice", "Date", "Supplier", "Item code", "Description", "Quantity", "Unit", "Unit price", "Amount", "Currency", "File", "Place in the file", "How it was matched", "To check"], rows, numbers=(8, 10, 11), marked=unsure, places=0)
    files = []
    for d in docs:
        files.append([d["name"], d["place"], bl.KINDS[d["kind"]], d["why"], d["number"], d["supplier"], d["po"], d["date"], d["total"], len(d["lines"]), "Read from a picture" if d["how"] == "scan" else ""])
        files += [["", "", "", "", "", "", "", "", "", "", p] for p in [*d["problems"], *([d["rounded"]] if d.get("rounded") else []), *([f"{away[d['id']]:,} lines of it belong to orders that no invoice names. They were checked, and to keep this file quick they are not on the sheet All lines."] if away[d["id"]] else [])]]
    sheet("What was read", ["File", "Place", "What it is", "Why", "Number", "Supplier", "Order", "Date", "Total", "Lines", "To know"], files, numbers=(8,))
    return book.done()


# -- messages ------------------------------------------------------------------------------------------

_EN = {
    "twice": "{ref}: this repeats invoice {first}, with the same goods and amount.", "over_delivered": "{ref}, order {po}, {item}: you billed {billed} and we received {came}. That is {above} too many.", "over_ordered": "{ref}, order {po}, {item}: you billed {billed} and we ordered {ordered}. That is {above} too many.",
    "price": "{ref}, order {po}, {item}: the unit price is {price} and our order says {ordered}, for {qty}.", "not_ordered": "{ref}: {item} is not on our order{on}.", "sum": "{ref}: the invoice says {said}, and it adds up to {right}.",
    "charge": "{ref}: {item} is {price}, and our order{on} allows {ordered}.", "discount": "{ref}: the discount of {off} is named and not taken off the total of {said}.", "tax": "{ref}: the tax is {said}, and {rate} of the amount is {right}.", "cut": "{ref}, {item}: with the discount of {off} the line is {right}, and it says {said}.", "whole": "{ref}, order {po}, {item}: you billed {said} without a quantity, and our whole order is {right}.",
}  # fmt: skip
_ZH = {
    "twice": "{ref}：与发票 {first} 的货物和金额相同，疑为重复开票。", "over_delivered": "{ref}，订单 {po}，{item}：开票数量 {billed}，我方实收 {came}，多开 {above}。", "over_ordered": "{ref}，订单 {po}，{item}：开票数量 {billed}，订购数量 {ordered}，多开 {above}。",
    "price": "{ref}，订单 {po}，{item}：发票单价 {price}，订单单价 {ordered}，数量 {qty}。", "not_ordered": "{ref}：{item} 不在我方订单{on}中。", "sum": "{ref}：发票写 {said}，按明细计算应为 {right}。",
    "charge": "{ref}：{item} 为 {price}，我方订单{on}约定为 {ordered}。", "discount": "{ref}：发票列明折扣 {off}，但总额 {said} 未扣除。", "tax": "{ref}：税额为 {said}，按 {rate} 计算应为 {right}。", "cut": "{ref}，{item}：扣除折扣 {off} 后应为 {right}，发票写 {said}。", "whole": "{ref}，订单 {po}，{item}：开票金额 {said}，未写数量，我方订单总额为 {right}。",
}  # fmt: skip


def messages(docs: Sequence[bl.Doc], findings: Sequence[Mapping[str, Any]], ticks: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One draft for each supplier, with every line in dispute."""
    mine: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for f in findings:
        if counts(f, ticks):
            mine[f["supplier"]].append(f)
    return sorted((letter(docs, supplier, found[:MOST_POINTS], found, ticks) for supplier, found in mine.items()), key=lambda m: (-m["count"], m["supplier"]))


def letter(docs: Sequence[bl.Doc], supplier: str, shown: Sequence[Mapping[str, Any]], found: Sequence[Mapping[str, Any]], ticks: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """The draft to one supplier, in Chinese when their own invoice is Chinese. ``shown`` are the first of ``found``, which may be too many for one message."""
    language = {d["id"]: d["lang"] for d in docs}
    zh = any(language.get(e["doc"]) == "zh" for f in shown for e in f["sides"]["invoice"])
    lines, more = [_said(f, zh) for f in shown], len(found) - len(shown)
    worth: dict[str, Decimal] = defaultdict(Decimal)
    for f in found:
        if f["money"]:
            worth[f["currency"]] += Decimal(f["money"])
    whole = "、".join(bm.money(m, c) for c, m in worth.items()) if zh else bm.listed(bm.money(m, c) for c, m in worth.items())
    cited = (c[1] for f in shown if f["facts"].get("across") for e in f["sides"]["invoice"] if e["line"] for c in e["cells"] if c[0] == "Invoice")
    invoices = [i for i in dict.fromkeys([*(f["invoice"] for f in shown), *cited]) if i]
    points = "\n".join(f"{n}. {x}" for n, x in enumerate(lines, 1))
    if zh:
        subject = f"关于发票 {'、'.join(invoices[:5])}" if invoices else "关于贵司的发票"
        text = f"{supplier} 您好：\n\n我们将贵司的发票与我方的订单和收货记录核对，发现以下差异：\n\n{points}" + (f"\n\n另有 {more:,} 项，可应要求提供明细。" if more else "") + (f"\n\n涉及金额合计：{whole}。" if whole else "") + "\n\n请确认，并开具贷项通知单或更正后的发票。如果是我方有误，请告知并附上相关文件。\n\n谢谢。"
    else:
        subject = f"Question about invoice {bm.listed(invoices)}" if invoices else "Question about your invoice"
        text = f"Dear {supplier or 'supplier'},\n\nWe held your invoices against our orders and what we received, and these do not agree:\n\n{points}" + (f"\n\nThere are {more:,} more of these. We can send you the list." if more else "") + (f"\n\nTogether this is {whole}." if whole else "") + "\n\nPlease look at them and send a credit note or a corrected invoice. If we have it wrong, please tell us and send the paper that shows it.\n\nThank you."
    return {"supplier": supplier, "language": "zh" if zh else "en", "subject": subject[:200], "text": text, "count": len(found), "more": more, "money": [{"currency": c, "money": str(m)} for c, m in worth.items()], "check": sum(1 for f in found if f["check"]), "agreed": sum(1 for f in found if ticks.get(f["id"], {}).get("state") == AGREED)}


def _said(f: Mapping[str, Any], zh: bool) -> str:
    cells = next((dict(e["cells"]) for e in f["sides"]["invoice"] if e["line"]), {})
    item, what = cells.get("Item code", f["item"]), cells.get("Description", f["what"])
    name = (f"{item} {what}" if zh else f"{item} ({what})") if item and what else item or what
    ref = (f"发票 {f['invoice']}" if zh else f"Invoice {f['invoice']}") if f["invoice"] else "发票" if zh else "Your invoice"
    if across := f["facts"].get("across"):
        ref = f"发票 {across.replace(' and ', '、').replace(', ', '、')}（合计）" if zh else f"Invoices {across} together"
    known: dict[str, str] = defaultdict(str, {**f["facts"], "ref": ref, "po": f["po"], "item": name, "on": (f" {f['po']} " if zh else f" {f['po']}") if f["po"] else ""})
    if zh and cells.get("Unit"):  # the unit as their invoice writes it
        known.update({k: f"{v.rsplit(' ', 1)[0]} {cells['Unit']}" for k, v in f["facts"].items() if k in {"billed", "came", "ordered", "above", "qty"} and " " in v})
    if f["kind"] == "twice" and f["facts"].get("first") == f["invoice"]:
        said = f"{ref}：我方收到两次，请确认只需付款一次。" if zh else f"{ref}: we received it twice. Please confirm that it is to be paid once."
    else:
        said = (_ZH if zh else _EN)[f["facts"].get("shape") or f["kind"]].format_map(known)
    if f["kind"] == "over_delivered" and re.match(r"0(?: |$)", f["facts"].get("came", "")):
        said = f"{ref}，订单 {f['po']}，{name}：开票数量 {known['billed']}，我方没有收货记录。" if zh else f"{ref}, order {f['po']}, {name}: you billed {known['billed']} and we have no delivery of it."
    return said + (f"（{bm.money(Decimal(f['money']), f['currency'])}）" if zh else f" ({bm.money(Decimal(f['money']), f['currency'])})") if f["money"] else said
