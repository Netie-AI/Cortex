"""A plan as a file: Excel, CSV, and Microsoft Project's XML (MSPDI), read and written.

Reading never guesses in silence. Whatever a file holds that this plan cannot keep is left
out, counted and said. The rows come back as plain values; nothing here touches the record.
"""

from __future__ import annotations

import csv
import io
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from xml.etree import ElementTree as ET

from CortexOS.crew import gather_read
from CortexOS.crew.plan import LINK_TYPES, MAX_DAYS, MAX_LAG, Calendar, PlanError, some

MAX_ROWS = 2000
MAX_BYTES = 8 * 1024 * 1024
SHOWN = 20  # problems told one by one; the rest are counted


@dataclass
class Row:
    """One task of a file. ``no`` is its number there, and links point at those numbers."""

    no: str
    name: str
    days: int | None = None
    links: list[tuple[str, str, int]] = field(default_factory=list)
    start_on: str | None = None
    due_on: str | None = None
    milestone: bool = False
    progress: int | None = None
    owner: str | None = None
    task_id: str | None = None


@dataclass
class Read:
    rows: list[Row] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    left_out: int = 0
    #: what the file has a column for: only this may change a task that is already here
    has: set[str] = field(default_factory=set)
    start: str | None = None


# -- one cell ------------------------------------------------------------------------

_LINK = re.compile(r"(T-\d+|\d+)\s*(FS|SS|FF|SF)?\s*(?:([+-])\s*(\d+)\s*(?:d|days?)?)?", re.IGNORECASE)


def read_links(text: str) -> list[tuple[str, str, int]]:
    """``3FS+2, 5SS`` as (number, type, lag). Raises ``ValueError`` with the part it cannot read."""
    out = []
    for part in re.split(r"[,;\n]+", text):
        if not part.strip():
            continue
        found = _LINK.fullmatch(part.strip())
        if not found:
            raise ValueError(part.strip()[:40])
        lag = int(found[4] or 0) * (-1 if found[3] == "-" else 1)
        if abs(lag) > MAX_LAG:
            raise ValueError(part.strip()[:40])
        out.append((found[1].upper(), (found[2] or "FS").upper(), lag))
    return list({(no, kind): (no, kind, lag) for no, kind, lag in out}.values())


def say_link(no: str, kind: str, lag: int) -> str:
    """The shortest text that reads back the same: a plain finish to start is only the number."""
    if kind == "FS" and not lag:
        return no
    return f"{no}{kind}{lag:+d}" if lag else f"{no}{kind}"


def _date(value: Any) -> str | None:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value or "").strip()
    if not text:
        return None
    for form in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d %b %Y", "%d %B %Y", "%d-%b-%Y"):
        try:
            return datetime.strptime(text, form).date().isoformat()
        except ValueError:
            continue
    raise ValueError(text[:40])


def _days(value: Any) -> tuple[int, bool]:
    """Whole days, and whether a part of a day was rounded up. ``2w`` is ten days."""
    found = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*(d|days?|w|wks?|weeks?)?\??", str(value).strip(), re.IGNORECASE)
    if not found:
        raise ValueError(str(value)[:40])
    amount = float(found[1].replace(",", ".")) * (5 if (found[2] or "d").lower().startswith("w") else 1)
    days = math.ceil(amount - 1e-9)
    if days > MAX_DAYS:
        raise ValueError(str(value)[:40])
    return days, abs(days - amount) > 1e-9


# -- Excel and CSV ----------------------------------------------------------------------

_HEADINGS = {
    "no": ("no", "number", "nr", "#", "line", "row", "activity id", "wbs"),
    "task_id": ("id", "task id"),
    "name": ("task", "name", "task name", "activity", "activity name", "title", "what needs doing", "description"),
    "days": ("days", "duration", "duration days", "working days"),
    "links": ("predecessors", "predecessor", "waits for", "after", "depends on"),
    "start_on": ("not before", "start no earlier than", "start on"),
    "due_on": ("must finish by", "deadline", "due", "due on", "finish by"),
    "milestone": ("milestone",),
    "progress": ("progress", "complete", "percent complete", "done"),
    "owner": ("owner", "who", "who does it", "resource", "resource names", "assigned to"),
}
#: Written for people. Reading a file back ignores them: the dates are worked out again.
_WORKED_OUT = {"starts", "start", "finishes", "finish", "total float", "free float", "float", "late start", "late finish", "holds the finish"}


