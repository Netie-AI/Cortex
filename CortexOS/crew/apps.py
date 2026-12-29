"""Pages the company makes and ships: what is kept, who may open it, and which version its link shows.

A page is a list of files, each kept once under the hash of its bytes. A **version** is such a list, written down when
somebody pressed Ship. The database refuses to change or remove one, and a file is read back against its hash, so what was
shipped is what is shown. The **link** shows the version that ``live`` names, and that is one field of one row: it moves in one
step or not at all, also when the power goes in the middle. Going back is the same step to an older number.

A page is for its maker alone until a press says that the company may open it. To anybody else it does not exist: the answer
is the same as for a name that was never used. No tool of a helper ships, opens or removes a page.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
import uuid
from collections import OrderedDict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from CortexOS.crew import activity, apps_check, apps_files, apps_spec, secret_mask
from CortexOS.crew.netie_brain import ALONE, Person
from CortexOS.crew.outputs_figures import clean

log = logging.getLogger(__name__)

ME, COMPANY = "me", "company"
MADE, DROPPED = "made", "dropped"
MOST_APPS = 500
MOST_STEPS = 40
MOST_PICTURES = 40
PASS_S = 12 * 3600.0
MOST_PASSES = 4000
NOT_HERE = "There is no page with that address."
_LINK = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?")
_SHA = re.compile(r"[0-9a-f]{64}")
_NOT_A_LINK = {"api", "app", "apps", "crew", "admin", "signin", "static", "new"}

_TABLES = """
CREATE TABLE IF NOT EXISTS apps (id TEXT PRIMARY KEY, link TEXT NOT NULL UNIQUE, title TEXT NOT NULL, kind TEXT NOT NULL, owner TEXT NOT NULL, owner_name TEXT NOT NULL, audience TEXT NOT NULL,
  live INTEGER, live_at TEXT, step INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, changed_at TEXT NOT NULL, gone_at TEXT);
