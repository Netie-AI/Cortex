"""The five files of a month, turned into rows the checks can trust. No model reads or guesses anything here.

Files are opened by ``gather_read`` (the reader every upload of this app goes through). This file only finds the header row, says
which column is what (and asks when it cannot tell), and reads each cell. A row that cannot be read is kept with its reason.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from xml.etree import ElementTree

from CortexOS.crew import gather_clean, gather_read

KINDS = {"penalties": "Penalty list", "rates": "Rates agreed with the client", "attendance": "Attendance", "invoices": "Invoices to the client", "subs": "Subcontractor bills", "pay": "Pay list"}

# field: the headings that mean it, the most telling first
_SAYS = {
    "client": "client|client name|customer|customer name|bill to|debtor|debtor name|account name|pelanggan|nama pelanggan|nama klien|vendor|vendor name|supplier|supplier name|contractor|contractor name|service provider|provider|guard company|security company|cleaning company|firm|kontraktor|nama kontraktor|syarikat|nama syarikat|syarikat kawalan|pembekal perkhidmatan|客户|客户名称",
    "site": "site|site name|location|premises|building|work site|tapak|lokasi|nama tapak|property|property name|building name|premise|premis|project|project name|tower|block|condominium|bangunan|nama bangunan|nama premis|hartanah|projek|nama projek|blok|menara|地点|站点",
    "role": "role|position|post|designation|job role|category|service|grade|job|staff type|type of staff|jawatan|perkhidmatan|岗位|职位",
    "rate": "bill rate|unit rate|bill rate per hour|billing rate|charge rate|rate per hour|hourly rate|rate|rate rm|bill rate rm|unit price|rate hr|kadar|kadar sejam|kadar seorang sebulan|kadar sebulan|harga sebulan|kadar bulanan|harga bulanan|monthly rate|rate per month|price per month|rate per head per month|monthly price|monthly price per head|fixed monthly price|monthly fee|kadar sehari|kadar seorang sehari|rate per shift|rate per day|shift rate|day rate|单价|时薪",
    "ot_rate": "kadar ot sejam|ot rate|overtime rate|ot multiplier|overtime multiplier|ot rate or multiplier|overtime rate or multiplier|ot rate rm|kadar ot|加班单价",
    "from": "from|from date|effective from|valid from|start date|effective date|dari|开始日期",
    "to": "to|to date|effective to|valid to|end date|until|hingga|结束日期",
    "date": "date|work date|attendance date|shift date|duty date|tarikh|日期",
    "worker": "worker|worker name|employee|employee name|staff|staff name|guard name|name|nama|nama pekerja|pekerja|姓名|员工|员工姓名",
    "heads": "heads|head count|headcount|no of guards|no of cleaners|no of workers|number of workers|manpower|strength|no of staff|number of staff|no of personnel|number of guards|number of cleaners|posts|no of posts|guards|cleaners|complement|kekuatan|bil pengawal|bilangan pengawal|bil pekerja|bil pekerja kontrak|bilangan pekerja|bilangan|jumlah pekerja|pax|qty",
    "shift": "shift|syif|shift day or night|day or night|shift type|waktu syif",
    "shift_hours": "hours per shift|hours a shift|shift hours|jam sesyif|jam per syif|jam syif|jam sehari|hours per day",
    "days": "days|days per month|days a month|no of days|hari|bil hari|bilangan hari",
    "offence": "offence|offense|violation|kesalahan|breach|penalty type",
    "tax": "sst|sst amount|sst rm|service tax|tax amount|cukai",
    "deduct": "deduction per shift|deduction per missed shift|deduction per absent day|absent deduction|deduction per day|absent day deduction|deduction per absence|deduction per absent shift|penalty per absent day|penalty per absence|deduction|potongan tidak hadir sesyif|potongan tidak hadir sehari|potongan tidak hadir|potongan sehari|potongan|penalty per shift",
    "desc": "description|particulars|butiran|keterangan|perkara|item description|item",
    "uom": "uom|unit|unit of measure|unit ukuran",
    "mark": "mark|status|attendance status|duty status|attendance|present or absent|present absent|present|kehadiran|status kehadiran|hadir",
    "per": "charged per|charge per|charged by|charge by|charge basis|charging basis|billing basis|basis|basis of charge|rate basis|rate unit|rate per|per|unit|uom|unit of measure|dikira setiap|dikira|caj setiap|dicaj setiap|asas caj|asas kadar|unit kadar|setiap",
    "hours": "normal hours|normal hrs|basic hours|regular hours|hours|hrs|hours worked|qty hours|quantity|qty|kuantiti|shifts|jam|jam kerja|jam biasa|工时|正常工时",
    "ot_hours": "ot hours|ot hrs|overtime hours|overtime hrs|overtime|ot|jam ot|jam lebih masa|kerja lebih masa|加班|加班工时",
    "approved": "approved|approval|verified|supervisor approved|approved yes no|approval status|lulus|disahkan|批准|已批准",
    "employer": "employer|subcontractor|sub contractor|agency|company|employed by|majikan|雇主",
    "vendor": "vendor|vendor name|subcontractor|sub contractor|supplier|supplier name|creditor|pembekal|供应商",
    "invoice_no": "invoice no|invoice number|invoice|inv no|doc no|document no|no invois|发票号|发票号码",
    "bill_no": "bill no|bill number|vendor invoice no|supplier invoice no|invoice no|invoice number|inv no|ref no|no bil|账单号",
    "period": "period|service period|billing period|service month|for month|month|bulan|tempoh|月份|期间",
    "period_from": "period from|service from",
    "period_to": "period to|service to",
    "dated": "invoice date|bill date|doc date|document date|date|tarikh invois|tarikh|发票日期",
    "amount": "amount|line amount|amount rm|net amount|line total|amount excl tax|sub total|jumlah|amaun|金额|denda|penalty|penalty amount",
    "agreed": "agreed rate|agreed vendor rate|contract rate|po rate|agreed rate rm",
    "paid": "hours paid|paid hours|total hours paid|jam dibayar|已付工时",
}
SAYS = {k: v.split("|") for k, v in _SAYS.items()}
#: headings that mean the price in a price list only: a bill may carry both its own price and "Contract rate"
_PRICE = ("contract rate", "contract price", "agreed rate", "price", "kadar kontrak", "harga", "harga kontrak")
LABEL = {
    "client": "Client", "site": "Site", "role": "Role", "rate": "Price or rate", "heads": "People in the contract", "deduct": "Taken off for one missed shift", "desc": "Description", "uom": "Unit", "mark": "At work or absent", "per": "Charged per (hour, shift or month)", "shift": "Shift (day or night)", "shift_hours": "Hours in one shift", "days": "Days in a month", "offence": "What happened", "tax": "SST", "ot_rate": "Overtime rate or multiplier", "from": "Rate starts", "to": "Rate ends", "date": "Date worked",
    "worker": "Worker", "hours": "Normal hours", "ot_hours": "Overtime hours", "approved": "Approved (yes or no)", "employer": "Employer", "vendor": "Subcontractor", "invoice_no": "Invoice number",
    "bill_no": "Bill number", "period": "Period", "period_from": "Period starts", "period_to": "Period ends", "dated": "Date of the paper", "amount": "Amount", "agreed": "Agreed rate with the subcontractor", "paid": "Hours paid",
}  # fmt: skip
#: what a kind must have, and what it may have
NEEDS = {"rates": ("site", "rate"), "attendance": ("date", "worker", "site", "hours"), "invoices": ("hours", "amount"), "subs": ("vendor", "site", "hours"), "pay": ("worker", "paid"), "penalties": ("site", "amount")}
MAY = {
    "rates": ("client", "role", "shift", "shift_hours", "days", "heads", "per", "deduct", "ot_rate", "from", "to"), "attendance": ("role", "shift", "ot_hours", "approved", "employer", "mark"),
    "invoices": ("site", "invoice_no", "client", "role", "shift", "ot_hours", "rate", "period", "period_from", "period_to", "dated", "desc", "uom", "days", "tax"), "penalties": ("dated", "offence", "worker", "client"),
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
        t = _grid(sheet.name, rows, name) or _table(sheet.name, rows)
        if t:
            t["notes"] = [p for p in got.problems if p.startswith(sheet.name + ":") or got.kind == "csv"]
            out.append(t)
    if not out:
        raise FileError("No row of headings was found in this file. It needs a row with names such as Site, Date, Hours.")
    return out


_ALL = {s for v in SAYS.values() for s in v} | set(_PRICE)


def _table(name: str, rows: Sequence[Sequence[Any]]) -> dict[str, Any] | None:
    best, hits = -1, 1
    for i, row in enumerate(rows[:30]):
        n = sum(1 for c in row if isinstance(c, str) and (head_key(c) in _ALL or _priced(head_key(c))))
        if n > hits:
            best, hits = i, n
    if best < 0:
        best = _strange_head(rows)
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
    if kind == "attendance":
        _status(mapping, unsure, body)
    return {"sheet": name, "header_row": best + 1, "columns": [h or f"Column {i + 1}" for i, h in enumerate(head)], "rows": body, "kind": kind, "map": mapping, "unsure": unsure, "totals": totals}


def _strange_head(rows: Sequence[Sequence[Any]]) -> int:
    """A row of headings in words this file does not know: four words or more, with rows under it that fill the same columns and hold a number."""
    filled = lambda row: {i for i, c in enumerate(row) if c is not None and str(c).strip()}  # noqa: E731
    for i, row in enumerate(rows[:30]):
        at = filled(row)
        if len(at) < 4 or not all(isinstance(row[c], str) and not re.search(r"\d", row[c]) and len(row[c]) <= 60 for c in at):
            continue
        under = [r for r in rows[i + 1 : i + 6] if len(filled(r) & at) >= max(3, len(at) - 2)]
        if under and any(isinstance(c, int | float) or isinstance(c, str) and gather_clean.money(c) for r in under for c in r if c is not None):
            return i
    return -1


def _status(mapping: dict[str, int], unsure: list[str], body: list[tuple[int, list[Any]]]) -> None:
    """A column headed Status says who was at work, or it says something else (approved, paid). What stands in it decides."""
    if "mark" not in mapping:
        return
    said = [str(c[mapping["mark"]]).strip() for _, c in body[:400] if c[mapping["mark"]] not in (None, "")]
    if not said or sum(1 for t in said if mark_of(t, {})[1]) * 5 < len(said) * 4 and "hours" in mapping:
        del mapping["mark"]
        return


# -- the monthly attendance grid: names down, days across --------------------------------

#: what a mark means: present, absent, on leave, or not a working day
MEANINGS = {"present": "At work", "absent": "Absent", "leave": "On leave or sick", "off": "Day off or holiday"}
_CODES = {c: "present" for c in ("P", "\u2713", "\u2714", "/", "1", "D", "N", "M", "DS", "NS", "HADIR", "PRESENT", "S1", "S2", "S3", "PAGI", "MALAM", "PETANG")}
_CODES |= {c: "absent" for c in ("A", "AB", "ABS", "TH", "ABSENT", "TIDAK HADIR", "PONTENG")}
_CODES |= {c: "leave" for c in ("MC", "AL", "EL", "UL", "CL", "ML", "PL", "HL", "CUTI", "CS", "CT")}
_CODES |= {c: "off" for c in ("OFF", "OD", "RD", "R", "REST", "PH", "H", "CU", "-", "CUTI UMUM")}
_CODES |= {c: "present" for c in ("AT WORK", "WORKED", "ON DUTY", "ATTENDED", "ON SITE", "BERTUGAS", "YES", "Y", "\u51fa\u52e4")}
_CODES |= {c: "absent" for c in ("NOT PRESENT", "NO SHOW", "NO-SHOW", "DID NOT COME", "TAK HADIR", "T/HADIR", "AWOL", "\u7f3a\u52e4")}
_CODES |= {c: "leave" for c in ("LEAVE", "ON LEAVE", "SICK", "SICK LEAVE", "MEDICAL LEAVE", "ANNUAL LEAVE", "EMERGENCY LEAVE", "CUTI SAKIT", "CUTI TAHUNAN")}
_CODES |= {c: "off" for c in ("OFF DAY", "DAY OFF", "REST DAY", "PUBLIC HOLIDAY", "HOLIDAY", "CUTI MINGGUAN", "REHAT")}
_TWICE = {"D/N", "DN", "D+N", "2P", "PP"}


def _said(text: str) -> str:
    """What the words of a legend mean, or nothing."""
    t = head_key(text)
    for meaning, words_ in (("absent", r"tidak hadir|absent|ponteng"), ("off", r"cuti mingguan|cuti umum|\boff\b|rest|rehat|holiday"), ("leave", r"cuti|leave|sick|medical|sakit"), ("present", r"hadir|present|work|shift|syif|siang|malam|pagi|day|night|duty|bertugas")):
        if re.search(words_, t):
            return meaning
    return ""


def legend(rows: Sequence[Sequence[Any]]) -> dict[str, str]:
    """"P=HADIR, A=TIDAK HADIR" anywhere in the sheet, or a code in one cell and its words in the next under a legend title."""
    out: dict[str, str] = {}
    listing = False
    for row in rows:
        texts = [str(c).strip() for c in dict.fromkeys(row) if isinstance(c, str) and c.strip()]
        for text in texts:
            for code, meaning in re.findall(r"([A-Za-z0-9\u2713\u2714/+]{1,4})\s*=\s*([^,;=|]+?)(?=\s*(?:[,;|]|$|\s[A-Za-z0-9\u2713/]{1,4}\s*=))", text):
                if _said(meaning):
                    out[code.upper()] = _said(meaning)
        if texts and re.match(r"(?i)\s*(petunjuk|legend|kod\b|code)", texts[0]):
            listing = True
        if listing and len(texts) == 2 and len(texts[0]) <= 4 and _said(texts[1]):
            out[texts[0].upper()] = _said(texts[1])
    return out


def _day_no(c: Any) -> int:
    if isinstance(c, datetime | date):
        return c.day
    text = str(c).strip() if c is not None else ""
    m = re.fullmatch(r"(\d{1,2})(?:\.0)?", text)
    return int(m[1]) if m and 1 <= int(m[1]) <= 31 else 0


def month_in(text: str) -> tuple[int, int] | None:
    """(year, month) named in a line of words: "Bulan: November 2026", "Cleaning services - Nov 2026", "11/2026"."""
    low = _cjk(str(text).lower())
    for word, year in re.findall(r"(?<![a-z])([a-z]{3,9})[\s\-'/.,_]*(20\d\d|\d\d(?!\d))", low):
        month = _MONTH_WORDS.get(word)
        if month:
            return int(year) + (2000 if len(year) == 2 else 0), month
    m = re.search(r"(?:month|bulan|period|tempoh)\D{0,8}(\d{1,2})\s*[/\-]\s*(20\d\d)", low)
    return (int(m[2]), int(m[1])) if m and 1 <= int(m[1]) <= 12 else None


_MONTH_WORDS = {w: i for i, names in enumerate(("jan january januari", "feb february februari", "mar march mac", "apr april", "may mei", "jun june", "jul july julai", "aug august ogos", "sep sept september", "oct october okt oktober", "nov november", "dec december dis disember"), 1) for w in names.split()}


def _grid(name: str, rows: Sequence[Sequence[Any]], file: str) -> dict[str, Any] | None:
    """A sheet with the days of a month across. Each worker and day with a mark becomes one row."""
    head_at, cols = -1, {}
    for i, row in enumerate(rows[:30]):
        run: dict[int, int] = {}
        want = 1
        for c, value in enumerate(row):
            if _day_no(value) == want:
                run[want] = c
                want += 1
        if want > 10:
            head_at, cols = i, run
            break
    if head_at < 0:
        return None
    first, last = cols[1], cols[max(cols)]
    head = [head_key(c) if isinstance(c, str) else "" for c in rows[head_at]]
    above = [head_key(c) if isinstance(c, str) else "" for c in rows[head_at - 1]] if head_at else []

    def column(field: str, where: Iterable[int]) -> int:
        for c in where:
            for line in (head, above):
                if c < len(line) and line[c] in SAYS[field]:
                    return c
        return -1

    who = column("worker", range(first))
    if who < 0:
        return None
    site_col, role_col = column("site", range(first)), column("role", range(first))
    emp_col = column("employer", range(first))
    ot_col = column("ot_hours", range(last + 1, len(head)))
    if ot_col < 0:
        ot_col = next((c for c in range(last + 1, len(head)) if re.search(r"\bot\b|lebih masa|overtime", head[c])), -1)
    titles = [str(c) for row in rows[:head_at] for c in dict.fromkeys(row) if c not in (None, "")]
    site, month = "", None
    for text in titles:
        month = month or month_in(text)
        m = re.search(r"(?i)^\s*(?:nama tapak|tapak|lokasi|site|location|premis)\s*[:\-]\s*(.+)$", text) or re.search(r"(?i)(?:kehadiran|attendance|roster|jadual)[^-:\u2013]*(?:\s[-\u2013]\s|:\s*)(.+)$", text)
        if m and not site and not month_in(m[1]):
            site = m[1].strip()
    if not month:
        month = next((month_in(t) for t in (file, name) if month_in(t)), None)
        month = month or next(((c.year, c.month) for c in rows[head_at] if isinstance(c, datetime | date)), None)
    if not site and not re.fullmatch(r"(?i)\s*(sheet|jadual|attendance|kehadiran)\s*\d*\s*", name) and not month_in(name):
        site = name.strip()
    body: list[tuple[int, list[Any]]] = []
    people = 0
    for n, row in enumerate(rows[head_at + 1 :], head_at + 2):
        cells = list(row) + [None] * (len(head) - len(row))
        worker = words(cells[who]).strip()
        marks = [(d, cells[c]) for d, c in cols.items() if cells[c] is not None and str(cells[c]).strip() != ""]
        if not worker or not marks or re.match(r"(?i)(jumlah|total|petunjuk|legend|disediakan|disahkan)", worker) or worker.replace(".", "").isdigit():
            continue
        people += 1
        ot = cells[ot_col] if ot_col >= 0 else None
        keyed = legend(rows)
        worked = next((i for i, (_, m) in enumerate(marks) if mark_of(m, keyed)[1] == "present"), 0)
        for i, (d, mark) in enumerate(marks):
            body.append((n, [words(cells[site_col]).strip() if site_col >= 0 else site, worker, f"{d}/{month[1]}/{month[0]}" if month else "", mark, ot if i == worked else None, words(cells[role_col]).strip() if role_col >= 0 else "", words(cells[emp_col]).strip() if emp_col >= 0 else ""]))
    if not body:
        return None
    mapping = {"site": 0, "worker": 1, "date": 2, "hours": 3, "mark": 3, "ot_hours": 4}
    if role_col >= 0:
        mapping["role"] = 5
    if emp_col >= 0:
        mapping["employer"] = 6
    footer = " ".join(str(c) for row in rows[head_at + 1 :] for c in dict.fromkeys(row) if isinstance(c, str))
    unsigned = bool(re.search(r"(?i)(disahkan|verified by|signed by|acknowledged by|approved by|property manager)[^:_]{0,30}:?\s*_{3,}", footer))
    info = {"site": site, "people": people, "month": date(month[0], month[1], 1).strftime("%B %Y") if month else "", "legend": legend(rows), "unsigned": unsigned}
    return {"sheet": name, "header_row": head_at + 1, "columns": ["Site", "Name", "Date", "Mark", "OT hours", "Role", "Employer"], "rows": body, "kind": "attendance", "map": mapping, "unsure": [], "totals": [], "grid": info}


def mark_of(value: Any, key: dict[str, str]) -> tuple[str, str, int, Decimal | None]:
    """(code, meaning, shifts, hours when the cell is a number of hours). The meaning is empty when nobody has said it."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    code = " ".join(str(value).split()).upper()
    if code in key:
        return code, key[code], 1, None
    if code in _TWICE:
        return code, "present", 2, None
    if code in _CODES:
        return code, _CODES[code], 1, None
    if re.fullmatch(r"\d{1,2}(\.\d+)?", code) and 2 <= float(code) <= 24:
        return code, "present", 1, Decimal(code)
    return code, "", 0, None


