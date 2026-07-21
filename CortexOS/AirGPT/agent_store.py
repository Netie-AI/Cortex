"""SQLite store for Cortex agents, runs, links, and memory backend choice."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from config import DATA_DIR

DB_PATH = DATA_DIR / "agents.db"


def _conn() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def init() -> None:
    with _conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS agents (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              name TEXT NOT NULL,
              kind TEXT DEFAULT 'special',
              skill_pack TEXT DEFAULT '',
              tools TEXT DEFAULT '[]',
              memory_scope TEXT DEFAULT 'project',
              project_id INTEGER DEFAULT 0,
              config TEXT DEFAULT '{}',
              created_at REAL,
              updated_at REAL
            );
            CREATE TABLE IF NOT EXISTS agent_runs (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              agent_id INTEGER NOT NULL,
              status TEXT DEFAULT 'queued',
              prompt TEXT DEFAULT '',
              result TEXT DEFAULT '',
              error TEXT DEFAULT '',
              audit_ref TEXT DEFAULT '',
              created_at REAL,
              finished_at REAL
            );
            CREATE TABLE IF NOT EXISTS agent_links (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              a_id INTEGER NOT NULL,
              b_id INTEGER NOT NULL,
              relation TEXT DEFAULT 'a2a',
              created_at REAL
            );
            CREATE TABLE IF NOT EXISTS memory_meta (
              key TEXT PRIMARY KEY,
              value TEXT DEFAULT ''
            );
            """
        )
        row = conn.execute("SELECT value FROM memory_meta WHERE key='backend'").fetchone()
        if not row:
            conn.execute(
                "INSERT INTO memory_meta(key,value) VALUES('backend',?)",
                ("local_vault",),
            )


def create_agent(
    name: str,
    *,
    kind: str = "special",
    skill_pack: str = "",
    tools: list | None = None,
    memory_scope: str = "project",
    project_id: int = 0,
    config: dict | None = None,
) -> dict:
    init()
    now = time.time()
    with _conn() as conn:
        cur = conn.execute(
            "INSERT INTO agents(name,kind,skill_pack,tools,memory_scope,project_id,config,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (
                (name or "Agent")[:80],
                (kind or "special")[:40],
                (skill_pack or "")[:120],
                json.dumps(tools or ["vault_read", "vault_write", "audit_append", "session_summarize", "web_search"]),
                (memory_scope or "project")[:40],
                int(project_id or 0),
                json.dumps(config or {}),
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM agents WHERE id=?", (cur.lastrowid,)).fetchone()
        return _agent_row(row)


def list_agents(limit: int = 100) -> list[dict]:
    init()
    with _conn() as conn:
        rows = conn.execute(
            "SELECT * FROM agents ORDER BY updated_at DESC LIMIT ?",
            (min(limit, 200),),
        ).fetchall()
        return [_agent_row(r) for r in rows]


def get_agent(agent_id: int) -> dict | None:
    init()
    with _conn() as conn:
        row = conn.execute("SELECT * FROM agents WHERE id=?", (int(agent_id),)).fetchone()
        return _agent_row(row) if row else None


def create_run(agent_id: int, prompt: str) -> dict:
    init()
    now = time.time()
    with _conn() as conn:
        cur = conn.execute(
            "INSERT INTO agent_runs(agent_id,status,prompt,created_at) VALUES(?,?,?,?)",
            (int(agent_id), "running", (prompt or "")[:4000], now),
        )
        row = conn.execute("SELECT * FROM agent_runs WHERE id=?", (cur.lastrowid,)).fetchone()
        return dict(row)


def claim_run(run_id: int) -> dict:
    """Mark a queued run as running so the worker does not re-pick it."""
    init()
    with _conn() as conn:
        conn.execute(
            "UPDATE agent_runs SET status=? WHERE id=? AND status IN ('queued','awaiting_human')",
            ("running", int(run_id)),
        )
        row = conn.execute("SELECT * FROM agent_runs WHERE id=?", (int(run_id),)).fetchone()
        return dict(row) if row else {}


def finish_run(run_id: int, *, status: str, result: str = "", error: str = "", audit_ref: str = "") -> dict:
    init()
    with _conn() as conn:
        conn.execute(
            "UPDATE agent_runs SET status=?, result=?, error=?, audit_ref=?, finished_at=? WHERE id=?",
            (
                status[:40],
                (result or "")[:20000],
                (error or "")[:2000],
                (audit_ref or "")[:200],
                time.time(),
                int(run_id),
            ),
        )
        row = conn.execute("SELECT * FROM agent_runs WHERE id=?", (int(run_id),)).fetchone()
        return dict(row) if row else {}


def list_runs(agent_id: int | None = None, limit: int = 50) -> list[dict]:
    init()
    with _conn() as conn:
        if agent_id:
            rows = conn.execute(
                "SELECT * FROM agent_runs WHERE agent_id=? ORDER BY id DESC LIMIT ?",
                (int(agent_id), min(limit, 200)),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM agent_runs ORDER BY id DESC LIMIT ?",
                (min(limit, 200),),
            ).fetchall()
        return [dict(r) for r in rows]


def link_agents(a_id: int, b_id: int, relation: str = "a2a") -> dict:
    init()
    with _conn() as conn:
        cur = conn.execute(
            "INSERT INTO agent_links(a_id,b_id,relation,created_at) VALUES(?,?,?,?)",
            (int(a_id), int(b_id), (relation or "a2a")[:40], time.time()),
        )
        return {"ok": True, "id": cur.lastrowid, "a_id": a_id, "b_id": b_id, "relation": relation}


def list_links() -> list[dict]:
    init()
    with _conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM agent_links ORDER BY id DESC LIMIT 200").fetchall()]


def memory_overview() -> dict:
    init()
    with _conn() as conn:
        backend = conn.execute("SELECT value FROM memory_meta WHERE key='backend'").fetchone()
        backend_val = backend["value"] if backend else "local_vault"
    wings: list[dict] = []
    try:
        import vault as vault_mod

        wings = vault_mod.list_wings(80)
    except Exception:
        vault_dir = DATA_DIR / "vault"
        if vault_dir.is_dir():
            for p in sorted(vault_dir.rglob("*.md"))[:80]:
                try:
                    wings.append(
                        {
                            "path": str(p.relative_to(DATA_DIR)).replace("\\", "/"),
                            "bytes": p.stat().st_size,
                            "mtime": p.stat().st_mtime,
                            "wing": "/rooms/" in str(p).replace("\\", "/"),
                        }
                    )
                except Exception:
                    pass
    wing_count = sum(1 for w in wings if w.get("wing"))
    return {
        "backend": backend_val,
        "items": wings,
        "count": len(wings),
        "wing_drawers": wing_count,
        "layout": "data/vault/{project}/rooms/{topic}/",
    }


def set_memory_backend(backend: str) -> dict:
    init()
    backend = (backend or "local_vault").strip()[:60]
    if backend not in ("local_vault", "project_wing"):
        backend = "local_vault"
    with _conn() as conn:
        conn.execute(
            "INSERT INTO memory_meta(key,value) VALUES('backend',?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (backend,),
        )
    return {"ok": True, "backend": backend}


def _agent_row(row: sqlite3.Row) -> dict:
    d = dict(row)
    try:
        d["tools"] = json.loads(d.get("tools") or "[]")
    except Exception:
        d["tools"] = []
    try:
        d["config"] = json.loads(d.get("config") or "{}")
    except Exception:
        d["config"] = {}
    return d


init()
