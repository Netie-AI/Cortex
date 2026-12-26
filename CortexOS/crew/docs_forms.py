"""Forms: a page of questions whose answers become customers, tasks or rows of a table.

Filled in here by somebody who works here, an answer goes straight in. Filled in through the form's
link, by anybody on the company's own network, it waits: nothing is made until the owner accepts it.
The link page has no script, takes a fixed set of answers of fixed sizes, and is not served to any
address outside the company's network, even when somebody puts a tunnel in front of this server.
"""

from __future__ import annotations

import hashlib
import html
import io
import ipaddress
import json
import re
import secrets
import sqlite3
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Mapping
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from CortexOS.crew import activity, company, docs_text, secret_mask, signin, sqlite_columns
from CortexOS.crew.docs_store import DocsStore, one_line
from CortexOS.crew.docs_text import DocError

TYPES = {"line": "Short answer", "text": "Long answer", "choice": "One of a list", "many": "Several of a list", "yes": "Yes or no", "date": "Date", "number": "Number", "email": "Email", "phone": "Phone"}
#: What an answer can fill in: the field of the record, and the kinds of question that fit it.
TARGETS: dict[str, dict[str, tuple[str, set[str]]]] = {
    "customers": {
        "name": ("Name", {"line"}), "phone": ("Phone", {"phone", "line"}), "email": ("Email", {"email"}),
        "address": ("Address", {"text", "line"}), "website": ("Website", {"line"}), "about": ("Notes", {"text", "line", "choice", "many", "number", "date", "yes"}),
    },
    "tasks": {"title": ("What needs doing", {"line", "choice"}), "due_on": ("Due", {"date"}), "detail": ("Notes", {"text", "line", "choice", "many", "number", "date", "yes"})},
    "table": {},
}  # fmt: skip
KIND = {"customers": "accounts", "tasks": "tasks"}
MUST = {"customers": "name", "tasks": "title"}
MAX_QUESTIONS = 40
MAX_LINE, MAX_TEXT = 300, 3000
MAX_BODY = 64 * 1024
MAX_WAITING = 300  # for one form; then its link says it is full
PLACE_TRIES, PLACE_WINDOW = 6, 600.0  # answers from one address
FORM_HOUR = 60
_EMAIL = re.compile(r"[^\s@<>,;:\"']{1,64}@[^\s@<>,;:\"']+\.[^\s@<>,;:\"']{2,}")
_PHONE = re.compile(r"\+?[\d\s().-]{5,30}")
_NUMBER = re.compile(r"-?(?:\d{1,3}(?:,\d{3})+|\d{1,15})(?:\.\d{1,6})?")
_QID = re.compile(r"[a-z0-9]{4,24}")
#: This computer, private networks, and Tailscale's own range. None of them is on the public internet.
_OWN = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10", "::1/128", "fc00::/7", "fe80::/10")]
#: What a proxy or a tunnel in front of this server says about who is asking.
_SAYS_WHO = ("x-forwarded-for", "x-real-ip", "cf-connecting-ip", "true-client-ip", "fly-client-ip")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS forms (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, intro TEXT NOT NULL, target TEXT NOT NULL, questions TEXT NOT NULL,
    link TEXT NOT NULL DEFAULT '', version INTEGER NOT NULL, made_at TEXT NOT NULL, made_by TEXT NOT NULL, changed_at TEXT NOT NULL, gone_at TEXT
);
CREATE TABLE IF NOT EXISTS answers (
    n INTEGER PRIMARY KEY AUTOINCREMENT, form_id TEXT NOT NULL, once TEXT NOT NULL, at TEXT NOT NULL, who TEXT NOT NULL,
    body TEXT NOT NULL, state TEXT NOT NULL, record TEXT NOT NULL DEFAULT '', ended_at TEXT, ended_by TEXT, UNIQUE (form_id, once)
);
CREATE INDEX IF NOT EXISTS answers_form ON answers (form_id, state, n);
"""


class Wrong(DocError):
    """Answers that do not fit. ``by`` says what is wrong with which question."""

    def __init__(self, by: dict[str, str], labels: Mapping[str, str]) -> None:
        super().__init__(" ".join(f"{labels[k]}: {v}" for k, v in list(by.items())[:3]))
        self.by = by


def own_network(client: str, headers: Mapping[str, str]) -> str:
    """The address that asks, when every address on the way here is the company's own. Else nothing."""
    if "tailscale-funnel-request" in headers or "forwarded" in headers:
        return ""
    said = [p for name in _SAYS_WHO for p in headers.get(name, "").split(",") if p.strip()]
    for place in [client, *said]:
        try:
            at = ipaddress.ip_address(place.strip().split("%")[0])
        except ValueError:
            return ""
        at = getattr(at, "ipv4_mapped", None) or at
        if not any(at.version == net.version and at in net for net in _OWN):
            return ""
    return said[0].strip() if said else client


