"""Your data: where it is, what leaves, everything out in one zip, and one person out of it.

The export is a list of what goes in, not of what stays out: a store or a table that is not named here is not
exported, and ``LEFT_OUT`` says why. Passwords, 2-step secrets, sign-in tokens and stored keys are in none of
the named columns, and every text passes ``secret_mask`` on its way out. What another person keeps to
themselves (their private thread, their private plan in the calendar, a film or meeting only for them) is left
out, whoever asks.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from CortexOS.crew import (
    bots,
    companies,
    computers,
    config,
    jobs,
    jobs_check,
    laptop,
    secret_mask,
    signin,
    web_store,
)
from CortexOS.crew.netie_brain import ALONE, COMPANY_ROOM

log = logging.getLogger(__name__)

_HEX = re.compile(r"\b[0-9a-f]{64}\b")
_SAFE = re.compile(r"[^A-Za-z0-9._ -]+")


@dataclass
class Who:
    """Whose eyes the export is made with."""

    me: str
    hidden: frozenset[str]  # spaces that are another person's own thread
    company_spaces: frozenset[str] | None = None  # None: this copy holds one company
    company: str | None = None  # open company id when several; None: this copy holds one


Keep = Callable[[dict[str, Any], Who], bool]


@dataclass
class Table:
    columns: str = ""  # "" is every column
    keep: Keep | None = None
    by: tuple[str, str, str] | None = None  # (my column, table it points at, that table's column): only rows of a kept row
    files: tuple[str, str] | None = None  # (column that holds a file's bytes, column that names it)


def _all() -> Table:
    return Table()


def _mine_or_nobodys(column: str) -> Keep:
    return lambda row, who: (row.get(column) or "") in ("", who.me)


def _open_company(row: dict[str, Any], who: Who) -> bool:
    """Empty or the open company, matching jobs HTTP. No filter when this copy holds one."""
    return who.company is None or (row.get("company") or "") in ("", who.company)


def _not_hidden(column: str) -> Keep:
    def keep(row: dict[str, Any], who: Who) -> bool:
        sid = row.get(column) or ""
        if sid in who.hidden:
            return False
        return who.company_spaces is None or sid in who.company_spaces

    return keep


_keep_space = _not_hidden("space_id")


def _keep_question(row: dict[str, Any], who: Who) -> bool:
    return _keep_space(row, who) and _open_company(row, who)


def _of(column: str, table: str, key: str = "id", columns: str = "") -> Table:
    return Table(columns, by=(column, table, key))


_SPACE = Table(keep=_keep_space)

#: database -> table -> what goes. A table that points at another one comes after it.
STORES: dict[str, dict[str, Table]] = {
    "company.db": {n: _all() for n in ("accounts", "people", "deals", "tasks", "projects", "notes", "history", "plan_links", "plan_baselines", "plan_proposals")},
    "crew.db": {
        "spaces": Table(keep=_not_hidden("id")), "agents": _SPACE, "messages": _SPACE, "runs": _SPACE, "run_steps": _SPACE, "confirms": _SPACE,
        "bot_profiles": _SPACE, "bot_routines": _SPACE, "bot_good": _SPACE,
    },
    "questions.db": {"questions": Table(keep=_keep_question)},
    "netie.db": {
        "said": Table(keep=lambda r, w: r.get("room") != "private" or r.get("person_id") == w.me),
        "known": Table(keep=_mine_or_nobodys("private_to")),
        "cards": Table("id kind title why day at state ended_at ended_by private_to", keep=_mine_or_nobodys("private_to")),
        "answers": _of("card_id", "cards"),
        "instructions": _all(),
        "workflows": Table(keep=_mine_or_nobodys("for_person")),
        "workflow_versions": _of("workflow_id", "workflows"),
    },
    "calendar.db": {
        "events": Table(keep=lambda r, w: not r.get("private") or (r.get("owner") or "") in ("", w.me)),
        "pages": Table("id body host host_name made_at made_by gone_at"),
        "bookings": Table("id page_id event_id at name email phone answers"),
    },
    "docs.db": {n: _all() for n in ("docs", "versions", "snippets", "files", "forms", "answers")},
    "tables.db": {
        **{n: _all() for n in ("tables", "cols", "rows", "views", "whens")},
        "notes": Table(keep=_mine_or_nobodys("person")),
    },
    "stock.db": {n: _all() for n in ("items", "places", "lots", "moves", "held", "orders", "lines")},
    "machines.db": {n: _all() for n in ("about", "waits", "settings")},
    "mail.db": {
        "accounts": Table("id kind address name made_at gone_at by_person"),
        "threads": Table("id account_id subject last_at count who preview kind"),
        "messages": Table("id account_id thread_id subject from_name from_addr to_people cc_people at mine text files raw", files=("raw", "id")),
        "drafts": Table("id thread_id account_id to_people cc_people subject body by_whom state at"),
        "senders": _all(),
    },
    "activity.db": {"lines": _all(), "prices": _all()},
    "gather.db": {
        "setups": _all(),
        "sources": Table("id setup_id parent_id name kind origin raw text report answers state created", files=("raw", "name")),
        "tables": _all(),
    },
    "meetings.db": {
        "meetings": Table(keep=lambda r, w: bool(r.get("shared")) or r.get("owner") == w.me),
        "made": _of("meeting", "meetings"),
    },
    "flows.db": {
        "flows": Table(keep=lambda r, w: bool(r.get("kept")) or (r.get("owner") or "") in ("", w.me)),
        "versions": _of("flow_id", "flows"),
        "runs": Table(keep=_mine_or_nobodys("owner")),
    },
    "apps/apps.db": {
        "apps": Table(keep=lambda r, w: r.get("audience") == "company" or (r.get("owner") or "") in ("", w.me)),
        "versions": _of("app", "apps"),
        "steps": _of("app", "apps"),
        "moves": _of("app", "apps"),
        "pictures": _of("app", "apps"),
    },
    "skills.db": {
        "skills": Table(keep=_mine_or_nobodys("owner")),
        "versions": _of("skill_id", "skills"),
        "examples": _of("skill_id", "skills"),
    },
    "day.db": {"three": Table(keep=lambda r, w: r.get("person") == w.me)},
    "north.db": {
        n: Table(keep=lambda r, w: r.get("star") in ("company", w.me)) for n in ("said", "versions", "drafts", "goal_log", "serves", "weeks")
    },
    "past.db": {
        "docs": Table("id owner owner_name folder title kind at brought words shared gone body", keep=lambda r, w: bool(r.get("shared")) or r.get("owner") == w.me),
    },
    "web.db": {
        "page_who": Table(keep=_mine_or_nobodys("owner")),
        "pages": _of("id", "page_who", "page"),
        "outs": Table(keep=_mine_or_nobodys("owner")),
        "asks": Table(keep=_mine_or_nobodys("owner")),
        "jobs": Table(keep=_mine_or_nobodys("owner")),
        "found": _of("job", "jobs"),
    },
    "computers.db": {
        "jobs": Table(keep=lambda r, w: (r.get("owner") or "") in ("", w.me) and (r.get("space") or "") not in w.hidden and _open_company(r, w)),
        "steps": _of("job", "jobs"),
        "asks": _of("job", "jobs"),
        "files": _of("job", "jobs"),
    },
    "laptop.db": {
        "laptops": Table("id owner owner_name name os made seen gone", keep=_mine_or_nobodys("owner")),
        "jobs": Table(keep=_mine_or_nobodys("owner")),
    },
    "billing.db": {"files": Table(files=("data", "name")), "maps": _all(), "names": _all(), "answers": _all(), "typed": _all(), "settings": _all()},
    "jobs.db": {
        "jobs": Table(keep=lambda r, w: (r.get("private_to") or "") in ("", w.me) and _open_company(r, w)),
        "steps": _of("job", "jobs"),
        "tries": _of("job", "jobs"),
        "notes": _of("job", "jobs"),
    },
    "outputs/outputs.db": {
        "files": Table(keep=lambda r, w: (r.get("private_to") or "") in ("", w.me) and (r.get("space_id") or "") not in w.hidden),
        "brand": _all(),
    },
    "outputs/films/films.db": {"films": Table(keep=_mine_or_nobodys("private_to"))},
    "outputs/check.db": {"answers": _all(), "said": Table(keep=lambda r, w: r.get("person") in (w.me, ""))},
    "outputs/trail.db": {
        "trails": Table(keep=_not_hidden("room")),
        "steps": _of("trail", "trails"),
        "moves": _of("trail", "trails"),
    },
}

#: stores that are never exported, and why, in words for the page and for the zip.
LEFT_OUT = {
    "signin.db": "passwords, 2-step keys and sign-in tokens (the list of people is in people.json)",
    "keys.json": "keys for AI providers and services",
    "find.db": "the index of the search: a copy of what is in the other files",
    "care.db": "faults and repair notes of the software itself",
    "push.db": "the addresses of phones that get a message (each person sets their own)",
    "stock-try.db": "a made-up warehouse to try things on",
    "billing-try.db": "a made-up company to try things on",
}

#: stay at the Crew root when another company is open. Everything else in STORES
#: (and billing, stock, mail, gather, activity, the record) lives in ``companies.folder``.
#: Root stores that still carry a company column (jobs, questions, computers jobs, crew
#: helpers) are filtered on export. laptop, day, meetings have no company column.
SHARED_STORES = frozenset({
    "crew.db", "questions.db", "jobs.db", "laptop.db",
    "computers.db", "day.db", "meetings.db", "signin.db", "find.db", "push.db", "care.db", "keys.json",
})


def own_folder(root: Path) -> Path:
    """The open company's record folder. The Crew root when this copy holds one company."""
    return companies.folder(Path(root), companies.current())


