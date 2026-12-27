"""Company outputs: a deck, a video of it, a workbook, a forecast and an email draft from the company's figures.

Figures come from DMS (``CREW_DMS_URL``), the layout from deck-engine (``CREW_DECK_URL``). Both
must be on this computer. Files get a random id and stay under the Crew data folder; a caller
never gives a path. An email is only ever a file to open: nothing in here can send one.

Each step also writes the trail (``trail.py``) at the moment it happens, so a page can say who has
the work now, whether an engine has answered, and what came out.
"""

from __future__ import annotations

import base64
import binascii
import copy
import hashlib
import io
import json
import logging
import os
import re
import sqlite3
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from email import message_from_bytes
from email.message import EmailMessage
from email.policy import SMTP
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from CortexOS.crew import day as company_day
from CortexOS.crew import outputs_deck, outputs_forecast, secret_mask, sqlite_columns, trail
from CortexOS.crew.outputs_figures import (
    Figure,
    OutputError,
    Scale,
    clean,
    currency_code,
    day,
    day_name,
    month,
    number,
    read,
    why_missing,
)

log = logging.getLogger(__name__)

DMS_TIMEOUT_S = 60
DECK_TIMEOUT_S = 300
MAX_REPLY = 60 * 1024 * 1024
MAX_LOGO = 2 * 1024 * 1024
MAX_LOGO_SIDE = 4000
FILES = "/crew/outputs/files"
MEDIA = {
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "eml": "message/rfc822",
    "mp4": "video/mp4",
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "wav": "audio/wav",
}
SOUNDS = ("mp3", "m4a", "wav")
MAX_SOUND = 20 * 1024 * 1024
#: Which engine made a kind of file, for one that was made outside a job.
MADE_BY = {"pptx": ("deck", "deck-engine"), "xlsx": ("workbook", "workbook"), "eml": ("email", "mail draft"), "mp4": ("video", "video")}
_ID = re.compile(r"[0-9a-f]{32}")
_SPACE = re.compile(r"[A-Za-z0-9_-]{1,128}")
_THEME = re.compile(r"[a-z0-9-]{1,40}")
_COLOUR = re.compile(r"#[0-9A-Fa-f]{6}")
_ADDRESS = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")

#: ``audit(who, action, subject, result, detail)``: part C's ``activity.record``.
Audit = Callable[[str, str, str, str, dict[str, Any]], Any]
#: ``account(account_id)`` gives the facts ``draft_email`` reads: part B's record.
Account = Callable[[str], Mapping[str, Any] | None]


# -- services on this computer ---------------------------------------------


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_a: Any, **_k: Any) -> None:
        return None


