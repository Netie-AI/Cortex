"""What was done, by whom, and what the AI calls used.

This is the company app's own activity list (docs/COMPANY_APP.md part C). It is not a
ledger and keeps no hash chain: Cortex owns the one there is (CLAUDE.md, "One ledger").
The list only grows. SQLite triggers refuse a change or a delete, which stops a mistake,
not somebody who opens the file and removes the triggers.

When a Cortex ledger is registered in this process, each line is also appended there, with
names and counts and a digest of the line. ``verify`` compares the two. A line the ledger
did not take is kept and marked ``failed``. With no ledger, ``verify`` says that it checked
nothing.

Keep private text out. ``record`` takes short labels, cuts long ones and drops detail keys
that usually hold a message, a file or a password. It cannot tell what a sentence means,
so callers pass names and counts, never what somebody wrote.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import threading
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

from CortexOS.audit import ledger_registry
from CortexOS.crew import companies, secret_mask, signin

if TYPE_CHECKING:
    from CortexOS.crew.store import CrewStore

log = logging.getLogger(__name__)

EVENT = "crew.activity"
LEDGER_PAGE = 1000
LABEL_CHARS = 200
DETAIL_KEYS = 20
MAX_LIMIT = 500
MAX_PROBLEMS = 20
ANY_MODEL = "*"
NO_LEDGER = (
    "Not checked. No Cortex ledger is connected, so there is nothing to compare this list "
    "with. A change made by somebody who can open the file cannot be detected."
)
STILL_POSSIBLE = (
    "This does not show that a line was true when it was written, and somebody who can change "
    "both the list and the ledger could still hide a change."
)
# Whole words in a key name. Values under them are never kept.
_PRIVATE = frozenset(
    "text body content contents message messages password passwd passcode secret token key "
    "prompt reply transcript cookie authorization pin otp".split()
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS lines (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    who TEXT NOT NULL,
    action TEXT NOT NULL,
    subject TEXT NOT NULL,
    result TEXT NOT NULL,
    detail TEXT NOT NULL,
    ref TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_lines_ref ON lines (ref) WHERE ref != '';
CREATE TRIGGER IF NOT EXISTS lines_no_update BEFORE UPDATE ON lines
BEGIN SELECT RAISE(ABORT, 'the activity list is append only'); END;
CREATE TRIGGER IF NOT EXISTS lines_no_delete BEFORE DELETE ON lines
BEGIN SELECT RAISE(ABORT, 'the activity list is append only'); END;
-- INSERT OR REPLACE deletes the old row without firing the delete trigger.
CREATE TRIGGER IF NOT EXISTS lines_no_replace BEFORE INSERT ON lines
WHEN EXISTS (SELECT 1 FROM lines WHERE seq = NEW.seq OR (ref = NEW.ref AND ref != ''))
BEGIN SELECT RAISE(ABORT, 'the activity list is append only'); END;
CREATE TABLE IF NOT EXISTS marks (seq INTEGER PRIMARY KEY, state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS prices (
    model TEXT PRIMARY KEY,
    currency TEXT NOT NULL,
    in_per_million TEXT NOT NULL,
    out_per_million TEXT NOT NULL,
    set_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
_COLUMNS = ("seq", "at", "who", "action", "subject", "result", "detail", "ref")
# What stands in for a line with no mark: no ledger was connected when it was written.
_LINES = (
    "SELECT l.*, COALESCE(m.state, 'none') AS ledger FROM lines l LEFT JOIN marks m USING (seq)"
)


class ActivityError(ValueError):
    """Bad input, or a log that cannot be written. One plain sentence."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _label(value: Any, limit: int = LABEL_CHARS) -> str:
    """One line of storable text, cut to ``limit``."""
    text = str(value if value is not None else "").encode("utf-8", "replace").decode("utf-8")
    text = secret_mask.mask(" ".join("".join(c if c.isprintable() else " " for c in text).split())).text
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _detail(value: Any) -> str:
    if value is None or value == "":
        return "{}"
    if not isinstance(value, Mapping):
        value = {"note": value}
    out: dict[str, Any] = {}
    left_out = 0
    for raw_key, item in value.items():
        key = _label(raw_key, 60)
        words = set(re.split(r"[^a-z0-9]+", re.sub(r"(?<=[a-z])(?=[A-Z])", "_", key).lower()))
        if words & _PRIVATE or len(out) >= DETAIL_KEYS:
            left_out += 1
        elif item is None or isinstance(item, (bool, int)):
            out[key] = item
        elif isinstance(item, (list, tuple, set, frozenset)):
            out[key] = [_label(i, 80) for i in list(item)[:50]]
        else:
            out[key] = _label(item)
    if left_out:
        out["left_out"] = left_out
    return json.dumps(out, ensure_ascii=True, sort_keys=True)


