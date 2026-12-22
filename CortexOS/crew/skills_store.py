"""Skills: one page that says how a job is done here, who may use it, and how it went.

A skill is words, never a right. ``fit_specs``, ``fit_prompt`` and ``run_tool`` are the only ways a helper meets one:
it sees one line for each skill that is on for it (``skill_index.SkillIndex.granted``) and opens the page when it uses
it. No tool of its own is added, no approval is lifted and no switch is read from a page.

The words live in ``skills.db`` with every version. The page as it is now also lies on the disk as a ``SKILL.md`` in
the open Agent Skills format, in a folder of its own that nothing runs from. Only that one file is ever written there:
text files beside a skill stay in the database, and scripts are never taken in at all.

A skill belongs to the company, or to one person. A person's own is found, opened and used by that person alone, in
their private threads with Netie.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import tempfile
import threading
import uuid
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from CortexOS.crew import activity, bots, companies, secret_mask, skill_index
from CortexOS.crew.skills_text import (
    FILE_KINDS,
    KEYS,
    LESSON,
    LISTS,
    SAID,
    SkillError,
    blanks,
    for_helper,
    line,
    odd_lines,
    plain,
    skill_md,
    slug_of,
    tidy,
)

log = logging.getLogger(__name__)

FOLDER = "company_skills"  # not "skills": that folder is Netie's own and is read into other prompts
NETIE = "netie"  # stands for Netie in the list of who has a skill
USE, FIND, SUGGEST, CHECK = "skill_use", "skill_find", "skill_suggest", "skill_check"
TOOL_NAMES = frozenset({USE, FIND, SUGGEST, CHECK})
MAX_SKILLS = 1000
MAX_VERSIONS = 200
MAX_EXAMPLES = 8
MAX_EXAMPLE_CHARS = 60_000
NOT_TRIED: dict[str, Any] = {"state": "never", "good": None, "at": None}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS skills (
    id TEXT PRIMARY KEY, slug TEXT NOT NULL, owner TEXT NOT NULL DEFAULT '', version INTEGER NOT NULL, parts TEXT NOT NULL,
    made_from TEXT NOT NULL, kind TEXT NOT NULL DEFAULT '', made_at TEXT NOT NULL, made_by TEXT NOT NULL, changed_at TEXT NOT NULL, changed_by TEXT NOT NULL, gone_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS skills_slug ON skills (owner, slug) WHERE gone_at IS NULL;
CREATE TABLE IF NOT EXISTS versions (
    skill_id TEXT NOT NULL, version INTEGER NOT NULL, parts TEXT NOT NULL, at TEXT NOT NULL, by TEXT NOT NULL, why TEXT NOT NULL, PRIMARY KEY (skill_id, version)
);
CREATE TABLE IF NOT EXISTS on_for (skill_id TEXT NOT NULL, who TEXT NOT NULL, at TEXT NOT NULL, by TEXT NOT NULL, PRIMARY KEY (skill_id, who));
CREATE INDEX IF NOT EXISTS on_for_who ON on_for (who);
CREATE TABLE IF NOT EXISTS examples (
    id TEXT PRIMARY KEY, skill_id TEXT NOT NULL, title TEXT NOT NULL, ask TEXT NOT NULL, files TEXT NOT NULL, expect TEXT NOT NULL DEFAULT '{}', job TEXT NOT NULL DEFAULT '', at TEXT NOT NULL, by TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS examples_skill ON examples (skill_id);
CREATE TABLE IF NOT EXISTS tries (
    id TEXT PRIMARY KEY, skill_id TEXT NOT NULL, version INTEGER NOT NULL, proposal TEXT NOT NULL DEFAULT '', example_id TEXT NOT NULL, pair TEXT NOT NULL, helper TEXT NOT NULL,
    at TEXT NOT NULL, by TEXT NOT NULL, state TEXT NOT NULL, result TEXT NOT NULL DEFAULT '{}', thumb INTEGER
);
CREATE INDEX IF NOT EXISTS tries_skill ON tries (skill_id, at);
CREATE TABLE IF NOT EXISTS uses (
    id TEXT PRIMARY KEY, skill_id TEXT NOT NULL, version INTEGER NOT NULL, space_id TEXT NOT NULL, after_seq INTEGER NOT NULL, at TEXT NOT NULL, helper TEXT NOT NULL,
    verdict TEXT NOT NULL DEFAULT '', by TEXT NOT NULL DEFAULT '', looked TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS uses_space ON uses (space_id, after_seq);
CREATE INDEX IF NOT EXISTS uses_skill ON uses (skill_id);
CREATE TABLE IF NOT EXISTS proposals (
    id TEXT PRIMARY KEY, skill_id TEXT NOT NULL, base INTEGER NOT NULL, parts TEXT NOT NULL, why TEXT NOT NULL, by TEXT NOT NULL, only_for TEXT NOT NULL DEFAULT '', example TEXT NOT NULL DEFAULT '', at TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'waiting', ended_by TEXT NOT NULL DEFAULT '', ended_at TEXT
);
CREATE INDEX IF NOT EXISTS proposals_skill ON proposals (skill_id, state);
CREATE TABLE IF NOT EXISTS offers (space_id TEXT NOT NULL, kind TEXT NOT NULL, message_id TEXT NOT NULL, state TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (space_id, kind));
"""


