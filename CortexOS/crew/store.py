"""SQLite store for crew state - spaces, agents, messages, runs, confirms.

Single local operator, so one connection guarded by a lock is enough; WAL
keeps the UI's reads from blocking a writing run. All writes go through this
module so message ``seq`` stays a per-space total order the UI can page on.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from CortexOS.crew import secret_mask, sqlite_columns

_SCHEMA = """
CREATE TABLE IF NOT EXISTS spaces (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    ord INTEGER NOT NULL,
    model TEXT,
    system_prompt TEXT,
    archived INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY,
    space_id TEXT NOT NULL,
    name TEXT NOT NULL,
    icon TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT '',
    role_prompt TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'idle',
    spawned_by TEXT,
    allow_tools TEXT NOT NULL DEFAULT '',
    deny_tools TEXT NOT NULL DEFAULT '',
    capability TEXT NOT NULL DEFAULT '',
    verify INTEGER NOT NULL DEFAULT 0,
    verify_criteria TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    skills TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL DEFAULT 'active',
    goal_text TEXT NOT NULL DEFAULT '',
    stop_reason TEXT NOT NULL DEFAULT '',
    alive INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    UNIQUE (space_id, name)
);
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    space_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    role TEXT NOT NULL,
    agent_id TEXT,
    to_agent_id TEXT,
    content TEXT NOT NULL,
    meta TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (space_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_messages_space_seq ON messages (space_id, seq);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    space_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    stats TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS tool_marks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    space_id TEXT NOT NULL,
    name TEXT NOT NULL,
    args TEXT NOT NULL,
    life TEXT NOT NULL,
    state TEXT NOT NULL,
    outcome TEXT
);
CREATE INDEX IF NOT EXISTS tool_marks_run ON tool_marks (run_id, name);
CREATE TABLE IF NOT EXISTS run_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    space_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    step INTEGER NOT NULL,
    kind TEXT NOT NULL,
    tool_call_id TEXT NOT NULL DEFAULT '',
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_run_steps_run ON run_steps (run_id, agent_id, id);
CREATE TABLE IF NOT EXISTS compactions (
    id TEXT PRIMARY KEY,
    space_id TEXT NOT NULL,
    through_seq INTEGER NOT NULL,
    dropped INTEGER NOT NULL,
    archive TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_compactions_space ON compactions (space_id, through_seq);
CREATE TABLE IF NOT EXISTS confirms (
    id TEXT PRIMARY KEY,
    space_id TEXT NOT NULL,
    run_id TEXT,
    agent_id TEXT,
    tool TEXT NOT NULL,
    args TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    decided_at TEXT
);
"""


def _dumps(value: Any) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=True)
    except (TypeError, ValueError):
        return ""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def _covered(value: Any) -> Any:
    """What a chat keeps, also of a file or a page that a tool read. A developer's own desk keeps it as it is."""
    return secret_mask.mask_all(value)[0] if os.environ.get("CREW_AUDIENCE", "").strip().lower() == "customer" else value


def _loads(text: str | None) -> Any:
    if not text:
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


class CrewStore:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(db_path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(_SCHEMA)
            self._migrate_agents()
            self._db.commit()

    def _migrate_agents(self) -> None:
        extras = (
            ("allow_tools", "TEXT NOT NULL DEFAULT ''"),
            ("deny_tools", "TEXT NOT NULL DEFAULT ''"),
            ("capability", "TEXT NOT NULL DEFAULT ''"),
            ("verify", "INTEGER NOT NULL DEFAULT 0"),
            ("verify_criteria", "TEXT NOT NULL DEFAULT ''"),
            ("model", "TEXT NOT NULL DEFAULT ''"),
            ("skills", "TEXT NOT NULL DEFAULT ''"),
            ("mode", "TEXT NOT NULL DEFAULT 'active'"),
            ("goal_text", "TEXT NOT NULL DEFAULT ''"),
            ("stop_reason", "TEXT NOT NULL DEFAULT ''"),
            ("alive", "INTEGER NOT NULL DEFAULT 1"),
        )
        for name, ddl in extras:
            sqlite_columns.add(self._db, "agents", name, ddl)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # -- spaces ------------------------------------------------------------

    def create_space(self, title: str = "General", space_id: str = "") -> dict[str, Any]:
        """``space_id``: an id somebody keeps something under already."""
        with self._lock:
            row = self._db.execute("SELECT COALESCE(MAX(ord), 0) + 1 FROM spaces").fetchone()
            space_id = space_id or _new_id()
            self._db.execute(
                "INSERT INTO spaces (id, title, ord, created_at) VALUES (?, ?, ?, ?)",
                (space_id, title, int(row[0]), _now()),
            )
            self._db.commit()
        space = self.get_space(space_id)
        assert space is not None
        return space

    def get_space(self, space_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM spaces WHERE id = ?", (space_id,)).fetchone()
        return dict(row) if row else None

    def list_spaces(self, include_archived: bool = False) -> list[dict[str, Any]]:
        q = "SELECT * FROM spaces"
        if not include_archived:
            q += " WHERE archived = 0"
        q += " ORDER BY ord ASC"
        with self._lock:
            rows = self._db.execute(q).fetchall()
        return [dict(r) for r in rows]

    def update_space(self, space_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {k: v for k, v in fields.items() if k in {"title", "ord", "model", "system_prompt"}}
        if allowed:
            sets = ", ".join(f"{k} = ?" for k in allowed)
            with self._lock:
                self._db.execute(
                    f"UPDATE spaces SET {sets} WHERE id = ?", (*allowed.values(), space_id)
                )
                self._db.commit()
        return self.get_space(space_id)

    def archive_space(self, space_id: str) -> None:
        with self._lock:
            self._db.execute("UPDATE spaces SET archived = 1 WHERE id = ?", (space_id,))
            self._db.commit()

    # -- agents ------------------------------------------------------------

    def upsert_agent(
        self,
        space_id: str,
        name: str,
        *,
        role_prompt: str = "",
        icon: str = "",
        color: str = "",
        spawned_by: str | None = None,
        allow_tools: Any = "",
        deny_tools: Any = "",
        capability: str = "",
        verify: bool = False,
        verify_criteria: Any = "",
        model: str = "",
        skills: Any = "",
        mode: str = "",
        goal_text: str = "",
    ) -> dict[str, Any]:
        allow_s = _dumps(allow_tools)
        deny_s = _dumps(deny_tools)
        crit_s = _dumps(verify_criteria)
        skills_s = _dumps(skills)
        model_s = (model or "").strip()
        if "grok" in model_s.lower() and "fast" in model_s.lower():
            model_s = "openai/grok-4.6"
        verify_i = 1 if verify else 0
        from CortexOS.crew.life import canonical_mode

        mode_s = canonical_mode(mode) if (mode or "").strip() else ""
        goal_s = (goal_text or "").strip()
        existing = self.get_agent_by_name(space_id, name)
        if existing is not None:
            patch: dict[str, Any] = {}
            if role_prompt and role_prompt != existing.get("role_prompt"):
                patch["role_prompt"] = role_prompt
            if allow_s and allow_s != (existing.get("allow_tools") or ""):
                patch["allow_tools"] = allow_s
            if deny_s and deny_s != (existing.get("deny_tools") or ""):
                patch["deny_tools"] = deny_s
            if capability and capability != (existing.get("capability") or ""):
                patch["capability"] = capability
            if verify_i and int(existing.get("verify") or 0) != verify_i:
                patch["verify"] = verify_i
            if crit_s and crit_s != (existing.get("verify_criteria") or ""):
                patch["verify_criteria"] = crit_s
            if model_s and model_s != (existing.get("model") or ""):
                patch["model"] = model_s
            if skills_s and skills_s != (existing.get("skills") or ""):
                patch["skills"] = skills_s
            if mode_s and mode_s != (existing.get("mode") or "active"):
                patch["mode"] = mode_s
            if goal_s and goal_s != (existing.get("goal_text") or ""):
                patch["goal_text"] = goal_s
            if patch:
                sets = ", ".join(f"{k} = ?" for k in patch)
                with self._lock:
                    self._db.execute(
                        f"UPDATE agents SET {sets} WHERE id = ?",
                        (*patch.values(), existing["id"]),
                    )
                    self._db.commit()
                existing.update(patch)
            return existing
        agent_id = _new_id()
        with self._lock:
            self._db.execute(
                "INSERT INTO agents (id, space_id, name, icon, color, role_prompt, spawned_by,"
                " allow_tools, deny_tools, capability, verify, verify_criteria, model, skills,"
                " mode, goal_text, created_at) VALUES"
                " (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    agent_id,
                    space_id,
                    name,
                    icon,
                    color,
                    role_prompt,
                    spawned_by,
                    allow_s,
                    deny_s,
                    capability,
                    verify_i,
                    crit_s,
                    model_s,
                    skills_s,
                    mode_s or "active",
                    goal_s,
                    _now(),
                ),
            )
            self._db.commit()
        agent = self.get_agent(agent_id)
        assert agent is not None
        return agent

    def rename_agent(self, space_id: str, old: str, new: str) -> dict[str, Any] | None:
        target = (new or "").strip()
        source = (old or "").strip()
        if not source or not target:
            return None
        if self.get_agent_by_name(space_id, target) is not None:
            return None
        row = self.get_agent_by_name(space_id, source)
        if row is None:
            return None
        with self._lock:
            self._db.execute("UPDATE agents SET name = ? WHERE id = ?", (target, row["id"]))
            self._db.commit()
        return self.get_agent(row["id"])

    def get_agent(self, agent_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
        return dict(row) if row else None

    def get_agent_by_name(self, space_id: str, name: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM agents WHERE space_id = ? AND name = ?", (space_id, name)
            ).fetchone()
        return dict(row) if row else None

    def list_agents(self, space_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM agents WHERE space_id = ? ORDER BY created_at ASC", (space_id,)
            ).fetchall()
        return [dict(r) for r in rows]

    def mark_agent_failed(self, agent_id: str, reason: str) -> dict[str, Any] | None:
        if self.get_agent(agent_id) is None:
            return None
        why = (reason or "").strip() or "failed"
        with self._lock:
            self._db.execute(
                "UPDATE agents SET status = 'failed', stop_reason = ? WHERE id = ?",
                (why, agent_id),
            )
            self._db.commit()
        return self.get_agent(agent_id)

    def set_agent_status(
        self, agent_id: str, status: str, *, remap_idle: bool = True
    ) -> dict[str, Any] | None:
        from CortexOS.crew.life import canonical_status, park_status

        row = self.get_agent(agent_id)
        if row is None:
            return None
        wanted = canonical_status(status)
        if remap_idle and wanted == "idle":
            wanted = park_status(row)
        with self._lock:
            self._db.execute("UPDATE agents SET status = ? WHERE id = ?", (wanted, agent_id))
            self._db.commit()
        return self.get_agent(agent_id)

    def set_agent_mode(
        self, agent_id: str, mode: str, goal_text: str | None = None
    ) -> dict[str, Any] | None:
        from CortexOS.crew.life import canonical_mode, park_status

        row = self.get_agent(agent_id)
        if row is None:
            return None
        mode_s = canonical_mode(mode)
        patch: dict[str, Any] = {"mode": mode_s}
        if goal_text is not None:
            patch["goal_text"] = (goal_text or "").strip()
        status = str(row.get("status") or "idle")
        if status in {"idle", "goal", "done"}:
            merged = dict(row)
            merged["mode"] = mode_s
            patch["status"] = park_status(merged)
        sets = ", ".join(f"{k} = ?" for k in patch)
        with self._lock:
            self._db.execute(
                f"UPDATE agents SET {sets} WHERE id = ?", (*patch.values(), agent_id)
            )
            self._db.commit()
        return self.get_agent(agent_id)

    def kill_agent(self, agent_id: str, reason: str) -> dict[str, Any] | None:
        if self.get_agent(agent_id) is None:
            return None
        why = (reason or "").strip() or "operator killed"
        with self._lock:
            self._db.execute(
                "UPDATE agents SET alive = 0, status = 'stopped', stop_reason = ? WHERE id = ?",
                (why, agent_id),
            )
            self._db.commit()
        return self.get_agent(agent_id)

    def clear_messages(self, space_id: str) -> None:
        """Drop the transcript. Agent rows (mode/goal) stay; that is crew memory.

        Compaction floors go with it: ``seq`` restarts at 1 after a clear, so a
        floor left behind would hide every new message below the old one.
        Archive files on disk are kept.
        """
        with self._lock:
            self._db.execute("DELETE FROM messages WHERE space_id = ?", (space_id,))
            self._db.execute("DELETE FROM compactions WHERE space_id = ?", (space_id,))
            self._db.commit()

    def reset_life_after_clear(self, space_id: str) -> list[dict[str, Any]]:
        """After chat clear: goal mode stays goal, everyone else parks idle.

        Stopped/failed rows keep their reason. Manager stays in the roster.
        """
        from CortexOS.crew.life import is_alive, park_status

        out: list[dict[str, Any]] = []
        for row in self.list_agents(space_id):
            if not is_alive(row):
                out.append(row)
                continue
            parked = self.set_agent_status(row["id"], park_status(row))
            out.append(parked or row)
        return out

    # -- messages ----------------------------------------------------------

    def add_message(
        self,
        space_id: str,
        role: str,
        content: str,
        *,
        agent_id: str | None = None,
        to_agent_id: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        content = _covered(content)
        with self._lock:
            row = self._db.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1 FROM messages WHERE space_id = ?", (space_id,)
            ).fetchone()
            msg_id = _new_id()
            self._db.execute(
                "INSERT INTO messages (id, space_id, seq, role, agent_id, to_agent_id, content,"
                " meta, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    msg_id,
                    space_id,
                    int(row[0]),
                    role,
                    agent_id,
                    to_agent_id,
                    content,
                    json.dumps(meta) if meta else None,
                    _now(),
                ),
            )
            self._db.commit()
        msg = self.get_message(msg_id)
        assert msg is not None
        return msg

    def read_now(self, msg_id: str) -> None:
        """A line that waited is read only now, so it stands behind what was said before that."""
        with self._lock:
            self._db.execute(
                "UPDATE messages SET created_at = ?, seq = (SELECT MAX(m.seq) + 1 FROM messages m WHERE m.space_id = messages.space_id) WHERE id = ?",
                (_now(), msg_id),
            )
            self._db.commit()

    def get_message(self, msg_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM messages WHERE id = ?", (msg_id,)).fetchone()
        if row is None:
            return None
        out = dict(row)
        out["meta"] = _loads(out.get("meta"))
        return out

    def list_messages(
        self, space_id: str, after: int = 0, limit: int = 500
    ) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM messages WHERE space_id = ? AND seq > ? ORDER BY seq ASC LIMIT ?",
                (space_id, after, limit),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["meta"] = _loads(d.get("meta"))
            out.append(d)
        return out

    def max_seq(self, space_id: str) -> int:
        """Highest message seq in a space, or 0 when it is empty.

        An agent rebuilding its context from the transcript uses this as the
        line between "already in my history" and "arrived while I was away".
        """
        with self._lock:
            row = self._db.execute(
                "SELECT COALESCE(MAX(seq), 0) FROM messages WHERE space_id = ?", (space_id,)
            ).fetchone()
        return int(row[0])

    def search(self, query: str, limit: int = 25) -> list[dict[str, Any]]:
        needle = (query or "").strip()
        if len(needle) < 2:
            return []
        like = f"%{needle}%"
        hits: list[dict[str, Any]] = []
        with self._lock:
            for row in self._db.execute(
                "SELECT id, title FROM spaces WHERE archived = 0 AND title LIKE ? LIMIT ?",
                (like, limit),
            ):
                hits.append(
                    {
                        "kind": "space",
                        "id": row["id"],
                        "title": row["title"],
                        "snippet": row["title"],
                        "space_id": row["id"],
                    }
                )
            for row in self._db.execute(
                "SELECT id, space_id, name FROM agents WHERE name LIKE ? LIMIT ?",
                (like, limit),
            ):
                hits.append(
                    {
                        "kind": "agent",
                        "id": row["id"],
                        "title": row["name"],
                        "snippet": row["name"],
                        "space_id": row["space_id"],
                    }
                )
            for row in self._db.execute(
                "SELECT id, space_id, role, content FROM messages WHERE content LIKE ? "
                "ORDER BY created_at DESC LIMIT ?",
                (like, limit),
            ):
                body = row["content"] or ""
                hits.append(
                    {
                        "kind": "message",
                        "id": row["id"],
                        "title": row["role"],
                        "snippet": body[:160],
                        "space_id": row["space_id"],
                    }
                )
        return hits[:limit]

    def last_user_seq(self, space_id: str) -> int:
        with self._lock:
            row = self._db.execute(
                "SELECT COALESCE(MAX(seq), 0) FROM messages WHERE space_id = ? AND role = 'user'",
                (space_id,),
            ).fetchone()
        return int(row[0])

    # -- runs --------------------------------------------------------------

    def create_run(self, space_id: str) -> dict[str, Any]:
        run_id = _new_id()
        with self._lock:
            self._db.execute(
                "INSERT INTO runs (id, space_id, started_at) VALUES (?, ?, ?)",
                (run_id, space_id, _now()),
            )
            self._db.commit()
        run = self.get_run(run_id)
        assert run is not None
        return run

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        out = dict(row)
        out["stats"] = _loads(out.get("stats")) or {}
        return out

    def update_run(
        self, run_id: str, *, status: str | None = None, stats: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        with self._lock:
            if status is not None:
                finished = _now() if status in {"done", "failed", "cancelled"} else None
                self._db.execute(
                    "UPDATE runs SET status = ?, finished_at = COALESCE(?, finished_at)"
                    " WHERE id = ?",
                    (status, finished, run_id),
                )
            if stats is not None:
                self._db.execute(
                    "UPDATE runs SET stats = ? WHERE id = ?", (json.dumps(stats), run_id)
                )
            self._db.commit()
        return self.get_run(run_id)

    def list_runs(self, space_id: str, limit: int = 30) -> list[dict[str, Any]]:
        """Newest first."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM runs WHERE space_id = ? ORDER BY rowid DESC LIMIT ?",
                (space_id, limit),
            ).fetchall()
        return [{**dict(r), "stats": _loads(r["stats"]) or {}} for r in rows]

    def runs_with_status(self, status: str) -> list[dict[str, Any]]:
        """Runs in one status, oldest first. ``running`` at startup = interrupted."""
        with self._lock:
            ids = [
                str(r[0])
                for r in self._db.execute(
                    "SELECT id FROM runs WHERE status = ? ORDER BY started_at ASC, rowid ASC",
                    (status,),
                ).fetchall()
            ]
        return [run for run in (self.get_run(i) for i in ids) if run is not None]

    # -- marks around a tool that has an effect ----------------------------

    def start_tool_mark(self, run_id: str, space_id: str, name: str, args: str, life: str) -> int:
        """Written and committed before the effect."""
        with self._lock:
            got = self._db.execute(
                "INSERT INTO tool_marks (run_id, space_id, name, args, life, state) VALUES (?, ?, ?, ?, ?, 'started')",
                (run_id, space_id, name, args, life),
            )
            self._db.commit()
        return int(got.lastrowid or 0)

    def finish_tool_mark(self, mark_id: int, outcome: str) -> None:
        with self._lock:
            self._db.execute("UPDATE tool_marks SET state = 'done', outcome = ? WHERE id = ?", (outcome, mark_id))
            self._db.commit()

    def drop_tool_mark(self, mark_id: int) -> None:
        with self._lock:
            self._db.execute("DELETE FROM tool_marks WHERE id = ?", (mark_id,))
            self._db.commit()

    def earlier_tool_mark(self, run_id: str, name: str, args: str, life: str, *, new: bool) -> dict[str, Any] | None:
        """The same call of this run made by a process that has since stopped. Unfinished ones count first.

        A call the model has only now asked for is also held by an unfinished one of the same tool,
        so that other words do not send it a second time.
        """
        with self._lock:
            row = self._db.execute(
                "SELECT state, outcome FROM tool_marks WHERE run_id = ? AND name = ? AND life != ?"
                " AND (args = ? OR (? AND state != 'done')) ORDER BY state = 'done', id DESC LIMIT 1",
                (run_id, name, life, args, int(new)),
            ).fetchone()
        return dict(row) if row else None

    def tell_tool_marks(self, run_id: str) -> list[dict[str, Any]]:
        """Calls left unfinished that the person has not been told about. Each is handed out once."""
        with self._lock:
            rows = [dict(r) for r in self._db.execute("SELECT id, name, args FROM tool_marks WHERE run_id = ? AND state = 'started'", (run_id,))]
            self._db.execute("UPDATE tool_marks SET state = 'unsure' WHERE run_id = ? AND state = 'started'", (run_id,))
            self._db.commit()
        return rows

    # -- run checkpoints ---------------------------------------------------

    def add_run_step(
        self,
        run_id: str,
        space_id: str,
        agent_id: str,
        *,
        step: int,
        kind: str,
        payload: dict[str, Any],
        tool_call_id: str = "",
    ) -> None:
        """Append one checkpoint row. Committed before the loop moves on.

        ``kind`` is ``call`` (the model asked for tools) or ``result`` (one tool
        finished). A run killed between two rows resumes after the last one.
        """
        if kind not in {"call", "result"}:
            raise ValueError(f"unknown run step kind {kind!r}")
        with self._lock:
            self._db.execute(
                "INSERT INTO run_steps (run_id, space_id, agent_id, step, kind, tool_call_id,"
                " payload, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    space_id,
                    agent_id,
                    int(step),
                    kind,
                    tool_call_id or "",
                    json.dumps(_covered(payload), ensure_ascii=True),
                    _now(),
                ),
            )
            self._db.commit()

    def list_run_steps(self, run_id: str, agent_id: str | None = None) -> list[dict[str, Any]]:
        """Checkpoint rows for a run (optionally one agent), in write order."""
        sql = "SELECT * FROM run_steps WHERE run_id = ?"
        params: tuple[Any, ...] = (run_id,)
        if agent_id is not None:
            sql += " AND agent_id = ?"
            params = (run_id, agent_id)
        with self._lock:
            rows = self._db.execute(sql + " ORDER BY id ASC", params).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["payload"] = _loads(d.get("payload")) or {}
            out.append(d)
        return out

    # -- compaction --------------------------------------------------------

    def add_compaction(
        self, space_id: str, *, through_seq: int, dropped: int, archive: str
    ) -> dict[str, Any]:
        """Record a compaction floor. Call only after the archive is on disk."""
        comp_id = _new_id()
        with self._lock:
            self._db.execute(
                "INSERT INTO compactions (id, space_id, through_seq, dropped, archive,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (comp_id, space_id, int(through_seq), int(dropped), archive, _now()),
            )
            self._db.commit()
        return {
            "id": comp_id,
            "space_id": space_id,
            "through_seq": int(through_seq),
            "dropped": int(dropped),
            "archive": archive,
        }

    def list_compactions(self, space_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM compactions WHERE space_id = ? ORDER BY through_seq ASC",
                (space_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def compaction_floor(self, space_id: str) -> int:
        """Highest archived ``seq`` in a space, or 0. Rows at or below it are archived."""
        with self._lock:
            row = self._db.execute(
                "SELECT COALESCE(MAX(through_seq), 0) FROM compactions WHERE space_id = ?",
                (space_id,),
            ).fetchone()
        return int(row[0])

    def messages_by_ids(self, space_id: str, ids: list[str]) -> list[dict[str, Any]]:
        """Full rows for the given ids, seq order. Missing ids are simply absent."""
        if not ids:
            return []
        marks = ",".join("?" for _ in ids)
        with self._lock:
            rows = self._db.execute(
                f"SELECT * FROM messages WHERE space_id = ? AND id IN ({marks})"  # noqa: S608
                " ORDER BY seq ASC",
                (space_id, *ids),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["meta"] = _loads(d.get("meta"))
            out.append(d)
        return out

    def usage_totals(self) -> dict[str, Any]:
        """Sum run stats for the HUD. Missing JSON is zero, never a crash."""
        with self._lock:
            rows = self._db.execute("SELECT stats FROM runs").fetchall()
        totals: dict[str, Any] = {
            "llm_calls": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "cost_usd": 0.0,
            "by_route": {},
        }
        routes: dict[str, dict[str, Any]] = {}
        for row in rows:
            stats = _loads(row[0]) or {}
            if not isinstance(stats, dict):
                continue
            totals["llm_calls"] += int(stats.get("llm_calls") or 0)
            totals["prompt_tokens"] += int(stats.get("prompt_tokens") or 0)
            totals["completion_tokens"] += int(stats.get("completion_tokens") or 0)
            try:
                totals["cost_usd"] = round(
                    float(totals["cost_usd"]) + float(stats.get("cost_usd") or 0.0), 6
                )
            except (TypeError, ValueError):
                pass
            by_route = stats.get("by_route") or {}
            if isinstance(by_route, dict):
                for name, slot in by_route.items():
                    if not isinstance(slot, dict):
                        continue
                    acc = routes.setdefault(
                        str(name),
                        {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cost_usd": 0.0},
                    )
                    acc["llm_calls"] += int(slot.get("llm_calls") or 0)
                    acc["prompt_tokens"] += int(slot.get("prompt_tokens") or 0)
                    acc["completion_tokens"] += int(slot.get("completion_tokens") or 0)
                    acc["cost_usd"] = round(
                        float(acc["cost_usd"]) + float(slot.get("cost_usd") or 0.0), 6
                    )
        totals["by_route"] = routes
        totals["tokens"] = int(totals["prompt_tokens"]) + int(totals["completion_tokens"])
        return totals

    # -- confirms ----------------------------------------------------------

    def create_confirm(
        self,
        space_id: str,
        *,
        run_id: str | None,
        agent_id: str | None,
        tool: str,
        args: dict[str, Any] | None,
    ) -> dict[str, Any]:
        confirm_id = _new_id()
        with self._lock:
            self._db.execute(
                "INSERT INTO confirms (id, space_id, run_id, agent_id, tool, args, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (confirm_id, space_id, run_id, agent_id, tool, json.dumps(args or {}), _now()),
            )
            self._db.commit()
        confirm = self.get_confirm(confirm_id)
        assert confirm is not None
        return confirm

    def get_confirm(self, confirm_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM confirms WHERE id = ?", (confirm_id,)).fetchone()
        if row is None:
            return None
        out = dict(row)
        out["args"] = _loads(out.get("args")) or {}
        return out

    def decide_confirm(
        self, confirm_id: str, approved: bool, *, takeover: bool = False
    ) -> dict[str, Any] | None:
        status = "takeover" if takeover else ("approved" if approved else "denied")
        with self._lock:
            self._db.execute(
                "UPDATE confirms SET status = ?, decided_at = ? WHERE id = ? AND status = 'pending'",
                (status, _now(), confirm_id),
            )
            self._db.commit()
        return self.get_confirm(confirm_id)

    def pending_confirms(self, space_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM confirms WHERE space_id = ? AND status = 'pending'"
                " ORDER BY created_at ASC",
                (space_id,),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["args"] = _loads(d.get("args")) or {}
            out.append(d)
        return out
