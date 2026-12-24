"""The export origin file: what one unit costs, and whether it passes the general ASEAN origin test.

``load`` and ``evaluate`` are the rules of the browser version (``core.js``) line for line: same sheets, same states, same
codes for what is missing, same rounding. ``tests/test_crew_origin.py`` holds both to the same answers over 221 cases that
``scripts/origin_fixture.mjs`` made with the browser version. Amounts are plain floats here for that reason alone.

``tables`` makes those sheets out of what a factory really has: a parts list, supplier invoices, and the few things that
are in no file, which a person types in. A person at the factory checks and signs. Nothing here certifies anything.
"""

from __future__ import annotations

import io
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from typing import Any

ASEAN = {"MY": "Malaysia", "SG": "Singapore", "TH": "Thailand", "VN": "Vietnam", "ID": "Indonesia", "PH": "Philippines", "BN": "Brunei", "KH": "Cambodia", "LA": "Laos", "MM": "Myanmar", "TL": "Timor-Leste"}
RVC_MIN, TOLERANCE = 40, 10
SHEETS: dict[str, list[str]] = {
    "Company": ["Field", "Value"],
    "Products": ["Product code", "Product", "HS code", "Export to", "Labour RM", "Overhead RM", "Other cost RM", "Profit RM", "FOB RM", "Product rule checked on", "Approved on", "Approval valid until"],
    "BOM": ["Product code", "Part no", "Material", "HS code", "Qty per unit", "Unit"],
    "Invoices": ["Invoice no", "Date", "Supplier", "Part no", "Wording on invoice", "Country", "Unit price", "Currency", "RM rate", "Origin paper"],
    "Approved": ["Product code", "Part no", "Supplier", "Country", "Value RM"],
}  # fmt: skip
OPTIONAL = {"Approved"}
COSTS = (("labour", "Labour RM"), ("overhead", "Overhead RM"), ("other", "Other cost RM"), ("profit", "Profit RM"))
Row = dict[str, Any]


