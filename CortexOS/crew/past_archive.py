"""What the old work says as a whole, and which standing jobs have stopped.

``archive`` counts what one person can see, by kind and by month, says what is old, and puts side by side what
contradicts what, each with its document and part. All of it is counted or read by rule. Nothing is guessed: a
contradiction is two short lines that give the same thing a different number, and it is said to be only that.

``stopped`` is for Home. A job that runs by itself and needs a yes can wait for it where nobody looks: the question stands
in the job's own chat, runs out after some minutes, and the next run asks again. So it is read here from what really
happened, and shown until the job has run through or is switched off.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from CortexOS.crew import bots, companies
from CortexOS.crew.past_work import PastWork, nice_day

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

OLD_DAYS = 730
MOST_VALUES = 3  # more different numbers for one thing than this are a list, not a contradiction
SHOWN = 40


def _where(store: PastWork, r: Any, person: str) -> dict[str, Any]:
    return {"id": r["id"], "title": r["title"], "kind": r["kind"], "at": r["at"], "from": "" if r["owner"] == person else r["owner_name"], "part_n": r["part"], "quote": r["quote"]}


def archive(store: PastWork, person: str, today: datetime | None = None) -> dict[str, Any]:
    """Counts, what is old, and what does not agree, over the documents this person may see and no others."""
    day = (today or datetime.now(timezone.utc)).date()
    seen, top = PastWork.SEEN, f"({PastWork.NEWEST})"  # both ask for the person, once each
    with store.view() as db:
        kinds = [{"kind": r["kind"], "n": r["n"]} for r in db.execute(f"SELECT kind, COUNT(*) AS n FROM docs WHERE {seen} GROUP BY kind ORDER BY n DESC, kind", (person,))]
        months = [{"month": r["m"], "kind": r["kind"], "n": r["n"]} for r in db.execute(f"SELECT substr(at, 1, 7) AS m, kind, COUNT(*) AS n FROM docs WHERE {seen} AND at != '' GROUP BY m, kind ORDER BY m", (person,))]
        total = sum(k["n"] for k in kinds)
        undated = total - sum(m["n"] for m in months)
        edge = (day - timedelta(days=OLD_DAYS)).isoformat()
        base = "SELECT id, title, kind, at, owner, owner_name, family"
        replaced = db.execute(f"SELECT COUNT(*) AS n FROM docs WHERE {seen} AND {top} = 0", (person, person)).fetchone()["n"]
        aged = db.execute(f"SELECT COUNT(*) AS n FROM docs WHERE {seen} AND {top} = 1 AND at != '' AND at < ?", (person, person, edge)).fetchone()["n"]
        pairs = []
        for r in db.execute(f"{base} FROM docs WHERE {seen} AND {top} = 0 ORDER BY at DESC, n DESC LIMIT ?", (person, person, SHOWN)):
            newest = next((v for v in store.family(db, r["family"], person) if v["newest"]), None)
            pairs.append({"id": r["id"], "title": r["title"], "kind": r["kind"], "at": r["at"], "newer": {k: newest[k] for k in ("id", "title", "at")} if newest else None})
        oldest = [{k: r[k] for k in ("id", "title", "kind", "at")} for r in db.execute(f"{base} FROM docs WHERE {seen} AND {top} = 1 AND at != '' AND at < ? ORDER BY at LIMIT ?", (person, person, edge, SHOWN))]
        claim = f"SELECT d.id, d.title, d.kind, d.at, d.owner, d.owner_name, d.family, c.key, c.value, c.unit, c.part, c.quote FROM claims c JOIN docs d ON d.n = c.n WHERE {top.replace('owner', 'd.owner').replace('newest', 'd.newest')} = 1 AND {seen.replace('gone', 'd.gone').replace('shared', 'd.shared').replace('owner', 'd.owner')}"
        ended = [{**_where(store, r, person), "until": r["value"]} for r in db.execute(f"{claim} AND c.key = 'until' AND c.value < ? ORDER BY c.value DESC LIMIT ?", (person, person, day.isoformat(), SHOWN))]
        keys = [r["key"] for r in db.execute(f"SELECT key, unit FROM ({claim} AND c.key != 'until') GROUP BY key, unit HAVING COUNT(DISTINCT value) BETWEEN 2 AND ? AND COUNT(DISTINCT id) >= 2 LIMIT 200", (person, person, MOST_VALUES))]
        against = []
        for key in dict.fromkeys(keys):
            rows = db.execute(f"{claim} AND c.key = ? ORDER BY d.at DESC, d.n DESC", (person, person, key)).fetchall()
            for unit in dict.fromkeys(r["unit"] for r in rows):
                sides: dict[str, dict[str, Any]] = {}
                same = [r for r in rows if r["unit"] == unit]
                for r in same:  # for each number the newest document that says it
                    sides.setdefault(r["value"], {**_where(store, r, person), "value": r["value"], "unit": unit})
                    sides[r["value"]]["n"] = sides[r["value"]].get("n", 0) + 1
                if 2 <= len(sides) <= MOST_VALUES and len({s["id"] for s in sides.values()}) >= 2:
                    against.append({"about": key, "sides": list(sides.values())})
    against.sort(key=lambda a: a["sides"][0]["at"], reverse=True)
    return {
        "total": total, "kinds": kinds, "months": months, "undated": undated, "first": nice_day(months[0]["month"] + "-01")[2:] if months else "", "replaced": {"n": replaced, "items": pairs}, "aged": {"n": aged, "years": OLD_DAYS // 365, "items": oldest},
        "ended": ended, "against": against[:SHOWN], "more_against": max(0, len(against) - SHOWN),
    }  # fmt: skip


# -- jobs that run by themselves and stopped ---------------------------------------------------------------------------------


def _iso(at: datetime) -> str:
    return at.astimezone(timezone.utc).isoformat(timespec="seconds")


def _time(text: Any) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(text))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


#: Other parts name their own standing jobs here: fn(person) gives rows as ``stopped`` does.
_MORE: dict[str, Callable[[str], list[dict[str, Any]]]] = {}


def also(name: str, fn: Callable[[str], list[dict[str, Any]]]) -> None:
    _MORE[name] = fn


def _unanswered(row: sqlite3.Row, limit_s: float) -> bool:
    """A question that still stands, or that ran out by itself. A no from a person comes sooner than that, and is an answer."""
    if row["status"] == "pending":
        return True
    made, ended = _time(row["created_at"]), _time(row["decided_at"])
    return row["status"] == "denied" and made is not None and ended is not None and (ended - made).total_seconds() >= limit_s - 1


def stopped(crew: CrewApp, person: str) -> list[dict[str, Any]]:
    """Routines that are on and whose last run did not get its yes, or did not get through. ``since`` is the first time it was missing."""
    store = getattr(crew, "store", None)
    out: list[dict[str, Any]] = []
    if store is not None:
        data = bots.BotStore(store)
        limit = float(getattr(crew.settings, "confirm_timeout_s", 300))
        with store._lock:
            rows = store._db.execute("SELECT r.*, s.title FROM bot_routines r JOIN spaces s ON s.id = r.space_id WHERE r.enabled = 1 AND s.archived = 0").fetchall()
        for r in rows:
            room = data.room_of(r["space_id"])
            if room not in {"", "company", person} or not companies.is_open(store, r["space_id"]):
                continue
            with store._lock:
                asked = store._db.execute("SELECT * FROM confirms WHERE space_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 200", (r["space_id"],)).fetchall()
            mine = [c for c in asked if c["run_id"] and c["run_id"] == r["last_run_id"] and _unanswered(c, limit)]
            row = {"id": r["id"], "space_id": r["space_id"], "name": r["name"], "helper": r["title"], "go": f"messages/{r['space_id']}"}
            if mine:
                tool, since = mine[0]["tool"], mine[0]["created_at"]
                for c in asked:  # back over the runs before, until one got its answer
                    if c["tool"] != tool:
                        continue
                    if not _unanswered(c, limit):
                        break
                    since = c["created_at"]
                out.append({**row, "why": "yes", "since": since, "tool": tool, "times": sum(c["tool"] == tool and _unanswered(c, limit) and c["created_at"] >= since for c in asked), "still_open": mine[0]["status"] == "pending"})
            elif r["last_status"] == "failed" and r["last_run"]:
                out.append({**row, "why": "failed", "since": _iso(datetime.fromtimestamp(r["last_run"], timezone.utc)), "tool": "", "times": 1, "still_open": False})
    for fn in _MORE.values():
        out += fn(person)
    return sorted(out, key=lambda x: str(x["since"]))


def say(row: dict[str, Any]) -> str:
    """The one line, the same everywhere."""
    if row["why"] == "yes":
        return f"Stopped, waiting for you since {nice_day(str(row['since']))}"
    return f"Stopped, the last try on {nice_day(str(row['since']))} did not get through"