def store_path(root: Path, store: str) -> Path:
    """Where this store is for the company that is open now. Looked up on each call, never captured at start."""
    return (Path(root) if store in SHARED_STORES else own_folder(root)) / store


def _rows(path: Path, table: str, columns: str) -> list[dict[str, Any]] | None:
    """The rows of one table, or None where the store or the table is not there."""
    if not path.is_file():
        return None
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=20)
    try:
        db.row_factory = sqlite3.Row
        have = [r["name"] for r in db.execute(f'PRAGMA table_info("{table}")')]
        take = [c for c in columns.split() if c in have] if columns else have
        if not take:
            return None
        picked = ", ".join(f'"{c}"' for c in take)
        return [dict(r) for r in db.execute(f'SELECT {picked} FROM "{table}"')]  # noqa: S608 - names from this file
    finally:
        db.close()


def _filtered(path: Path, table: str, rule: Table, who: Who, kept: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]] | None:
    # a rule may look at columns that are not exported, so the whole row is read first
    rows = _rows(path, table, "")
    if rows is None:
        return None
    if rule.keep:
        rows = [r for r in rows if rule.keep(r, who)]
    if rule.by:
        mine, other, key = rule.by
        there = {r.get(key) for r in kept.get(other, [])}
        rows = [r for r in rows if r.get(mine) in there]
    kept[table] = rows
    if rule.columns:
        rows = [{c: r[c] for c in rule.columns.split() if c in r} for r in rows]
    return rows