def _digest(row: Mapping[str, Any]) -> str:
    # A list, so no value can slide into the next column and keep the same digest.
    body = json.dumps([row[c] for c in _COLUMNS], ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("ascii")).hexdigest()


def _public(row: Mapping[str, Any] | sqlite3.Row) -> dict[str, Any]:
    out = {k: row[k] for k in ("seq", "at", "who", "action", "subject", "result", "ledger")}
    try:
        out["detail"] = json.loads(row["detail"])
    except (TypeError, ValueError):
        out["detail"] = {}
    return out


def _part(thing: Any, name: str) -> Any:
    """A ledger may hand back objects or plain dicts."""
    return thing.get(name) if isinstance(thing, Mapping) else getattr(thing, name, None)


class ActivityLog:
    def __init__(self, data_dir: Path) -> None:
        self.root = Path(data_dir)  # Crew root; the open company's folder is looked up on each use

    @property
    def path(self) -> Path:
        """The open company's activity.db. Looked up on each call, never captured at start."""
        return companies.folder(self.root, companies.current()) / "activity.db"

    @property
    def folder(self) -> str:
        return hashlib.sha256(str(self.path.parent.resolve()).encode("utf-8", "replace")).hexdigest()[:16]

    @contextmanager
    def _open(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        """One connection for each use, so a file that is swapped or gone is noticed."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(str(self.path), timeout=20, isolation_level=None)
        try:
            db.row_factory = sqlite3.Row
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'meta'").fetchone():
                db.executescript(_SCHEMA)
            db.execute("INSERT OR IGNORE INTO meta VALUES ('log_id', ?)", (uuid.uuid4().hex,))
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")
        finally:
            db.close()

    @staticmethod
    def _id(db: sqlite3.Connection) -> str:
        return str(db.execute("SELECT value FROM meta WHERE name = 'log_id'").fetchone()[0])

    # -- lines -------------------------------------------------------------

    def record(
        self,
        who: str,
        action: str,
        subject: str,
        result: str = "ok",
        detail: Any = None,
        *,
        ref: str = "",
    ) -> dict[str, Any]:
        """Add one line and return it. The same ``ref`` twice gives the first line back.

        ``ledger`` on the line is ``ok``, ``failed``, ``none`` (no ledger is connected) or
        ``pending`` (being written, or the app stopped before it knew).
        """
        row: dict[str, Any] = {
            "who": _label(signin.named(who)),
            "action": _label(action),
            "subject": _label(subject),
            "result": _label(result) or "ok",
            "detail": _detail(detail),
            "ref": _label(ref),
        }
        if not (row["who"] and row["action"]):
            raise ActivityError("An activity line needs who did it and what they did.")
        ledger = ledger_registry.registered_ledger()
        row["ledger"] = "none" if ledger is None else "pending"
        try:
            with self._open(write=True) as db:
                if row["ref"]:
                    old = db.execute(f"{_LINES} WHERE ref = ?", (row["ref"],)).fetchone()
                    if old is not None:
                        return _public(old)
                row["at"] = now()
                cursor = db.execute(
                    "INSERT INTO lines (at, who, action, subject, result, detail, ref)"
                    " VALUES (:at, :who, :action, :subject, :result, :detail, :ref)",
                    row,
                )
                row["seq"] = cursor.lastrowid
                if ledger is not None:
                    db.execute("INSERT INTO marks VALUES (?, 'pending')", (row["seq"],))
                log_id = self._id(db)
        except (sqlite3.Error, OSError) as exc:
            raise ActivityError(
                f"The activity list could not be written ({type(exc).__name__})."
            ) from exc
        if ledger is not None:
            row["ledger"] = self._to_ledger(ledger, row, log_id)
        return _public(row)

    def _to_ledger(self, ledger: Any, row: Mapping[str, Any], log_id: str) -> str:
        """Append the line to the Cortex ledger and mark how it went. Never raises."""
        detail = json.loads(row["detail"])
        payload = {
            "log": log_id,
            "folder": self.folder,
            "line": row["seq"],
            **{k: row[k] for k in ("at", "who", "action", "subject", "result")},
            # Names and counts only. Other text stays here; the digest still covers it.
            "detail": {k: v for k, v in detail.items() if not isinstance(v, str)},
            "digest": _digest(row),
        }
        state = "ok"
        try:
            ledger.append(row["who"], EVENT, payload)
        except Exception as exc:  # noqa: BLE001 - any ledger: the line stands, marked as failed
            log.warning("activity line %s is not in the ledger: %s", row["seq"], type(exc).__name__)
            state = "failed"
        try:
            with self._open(write=True) as db:
                db.execute("UPDATE marks SET state = ? WHERE seq = ?", (state, row["seq"]))
        except (sqlite3.Error, OSError):
            log.warning("activity line %s could not be marked %s", row["seq"], state)
            return "pending"
        return state

    def lines(
        self, *, who: str = "", since: str = "", before: int | None = None, limit: int = 100
    ) -> dict[str, Any]:
        """Newest first. ``before`` is a line number, for the next page."""
        where, args = ["1"], []
        if who.strip():
            where.append("who = ?")
            args.append(_label(who))
        if since.strip():
            where.append("at >= ?")
            args.append(_since(since))
        filters, filter_args = " AND ".join(where), list(args)
        if before is not None:
            where.append("seq < ?")
            args.append(min(max(int(before), 0), 2**62))
        limit = min(max(int(limit), 1), MAX_LIMIT)
        with self._open() as db:
            total = db.execute(
                f"SELECT COUNT(*) FROM lines WHERE {filters}", filter_args
            ).fetchone()[0]
            rows = db.execute(
                f"{_LINES} WHERE {' AND '.join(where)} ORDER BY seq DESC LIMIT ?",
                [*args, limit],
            ).fetchall()
            states = dict(db.execute("SELECT state, COUNT(*) FROM marks GROUP BY state").fetchall())
        return {
            "items": [_public(r) for r in rows],
            "total": total,
            "limit": limit,
            # Over the whole list, whatever the filter, so a failure cannot hide behind one.
            "ledger_failed": states.get("failed", 0),
            "ledger_pending": states.get("pending", 0),
        }

    def verify(self) -> dict[str, Any]:
        """Compare this list with the Cortex ledger. ``ok`` is None when nothing was checked."""
        ledger = ledger_registry.registered_ledger()
        if ledger is None:
            return _verdict(False, None, NO_LEDGER)
        try:
            # Marks first, lines last: a line written meanwhile is then never a false alarm.
            with self._open() as db:
                log_id = self._id(db)
                sent = {r[0] for r in db.execute("SELECT seq FROM marks WHERE state = 'ok'")}
        except (sqlite3.Error, OSError) as exc:
            return _verdict(True, False, f"The list could not be read ({type(exc).__name__}).")
        try:
            sound = _part(ledger.verify(), "ok") is True
            entries = list(_entries(ledger))
        except Exception as exc:  # noqa: BLE001 - any ledger, any failure: nothing was checked
            return _verdict(
                False, None, f"Not checked. The ledger could not be read ({type(exc).__name__})."
            )
        problems: list[str] = []
        if not sound:
            problems.append("The ledger's own check did not pass.")
        held: dict[int, set[str]] = {}
        replaced = 0
        for payload in entries:
            if payload.get("log") == log_id:
                held.setdefault(int(payload["line"]), set()).add(str(payload.get("digest")))
            elif payload.get("folder") == self.folder:
                replaced += 1
        if replaced:
            problems.append(
                f"The ledger holds {replaced} lines of an earlier list in this folder, which is gone."
            )
        unchecked = 0
        seen: set[int] = set()
        try:
            with self._open() as db:
                for row in db.execute("SELECT * FROM lines ORDER BY seq"):
                    seen.add(row["seq"])
                    if row["seq"] in held:
                        try:
                            same = held[row["seq"]] == {_digest(row)}
                        except (TypeError, ValueError):
                            same = False
                        if not same:
                            problems.append(f"Line {row['seq']} is not as the ledger has it.")
                    elif row["seq"] in sent:
                        problems.append(f"Line {row['seq']} was sent to the ledger but is not in it.")
                    else:
                        unchecked += 1
        except (sqlite3.Error, OSError) as exc:
            return _verdict(True, False, f"The list could not be read ({type(exc).__name__}).")
        problems += [f"Line {n} is in the ledger but not here." for n in sorted(set(held) - seen)]
        left = f" {unchecked} lines are not in the ledger, so they were not checked."
        left = left if unchecked else ""
        if problems:
            note = f"The list and the ledger do not agree.{left}"
            return _verdict(True, False, note, problems, unchecked)
        if not held:
            return _verdict(False, None, f"Not checked. No line is in the ledger yet.{left}")
        note = f"{len(held)} lines match the Cortex ledger, and its own check passed.{left}"
        return _verdict(True, True, f"{note} {STILL_POSSIBLE}", [], unchecked)

    # -- price and cost ----------------------------------------------------

    def set_price(
        self, *, currency: Any, in_per_million: Any, out_per_million: Any, model: Any = ANY_MODEL
    ) -> dict[str, Any]:
        """Price for a million tokens. ``*`` covers every model without its own price."""
        code = str(currency or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", code):
            raise ActivityError("Please give the currency as three letters, such as USD or SGD.")
        name = _label(model or ANY_MODEL)
        prices = []
        for value in (in_per_million, out_per_million):
            text = str(value).strip() if isinstance(value, (str, int)) else ""
            if isinstance(value, bool) or not re.fullmatch(r"[0-9]{1,9}(\.[0-9]{1,6})?", text):
                raise ActivityError(
                    'Please give each price as text, for one million tokens, such as "2.50".'
                )
            prices.append(text)
        with self._open(write=True) as db:
            other = db.execute(
                "SELECT currency FROM prices WHERE model != ? AND currency != ?", (name, code)
            ).fetchone()
            if other is not None:
                raise ActivityError(
                    f"Other prices are in {other['currency']}. Use one currency for all of them, "
                    "or clear the prices first."
                )
            db.execute(
                "INSERT OR REPLACE INTO prices VALUES (?, ?, ?, ?, ?)", (name, code, *prices, now())
            )
        return self.prices()

    def clear_prices(self) -> dict[str, Any]:
        with self._open(write=True) as db:
            db.execute("DELETE FROM prices")
        return self.prices()

    def prices(self) -> dict[str, Any]:
        with self._open() as db:
            rows = [dict(r) for r in db.execute("SELECT * FROM prices ORDER BY model")]
        return {"currency": rows[0]["currency"] if rows else None, "prices": rows}

    def cost(self, store: CrewStore, *, days: int = 30, tz: str = "") -> dict[str, Any]:
        """Calls and tokens by helper and by day, from the usage Crew already keeps.

        Crew counts usage for a run, and a run belongs to one helper (its space). A helper
        that a run adds for a part of the job is counted under the one that started it.
        """
        from CortexOS.crew import bots

        days = min(max(int(days), 1), 366)
        zone_name = tz.strip() or bots.DEFAULT_TZ
        zone = bots.zone(zone_name)
        today = datetime.now(zone).date()
        first = today - timedelta(days=days - 1)
        with store._lock:
            runs = store._db.execute(
                "SELECT r.space_id, r.started_at, r.stats, s.title FROM runs r"
                " LEFT JOIN spaces s ON s.id = r.space_id ORDER BY r.started_at"
            ).fetchall()
        rooms = bots.BotStore(store)
        total = _Use()
        by_day = {(first + timedelta(days=n)).isoformat(): _Use() for n in range(days)}
        helpers: dict[str, tuple[str, _Use]] = {}
        unread = 0
        for run in runs:
            try:
                when = datetime.fromisoformat(run["started_at"])
                stats = json.loads(run["stats"] or "{}")
                if not isinstance(stats, dict):
                    raise ValueError
                uses = _uses(stats)
            except (TypeError, ValueError, AttributeError):
                unread += 1
                continue
            day = when.astimezone(zone).date().isoformat()
            if day not in by_day or not uses:
                continue
            name, box_id = run["title"] or "A helper that was removed", run["space_id"]
            if rooms.room_of(box_id) not in {"", "company"}:  # whose they are, and how many, is nobody else's
                name, box_id = "Private threads", "private"
            mine = helpers.setdefault(box_id, (name, _Use()))[1]
            for model, use in uses:
                for box in (total, by_day[day], mine):
                    box.add(model, *use)
        priced = self.prices()
        table = {p["model"]: p for p in priced["prices"]}
        ranked = sorted(helpers.items(), key=lambda kv: (-kv[1][1].tokens, kv[1][0]))
        return {
            "days": days,
            "from": first.isoformat(),
            "to": today.isoformat(),
            "tz": zone_name,
            "total": total.public(table),
            "by_helper": [
                {"helper_id": key, "name": name, **use.public(table)} for key, (name, use) in ranked
            ],
            "by_day": [{"day": day, **use.public(table)} for day, use in by_day.items()],
            "price": priced,
            "unread_runs": unread,
            "basis": (
                "A job counts on the day it started. Money uses the price set now, for past "
                "days too. It is an estimate, not a bill."
            ),
        }


class _Use:
    """Calls and tokens for each model."""

    def __init__(self) -> None:
        self.models: dict[str, list[int]] = {}

    def add(self, model: str, calls: int, tokens_in: int, tokens_out: int, silent: int) -> None:
        held = self.models.setdefault(model, [0, 0, 0, 0])
        for i, n in enumerate((calls, tokens_in, tokens_out, silent)):
            held[i] += n

    @property
    def tokens(self) -> int:
        return sum(m[1] + m[2] for m in self.models.values())

    def public(self, prices: Mapping[str, Mapping[str, str]]) -> dict[str, Any]:
        calls, tokens_in, tokens_out, silent = (
            sum(m[i] for m in self.models.values()) for i in range(4)
        )
        return {
            "calls": calls,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "tokens": tokens_in + tokens_out,
            "calls_without_tokens": silent,
            "money": self._money(prices, silent),
        }

    def _money(self, prices: Mapping[str, Mapping[str, str]], silent: int) -> dict[str, Any]:
        if not prices:
            return {"amount": None, "currency": None, "complete": False, "note": "no price set"}
        amount = Decimal(0)
        priced = unpriced = 0
        for model, (_calls, tokens_in, tokens_out, _silent) in self.models.items():
            price = prices.get(model) or prices.get(ANY_MODEL)
            if price is None:
                unpriced += tokens_in + tokens_out
                continue
            priced += tokens_in + tokens_out
            amount += Decimal(price["in_per_million"]) * tokens_in
            amount += Decimal(price["out_per_million"]) * tokens_out
        notes = []
        if unpriced:
            notes.append(f"{unpriced} tokens are from a model with no price set")
        if silent:
            notes.append(f"{silent} calls did not say how many tokens they used")
        known = priced or not notes
        return {
            "amount": f"{amount / 1_000_000:.4f}" if known else None,
            "currency": next(iter(prices.values()))["currency"],
            "complete": not notes,
            "note": "; ".join(notes),
        }


def _uses(stats: Mapping[str, Any]) -> list[tuple[str, tuple[int, int, int, int]]]:
    """(model, (calls, tokens in, tokens out, calls that gave no count)) for one run."""
    slots = stats.get("by_route") or {"unknown": stats}
    out = []
    for model, slot in slots.items():
        calls, tokens_in, tokens_out = (
            int(slot.get(k) or 0) for k in ("llm_calls", "prompt_tokens", "completion_tokens")
        )
        if calls or tokens_in or tokens_out:
            silent = 0 if tokens_in or tokens_out else calls
            out.append((str(model), (calls, tokens_in, tokens_out, silent)))
    return out


def _verdict(
    checked: bool, ok: bool | None, note: str, problems: list[str] | None = None, unchecked: int = 0
) -> dict[str, Any]:
    problems = problems or []
    return {
        "checked": checked,
        "ok": ok,
        "note": note,
        "problems": problems[:MAX_PROBLEMS],
        "problem_count": len(problems),
        "not_in_ledger": unchecked,
    }


def _entries(ledger: Any) -> Iterator[dict[str, Any]]:
    """Every payload Crew put in the ledger, a page at a time."""
    start = 0
    while True:
        page = list(ledger.list_entries(from_seq=start, limit=LEDGER_PAGE, event_type=EVENT))
        for entry in page:
            payload = _part(entry, "payload")
            if isinstance(payload, dict):
                yield payload
        if not page:
            return
        following = max(int(_part(e, "seq")) for e in page) + 1
        if following <= start:
            raise ValueError("the ledger does not page forward")
        start = following


def _since(text: str) -> str:
    try:
        when = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return when.astimezone(timezone.utc).isoformat(timespec="seconds")
    except (ValueError, OverflowError) as exc:
        raise ActivityError("'since' must be a date such as 2026-12-22.") from exc


# -- the one log other parts write to ----------------------------------------

_lock = threading.Lock()
_log: ActivityLog | None = None


def configure(data_dir: Path) -> ActivityLog:
    """Point ``record`` at this Crew data folder. Company files follow the open company."""
    global _log
    with _lock:
        _log = ActivityLog(data_dir)
        return _log


def default_log() -> ActivityLog:
    if _log is not None:
        return _log
    from CortexOS.crew.config import load_settings

    return configure(load_settings().data_dir)


def record(
    who: str, action: str, subject: str, result: str = "ok", detail: Any = None, *, ref: str = ""
) -> dict[str, Any]:
    """Add one line to the activity log. Pass names and counts, never what somebody wrote."""
    return default_log().record(who, action, subject, result, detail, ref=ref)
