"""The five files of a month, turned into rows the checks can trust. No model reads or guesses anything here.

Files are opened by ``gather_read`` (the reader every upload of this app goes through). This file only finds the header row, says
which column is what (and asks when it cannot tell), and reads each cell. A row that cannot be read is kept with its reason.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from xml.etree import ElementTree

from CortexOS.crew import gather_clean, gather_read

KINDS = {"rates": "Rates agreed with the client", "attendance": "Attendance", "invoices": "Invoices to the client", "subs": "Subcontractor bills", "pay": "Pay list"}

# field: the headings that mean it, the most telling first
_SAYS = {
    "client": "client|client name|customer|customer name|bill to|debtor|debtor name|account name|pelanggan|客户|客户名称",
    "site": "site|site name|location|premises|building|work site|tapak|lokasi|地点|站点",
    "role": "role|position|post|designation|job role|category|service|grade|job|jawatan|岗位|职位",
    "rate": "bill rate|bill rate per hour|billing rate|charge rate|rate per hour|hourly rate|rate|rate rm|bill rate rm|unit price|rate hr|kadar|kadar sejam|单价|时薪",
    "ot_rate": "ot rate|overtime rate|ot multiplier|overtime multiplier|ot rate or multiplier|overtime rate or multiplier|ot rate rm|kadar ot|加班单价",
    "from": "from|from date|effective from|valid from|start date|effective date|dari|开始日期",
    "to": "to|to date|effective to|valid to|end date|until|hingga|结束日期",
    "date": "date|work date|attendance date|shift date|duty date|tarikh|日期",
    "worker": "worker|worker name|employee|employee name|staff|staff name|guard name|name|nama|nama pekerja|pekerja|姓名|员工|员工姓名",
    "hours": "normal hours|normal hrs|basic hours|regular hours|hours|hrs|hours worked|qty hours|quantity|qty|jam|jam kerja|jam biasa|工时|正常工时",
    "ot_hours": "ot hours|ot hrs|overtime hours|overtime hrs|overtime|ot|jam ot|jam lebih masa|kerja lebih masa|加班|加班工时",
    "approved": "approved|approval|verified|supervisor approved|approved yes no|approval status|lulus|disahkan|批准|已批准",
    "employer": "employer|subcontractor|sub contractor|agency|company|employed by|majikan|雇主",
    "vendor": "vendor|vendor name|subcontractor|sub contractor|supplier|supplier name|creditor|pembekal|供应商",
    "invoice_no": "invoice no|invoice number|invoice|inv no|doc no|document no|no invois|发票号|发票号码",
    "bill_no": "bill no|bill number|vendor invoice no|supplier invoice no|invoice no|invoice number|inv no|ref no|no bil|账单号",
    "period": "period|service period|billing period|service month|for month|month|bulan|tempoh|月份|期间",
    "period_from": "period from|service from",
    "period_to": "period to|service to",
    "dated": "invoice date|bill date|doc date|document date|date|tarikh invois|发票日期",
    "amount": "amount|line amount|amount rm|net amount|line total|amount excl tax|sub total|jumlah|amaun|金额",
    "agreed": "agreed rate|agreed vendor rate|contract rate|po rate|agreed rate rm",
    "paid": "hours paid|paid hours|total hours paid|jam dibayar|已付工时",
}
SAYS = {k: v.split("|") for k, v in _SAYS.items()}
LABEL = {
    "client": "Client", "site": "Site", "role": "Role", "rate": "Rate per hour", "ot_rate": "Overtime rate or multiplier", "from": "Rate starts", "to": "Rate ends", "date": "Date worked",
    "worker": "Worker", "hours": "Normal hours", "ot_hours": "Overtime hours", "approved": "Approved (yes or no)", "employer": "Employer", "vendor": "Subcontractor", "invoice_no": "Invoice number",
    "bill_no": "Bill number", "period": "Period", "period_from": "Period starts", "period_to": "Period ends", "dated": "Date of the paper", "amount": "Amount", "agreed": "Agreed rate with the subcontractor", "paid": "Hours paid",
}  # fmt: skip
#: what a kind must have, and what it may have
NEEDS = {"rates": ("site", "role", "rate"), "attendance": ("date", "worker", "site", "hours"), "invoices": ("site", "hours", "amount"), "subs": ("vendor", "site", "hours"), "pay": ("worker", "paid")}
MAY = {
    "rates": ("client", "ot_rate", "from", "to"), "attendance": ("role", "ot_hours", "approved", "employer"),
    "invoices": ("invoice_no", "client", "role", "ot_hours", "rate", "period", "period_from", "period_to", "dated"),
    "subs": ("bill_no", "role", "ot_hours", "rate", "amount", "agreed", "period", "period_from", "period_to", "dated"), "pay": ("period", "period_from", "period_to"),
}  # fmt: skip
MOST_FILE = 40 * 1024 * 1024
MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)} | {"mac": 3, "mei": 5, "ogos": 8, "okt": 10, "dis": 12}
YES = {"yes", "\u662f", "\u5df2\u6279\u51c6", "lulus", "y", "approved", "ok", "ya", "true", "1", "ticked", "\u2713", "verified"}
NO = {"no", "\u5426", "belum", "n", "pending", "not approved", "false", "0", "rejected", "tidak", "", "-"}


class FileError(ValueError):
    """One plain sentence for the person."""


class Bad(ValueError):
    """Why one row cannot be read."""


def head_key(text: Any) -> str:
    return " ".join(re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", str(text or "").lower().replace("(rm)", " ")).split())


def _merges(data: bytes) -> list[list[tuple[int, int, int, int]]]:
    """The merged boxes of each sheet, in the order of the sheets. The reader has checked the parts before."""
    out: list[list[tuple[int, int, int, int]]] = []
    with zipfile.ZipFile(io.BytesIO(data)) as pack:
        rel = {r.get("Id"): r.get("Target", "") for r in ElementTree.fromstring(pack.read("xl/_rels/workbook.xml.rels"))}  # noqa: S314 - no DOCTYPE, checked by gather_read
        for el in ElementTree.fromstring(pack.read("xl/workbook.xml")).iter():  # noqa: S314
            if not el.tag.endswith("}sheet"):
                continue
            target = rel.get(next((v for k, v in el.attrib.items() if k.endswith("}id")), ""), "").lstrip("/")
            raw = pack.read(target if target.startswith("xl/") else "xl/" + target)
            boxes = []
            for a, b, c, d in re.findall(rb'<(?:\w+:)?mergeCell ref="([A-Z]+)(\d+):([A-Z]+)(\d+)"', raw):
                col = lambda s: sum((x - 64) * 26**i for i, x in enumerate(reversed(s)))  # noqa: E731
                boxes.append((int(b), col(a), int(d), col(c)))
            out.append(boxes)
    return out


def tables(name: str, data: bytes) -> list[dict[str, Any]]:
    """Each sheet with a header: ``{sheet, header_row, columns, rows: [(row number, cells)], kind, map, unsure, notes}``."""
    if len(data) > MOST_FILE:
        raise FileError(f"This file is larger than {MOST_FILE // 1048576} MB. Send one month at a time.")
    if data.startswith(b"\xd0\xcf\x11\xe0") and "EncryptedPackage".encode("utf-16-le") in data:
        raise FileError("This file has a password. Open it in Excel, take the password off, save it and add it again.")
    try:
        if gather_read.kind_of(name, data) not in {"csv", "xlsx"}:
            raise FileError("Add an Excel file (.xlsx) or a CSV file.")
        got = gather_read.read(name, data)
    except gather_read.ReadError as exc:
        raise FileError(str(exc)) from None
    merged: dict[str, list[tuple[int, int, int, int]]] = {}
    if got.kind == "xlsx":
        from openpyxl import load_workbook

        book = load_workbook(io.BytesIO(data), read_only=True, keep_links=False)
        names, base = book.sheetnames, gather_read.stem(name)
        book.close()
        for title, boxes in zip(names, _merges(data), strict=False):
            merged[base if re.fullmatch(r"(?i)sheet ?\d*", title.strip()) else title] = boxes
    out = []
    for sheet in got.sheets:
        rows = sheet.rows
        for top, left, bottom, right in merged.get(sheet.name, ()):
            if top <= len(rows) and left <= len(rows[top - 1]):
                value = rows[top - 1][left - 1]
                for r in range(top - 1, min(bottom, len(rows))):
                    for c in range(left - 1, right):
                        if c < len(rows[r]) and rows[r][c] in (None, ""):
                            rows[r][c] = value
        t = _table(sheet.name, rows)
        if t:
            t["notes"] = [p for p in got.problems if p.startswith(sheet.name + ":") or got.kind == "csv"]
            out.append(t)
    if not out:
        raise FileError("No row of headings was found in this file. It needs a row with names such as Site, Date, Hours.")
    return out


_ALL = {s for v in SAYS.values() for s in v}


def _table(name: str, rows: Sequence[Sequence[Any]]) -> dict[str, Any] | None:
    best, hits = -1, 1
    for i, row in enumerate(rows[:30]):
        n = sum(1 for c in row if isinstance(c, str) and head_key(c) in _ALL)
        if n > hits:
            best, hits = i, n
    if best < 0:
        return None
    head = [" ".join(str(c or "").split())[:60] for c in rows[best]]
    while head and not head[-1]:
        head.pop()
    width = len(head)
    body = []
    totals = []
    for n, row in enumerate(rows[best + 1 :], best + 2):
        cells = list(row[:width]) + [None] * (width - len(row))
        texts = ["" if c is None else str(c).strip() for c in cells]
        if not any(texts) or [head_key(t) for t in texts] == [head_key(h) for h in head]:
            continue
        if gather_clean._is_total(texts, width):
            totals.append(n)
            continue
        body.append((n, cells))
    kind = guess_kind(head)
    mapping, unsure = guess_map(head, kind)
    return {"sheet": name, "header_row": best + 1, "columns": [h or f"Column {i + 1}" for i, h in enumerate(head)], "rows": body, "kind": kind, "map": mapping, "unsure": unsure, "totals": totals}


def guess_kind(head: Sequence[str]) -> str:
    keys = {head_key(h) for h in head}
    has = lambda field: bool(keys & set(SAYS[field]))  # noqa: E731
    if has("paid") and has("worker"):
        return "pay"
    if has("worker") and has("date") and has("hours"):
        return "attendance"
    if keys & {"vendor", "vendor name", "supplier", "supplier name", "subcontractor", "sub contractor", "creditor", "pembekal", "\u4f9b\u5e94\u5546"} and has("hours"):
        return "subs"
    if has("amount") and has("hours"):
        return "invoices"
    if has("rate") and has("site") and has("role") and not has("hours"):
        return "rates"
    return ""


def guess_map(head: Sequence[str], kind: str) -> tuple[dict[str, int], list[str]]:
    """(field: column number, the fields for which more than one column could be meant)."""
    if not kind:
        return {}, []
    keys = [head_key(h) for h in head]
    out: dict[str, int] = {}
    unsure: list[str] = []
    for field in (*NEEDS[kind], *MAY[kind]):
        hits = sorted((SAYS[field].index(k), i) for i, k in enumerate(keys) if k in SAYS[field] and i not in out.values())
        if not hits:
            continue
        # Two columns that could both be meant are the person's to choose, unless one is the plain name of the thing.
        if len(hits) > 1 and field in ("hours", "rate", "amount", "site", "worker", "paid", "vendor"):
            unsure.append(field)
        else:
            out[field] = hits[0][1]
    return out, unsure


# -- one cell -------------------------------------------------------------------


def words(value: Any) -> str:
    """A name as written. Spaces at the ends and doubled spaces stay visible to the name matching, so only newlines are folded."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return "" if value is None else str(value).replace("\r", " ").replace("\n", " ")[:200]


