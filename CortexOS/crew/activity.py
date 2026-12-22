"""What was done, by whom, and what the AI calls used.

This is the company app's own activity list (docs/COMPANY_APP.md part C). It is not the
engine's ledger: nothing in Cortex reads it, and it proves nothing about an answer.

Each line holds the hash of the line before it. The last line's number and hash are kept
in a second file, written in the same transaction, so lines cut off the end are noticed.
There is no secret key: somebody who can write both files can rebuild both. ``LIMITS``
says so, and ``verify`` returns it with every result.

Keep private text out. ``record`` takes short labels, cuts long ones and drops detail keys
that usually hold a message, a file or a password. It cannot tell what a sentence means,
so callers pass names and counts, never what somebody wrote.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from CortexOS.crew.store import CrewStore

GENESIS = "0" * 64
LABEL_CHARS = 200
DETAIL_KEYS = 20
MAX_LIMIT = 500
MAX_PROBLEMS = 20
ANY_MODEL = "*"
LIMITS = (
    "Somebody who can write both log files can rebuild them so that they agree.",
    "If both files are deleted together, a new and empty log starts and looks fine.",
    "A line that was false when it was written stays false. The check only finds later changes.",
)
# Whole words in a key name. Values under them are never kept.
_PRIVATE = frozenset(
    "text body content contents message messages password passwd passcode secret token key "
    "prompt reply transcript cookie authorization pin otp".split()
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS main.lines (
    seq INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    who TEXT NOT NULL,
    action TEXT NOT NULL,
    subject TEXT NOT NULL,
    result TEXT NOT NULL,
    detail TEXT NOT NULL,
    ref TEXT NOT NULL,
    prev TEXT NOT NULL,
    hash TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS main.idx_lines_ref ON lines (ref) WHERE ref != '';
CREATE TRIGGER IF NOT EXISTS main.lines_no_update BEFORE UPDATE ON lines
BEGIN SELECT RAISE(ABORT, 'the activity log is append only'); END;
CREATE TRIGGER IF NOT EXISTS main.lines_no_delete BEFORE DELETE ON lines
BEGIN SELECT RAISE(ABORT, 'the activity log is append only'); END;
CREATE TABLE IF NOT EXISTS main.prices (
    model TEXT PRIMARY KEY,
    currency TEXT NOT NULL,
    in_per_million TEXT NOT NULL,
    out_per_million TEXT NOT NULL,
    set_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS head.head (
    one INTEGER PRIMARY KEY CHECK (one = 1),
    seq INTEGER NOT NULL,
    hash TEXT NOT NULL,
    broken TEXT NOT NULL DEFAULT ''
);
"""
_COLUMNS = ("seq", "at", "who", "action", "subject", "result", "detail", "ref", "prev")