def _priced(k: str) -> bool:
    """"Kadar seorang sebulan", "Price per guard per month": a price heading with its unit in words."""
    return bool(re.search(r"\b(kadar|rate|harga|price)\b", k) and re.search(r"sebulan|bulanan|month|sejam|hour|sehari|shift|per day", k) and not re.search(r"\bot\b|overtime|lebih masa|potongan|deduct|agreed", k))


def guess_kind(head: Sequence[str]) -> str:
    keys = {head_key(h) for h in head}
    has = lambda field: bool(keys & set(SAYS[field]))  # noqa: E731
    if has("offence") and has("site") and (has("amount") or keys & {"penalty", "penalty rm", "denda", "denda rm"}):
        return "penalties"
    if has("paid") and has("worker"):
        return "pay"
    if has("worker") and has("date") and (has("hours") or has("mark") and not has("amount")):
        return "attendance"
    if keys & {"vendor", "vendor name", "supplier", "supplier name", "subcontractor", "sub contractor", "creditor", "pembekal", "\u4f9b\u5e94\u5546"} and has("hours"):
        return "subs"
    if has("amount") and has("hours"):
        return "invoices"
    if has("amount") and has("invoice_no") and has("desc") and not has("worker"):  # a bill with no quantity we know: the page asks
        return "invoices"
    priced = has("rate") or any(_priced(k) or k in _PRICE for k in keys)
    if priced and has("site") and not has("amount") and (has("role") or has("heads") or has("client") or has("deduct")) and not has("worker") and not has("date"):
        return "rates"
    if priced and not has("amount") and not has("worker") and not has("date") and sum(has(f) for f in ("client", "role", "heads", "deduct", "per", "shift")) >= 3:
        return "rates"  # a price list whose column for the building has a name we do not know: the page asks which it is
    return ""