def _heads(row: Sequence[Any]) -> dict[str, int]:
    out: dict[str, int] = {}
    for at, cell in enumerate(row):
        text = " ".join(re.sub(r"[^a-z#]+", " ", str(cell or "").lower()).split())
        for name, known in _HEADINGS.items():
            if text in known and name not in out:
                out[name] = at
    return out


def read_table(filename: str, data: bytes) -> Read:
    try:
        got = gather_read.read(filename, data)
    except gather_read.ReadError as exc:
        raise PlanError(str(exc)) from exc
    out = Read(problems=list(got.problems))
    for sheet in got.sheets:
        for top, row in enumerate(sheet.rows[:30]):
            heads = _heads(row)
            if "name" in heads and ({"days", "links"} & set(heads)):
                _rows(sheet.rows[top + 1 :], heads, row, out)
                return _finish(out)
    raise PlanError("No plan was found in this file. It needs a heading row with 'Task' and 'Days', and 'Predecessors' for the links.")


def _rows(rows: Iterable[Sequence[Any]], heads: dict[str, int], top: Sequence[Any], out: Read) -> None:
    # A column called "ID" with plain numbers is the row number, not one of our task ids.
    rows = [r for r in rows if any(str(c or "").strip() for c in r)]

    def cell(row: Sequence[Any], name: str) -> Any:
        at = heads.get(name)
        value = row[at] if at is not None and at < len(row) else None
        return value.strip() if isinstance(value, str) else value

    ids = [str(cell(r, "task_id") or "") for r in rows]
    if "task_id" in heads and not any(re.fullmatch(r"T-\d+", i) for i in ids):
        heads.setdefault("no", heads.pop("task_id"))
    out.has = set(heads) - {"no", "task_id"}
    known = set(heads.values())
    unused = [str(c).strip()[:40] for at, c in enumerate(top) if str(c or "").strip() and at not in known and str(c).strip().lower() not in _WORKED_OUT]
    if unused:
        out.problems.append(f"Columns not used: {', '.join(unused[:8])}.")
    for n, raw in enumerate(rows, 1):
        no = cell(raw, "no")
        no = str(int(no)) if isinstance(no, float) and no.is_integer() else str(no or n).strip()
        where = f"Row {no}"
        name = " ".join(str(cell(raw, "name") or "").split())
        if name.startswith("'") and name[1:2] in {"=", "+", "-", "@"}:
            name = name[1:]
        if not name:
            out.left_out += 1
            out.problems.append(f"{where} has no name and was left out.")
            continue
        row = Row(no=no, name=name[:300], owner=(str(cell(raw, "owner") or "").strip()[:200] or None))
        got = str(cell(raw, "task_id") or "").strip().upper()
        row.task_id = got if re.fullmatch(r"T-[1-9]\d*", got) else None
        value = cell(raw, "days")
        if value not in (None, ""):
            try:
                row.days, rounded = _days(value)
                if rounded:
                    out.problems.append(f"{where}: {value} days was rounded up to {row.days}.")
            except ValueError as exc:
                out.problems.append(f"{where}: '{exc}' is not a number of days, so it was left empty.")
        row.milestone = str(cell(raw, "milestone") or "").strip().lower() in {"yes", "true", "1", "1.0", "x", "y"} or row.days == 0
        if row.milestone and row.days:
            out.problems.append(f"{where} is marked as a milestone but takes {some(row.days, 'day')}. It was read as a task.")
            row.milestone = False
        for name_, told in (("start_on", "Not before"), ("due_on", "Must finish by")):
            try:
                setattr(row, name_, _date(cell(raw, name_)))
            except ValueError as exc:
                out.problems.append(f"{where}: {told} '{exc}' was not read. Write dates as 2027-01-31.")
        done = str(cell(raw, "progress") if cell(raw, "progress") is not None else "").replace("%", "").strip()
        if done:
            try:
                amount = float(done)
                # Excel keeps 40% as 0.4. A plain 1 in a column of whole numbers stays 1.
                amount = amount * 100 if isinstance(cell(raw, "progress"), float) and 0 < amount <= 1 else amount
                row.progress = min(100, max(0, round(amount)))
            except ValueError:
                out.problems.append(f"{where}: progress '{done[:20]}' was not read.")
        links = cell(raw, "links")
        if links not in (None, ""):
            links = str(int(links)) if isinstance(links, float) and links.is_integer() else str(links)
            try:
                row.links = read_links(links)
            except ValueError as exc:
                out.problems.append(f"{where}: the link '{exc}' was not read. Write links like 3FS+2, 5SS.")
        out.rows.append(row)