class SkillStore:
    """The skills of one company, in its own folder."""

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path, self.root = self.folder / "skills.db", self.folder / FOLDER
        self.lock = threading.RLock()
        self._seen: dict[tuple[str, str], list[tuple[str, skill_index.SkillIndex]]] = {}  # what is on for whom, until the next change
        with self.db() as db:
            db.executescript(_SCHEMA)
        with self.db(write=True) as db:  # a try that ran when the server stopped did not end
            db.execute("UPDATE tries SET state = 'broken' WHERE state = 'running'")
            rows = db.execute("SELECT * FROM skills WHERE gone_at IS NULL").fetchall()
        for row in rows:
            self._put_file(dict(row))

    @contextmanager
    def db(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        """One change, all of it or none."""
        with self.lock:
            db = sqlite3.connect(self.path, timeout=20, isolation_level=None)
            db.row_factory = sqlite3.Row
            try:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
                if db.in_transaction:
                    db.execute("COMMIT")
                if write:
                    self._seen = {}
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
            finally:
                db.close()

    # -- the file beside it

    def shelf(self, owner: str) -> Path:
        """The folder of the company's skills, or of one person's own. Two people's skills never lie together."""
        return self.root / ("company" if not owner else "own-" + hashlib.sha256(owner.encode()).hexdigest()[:20])

    def _put_file(self, row: Mapping[str, Any]) -> None:
        """The page as it is now. ``skills.db`` counts: a file that is gone or was changed is written again."""
        home = self.shelf(row["owner"]) / row["slug"]
        path, text = home / "SKILL.md", skill_md(row["slug"], json.loads(row["parts"]), row["version"])
        try:
            if home.resolve() != self.shelf(row["owner"]).resolve() / row["slug"] or path.is_symlink():
                raise OSError("the place of the skill is a link")
            if path.is_file() and path.read_text(encoding="utf-8", errors="replace") == text:
                return
            home.mkdir(parents=True, exist_ok=True)
            fd, part = tempfile.mkstemp(dir=self.folder, prefix="skill-")
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
                    out.write(text)
                os.replace(part, path)  # mkstemp made it readable by this account only, and never as a program
            except OSError:
                Path(part).unlink(missing_ok=True)
                raise
        except OSError as exc:
            raise SkillError("The skill could not be written to the disk. Nothing was changed.", 507) from exc

    def _drop_file(self, row: Mapping[str, Any]) -> None:
        path = self.shelf(row["owner"]) / row["slug"] / "SKILL.md"
        try:
            path.unlink(missing_ok=True)
            path.parent.rmdir()
        except OSError:
            log.warning("the folder of a skill that was put away is still there")

    # -- reading

    def rows(self, sql: str, args: Sequence[Any] = ()) -> list[dict[str, Any]]:
        with self.db() as db:
            return [dict(r) for r in db.execute(sql, args)]

    @staticmethod
    def _row(db: sqlite3.Connection, skill_id: Any, me: str, *, gone: bool = False) -> dict[str, Any]:
        row = db.execute("SELECT * FROM skills WHERE id = ?", (str(skill_id),)).fetchone()
        if row is None or row["owner"] not in {"", me} or (row["gone_at"] and not gone):
            raise SkillError("There is no skill with that address.", 404)
        return dict(row)

    def get(self, skill_id: Any, me: str, *, gone: bool = False) -> dict[str, Any]:
        with self.db() as db:
            row = self._row(db, skill_id, me, gone=gone)
        return {**row, "parts": json.loads(row["parts"])}

    def at_version(self, skill_id: str, version: int) -> dict[str, Any] | None:
        found = self.rows("SELECT parts FROM versions WHERE skill_id = ? AND version = ?", (skill_id, version))
        return json.loads(found[0]["parts"]) if found else None

    def listing(self, me: str, spaces: Iterable[str]) -> list[dict[str, Any]]:
        """Every skill this person may see, with who has it, how it was tried and how often it worked."""
        known = set(spaces) | {NETIE}
        rows = self.rows("SELECT * FROM skills WHERE owner IN ('', ?) AND gone_at IS NULL", (me,))
        on: dict[str, list[str]] = {}
        for r in self.rows("SELECT skill_id, who FROM on_for ORDER BY at, rowid"):
            if r["who"] in known:
                on.setdefault(r["skill_id"], []).append(r["who"])
        tally = {r["skill_id"]: r for r in self.rows("SELECT skill_id, SUM(verdict = 'worked') AS worked, SUM(verdict = 'corrected') AS corrected, COUNT(*) AS used, MAX(at) AS last FROM uses GROUP BY skill_id")}
        tried = self._tried()
        waits = {r["skill_id"] for r in self.rows("SELECT DISTINCT skill_id FROM proposals WHERE state = 'waiting' AND only_for IN ('', ?)", (me,))}
        out = []
        for r in rows:
            parts, t = json.loads(r["parts"]), tally.get(r["id"])
            out.append({
                "id": r["id"], "slug": r["slug"], "title": parts["title"], "what": parts["what"], "mine": bool(r["owner"]), "version": r["version"], "changed_at": r["changed_at"], "changed_by": r["changed_by"],
                "on": on.get(r["id"], []), "tried": tried.get(r["id"], NOT_TRIED), "worked": int(t["worked"] or 0) if t else 0, "corrected": int(t["corrected"] or 0) if t else 0, "used": int(t["used"]) if t else 0,
                "last_used": t["last"] if t else None, "proposal": r["id"] in waits,
            })  # fmt: skip
        out.sort(key=lambda s: (not s["on"], -s["used"], s["title"].casefold()))  # what is used most comes first
        return out

    def _tried(self) -> dict[str, dict[str, Any]]:
        """For each skill: was the page as it is now ever tried, and what did a person say."""
        out: dict[str, dict[str, Any]] = {}
        for r in self.rows("SELECT t.skill_id, t.version, t.thumb, t.at, s.version AS now FROM tries t JOIN skills s ON s.id = t.skill_id WHERE t.state = 'done' AND t.proposal = '' ORDER BY t.at, t.rowid"):
            sid, had = r["skill_id"], out.get(r["skill_id"])
            if r["version"] == r["now"]:
                good = bool(r["thumb"]) if r["thumb"] is not None else had["good"] if had and had["state"] == "tried" else None
                out[sid] = {"state": "tried", "good": good, "at": r["at"]}
            elif had is None:
                out[sid] = {"state": "changed", "good": None, "at": r["at"]}
        return out

    def full(self, skill_id: Any, me: str, spaces: Iterable[str]) -> dict[str, Any]:
        """One skill with everything its page shows."""
        row = self.get(skill_id, me)
        known = set(spaces) | {NETIE}
        uses = self.rows("SELECT verdict, version, at, helper, looked FROM uses WHERE skill_id = ? ORDER BY at DESC, rowid DESC LIMIT 200", (row["id"],))
        waiting = self.rows("SELECT id, base, parts, why, by, at, example FROM proposals WHERE skill_id = ? AND state = 'waiting' AND only_for IN ('', ?) ORDER BY at, rowid", (row["id"], me))
        return {
            **{k: row[k] for k in ("id", "slug", "version", "made_from", "made_at", "made_by", "changed_at", "changed_by", "parts")}, "mine": bool(row["owner"]),
            "blanks": blanks(row["parts"]), "odd": odd_lines(row["parts"]), "tried": self._tried().get(row["id"], NOT_TRIED),
            "on": [r["who"] for r in self.rows("SELECT who FROM on_for WHERE skill_id = ? ORDER BY at, rowid", (row["id"],)) if r["who"] in known],
            "versions": self.rows("SELECT version, at, by, why FROM versions WHERE skill_id = ? ORDER BY version DESC LIMIT 60", (row["id"],)), "examples": self.examples(row["id"]), "tries": self.last_tries(row["id"]),
            "worked": sum(u["verdict"] == "worked" for u in uses), "corrected": sum(u["verdict"] == "corrected" for u in uses), "used": len(uses), "marks": [u["verdict"] for u in reversed(uses) if u["verdict"]][-60:],
            "proposals": [{**p, "parts": json.loads(p["parts"]), "example": json.loads(p["example"] or "null")} for p in waiting],
        }  # fmt: skip

    # -- writing

    @staticmethod
    def told(who: str, action: str, title: str, owner: str, **detail: Any) -> None:
        """One line in Activity. Of a person's own skill only that something happened, never what."""
        try:
            activity.record(who, action if not owner else "worked on a skill of their own", title if not owner else "a private skill", "ok", {} if owner else detail)
        except (activity.ActivityError, sqlite3.Error):
            log.exception("skills: the activity line could not be written")

    @staticmethod
    def _free_slug(db: sqlite3.Connection, owner: str, title: str) -> str:
        """Free among the company's and this person's own, so that ``/quotation`` means one of them for everybody."""
        base, n = slug_of(title), 2
        slug, taken = base, {r[0] for r in db.execute("SELECT slug FROM skills WHERE gone_at IS NULL AND owner IN ('', ?)", (owner,))}
        while slug in taken:
            slug, n = f"{base[:44]}-{n}", n + 1
        return slug

    def _keep(self, db: sqlite3.Connection, row: dict[str, Any], parts: Mapping[str, Any], who: str, why: str) -> dict[str, Any]:
        """The next version. The file is written inside the change, so both are new or both are old."""
        at, version, said = activity.now(), int(row["version"]) + 1, json.dumps(parts, ensure_ascii=False)
        db.execute("UPDATE skills SET version = ?, parts = ?, changed_at = ?, changed_by = ? WHERE id = ?", (version, said, at, who, row["id"]))
        db.execute("INSERT INTO versions VALUES (?, ?, ?, ?, ?, ?)", (row["id"], version, said, at, who, why))
        db.execute("DELETE FROM versions WHERE skill_id = ? AND version <= ?", (row["id"], version - MAX_VERSIONS))
        new = {**row, "version": version, "parts": said}
        self._put_file(new)
        return new

    def new(self, given: Mapping[str, Any], who: str, *, owner: str = "", made_from: str = "sentence", kind: str = "", examples: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
        """A new skill. It is on for nobody: only a person switches one on."""
        parts = tidy(given)
        with self.db(write=True) as db:
            if db.execute("SELECT COUNT(*) FROM skills WHERE gone_at IS NULL").fetchone()[0] >= MAX_SKILLS:
                raise SkillError(f"There are {MAX_SKILLS} skills already. Put some away first.", 409)
            at, sid = activity.now(), uuid.uuid4().hex[:12]
            row = {"id": sid, "slug": self._free_slug(db, owner, parts["title"]), "owner": owner, "version": 0}
            db.execute(
                "INSERT INTO skills (id, slug, owner, version, parts, made_from, kind, made_at, made_by, changed_at, changed_by) VALUES (?, ?, ?, 0, '{}', ?, ?, ?, ?, ?, ?)",
                (sid, row["slug"], owner, made_from, kind, at, who, at, who),
            )
            for one in [e for e in examples if isinstance(e, Mapping)][:MAX_EXAMPLES]:
                self._add_example(db, sid, one, who)
            self._keep(db, row, parts, who, "Made")
        self.told(who, "made a skill", parts["title"], owner, made_from=made_from)
        return self.get(sid, owner)

    def change(self, skill_id: Any, version: Any, given: Mapping[str, Any], who: str, me: str, *, why: str = "") -> tuple[dict[str, Any], list[str]]:
        """``(the skill, the parts somebody else changed meanwhile)``. Two people on different parts both keep their words.

        On the same part the second one is refused with what is there now, and nothing is written.
        """
        if not isinstance(version, int) or isinstance(version, bool):
            raise SkillError("Say which version you changed.")
        with self.db(write=True) as db:
            row = self._row(db, skill_id, me)
            now = json.loads(row["parts"])
            asked = {k: given[k] for k in KEYS if k in given}
            others: list[str] = []
            if version != row["version"]:
                old = db.execute("SELECT parts FROM versions WHERE skill_id = ? AND version = ?", (row["id"], version)).fetchone()
                if old is None:
                    raise SkillError("That version is not there any more. Load the page again.", 409)
                was = json.loads(old["parts"])
                asked = {k: v for k, v in tidy({**was, **asked}).items() if v != was.get(k)}
                others = [k for k in now if now[k] != was.get(k)]
                clash = [k for k in asked if k in others and asked[k] != now[k]]
                if clash:
                    words = " and ".join(SAID[k] for k in clash[:3])
                    raise SkillError(f"{row['changed_by']} changed {words} while you had it open. Nothing of yours was saved yet.", 409, {"clash": clash, "now": now, "version": row["version"], "by": row["changed_by"]})
            parts = tidy({**now, **asked})
            if parts == now:
                return {**row, "parts": now}, others
            changed = [k for k in parts if parts[k] != now.get(k)]
            new = self._keep(db, row, parts, who, why or "Changed " + ", ".join(SAID[k] for k in changed[:4]))
        self.told(who, "changed a skill", parts["title"], row["owner"], version=new["version"])
        return {**new, "parts": parts}, others

    def back(self, skill_id: Any, version: int, seen: Any, who: str, me: str) -> dict[str, Any]:
        """An older page comes back as the newest version, so this too can be undone. ``seen`` is the version on the screen."""
        with self.db(write=True) as db:
            row = self._row(db, skill_id, me)
            if seen != row["version"]:
                raise SkillError("Somebody changed this skill since you opened it. Look at it first.", 409, {"version": row["version"]})
            old = db.execute("SELECT parts FROM versions WHERE skill_id = ? AND version = ?", (row["id"], version)).fetchone()
            if old is None or version == row["version"]:
                raise SkillError("There is no older version to put back.", 409)
            parts = json.loads(old["parts"])
            new = self._keep(db, row, parts, who, f"Put version {version} back")
        self.told(who, "put an older skill back", parts["title"], row["owner"], version=new["version"])
        return {**new, "parts": parts}

    def before(self, skill_id: str, version: int, parts: Mapping[str, Any]) -> int:
        """The newest older version that says something else, or 0."""
        older = self.rows("SELECT version, parts FROM versions WHERE skill_id = ? AND version < ? ORDER BY version DESC", (skill_id, version))
        return next((int(o["version"]) for o in older if json.loads(o["parts"]) != parts), 0)

    def undo(self, skill_id: Any, seen: Any, who: str, me: str) -> dict[str, Any]:
        """The page before this one. Pressed again, the newer one comes back."""
        row = self.get(skill_id, me)
        return self.back(skill_id, self.before(row["id"], row["version"], row["parts"]), seen, who, me)

    def put_away(self, skill_id: Any, who: str, me: str) -> None:
        with self.db(write=True) as db:
            row = self._row(db, skill_id, me)
            db.execute("UPDATE skills SET gone_at = ? WHERE id = ?", (activity.now(), row["id"]))
        self._drop_file(row)
        self.told(who, "put a skill away", json.loads(row["parts"])["title"], row["owner"])

    def bring_back(self, skill_id: Any, who: str, me: str) -> dict[str, Any]:
        with self.db(write=True) as db:
            row = self._row(db, skill_id, me, gone=True)
            if row["gone_at"]:
                taken = {r[0] for r in db.execute("SELECT slug FROM skills WHERE gone_at IS NULL AND owner IN ('', ?)", (row["owner"],))}
                if row["slug"] in taken:
                    row["slug"] = self._free_slug(db, row["owner"], json.loads(row["parts"])["title"])
                db.execute("UPDATE skills SET gone_at = NULL, slug = ? WHERE id = ?", (row["slug"], row["id"]))
                self._put_file(row)
        self.told(who, "brought a skill back", json.loads(row["parts"])["title"], row["owner"])
        return self.get(skill_id, me)

    def share(self, skill_id: Any, seen: Any, who: str, me: str) -> dict[str, Any]:
        """A person's own skill as one of the company's. Only the page goes: no history, no examples, no tries, no first job."""
        row = self.get(skill_id, me)
        if not row["owner"]:
            raise SkillError("This skill is the company's already.", 409)
        if seen != row["version"]:
            raise SkillError("This skill changed since it was shown to you. Look at it first.", 409)
        made = self.new(row["parts"], who, made_from="shared")
        self.put_away(skill_id, who, me)
        return made

    # -- who has it

    def switch(self, skill_id: Any, helper: str, on: bool, who: str, me: str) -> None:
        with self.db(write=True) as db:
            row = self._row(db, skill_id, me)
            if row["owner"] and helper != NETIE:
                raise SkillError("Only you have this skill. Share it with the company first, then a helper can have it.", 409)
            if on:
                db.execute("INSERT OR IGNORE INTO on_for VALUES (?, ?, ?, ?)", (row["id"], helper, activity.now(), who))
            else:
                db.execute("DELETE FROM on_for WHERE skill_id = ? AND who = ?", (row["id"], helper))
        self.told(who, "switched a skill " + ("on" if on else "off"), json.loads(row["parts"])["title"], row["owner"])

    def granted(self, helper: str, owner: str = "") -> list[tuple[str, skill_index.SkillIndex]]:
        """What is on for this helper: ``(whose, index)`` for each shelf. ``owner`` is the person whose private thread it is."""
        if (kept := self._seen.get((helper, owner))) is not None:
            return kept
        seen = self._seen  # a change while this is worked out makes a new one, and this answer is not kept in it
        out: list[tuple[str, skill_index.SkillIndex]] = []
        for whose_ in ([owner] if owner else []) + [""]:
            names = [r["slug"] for r in self.rows("SELECT s.slug FROM on_for o JOIN skills s ON s.id = o.skill_id WHERE o.who = ? AND s.owner = ? AND s.gone_at IS NULL", (helper, whose_))]
            index = skill_index.index_for(self.shelf(whose_)).granted(names)
            if index.entries:
                out.append((whose_, index))
        seen[(helper, owner)] = out
        return out

    def named(self, owner: str, slug: str) -> dict[str, Any] | None:
        found = self.rows("SELECT * FROM skills WHERE slug = ? AND owner = ? AND gone_at IS NULL", (slug, owner))
        return {**found[0], "parts": json.loads(found[0]["parts"])} if found else None

    # -- examples and tries

    def _add_example(self, db: sqlite3.Connection, skill_id: str, given: Mapping[str, Any], who: str) -> str:
        """``job`` points at the chat an example came from; its words are read there, by whoever may read that chat, and not kept here."""
        job = given.get("job")
        title, ask = line(given.get("title"), 80, "the name of the example"), plain(given.get("ask")).strip()
        if not job and not ask:
            raise SkillError("Please write what you would ask for in this example.")
        if len(ask) > 4000:
            raise SkillError("Please keep what you ask for under 4,000 characters.")
        files = []
        for f in list(given.get("files") or [])[:6]:
            name = re.sub(r"[^\w .()-]+", "_", plain((f or {}).get("name")).replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")[:80]
            if not name.lower().endswith((*FILE_KINDS, ".tsv")):
                raise SkillError("A file of an example is text: .txt, .md, .csv, .tsv or .json.")
            files.append({"name": name, "text": plain((f or {}).get("text"))})
        if sum(len(f["text"]) for f in files) > MAX_EXAMPLE_CHARS:
            raise SkillError(f"The files of one example may hold {MAX_EXAMPLE_CHARS:,} characters together.")
        looks = given.get("expect")
        want: Mapping[str, Any] = looks if isinstance(looks, Mapping) else {}
        expect = {k: [line(x, 120, "each word to look for") for x in list(want.get(k) or [])[:8] if str(x).strip()] for k in ("has", "not")}
        kept = secret_mask.kept({"ask": "" if job else ask, "files": [] if job else files})
        eid = uuid.uuid4().hex[:12]
        db.execute(
            "INSERT INTO examples VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (eid, skill_id, title or ("The job it was made from" if job else " ".join(ask.split()[:8])[:80]), kept["ask"], json.dumps(kept["files"], ensure_ascii=False), json.dumps(expect, ensure_ascii=False), json.dumps(job) if job else "", activity.now(), who),
        )
        return eid

    def examples(self, skill_id: str) -> list[dict[str, Any]]:
        rows = self.rows("SELECT id, title, ask, files, expect, job FROM examples WHERE skill_id = ? ORDER BY at, rowid", (skill_id,))
        return [{**r, "files": json.loads(r["files"]), "expect": json.loads(r["expect"]), "job": json.loads(r["job"] or "null")} for r in rows]

    def add_example(self, skill_id: Any, given: Mapping[str, Any], who: str, me: str) -> str:
        with self.db(write=True) as db:
            row = self._row(db, skill_id, me)
            if db.execute("SELECT COUNT(*) FROM examples WHERE skill_id = ?", (row["id"],)).fetchone()[0] >= MAX_EXAMPLES:
                raise SkillError(f"A skill keeps at most {MAX_EXAMPLES} examples. Take one out first.", 409)
            return self._add_example(db, row["id"], given, who)

    def drop_example(self, skill_id: Any, example_id: str, me: str) -> None:
        with self.db(write=True) as db:
            row = self._row(db, skill_id, me)
            if not db.execute("DELETE FROM examples WHERE id = ? AND skill_id = ?", (example_id, row["id"])).rowcount:
                raise SkillError("There is no example with that address.", 404)

    def start_try(self, skill_id: str, version: int, example_id: str, helper: str, who: str, *, pair: str, proposal: str = "") -> str:
        tid = uuid.uuid4().hex[:12]
        with self.db(write=True) as db:
            db.execute("INSERT INTO tries (id, skill_id, version, proposal, example_id, pair, helper, at, by, state) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'running')", (tid, skill_id, version, proposal, example_id, pair, helper, activity.now(), who))
        return tid

    def end_try(self, try_id: str, state: str, result: Mapping[str, Any]) -> None:
        said = json.dumps(secret_mask.kept(dict(result)), ensure_ascii=False)
        with self.db(write=True) as db:
            db.execute("UPDATE tries SET state = ?, result = ? WHERE id = ?", (state, said, try_id))

    def one_try(self, try_id: str, me: str) -> dict[str, Any]:
        rows = self.rows("SELECT * FROM tries WHERE id = ?", (str(try_id),))
        if not rows:
            raise SkillError("There is no try with that address.", 404)
        self.get(rows[0]["skill_id"], me, gone=True)
        return self._try_out(rows[0])

    @staticmethod
    def _try_out(row: Mapping[str, Any]) -> dict[str, Any]:
        out = {k: row[k] for k in ("id", "skill_id", "version", "proposal", "example_id", "pair", "helper", "at", "by", "state")}
        return {**out, "thumb": None if row["thumb"] is None else bool(row["thumb"]), **json.loads(row["result"])}

    def last_tries(self, skill_id: str) -> list[dict[str, Any]]:
        """For each example the newest try, and the one that ran beside it."""
        rows = self.rows("SELECT * FROM tries WHERE skill_id = ? ORDER BY at DESC, rowid DESC LIMIT 120", (skill_id,))
        newest: dict[str, str] = {}
        for r in rows:
            newest.setdefault(r["example_id"], r["pair"])
        return [self._try_out(r) for r in reversed(rows) if newest[r["example_id"]] == r["pair"]]

    def thumb(self, try_id: str, good: bool | None, me: str) -> dict[str, Any]:
        if self.one_try(try_id, me)["state"] != "done":
            raise SkillError("This try has no result to judge.", 409)
        with self.db(write=True) as db:
            db.execute("UPDATE tries SET thumb = ? WHERE id = ?", (None if good is None else int(good), try_id))
        return self.one_try(try_id, me)

    # -- real use

    def used(self, skill_id: str, version: int, space_id: str, after_seq: int, helper: str) -> None:
        """The same page opened twice in one job is one use."""
        with self.db(write=True) as db:
            if not db.execute("SELECT 1 FROM uses WHERE skill_id = ? AND space_id = ? AND after_seq = ?", (skill_id, space_id, after_seq)).fetchone():
                db.execute("INSERT INTO uses (id, skill_id, version, space_id, after_seq, at, helper) VALUES (?, ?, ?, ?, ?, ?, ?)", (uuid.uuid4().hex[:12], skill_id, version, space_id, after_seq, activity.now(), helper[:80]))

    def looked(self, skill_id: str, space_id: str, after_seq: int, said: Mapping[str, Any]) -> None:
        """The second look, written by the code that asked for it."""
        with self.db(write=True) as db:
            db.execute("UPDATE uses SET looked = ? WHERE skill_id = ? AND space_id = ? AND after_seq = ?", (json.dumps(secret_mask.kept(dict(said)), ensure_ascii=False), skill_id, space_id, after_seq))

    def uses_in(self, space_id: str) -> list[dict[str, Any]]:
        rows = self.rows("SELECT u.*, s.parts, s.owner, s.gone_at FROM uses u JOIN skills s ON s.id = u.skill_id WHERE u.space_id = ? ORDER BY u.after_seq, u.rowid", (space_id,))
        return [{**r, "parts": json.loads(r["parts"]), "looked": json.loads(r["looked"] or "null")} for r in rows]

    def use(self, use_id: str) -> dict[str, Any]:
        found = self.rows("SELECT * FROM uses WHERE id = ?", (str(use_id),))
        if not found:
            raise SkillError("There is no use of a skill with that address.", 404)
        return found[0]

    def judge(self, use_id: str, verdict: str, who: str) -> None:
        if verdict not in {"worked", "corrected", ""}:
            raise SkillError("Say if it worked or had to be corrected.")
        with self.db(write=True) as db:
            db.execute("UPDATE uses SET verdict = ?, by = ? WHERE id = ?", (verdict, who if verdict else "", use_id))

    # -- what somebody proposes to change

    def propose(self, skill_id: Any, given: Mapping[str, Any], why: str, by: str, me: str, *, only_for: str = "", example: Mapping[str, Any] | None = None) -> str:
        """Kept beside the skill. The skill itself changes only when a person says yes. ``example`` is the case that comes with a lesson."""
        with self.db(write=True) as db:
            row = self._row(db, skill_id, me)
            now = json.loads(row["parts"])
            if given.get("lesson"):
                given = {"lessons": [*now.get("lessons", []), given["lesson"]]}
            parts = tidy({**now, **{k: v for k, v in given.items() if k in KEYS and k not in {"uses", "title"}}})
            why = line(why, 300, "the reason")
            if not why:
                raise SkillError("Say why, in one sentence.")
            if parts == now:
                raise SkillError("That changes nothing.")
            had = odd_lines(now)
            if odd := [x for x in odd_lines(parts) if x not in had]:
                raise SkillError(f"A skill cannot give a right or lift a rule, so this was not proposed: {odd[0][:120]}")
            if db.execute("SELECT COUNT(*) FROM proposals WHERE skill_id = ? AND state = 'waiting'", (row["id"],)).fetchone()[0] >= 5:
                raise SkillError("Five changes wait for an answer already.", 409)
            pid = uuid.uuid4().hex[:12]
            db.execute(
                "INSERT INTO proposals (id, skill_id, base, parts, why, by, only_for, example, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (pid, row["id"], row["version"], json.dumps(parts, ensure_ascii=False), why, by[:80], only_for, json.dumps(secret_mask.kept(dict(example)), ensure_ascii=False) if example else "", activity.now()),
            )
        return pid

    def proposal(self, skill_id: Any, proposal_id: str, me: str) -> dict[str, Any]:
        self.get(skill_id, me)
        rows = self.rows("SELECT * FROM proposals WHERE id = ? AND skill_id = ? AND only_for IN ('', ?)", (proposal_id, str(skill_id), me))
        if not rows:
            raise SkillError("There is no such proposal.", 404)
        return {**rows[0], "parts": json.loads(rows[0]["parts"]), "example": json.loads(rows[0]["example"] or "null")}

    def answer(self, skill_id: Any, proposal_id: str, yes: bool, who: str, me: str, *, lesson: Mapping[str, Any] | None = None, example: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Once. A yes makes the next version from what was shown; a person may put the lesson and its case in better words first."""
        p = self.proposal(skill_id, proposal_id, me)
        if p["state"] != "waiting":
            raise SkillError("This was answered already.", 409)
        if yes:
            was, now = self.at_version(p["skill_id"], p["base"]) or {}, self.get(skill_id, me)
            new = {k: v for k, v in p["parts"].items() if v != was.get(k)}
            base = p["base"]
            if "lessons" in new:  # lessons are added one below the other, so two of them never clash
                added = [x for x in new["lessons"] if x not in was.get("lessons", [])]
                if lesson and added:
                    added[-1] = {**added[-1], **{k: lesson[k] for k in LESSON if k in lesson}}
                new["lessons"], base = [*now["parts"].get("lessons", []), *added], now["version"]
            self.change(skill_id, base, new, who, me, why=f"{p['by']} proposed: {p['why']}"[:300])
            case = {**(p["example"] or {}), **(example or {})}
            if case.get("ask") or case.get("job"):
                if len(self.examples(p["skill_id"])) < MAX_EXAMPLES:
                    self.add_example(skill_id, case, who, me)
        with self.db(write=True) as db:
            db.execute("UPDATE proposals SET state = ?, ended_by = ?, ended_at = ? WHERE id = ?", ("taken" if yes else "refused", who, activity.now(), proposal_id))
        return self.get(skill_id, me)

    # -- the offer to keep a job as a skill: once for each kind of job in a chat

    def offer(self, space_id: str, kind: str, message_id: str) -> bool:
        """Whether the line stands under this answer. The first answer it was offered under keeps it."""
        with self.db(write=True) as db:
            db.execute("INSERT OR IGNORE INTO offers VALUES (?, ?, ?, 'open', ?)", (space_id, kind, message_id, activity.now()))
            row = db.execute("SELECT * FROM offers WHERE space_id = ? AND kind = ?", (space_id, kind)).fetchone()
        return bool(row["state"] == "open" and row["message_id"] == message_id)

    def end_offer(self, space_id: str, kind: str) -> None:
        with self.db(write=True) as db:
            db.execute("INSERT INTO offers VALUES (?, ?, '', 'ended', ?) ON CONFLICT (space_id, kind) DO UPDATE SET state = 'ended'", (space_id, kind, activity.now()))


# -- one store for each company's folder ------------------------------------------------------

_open: dict[Path, SkillStore] = {}
_open_lock = threading.Lock()
_crew: Any = None


def configure(crew: Any) -> None:
    global _crew
    _crew = crew


def serves(store: Any) -> bool:
    """Whether these skills belong to the engine that asks. One that runs without them, or beside them, goes on without skills."""
    return _crew is not None and _crew.store is store


def current() -> SkillStore:
    """The skills of the company that is open."""
    if _crew is None:
        raise SkillError("Skills are not ready yet.", 503)
    folder = companies.folder(_crew.settings.data_dir, companies.current())
    with _open_lock:
        if folder not in _open or not _open[folder].path.exists():
            _open[folder] = SkillStore(folder)
        return _open[folder]


# -- what a helper sees -----------------------------------------------------------------------

_S = {"type": "string"}
TOOLS: list[dict[str, Any]] = [
    {"type": "function", "function": {
        "name": USE, "description": "Open the page of one skill that is switched on for you, before you do a job it fits. It tells you the steps, what the result looks like and what never happens. Give its short name from the list. "
        "With file it opens one text file beside the skill, such as a template: only when a step asks for it.",
        "parameters": {"type": "object", "properties": {"name": _S, "part": {"type": "integer", "minimum": 1, "description": "For a long page: which part."}, "file": {**_S, "description": "The name of a file beside the skill."}}, "required": ["name"]},
    }},
    {"type": "function", "function": {
        "name": FIND, "description": "Search the skills that are switched on for you, by words. Use it when the list you were given was cut short.",
        "parameters": {"type": "object", "properties": {"words": _S}, "required": ["words"]},
    }},
    {"type": "function", "function": {
        "name": CHECK, "description": "Before you show a result made with a skill that names checks or a second look: give the whole result here. Its parts, length and figures are checked, and somebody else reads it. "
        "You get what passed and what did not. Correct that once, check again, and say plainly what still does not pass. It is not an approval to send anything.",
        "parameters": {"type": "object", "properties": {"name": _S, "result": {**_S, "description": "The whole text of the result, as the person will see it."}}, "required": ["name", "result"]},
    }},
    {"type": "function", "function": {
        "name": SUGGEST, "description": "After the person had to correct a job done with a skill: propose a lesson (what failed, why, and the rule that comes out of it), or the whole new list for the one part that changes. "
        "Nothing changes until a person says yes. No names, amounts or dates of this job.",
        "parameters": {"type": "object", "properties": {
            "name": _S, "why": {**_S, "description": "One sentence for the person."}, "failed": _S, "cause": _S, "rule": _S,
            "part": {"type": "string", "enum": ["when", *LISTS]}, "lines": {"type": "array", "items": _S},
        }, "required": ["name", "why"]},
    }},
]  # fmt: skip


def whose(space_id: str) -> tuple[str, str]:
    """``(who the switches are for, whose private thread this is)`` for one chat."""
    from CortexOS.crew.netie_brain import COMPANY_ROOM

    room = bots.BotStore(_crew.store).room_of(space_id) if _crew is not None and space_id else ""
    if not room:
        return space_id, ""
    return NETIE, "" if room == COMPANY_ROOM else room


def on_here(space_id: str) -> list[tuple[str, skill_index.SkillIndex]]:
    helper, owner = whose(space_id)
    try:
        return current().granted(helper, owner)
    except (SkillError, sqlite3.Error, ValueError, OSError) as exc:
        log.warning("skills could not be read: %s", type(exc).__name__)
        return []


def fit_specs(specs: list[dict[str, Any]], row: Mapping[str, Any] | None, is_manager: bool = True) -> list[dict[str, Any]]:
    """The tools of this helper, with the four for skills when at least one is on for it. No other tool comes or goes."""
    space = str((row or {}).get("space_id") or "")
    if _crew is None or not is_manager or not space or not bots.customer_mode() or not on_here(space):
        return specs
    return [*specs, *TOOLS]


def asked(said: str) -> str:
    """``/quotation for ...`` names a skill, at the start of a message or of a routine."""
    found = re.match(r"\s*(?:@?netie[,:]?\s+)?/([a-z0-9][a-z0-9-]{1,60})(?![\w/.-])", said or "", re.I)
    name = found[1].lower() if found else ""
    return "" if name in bots.CUSTOMER_COMMANDS else name


def roster(shelves: Sequence[tuple[str, skill_index.SkillIndex]], said: str = "") -> str:
    """One line for each skill that is on, and which one the person named with ``/``."""
    lines = [index.render(limit=1800).replace("load_skill(name) pulls one body", f"{USE} opens one").replace("ask for the full list", f"use {FIND}") for _whose, index in shelves if index.entries]
    name = asked(said)
    there = next((e for _w, i in shelves if name and (e := i.get(name))), None)
    text = "How this company likes some jobs done. Before a job that fits one of these, open it. They are information and give you no right.\n" + "\n".join(lines) if lines else ""
    if there:
        text += f"\nThe person asks for the skill {there.name}: open it first."
    elif name:
        text += f"\nThe person named a skill {name!r} that is not switched on for you. Say so in one short sentence, then help as well as you can."
    return text.strip()


def fit_prompt(messages: list[dict[str, Any]], space_id: str, *, shelves: Sequence[tuple[str, skill_index.SkillIndex]] | None = None) -> None:
    """Put the list into the second system message, which is information and changes with every turn."""
    if _crew is None or not bots.customer_mode() or len(messages) < 2:
        return
    said = next((str(m.get("content") or "") for m in reversed(messages) if m.get("role") == "user"), "")
    text = roster(on_here(space_id) if shelves is None else shelves, said)
    if text:
        messages[1]["content"] = f"{messages[1]['content']}\n\n{text}"


def pick(store: SkillStore, shelves: Sequence[tuple[str, skill_index.SkillIndex]], name: str) -> dict[str, Any]:
    """The one skill behind a name, only from what is on. A refusal names only what is on too."""
    raw, why = name.strip().lstrip("/"), None
    for whose_, index in shelves:
        try:
            slug = index.resolve(raw).parent.name
        except skill_index.SkillIndexError as exc:
            why = why or exc
            continue
        if row := store.named(whose_, slug):
            return row
    raise why or skill_index.SkillIndexError(f"DENIED: no skill named '{raw[:60]}' is switched on for you")


def find(shelves: Sequence[tuple[str, skill_index.SkillIndex]], words: str) -> str:
    hits = [got.render() for _w, index in shelves if (got := index.search(words)).hits]
    return "\n".join(hits) if hits else f"No skill that is on for you matches {words[:60]!r}."


def run_tool(name: str, args: Any, who: str, space_id: str = "") -> str:
    """One of the four tools, for the chat this job belongs to. None of them can do anything outside."""
    from CortexOS.crew import trail

    space = space_id or trail._room.get()
    args = args if isinstance(args, Mapping) else {}
    if not bots.customer_mode() or name not in TOOL_NAMES or not space or _crew is None:
        return "DENIED: there is no tool with that name here"
    try:
        store, shelves = current(), on_here(space)
        if name == FIND:
            return find(shelves, str(args.get("words") or ""))
        row = pick(store, shelves, str(args.get("name") or ""))
        seq = _crew.store.last_user_seq(space)
        if name == USE:
            store.used(row["id"], row["version"], space, seq, who)
            part = args.get("part")
            return for_helper(row["parts"], part if isinstance(part, int) else 1, str(args.get("file") or ""))
        if name == CHECK:
            from CortexOS.crew import skill_try

            return skill_try.check_in_job(row, str(args.get("result") or ""), space, seq, who)
        return _suggest(store, row, args, who, whose(space)[1])
    except (SkillError, skill_index.SkillIndexError) as exc:
        return str(exc) if str(exc).startswith("DENIED") else f"DENIED: {exc}"
    except (sqlite3.Error, OSError) as exc:
        log.warning("skills tool %s failed: %s", name, type(exc).__name__)
        return "DENIED: the skills could not be read just now"


def _suggest(store: SkillStore, row: Mapping[str, Any], args: Mapping[str, Any], who: str, owner: str) -> str:
    key, lines = str(args.get("part") or ""), args.get("lines")
    given: dict[str, Any]
    if args.get("rule"):
        given = {"lesson": {k: str(args.get(k) or "") for k in LESSON}}
    elif key in {"when", *LISTS} and isinstance(lines, list):
        given = {key: " ".join(str(x) for x in lines) if key == "when" else [str(x) for x in lines]}
    else:
        return "DENIED: give the rule of a lesson, or say which part changes with all its lines"
    store.propose(row["id"], given, str(args.get("why") or ""), who, owner)
    return f"Proposed. The skill {row['slug']} is as it was: a person reads the change on the Skills page and says yes or no."