def number(value: Any, what: str) -> Decimal | None:
    """None for an empty cell. Raises ``Bad`` for anything that is not one number."""
    if value is None or isinstance(value, str) and value.strip() in ("", "-"):
        return None
    if isinstance(value, bool) or isinstance(value, datetime | date):
        raise Bad(f"{what} is not a number: {value}")
    if isinstance(value, int | float):
        try:
            got = Decimal(str(value))
        except InvalidOperation:
            raise Bad(f"{what} is not a number: {value}") from None
        if not got.is_finite() or abs(got) > 10**10:
            raise Bad(f"{what} is not a number: {value}")
        return got.quantize(Decimal("0.0001")) if int(got.as_tuple().exponent) < -4 else got
    text = str(value).strip()
    amount = gather_clean.money(text)
    if amount is None or amount.percent:
        m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*[xX]", text)
        if m:
            return Decimal(m[1])
        raise Bad(f"{what} is not a number: {text[:40]!r}")
    found = amount.value(False)
    if abs(found) > 10**10:
        raise Bad(f"{what} is not a number: {text[:40]!r}")
    return found


def a_day(value: Any, what: str) -> date | None:
    if value is None or isinstance(value, str) and not value.strip():
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, int | float) and 40000 <= value <= 60000:
        return date(1899, 12, 30) + timedelta(days=int(value))
    text = _cjk(str(value).strip())
    got = gather_clean.day(text)
    when = got.value(True) if got else None
    if when is None:
        raise Bad(f"{what} is not a date: {text[:40]!r}")
    return when.date()