def check_form(body: Mapping[str, Any]) -> dict[str, Any]:
    title = one_line(body.get("title"), 160, "The title")
    if not title:
        raise DocError("Give the form a title.")
    intro = docs_text._words(body.get("intro")).strip()
    if len(intro) > 1500:
        raise DocError("The words above the questions are too long. Please keep them under 1500 characters.")
    target = body.get("target")
    if not isinstance(target, str) or target not in TARGETS:
        raise DocError("Say what an answer becomes: customers, tasks or a table.")
    given = body.get("questions")
    if not isinstance(given, list) or not 0 < len(given) <= MAX_QUESTIONS or not all(isinstance(q, Mapping) for q in given):
        raise DocError(f"A form has 1 to {MAX_QUESTIONS} questions.")
    out: list[dict[str, Any]] = []
    for n, q in enumerate(given, 1):
        label = one_line(q.get("label"), 200, f"Question {n}")
        if not label:
            raise DocError(f"Write question {n}, or take it out.")
        if not isinstance(q.get("type"), str) or q["type"] not in TYPES:
            raise DocError(f"Say what kind of answer '{label}' has.")
        rid = str(q.get("id") or "")
        one: dict[str, Any] = {
            "id": rid if _QID.fullmatch(rid) and rid not in {o["id"] for o in out} else docs_text.new_id(),
            "label": label, "help": one_line(q.get("help"), 300, "The hint"), "type": q["type"], "required": q.get("required") is True,
        }  # fmt: skip
        if q["type"] in {"choice", "many"}:
            options = [one_line(o, 120, "A choice") for o in (q.get("options") if isinstance(q.get("options"), list) else []) if isinstance(o, str)]
            options = list(dict.fromkeys(o for o in options if o))
            if not 2 <= len(options) <= 40:
                raise DocError(f"'{label}' needs 2 to 40 choices.")
            one["options"] = options
        to = q.get("to") or ""
        if not isinstance(to, str):
            raise DocError(f"Say what '{label}' fills in.")
        if to:
            field = TARGETS[target].get(to)
            if field is None or q["type"] not in field[1]:
                raise DocError(f"'{label}' cannot fill in {field[0] if field else to!r}.")
            if to not in {"about", "detail"} and to in {o.get("to") for o in out}:
                raise DocError(f"Two questions fill in {field[0]!r}. Keep one.")
            one["to"] = to
            if to == MUST.get(target):
                one["required"] = True
        out.append(one)
    if target in MUST and MUST[target] not in {q.get("to") for q in out}:
        raise DocError(f"One question must fill in {TARGETS[target][MUST[target]][0]!r}.")
    return {"title": title, "intro": intro, "target": target, "questions": out}