CREATE TABLE IF NOT EXISTS links (name TEXT PRIMARY KEY, app TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS steps (app TEXT NOT NULL, n INTEGER NOT NULL, at TEXT NOT NULL, who TEXT NOT NULL, words TEXT NOT NULL, hash TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY (app, n));
CREATE TABLE IF NOT EXISTS versions (app TEXT NOT NULL, n INTEGER NOT NULL, hash TEXT NOT NULL, at TEXT NOT NULL, who TEXT NOT NULL, title TEXT NOT NULL, different TEXT NOT NULL, checked TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY (app, n));
CREATE TABLE IF NOT EXISTS moves (id INTEGER PRIMARY KEY, app TEXT NOT NULL, at TEXT NOT NULL, who TEXT NOT NULL, what TEXT NOT NULL, n INTEGER);
CREATE TABLE IF NOT EXISTS checks (hash TEXT PRIMARY KEY, at TEXT NOT NULL, ran INTEGER NOT NULL, lines TEXT NOT NULL, shots TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pictures (app TEXT NOT NULL, sha TEXT NOT NULL, name TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (app, sha));
CREATE TRIGGER IF NOT EXISTS a_version_stays BEFORE UPDATE ON versions BEGIN SELECT RAISE(ABORT, 'a shipped version never changes'); END;
CREATE TRIGGER IF NOT EXISTS a_version_is_kept BEFORE DELETE ON versions BEGIN SELECT RAISE(ABORT, 'a shipped version is never removed'); END;
CREATE TRIGGER IF NOT EXISTS live_is_a_version BEFORE UPDATE OF live ON apps WHEN NEW.live IS NOT NULL AND NOT EXISTS (SELECT 1 FROM versions WHERE app = NEW.id AND n = NEW.live) BEGIN SELECT RAISE(ABORT, 'there is no such version'); END;
"""


class AppError(ValueError):
    """One plain sentence, with what the page needs to show more."""

    def __init__(self, text: str, code: int = 422, **more: Any) -> None:
        super().__init__(text)
        self.code, self.more = code, more


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def listed(files: Sequence[Mapping[str, Any]], first: str) -> str:
    """The hash of a whole page: its files by name, kind and bytes, and which one opens."""
    rows = sorted([f["path"], f["sha"], f["type"], f.get("csp", "")] for f in files)
    return hashlib.sha256(_dump([first, rows]).encode()).hexdigest()


class Apps:
    """The pages of one company, in ``apps/`` under its folder."""

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.root = self.folder / "apps"
        self.blobs = self.root / "blobs"
        self.blobs.mkdir(parents=True, exist_ok=True)
        self.fine: dict[str, tuple[int, int]] = {}  # a file that was read against its hash: its time and size then
        self.passes: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self.lock = threading.Lock()
        with closing(self._open()) as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(_TABLES)
        self.sweep()

    # -- the files ----------------------------------------------------------------------------------------------------------------

    def _path(self, sha: str) -> Path:
        if not _SHA.fullmatch(sha):
            raise AppError("There is no file with that name.", 404)
        return self.blobs / sha[:2] / sha

    def keep(self, data: bytes) -> str:
        """All of it on the disk, or nothing."""
        sha = hashlib.sha256(data).hexdigest()
        path = self._path(sha)
        if path.is_file() and path.stat().st_size == len(data):
            try:
                with path.open("rb") as f:
                    same = hashlib.file_digest(f, "sha256").hexdigest() == sha
            except OSError:
                same = False
            if same:
                os.utime(path)  # somebody uses it again, so the sweep leaves it
                self.fine.pop(sha, None)
                return sha
        path.parent.mkdir(exist_ok=True)
        part = path.with_name(f"{uuid.uuid4().hex}.part")
        try:
            with part.open("wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            part.chmod(0o444)
            os.replace(part, path)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        self.fine.pop(sha, None)
        return sha

    def file(self, sha: str) -> Path:
        """Where the bytes lie, after a look that they are still the same."""
        path = self._path(sha)
        try:
            now = path.stat()
            mark = (now.st_mtime_ns, now.st_size)
            if self.fine.get(sha) != mark:
                with path.open("rb") as f:
                    if hashlib.file_digest(f, "sha256").hexdigest() != sha:
                        log.error("apps: the file %s is not what was shipped", sha)
                        raise AppError("A file of this page was changed on the disk, so it is not shown. Ship it again, or restore a backup.", 500)
                self.fine[sha] = mark
        except OSError as exc:
            raise AppError("A file of this page is no longer on the disk. Ship it again, or restore a backup.", 500) from exc
        return path

    def sweep(self) -> int:
        """Files that nothing names any more, after a day. A stopped start leaves such files, never half a version."""
        with closing(self._open()) as db:
            used = {s for table in ("steps", "versions") for r in db.execute(f"SELECT body FROM {table}") for s in _shas(json.loads(r["body"]))}
            used |= {s for r in db.execute("SELECT shots FROM checks") for s in json.loads(r["shots"]).values()} | {r["sha"] for r in db.execute("SELECT sha FROM pictures")}
        gone = 0
        for path in self.blobs.glob("*/*"):
            try:
                if path.name not in used and time.time() - path.stat().st_mtime > 86_400:
                    path.unlink()
                    gone += 1
            except OSError:
                continue
        return gone

    # -- the book --------------------------------------------------------------------------------------------------------------------

    def _open(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.root / "apps.db", timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA synchronous = FULL")
        db.create_function("casefold", 1, lambda s: "" if s is None else str(s).casefold(), deterministic=True)
        return db

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        """One change, whole or not at all, and only one at a time."""
        with closing(self._open()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")

    def _all(self, sql: str, args: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with closing(self._open()) as db:
            return db.execute(sql, tuple(args)).fetchall()

    def _one(self, sql: str, args: Iterable[Any] = ()) -> sqlite3.Row | None:
        return next(iter(self._all(sql, args)), None)

    # -- who --------------------------------------------------------------------------------------------------------------------------

    @staticmethod
    def opens(row: Mapping[str, Any], who: Person) -> bool:
        """The one rule for who may know of a page."""
        return row["audience"] == COMPANY or row["owner"] == who.id

    def row(self, app_id: Any, who: Person, *, change: bool = False, gone: bool = False) -> sqlite3.Row:
        """A page this person may know of. To everybody else the answer is as if it never was."""
        row = self._one("SELECT * FROM apps WHERE id = ?", (str(app_id),))
        if row is None or not self.opens(row, who) or (row["gone_at"] and not gone) or (row["live"] is None and who.role == "viewer"):
            raise AppError(NOT_HERE, 404)
        if change and who.role == "viewer":
            raise AppError("You can read here but not change anything. Ask an owner if you need to.", 403)
        return row

    @staticmethod
    def _told(row: Mapping[str, Any], who: Person, action: str, **detail: Any) -> None:
        """One line in Activity, and none at all for a page that only its maker knows of."""
        if row["audience"] != COMPANY:
            return
        try:
            activity.record(who.name, action, row["title"], "ok", detail)
        except (activity.ActivityError, sqlite3.Error):
            log.exception("apps: the activity line could not be written")

    # -- a page and its drafts --------------------------------------------------------------------------------------------------------------

    def new(self, kind: str, title: str, body: Mapping[str, Any], who: Person, words: str, *, company: bool = False, name: str = "") -> str:
        """A draft. Nobody but its maker knows of it, unless it was asked for in front of everybody (``company``)."""
        app_id, title = uuid.uuid4().hex[:12], title_of(title)
        # Two letters and two figures behind every name: a page that is not mine must not show by a name that is taken.
        link = f"{link_of(title)}-{''.join(secrets.choice('bcdfghjkmnpqrstvwxz23456789') for _ in range(4))}"
        with self._write() as db:
            if db.execute("SELECT COUNT(*) FROM apps WHERE gone_at IS NULL").fetchone()[0] >= MOST_APPS:
                raise AppError(f"There are {MOST_APPS} pages already. Take one away first.")
            db.execute("INSERT INTO links VALUES (?, ?, ?)", (link, app_id, _now()))
            db.execute(
                "INSERT INTO apps (id, link, title, kind, owner, owner_name, audience, created_at, changed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (app_id, link, title, kind, "" if company else who.id, name or who.name, COMPANY if company else ME, _now(), _now()),
            )
            self._step(db, app_id, body, who, words)
        self._told({"audience": COMPANY if company else ME, "title": title}, who, "app.draft")
        return app_id

    @staticmethod
    def _step(db: sqlite3.Connection, app_id: str, body: Mapping[str, Any], who: Person, words: str) -> int:
        now = db.execute("SELECT step FROM apps WHERE id = ?", (app_id,)).fetchone()["step"]
        db.execute("DELETE FROM steps WHERE app = ? AND n > ?", (app_id, now))  # what was undone is over once something new is made
        db.execute("INSERT INTO steps VALUES (?, ?, ?, ?, ?, ?, ?)", (app_id, now + 1, _now(), who.name, clean(secret_mask.kept(words), 400), body["hash"], _dump(body)))
        db.execute("DELETE FROM steps WHERE app = ? AND n <= ?", (app_id, now + 1 - MOST_STEPS))
        db.execute("UPDATE apps SET step = ?, changed_at = ? WHERE id = ?", (now + 1, _now(), app_id))
        return int(now + 1)

    def change(self, app_id: str, seen: Any, body: Mapping[str, Any], who: Person, words: str, title: str = "") -> int:
        """The next draft. ``seen`` is the step the person looked at: a change to anything else is refused."""
        self.row(app_id, who, change=True)
        with self._write() as db:
            now = db.execute("SELECT step FROM apps WHERE id = ?", (app_id,)).fetchone()["step"]
            if seen != now:
                raise AppError("Somebody changed this page since you opened it. This is the newest.", 409)
            if db.execute("SELECT hash FROM steps WHERE app = ? AND n = ?", (app_id, now)).fetchone()["hash"] == body["hash"]:
                return int(now)
            step = self._step(db, app_id, body, who, words)
            if title:
                db.execute("UPDATE apps SET title = ? WHERE id = ?", (title_of(title), app_id))
        return step

    def draft(self, app_id: str, n: int | None = None) -> dict[str, Any]:
        row = self._one("SELECT s.* FROM steps s JOIN apps a ON a.id = s.app WHERE s.app = ? AND s.n = COALESCE(?, a.step)", (app_id, n))
        if row is None:
            raise AppError("That draft is not here any more.", 404)
        return {**json.loads(row["body"]), "n": row["n"], "at": row["at"], "by": row["who"], "words": row["words"]}

    def undo(self, app_id: str, seen: Any, who: Person, *, on: bool = False) -> int:
        """One step back in the draft, or on again. What is shipped stays as it is."""
        self.row(app_id, who, change=True)
        with self._write() as db:
            now = db.execute("SELECT step, kind FROM apps WHERE id = ?", (app_id,)).fetchone()
            if seen != now["step"]:
                raise AppError("Somebody changed this page since you opened it. This is the newest.", 409)
            to = db.execute(f"SELECT {'MIN' if on else 'MAX'}(n) FROM steps WHERE app = ? AND n {'>' if on else '<'} ?", (app_id, now["step"])).fetchone()[0]
            if to is None:
                raise AppError("There is nothing to undo." if not on else "There is nothing to do again.", 409)
            if now["kind"] == DROPPED:
                db.execute("UPDATE apps SET step = ?, changed_at = ? WHERE id = ?", (to, _now(), app_id))
            else:
                body = json.loads(db.execute("SELECT body FROM steps WHERE app = ? AND n = ?", (app_id, to)).fetchone()["body"])
                db.execute("UPDATE apps SET step = ?, title = ?, changed_at = ? WHERE id = ?", (to, title_of(body.get("title")), _now(), app_id))
        return int(to)

    # -- the check -----------------------------------------------------------------------------------------------------------------------------

    def looked(self, digest: str) -> dict[str, Any] | None:
        row = self._one("SELECT * FROM checks WHERE hash = ?", (digest,))
        return None if row is None else {"at": row["at"], "ran": bool(row["ran"]), "lines": json.loads(row["lines"]), "shots": sorted(json.loads(row["shots"]))}

    def shot(self, digest: str, view: str) -> Path:
        row = self._one("SELECT shots FROM checks WHERE hash = ?", (digest,))
        sha = json.loads(row["shots"]).get(view) if row else None
        if not sha:
            raise AppError("There is no picture of it yet.", 404)
        return self.file(sha)

    def check(self, body: Mapping[str, Any], *, again: bool = False) -> dict[str, Any]:
        """Look at exactly these files. The answer is kept for them, so the same page is not opened twice."""
        kept = self.looked(body["hash"])
        if kept and not again and (kept["ran"] or not apps_check.browser()):
            return kept
        files = {f["path"]: f for f in body["files"]}

        def get(path: str) -> tuple[int, dict[str, str], bytes]:
            from CortexOS.crew import apps_look

            one = files.get(path or body["first"])
            if one is None:
                return 404, {"content-type": "text/plain"}, b""
            csp = one.get("csp") or apps_look.dropped_header(f"{apps_check.HOME}/")
            return 200, {"content-type": one["type"], "content-security-policy": csp, "x-content-type-options": "nosniff", "access-control-allow-origin": "null"}, self.file(one["sha"]).read_bytes()

        seen = apps_check.see(get, body["first"] if body["kind"] == DROPPED else "")
        page = json.loads(self.file(body["page"]).read_text(encoding="utf-8")) if body.get("page") else None
        words = {} if page is not None else {p: self.file(f["sha"]).read_bytes() for p, f in files.items() if p.rsplit(".", 1)[-1].lower() in apps_files.WORDS}
        lines = apps_check.told(words, seen, page)
        shots = {view: self.keep(data) for view, data in (seen.get("shots") or {}).items()}
        if not seen.get("busy"):
            with self._write() as db:
                db.execute("INSERT INTO checks VALUES (?, ?, ?, ?, ?) ON CONFLICT (hash) DO UPDATE SET at = excluded.at, ran = excluded.ran, lines = excluded.lines, shots = excluded.shots", (body["hash"], _now(), int(seen["ran"]), _dump(lines), _dump(shots)))
        return {"at": _now(), "ran": seen["ran"], "lines": lines, "shots": sorted(shots), "busy": bool(seen.get("busy"))}

    # -- shipping --------------------------------------------------------------------------------------------------------------------------------

    def differs(self, app_id: str, body: Mapping[str, Any], n: int | None) -> list[str]:
        """What is not the same as in version ``n``, in words."""
        old = self._one("SELECT body FROM versions WHERE app = ? AND n = ?", (app_id, n)) if n else None
        if old is None:
            return []
        was = json.loads(old["body"])
        if was["hash"] == body["hash"]:
            return []
        if was.get("page") and body.get("page"):
            a, b = (json.loads(self.file(x["page"]).read_text(encoding="utf-8")) for x in (was, body))
            return apps_spec.different(a, b) or ["The same figures, as of a later day" if a.get("day") != b.get("day") else "The same words and figures, drawn by a newer Netie"]
        return _files_differ(was["files"], body["files"])

    def ship(self, app_id: str, digest: Any, who: Person, *, audience: Any = None, accept: Sequence[str] = ()) -> dict[str, Any]:
        """The press. The very files that were looked at become the next version, and the link moves to it."""
        row = self.row(app_id, who, change=True)
        if audience not in {None, ME, COMPANY}:
            raise AppError("Choose who can open it: only you, or the company.")
        body = self.draft(app_id)
        if digest != body["hash"]:
            raise AppError("The page changed since you looked at it, so nothing was shipped. Look at this one first.", 409)
        found = self.check(body)
        if found.get("busy"):  # there is a browser, so nothing goes out that it did not see
            raise AppError("Other pages are being looked at just now, so nothing was shipped. Press again in a minute.", 409)
        if not apps_check.passed(found["lines"], accept):
            bad = next(x for x in found["lines"] if x["ok"] is False and not (x["may"] and x["key"] in accept))
            raise AppError(f"Nothing was shipped. {bad['said']}", 422, check=found)
        for f in body["files"]:
            self.file(f["sha"])
        different = self.differs(app_id, body, row["live"])
        with self._write() as db:
            now = db.execute("SELECT * FROM apps WHERE id = ? AND gone_at IS NULL", (app_id,)).fetchone()
            if now is None or not self.opens(now, who):
                raise AppError(NOT_HERE, 404)
            if db.execute("SELECT hash FROM steps WHERE app = ? AND n = ?", (app_id, now["step"])).fetchone()["hash"] != digest:
                raise AppError("Somebody changed the page in this moment, so nothing was shipped. Look at this one first.", 409)
            same = db.execute("SELECT n FROM versions WHERE app = ? AND n = ? AND hash = ?", (app_id, now["live"], digest)).fetchone()
            if same:
                raise AppError(f"This is version {same['n']}, and it is live already.", 409)
            n = (db.execute("SELECT MAX(n) FROM versions WHERE app = ?", (app_id,)).fetchone()[0] or 0) + 1
            waved = [x["key"] for x in found["lines"] if x["ok"] is False]
            db.execute("INSERT INTO versions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (app_id, n, digest, _now(), who.name, now["title"], _dump(different), _dump({**found, "accepted": waved}), _dump(body)))
            to = self._audience(now, audience, who)
            db.execute("UPDATE apps SET live = ?, live_at = ?, audience = ?, owner = CASE WHEN owner = '' AND ? = 'me' THEN ? ELSE owner END, changed_at = ? WHERE id = ?", (n, _now(), to, to, who.id, _now(), app_id))
            db.execute("INSERT INTO moves (app, at, who, what, n) VALUES (?, ?, ?, 'ship', ?)", (app_id, _now(), who.name, n))
        self._told(self.row(app_id, who), who, "app.ship", version=n)
        return {"version": n, "different": different}

    @staticmethod
    def _audience(row: Mapping[str, Any], to: Any, who: Person) -> str:
        """Everybody who works here may open a page to the company. Closing it again is for whoever made it, or an owner where nobody did."""
        if to in {None, row["audience"]}:
            return str(row["audience"])
        if to == ME and not (row["owner"] == who.id or (row["owner"] == "" and who.role == "owner")):
            raise AppError(f"{row['owner_name']} made this page. Only they can close it to the company.", 403)
        return str(to)

    def back(self, app_id: str, n: Any, who: Person) -> None:
        """The link shows an older version, or a newer one again. Nothing else changes."""
        row = self.row(app_id, who, change=True)
        if not isinstance(n, int) or isinstance(n, bool) or self._one("SELECT 1 FROM versions WHERE app = ? AND n = ?", (app_id, n)) is None:
            raise AppError("There is no version with that number.", 404)
        if row["live"] == n:
            raise AppError(f"Version {n} is live already.", 409)
        for f in self.version(app_id, n)["files"]:
            self.file(f["sha"])
        with self._write() as db:
            if db.execute("UPDATE apps SET live = ?, live_at = ?, changed_at = ? WHERE id = ? AND live IS ? AND gone_at IS NULL", (n, _now(), _now(), app_id, row["live"])).rowcount != 1:
                raise AppError("Somebody moved the link in this moment. This is where it is now.", 409)
            db.execute("INSERT INTO moves (app, at, who, what, n) VALUES (?, ?, ?, ?, ?)", (app_id, _now(), who.name, "back" if n < (row["live"] or 0) else "ship", n))
        self._told(row, who, "app.back", version=n)

    def close(self, app_id: str, who: Person) -> None:
        """Take it off its link. The versions stay."""
        row = self.row(app_id, who, change=True)
        with self._write() as db:
            db.execute("UPDATE apps SET live = NULL, live_at = NULL, changed_at = ? WHERE id = ?", (_now(), app_id))
            db.execute("INSERT INTO moves (app, at, who, what, n) VALUES (?, ?, ?, 'close', ?)", (app_id, _now(), who.name, row["live"]))
        self._told(row, who, "app.close")

    def set_audience(self, app_id: str, to: Any, who: Person) -> None:
        row = self.row(app_id, who, change=True)
        if to not in {ME, COMPANY}:
            raise AppError("Choose who can open it: only you, or the company.")
        with self._write() as db:
            now = db.execute("SELECT * FROM apps WHERE id = ?", (app_id,)).fetchone()
            to = self._audience(now, to, who)
            db.execute("UPDATE apps SET audience = ?, owner = CASE WHEN owner = '' AND ? = 'me' THEN ? ELSE owner END, changed_at = ? WHERE id = ?", (to, to, who.id, _now(), app_id))
        self._told({"audience": COMPANY, "title": row["title"]} if row["audience"] != to else {"audience": ME}, who, "app.open" if to == COMPANY else "app.private")

    def rename_link(self, app_id: str, name: Any, who: Person) -> str:
        """A name of one's own for the link. The one before goes on working, and no name is ever given to another page."""
        row = self.row(app_id, who, change=True)
        link = str(name or "").strip().lower()
        if not _LINK.fullmatch(link) or "--" in link or len(link) < 3:
            raise AppError("Use 3 to 48 small letters, figures and single dashes, such as price-list.")
        if link in _NOT_A_LINK:
            raise AppError("That name is taken. Choose another one.", 409)
        with self._write() as db:
            there = db.execute("SELECT app FROM links WHERE name = ?", (link,)).fetchone()
            if there is None and row["audience"] != COMPANY:  # a free choice would tell which names others use for themselves
                raise AppError("A page only you can open keeps the name it got. Open it to the company first.", 409)
            if there is not None and there["app"] != app_id:
                raise AppError("That name is taken. Choose another one.", 409)
            db.execute("INSERT OR IGNORE INTO links VALUES (?, ?, ?)", (link, app_id, _now()))
            db.execute("UPDATE apps SET link = ?, changed_at = ? WHERE id = ?", (link, _now(), app_id))
        return link

    def rename(self, app_id: str, title: Any, who: Person) -> None:
        """What a dropped page is called in Netie. A page made here is renamed in its draft."""
        row = self.row(app_id, who, change=True)
        if row["kind"] != DROPPED:
            raise AppError("Change the title in the page itself.")
        with self._write() as db:
            db.execute("UPDATE apps SET title = ?, changed_at = ? WHERE id = ?", (title_of(title), _now(), app_id))

    def away(self, app_id: str, who: Person, *, back: bool = False) -> None:
        """Put away. Its link answers as if it never was, until somebody brings it back."""
        row = self.row(app_id, who, change=True, gone=True)
        if row["owner"] not in {who.id, ""} and who.role != "owner":
            raise AppError(f"{row['owner_name']} made this page. Only they or an owner can put it away.", 403)
        with self._write() as db:
            db.execute("UPDATE apps SET gone_at = ?, changed_at = ? WHERE id = ?", (None if back else _now(), _now(), app_id))
        self._told(row, who, "app.bring back" if back else "app.put away")

    # -- reading -----------------------------------------------------------------------------------------------------------------------------------

    def version(self, app_id: str, n: int) -> dict[str, Any]:
        row = self._one("SELECT * FROM versions WHERE app = ? AND n = ?", (app_id, n))
        if row is None:
            raise AppError("There is no version with that number.", 404)
        return dict(json.loads(row["body"]))

    def listing(self, who: Person, *, q: str = "", limit: int = 60, offset: int = 0, gone: bool = False) -> dict[str, Any]:
        mine = "(a.audience = 'company' OR a.owner = ?) AND a.gone_at IS " + ("NOT NULL" if gone else "NULL") + (" AND a.live IS NOT NULL" if who.role == "viewer" else "")
        args: list[Any] = [who.id]
        for word in q.casefold().split()[:6]:
            mine += " AND instr(casefold(a.title || ' ' || a.link), ?) > 0"
            args.append(word)
        total = self._one(f"SELECT COUNT(*) AS n FROM apps a WHERE {mine}", args)
        rows = self._all(
            f"SELECT a.*, v.hash AS live_hash, v.at AS shipped_at, s.hash AS draft_hash, (SELECT MAX(n) FROM versions WHERE app = a.id) AS top FROM apps a LEFT JOIN versions v ON v.app = a.id AND v.n = a.live LEFT JOIN steps s ON s.app = a.id AND s.n = a.step "
            f"WHERE {mine} ORDER BY a.changed_at DESC, a.id LIMIT ? OFFSET ?", [*args, max(1, min(limit, 200)), max(0, offset)],
        )  # fmt: skip
        return {"items": [self._short(r, who) for r in rows], "total": total["n"] if total else 0}

    def _short(self, r: sqlite3.Row, who: Person) -> dict[str, Any]:
        shown = r["live_hash"] or r["draft_hash"]
        looked = self._one("SELECT shots FROM checks WHERE hash = ?", (shown,))
        return {
            "id": r["id"], "title": r["title"], "kind": r["kind"], "link": r["link"], "address": f"/apps/{r['link']}/", "live": r["live"], "live_at": r["live_at"], "top": r["top"], "changed_at": r["changed_at"],
            "audience": r["audience"], "mine": r["owner"] == who.id, "by": r["owner_name"], "changed": who.role != "viewer" and r["live"] is not None and r["live_hash"] != r["draft_hash"], "picture": shown if looked and json.loads(looked["shots"]) else "",
        }  # fmt: skip

    def view(self, app_id: str, who: Person) -> dict[str, Any]:
        """All there is to know of one page on its own page in the app."""
        row = self.row(app_id, who)
        whole = self._one("SELECT a.*, v.hash AS live_hash, v.at AS shipped_at, s.hash AS draft_hash, (SELECT MAX(n) FROM versions WHERE app = a.id) AS top FROM apps a LEFT JOIN versions v ON v.app = a.id AND v.n = a.live LEFT JOIN steps s ON s.app = a.id AND s.n = a.step WHERE a.id = ?", (app_id,))
        assert whole is not None
        out: dict[str, Any] = {**self._short(whole, who), "can_change": who.role != "viewer", "can_close": row["owner"] == who.id or (row["owner"] == "" and who.role == "owner")}
        versions = []
        for v in self._all("SELECT n, hash, at, who, title, different, checked FROM versions WHERE app = ? ORDER BY n DESC LIMIT 200", (app_id,)):
            looked = self._one("SELECT shots FROM checks WHERE hash = ?", (v["hash"],))
            versions.append({"n": v["n"], "at": v["at"], "by": v["who"], "title": v["title"], "different": json.loads(v["different"]), "live": v["n"] == row["live"], "picture": v["hash"] if looked and json.loads(looked["shots"]) else "", "accepted": json.loads(v["checked"]).get("accepted") or []})
        out["versions"] = versions
        out["moves"] = [dict(m) for m in self._all("SELECT at, who, what, n FROM moves WHERE app = ? ORDER BY id DESC LIMIT 50", (app_id,))]
        if who.role == "viewer":
            return out
        body = self.draft(app_id)
        steps = [r["n"] for r in self._all("SELECT n FROM steps WHERE app = ? ORDER BY n", (app_id,))]
        out["draft"] = {
            **{k: body.get(k) for k in ("n", "at", "by", "words", "hash", "wrong", "left", "wrote", "day", "asks")}, "spec": body.get("spec"), "size": sum(f["size"] for f in body["files"]), "files": len(body["files"]), "first": body["first"],
            "can_undo": steps[0] < body["n"], "can_redo": steps[-1] > body["n"], "check": self.looked(body["hash"]), "different": self.differs(app_id, body, row["live"]), "is_live": whole["live_hash"] == body["hash"],
        }  # fmt: skip
        out["pictures"] = [{"id": p["sha"], "name": p["name"]} for p in self._all("SELECT sha, name FROM pictures WHERE app = ? ORDER BY at", (app_id,))]
        return out

    # -- pictures for a gallery ----------------------------------------------------------------------------------------------------------------------

    def add_picture(self, app_id: str, name: str, data: bytes, who: Person) -> str:
        self.row(app_id, who, change=True)
        if len(self._all("SELECT 1 FROM pictures WHERE app = ?", (app_id,))) >= MOST_PICTURES:
            raise AppError(f"A page takes up to {MOST_PICTURES} pictures.")
        sha = self.keep(small_picture(data))
        shown = re.sub(r"[_-]+", " ", re.sub(r"\.[A-Za-z0-9]{2,5}$", "", clean(name, 80))).strip()
        with self._write() as db:
            db.execute("INSERT OR IGNORE INTO pictures VALUES (?, ?, ?, ?)", (app_id, sha, secret_mask.kept(shown), _now()))
        return sha

    def pictures(self, app_id: str) -> dict[str, str]:
        return {r["sha"]: r["name"] for r in self._all("SELECT sha, name FROM pictures WHERE app = ? ORDER BY at", (app_id,))}

    # -- what the link shows ------------------------------------------------------------------------------------------------------------------------------

    def at_link(self, link: str, who: Person) -> tuple[sqlite3.Row, dict[str, Any]]:
        """The page behind a link and its live version. Not there, not live, put away and not yours are all the same answer."""
        row = self._one("SELECT a.* FROM links l JOIN apps a ON a.id = l.app WHERE l.name = ?", (str(link),))
        if row is None or row["gone_at"] or row["live"] is None or not self.opens(row, who):
            raise AppError(NOT_HERE, 404)
        return row, self.version(row["id"], row["live"])

    def let_in(self, app_id: str, digest: str, who: Person, session: str, *, live: bool = False) -> str:
        """A pass for the files of one page. A page in a sandbox sends no cookie, so its own files are asked for with this in their address.
        ``live``: made at the link, so it ends when the page is taken off its link. The maker's look at a draft goes on."""
        key = secrets.token_urlsafe(24)
        with self.lock:
            self.passes[key] = {"app": app_id, "hash": digest, "who": who, "session": session, "live": live, "until": time.monotonic() + PASS_S, "files": None}
            while len(self.passes) > MOST_PASSES:
                self.passes.popitem(last=False)
        return key

    def by_pass(self, link: str, key: str, path: str, alive: Callable[[str], bool]) -> dict[str, Any]:
        """One file of a page, for whoever holds its pass. It ends with the sign-in it was made in, and with the right to open the page."""
        with self.lock:
            found = self.passes.get(key)
        if found is None or found["until"] < time.monotonic() or (found["session"] and not alive(found["session"])):
            raise AppError(NOT_HERE, 404)
        row = self._one("SELECT a.* FROM links l JOIN apps a ON a.id = l.app WHERE l.name = ? AND a.id = ?", (link, found["app"]))
        if row is None or row["gone_at"] or (found["live"] and row["live"] is None) or not self.opens(row, found["who"]):
            raise AppError(NOT_HERE, 404)
        if found["files"] is None:
            body = next((json.loads(r["body"]) for table in ("versions", "steps") for r in self._all(f"SELECT body FROM {table} WHERE app = ? AND hash = ? LIMIT 1", (found["app"], found["hash"]))), None)
            if body is None:
                raise AppError(NOT_HERE, 404)
            found["files"] = {f["path"]: f for f in body["files"]}
        files: dict[str, dict[str, Any]] = found["files"]
        one = files.get(path)
        if one is None and (path == "" or path.endswith("/")):
            one = files.get(f"{path}index.html")
        if one is None:
            raise AppError("There is no file with that name in this page.", 404)
        return one


def _shas(body: Mapping[str, Any]) -> set[str]:
    return {f["sha"] for f in body["files"]} | ({body["page"]} if body.get("page") else set())


def _files_differ(old: Sequence[Mapping[str, Any]], new: Sequence[Mapping[str, Any]]) -> list[str]:
    a, b = ({f["path"]: f["sha"] for f in x} for x in (old, new))
    groups = [("New", [p for p in b if p not in a]), ("Changed", [p for p in b if p in a and a[p] != b[p]]), ("Gone", [p for p in a if p not in b])]
    return [f"{what}: {', '.join(sorted(names)[:5])}{f' and {len(names) - 5} more' if len(names) > 5 else ''}" for what, names in groups if names] or ["Another page opens first"]


def title_of(value: Any) -> str:
    return clean(secret_mask.kept(clean(value, 80)), 80) or "Page"


def link_of(title: str) -> str:
    """A title as a part of an address. What has no plain letters becomes ``page``."""
    flat = unicodedata.normalize("NFKD", title.casefold()).encode("ascii", "ignore").decode()
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9]+", "-", flat)).strip("-")[:40].strip("-") or "page"


def small_picture(data: bytes, edge: int = 1600) -> bytes:
    """A new picture made from the given one: no place where it was taken, no name of a phone, nothing hidden behind it."""
    import io

    from PIL import Image, ImageOps

    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as opened:
            if opened.width * opened.height > 80_000_000:
                raise AppError("This picture is too large. Use one of at most 80 million points.")
            made = ImageOps.exif_transpose(opened)
            if made.mode in {"RGBA", "LA", "P"}:
                made = Image.alpha_composite(Image.new("RGBA", made.size, "white"), made.convert("RGBA"))
            made = made.convert("RGB")
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001 - a broken picture fails in many ways, and each means the same to a person
        raise AppError("This picture could not be read. Use a JPEG, PNG or WebP picture.") from exc
    made.thumbnail((edge, edge), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    made.save(out, "JPEG", quality=82, optimize=True)
    return out.getvalue()


# -- the pages of the open company -------------------------------------------------------------------------------------------------------------------

_CURRENT: Apps | None = None
_guard = threading.Lock()


def prepare(folder: Path) -> Apps:
    """Another company's pages, ready to use. Nothing changes until ``put``."""
    return _CURRENT if _CURRENT is not None and _CURRENT.folder == Path(folder) else Apps(folder)


def put(apps: Apps) -> None:
    global _CURRENT
    with _guard:
        _CURRENT = apps


def configure(folder: Path) -> Apps:
    apps = prepare(folder)
    put(apps)
    return apps


def current() -> Apps:
    if _CURRENT is not None:
        return _CURRENT
    from CortexOS.crew.config import load_settings

    return configure(load_settings().data_dir)


# -- what a helper may do ------------------------------------------------------------------------------------------------------------------------------

_TEXT = {"type": "string"}


def _spec(name: str, description: str, required: list[str], **props: Any) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {"type": "object", "properties": props, "required": required}}}