def missing(kind: str, mapping: dict[str, int]) -> list[str]:
    """The columns that must be chosen before the sheet can be read. A roster that says who was at work needs no hours."""
    return [f for f in NEEDS.get(kind, ()) if f not in mapping and not (f == "hours" and kind == "attendance" and "mark" in mapping)]


def known_heads(head: Sequence[str]) -> int:
    return sum(1 for h in head if head_key(h) in _ALL or _priced(head_key(h)))


def guess_map(head: Sequence[str], kind: str) -> tuple[dict[str, int], list[str]]:
    """(field: column number, the fields for which more than one column could be meant)."""
    if not kind:
        return {}, []
    keys = [head_key(h) for h in head]
    out: dict[str, int] = {}
    unsure: list[str] = []
    for field in (*NEEDS[kind], *MAY[kind]):
        hits = sorted((SAYS[field].index(k), i) for i, k in enumerate(keys) if k in SAYS[field] and i not in out.values())
        if field == "site" and len(hits) > 1:  # a project beside a site is something else; a block beside a building is asked
            hits = [x for x in hits if not keys[x[1]].startswith(("project", "projek", "nama projek"))] or hits
        if not hits and kind == "rates":
            test = {"rate": lambda k: _priced(k) or k in _PRICE, "heads": lambda k: bool(re.search(r"bil pekerja|bilangan|headcount|no of (guard|cleaner|worker)", k)), "deduct": lambda k: bool(re.search(r"potongan|deduct|penalt", k))}.get(field)
            hits = [(0, i) for i, k in enumerate(keys) if test and i not in out.values() and test(k)][:1]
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