def _call(variable: str, path: str, what: str, body: dict[str, Any] | None = None, timeout: int = 60) -> tuple[int, bytes, Any]:
    base = os.environ.get(variable, "").strip().rstrip("/")
    if not base:
        raise OutputError(f"{what} is not connected yet.", status=503)
    try:
        where = urlsplit(base)
        local = where.scheme == "http" and where.hostname in {"127.0.0.1", "localhost", "::1"}
    except ValueError:
        local = False
    if not local:
        raise OutputError(f"{variable} must be an address on this computer.", status=503)
    request = urllib.request.Request(  # noqa: S310 - checked above: http on this computer only
        base + path,
        data=json.dumps(body, allow_nan=False).encode("utf-8") if body is not None else None,
        headers={"content-type": "application/json"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as reply:
            data = reply.read(MAX_REPLY + 1)
            if len(data) > MAX_REPLY:
                raise OutputError(f"{what} sent too much data.", status=502)
            return reply.status, data, reply.headers
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(MAX_REPLY), exc.headers
    except OSError as exc:
        raise OutputError(f"{what} did not answer ({type(exc).__name__}).", status=502) from exc
    finally:
        if body is not None and variable == "CREW_DMS_URL":
            recent.forget()  # it may have changed what the figures say, also when no answer came back


def _json(data: bytes) -> Any:
    try:
        return json.loads(data.decode("utf-8", "replace"))
    except ValueError:
        return None


def with_quiet_weeks(tile: Any) -> Any:
    """A week with nothing finished is a zero. Left out, the line jumps over it and a forecast skips it.

    Not when rows were left out of the figure: a missing week may then be a week that was dropped.
    """
    if not isinstance(tile, dict) or tile.get("every") != "week" or tile.get("unit") != "count" or tile.get("left_out"):
        return tile
    rows, columns = tile.get("rows"), tile.get("columns")
    if not isinstance(rows, list) or not isinstance(columns, list) or len(columns) != 2 or len(rows) < 2:
        return tile
    try:
        seen = {date.fromisoformat(str(r[columns[0]])[:10]): r for r in rows}
    except (KeyError, TypeError, ValueError):
        return tile
    first, last = min(seen), max(seen)
    read_on = day(tile.get("as_of"))
    if read_on is not None:  # quiet weeks at the end too, up to the last one that is over
        over = read_on - timedelta(days=read_on.weekday() + 7)
        last = max(last, first + timedelta(days=(over - first).days // 7 * 7))
    if len(seen) != len(rows) or any((d - first).days % 7 for d in seen) or (last - first).days > 7 * 520:
        return tile
    weeks = [first + timedelta(days=7 * n) for n in range((last - first).days // 7 + 1)]
    return {**tile, "rows": [seen.get(w) or {columns[0]: w.isoformat(), columns[1]: 0} for w in weeks]}


#: A job reads the same figures for each of its steps, and DMS needs ten seconds and more for them. A copy this old will do.
RECENT_S = 60.0


class _Recent:
    """The last reading of each company's figures, and one reading at a time for each."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.kept: dict[str, tuple[float, dict[str, Any]]] = {}
        self.turn: dict[str, threading.Lock] = {}
        self.round = 0  # goes up when data came in: a reading that began before that is not kept

    def forget(self) -> None:
        with self.lock:
            self.round += 1
            self.kept.clear()

    def get(self, space: str, since: float, read: Callable[[str], dict[str, Any]]) -> dict[str, Any]:
        """A copy whose reading began at ``since`` or later. Who comes while one is being read waits for that one."""
        with self.lock:
            turn = self.turn.setdefault(space, threading.Lock())
        with turn:
            with self.lock:
                at, view = self.kept.get(space, (0.0, {}))
                round_ = self.round
            if not view or at < since:
                at = time.time()
                view = read(space)
                with self.lock:
                    if round_ == self.round:
                        self.kept[space] = (at, view)
                        while len(self.kept) > 4:
                            del self.kept[next(iter(self.kept))]
        return copy.deepcopy(view)


recent = _Recent()


def fetch_view(space_id: str, *, since: float | None = None) -> dict[str, Any]:
    """The company's figures. Read now, or a copy whose reading began at ``since`` or later, when the caller names a moment."""
    space = str(space_id or "").strip()
    if not _SPACE.fullmatch(space):
        raise OutputError("Choose which company data to use.")
    return recent.get(space, time.time() if since is None else since, _read_view)


def recent_view(space_id: str) -> dict[str, Any]:
    """The same for a step of a job: a copy of at most a minute old."""
    return fetch_view(space_id, since=time.time() - RECENT_S)


def read_ahead(space_id: str) -> None:
    """Begin a new reading behind the work that goes on, for the check that will ask for it. A failure shows there."""

    def go() -> None:
        try:
            fetch_view(space_id)
        except OutputError:
            log.info("the figures were not read ahead")

    threading.Thread(target=go, daemon=True, name="figures-ahead").start()


def _read_view(space: str) -> dict[str, Any]:
    code, data, _ = _call("CREW_DMS_URL", f"/v1/business/{space}", "The business data", timeout=DMS_TIMEOUT_S)
    trail.here().reached()
    got = _json(data)
    if code == 404:
        raise OutputError("There is no business data with that id, or its business page is off.", status=404)
    if code != 200 or not isinstance(got, dict) or not isinstance(got.get("tiles"), list):
        raise OutputError(f"The business data could not be read (code {code}).", status=502)
    return {**got, "tiles": [with_quiet_weeks(t) for t in got["tiles"]]}


def _refusals(got: Any) -> list[str]:
    """The deck engine's reasons, in its own words."""
    body = got.get("detail", got) if isinstance(got, Mapping) else {}
    if not isinstance(body, Mapping):
        return []
    report = body.get("report")
    if not isinstance(report, Mapping):
        return [clean(e, 300) for e in body.get("errors") or []][:20]
    out = []
    for issue in report.get("deck_issues") or []:
        if issue.get("severity") == "fail":
            out.append(clean(issue.get("msg"), 300))
    for slide in report.get("slides") or []:
        for issue in slide.get("issues") or []:
            if issue.get("severity") == "fail":
                out.append(clean(f"Slide {int(slide.get('i', 0)) + 1}: {issue.get('msg')}", 300))
    return out[:20]


def render_deck(spec: dict[str, Any]) -> tuple[bytes, dict[str, Any]]:
    """The finished file. The engine's strict mode is on, so a slide that fails a check stops it."""
    body = {"spec": spec, "format": "pptx", "strict": True}
    code, data, headers = _call("CREW_DECK_URL", "/render", "The deck maker", body, DECK_TIMEOUT_S)
    trail.here().reached()
    if code != 200:
        reasons = _refusals(_json(data))
        raise OutputError(
            "The deck did not pass its checks, so no file was made." if reasons else f"The deck maker refused (code {code}).",
            status=422 if 400 <= code < 500 else 502,
            reasons=reasons,
        )
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise OutputError("The deck maker did not send a PowerPoint file.", status=502)
    _remember(data, spec)
    return data, {"score": headers.get("X-Deck-Score"), "warnings": headers.get("X-Deck-Warns")}


#: What the newest decks were drawn from, by the hash of the file, until ``_keep`` puts it beside the file.
_drawn_from: dict[str, dict[str, Any]] = {}
_drawn_lock = threading.Lock()


def _remember(data: bytes, spec: dict[str, Any]) -> None:
    with _drawn_lock:
        _drawn_from[hashlib.sha256(data).hexdigest()] = spec
        while len(_drawn_from) > 6:
            del _drawn_from[next(iter(_drawn_from))]


def slide_pictures(spec: Mapping[str, Any], shots: list[int] | None = None, width: int = 960) -> list[bytes]:
    """JPEG pictures of the slides, in order, drawn by deck-engine."""
    for wide in (width, 1920) if width > 1920 else (width,):
        body = {"spec": spec, "width": wide, "shots": shots}
        code, data, _ = _call("CREW_DECK_URL", "/preview", "The deck maker", body, DECK_TIMEOUT_S)
        trail.here().reached()
        if code != 422 or wide == width == 1920:
            break  # an older deck maker refuses more than 1920 and draws the same page at 1920
    got = _json(data)
    if code != 200 or not isinstance(got, dict) or not isinstance(got.get("images"), dict):
        why = _refusals(got)
        if any("'canvas' not in" in w for w in why):
            log.warning("deck-engine has no canvas layout: %s", "; ".join(why)[:300])
            raise OutputError("The slide maker on this computer is too old to make videos. Update it, then press Try again.", status=502)
        raise OutputError(f"The deck maker could not draw the pictures (code {code}).", status=502, reasons=why)
    images = got["images"]
    try:
        out = [base64.b64decode(images[k].split(",", 1)[1]) for k in sorted(images, key=int)]
    except (KeyError, ValueError, IndexError, AttributeError) as exc:
        raise OutputError("The deck maker sent pictures that cannot be read.", status=502) from exc
    if not out or not all(p[:2] == b"\xff\xd8" for p in out):
        raise OutputError("The deck maker sent no pictures.", status=502)
    return out


# -- workbook --------------------------------------------------------------


def _cell(sheet: Any, row: int, column: int, value: Any, kind: str) -> None:
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    cell = sheet.cell(row=row, column=column)
    if value is None or value == "":
        return
    if kind == "number" and (amount := number(value)) is not None:
        whole = amount == amount.to_integral_value()
        cell.value = int(amount) if whole else float(amount)
        cell.number_format = "General" if isinstance(value, int) else "#,##0.00"
    elif kind == "month" and (at := month(value)):
        cell.value = date(int(at[:4]), int(at[5:]), 1)
        cell.number_format = "yyyy-mm"
    elif kind == "date" and (when := day(value)):
        cell.value = when
        cell.number_format = "yyyy-mm-dd"
    else:
        # Set as a string by hand: openpyxl reads a leading "=" as a formula.
        cell.value = ILLEGAL_CHARACTERS_RE.sub("", str(value))[:32767]
        cell.data_type = "s"
        cell.quotePrefix = cell.value.startswith(("=", "+", "-", "@", "\t", "\r"))


def _kinds(figure: Figure) -> dict[str, str]:
    """Each column is one type all the way down, as Power BI needs, or it stays text."""
    out = {}
    figures = set(figure.figures())
    for name in figure.columns:
        seen = [str(r[name]).strip() for r in figure.rows if r.get(name) not in (None, "")]
        if name in figures:
            out[name] = "number"
        elif seen and all(re.fullmatch(r"\d{4}-\d{1,2}", v) and month(v) for v in seen):
            out[name] = "month"
        elif seen and all(re.fullmatch(r"\d{4}-\d\d-\d\d(?:[T ]00:00(?::00(?:\.0+)?)?)?", v) and day(v) for v in seen):
            out[name] = "date"
        else:
            out[name] = "text"
    return out


def _heads(names: Iterable[str]) -> list[str]:
    """Column headings: one line, never blank, never twice (Excel compares without case)."""
    out: list[str] = []
    taken: set[str] = set()
    for i, name in enumerate(names, 1):
        base = head = clean(name, 200) or f"column {i}"
        k = 2
        while head.lower() in taken:
            head, k = f"{base} {k}", k + 1
        taken.add(head.lower())
        out.append(head)
    return out


def _sheet_name(title: str, taken: set[str]) -> str:
    base = clean(re.sub(r"[\[\]:*?/\\']+", " ", clean(title, 80)), 80)[:31].strip() or "Figure"
    name, k = base, 2
    while name.lower() in taken:
        name, k = f"{base[:27].strip()} {k}", k + 1
    taken.add(name.lower())
    return name


def build_workbook(view: Mapping[str, Any], *, today: date | None = None) -> tuple[bytes, dict[str, Any]]:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.table import Table, TableStyleInfo

    today = today or company_day.today()
    book = Workbook()
    source = book.active
    source.title = "Sources"
    taken = {"sources"}
    lines: list[list[Any]] = []
    left, notes, sheets = [], [], []
    dropped = {t.get("id"): t.get("left_out") or [] for t in view.get("tiles") or [] if isinstance(t, Mapping)}

    def table(sheet: Any, name: str, heads: list[str], rows: int) -> None:
        made = Table(displayName=name, ref=f"A1:{get_column_letter(len(heads))}{rows + 1}")
        made.tableStyleInfo = TableStyleInfo(name="TableStyleLight1", showRowStripes=True)
        sheet.add_table(made)
        sheet.freeze_panes = "A2"
        for i, _ in enumerate(heads, 1):
            sheet.cell(row=1, column=i).font = Font(bold=True)
            longest = max(len(str(sheet.cell(row=r, column=i).value or "")) for r in range(1, min(rows, 200) + 2))
            sheet.column_dimensions[get_column_letter(i)].width = min(60, max(12, longest + 2))

    for n, figure in enumerate(read(view).values(), 1):
        dated = figure.as_of or today
        about = "date of the data" if figure.as_of else "day the data was read"
        if not figure.ok:
            why = why_missing(figure)
            left.append({"figure": figure.title, "why": why})
            lines.append([figure.title, "", figure.question, "", dated.isoformat(), about, 0, f"Not in this file. {why}"])
            continue
        name = _sheet_name(figure.title, taken)
        sheet = book.create_sheet(name)
        sheets.append(name)
        heads, kinds = _heads(figure.columns), _kinds(figure)
        for c, head in enumerate(heads, 1):
            _cell(sheet, 1, c, head, "text")
        for r, row in enumerate(figure.rows, 2):
            for c, column in enumerate(figure.columns, 1):
                _cell(sheet, r, c, row.get(column), kinds[column])
        table(sheet, f"Figure{n}", heads, len(figure.rows))
        note = ""
        if figure.row_count > len(figure.rows):
            note = f"Holds {len(figure.rows)} of {figure.row_count} rows."
            notes.append(f"{figure.title}: {note}")
        for said in dropped.get(figure.id, []):
            note = f"{note} {said}".strip()
        if figure.mixed:
            note = f"{note} Holds more than one currency: do not add its amounts up.".strip()
        lines.append([figure.title, name, figure.question, figure.currency, dated.isoformat(), about, len(figure.rows), note])
    if not sheets:
        raise OutputError("There are no figures to put in a workbook yet.", reasons=[f"{m['figure']}: {m['why']}" for m in left])
    heads = ["Figure", "Sheet", "Question asked of the data", "Currency", "Date", "What the date is", "Rows", "Note"]
    for c, head in enumerate(heads, 1):
        _cell(source, 1, c, head, "text")
    for r, line in enumerate(lines, 2):
        for c, value in enumerate(line, 1):
            _cell(source, r, c, value, "date" if c == 5 else "number" if c == 7 else "text")
    table(source, "Sources", heads, len(lines))
    out = io.BytesIO()
    book.save(out)
    return out.getvalue(), {"sheets": ["Sources", *sheets], "left_out": left, "notes": notes}


# -- email draft -----------------------------------------------------------

PURPOSES = {
    "payment_reminder": "payment reminder",
    "follow_up": "follow-up",
    "quote_chaser": "quote chaser",
}


def _money(value: Any, currency: str) -> str:
    amount = number(value)
    if amount is None or amount <= 0:
        return ""
    # A customer checks a demand to the cent, so nothing is rounded to whole money here.
    return Scale(currency, 1, 2).text(amount)


def _reminder(facts: Mapping[str, Any], currency: str, dated: str) -> tuple[str, list[str]]:
    lines, total, known = [], Decimal(0), True
    codes = set()
    for item in (facts.get("invoices") or [])[:30]:
        if not isinstance(item, Mapping) or not clean(item.get("number"), 40):
            continue
        code = currency_code(item.get("currency")) or currency
        size = _money(item.get("amount"), code)
        due = day(item.get("due_on"))
        lines.append(f"- Invoice {clean(item['number'], 40)}" + (f", {size}" if size else "") + (f", due {day_name(due)}" if due else ""))
        codes.add(code)
        amount = number(item.get("amount"))
        known = known and bool(size)
        total += amount if size and amount is not None else 0
    owed = _money(facts.get("amount"), currency)
    if not owed and lines and known and len(codes) == 1:
        owed = _money(total, codes.pop())
    if not owed and not lines:
        raise OutputError("There is no unpaid amount or invoice on record for this customer, so no reminder was written.")
    said = f"Our records show {owed} still unpaid" if owed else "Our records show these invoices still unpaid"
    since = day(facts.get("oldest_due_on"))
    if since and not lines:
        said += f", the oldest part due on {day_name(since)}"
    body = ["I hope you are well.", said + dated + ("." if not lines else ":")]
    if lines:
        body.append("\n".join(lines))
    body += [
        "Could you let me know when we can expect the payment? If you have already paid, please ignore this note and accept our thanks.",
        "If something about the invoices is not right, tell me and we will sort it out.",
    ]
    return "Payment reminder", body


def _chaser(facts: Mapping[str, Any], currency: str, dated: str) -> tuple[str, list[str]]:
    ref, about = clean(facts.get("quote_ref"), 60), clean(facts.get("topic"), 120)
    if not ref and not about:
        raise OutputError("Say which quote this is about: its number, or what it is for.")
    size, sent, until = _money(facts.get("amount"), currency), day(facts.get("quoted_on")), day(facts.get("valid_until"))
    said = "I am following up on our quote" + (f" {ref}" if ref else "") + (f" for {about}" if about else "")
    said += (f", sent on {day_name(sent)}" if sent else "") + (f", for a total of {size}" if size else "")
    body = ["I hope you are well.", said + "."]
    if until:
        body.append(f"The quote is valid until {day_name(until)}.")
    body.append("Do you have any questions, or is there anything you would like us to change? If you are ready to go ahead, a short reply is enough.")
    return f"Our quote {ref}" if ref else f"Our quote for {about}", body


def _follow_up(facts: Mapping[str, Any], currency: str, dated: str) -> tuple[str, list[str]]:
    about, step, last = clean(facts.get("topic"), 120), clean(facts.get("next_step"), 200), day(facts.get("last_contact_on"))
    said = "Thank you for your time" + (f" on {day_name(last)}" if last else "") + "."
    body = [said, f"I am writing to follow up on {about}." if about else "I am writing to see how things are going and whether we can help with anything."]
    if step:
        body.append(f"The next step we have noted is: {step.rstrip('.')}.")
    body.append("When would be a good time for a short call?")
    return f"Following up: {about}" if about else "Following up", body


def write_email(purpose: str, facts: Mapping[str, Any], *, company: str = "") -> dict[str, Any]:
    """``{subject, body, to, eml, notes}`` from the facts given. A fact that is missing is not mentioned."""
    writers = {"payment_reminder": _reminder, "follow_up": _follow_up, "quote_chaser": _chaser}
    if purpose not in writers:
        raise OutputError(f"Choose one purpose: {', '.join(PURPOSES)}.")
    if not isinstance(facts, Mapping):
        raise OutputError("Give the facts about this customer.")
    name = clean(facts.get("name"), 120)
    contact = clean(facts.get("contact"), 80)
    if not name and not contact:
        raise OutputError("Say who the email is for.")
    raw = facts.get("email")
    to = "" if raw is None else str(raw).strip(" ")
    if to and (len(to) > 254 or not _ADDRESS.fullmatch(to)):
        raise OutputError("That email address is not a single plain address.")
    as_of = day(facts.get("as_of"))
    dated = f" as of {day_name(as_of)}" if as_of else ""
    subject, parts = writers[purpose](facts, currency_code(facts.get("currency")), dated)
    company = clean(company, 80)
    subject = clean(f"{subject}, {company}" if company and purpose == "payment_reminder" else subject, 150)
    signed = "\n".join(p for p in (clean(facts.get("sender"), 80), company) if p)
    body = "\n\n".join([f"Dear {contact or name},", *parts, "Kind regards," + (f"\n{signed}" if signed else "")]) + "\n"
    notes = [] if to else ["There is no email address on record: add it before you send."]
    if not signed:
        notes.append("Add your name at the end.")
    return {"subject": subject, "body": body, "to": to, "eml": build_mail(subject, body, to), "notes": notes}


def build_mail(subject: str, body: str, to: str = "", files: Iterable[tuple[str, str, bytes]] = ()) -> bytes:
    """A mail file that opens as a draft. ``files`` are (name, kind, bytes)."""
    message = EmailMessage(policy=SMTP)
    message["Subject"] = clean(subject, 200)
    if to:
        if not _ADDRESS.fullmatch(to):
            raise OutputError("That email address is not a single plain address.")
        message["To"] = to
    message["X-Unsent"] = "1"
    message.set_content(body)
    for name, kind, data in files:
        main, _, sub = MEDIA[kind].partition("/")
        message.add_attachment(data, maintype=main, subtype=sub, filename=name)
    return message.as_bytes()


def attached(raw: bytes) -> list[tuple[str, str]]:
    """What a mail file really carries: each name with the hash of its bytes."""
    message = message_from_bytes(raw, policy=SMTP)
    out = []
    for part in message.iter_attachments():  # type: ignore[attr-defined]
        data = part.get_payload(decode=True) or b""
        out.append((str(part.get_filename() or ""), hashlib.sha256(data).hexdigest()))
    return out


# -- brand -----------------------------------------------------------------


def check_brand(name: Any, colors: Any, logo: Any) -> dict[str, Any]:
    wanted = clean(name, 81)
    if len(wanted) > 80:
        raise OutputError("The company name is too long. Use at most 80 characters.")
    if colors is not None and not isinstance(colors, list):
        raise OutputError("Give the colours as a list.")
    kept = [str(c).strip().upper() for c in colors or []]
    if len(kept) > 2 or not all(_COLOUR.fullmatch(c) for c in kept):
        raise OutputError("Give one or two colours, each like #0F766E.")
    return {"name": secret_mask.kept(wanted), "colors": kept, "logo": _logo(logo) if logo else ""}


def _logo(value: Any) -> str:
    from PIL import Image

    found = re.fullmatch(r"data:image/(?:png|jpeg);base64,([A-Za-z0-9+/=\s]+)", str(value)[: MAX_LOGO * 2])
    if not found or len(str(value)) > MAX_LOGO * 2:
        raise OutputError("Send the logo as a PNG or JPEG picture of at most 2 MB.")
    try:
        raw = base64.b64decode("".join(found[1].split()), validate=True)
        with Image.open(io.BytesIO(raw), formats=("PNG", "JPEG")) as picture:
            kind, size = str(picture.format).lower(), picture.size
            if len(raw) > MAX_LOGO or max(size) > MAX_LOGO_SIDE:
                raise OutputError("The logo is too large. Use at most 2 MB and 4000 pixels a side.")
            picture.verify()
    except OutputError:
        raise
    except (binascii.Error, OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise OutputError("The logo could not be read as a picture.") from exc
    return f"data:image/{kind};base64,{base64.b64encode(raw).decode()}"


# -- the service -----------------------------------------------------------


#: Whose private work is being done now: the id of a person, or empty for the company. A file made meanwhile is theirs alone.
PRIVATE_TO: ContextVar[str] = ContextVar("outputs_private_to", default="")


@contextmanager
def private(person_id: str) -> Iterator[None]:
    kept = PRIVATE_TO.set(person_id or "")
    try:
        yield
    finally:
        PRIVATE_TO.reset(kept)


#: Who said yes to putting this very thing of theirs before the company. Their own private files may go with it.
_GIVEN: ContextVar[str] = ContextVar("outputs_given_by", default="")


@contextmanager
def given_by(person_id: str) -> Iterator[None]:
    kept = _GIVEN.set(person_id or "")
    try:
        yield
    finally:
        _GIVEN.reset(kept)


def giver() -> str:
    return _GIVEN.get()


_pictures = threading.Lock()


class Outputs:
    """Makes the files, and keeps them with the brand in ``outputs/`` under the data folder."""

    def __init__(self, data_dir: Path, *, audit: Audit | None = None, account: Account | None = None) -> None:
        self.root = Path(data_dir) / "outputs"
        self.root.mkdir(parents=True, exist_ok=True)
        self.audit = audit
        self.account = account
        with self._db() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS files (id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, "
                "size INTEGER NOT NULL, who TEXT NOT NULL, space_id TEXT NOT NULL, created_at TEXT NOT NULL)"
            )
            sqlite_columns.add(db, "files", "private_to", "TEXT NOT NULL DEFAULT ''")
            db.execute("CREATE TABLE IF NOT EXISTS brand (one INTEGER PRIMARY KEY CHECK (one = 1), body TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS shares (file_id TEXT NOT NULL, person_id TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (file_id, person_id))")

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.root / "outputs.db", timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def _log(self, who: str, action: str, subject: str, result: str = "ok", **detail: Any) -> None:
        if self.audit is None:
            return
        if PRIVATE_TO.get():  # everybody reads the activity list: that something was made, never what
            # Nor by whom: a person names a helper after the thing it is about.
            who, subject, detail = "A helper in a private thread", "a private draft", {}
        try:
            self.audit(who, action, subject, result, detail)
        except Exception:  # noqa: BLE001 - the file exists either way; the gap is in the server log
            log.exception("outputs: the activity line could not be written")

    @contextmanager
    def _watched(self, who: str, action: str, subject: str) -> Iterator[None]:
        """A refusal is part of the history too. Its reason is not: it may quote the data."""
        try:
            yield
        except OutputError as exc:
            self._log(who, action, subject, "refused", code=exc.status)
            raise

    # files
    def _keep(self, kind: str, title: str, data: bytes, who: str, space_id: str = "") -> dict[str, Any]:
        file_id = uuid.uuid4().hex
        plain = re.sub(r"[^\w .()-]+", " ", clean(title.replace("%", " percent"), 90))
        name = (" ".join(plain.split()).strip(" .") or "file") + f".{kind}"
        made = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._put(self.root / f"{file_id}.{kind}", data)
        try:
            with self._db() as db:
                db.execute(
                    "INSERT INTO files (id, name, kind, size, who, space_id, created_at, private_to) VALUES (?,?,?,?,?,?,?,?)",
                    (file_id, name, kind, len(data), who, space_id, made, PRIVATE_TO.get()),
                )
        except BaseException:  # a file that is in no list would only take room
            (self.root / f"{file_id}.{kind}").unlink(missing_ok=True)
            raise
        if kind == "pptx":
            with _drawn_lock:
                spec = _drawn_from.pop(hashlib.sha256(data).hexdigest(), None)
            if spec is not None:
                self._put(self.root / f"{file_id}.spec.json", json.dumps(spec).encode())
        file = self.file(file_id)
        if trail.in_job():
            trail.here().file(file)
        elif kind in MADE_BY:
            try:
                trail.finished(MADE_BY[kind][0], name, who, MADE_BY[kind][1], file)
            except sqlite3.Error:
                log.exception("outputs: the trail could not be written")
        return file

    def _public(self, row: sqlite3.Row) -> dict[str, Any]:
        out = {**dict(row), "url": f"{FILES}/{row['id']}", "picture": ""}
        if (self.root / f"{row['id']}.jpg").exists() or (row["kind"] == "pptx" and (self.root / f"{row['id']}.spec.json").exists()):
            out["picture"] = f"{FILES}/{row['id']}/picture"
        return {**out, "private": bool(out.pop("private_to"))}

    def spec(self, file_id: str) -> dict[str, Any]:
        """What a deck was drawn from, kept beside it."""
        found = self.file(file_id)
        path = self.root / f"{found['id']}.spec.json"
        if found["kind"] != "pptx" or not path.is_file():
            raise OutputError("Only slides that were made here can be shown or made into a video. Make them again, then try this.", status=409)
        return dict(json.loads(path.read_text(encoding="utf-8")))

    def slide_count(self, file_id: str) -> int:
        return len(self.spec(file_id)["slides"])

    def picture(self, file_id: str, n: int = 0) -> Path:
        """The picture of a slide, or a still from a video. Drawn when it is first asked for."""
        found = self.file(file_id)
        path = self.root / (f"{found['id']}.jpg" if n == 0 else f"{found['id']}-{int(n)}.jpg")
        if path.is_file():
            return path
        if found["kind"] != "pptx":
            raise OutputError("There is no picture of this file.", status=404)
        spec = self.spec(file_id)
        if not 0 <= n < len(spec["slides"]):
            raise OutputError("There is no slide with that number.", status=404)
        with _pictures:  # several pages asking at once wait for one drawing
            if not path.is_file():
                shots = [0] if n == 0 else None  # one card needs one picture; looking through needs them all
                for i, data in enumerate(slide_pictures(spec, shots)):
                    self._put(self.root / (f"{found['id']}.jpg" if i == 0 else f"{found['id']}-{i}.jpg"), data)
        return path

    @staticmethod
    def _put(path: Path, data: bytes) -> None:
        """All of it or nothing."""
        part = path.with_name(f"{uuid.uuid4().hex}.part")
        try:
            part.write_bytes(data)
            os.replace(part, path)
        except BaseException:
            part.unlink(missing_ok=True)
            raise

    def files(self, limit: int = 200, viewer: str = "") -> list[dict[str, Any]]:
        """The company's files, and those of ``viewer``'s own private threads."""
        with self._db() as db:
            rows = db.execute("SELECT * FROM files WHERE private_to IN ('', ?) ORDER BY created_at DESC, rowid DESC LIMIT ?", (viewer, max(1, min(limit, 1000))))
            return [self._public(r) for r in rows]

    def seen_by(self, file_id: str, viewer: str) -> bool:
        with self._db() as db:
            row = db.execute("SELECT private_to FROM files WHERE id = ?", (str(file_id),)).fetchone()
        return row is not None and row["private_to"] in {"", viewer}

    # -- one file, to one person. Reading is all it gives: ``seen_by``, which decides what may be passed on, stays.

    def owned_by(self, file_id: str, person_id: str) -> bool:
        with self._db() as db:
            row = db.execute("SELECT private_to FROM files WHERE id = ?", (str(file_id),)).fetchone()
        return bool(person_id) and row is not None and row["private_to"] == person_id

    def may_read(self, file_id: str, viewer: str) -> bool:
        return self.seen_by(file_id, viewer) or viewer in self.shared_of(file_id)

    def shared_of(self, file_id: str) -> set[str]:
        with self._db() as db:
            return {r[0] for r in db.execute("SELECT person_id FROM shares WHERE file_id = ?", (str(file_id),))}

    def share(self, file_id: str, person_id: str, on: bool) -> None:
        with self._db() as db:
            if on:
                db.execute("INSERT OR IGNORE INTO shares (file_id, person_id, at) VALUES (?, ?, ?)", (file_id, person_id, datetime.now(timezone.utc).isoformat()))
            else:
                db.execute("DELETE FROM shares WHERE file_id = ? AND person_id = ?", (file_id, person_id))

    def shared_to(self, person_id: str) -> list[dict[str, Any]]:
        """What others gave this person, each with whose it is."""
        with self._db() as db:
            rows = db.execute("SELECT f.* FROM shares s JOIN files f ON f.id = s.file_id WHERE s.person_id = ? ORDER BY s.at DESC LIMIT 200", (person_id,)).fetchall()
        return [{**self._public(r), "owner": r["private_to"]} for r in rows]

    def file(self, file_id: str) -> dict[str, Any]:
        row = None
        if _ID.fullmatch(str(file_id)):
            with self._db() as db:
                row = db.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
        if row is None:
            raise OutputError("There is no file with that id.", status=404)
        return self._public(row)

    def path(self, file_id: str) -> Path:
        found = self.file(file_id)
        path = self.root / f"{found['id']}.{found['kind']}"
        if not path.is_file():
            raise OutputError("That file is no longer on this computer.", status=404)
        return path

    # brand
    def brand(self) -> dict[str, Any]:
        with self._db() as db:
            row = db.execute("SELECT body FROM brand WHERE one = 1").fetchone()
        return json.loads(row["body"]) if row else {"name": "", "colors": [], "logo": ""}

    def set_brand(self, name: Any, colors: Any, logo: Any = None, who: str = "person") -> dict[str, Any]:
        """``logo`` None keeps the one held; an empty text takes it away."""
        with self._watched(who, "outputs.brand", "brand"):
            made = check_brand(name, colors, logo)
        if logo is None:
            made["logo"] = self.brand()["logo"]
        with self._db() as db:
            db.execute("INSERT INTO brand VALUES (1, ?) ON CONFLICT (one) DO UPDATE SET body = excluded.body", (json.dumps(made),))
        self._log(who, "outputs.brand", "brand", logo=bool(made["logo"]))
        return {**made, "changed": outputs_deck.brand_style(made)[1]}

    # outputs
    def deck(self, space_id: str, title: str = "", theme: str | None = None, who: str = "person") -> dict[str, Any]:
        steps = [("figures", "Read the figures", "DMS"), ("slides", "Make the slides", "deck-engine")]
        with self._watched(who, "outputs.deck", space_id), trail.job("deck", clean(title, 90) or "How the business is doing", who, steps):
            if theme and not _THEME.fullmatch(theme):
                raise OutputError("That is not the name of a theme.")
            with trail.step("figures"):
                view = recent_view(space_id)
            with trail.step("slides") as step:
                spec, about = outputs_deck.build(view, title=title or "", theme=theme, brand=self.brand())
                file, checks = self.keep_deck(spec, who, space_id, step)
        self._log(who, "outputs.deck", file["id"], space_id=space_id, slides=len(about["slides"]))
        return {"file": file, **about, "checks": checks}

    def keep_deck(self, spec: dict[str, Any], who: str, space_id: str, step: trail.Step) -> tuple[dict[str, Any], dict[str, Any]]:
        """Draw it, look into the finished file, and only then keep it."""
        data, checks = render_deck(spec)
        step.checking("Reading the finished slides back")
        with zipfile.ZipFile(io.BytesIO(data)) as pack:
            held = sum(1 for n in pack.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))
        if held and held != len(spec["slides"]):
            raise OutputError(f"The file holds {held} slides and should hold {len(spec['slides'])}, so it was not kept.", status=502)
        file = self._keep("pptx", spec["meta"]["title"], data, who, space_id)
        step.fact(f"{len(spec['slides'])} slides, each checked by the slide maker")
        return file, checks

    def workbook(self, space_id: str, who: str = "person") -> dict[str, Any]:
        steps = [("figures", "Read the figures", "DMS"), ("workbook", "Make the workbook", "workbook")]
        name = " ".join(p for p in (self.brand()["name"], "figures", company_day.today().isoformat()) if p)
        with self._watched(who, "outputs.workbook", space_id), trail.job("workbook", _capital(name), who, steps):
            with trail.step("figures"):
                view = recent_view(space_id)
            with trail.step("workbook"):
                data, about = build_workbook(view)
                file = self._keep("xlsx", name, data, who, space_id)
        self._log(who, "outputs.workbook", file["id"], space_id=space_id, sheets=len(about["sheets"]))
        return {"file": file, **about}

    def forecast(self, space_id: str, tile_id: str, periods: int = 3, as_of: str | None = None, who: str = "person") -> dict[str, Any]:
        steps = [("figures", "Read the figures", "DMS"), ("forecast", "Work out the forecast", "forecast")]
        with self._watched(who, "outputs.forecast", space_id), trail.job("forecast", f"Forecast of {clean(tile_id, 60).replace('_', ' ')}", who, steps):
            seen = day(as_of) if as_of else None
            if as_of and seen is None:
                raise OutputError("Write the date like 2026-12-31.")
            with trail.step("figures"):
                view = recent_view(space_id)
                figure = read(view).get(str(tile_id))
                if figure is None:
                    raise OutputError("There is no figure with that id.", status=404)
            with trail.step("forecast") as step:
                left_out = next((t.get("left_out") or [] for t in view["tiles"] if t.get("id") == str(tile_id)), [])
                made = outputs_forecast.forecast(figure, periods, as_of=seen)
                made["notes"] = [*made["notes"], *left_out]
                step.fact(made["message"])
        self._log(who, "outputs.forecast", figure.id, "ok" if made["ok"] else made["reason"], space_id=space_id)
        return made

    def email_draft(self, purpose: str, *, account_id: str = "", facts: Mapping[str, Any] | None = None, who: str = "person") -> dict[str, Any]:
        subject = clean(account_id, 80) or "email"
        named = _capital(PURPOSES.get(purpose, "email"))
        with self._watched(who, "outputs.email_draft", subject), trail.job("email", f"{named}, a draft", who, [("email", "Write the email draft", "mail draft")]), trail.step("email") as step:
            known: dict[str, Any] = {}
            if account_id:
                if self.account is None:
                    raise OutputError("The company record is not connected yet.", status=503)
                found = self.account(account_id)
                if found is None:
                    raise OutputError("There is no customer with that id.", status=404)
                known = dict(found)
            # What the company record says about the customer wins over what the caller typed.
            merged = {**dict(facts or {}), **{k: v for k, v in known.items() if v not in (None, "", [])}}
            made = write_email(purpose, merged, company=self.brand()["name"])
            title = f"{PURPOSES[purpose]} {clean(merged.get('name') or merged.get('contact'), 60)}"
            file = self._keep("eml", title, made.pop("eml"), who)
            step.fact("A draft. It is not sent.")
        self._log(who, "outputs.email_draft", file["id"], purpose=purpose)
        return {**made, "draft": True, "file": file}

    def video(self, deck_id: str, shape: str = "16:9", *, sound_id: str = "", most: float = 90, who: str = "person", stop: Callable[[], bool] | None = None) -> dict[str, Any]:
        """An MP4 of a deck made here. One at a time: it takes the whole computer for a while."""
        from CortexOS.crew import video

        deck = self.file(deck_id)
        name = deck["name"].rsplit(".", 1)[0]
        with (
            self._watched(who, "outputs.video", deck_id),
            trail.job("video", f"Video of {name}", who, [("video", "Make the video", "video")]) as job,
            trail.step("video") as step,
        ):
            ended = stop or (lambda: job.trails.is_stopped(job.id))
            made = video.script(self.spec(deck_id), shape, company=self.brand()["name"], most=most)
            sound = None
            if sound_id:
                if self.file(sound_id)["kind"] not in SOUNDS:
                    raise OutputError("That file is not a sound file.")
                sound = self.path(sound_id)
            video.ffmpeg()  # said now, not after the pictures are drawn
            with _One(ended), tempfile.TemporaryDirectory(dir=self.root, prefix="video-") as temp:
                pictures = slide_pictures(made["pages"], None, 3840)
                out = video.render(made, pictures, Path(temp), sound=sound, said=step.progress, stop=ended)
                step.checking("Reading the finished video back")
                facts = video.check(out, made)
                still = io.BytesIO()
                video.picture_at(out, min(made["scenes"][0]["seconds"] - 0.6, 3)).resize(_card(facts)).save(still, "JPEG", quality=86)
                file = self._keep("mp4", f"{name} {shape.replace(':', 'x')}", out.read_bytes(), who, deck["space_id"])
            self._put(self.root / f"{file['id']}.jpg", still.getvalue())
            step.fact(f"{facts['seconds']:.0f} seconds, {facts['width']} by {facts['height']}, {size_words(facts['bytes'])}")
            for note in made["notes"]:
                step.fact(note)
        self._log(who, "outputs.video", file["id"], seconds=round(facts["seconds"]), shape=shape)
        return {"file": self.file(file["id"]), "seconds": facts["seconds"], "size": [facts["width"], facts["height"]], "sound": facts["sound"], "notes": made["notes"], "made_from": deck_id}

    def keep_sound(self, name: str, data: bytes, who: str = "person") -> dict[str, Any]:
        """The person's own music or voice for a video."""
        from CortexOS.crew import video

        kind = str(name or "").lower().rsplit(".", 1)[-1]
        if kind not in SOUNDS or not data or len(data) > MAX_SOUND:
            raise OutputError("Give one MP3, M4A or WAV file of at most 20 MB.")
        with tempfile.TemporaryDirectory(dir=self.root, prefix="sound-") as temp:
            path = Path(temp) / f"sound.{kind}"
            path.write_bytes(data)
            facts = video.about(path)
        if not facts["sound"] or facts["seconds"] < 1:
            raise OutputError("There is no sound in that file that can be played.")
        return self._keep(kind, str(name).rsplit(".", 1)[0], data, who)


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def size_words(size: int) -> str:
    return f"{size / 1_000_000:.1f} MB" if size >= 1_000_000 else f"{max(1, round(size / 1000))} KB"


def _card(facts: Mapping[str, Any]) -> tuple[int, int]:
    scale = 960 / max(facts["width"], facts["height"])
    return round(facts["width"] * scale), round(facts["height"] * scale)


class _One:
    """One video at a time. Waiting can be stopped too."""

    lock = threading.Lock()

    def __init__(self, stop: Callable[[], bool]) -> None:
        self.stop = stop

    def __enter__(self) -> None:
        from CortexOS.crew.video import Stopped

        while not self.lock.acquire(timeout=0.5):
            if self.stop():
                raise Stopped

    def __exit__(self, *_a: object) -> None:
        self.lock.release()


_CURRENT: Outputs | None = None
_setting = threading.Lock()


def configure(data_dir: Path, *, audit: Audit | None = None, account: Account | None = None) -> Outputs:
    """The joiner calls this once; the helper tools then use the same store as the routes."""
    global _CURRENT
    recent.forget()
    made = Outputs(data_dir, audit=audit, account=account)
    with _setting:
        _CURRENT = made
    return made


def current() -> Outputs:
    """Nobody set it up yet: the usual folder. What the joiner set up meanwhile knows the customers too, so it is never replaced by that."""
    global _CURRENT
    if _CURRENT is not None:
        return _CURRENT
    from CortexOS.crew.config import load_settings

    made = Outputs(load_settings().data_dir)
    with _setting:
        if _CURRENT is None:
            _CURRENT = made
        return _CURRENT


class _Live:
    """The files and brand of whichever company is open now."""

    def __getattr__(self, name: str) -> Any:
        return getattr(current(), name)


live: Any = _Live()


def prepare(folder: Path) -> Outputs:
    """Another company's files and brand, ready to use. Nothing changes until ``put``."""
    now = current()
    return now if now.root == Path(folder) / "outputs" else Outputs(folder, audit=now.audit, account=now.account)


def put(service: Outputs) -> None:
    global _CURRENT
    _CURRENT = service


# -- helper tools ----------------------------------------------------------


def _tool(name: str, description: str, properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


_TEXT = {"type": "string"}
_FACTS = {
    "type": "object",
    "description": "Only facts from the company's records or the person. Leave out what is not known. Dates like 2026-12-31.",
    "properties": {
        **dict.fromkeys(("name", "contact", "email", "currency", "amount", "topic", "next_step", "quote_ref", "sender"), _TEXT),
        **dict.fromkeys(("oldest_due_on", "quoted_on", "valid_until", "last_contact_on", "as_of"), _TEXT),
        "invoices": {
            "type": "array",
            "items": {"type": "object", "properties": {"number": _TEXT, "amount": _TEXT, "due_on": _TEXT, "currency": _TEXT}},
        },
    },
}

TOOLS: list[dict[str, Any]] = [
    _tool(
        "make_deck",
        "Make a PowerPoint deck of how the business is doing, from the company's connected figures and in its own "
        "colours. Give the person the link, and tell them what was left out.",
        {"title": {**_TEXT, "description": "The deck's title. Optional."}},
        [],
    ),
    _tool(
        "make_workbook",
        "Make an Excel workbook with one sheet for each business figure, ready for Excel or Power BI.",
        {},
        [],
    ),
    _tool(
        "forecast",
        "Estimate the next months, or weeks, of a business figure from its own history. It may say that no forecast can "
        "be trusted: pass that on. Always give the range and the past error, and never call it certain.",
        {
            "tile_id": {**_TEXT, "description": "a figure by month or by week, such as sales_by_month, money_in_by_month or work_by_week"},
            "periods": {"type": "integer", "minimum": 1, "maximum": outputs_forecast.MAX_PERIODS},
        },
        ["tile_id"],
    ),
    _tool(
        "draft_email",
        "Write a polite email draft to a customer. It is never sent: the person opens it, checks it and sends it.",
        {"purpose": {"type": "string", "enum": list(PURPOSES)}, "account_id": _TEXT, "facts": _FACTS},
        ["purpose"],
    ),
    _tool(
        "start_campaign",
        "Start a small campaign from the company's own figures: a message with a true figure, slides, a short video, and an email draft with both "
        "attached. It runs by itself and stops to ask the person to say yes to the message. It sends and posts nothing. You cannot say yes for "
        "the person. Use where_is to see how far it is.",
        {
            "offer": {**_TEXT, "description": "What the person offers, in their own words. Leave out if they did not say."},
            "account_id": {**_TEXT, "description": "The customer the email is for, such as A-3. Optional."},
            "shape": {"type": "string", "enum": ["16:9", "9:16", "1:1"], "description": "9:16 for phones, 16:9 for email and screens."},
        },
        [],
    ),
    _tool(
        "make_video",
        "Make a short video from slides that were made here. It takes a minute or two and runs by itself: this only starts it. It is finished when "
        "where_is says so, not before.",
        {
            "file_id": {**_TEXT, "description": "The slides, by id or link. Leave out for the newest."},
            "shape": {"type": "string", "enum": ["16:9", "9:16", "1:1"]},
        },
        [],
    ),
    _tool(
        "where_is",
        "Where a job is now, read from the record of what really ran: who has it, whether it reached the slide maker, whether the video is finished, "
        "whether it is attached to the email. Use this for every question of that kind, and never answer it from memory.",
        {"about": {**_TEXT, "description": "Words from the job's name, or its id. Leave empty for the newest."}},
        [],
    ),
]
TOOL_NAMES = frozenset(t["function"]["name"] for t in TOOLS)


def _link(file: Mapping[str, Any]) -> str:
    return f"{file['name']} ({file['url']})"


def _left(made: Mapping[str, Any]) -> str:
    lines = [f"- {m['figure']}: {m['why']}" for m in made["left_out"]]
    out = "\nLeft out:\n" + "\n".join(lines) if lines else ""
    notes = [*made.get("changed", []), *made["notes"]]
    return out + ("\nNotes:\n" + "\n".join(f"- {n}" for n in notes) if notes else "")


def _say_forecast(made: Mapping[str, Any]) -> str:
    notes = "".join(f"\n- {n}" for n in made["notes"])
    if not made["ok"]:
        return made["message"] + notes
    rows = "\n".join(f"{m['month']},{m['estimate']:.2f},{m['low']:.2f},{m['high']:.2f}" for m in made["months"])
    return f"{made['title']}{' in ' + made['currency'] if made['currency'] else ''}\n{made.get('every', 'month')},estimate,low,high\n{rows}\n{made['message']}{notes}"


def run_tool(name: str, args: Mapping[str, Any] | None, who: str) -> str:
    """Run one helper tool. ``who`` is the helper's name for the activity log."""
    from CortexOS.crew.bots import customer_mode

    if name not in TOOL_NAMES:
        return f"DENIED: there is no tool named {clean(name, 60)}"
    if not customer_mode():
        return "DENIED: this is only for the company app"
    given = args if isinstance(args, Mapping) else {}
    if name in {"start_campaign", "make_video", "where_is"}:
        from CortexOS.crew import campaign

        return campaign.run_tool(name, given, who)
    space = os.environ.get("CREW_DMS_SPACE", "").strip()
    if name != "draft_email" and not space:
        return "DENIED: no business data is connected yet"
    service = current()
    try:
        if name == "make_deck":
            made = service.deck(space, str(given.get("title") or ""), who=who)
            titles = "\n".join(f"{i}. {s['title']}" for i, s in enumerate(made["slides"], 1))
            return f"Made {_link(made['file'])}\nSlides:\n{titles}{_left(made)}"
        if name == "make_workbook":
            made = service.workbook(space, who=who)
            return f"Made {_link(made['file'])}\nSheets: {', '.join(made['sheets'])}{_left(made)}"
        if name == "forecast":
            return _say_forecast(service.forecast(space, str(given.get("tile_id") or ""), given.get("periods") or 3, who=who))
        facts = given.get("facts")
        made = service.email_draft(
            str(given.get("purpose") or ""),
            account_id=str(given.get("account_id") or ""),
            facts=facts if isinstance(facts, Mapping) else None,
            who=who,
        )
        notes = "".join(f"\nNote: {n}" for n in made["notes"])
        return f"Draft only, not sent: {_link(made['file'])}\nSubject: {made['subject']}\n\n{made['body']}{notes}"
    except OutputError as exc:
        return f"DENIED: {exc}" + "".join(f"\n- {r}" for r in exc.reasons)


def disposition(name: str, *, show: bool = False) -> str:
    plain = re.sub(r"[^A-Za-z0-9 ._()-]+", "_", name)
    return f"{'inline' if show else 'attachment'}; filename=\"{plain}\"; filename*=UTF-8''{quote(name, safe='')}"