TOOLS: list[dict[str, Any]] = [
    _spec(
        "app_make",
        "Make a small web page or tool for the company from a sentence: a price calculator, a list to look things up in, key figures with a chart, steps, contact lines. It uses the company's own tables and figures. "
        "You get a draft and its address. Nobody can open it until the person looks at it and presses Ship: say so, and never say that it is online. To change a page you made, give its id.",
        ["ask"], ask={**_TEXT, "description": "What the page is for and what must be on it, in the person's own words, with every figure and name they gave"},
        use={"type": "array", "items": _TEXT, "description": "Names of tables or figures to use. Leave it out to let Netie choose"}, id={**_TEXT, "description": "The page to change. Leave it out for a new one"},
    ),
    _spec("app_state", "What a page of the company is like now: draft or live, which version, what its check found and what is different. Leave id out for a list. Read this before you say that a page is live.", [], id=_TEXT),
]  # fmt: skip
TOOL_NAMES = frozenset(t["function"]["name"] for t in TOOLS)


def _id(value: Any) -> str:
    return re.sub(r"[^0-9a-f]", "", str(value or ""))[:12]


def name_of(app_id: Any) -> str:
    """The title of a page that everybody here may open, else nothing."""
    row = current()._one("SELECT title FROM apps WHERE id = ? AND audience = ?", (_id(app_id), COMPANY))
    return str(row["title"]) if row else ""