def hidden_spaces(data_dir: Path, me: str) -> frozenset[str]:
    """Threads that belong to one person who is not ``me``."""
    rows = _rows(data_dir / "crew.db", "bot_profiles", "space_id room") or []
    return frozenset(str(r["space_id"]) for r in rows if (r.get("room") or "") not in ("", COMPANY_ROOM, me))


def company_spaces(data_dir: Path) -> frozenset[str] | None:
    """Helper spaces of the open company, or None when this copy holds one company.

    Matches ``bots.BotStore.bots``: ``bot_profiles.company`` is empty or the open company.
    """
    if not companies.many_allowed():
        return None
    open_id = companies.current()
    rows = _rows(Path(data_dir) / "crew.db", "bot_profiles", "space_id company") or []
    return frozenset(str(r["space_id"]) for r in rows if (r.get("company") or "") in ("", open_id))


def _file_name(name: Any, fallback: str) -> str:
    said = _SAFE.sub("_", str(name or "")).strip(" .")[-80:]
    return said or fallback


def _cell(value: Any) -> Any:
    """A spreadsheet runs a cell that starts like a formula. A leading quote keeps it as words."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


class Zip:
    def __init__(self, target: Any) -> None:
        self.zip = zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, allowZip64=True)
        self.counts: dict[str, int] = {}
        self.files = 0
        self.covered = 0

    def table(self, name: str, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        clean = []
        for row in rows:
            done, found = secret_mask.mask_all({k: (None if isinstance(v, bytes) else v) for k, v in row.items()})
            self.covered += len(found)
            clean.append(done)
        self.counts[name] = len(clean)
        self.zip.writestr(f"{name}.json", json.dumps(clean, ensure_ascii=False, indent=1, default=str))
        heads = list(clean[0])
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(heads)
        for row in clean:
            writer.writerow([_cell(json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v) for v in (row.get(h) for h in heads)])
        self.zip.writestr(f"{name}.csv", "\ufeff" + out.getvalue())

    def bytes_(self, name: str, data: bytes) -> None:
        self.files += 1
        self.zip.writestr(name, data)

    def folder(self, root: Path, under: str) -> None:
        """A folder of original files. A link that leads elsewhere is not followed."""
        if not root.is_dir() or root.is_symlink():
            return
        for path in sorted(root.rglob("*")):
            if path.is_file() and not path.is_symlink() and root.resolve() in path.resolve().parents:
                self.one(path, f"{under}/{path.relative_to(root).as_posix()}")

    def one(self, path: Path, name: str) -> None:
        if path.is_file() and not path.is_symlink():
            self.files += 1
            self.zip.write(path, name)


def export_all(data_dir: Path, me: str, people: list[dict[str, Any]], target: Any) -> dict[str, Any]:
    """Everything ``me`` may see, into ``target``."""
    who = Who(
        me, hidden_spaces(data_dir, me), company_spaces(data_dir),
        companies.current() if companies.many_allowed() else None,
    )
    out = Zip(target)
    problems: list[str] = []
    kept: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for store, tables in STORES.items():
        kept[store] = {}
        short = store.removesuffix(".db").replace("/", "-")
        for name, rule in tables.items():
            try:
                rows = _filtered(store_path(data_dir, store), name, rule, who, kept[store])
            except sqlite3.Error:
                log.exception("export could not read %s %s", store, name)
                problems.append(f"{store} {name} could not be read and is not in this zip.")
                continue
            if rows is None:
                continue
            if rule.files:
                column, named = rule.files
                for n, row in enumerate(rows, 1):
                    data = row.get(column)
                    if isinstance(data, bytes) and data:
                        ending = ".eml" if store == "mail.db" else ""
                        out.bytes_(f"files/{short}/{n}-{_file_name(row.get(named), 'file')}{ending}", data)
            out.table(f"tables/{short}/{name}", rows)

    # -- files that live beside their records --
    own = own_folder(data_dir)
    for row in kept["docs.db"].get("files", []):
        out.one(own / "docs_files" / str(row["id"]), f"files/docs/{_file_name(row['id'], 'x')}-{_file_name(row.get('name'), 'file')}")
    for row in kept["outputs/outputs.db"].get("files", []):
        stem = f"{row['id']}.{row.get('kind')}"
        out.one(own / "outputs" / _file_name(stem, "file"), f"files/outputs/{_file_name(row['id'], 'x')}-{_file_name(row.get('name'), stem)}")
    for row in kept["meetings.db"].get("meetings", []):
        mid = _file_name(row["id"], "x")
        audio = data_dir / "meeting_audio"
        out.folder(audio / mid, f"files/meetings/{mid}")
        for path in sorted(audio.glob(f"{mid}.*")):
            out.one(path, f"files/meetings/{path.name}")
    seen: set[str] = set()
    for name in ("versions", "pictures"):
        for row in kept["apps/apps.db"].get(name, []):
            for sha in _HEX.findall(f"{row.get('sha', '')} {row.get('hash', '')} {row.get('body', '')}"):
                if sha not in seen:
                    seen.add(sha)
                    out.one(own / "apps" / "blobs" / sha[:2] / sha, f"files/pages/{sha}")
    for row in kept["computers.db"].get("files", []):
        out.one(data_dir / "computers" / str(int(row["job"])) / _file_name(row.get("name"), "file"), f"files/computers/{int(row['job'])}-{_file_name(row.get('name'), 'file')}")
    for space in kept["crew.db"].get("spaces", []):
        sid = str(space["id"])
        if sid in who.hidden or _SAFE.search(sid) or sid.startswith("."):
            continue
        for part in ("ws", "memory", "collections"):
            out.folder(data_dir / "spaces" / sid / part, f"files/helpers/{sid}/{part}")
    for part in ("imports", "drops"):
        out.folder(data_dir / part, f"files/{part}")
    for path in sorted((own / "skills").glob("*.md")):
        out.one(path, f"files/skills/{path.name}")

    out.table("people", [{k: p.get(k) for k in ("id", "name", "email", "role", "money", "activity", "two_step", "created", "removed")} for p in people])
    lines = [
        "Your data, as one zip.",
        f"Made {datetime.now(timezone.utc).isoformat(timespec='seconds')}.",
        "",
        "tables/   every record, as CSV (for a spreadsheet) and JSON (exact)",
        "files/    the original files",
        "people.*  who may sign in",
        "",
        "Not in here:",
        *[f"- {why}" for why in LEFT_OUT.values()],
        "- what another person keeps to themselves: their own chats with Netie and the things marked only for them",
        "- copies in backups made outside this app",
        "",
        f"Passwords, keys and card numbers found inside the records were covered: {out.covered}. Original files are exactly as they were.",
        *problems,
    ]
    out.zip.writestr("README.txt", "\n".join(lines) + "\n")
    out.zip.close()
    return {"tables": out.counts, "files": out.files, "problems": problems}


# -- one person ---------------------------------------------------------------

#: What belongs to one person alone and goes when they go: (store, table, where, what the page calls it).
#: ``?`` is the person's id.
THEIRS: list[tuple[str, str, str, str]] = [
    ("netie.db", "said", "person_id = ? AND room = 'private'", "lines said in their private thread"),
    ("netie.db", "known", "private_to = ?", "facts remembered only for them"),
    ("netie.db", "answers", "card_id IN (SELECT id FROM cards WHERE private_to = ?)", "answers on cards only for them"),
    ("netie.db", "cards", "private_to = ?", "cards only for them"),
    ("calendar.db", "events", "private = 1 AND owner = ?", "private calendar entries"),
    ("outputs/outputs.db", "files", "private_to = ?", "made files only for them"),
    ("outputs/films/films.db", "films", "private_to = ?", "films only for them"),
    ("meetings.db", "made", "meeting IN (SELECT id FROM meetings WHERE owner = ? AND shared = 0)", "to-dos of their own meetings"),
    ("meetings.db", "parts", "meeting IN (SELECT id FROM meetings WHERE owner = ? AND shared = 0)", "pieces of their own recordings"),
    ("meetings.db", "meetings", "owner = ? AND shared = 0", "meetings they did not share"),
    ("flows.db", "versions", "flow_id IN (SELECT id FROM flows WHERE owner = ? AND COALESCE(kept, 0) = 0)", "drafts of their own flows"),
    ("flows.db", "flows", "owner = ? AND COALESCE(kept, 0) = 0", "flows they did not keep for everyone"),
    ("apps/apps.db", "versions", "app IN (SELECT id FROM apps WHERE owner = ? AND audience != 'company')", "versions of their own pages"),
    ("apps/apps.db", "steps", "app IN (SELECT id FROM apps WHERE owner = ? AND audience != 'company')", "steps of their own pages"),
    ("apps/apps.db", "apps", "owner = ? AND audience != 'company'", "pages they did not share with the company"),
    ("past.db", "docs", "owner = ? AND shared = 0", "past work they did not share"),
    ("day.db", "three", "person = ?", "their three tasks for each day"),
    ("push.db", "phones", "person = ?", "their phones that get a message"),
    ("push.db", "ways", "person = ?", "when their phones may ring"),
    ("push.db", "told", "person = ?", "what their phones rang for"),
    ("skills.db", "skills", "owner = ?", "skills only for them"),
    ("web.db", "outs", "owner = ?", "what was sent online for them"),
    ("web.db", "asks", "owner = ?", "their online questions"),
    ("web.db", "jobs", "owner = ?", "their research jobs"),
    ("web.db", "page_who", "owner = ?", "their link to pages read online"),
    *[("jobs.db", t, "job IN (SELECT id FROM jobs WHERE private_to = ?)", f"{t} of their private jobs") for t in ("steps", "tries", "notes")],
    ("jobs.db", "jobs", "private_to = ?", "jobs out of their private threads"),
    ("laptop.db", "jobs", "owner = ?", "jobs on their own computer"),
    ("laptop.db", "codes", "owner = ?", "codes to add their computer"),
    ("laptop.db", "laptops", "owner = ?", "their own computers"),
    ("tables.db", "notes", "person = ?", "notices sent to them"),
    ("north.db", "said", "star = ?", "what they said for their own page of goals"),
    ("north.db", "versions", "star = ?", "their own page of goals"),
    ("north.db", "drafts", "star = ?", "drafts of it"),
    ("north.db", "weeks", "star = ?", "its weeks"),
]

#: In a private thread's space, every table that holds something of it: (store, table, column).
IN_A_SPACE = [
    ("questions.db", "questions", "space_id"),
    *[("crew.db", t, "space_id") for t in ("messages", "run_steps", "runs", "confirms", "compactions", "agents", "bot_routines", "bot_good", "bot_profiles")],
    ("crew.db", "spaces", "id"),
]


def own_spaces(data_dir: Path, person_id: str) -> list[str]:
    rows = _rows(data_dir / "crew.db", "bot_profiles", "space_id room") or []
    return [str(r["space_id"]) for r in rows if r.get("room") == person_id]


def _count(data_dir: Path, store: str, table: str, where: str, values: Iterable[Any]) -> int:
    path = store_path(data_dir, store)
    if not path.is_file():
        return 0
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=20)
    try:
        return int(db.execute(f'SELECT COUNT(*) FROM "{table}" WHERE {where}', tuple(values)).fetchone()[0])  # noqa: S608
    except sqlite3.OperationalError:  # the table is made when it is first used
        return 0
    finally:
        db.close()


#: (store, table, label, columns that carry a person's name or id)
NAMED_IN = [
    *[("company.db", t, f"{t} they own or made", ("owner", "created_by")) for t in ("accounts", "people", "deals", "tasks", "projects", "notes")],
    ("company.db", "history", "lines of record history under their name", ("who",)),
    ("activity.db", "lines", "lines in the activity log under their name", ("who",)),
    ("docs.db", "docs", "documents they made", ("made_by",)),
    ("tables.db", "tables", "tables they made", ("made_by",)),
]


def _stays(data_dir: Path, person_id: str, name: str) -> list[tuple[str, str, str, int]]:
    out = []
    for store, table, label, columns in NAMED_IN:
        where = " OR ".join(f'"{c}" IN (?, ?)' for c in columns)
        count = _count(data_dir, store, table, where, [v for _ in columns for v in (name, person_id)])
        if count:
            out.append((store, table, label, count))
    return out


def preview(data_dir: Path, person: dict[str, Any], others: list[dict[str, Any]]) -> dict[str, Any]:
    """What goes and what stays, before anything is done."""
    person_id, name = str(person["id"]), str(person["name"])
    goes = [{"what": "their account, name, email, password, 2-step and every sign-in", "count": 1}]
    threads = own_spaces(data_dir, person_id)
    said = sum(_count(data_dir, "crew.db", "messages", "space_id = ?", [s]) for s in threads)
    if threads:
        goes.append({"what": "their private chat threads, with every message in them", "count": len(threads), "messages": said})
    for store, table, where, label in THEIRS:
        count = _count(data_dir, store, table, where, [person_id])
        if count:
            goes.append({"what": label, "count": count})
    stays = [{"what": label, "count": count, "why": "the activity log cannot be edited: each line is chained to the one before" if store == "activity.db"
              else "it is the company's record, and others work from it"} for store, _, label, count in _stays(data_dir, person_id, name)]
    stays.append({"what": "their name where they wrote it or were named in shared chats, documents and files", "count": None, "why": "shared work belongs to the company"})
    stays.append({"what": "copies in backups made before today", "count": None, "why": "this app does not reach into your backups"})
    notes = []
    if any(o["id"] != person_id and str(o["name"]).casefold() == name.casefold() for o in others):
        notes.append("Somebody else has the same name, so the counts of records under that name include both.")
    return {"id": person_id, "name": name, "goes": goes, "stays": stays, "notes": notes}


def _delete(data_dir: Path, store: str, table: str, where: str, values: Iterable[Any]) -> int:
    path = store_path(data_dir, store)
    if not path.is_file():
        return 0
    db = sqlite3.connect(path, timeout=20)
    try:
        db.execute("PRAGMA secure_delete = ON")  # the words are overwritten, not only let go
        with db:
            return db.execute(f'DELETE FROM "{table}" WHERE {where}', tuple(values)).rowcount  # noqa: S608
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc) or "no such column" in str(exc):
            return 0
        raise
    finally:
        db.close()


def _unindex(data_dir: Path, person_id: str) -> None:
    """Take out of the one search what only this person could find."""
    only = "n IN (SELECT n FROM may WHERE who = ?) AND n NOT IN (SELECT n FROM may WHERE who != ?)"
    ids = (person_id, person_id)
    for table, where in (("words", only.replace("n IN", "rowid IN", 1).replace("n NOT IN", "rowid NOT IN")), ("named", only), ("items", only)):
        _delete(data_dir, "find.db", table, where, ids)
    _delete(data_dir, "find.db", "may", "who = ?", (person_id,))


def _scrub(path: Path) -> bool:
    """Rewrite a store so that what was deleted is not left in its free pages or its journal. False when it was busy."""
    if not path.is_file():
        return True
    db = sqlite3.connect(path, timeout=20, isolation_level=None)
    try:
        if path.name == "find.db":
            db.execute("INSERT INTO words (words) VALUES ('optimize')")
        db.execute("VACUUM")
        row = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        return not row or row[0] == 0
    except sqlite3.OperationalError:
        log.warning("could not rewrite %s after a delete", path.name, exc_info=True)
        return False
    finally:
        db.close()


def erase(data_dir: Path, store: signin.SigninStore, person_id: str) -> str:
    """Delete what is theirs alone, then take the name and address off the account. Their old name."""
    name = store.forget(person_id)  # first: it refuses the last owner, and signs them out so nothing new is made
    if (work := jobs.current()) is not None:
        work.person_gone(person_id)
    threads = own_spaces(data_dir, person_id)
    own = own_folder(data_dir)
    files = [own / "outputs" / f"{r['id']}.{r['kind']}" for r in (_rows(store_path(data_dir, "outputs/outputs.db"), "files", "") or []) if r.get("private_to") == person_id]
    meetings = [str(r["id"]) for r in (_rows(store_path(data_dir, "meetings.db"), "meetings", "") or []) if r.get("owner") == person_id and not r.get("shared")]
    _unindex(data_dir, person_id)
    for db_name, table, where, _ in THEIRS:
        _delete(data_dir, db_name, table, where, [person_id])
    for thread in threads:
        for db_name, table, column in IN_A_SPACE:
            _delete(data_dir, db_name, table, f'"{column}" = ?', [thread])
        if not _SAFE.search(thread) and not thread.startswith("."):
            shutil.rmtree(data_dir / "spaces" / thread, ignore_errors=True)
    for path in files:
        path.unlink(missing_ok=True)
    for mid in meetings:
        if _SAFE.search(mid) or mid.startswith("."):
            continue
        shutil.rmtree(data_dir / "meeting_audio" / mid, ignore_errors=True)
        for path in (data_dir / "meeting_audio").glob(f"{mid}.*"):
            path.unlink(missing_ok=True)
    for db_name in sorted({"signin.db", "find.db", *(t[0] for t in THEIRS), *(t[0] for t in IN_A_SPACE)}):
        _scrub(store_path(data_dir, db_name))
    return name


def export_person(data_dir: Path, person: dict[str, Any], me: str, target: Any) -> None:
    """One person's account, the records under their name, and (only for themself) what is theirs alone."""
    person_id, name = str(person["id"]), str(person["name"])
    out = Zip(target)
    out.table("account", [{k: person.get(k) for k in ("id", "name", "email", "role", "money", "activity", "two_step", "created", "removed")}])
    for store, table, _, columns in NAMED_IN:
        rows = _rows(store_path(data_dir, store), table, "") or []
        out.table(f"records/{table}" if store != "activity.db" else "activity", [r for r in rows if any(r.get(c) in (name, person_id) for c in columns)])
    if person_id == me:
        threads = set(own_spaces(data_dir, person_id))
        out.table("private/chat", [r for r in (_rows(store_path(data_dir, "crew.db"), "messages", "") or []) if r.get("space_id") in threads])
        for n, (store, table, where, _) in enumerate(THEIRS):
            path = store_path(data_dir, store)
            if store == "laptop.db" or not path.is_file():  # laptop rows hold the key of the link
                continue
            db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=20)
            db.row_factory = sqlite3.Row
            try:
                rows = [dict(r) for r in db.execute(f'SELECT * FROM "{table}" WHERE {where}', (person_id,))]  # noqa: S608
                out.table(f"private/{n:02d}-{store.removesuffix('.db').replace('/', '-')}-{table}", rows)
            except sqlite3.OperationalError:
                pass
            finally:
                db.close()
    note = "Their own chats with Netie and the things only for them are included." if person_id == me else (
        "Their own chats with Netie and the things only for them are NOT in this zip: nobody else may read them, the owner included."
        " They can ask for their own copy only as an owner: a member cannot make this export yet."
    )
    out.zip.writestr("README.txt", f"What this app holds on {name}.\n{note}\nRecords are found by the name written on them.\n")
    out.zip.close()