def _cjk(text: str) -> str:
    """2026\u5e7411\u67083\u65e5 as 2026-11-3, and 2026\u5e7411\u6708 as 2026-11."""
    text = re.sub(r"(\d{4})\s*\u5e74\s*(\d{1,2})\s*\u6708\s*(\d{1,2})\s*\u65e5", r"\1-\2-\3", text)
    return re.sub(r"(\d{4})\s*\u5e74\s*(\d{1,2})\s*\u6708(?:\u4efd)?", r"\1-\2", text)


def month_end(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def period(value: Any) -> tuple[date, date] | None:
    """Nov 2026, 11/2026, 2026-11, or two dates with "to" or a dash between."""
    if value is None or isinstance(value, str) and not value.strip():
        return None
    if isinstance(value, date):
        first = a_day(value, "Period").replace(day=1)  # type: ignore[union-attr]
        return first, month_end(first)
    text = _cjk(str(value).strip().lower())
    m = re.fullmatch(r"([a-z]{3,9})[\s\-'/.]*(\d{2}|\d{4})", text)
    year = month = 0
    if m and m[1][:4] in MONTHS or m and m[1][:3] in MONTHS:
        year, month = int(m[2]), MONTHS.get(m[1][:4]) or MONTHS[m[1][:3]]
    elif m := re.fullmatch(r"(\d{1,2})[/\-](\d{4})", text):
        year, month = int(m[2]), int(m[1])
    elif m := re.fullmatch(r"(\d{4})[/\-](\d{1,2})", text):
        year, month = int(m[1]), int(m[2])
    if month:
        if not 1 <= month <= 12:
            raise Bad(f"Period is not a month: {text[:40]!r}")
        first = date(year + (2000 if year < 100 else 0), month, 1)
        return first, month_end(first)
    parts = re.split(r"\s+(?:to|till|until|hingga|[\u2013\u2014\-~])\s+|\s*[\u2013\u2014~]\s*", text)
    if len(parts) == 2:
        a, b = a_day(parts[0], "Period"), a_day(parts[1], "Period")
        if a and b and a <= b and (b - a).days < 400:
            return a, b
    raise Bad(f"Period cannot be read: {text[:40]!r}")


def rows(table: dict[str, Any], file: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(rows read, rows not read with why). Each keeps where it came from."""
    kind, mapping = table["kind"], table["map"]
    good: list[dict[str, Any]] = []
    bad: list[dict[str, Any]] = []
    for n, cells in table["rows"]:
        src = (file, table["sheet"], n, table["columns"], cells)
        get = lambda f: cells[mapping[f]] if f in mapping and mapping[f] < len(cells) else None  # noqa: B023, E731
        try:
            r = _row(kind, get, mapping)
        except Bad as exc:
            bad.append({"src": src, "why": str(exc), "kind": kind, "site": words(get("site")).strip()})
            continue
        if r is not None:
            r["src"] = src
            good.append(r)
    return good, bad


def _row(kind: str, get: Any, mapping: dict[str, int]) -> dict[str, Any] | None:
    r: dict[str, Any] = {f: words(get(f)) for f in ("client", "site", "role", "worker", "employer", "vendor", "invoice_no", "bill_no") if f in mapping}
    for f in NEEDS[kind]:
        if f in ("site", "worker", "vendor", "role") and not r.get(f, "").strip():
            raise Bad(f"{LABEL[f]} is empty")
    if kind == "rates":
        r["rate"] = number(get("rate"), "Rate")
        if r["rate"] is None or r["rate"] <= 0:
            raise Bad("Rate is empty or not above 0")
        ot = number(get("ot_rate"), "Overtime rate")
        # up to 5 is a multiplier (1.5), anything above is ringgit per hour
        r["ot_rate"] = None if ot is None else (r["rate"] * ot).quantize(Decimal("0.0001")) if ot <= 5 else ot
        r["from"], r["to"] = a_day(get("from"), "From date") or date.min, a_day(get("to"), "To date") or date.max
        if r["to"] < r["from"]:
            raise Bad("The rate ends before it starts")
        return r
    r["hours"] = number(get("paid" if kind == "pay" else "hours"), "Hours")
    r["ot_hours"] = number(get("ot_hours"), "Overtime hours")
    if kind == "attendance":
        r["date"] = a_day(get("date"), "Date")
        if r["date"] is None:
            raise Bad("Date is empty")
        if r["hours"] is None and not r["ot_hours"]:
            raise Bad("Hours are empty (a formula that was never calculated also shows like this)")
        r["hours"], r["ot_hours"] = r["hours"] or Decimal(0), r["ot_hours"] or Decimal(0)
        if r["hours"] < 0 or r["ot_hours"] < 0:
            raise Bad("Hours are below 0")
        r["approved"] = True
        if "approved" in mapping:
            said = words(get("approved")).strip().lower()
            if isinstance(get("approved"), bool):
                said = "yes" if get("approved") else "no"
            if said not in YES | NO:
                raise Bad(f"Approved says {said[:30]!r}, which is neither yes nor no")
            r["approved"] = said in YES
        return r
    if kind == "pay":
        if r["hours"] is None:
            raise Bad("Hours paid is empty")
        r["ot_hours"] = r["ot_hours"] or Decimal(0)
    else:
        r["amount"] = number(get("amount"), "Amount")
        r["rate"] = number(get("rate"), "Rate")
        r["agreed"] = number(get("agreed"), "Agreed rate")
        if r["hours"] is None and not r["ot_hours"] and not r["amount"]:
            raise Bad("Hours are empty, so this line cannot be compared")
        r["hours"], r["ot_hours"] = r["hours"] or Decimal(0), r["ot_hours"] or Decimal(0)
        # a credit note may carry the minus on the amount only
        if r["amount"] is not None and r["amount"] < 0 and r["hours"] + r["ot_hours"] > 0:
            r["hours"], r["ot_hours"] = -r["hours"], -r["ot_hours"]
        if r["amount"] is None:
            if r["rate"] is None or r["ot_hours"] and kind == "invoices":
                raise Bad("Amount is empty")
            r["amount"] = ((r["hours"] + r["ot_hours"]) * r["rate"]).quantize(Decimal("0.01"))
    r["dated"] = a_day(get("dated"), "Date")
    a, b = a_day(get("period_from"), "Period start"), a_day(get("period_to"), "Period end")
    r["period"] = (a, b) if a and b else period(get("period"))
    if r["period"] and r["period"][1] < r["period"][0]:
        raise Bad("The period ends before it starts")
    return r