def rows(table: dict[str, Any], file: str, codes: dict[str, str] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(rows read, rows not read with why). Each keeps where it came from."""
    kind, mapping = table["kind"], table["map"]
    good: list[dict[str, Any]] = []
    bad: list[dict[str, Any]] = []
    for n, cells in table["rows"]:
        src = (file, table["sheet"], n, table["columns"], cells)
        get = lambda f: cells[mapping[f]] if f in mapping and mapping[f] < len(cells) else None  # noqa: B023, E731
        try:
            if kind == "invoices" and is_tax(f"{words(get('desc'))}", words(get("uom"))):
                r = _tax_row(get)
            elif table.get("grid") and kind == "attendance":
                r = {**_grid_row(get, {**table["grid"]["legend"], **(codes or {})}), "unsigned": table["grid"]["unsigned"]}
            else:
                r = _row(kind, get, mapping, codes or {})
        except Bad as exc:
            bad.append({"src": src, "why": str(exc), "kind": kind, "site": words(get("site")).strip()})
            continue
        if r is not None:
            r["src"] = src
            for field, as_ in (("rate", "rate_head"), ("hours", "hours_head")):
                if kind in ("rates", "invoices") and field in mapping:
                    r[as_] = table["columns"][mapping[field]]
            good.append(r)
    return good, bad


def _grid_row(get: Any, key: dict[str, str]) -> dict[str, Any]:
    site, worker = words(get("site")).strip(), words(get("worker")).strip()
    if not site:
        raise Bad("The sheet does not say which site this is. Put the site in the title or the sheet name.")
    on = a_day(get("date"), "Date")
    if on is None:
        raise Bad("The sheet does not say which month this is. Write it in the title, such as November 2026.")
    code, meaning, shifts, hours = mark_of(get("mark"), key)
    if not meaning:
        raise Bad(f"It is not known yet what the mark {code[:20]!r} means")
    ot = number(get("ot_hours"), "Overtime hours") or Decimal(0)
    if ot < 0:
        raise Bad("Hours are below 0")
    return {"site": site, "worker": worker, "code": code, "role": words(get("role")).strip(), "date": on, "mark": meaning, "employer": words(get("employer")).strip(), "shifts": shifts if meaning == "present" else 0, "hours": hours or Decimal(0), "no_hours": hours is None and meaning == "present", "ot_hours": ot, "approved": True, "grid": True}


_TAX = r"(?:sst|gst|sales\s*(?:&|and)\s*service\s*tax|service\s*tax|sales\s*tax|cukai(?:\s*(?:perkhidmatan|jualan(?:\s*dan\s*perkhidmatan)?))?)"


def is_tax(desc: str, uom: str = "") -> bool:
    """A line that is only the tax: "SST 8%", "Add: 8% service tax", "8% SST on the above". Not "Guards, SST included"."""
    text = " ".join((desc.strip() or uom.strip()).lower().split())
    return bool(re.match(rf"(?:(?:add|plus|tambah|campur)\s*[:\-]?\s*)?(?:\d+(?:\.\d+)?\s*%\s*)?{_TAX}\b", text))


def _tax_row(get: Any) -> dict[str, Any]:
    """Only the amount and the date are read: the quantity of a tax line is often written "8%"."""
    r: dict[str, Any] = {f: words(get(f)) for f in ("client", "site", "role", "invoice_no", "desc", "uom")}
    amount = number(get("amount"), "Amount")
    if amount is None:
        raise Bad("Amount is empty")
    span = None
    try:
        span = period(get("period"))
    except Bad:
        pass
    return {**r, "amount": amount, "hours": Decimal(0), "ot_hours": Decimal(0), "rate": None, "period": span, "dated": a_day(get("dated"), "Date"), "tax_line": True}


def _row(kind: str, get: Any, mapping: dict[str, int], codes: dict[str, str]) -> dict[str, Any] | None:
    r: dict[str, Any] = {f: words(get(f)) for f in ("client", "site", "role", "worker", "employer", "vendor", "invoice_no", "bill_no", "desc", "uom", "shift", "per", "offence") if f in mapping}
    for f in NEEDS[kind]:
        if f in ("site", "worker", "vendor", "role") and not r.get(f, "").strip():
            raise Bad(f"{LABEL[f]} is empty")
    if kind == "penalties":
        r["amount"], r["dated"] = number(get("amount"), "Penalty"), a_day(get("dated"), "Date")
        if r["amount"] is None:
            raise Bad("Penalty amount is empty")
        r["hours"] = r["ot_hours"] = Decimal(0)
        r["period"] = None
        return r
    if kind == "rates":
        r.setdefault("role", "")
        r["shift_hours"], r["days"] = number(get("shift_hours"), "Hours in one shift"), number(get("days"), "Days")
        if r["shift_hours"] is not None and not 0 < r["shift_hours"] <= 24 or r["days"] is not None and not 0 < r["days"] <= 31:
            raise Bad("Hours in a shift or days in a month is not a sensible number")
        r["heads"], r["deduct"] = number(get("heads"), "People in the contract"), number(get("deduct"), "Deduction")
        if r["heads"] is not None and not 0 < r["heads"] <= 10000 or r["deduct"] is not None and r["deduct"] < 0:
            raise Bad("People in the contract or the deduction is not a sensible number")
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
    away = ""
    if kind == "attendance" and "mark" not in mapping and isinstance(get("hours"), str) and re.search(r"[A-Za-z]{2}", get("hours")):
        away = mark_of(get("hours"), codes)[1]  # "Absent" or "MC" written where the hours stand
    if away in ("absent", "leave", "off"):
        r["mark"], r["shifts"], r["marked"] = away, 0, True
    r["hours"] = Decimal(0) if "mark" in r else number(get("paid" if kind == "pay" else "hours"), "Hours")
    r["ot_hours"] = number(get("ot_hours"), "Overtime hours")
    if kind == "attendance":
        r["date"] = a_day(get("date"), "Date")
        if r["date"] is None:
            raise Bad("Date is empty")
        if "mark" in mapping:
            _, meaning, shifts, _ = mark_of(get("mark"), codes)
            if get("mark") in (None, "") and r["hours"]:
                meaning, shifts = "present", 1
            if not meaning:
                raise Bad(f"It is not known yet what {words(get('mark'))[:20]!r} means" if words(get("mark")).strip() else "It does not say whether this person was at work")
            r["mark"], r["shifts"], r["marked"] = meaning, shifts if meaning == "present" else 0, True
            r["no_hours"] = r["hours"] is None and meaning == "present"
            r["hours"] = (r["hours"] or Decimal(0)) if meaning == "present" else Decimal(0)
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
        r["tax"], r["days"] = number(get("tax"), "SST"), number(get("days"), "Days")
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
    if not r["period"] and kind in ("invoices", "subs"):
        named = month_in(r.get("desc", ""))
        if named:  # a month named in the words of the line wins over its date
            first = date(named[0], named[1], 1)
            r["period"] = (first, month_end(first))
    if r["period"] and r["period"][1] < r["period"][0]:
        raise Bad("The period ends before it starts")
    return r