# -- the page -----------------------------------------------------------------


def _size(path: Path) -> int:
    total = 0
    for root, _, files in os.walk(path):
        for file in files:
            try:
                total += os.lstat(os.path.join(root, file)).st_size
            except OSError:
                pass
    return total


#: What a model is sent, read from the code that calls it. One line each.
SENT = [
    ("Chats with a helper or Netie", "what you type, the earlier messages of that thread, the names of the helpers, the facts and skills the helper was given"),
    ("What a helper looks up while it works", "company records, money figures, table rows, documents and files that it reads are sent back to the model as the answer of the lookup"),
    ("Drafting a mail", "the sender, the subject and up to the first 2,000 characters of the mail, with the customer's record"),
    ("Meeting minutes", "the whole transcript"),
    ("Past work and company goals", "passages of the documents you brought in"),
    ("Pages you describe, work you draw, films, stock questions", "your words, and the names and rows that the request is about"),
]

_OTHERS = [
    ("CREW_DMS_URL", "Business data service", "files you load and questions about your figures"),
    ("CREW_DECK_URL", "Slide maker", "the content of a deck"),
    ("CREW_CONVERT_URL", "Document converter", "the document to convert"),
    ("CREW_SEARCH_URL", "Web search", "the words searched for"),
]


def _local(address: str) -> bool:
    host = (urlparse(address).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")


def where_it_goes(data_dir: Path | None = None) -> dict[str, Any]:
    """The AI provider and the other services, as this copy is set up. No key and no full address is told."""
    from CortexOS.crew import phone_push

    active = config.active_provider()
    ai: dict[str, Any] = {"provider": None, "sent": [{"when": w, "what": t} for w, t in SENT]}
    if active:
        local = active.source == "ollama" or bool(active.api_base and _local(active.api_base))
        ai["provider"] = {
            "name": active.label, "model": active.model, "on_this_machine": local,
            "host": (urlparse(active.api_base).hostname or "") if active.api_base else "",
        }
    ai["covered"] = bots.customer_mode()
    services = []
    if active and (second := jobs_check.other_model(active.model)):
        services.append({"name": f"A second AI, {second}", "what": "checks the work of a job: what a helper made, and the files it rests on", "host": "", "on_this_machine": False})
    for setting, label, what in _OTHERS:
        address = os.environ.get(setting, "").strip()
        if address:
            services.append({"name": label, "what": what, "host": urlparse(address).hostname or "", "on_this_machine": _local(address)})
    for setting, label in (("BRAVE_API_KEY", "Brave search"), ("TAVILY_API_KEY", "Tavily search")):
        if os.environ.get(setting, "").strip():
            services.append({"name": label, "what": "the words searched for", "host": "", "on_this_machine": False})
    services.append({"name": "Web pages a helper reads", "what": "the address asked for, like any browser", "host": "", "on_this_machine": False})
    services.append({"name": "Mail and online services you connect", "what": "your sign-in to them, the mail you send, and what is read from them", "host": "", "on_this_machine": False})
    if makers := phone_push.services(data_dir) if data_dir else []:
        services.append({"name": f"Phone messages, through {' and '.join(makers)}", "what": "that something waits for somebody, at the moment it does. No words, no names, no figures", "host": "", "on_this_machine": False})
    return {"ai": ai, "services": services}


def kept_for() -> list[dict[str, str]]:
    """The clean-ups that the code really does. There is nothing to set."""
    return [
        {"what": "Being signed in", "how_long": f"{signin.SESSION_S // 86400} days at most, {signin.IDLE_S // 86400} days without use"},
        {"what": "Jobs done on a person's own computer", "how_long": f"{laptop.KEEP_DAYS} days"},
        {"what": "Files a helper's computer made", "how_long": f"{computers.KEEP_DAYS} days"},
        {"what": "The step list and questions of a helper's computer", "how_long": "180 days"},
        {"what": "Web pages that nothing refers to", "how_long": f"{web_store.KEEP_DAYS} days"},
        {"what": "Everything else", "how_long": "until somebody deletes it"},
    ]


NOT_THERE = [
    "Single sign-on (SSO) with Google, Microsoft or another directory.",
    "Encryption of the files on the disk. Use full-disk encryption on the computer that keeps them.",
    "Automatic deletion after a time you choose.",
    "Automatic backups made by this app.",
    "A way for a member to export their own data without the owner.",
    "A QR code for setting up 2-step sign-in: the key is typed or opened as a link.",
]


def who_sees(people: list[dict[str, Any]]) -> dict[str, Any]:
    roles = [
        {"role": "Owner", "sees": "everything shared, money, the activity log, and this page. Not other people's own chats with Netie."},
        {"role": "Member", "sees": "shared work, and by default money and the activity log. The owner can switch either off."},
        {"role": "Viewer", "sees": "shared work, read only. No money and no activity log unless the owner switches them on."},
    ]
    listed = []
    for p in people:
        if p.get("removed"):
            continue
        rights = signin.rights(p["role"], p.get("money"), p.get("activity"))
        listed.append({"name": p["name"], "role": p["role"], "money": bool(rights[0]), "activity": bool(rights[1]), "two_step": bool(p.get("two_step"))})
    return {"roles": roles, "people": listed, "machine": "Whoever can open the computer or server that keeps the files can read them all."}


def summary(data_dir: Path, people: list[dict[str, Any]]) -> dict[str, Any]:
    free = shutil.disk_usage(data_dir).free
    return {
        "where": {"folder": str(data_dir.resolve()), "bytes": _size(data_dir), "free_bytes": free, "server": os.uname().nodename if hasattr(os, "uname") else ""},
        **where_it_goes(data_dir),
        "who": who_sees(people),
        "kept": kept_for(),
        "not_there": NOT_THERE,
        "left_out": list(LEFT_OUT.values()),
        "people": [{"id": p["id"], "name": p["name"], "email": p.get("email") or "", "role": p["role"], "removed": bool(p.get("removed"))} for p in people],
        "me": "" if not signin.enabled() else getattr(signin.current(), "id", ""),
        "alone": ALONE,
    }