def of_company(app_id: Any) -> bool:
    """Whether everybody here may open this page, so that a change to it is for everybody to see."""
    return bool(name_of(app_id))


def run_tool(name: str, args: Any, who: str) -> str:
    """``who`` is the helper. In a private thread (``outputs.PRIVATE_TO``) the page is that person's alone."""
    from CortexOS.crew import apps_make, bots, outputs

    if not bots.customer_mode() or name not in TOOL_NAMES:
        return f"DENIED: there is no tool named {clean(name, 60)!r} here"
    args = args if isinstance(args, Mapping) else {}
    owner = outputs.PRIVATE_TO.get() or outputs.giver()
    me = Person(owner or ALONE, clean(who, 80) or "Helper", "member")
    apps = current()
    app_id = _id(args.get("id"))
    try:
        if name == "app_state":
            return _state(apps, app_id, me)
        ask = str(args.get("ask") or "").strip()
        if not ask:
            return "DENIED: say what the page is for."
        maker = apps_make.current()
        if app_id:
            apps.row(app_id, me, change=True)
            made = maker.change(app_id, apps.draft(app_id)["n"], ask, me)
        else:
            made = maker.make(ask, me, use=[str(u) for u in args["use"]] if isinstance(args.get("use"), list) else None, company=not outputs.PRIVATE_TO.get())
            app_id = made["id"]
        seen = apps.view(app_id, me)
        said = "".join(f"\n- {x}" for x in seen["draft"]["left"] or [])
        return f"DRAFT, not online: {seen['title']}, at #/apps/{app_id} (id {app_id}). {made['done']}" + (f"\nLeft out:{said}" if said else "") + "\nThe person looks at it there and presses Ship. Only then does it have a link that works."
    except (AppError, sqlite3.Error) as exc:
        return f"DENIED: {exc}" if isinstance(exc, AppError) else "DENIED: the pages could not be used just now"


def _state(apps: Apps, app_id: str, me: Person) -> str:
    if not app_id:
        rows = apps.listing(me, limit=60)["items"]
        return "\n".join(f"{r['title']} (id {r['id']}): {'version ' + str(r['live']) + ' is live at ' + r['address'] if r['live'] else 'a draft, not online'}{', changed since' if r['changed'] else ''}" for r in rows) or "There are no pages yet."
    seen = apps.view(app_id, me)
    out = [f"{seen['title']}: " + (f"version {seen['live']} is live at {seen['address']}, for {'the company' if seen['audience'] == COMPANY else 'its maker alone'}." if seen["live"] else "a draft. It is NOT online.")]
    if seen["draft"]["different"] and seen["live"]:
        out.append("Changed since, and not shipped: " + "; ".join(seen["draft"]["different"][:6]))
    for x in (seen["draft"]["check"] or {"lines": []})["lines"]:
        out.append(f"- {x['title']}: {'yes' if x['ok'] else 'NOT LOOKED AT' if x['ok'] is None else 'NO'}. {x['said']}")
    if not seen["draft"]["check"]:
        out.append("Its draft was not checked yet.")
    return "\n".join(out)