class ActivityError(ValueError):
    """Bad input, or a log that cannot be written. One plain sentence."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _label(value: Any, limit: int = LABEL_CHARS) -> str:
    """One line of storable text, cut to ``limit``."""
    text = str(value if value is not None else "").encode("utf-8", "replace").decode("utf-8")
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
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


def _hash(row: Mapping[str, Any]) -> str:
    # A list, so no value can slide into the next column and keep the same hash.
    body = json.dumps([row[c] for c in _COLUMNS], ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("ascii")).hexdigest()


def _public(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
    out = {k: row[k] for k in ("seq", "at", "who", "action", "subject", "result")}
    try:
        out["detail"] = json.loads(row["detail"])
    except (TypeError, ValueError):
        out["detail"] = {}
    return out


class ActivityLog:
    def __init__(self, data_dir: Path) -> None:
        self.path = Path(data_dir) / "activity.db"
        self.head_path = Path(data_dir) / "activity-head.db"

    @contextmanager
    def _open(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        """One connection for each use, so a file that is swapped or gone is noticed.

        Both files keep the rollback journal (not WAL): only then does SQLite commit the
        two as one, so a crash cannot leave the line without its head.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(str(self.path), timeout=20, isolation_level=None)
        try:
            db.row_factory = sqlite3.Row
            db.execute("ATTACH DATABASE ? AS head", (str(self.head_path),))
            have = db.execute("SELECT 1 FROM main.sqlite_master WHERE name = 'prices'").fetchone()
            held = db.execute("SELECT 1 FROM head.sqlite_master WHERE name = 'head'").fetchone()
            if not (have and held):
                db.executescript(_SCHEMA)
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")
        finally:
            db.close()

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
        """Add one line and return it. The same ``ref`` twice gives the first line back."""
        row: dict[str, Any] = {
            "who": _label(who),
            "action": _label(action),
            "subject": _label(subject),
            "result": _label(result) or "ok",
            "detail": _detail(detail),
            "ref": _label(ref),
        }
        if not (row["who"] and row["action"]):
            raise ActivityError("An activity line needs who did it and what they did.")
        try:
            with self._open(write=True) as db:
                if row["ref"]:
                    old = db.execute("SELECT * FROM lines WHERE ref = ?", (row["ref"],)).fetchone()
                    if old is not None:
                        return _public(old)
                tip = db.execute("SELECT seq, hash FROM lines ORDER BY seq DESC LIMIT 1").fetchone()
                head = db.execute("SELECT * FROM head.head").fetchone()
                at_seq, at_hash = (tip["seq"], tip["hash"]) if tip else (0, GENESIS)
                broken = head["broken"] if head else ""
                expected = (head["seq"], head["hash"]) if head else (0, GENESIS)
                if not broken and expected != (at_seq, at_hash):
                    # Kept for good: a new line must not cover up a cut one.
                    broken = _mismatch(head, at_seq) + f" Noticed at {now()}."
                row |= {"seq": at_seq + 1, "at": now(), "prev": at_hash}
                row["hash"] = _hash(row)
                db.execute(
                    "INSERT INTO lines (seq, at, who, action, subject, result, detail, ref, prev,"
                    " hash) VALUES (:seq, :at, :who, :action, :subject, :result, :detail, :ref,"
                    " :prev, :hash)",
                    row,
                )
                db.execute(
                    "INSERT OR REPLACE INTO head.head (one, seq, hash, broken) VALUES (1, ?, ?, ?)",
                    (row["seq"], row["hash"], broken),
                )
        except (sqlite3.Error, OSError) as exc:
            raise ActivityError(
                f"The activity log could not be written ({type(exc).__name__})."
            ) from exc
        return _public(row)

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
                f"SELECT * FROM lines WHERE {' AND '.join(where)} ORDER BY seq DESC LIMIT ?",
                [*args, limit],
            ).fetchall()
        return {"items": [_public(r) for r in rows], "total": total, "limit": limit}

    def verify(self) -> dict[str, Any]:
        """Walk every line. ``ok`` is False for a change, a gap, or a missing end."""
        problems: list[dict[str, Any]] = []
        found = count = last = 0
        prev = GENESIS

        def bad(seq: int | None, what: str) -> None:
            nonlocal found
            found += 1
            if len(problems) < MAX_PROBLEMS:
                problems.append({"seq": seq, "what": what})

        try:
            with self._open() as db:
                for row in db.execute("SELECT * FROM lines ORDER BY seq"):
                    count += 1
                    if row["seq"] != last + 1:
                        bad(row["seq"], f"Lines are missing between {last} and {row['seq']}.")
                    elif row["prev"] != prev:
                        bad(row["seq"], "This line does not follow from the line before it.")
                    try:
                        same = _hash(row) == row["hash"]
                    except (TypeError, ValueError):
                        same = False
                    if not same:
                        bad(row["seq"], "This line was changed after it was written.")
                    last, prev = row["seq"], row["hash"]
                head = db.execute("SELECT * FROM head.head").fetchone()
        except (sqlite3.Error, OSError) as exc:
            bad(None, f"The log could not be read ({type(exc).__name__}).")
            head = None
        else:
            if head and head["broken"]:
                bad(None, head["broken"])
            if (head["seq"], head["hash"]) != (last, prev) if head else count:
                bad(None, _mismatch(head, last))
        return {
            "ok": found == 0,
            "lines": count,
            "problems": problems,
            "problem_count": found,
            "head": {"seq": head["seq"], "hash": head["hash"]} if head else None,
            "checked_at": now(),
            "cannot_detect": list(LIMITS),
        }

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
            name = run["title"] or "A helper that was removed"
            mine = helpers.setdefault(run["space_id"], (name, _Use()))[1]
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


def _mismatch(head: Mapping[str, Any] | None, last: int) -> str:
    if head is None:
        return "The file that holds the end of the log is missing or empty."
    if head["seq"] > last:
        return f"Lines {last + 1} to {head['seq']} were removed from the end."
    if head["seq"] < last:
        return f"Lines after {head['seq']} were not added by this app."
    return f"Line {last} is not the one this app wrote last."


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
    """Point ``record`` at this Crew data folder."""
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