def txt(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e21:
        return str(int(v))
    return str(v).strip()


def num(v: Any) -> float:
    if v is None or v == "":
        return math.nan
    if isinstance(v, int | float) and not isinstance(v, bool):
        return float(v)
    s = str(v).replace(",", "").strip()
    return float(s) if re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", s, re.ASCII) else math.nan


def digits(v: Any) -> str:
    return re.sub(r"[^0-9]", "", txt(v))


def heading(v: Any) -> str:
    return digits(v)[:4]


def iso(v: Any) -> str:
    """2026-12-31, or 31/12/2026 with the day first as in Malaysia. Anything else is no date."""
    if isinstance(v, date | datetime):
        return v.isoformat()[:10]
    s = txt(v)
    if m := re.match(r"([0-9]{4})-([0-9]{1,2})-([0-9]{1,2})", s):
        return f"{m[1]}-{m[2]:0>2}-{m[3]:0>2}"
    m = re.fullmatch(r"([0-9]{1,2})[/.]([0-9]{1,2})[/.]([0-9]{4})", s)
    return f"{m[3]}-{m[2]:0>2}-{m[1]:0>2}" if m else ""


def r2(n: float) -> float:
    """The browser's ``Math.round((n + Number.EPSILON) * 100) / 100``: a half goes up."""
    if not math.isfinite(n):
        return n
    scaled = (n + 2.220446049250313e-16) * 100
    low = math.floor(scaled)
    return (low + 1 if scaled - low >= 0.5 else low) / 100


def _sum(values: Iterable[float]) -> float:
    """Left to right as the browser adds. Python's own ``sum`` corrects its rounding since 3.12."""
    total = 0.0
    for v in values:
        total += v
    return total


def load(tables: Mapping[str, Sequence[Sequence[Any]] | None]) -> tuple[dict[str, list[Row]], list[dict[str, Any]]]:
    """(data, errors). With an error there is no data: a wrong sheet is refused, never guessed."""
    errors: list[dict[str, Any]] = []
    data: dict[str, list[Row]] = {}
    for name, cols in SHEETS.items():
        t = tables.get(name)
        if not t:
            if name in OPTIONAL:
                data[name] = []
            else:
                errors.append({"code": "sheet", "sheet": name})
            continue
        head = [txt(c).lower() for c in t[0]]
        at = [head.index(c.lower()) if c.lower() in head else -1 for c in cols]
        if lost := [c for c, i in zip(cols, at, strict=True) if i < 0]:
            errors.append({"code": "columns", "sheet": name, "columns": lost})
            continue
        rows = [{"_row": n, **{c: r[i] if i < len(r) and r[i] is not None else "" for c, i in zip(cols, at, strict=True)}} for n, r in enumerate(t[1:], 2)]
        data[name] = [o for o in rows if any(txt(o[c]) for c in cols)]
    if errors:
        return {}, errors
    seen: set[str] = set()
    for p in data["Products"]:
        code = txt(p["Product code"])
        if not code:
            errors.append({"code": "nocode", "sheet": "Products", "row": p["_row"]})
        elif code in seen:
            errors.append({"code": "twice", "sheet": "Products", "row": p["_row"], "value": code})
        seen.add(code)
    for name in ("BOM", "Approved"):
        errors += [{"code": "orphan", "sheet": name, "row": b["_row"], "value": txt(b["Product code"])} for b in data[name] if txt(b["Product code"]) not in seen]
    for v in data["Invoices"]:
        if not iso(v["Date"]):
            errors.append({"code": "date", "sheet": "Invoices", "row": v["_row"], "value": txt(v["Date"])})
        if (c := txt(v["Country"])) and not re.fullmatch(r"[A-Z]{2}", c):
            errors.append({"code": "country", "sheet": "Invoices", "row": v["_row"], "value": c})
    return ({}, errors) if errors else (data, [])


def _latest(invoices: Sequence[Row], part: str, today: str) -> Row | None:
    mine = [v for v in invoices if txt(v["Part no"]) == part and iso(v["Date"]) <= today]
    return max(mine, key=lambda v: iso(v["Date"]), default=None)  # of two on one day the first in the list


def evaluate(data: Mapping[str, Sequence[Row]], today: str) -> list[dict[str, Any]]:
    return [_product(data, p, today) for p in data["Products"]]


def _product(data: Mapping[str, Sequence[Row]], p: Row, today: str) -> dict[str, Any]:
    code, hs, fob = txt(p["Product code"]), digits(p["HS code"]), num(p["FOB RM"])
    todo: list[dict[str, Any]] = []
    if len(hs) < 6:
        todo.append({"code": "producths"})
    cost = {k: num(p[c]) for k, c in COSTS}
    todo += [{"code": "cost", "field": c} for k, c in COSTS if math.isnan(cost[k])]
    if not fob > 0:
        todo.append({"code": "fob"})
    dest = txt(p["Export to"])
    if dest.lower() not in {n.lower() for n in ASEAN.values() if n != "Malaysia"}:
        todo.append({"code": "dest", "to": dest or "?"})
    bom = [b for b in data["BOM"] if txt(b["Product code"]) == code]
    if not bom:
        todo.append({"code": "nobom"})
    lines = [_line(b, _latest(data["Invoices"], txt(b["Part no"]), today), todo) for b in bom]
    complete = bool(lines) and all(x["ok"] for x in lines) and fob > 0 and not any(map(math.isnan, cost.values())) and len(hs) >= 6
    mat = r2(_sum(x["value"] for x in lines if not math.isnan(x["value"])))
    built = r2(mat + cost["labour"] + cost["overhead"] + cost["other"] + cost["profit"])
    if complete and abs(r2(built - fob)) > 0.05:
        todo.append({"code": "sum", "built": built, "fob": fob})
    test = _test(lines, hs, fob) if complete else None
    rule_on, until, on = iso(p["Product rule checked on"]), iso(p["Approval valid until"]), iso(p["Approved on"])
    if not rule_on:
        todo.append({"code": "rule"})
    before = [a for a in data["Approved"] if txt(a["Product code"]) == code]
    changes = _changes(lines, before) if on else []
    expired = bool(on and until and until < today)
    if test and not test["pass"]:
        state = "stop" if on else "fails"
    elif todo:
        state = "papers"
    elif on:
        state = "redo" if changes or expired or not until else "valid"
    else:
        state = "ready"
    return {"code": code, "name": txt(p["Product"]), "hs": txt(p["HS code"]), "to": dest, "fob": fob, "cost": cost, "mat": mat, "built": built, "lines": lines, "test": test, "todo": todo, "changes": changes, "on": on, "until": until, "expired": expired, "rule_on": rule_on, "state": state}


def _line(b: Row, inv: Row | None, todo: list[dict[str, Any]]) -> dict[str, Any]:
    part, qty = txt(b["Part no"]), num(b["Qty per unit"])
    x: dict[str, Any] = {"part": part, "material": txt(b["Material"]), "hs": txt(b["HS code"]), "qty": qty, "unit": txt(b["Unit"]), "inv": inv, "value": math.nan, "country": "", "paper": "", "supplier": "", "originating": False, "hint": False, "ok": True}

    def need(code: str, **more: Any) -> None:
        x["ok"] = False
        todo.append({"code": code, "part": part, "material": x["material"], **more})

    if len(digits(x["hs"])) < 6:
        need("parths")
    if not qty > 0:
        need("qty")
    if inv is None:
        need("noinvoice")
        return x
    no = txt(inv["Invoice no"])
    x["supplier"], x["country"], x["paper"] = txt(inv["Supplier"]), txt(inv["Country"]), txt(inv["Origin paper"])
    price, currency = num(inv["Unit price"]), txt(inv["Currency"]) or "RM"
    rate = 1.0 if currency in {"RM", "MYR"} else num(inv["RM rate"])
    if not price >= 0:
        need("price", invoice=no)
    if not rate > 0:
        need("rate", invoice=no, currency=currency)
    if not x["country"]:
        need("country", invoice=no)
    x["value"], x["price"], x["currency"], x["rate"] = r2(qty * price * rate), price, currency, rate
    # Only an ASEAN material with its paper counts as originating. No paper means "undetermined".
    x["originating"] = x["country"] in ASEAN and bool(x["paper"])
    x["hint"] = x["country"] in ASEAN and not x["paper"]
    return x


def _test(lines: Sequence[dict[str, Any]], hs: str, fob: float) -> dict[str, Any]:
    foreign = [x for x in lines if not x["originating"]]
    vnm = r2(_sum(x["value"] for x in foreign))
    rvc = r2((fob - vnm) / fob * 100)
    same = [x for x in foreign if heading(x["hs"]) == hs[:4]]
    same_pct = r2(_sum(x["value"] for x in same) / fob * 100)
    textile = 50 <= int(hs[:2]) <= 63
    ctc = "pass" if not same else "tolerance" if not textile and same_pct <= TOLERANCE else "fail"
    could = r2((fob - r2(_sum(x["value"] for x in foreign if not x["hint"]))) / fob * 100)
    return {"vnm": vnm, "rvc": rvc, "rvc_pass": rvc >= RVC_MIN, "same": [x["part"] for x in same], "same_pct": same_pct, "ctc": ctc, "textile": textile, "pass": rvc >= RVC_MIN or ctc != "fail", "could": could, "hints": [x["part"] for x in lines if x["hint"]]}


def _changes(lines: Sequence[dict[str, Any]], before: Sequence[Row]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for x in lines:
        a = next((a for a in before if txt(a["Part no"]) == x["part"]), None)
        if a is None:
            if before:
                out.append({"kind": "new", "part": x["part"], "material": x["material"]})
            continue
        if x["inv"] and (txt(a["Supplier"]) != x["supplier"] or txt(a["Country"]) != x["country"]):
            out.append({"kind": "source", "part": x["part"], "material": x["material"], "from": f"{txt(a['Supplier'])} ({txt(a['Country'])})", "to": f"{x['supplier']} ({x['country']})", "was": num(a["Value RM"]), "now": x["value"]})
    have = {x["part"] for x in lines}
    return out + [{"kind": "gone", "part": txt(a["Part no"]), "material": txt(a["Part no"])} for a in before if txt(a["Part no"]) not in have]


# -- from the files of a factory to the sheets ------------------------------------------------------------

STATES = {
    "ready": ("Ready to sign", "The figures add up and the product passes. A person at the factory checks and signs, then the factory submits it."), "papers": ("Papers missing", "The file cannot be finished until the points below are filled in."), "fails": ("Does not qualify", "Do not apply. These goods do not pass the ASEAN origin test as they are made now."),
    "stop": ("Stop using", "This product was approved, but it no longer passes with today's suppliers. Check before another certificate is asked for."), "redo": ("Redo the file", "It still passes, but the approved file no longer matches what you buy."), "valid": ("Approved and current", "Suppliers and countries still match the approved file."),
}  # fmt: skip
SAY = {
    "producths": "The product needs an HS code of at least 6 digits.", "cost": "Fill in {field}.", "fob": "Fill in the FOB price.", "nobom": "The parts list has no parts for this product.", "parths": "{material} ({part}): an HS code of at least 6 digits is needed.", "qty": "{material} ({part}): the quantity in one product is missing.", "noinvoice": "{material} ({part}): no supplier invoice was found.",
    "price": "{material} ({part}): no price on invoice {invoice}.", "rate": "{material} ({part}): invoice {invoice} is in {currency} and has no rate to RM.", "country": "{material} ({part}): invoice {invoice} does not show the country of origin.", "sum": "The costs add up to RM {built}, but the FOB price says RM {fob}.", "dest": 'The country "{to}" is not in ASEAN. This file only tests the ASEAN rule, so that market needs its own check.',
    "rule": "Nobody has confirmed yet whether this HS code has a product rule of its own.", "chg_source": "{material}: was {from}, now {to}. RM {was} became RM {now}.", "chg_new": "{material} ({part}) was not in the approved file.", "chg_gone": "{part} was in the approved file and is no longer in the parts list.",
}  # fmt: skip
LIMITS = "This tests the general ASEAN rule only. Some products have a rule of their own, so check that before you submit. Other trade deals use other rules."
SIGNED = "A person at the factory checks every figure against the original invoices and signs. The factory submits the file. Netie prepares it and does not certify, sign or submit anything."
ERRORS = {"nocode": "A product has no code.", "twice": "The product {value} stands twice in the products.", "orphan": "{value} is not one of the products."}
FORM = ("hs", "to", "labour", "overhead", "other", "profit", "fob", "rule", "name", "approved_on", "until")
_COLUMN = {"name": "Product", "hs": "HS code", "to": "Export to", "labour": "Labour RM", "overhead": "Overhead RM", "other": "Other cost RM", "profit": "Profit RM", "fob": "FOB RM", "rule": "Product rule checked on", "approved_on": "Approved on", "until": "Approval valid until"}


def say(x: Mapping[str, Any]) -> str:
    code = f"chg_{x['kind']}" if "kind" in x else x["code"]
    shown = {k: f"{v:,.2f}" if isinstance(v, float) else v for k, v in x.items()}
    return SAY[code].format_map({"field": "", "material": "", "part": "", **shown})


def tables(docs: Sequence[Mapping[str, Any]], form: Mapping[str, Any]) -> tuple[dict[str, list[list[Any]]], list[dict[str, Any]], list[tuple[Mapping[str, Any], Mapping[str, Any]]]]:
    """(the sheets, invoice lines that fit no part, where each row of Invoices came from).

    ``form`` holds what a person typed: {company: {field: value}, products: {code: {hs, to, labour, ...}}, parts: {part: {hs, country, paper}},
    rates: {currency: RM}, same: {id of an invoice line: part}, approved: [[product, part, supplier, country, value]]}. It goes over what was read.
    """
    from CortexOS.crew import bills_lines as bl
    from CortexOS.crew import bills_match as bm

    typed_parts, rates, same = form.get("parts") or {}, form.get("rates") or {}, form.get("same") or {}
    company = {x["what"]: x.get("value", "") for _, x in bl.lines_of(docs, bl.COMPANY)} | (form.get("company") or {})  # type: ignore[arg-type]
    products: dict[str, dict[str, Any]] = {}
    for _, x in bl.lines_of(docs, bl.PRODUCTS):  # type: ignore[arg-type]
        if x.get("item"):
            products.setdefault(x["item"], {"name": x.get("what", ""), **{k: x.get(k, "") for k in FORM if k != "name"}})
    bom: list[list[Any]] = []
    parts: dict[str, str] = {}
    for d, x in bl.lines_of(docs, bl.PARTS):  # type: ignore[arg-type]
        code = x.get("parent") or d["number"] or re.sub(r"\.[^.]+$", "", d["name"])
        part = x.get("item") or x.get("what", "")
        products.setdefault(code, {})
        parts.setdefault(bl.code_key(part), part)
        bom.append([code, parts[bl.code_key(part)], x.get("what", ""), (typed_parts.get(parts[bl.code_key(part)]) or {}).get("hs") or x.get("hs", ""), x.get("per") or "", x.get("unit", "")])
    names = {bl.what_key(b[2]): b[1] for b in reversed(bom) if b[2]}
    rows: list[list[Any]] = []
    source: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []
    loose: list[dict[str, Any]] = []
    for d, x in bl.lines_of(docs, bl.INVOICE):  # type: ignore[arg-type]
        part = same.get(x["id"]) or parts.get(bl.code_key(x.get("item", "")), "")
        if not part:
            if parts and (x.get("item") or x.get("what")):
                may = names.get(bl.what_key(x.get("what", "")), "")
                loose.append({"line": x["id"], "say": bm.name_of(x), "file": d["name"], "invoice": x.get("invoice") or d["number"], "may": may})
            continue
        typed, cur = typed_parts.get(part) or {}, x.get("currency") or d["currency"] or "MYR"
        when, price = iso(x.get("date") or d["date"]), bm.paid_price(x)
        if not when:
            loose.append({"line": x["id"], "say": f"{bm.name_of(x)}: the invoice has no date, so it was not used", "file": d["name"], "invoice": x.get("invoice") or d["number"], "may": ""})
            continue
        rows.append([x.get("invoice") or d["number"], when, x.get("supplier") or d["supplier"], part, x.get("what", ""), typed.get("country") or x.get("country", ""), "" if price is None else float(price), "RM" if cur == "MYR" else cur, rates.get(cur) or x.get("rate", ""), typed.get("paper") or x.get("paper", "")])
        source.append((d, x))
    approved = [[x.get("parent", ""), x.get("item", ""), x.get("supplier", ""), x.get("country", ""), x.get("amount", "")] for _, x in bl.lines_of(docs, bl.APPROVED)]  # type: ignore[arg-type]
    typed_approved = form.get("approved") or []
    anew = {a[0] for a in typed_approved}
    typed_products = form.get("products") or {}
    whole = {code: {**p, **{k: v for k, v in (typed_products.get(code) or {}).items() if k in FORM}} for code, p in products.items()}
    return {
        "Company": [SHEETS["Company"], *([k, v] for k, v in company.items())], "Products": [SHEETS["Products"], *([code, *(p.get(k, "") for k in _COLUMN)] for code, p in whole.items())],
        "BOM": [SHEETS["BOM"], *bom], "Invoices": [SHEETS["Invoices"], *rows], "Approved": [SHEETS["Approved"], *[a for a in approved if a[0] not in anew and a[0] in whole], *[a for a in typed_approved if a[0] in whole]],
    }, loose, source  # fmt: skip


def run(docs: Sequence[Mapping[str, Any]], form: Mapping[str, Any], today: str) -> dict[str, Any]:
    """Every product with its state, its lines with their source, and what is missing, in plain sentences."""
    from CortexOS.crew import bills_lines as bl
    from CortexOS.crew import bills_match as bm

    sheets, loose, source = tables(docs, form)
    data, errors = load(sheets)
    missing = [] if len(sheets["BOM"]) > 1 else ["There is no parts list among these files yet."]
    missing += [] if len(sheets["Invoices"]) > 1 else ["There is no supplier invoice for a part among these files yet."]
    out = []
    for r in evaluate(data, today) if not errors else []:
        for x in r["lines"]:
            x["source"] = bm.evidence(*source[x["inv"]["_row"] - 2]) if x["inv"] else None
            x["where"] = bl.COUNTRIES.get(x["country"], x["country"]) + ("" if not x["country"] else ", counts as ASEAN" if x["originating"] else ", no origin paper" if x["hint"] else ", not ASEAN")
        out.append({**r, "title": STATES[r["state"]][0], "about": STATES[r["state"]][1], "said": [say(t) for t in r["todo"]], "changed": [say(c) for c in r["changes"]] + (["The approval has ended."] if r["expired"] else [])})
    currencies = sorted({str(row[7]) for row in sheets["Invoices"][1:]} - {"RM"})
    return {"products": out, "errors": [ERRORS.get(e["code"], "{sheet}, row {row}: {value}").format_map({"sheet": e["sheet"], "row": e.get("row", ""), "value": e.get("value", "")}) for e in errors], "missing": missing, "loose": loose, "company": {str(k): v for k, v in sheets["Company"][1:]}, "currencies": currencies, "today": today}


# -- one product as Excel -----------------------------------------------------------------------------------


def workbook(r: Mapping[str, Any], company: Mapping[str, Any], today: str, *, example: bool = False) -> bytes:
    """The cost of one unit with live sums, the origin test, the evidence, and what is missing."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    from CortexOS.crew import outputs

    book, bold, thin = Workbook(), Font(name="Calibri", bold=True), Side(style="thin", color="FFBFC5C9")
    box, wrap, results = Border(top=thin, left=thin, bottom=thin, right=thin), Alignment(wrap_text=True, vertical="top"), {}
    page = book.active
    page.title = "Cost analysis"
    page.page_setup.orientation, page.page_setup.paperSize, page.page_setup.fitToHeight, page.sheet_properties.pageSetUpPr.fitToPage = "landscape", 9, 0, True

    def put(sheet: Any, row: int, column: int, value: Any, *, font: Any = None, form: str = "", box_: bool = False, fill: str = "", result: Any = None) -> None:
        cell = sheet.cell(row=row, column=column)
        if result is not None:
            cell.value = value
            results[(sheet.title, cell.coordinate)] = result
        elif isinstance(value, float | int):
            cell.value = None if isinstance(value, float) and math.isnan(value) else value
        else:
            outputs._cell(sheet, row, column, value, "text")
        if font:
            cell.font = font
        if form:
            cell.number_format = form
        if box_:
            cell.border = box
        if fill:
            cell.fill = PatternFill("solid", start_color=fill)
        cell.alignment = Alignment(vertical="top", wrap_text=bool(box_ and isinstance(value, str) and result is None))

    for letter, wide in zip("ABCDEFGH", (5, 32, 13, 34, 26, 14, 9, 28), strict=True):
        page.column_dimensions[letter].width = wide
    put(page, 1, 1, "Cost analysis of one unit", font=Font(name="Calibri", bold=True, size=14))
    put(page, 2, 1, f"Working file, not an official form and not signed yet. {SIGNED}", font=Font(name="Calibri", italic=True, color="FF6A5A00"))
    row = 3
    if example:
        put(page, row, 1, "Invented example. No real company, price or invoice.", font=bold)
    row += 1
    for name, value in (("Manufacturer", company.get("Factory", "")), ("Registration no", company.get("Registration no", "")), ("Address", company.get("Address", "")), ("Product", f"{r['code']}  {r['name']}"), ("HS code", r["hs"]), ("Export to", r["to"]), ("Trade deal", "ATIGA (Form D), general rule"), ("Prepared on", today), ("State", r["title"])):
        put(page, row, 2, name, font=bold)
        put(page, row, 3, value)
        row += 1
    row += 1
    for i, head in enumerate(("Material", "HS code", "Supplier", "Where it comes from", "Value RM", "%", "Evidence"), 2):
        put(page, row, i, head, font=Font(name="Calibri", bold=True, color="FFFFFFFF"), fill="FF17454A", box_=True)
    first, n = row + 1, len(r["lines"])
    last = first + n - 1
    at = {k: last + i for i, k in enumerate(("mat", "labour", "overhead", "other", "profit", "fob"), 1)}
    built = r["built"]
    share = lambda k, v: ({"value": f'=IF($F${at["fob"]}=0,"",F{k}/$F${at["fob"]})', "result": v / built if built and not math.isnan(built) and not math.isnan(v) else ""})  # noqa: E731
    for i, x in enumerate(r["lines"]):
        k, yellow = first + i, "" if x["ok"] else "FFFFF1C9"
        put(page, k, 1, i + 1)
        for c, v in ((2, f"{x['part']}  {x['material']}"), (3, x["hs"]), (4, x["supplier"]), (5, x["where"])):
            put(page, k, c, v, box_=True, fill=yellow)
        put(page, k, 6, x["value"], form="#,##0.00", box_=True, fill=yellow)
        put(page, k, 7, **share(k, x["value"]), form="0.0%", box_=True, fill=yellow)
        put(page, k, 8, f"{txt(x['inv']['Invoice no'])}, {iso(x['inv']['Date'])}" if x["inv"] else "none", box_=True, fill=yellow)
    for k, name in (("mat", "Materials"), *((k, c.replace(" RM", "")) for k, c in COSTS), ("fob", "FOB price")):
        line = at[k]
        value = r["mat"] if k == "mat" else built if k == "fob" else r["cost"][k]
        whole = bold if k in {"mat", "fob"} else None
        put(page, line, 2, name, font=whole, box_=True)
        if k == "mat":
            put(page, line, 6, f"=SUM(F{first}:F{last})" if n else "=0", result=value, form="#,##0.00", font=whole, box_=True)
        elif k == "fob":
            put(page, line, 6, f"=SUM(F{at['mat']}:F{at['profit']})", result="" if math.isnan(value) else value, form="#,##0.00", font=whole, box_=True)
        else:
            put(page, line, 6, value, form="#,##0.00", box_=True)
        put(page, line, 7, **share(line, value), form="0.0%", box_=True)
        for c in (3, 4, 5, 8):
            page.cell(row=line, column=c).border = box
    row = at["fob"] + 2
    for text in (SIGNED, "Name, signature, date and company stamp: ____________________"):
        put(page, row, 2, text)
        row += 2

    if t := r["test"]:
        test = book.create_sheet("Origin test")
        for letter, wide in zip("ABC", (58, 20, 64), strict=True):
            test.column_dimensions[letter].width = wide
        fob, foreign = f"'Cost analysis'!F{at['fob']}", [f"'Cost analysis'!F{first + i}" for i, x in enumerate(r["lines"]) if not x["originating"]]
        rows: list[tuple[Any, ...]] = [
            ("ASEAN origin test (Form D)", "", ""), ("Material that does not count as ASEAN, RM", ("=" + "+".join(foreign) if foreign else "=0", t["vnm"], "#,##0.00"), ""),
            ("ASEAN value content", (f'=IF({fob}=0,"",({fob}-B2)/{fob})', t["rvc"] / 100, "0.00%"), "Needs 40% or more: the FOB price less the material that is not ASEAN, divided by the FOB price."),
            ("Change of tariff heading", {"pass": "Passes", "tolerance": "Passes within the 10% allowance", "fail": "Does not pass"}[t["ctc"]], f"The same first 4 digits as the product: {', '.join(t['same'])} ({t['same_pct']}% of the FOB price)" if t["same"] else "Each part that is not ASEAN has other first 4 digits than the product."),
            ("Result", "Passes" if t["pass"] else "Does not pass", "One of the two is enough."), ("Product rule checked on", r["rule_on"] or "not checked yet", ""), ("", "", ""), (LIMITS, "", ""), (SIGNED, "", ""),
        ]  # fmt: skip
        for i, line_ in enumerate(rows, 1):
            for c, v in enumerate(line_, 1):
                if isinstance(v, tuple):
                    put(test, i, c, v[0], result=v[1], form=v[2])
                elif v:
                    put(test, i, c, v, font=bold if i == 1 or c == 1 and i == 5 else None)
                test.cell(row=i, column=c).alignment = wrap
    proof = book.create_sheet("Evidence")
    for i, (head, wide) in enumerate((("Part no", 14), ("Material", 28), ("Invoice no", 18), ("Date", 13), ("Supplier", 34), ("Wording on the invoice", 34), ("Unit price", 14), ("Currency", 10), ("Rate to RM", 11), ("Origin paper", 24), ("File", 34), ("Place in the file", 22)), 1):
        put(proof, 1, i, head, font=bold)
        proof.column_dimensions[chr(64 + i)].width = wide
    for i, x in enumerate(r["lines"], 2):
        v = x["inv"]
        cells = [x["part"], x["material"], *([txt(v["Invoice no"]), iso(v["Date"]), x["supplier"], txt(v["Wording on invoice"]), x["price"], x["currency"], x["rate"], x["paper"] or "none", x["source"]["name"], x["source"]["where"]] if v else ["none"])]
        for c, value in enumerate(cells, 1):
            put(proof, i, c, value)
    proof.freeze_panes = "A2"
    todo = book.create_sheet("To do")
    todo.column_dimensions["A"].width = 110
    for i, text in enumerate(["What is missing or has changed", *(r["said"] + r["changed"] or ["Nothing is missing."])], 1):
        put(todo, i, 1, text, font=bold if i == 1 else None)
        todo.cell(row=i, column=1).alignment = wrap
    out = io.BytesIO()
    book.save(out)
    return _with_results(out.getvalue(), results, [s.title for s in book.worksheets])


def _with_results(data: bytes, results: Mapping[tuple[str, str], Any], names: Sequence[str]) -> bytes:
    """openpyxl writes a formula without its result, and a program that does not calculate shows it empty. The result is put beside it."""
    import zipfile

    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as old, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new:
        for entry in old.infolist():
            body = old.read(entry)
            if m := re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", entry.filename):
                sheet, text = names[int(m[1]) - 1], body.decode("utf-8")
                for (where, cell), value in results.items():
                    if where == sheet:
                        kind = ' t="str"' if value == "" else ""
                        text = re.sub(rf'(<c r="{cell}"[^>]*?)(>\s*<f>.*?</f>)\s*(?:<v\s*/>|<v></v>)', lambda g, v=value, k=kind: f"{g[1]}{k}{g[2]}<v>{v}</v>", text, count=1)
                body = text.encode("utf-8")
            new.writestr(entry.filename, body)
    return out.getvalue()