def _finish(out: Read) -> Read:
    """Links to rows that are not there, numbers used twice, too much at once."""
    if len(out.rows) > MAX_ROWS:
        raise PlanError(f"This plan has {len(out.rows):,} tasks. The most that can be read at once is {MAX_ROWS:,}.")
    if not out.rows:
        raise PlanError("There are no tasks in this file.")
    seen: set[str] = set()
    for row in out.rows:
        if row.no in seen:
            raise PlanError(f"The number {row.no[:20]} is used by two rows, so its links are not clear. Give each row its own number.")
        seen.add(row.no)
    ids = {r.task_id: r.no for r in out.rows if r.task_id}
    for row in out.rows:
        kept = []
        for no, kind, lag in row.links:
            at = no if no in seen else ids.get(no, "")
            if at and at != row.no:
                kept.append((at, kind, lag))
            else:
                out.problems.append(f"{row.name[:60]} waits for {no}, which is not in the file. That link was left out.")
        row.links = kept
    if len(out.problems) > SHOWN:
        more = len(out.problems) - SHOWN
        out.problems = [*out.problems[:SHOWN], f"And {some(more, 'more note')} like these."]
    return out


COLUMNS = (
    "No", "Task", "Days", "Predecessors", "Starts", "Finishes", "Total float", "Free float", "Holds the finish",
    "Not before", "Must finish by", "Milestone", "Progress", "Owner", "Id",
)  # fmt: skip


def table(view: Mapping[str, Any]) -> list[list[Any]]:
    """The plan as rows for a file, in the order of the page. Links use the row numbers."""
    tasks = [t for t in view["tasks"] if not t["outside"]]
    number = {t["id"]: str(n) for n, t in enumerate(tasks, 1)}
    waits: dict[str, list[str]] = {}
    for k in view["links"]:
        if k["succ"] in number:
            waits.setdefault(k["succ"], []).append(say_link(number.get(k["pred"], k["pred"]), k["type"], k["lag"]))
    return [
        [
            n, t["name"], t["days"], ", ".join(waits.get(t["id"], [])), _day(t["start"]), _day(t["finish"]),
            t["total_float"], t["free_float"], "yes" if t["critical"] else "", _day(t["start_on"]), _day(t["due_on"]),
            "yes" if t["milestone"] else "", t["progress"], t["owner"] or "", t["id"],
        ]
        for n, t in enumerate(tasks, 1)
    ]  # fmt: skip