def check_answers(questions: list[dict[str, Any]], given: Mapping[str, Any]) -> dict[str, Any]:
    """The answers by question. What nobody asked is dropped; what does not fit is said for each question."""
    out: dict[str, Any] = {}
    wrong: dict[str, str] = {}
    for q in questions:
        kind, raw = q["type"], given.get(q["id"])
        if kind == "many":
            picked = [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []
            value: Any = [o for o in q["options"] if o in picked]
            if len(value) != len({str(p) for p in picked if p}):
                wrong[q["id"]] = "Choose from the list."
        elif kind == "yes":
            value = True if raw in (True, "yes") else False if raw in (False, "no") else None
        else:
            text = docs_text._words(raw if isinstance(raw, str) else "")
            value = text.strip() if kind == "text" else " ".join(text.split())
            most = MAX_TEXT if kind == "text" else MAX_LINE
            if len(value) > most:
                wrong[q["id"]] = f"Please keep this under {most} characters."
            elif value and kind == "choice" and value not in q["options"]:
                wrong[q["id"]] = "Choose one from the list."
            elif value and kind == "email" and not _EMAIL.fullmatch(value):
                wrong[q["id"]] = "This does not look like an email address."
            elif value and kind == "phone" and not (_PHONE.fullmatch(value) and len(re.sub(r"\D", "", value)) >= 5):
                wrong[q["id"]] = "This does not look like a phone number."
            elif value and kind == "number" and not _NUMBER.fullmatch(value):
                wrong[q["id"]] = "Write a number in digits."
            elif value and kind == "date":
                try:
                    value = date.fromisoformat(value).isoformat()
                except ValueError:
                    wrong[q["id"]] = "Write the date as YYYY-MM-DD."
        if q["required"] and value in ("", [], None) and q["id"] not in wrong:
            wrong[q["id"]] = "Please answer this."
        out[q["id"]] = value
    if wrong:
        raise Wrong(wrong, {q["id"]: q["label"] for q in questions})
    for q in questions:
        if q["type"] in {"line", "text", "phone", "number"} and out[q["id"]]:
            out[q["id"]] = _covered(q["label"], out[q["id"]])
    return out


def _covered(label: str, value: str) -> str:
    """The answer without a password in it. The question counts as words before it: "Wifi password" says what the answer is."""
    asked = " ".join(label.split()).rstrip("?:.! ") + ": "
    done = secret_mask.kept(asked + value)
    return str(done[len(asked):] if done.startswith(asked) else secret_mask.kept(value))


def said(value: Any) -> str:
    return ", ".join(value) if isinstance(value, list) else "Yes" if value is True else "No" if value is False else str(value or "")


class Forms:
    def __init__(self, docs: DocsStore, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.docs, self.clock = docs, clock
        self._tries: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        with docs.db() as db:
            for line in _SCHEMA.split(";"):
                if line.strip():
                    db.execute(line)
            sqlite_columns.add(db, "forms", "link_by", "TEXT NOT NULL DEFAULT ''")  # who switched the link on

    # the forms

    @staticmethod
    def _row(db: sqlite3.Connection, form_id: Any, *, gone: bool = False) -> sqlite3.Row:
        row = db.execute("SELECT * FROM forms WHERE id = ?", (str(form_id),)).fetchone()
        if row is None or (row["gone_at"] and not gone):
            raise DocError("There is no such form.", 404)
        return row

    @staticmethod
    def _shown(db: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        count = {r["state"]: r["n"] for r in db.execute("SELECT state, COUNT(*) AS n FROM answers WHERE form_id = ? GROUP BY state", (row["id"],))}
        return {
            **{k: row[k] for k in ("id", "title", "intro", "target", "link", "version", "made_at", "made_by", "changed_at")},
            "questions": json.loads(row["questions"]), "waiting": count.get("waiting", 0), "accepted": count.get("accepted", 0), "refused": count.get("refused", 0),
        }  # fmt: skip

    def listing(self) -> list[dict[str, Any]]:
        with self.docs.db() as db:
            return [self._shown(db, r) for r in db.execute("SELECT * FROM forms WHERE gone_at IS NULL ORDER BY changed_at DESC, rowid DESC").fetchall()]

    def get(self, form_id: Any) -> dict[str, Any]:
        with self.docs.db() as db:
            return self._shown(db, self._row(db, form_id))

    def keep(self, body: Mapping[str, Any], who: str, form_id: str = "") -> dict[str, Any]:
        form, at = check_form(body), activity.now()
        with self.docs.db() as db:
            values = (form["title"], form["intro"], form["target"], json.dumps(form["questions"], ensure_ascii=False), at)
            if form_id:
                row = self._row(db, form_id)
                if row["version"] != body.get("version"):
                    raise DocError("Someone changed this form first. Look at it as it is now, then make your change again.", 409)
                if row["target"] != form["target"] and db.execute("SELECT 1 FROM answers WHERE form_id = ? AND state = 'waiting'", (form_id,)).fetchone():
                    raise DocError("Answers are waiting. Accept or refuse them before you change what an answer becomes.", 409)
                db.execute("UPDATE forms SET title = ?, intro = ?, target = ?, questions = ?, changed_at = ?, version = version + 1 WHERE id = ?", (*values, form_id))
            else:
                form_id = uuid.uuid4().hex[:12]
                db.execute("INSERT INTO forms (title, intro, target, questions, changed_at, id, version, made_at, made_by) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)", (*values, form_id, at, who))
        self.docs.told(who, "forms.keep", f"form {form_id}", questions=len(form["questions"]))
        return self.get(form_id)

    def drop(self, form_id: str, who: str, *, back: bool = False) -> None:
        """A form that comes back has no link: the old one was taken away for good."""
        with self.docs.db() as db:
            self._row(db, form_id, gone=back)
            db.execute("UPDATE forms SET gone_at = ?, link = '' WHERE id = ?", (None if back else activity.now(), form_id))
        self.docs.told(who, "forms.back" if back else "forms.delete", f"form {form_id}")

    def share(self, form_id: str, on: Any, who: str) -> dict[str, Any]:
        """A new link, or none. An old link never works again."""
        with self.docs.db() as db:
            self._row(db, form_id)
            here = signin.current()
            db.execute("UPDATE forms SET link = ?, link_by = ? WHERE id = ?", (secrets.token_urlsafe(18) if on is True else "", here.id if here and on is True else "", form_id))
        self.docs.told(who, "forms.link", f"form {form_id}", open=on is True)
        return self.get(form_id)

    def by_link(self, link: str) -> dict[str, Any] | None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{24}", link):
            return None
        with self.docs.db() as db:
            row = db.execute("SELECT * FROM forms WHERE link = ? AND gone_at IS NULL", (link,)).fetchone()
            if row and row["link_by"] and signin.enabled() and not signin.standing(self.docs.root, row["link_by"]):
                return None  # whoever switched it on was removed
            return self._shown(db, row) if row else None

    # the answers

    def _slow(self, place: str) -> None:
        now = self.clock()
        with self._lock:
            for key in [k for k, v in self._tries.items() if not v or now - v[-1] > PLACE_WINDOW]:
                del self._tries[key]
            mine = self._tries.setdefault(place, deque())
            while mine and now - mine[0] > PLACE_WINDOW:
                mine.popleft()
            if len(mine) >= PLACE_TRIES or len(self._tries) > 5000:
                raise DocError("That is a lot of answers in a short time. Please wait ten minutes and send it again.", 429)
            mine.append(now)

    def from_link(self, link: str, given: Mapping[str, Any], once: str, place: str) -> bool:
        """An answer from the link page. It waits for the owner. True when a password in it was covered."""
        form = self.by_link(link)
        if form is None:
            raise DocError("This form is closed.", 404)
        noted = secret_mask.noting()
        body = check_answers(form["questions"], given)
        once = "link-" + hashlib.sha256((once[:100] or secrets.token_hex(16)).encode()).hexdigest()[:32]
        since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        with self.docs.db() as db:
            if db.execute("SELECT 1 FROM answers WHERE form_id = ? AND once = ?", (form["id"], once)).fetchone():
                return bool(noted)  # the same page sent twice
            if form["waiting"] >= MAX_WAITING:
                raise DocError("This form is full for now. Please tell the person who gave it to you.", 429)
            if db.execute("SELECT COUNT(*) AS n FROM answers WHERE form_id = ? AND once LIKE 'link-%' AND at > ?", (form["id"], since)).fetchone()["n"] >= FORM_HOUR:
                raise DocError("This form has had many answers in the last hour. Please try again later.", 429)
            self._slow(place)
            db.execute(
                "INSERT INTO answers (form_id, once, at, who, body, state) VALUES (?, ?, ?, 'link', ?, 'waiting')",
                (form["id"], once, activity.now(), json.dumps(body, ensure_ascii=False)),
            )
        self.docs.told("form link", "forms.answer", f"form {form['id']}")
        return bool(noted)

    def from_here(self, form_id: str, given: Any, who: str) -> dict[str, Any]:
        """An answer by somebody who works here: it goes in at once."""
        form = self.get(form_id)
        body = check_answers(form["questions"], given if isinstance(given, Mapping) else {})
        at = activity.now()
        with self.docs.db() as db:  # the answer first: when the record cannot be made, neither is kept
            n = db.execute(
                "INSERT INTO answers (form_id, once, at, who, body, state, ended_at, ended_by) VALUES (?, ?, ?, ?, ?, 'accepted', ?, ?)",
                (form_id, uuid.uuid4().hex, at, who, json.dumps(body, ensure_ascii=False), at, who),
            ).lastrowid
            record = self._make(form, body, who)
            db.execute("UPDATE answers SET record = ? WHERE n = ?", (record, n))
        self.docs.told(who, "forms.answer", f"form {form_id}")
        return {"record": record}

    def answers(self, form_id: Any, state: str = "", limit: int = 200) -> dict[str, Any]:
        form = self.get(form_id)
        with self.docs.db() as db:
            rows = db.execute(
                "SELECT * FROM answers WHERE form_id = ? AND (? = '' OR state = ?) ORDER BY state != 'waiting', n DESC LIMIT ?", (form["id"], state, state, min(max(limit, 1), 1000)),
            ).fetchall()  # fmt: skip
        names: dict[str, str] = {}
        if form["target"] == "customers" and any(r["state"] == "waiting" for r in rows):
            names = {company.name_key(n): i for i, n in company.default_store()._names()}
        key = next((q["id"] for q in form["questions"] if q.get("to") == "name"), "")
        out = []
        for r in rows:
            body = json.loads(r["body"])
            twin = names.get(company.name_key(str(body.get(key) or ""))) if r["state"] == "waiting" and key else None
            out.append({"id": r["n"], "at": r["at"], "who": r["who"], "state": r["state"], "record": r["record"], "body": body, "same_as": twin})
        return {"form": form, "answers": out}

    def answer(self, form_id: Any, answer_ids: Any, yes: Any, who: str) -> dict[str, Any]:
        """The owner takes answers in, or not. Each one that cannot be taken in stays, with why."""
        if yes is not True and yes is not False:
            raise DocError("Please say yes or no.")
        ids = answer_ids if isinstance(answer_ids, list) else []
        if not 0 < len(ids) <= MAX_WAITING or not all(isinstance(i, int) and not isinstance(i, bool) and abs(i) < 2**62 for i in ids):
            raise DocError("Please say which answers.")
        form = self.get(form_id)
        done, problems = 0, []
        for n in dict.fromkeys(ids):
            try:
                # One change: two presses at once make one record, and an answer whose record cannot be made still waits.
                with self.docs.db() as db:
                    row = db.execute("SELECT * FROM answers WHERE n = ? AND form_id = ? AND state = 'waiting'", (n, form["id"])).fetchone()
                    if row is None:
                        problems.append("One was answered already.")
                        continue
                    db.execute("UPDATE answers SET state = ?, ended_at = ?, ended_by = ? WHERE n = ?", ("accepted" if yes else "refused", activity.now(), who, n))
                    if yes:
                        db.execute("UPDATE answers SET record = ? WHERE n = ?", (self._make(form, json.loads(row["body"]), who), n))
            except company.CompanyError as exc:
                problems.append(f"Not taken in: {exc}")
                continue
            done += 1
        self.docs.told(who, "forms.accept" if yes else "forms.refuse", f"form {form['id']}", answers=done)
        return {"done": done, "problems": problems}

    @staticmethod
    def _make(form: Mapping[str, Any], body: Mapping[str, Any], who: str) -> str:
        """The record an answer becomes. Answers without a place of their own go into its notes."""
        if form["target"] == "table":
            return ""
        notes = "about" if form["target"] == "customers" else "detail"
        fields: dict[str, Any] = {}
        extra = []
        for q in form["questions"]:
            value = said(body.get(q["id"]))
            if not value:
                continue
            if q.get("to") and q["to"] != notes:
                fields[q["to"]] = value
            else:
                extra.append(f"{q['label']}: {value}")
        text = "\n".join(extra)
        if text:
            fields[notes] = text if len(text) <= 4000 else text[:3950] + "\n(The rest is with the form's answers.)"
        fields["source"] = f"form: {form['title']}"[:300]
        if form["target"] == "customers":
            fields["status"] = "prospect"
        return str(company.default_store().create(KIND[form["target"]], fields, who)["id"])

    def workbook(self, form_id: Any) -> tuple[str, bytes]:
        """The accepted answers as rows. Every cell is text or a number, never a formula."""
        from openpyxl import Workbook
        from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

        got = self.answers(form_id, "accepted", 1000)
        form = got["form"]
        book = Workbook()
        sheet = book.active
        sheet.title = "Answers"
        lines: list[list[Any]] = [["When", "Filled in by", *(q["label"] for q in form["questions"])]]
        for a in reversed(got["answers"]):
            lines.append([a["at"][:16].replace("T", " "), "form link" if a["who"] == "link" else a["who"], *(said(a["body"].get(q["id"])) for q in form["questions"])])
        kinds = ["", "", *(q["type"] for q in form["questions"])]
        for r, line in enumerate(lines, 1):
            for c, value in enumerate(line, 1):
                cell = sheet.cell(row=r, column=c)
                if r > 1 and kinds[c - 1] == "number" and value and _NUMBER.fullmatch(value):
                    cell.value = float(value.replace(",", ""))
                else:
                    cell.value = ILLEGAL_CHARACTERS_RE.sub("", str(value))
                    cell.data_type = "s"
        sheet.freeze_panes = "A2"
        out = io.BytesIO()
        book.save(out)
        return form["title"], out.getvalue()


# -- the page behind a link --------------------------------------------------------

PAGE_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "X-Robots-Tag": "noindex",
    # Not "no-referrer": then a browser says "Origin: null" when the form is sent, and nothing that hides where it comes from is taken.
    "Referrer-Policy": "same-origin",
}  # fmt: skip
_CSS = """
body { min-height: 100dvh; height: auto; } main { max-width: 620px; margin: 0 auto; padding: 5vh 20px 60px; }
.sheet { padding: 30px 34px 34px; border-radius: 14px; background: var(--sheet); box-shadow: 0 0 0 1px var(--glass-rim), var(--shade-2); }
h1 { margin: 0 0 6px; font-size: 24px; line-height: 1.3; letter-spacing: -.012em; overflow-wrap: anywhere; } .intro { margin: 0 0 6px; color: var(--mute); white-space: pre-line; }
.q { margin: 24px 0 0; padding: 0; border: 0; min-width: 0; } .q > label, .q > legend { display: block; padding: 0; margin: 0 0 6px; font-weight: 600; } .q small { display: block; margin: -4px 0 6px; color: var(--mute); font-size: 13px; }
.q i { font-style: normal; font-weight: 400; color: var(--mute); } .q textarea.input { min-height: 104px; resize: vertical; } .input { min-height: 42px; font-size: 16px; } .q > .pick { display: flex; align-items: center; gap: 11px; min-height: 38px; margin: 0; font-weight: 400; }
.pick input { flex: none; width: 19px; height: 19px; margin: 0; accent-color: var(--fill); } .err { margin: 5px 0 0; color: var(--bad); font-size: 13px; } .bad .input { border-color: var(--bad); }
.top { margin: 14px 0 0; padding: 10px 14px; border-radius: 7px; background: var(--bad-soft); color: var(--bad); } .btn { min-height: 44px; margin-top: 28px; padding: 0 22px; } .foot { margin: 18px 4px 0; color: var(--glass-mute); font-size: 13px; }
@media (max-width: 600px) { main { padding: 0; } .sheet { min-height: 100dvh; padding: 26px 20px 40px; border-radius: 0; box-shadow: none; } .foot { margin: 0; padding: 0 20px 30px; background: var(--sheet); } }
"""


def _whole(title: str, inside: str, look: str, foot: str = "") -> str:
    return (
        f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>'
        f'<style>{look}{_CSS}</style></head><body><main><div class="sheet">{inside}</div>{foot}</main></body></html>'
    )


def look_of(ui: Path) -> str:
    """The app's own colours and fields. Written into the page, which loads nothing."""
    try:
        return (ui / "look.css").read_text(encoding="utf-8").replace("</", "<\\/")
    except OSError:
        return ""


def page(form: Mapping[str, Any], look: str, given: Mapping[str, Any] | None = None, wrong: Mapping[str, str] | None = None, top: str = "", once: str = "") -> str:
    given, wrong, e = given or {}, wrong or {}, html.escape
    out = [f"<h1>{e(form['title'])}</h1>", f'<p class="intro">{e(form["intro"])}</p>' if form["intro"] else ""]
    if top or wrong:
        out.append(f'<p class="top" role="alert">{e(top or "Nothing was sent yet. Please look at the answers marked below.")}</p>')
    out.append(f'<form method="post" accept-charset="utf-8" novalidate><input type="hidden" name="once" value="{e(once or secrets.token_urlsafe(16))}">')
    for q in form["questions"]:
        name, kind, value = q["id"], q["type"], given.get(q["id"])
        text = value if isinstance(value, str) else ""
        bad = wrong.get(name)
        more = f' aria-invalid="true" aria-describedby="{name}-e"' if bad else ""
        must = " required" if q["required"] else ""
        label = e(q["label"]) + ("" if q["required"] else " <i>(if you like)</i>")
        small = f"<small>{e(q['help'])}</small>" if q["help"] else ""
        if kind in {"choice", "many", "yes"}:
            options = [("yes", "Yes"), ("no", "No")] if kind == "yes" else [(o, o) for o in q["options"]]
            picked = value if isinstance(value, list) else [value]
            box = "checkbox" if kind == "many" else "radio"
            rows = "".join(f'<label class="pick"><input type="{box}" name="{name}" value="{e(v)}"{" checked" if v in picked else ""}><span>{e(t)}</span></label>' for v, t in options)
            field = f'<fieldset class="q{" bad" if bad else ""}"><legend>{label}</legend>{small}{rows}'
            end = "</fieldset>"
        else:
            field = f'<div class="q{" bad" if bad else ""}"><label for="{name}">{label}</label>{small}'
            if kind == "text":
                field += f'<textarea class="input" id="{name}" name="{name}" maxlength="{MAX_TEXT}"{must}{more}>\n{e(text)}</textarea>'
            else:
                sort = {"email": "email", "phone": "tel", "date": "date"}.get(kind, "text")
                hint = ' inputmode="decimal"' if kind == "number" else ""
                field += f'<input class="input" type="{sort}" id="{name}" name="{name}" value="{e(text)}"{hint} maxlength="{MAX_LINE}"{must}{more}>'
            end = "</div>"
        out.append(field + (f'<p class="err" id="{name}-e">{e(bad)}</p>' if bad else "") + end)
    out.append('<button class="btn btn--main" type="submit">Send</button></form>')
    return _whole(form["title"], "".join(out), look, '<p class="foot">Do not write passwords or card numbers here. Your answer goes to the person who gave you this link.</p>')


def note(title: str, text: str, look: str) -> str:
    return _whole(title, f"<h1>{html.escape(title)}</h1><p class=\"intro\">{html.escape(text)}</p>", look)


def read_post(form: Mapping[str, Any], raw: bytes) -> tuple[dict[str, Any], str]:
    """(the answers as the page sent them, the page's own number). Only names the form asks for."""
    try:
        got = parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True, max_num_fields=400)
    except ValueError as exc:
        raise DocError("That is too much at once.", 413) from exc
    out: dict[str, Any] = {}
    for q in form["questions"]:
        values = got.get(q["id"], [])
        out[q["id"]] = values[:60] if q["type"] == "many" else (values or [""])[0]
    return out, (got.get("once") or [""])[0]