def _day(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


def write_csv(view: Mapping[str, Any]) -> bytes:
    out = io.StringIO(newline="")
    pen = csv.writer(out)
    pen.writerow(COLUMNS)
    for row in table(view):
        # A cell that starts like a formula would be run by the program that opens the file.
        pen.writerow([f"'{c}" if isinstance(c, str) and c[:1] in {"=", "+", "-", "@"} else c for c in row])
    return ("\ufeff" + out.getvalue()).encode("utf-8")


def write_xlsx(view: Mapping[str, Any]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    book = Workbook()
    sheet = book.active
    sheet.title = "Plan"
    sheet.append(list(COLUMNS))
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for r, row in enumerate(table(view), 2):
        for c, value in enumerate(row, 1):
            if value is None or value == "":
                continue
            cell = sheet.cell(row=r, column=c)
            if isinstance(value, str):
                cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)
                cell.data_type = "s"
                cell.quotePrefix = value[:1] in {"=", "+", "-", "@"}
            else:
                cell.value = value
                if isinstance(value, date):
                    cell.number_format = "yyyy-mm-dd"
    for c, wide in enumerate((6, 44, 7, 18, 12, 12, 11, 11, 16, 12, 14, 10, 10, 18, 8), 1):
        sheet.column_dimensions[get_column_letter(c)].width = wide
    sheet.freeze_panes = "C2"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


# -- Microsoft Project XML -----------------------------------------------------------------

_NS = "http://schemas.microsoft.com/project"
_XML_LINKS = {"0": "FF", "1": "FS", "2": "SF", "3": "SS"}
_XML_CODES = {v: k for k, v in _XML_LINKS.items()}
_PERCENT, _ELAPSED = {"19", "20", "51", "52"}, {"4", "6", "8", "10", "12", "36", "38", "40", "42", "44"}
_HELD = {"2": "Must start on", "3": "Must finish on", "5": "Start no later than", "6": "Finish no earlier than", "1": "As late as possible"}


def _minutes(text: str) -> float:
    found = re.fullmatch(r"P(?:(\d+)D)?T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", text.strip())
    if not found:
        raise ValueError(text[:40])
    d, h, m, s = (float(g or 0) for g in found.groups())
    return d * 1440 + h * 60 + m + s / 60


def read_mspdi(data: bytes) -> Read:
    try:
        gather_read._no_doctype(data)  # no entities, so nothing can blow up or reach out
        root = ET.fromstring(data)
    except (gather_read.ReadError, ET.ParseError) as exc:
        raise PlanError("This is not a Microsoft Project XML file we can read.") from exc
    if root.tag not in {f"{{{_NS}}}Project", "Project"}:
        raise PlanError("This XML file is not from Microsoft Project. In Project, use Save As and choose XML Format.")
    ns = root.tag[: -len("Project")]

    def text(node: ET.Element, name: str) -> str:
        return (node.findtext(ns + name) or "").strip()

    out = Read(has={"name", "days", "links", "start_on", "due_on", "milestone", "progress"})
    try:
        per_day = float(text(root, "MinutesPerDay") or 480)
        if not 1 <= per_day <= 1440:
            raise ValueError
    except ValueError:
        per_day = 480.0
        out.problems.append("The length of a day in the file is not clear, so 8 hours was used.")
    out.start = text(root, "StartDate")[:10] or None
    rough = headings = off = 0
    lags: list[tuple[Row, str, str, float, str]] = []
    for node in root.iterfind(f"{ns}Tasks/{ns}Task"):
        uid, name = text(node, "UID"), " ".join(text(node, "Name").split())
        if text(node, "IsNull") == "1" or (uid == "0" and text(node, "ID") in {"", "0"}):
            continue
        if text(node, "Summary") == "1":
            headings += 1
            continue
        if text(node, "Active") == "0":
            off += 1
            continue
        if not name or not uid:
            out.left_out += 1
            continue
        row = Row(no=uid, name=name[:300], milestone=text(node, "Milestone") == "1")
        try:
            days = _minutes(text(node, "Duration") or "PT0H0M0S") / per_day
            row.days = min(MAX_DAYS, math.ceil(days - 1e-6))
            rough += abs(row.days - days) > 1e-6
        except ValueError:
            out.problems.append(f"{name[:60]}: its length was not read.")
        row.milestone = row.milestone and not row.days or row.days == 0
        done = text(node, "PercentComplete")
        row.progress = min(100, int(done)) if done.isdigit() and done != "0" else None
        kind, held = text(node, "ConstraintType"), text(node, "ConstraintDate")[:10]
        try:
            if kind in {"4", "2"} and held:
                row.start_on = _date(held)
            if kind == "7" and held:
                row.due_on = _date(held)
            row.due_on = _date(text(node, "Deadline")[:10]) or row.due_on
        except ValueError:
            out.problems.append(f"{name[:60]}: a date was not read.")
        if kind in _HELD:
            kept = "It was kept as 'not before'." if kind == "2" else "It was left out."
            out.problems.append(f"{name[:60]}: '{_HELD[kind]}' has no match here. {kept}")
        for link in node.iterfind(f"{ns}PredecessorLink"):
            way = _XML_LINKS.get(text(link, "Type") or "1")
            if way is None or text(link, "CrossProject") == "1":
                out.problems.append(f"{name[:60]}: a link to another file was left out.")
                continue
            try:
                lag = float(text(link, "LinkLag") or 0)
            except ValueError:
                lag = 0.0
            lags.append((row, text(link, "PredecessorUID"), way, lag, text(link, "LagFormat")))
        out.rows.append(row)
    length = {r.no: r.days or 0 for r in out.rows}
    elapsed = 0
    for row, pred, way, lag, form in lags:
        if form in _PERCENT:
            days = length.get(pred, 0) * lag / 100
        elif form in _ELAPSED:
            days, elapsed = lag / 10 / 1440, elapsed + bool(lag)
        else:
            days = lag / 10 / per_day
        whole = math.ceil(abs(days) - 1e-6) * (-1 if days < 0 else 1)
        rough += abs(whole - days) > 1e-6
        row.links.append((pred, way, max(-MAX_LAG, min(MAX_LAG, whole))))
    for count, words in (
        (headings, "heading was left out; only the tasks under them are read|headings were left out; only the tasks under them are read"),
        (off, "task is switched off in the file and was left out|tasks are switched off in the file and were left out"),
        (rough, "length or lag was not whole days and was rounded up|lengths or lags were not whole days and were rounded up"),
        (elapsed, "lag counted every day of the week; here it counts working days|lags counted every day of the week; here they count working days"),
        (out.left_out, "task had no name and was left out|tasks had no name and were left out"),
    ):
        if count:
            out.problems.insert(0, f"{count} {words.split('|')[count != 1]}.")
    return _finish(out)


def write_mspdi(view: Mapping[str, Any], calendar: Calendar, name: str) -> bytes:
    """Opens in Microsoft Project as an automatic schedule; Project works the dates out again."""
    ET.register_namespace("", _NS)

    def add(node: ET.Element, tag: str, value: Any = None) -> ET.Element:
        made = ET.SubElement(node, f"{{{_NS}}}{tag}")
        if value is not None:
            made.text = str(value)
        return made

    def hours(node: ET.Element) -> None:
        times = add(node, "WorkingTimes")
        for start, end in (("08:00:00", "12:00:00"), ("13:00:00", "17:00:00")):
            one = add(times, "WorkingTime")
            add(one, "FromTime", start)
            add(one, "ToTime", end)

    root = ET.Element(f"{{{_NS}}}Project")
    for tag, value in (
        ("SaveVersion", 14), ("Name", name), ("Title", name), ("ScheduleFromStart", 1), ("StartDate", f"{view['start']}T08:00:00"),
        ("CalendarUID", 1), ("DefaultStartTime", "08:00:00"), ("DefaultFinishTime", "17:00:00"),
        ("MinutesPerDay", 480), ("MinutesPerWeek", 480 * len(calendar.workdays)), ("DaysPerMonth", 20), ("DurationFormat", 7),
    ):  # fmt: skip
        add(root, tag, value)
    book = add(add(root, "Calendars"), "Calendar")
    for tag, value in (("UID", 1), ("Name", "Working days"), ("IsBaseCalendar", 1), ("BaseCalendarUID", -1)):
        add(book, tag, value)
    week = add(book, "WeekDays")
    for day in range(1, 8):  # 1 is Sunday
        one = add(week, "WeekDay")
        works = (day - 2) % 7 in calendar.workdays
        add(one, "DayType", day)
        add(one, "DayWorking", int(works))
        if works:
            hours(one)
    apart = [*((d, False) for d in calendar.holidays), *((d, True) for d in calendar.worked)]
    if apart:
        exceptions = add(book, "Exceptions")
        for day_, works in sorted(apart):
            one = add(exceptions, "Exception")
            add(one, "EnteredByOccurrences", 0)
            span = add(one, "TimePeriod")
            add(span, "FromDate", f"{day_}T00:00:00")
            add(span, "ToDate", f"{day_}T23:59:00")
            for tag, value in (("Occurrences", 1), ("Name", "Worked" if works else "Day off"), ("Type", 1), ("DayWorking", int(works))):
                add(one, tag, value)
            if works:
                hours(one)
    tasks = add(root, "Tasks")
    mine = [t for t in view["tasks"] if not t["outside"]]
    uid = {t["id"]: int(t["id"].split("-")[1]) for t in mine}
    into: dict[str, list[Mapping[str, Any]]] = {}
    for link in view["links"]:
        if link["pred"] in uid and link["succ"] in uid:
            into.setdefault(link["succ"], []).append(link)
    for n, t in enumerate(mine, 1):
        node = add(tasks, "Task")
        end = t["finish"] if t["days"] or t["at_end"] else None
        for tag, value in (
            ("UID", uid[t["id"]]), ("ID", n), ("Name", _clean(t["name"])), ("Active", 1), ("Manual", 0), ("Type", 1), ("IsNull", 0),
            ("OutlineNumber", n), ("OutlineLevel", 1), ("Priority", 500),
            ("Start", f"{t['start']}T{'17' if end and not t['days'] else '08'}:00:00"), ("Finish", f"{end}T17:00:00" if end else f"{t['finish']}T08:00:00"),
            ("Duration", f"PT{t['days'] * 8}H0M0S"), ("DurationFormat", 7), ("Milestone", int(t["milestone"])), ("Summary", 0),
            ("Critical", int(t["critical"])), ("PercentComplete", t["progress"]), ("ConstraintType", 4 if t["start_on"] else 0), ("CalendarUID", -1),
        ):  # fmt: skip
            add(node, tag, value)
        if t["start_on"]:
            add(node, "ConstraintDate", f"{t['start_on']}T08:00:00")
        if t["due_on"]:
            add(node, "Deadline", f"{t['due_on']}T17:00:00")
        for link in into.get(t["id"], []):
            joint = add(node, "PredecessorLink")
            for tag, value in (
                ("PredecessorUID", uid[link["pred"]]), ("Type", _XML_CODES[link["type"]]), ("CrossProject", 0),
                ("LinkLag", link["lag"] * 4800), ("LagFormat", 7),
            ):  # fmt: skip
                add(joint, tag, value)
    ET.indent(root)
    return b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + ET.tostring(root, encoding="utf-8")


def _clean(text: str) -> str:
    return re.sub("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", text)


def read(filename: str, data: bytes) -> Read:
    """Any of the kinds above, told apart by name."""
    if len(data) > MAX_BYTES:
        raise PlanError(f"This file is too big. The limit is {MAX_BYTES // (1024 * 1024)} MB.")
    low = filename.lower()
    if low.endswith(".xml"):
        return read_mspdi(data)
    if low.endswith((".csv", ".tsv", ".xlsx", ".xlsm")):
        return read_table(filename, data)
    if low.endswith(".mpp"):
        raise PlanError("A .mpp file can only be opened by Microsoft Project. There, use Save As and choose XML Format, then bring in the .xml file.")
    raise PlanError("Please use an Excel, CSV or Microsoft Project XML file.")


__all__ = ["COLUMNS", "LINK_TYPES", "Read", "Row", "read", "read_links", "say_link", "table", "write_csv", "write_mspdi", "write_xlsx"]
