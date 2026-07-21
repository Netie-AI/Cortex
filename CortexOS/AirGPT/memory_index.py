"""Chat memory index — MemPalace/mem0-style local layer.

Tiers (MEXT-inspired hot/warm/cold):
  hot   — next_action + session scratch in SQLite
  warm  — project goals + recent drawers
  cold  — vault wings on SSD + optional Chroma embeddings

Chroma is optional. Without it we use SQLite FTS + keyword wing search.
Never requires cloud mem0; local-first and Cortex-safe.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from config import DATA_DIR

MEM_DIR = DATA_DIR / "memory"
DB_PATH = MEM_DIR / "index.db"
CHROMA_DIR = MEM_DIR / "chroma"

# ---- Netie Memory Protocol v1 ----
# A precise, versioned entry shape layered on top of the existing `memories`
# table (see init()). Legacy rows (written before this protocol existed, or by
# callers that don't pass the new fields) are migrated on read — see
# to_protocol_entry()/_infer_proto_kind() — rather than requiring a data migration.
PROTOCOL_VERSION = 1
PROTOCOL_KINDS = ("fact", "preference", "project", "skill", "episode")

# Extra columns layered onto `memories` to carry protocol fields. Added via
# ALTER TABLE for pre-existing DBs (see _migrate_protocol_columns) so older
# installs upgrade in place without losing data.
_PROTOCOL_COLUMNS = {
    "proto_kind": "TEXT DEFAULT ''",
    "confidence": "REAL",
    "source_chat_id": "TEXT DEFAULT ''",
    "source_turn": "TEXT DEFAULT ''",
    "links": "TEXT DEFAULT '[]'",
}


def _conn() -> sqlite3.Connection:
    MEM_DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def init() -> None:
    with _conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS memories (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              kind TEXT NOT NULL,
              title TEXT DEFAULT '',
              body TEXT DEFAULT '',
              project TEXT DEFAULT '',
              session_id INTEGER DEFAULT 0,
              folder TEXT DEFAULT '',
              tags TEXT DEFAULT '[]',
              source TEXT DEFAULT 'user',
              created_at REAL,
              updated_at REAL,
              pinned INTEGER DEFAULT 0,
              proto_kind TEXT DEFAULT '',
              confidence REAL,
              source_chat_id TEXT DEFAULT '',
              source_turn TEXT DEFAULT '',
              links TEXT DEFAULT '[]'
            );
            CREATE INDEX IF NOT EXISTS idx_mem_sess ON memories(session_id);
            CREATE INDEX IF NOT EXISTS idx_mem_proj ON memories(project);
            CREATE INDEX IF NOT EXISTS idx_mem_kind ON memories(kind);
            CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
              title, body, folder, project, content='memories', content_rowid='id'
            );
            CREATE TABLE IF NOT EXISTS chat_folders (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              session_id INTEGER NOT NULL,
              project TEXT DEFAULT '',
              name TEXT NOT NULL,
              path TEXT DEFAULT '',
              created_at REAL,
              UNIQUE(session_id, name)
            );
            """
        )
        _migrate_protocol_columns(conn)


def _migrate_protocol_columns(conn: sqlite3.Connection) -> None:
    """Idempotently add Netie Memory Protocol columns to a pre-existing `memories`
    table. Fresh DBs already get these from the CREATE TABLE above; this only
    matters for DBs created before the protocol existed."""
    try:
        existing = {r["name"] for r in conn.execute("PRAGMA table_info(memories)").fetchall()}
    except sqlite3.OperationalError:
        return
    for col, decl in _PROTOCOL_COLUMNS.items():
        if col not in existing:
            try:
                conn.execute(f"ALTER TABLE memories ADD COLUMN {col} {decl}")
            except sqlite3.OperationalError:
                pass


def _row(r: sqlite3.Row | None) -> dict | None:
    if not r:
        return None
    d = dict(r)
    try:
        d["tags"] = json.loads(d.get("tags") or "[]")
    except Exception:
        d["tags"] = []
    return d


def add_memory(
    *,
    kind: str,
    title: str = "",
    body: str = "",
    project: str = "",
    session_id: int = 0,
    folder: str = "",
    tags: list | None = None,
    source: str = "user",
    pinned: bool = False,
    proto_kind: str = "",
    confidence: float | None = None,
    chat_id: str = "",
    turn: str | int | None = None,
    links: list | None = None,
) -> dict:
    """Create a memory row.

    `proto_kind`/`confidence`/`chat_id`/`turn`/`links` are the Netie Memory
    Protocol v1 fields (see to_protocol_entry/add_protocol_memory below). They
    are optional and additive — existing callers that only pass kind/title/
    body/... are unaffected and simply produce a row with empty protocol
    fields, which to_protocol_entry() migrates on read.
    """
    init()
    kind = (kind or "memory").strip()[:40]
    if kind not in ("memory", "next_action", "global_goal", "note", "file"):
        kind = "memory"
    proto_kind = (proto_kind or "").strip().lower()
    if proto_kind not in PROTOCOL_KINDS:
        proto_kind = ""
    if confidence is not None:
        try:
            confidence = max(0.0, min(1.0, float(confidence)))
        except (TypeError, ValueError):
            confidence = None
    now = time.time()
    title = (title or "").strip()[:200]
    body = (body or "").strip()[:8000]
    project = (project or "").strip()[:80]
    folder = (folder or "").strip()[:80]
    tags_s = json.dumps(tags or [])[:500]
    links_s = json.dumps(links or [])[:1000]
    chat_id = (chat_id or "").strip()[:120]
    turn_s = "" if turn is None else str(turn)[:40]
    with _conn() as conn:
        # Single active next_action / global_goal per scope
        if kind == "next_action" and session_id:
            conn.execute(
                "DELETE FROM memories WHERE kind='next_action' AND session_id=?",
                (int(session_id),),
            )
        if kind == "global_goal" and project:
            conn.execute(
                "DELETE FROM memories WHERE kind='global_goal' AND project=? AND session_id=0",
                (project,),
            )
        cur = conn.execute(
            """INSERT INTO memories(kind,title,body,project,session_id,folder,tags,source,created_at,updated_at,pinned,
                                     proto_kind,confidence,source_chat_id,source_turn,links)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                kind, title, body, project, int(session_id or 0), folder, tags_s, source, now, now, 1 if pinned else 0,
                proto_kind, confidence, chat_id, turn_s, links_s,
            ),
        )
        mid = int(cur.lastrowid)
        conn.execute(
            "INSERT INTO memories_fts(rowid,title,body,folder,project) VALUES(?,?,?,?,?)",
            (mid, title, body, folder, project),
        )
    item = get_memory(mid)
    _embed_upsert(item)
    # Mirror durable kinds into MemPalace wing drawers
    if kind in ("memory", "global_goal", "note") and project and body:
        try:
            import vault as vault_mod

            vault_mod.write_drawer(
                project=project,
                title=title or kind,
                body=body,
                room=folder or ("goals" if kind == "global_goal" else "general"),
                source="memory_index",
            )
        except Exception:
            pass
    return {"ok": True, "item": item}


def get_memory(mid: int) -> dict | None:
    init()
    with _conn() as conn:
        return _row(conn.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone())


def delete_memory(mid: int) -> dict:
    init()
    with _conn() as conn:
        conn.execute("DELETE FROM memories_fts WHERE rowid=?", (mid,))
        conn.execute("DELETE FROM memories WHERE id=?", (mid,))
    _embed_delete(mid)
    return {"ok": True}


def update_memory(mid: int, **fields: Any) -> dict:
    init()
    allowed = {
        "title", "body", "folder", "pinned", "tags",
        # Netie Memory Protocol v1 fields
        "confidence", "links", "proto_kind", "source_chat_id", "source_turn",
    }
    sets = []
    vals: list[Any] = []
    for k, v in fields.items():
        if k not in allowed:
            continue
        if k in ("tags", "links"):
            v = json.dumps(v or [])
        if k == "pinned":
            v = 1 if v else 0
        if k == "proto_kind":
            v = (v or "").strip().lower()
            if v not in PROTOCOL_KINDS:
                v = ""
        if k == "confidence" and v is not None:
            try:
                v = max(0.0, min(1.0, float(v)))
            except (TypeError, ValueError):
                continue
        sets.append(f"{k}=?")
        vals.append(v)
    if not sets:
        return {"ok": False, "error": "nothing to update"}
    sets.append("updated_at=?")
    vals.append(time.time())
    vals.append(mid)
    with _conn() as conn:
        conn.execute(f"UPDATE memories SET {', '.join(sets)} WHERE id=?", vals)
        row = conn.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
        if row:
            conn.execute("DELETE FROM memories_fts WHERE rowid=?", (mid,))
            conn.execute(
                "INSERT INTO memories_fts(rowid,title,body,folder,project) VALUES(?,?,?,?,?)",
                (mid, row["title"], row["body"], row["folder"], row["project"]),
            )
    item = get_memory(mid)
    _embed_upsert(item)
    return {"ok": True, "item": item}


def list_memories(
    *,
    session_id: int = 0,
    project: str = "",
    kind: str = "",
    limit: int = 40,
) -> list[dict]:
    init()
    q = "SELECT * FROM memories WHERE 1=1"
    args: list[Any] = []
    if session_id:
        q += " AND (session_id=? OR (session_id=0 AND project=?))"
        args.extend([int(session_id), project or ""])
    elif project:
        q += " AND project=?"
        args.append(project)
    if kind:
        q += " AND kind=?"
        args.append(kind)
    q += " ORDER BY pinned DESC, updated_at DESC LIMIT ?"
    args.append(max(1, min(limit, 200)))
    with _conn() as conn:
        return [_row(r) for r in conn.execute(q, args).fetchall() if _row(r)]


def search(query: str, *, project: str = "", session_id: int = 0, k: int = 8) -> list[dict]:
    """Hybrid: Chroma if available, else FTS, else vault keyword."""
    query = (query or "").strip()
    if len(query) < 2:
        return []
    hits = _embed_search(query, project=project, k=k)
    if hits:
        return hits
    init()
    out: list[dict] = []
    try:
        with _conn() as conn:
            rows = conn.execute(
                """SELECT m.* FROM memories_fts f
                   JOIN memories m ON m.id=f.rowid
                   WHERE memories_fts MATCH ?
                   ORDER BY rank LIMIT ?""",
                (query.replace('"', ""), k),
            ).fetchall()
            out = [_row(r) for r in rows if _row(r)]
    except Exception:
        out = []
    if not out:
        try:
            import vault as vault_mod

            for w in vault_mod.search_wings(query, project=project, k=k):
                out.append(
                    {
                        "id": 0,
                        "kind": "wing",
                        "title": w.get("name") or "",
                        "body": w.get("excerpt") or "",
                        "path": w.get("path"),
                        "score": w.get("score"),
                        "source": "mempalace",
                    }
                )
        except Exception:
            pass
    return out[:k]


def attach_folder(*, session_id: int, name: str, project: str = "", path: str = "") -> dict:
    init()
    name = (name or "").strip()[:80]
    if not name or not session_id:
        return {"ok": False, "error": "session_id and name required"}
    now = time.time()
    with _conn() as conn:
        conn.execute(
            """INSERT INTO chat_folders(session_id,project,name,path,created_at)
               VALUES(?,?,?,?,?)
               ON CONFLICT(session_id,name) DO UPDATE SET path=excluded.path""",
            (int(session_id), project or "", name, path or "", now),
        )
        # ensure wing room exists
        try:
            import vault as vault_mod

            vault_mod.wing_room_dir(project or "general", name)
        except Exception:
            pass
        rows = conn.execute(
            "SELECT * FROM chat_folders WHERE session_id=? ORDER BY created_at DESC",
            (int(session_id),),
        ).fetchall()
    return {"ok": True, "folders": [dict(r) for r in rows]}


def list_folders(session_id: int) -> list[dict]:
    init()
    if not session_id:
        return []
    with _conn() as conn:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM chat_folders WHERE session_id=? ORDER BY created_at DESC",
                (int(session_id),),
            ).fetchall()
        ]


def panel_payload(*, session_id: int = 0, project: str = "") -> dict:
    """Everything the chat glass panel needs in one shot."""
    init()
    project = project or "general"
    memories = [
        m
        for m in list_memories(session_id=session_id, project=project, limit=30)
        if m and m.get("kind") in ("memory", "note", "file")
    ]
    next_actions = [
        m
        for m in list_memories(session_id=session_id, project=project, kind="next_action", limit=5)
        if m
    ]
    # Prefer session next_action, else empty
    next_action = next((m for m in next_actions if m.get("session_id") == session_id), None) or (
        next_actions[0] if next_actions else None
    )
    goals_local = list_memories(project=project, kind="global_goal", limit=5)
    goals_file = {}
    try:
        import vault as vault_mod

        goals_file = vault_mod.get_goals(project)
        folders_wing = vault_mod.list_project_folders(project)
    except Exception:
        folders_wing = []
        goals_file = {}
    folders_chat = list_folders(session_id)
    engine = engine_status()
    return {
        "ok": True,
        "session_id": session_id,
        "project": project,
        "memories": memories[:20],
        "next_action": next_action,
        "global_goals": goals_local[:5],
        "goals": goals_file,
        "folders": folders_chat,
        "wing_folders": folders_wing,
        "engine": engine,
    }


def engine_status() -> dict:
    chroma = False
    try:
        import chromadb  # noqa: F401

        chroma = True
    except Exception:
        pass
    return {
        "backend": "chroma" if chroma else "sqlite_fts",
        "chroma": chroma,
        "mempalace": True,
        "mem0": False,  # cloud sync deferred; local index is mem0-shaped
        "path": str(MEM_DIR).replace("\\", "/"),
    }


def ingest_text(
    text: str,
    *,
    title: str = "",
    project: str = "",
    session_id: int = 0,
    folder: str = "inbox",
) -> dict:
    text = (text or "").strip()
    if not text:
        return {"ok": False, "error": "empty"}
    return add_memory(
        kind="memory",
        title=title or text[:60].replace("\n", " "),
        body=text,
        project=project,
        session_id=session_id,
        folder=folder or "inbox",
        source="drop",
    )


# ---- Optional Chroma embeddings ----

def _chroma():
    try:
        import chromadb
        from chromadb.config import Settings

        CHROMA_DIR.mkdir(parents=True, exist_ok=True)
        client = chromadb.PersistentClient(
            path=str(CHROMA_DIR),
            settings=Settings(anonymized_telemetry=False),
        )
        return client.get_or_create_collection("airgpt_memories")
    except Exception:
        return None


def _embed_upsert(item: dict | None) -> None:
    if not item or not item.get("id"):
        return
    col = _chroma()
    if not col:
        return
    doc = f"{item.get('title') or ''}\n{item.get('body') or ''}".strip()
    if not doc:
        return
    mid = str(item["id"])
    try:
        col.upsert(
            ids=[mid],
            documents=[doc[:6000]],
            metadatas=[
                {
                    "kind": item.get("kind") or "",
                    "project": item.get("project") or "",
                    "session_id": int(item.get("session_id") or 0),
                    "folder": item.get("folder") or "",
                }
            ],
        )
    except Exception:
        pass


def _embed_delete(mid: int) -> None:
    col = _chroma()
    if not col:
        return
    try:
        col.delete(ids=[str(mid)])
    except Exception:
        pass


def _embed_search(query: str, *, project: str = "", k: int = 8) -> list[dict]:
    col = _chroma()
    if not col:
        return []
    try:
        where = {"project": project} if project else None
        res = col.query(query_texts=[query], n_results=k, where=where)
        ids = (res.get("ids") or [[]])[0]
        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]
        out = []
        for i, mid in enumerate(ids):
            try:
                item = get_memory(int(mid))
            except Exception:
                item = None
            if item:
                item = dict(item)
                item["score"] = 1.0 - float(dists[i] if i < len(dists) else 0)
                item["source"] = "chroma"
                out.append(item)
            else:
                out.append(
                    {
                        "id": mid,
                        "kind": (metas[i] or {}).get("kind") or "memory",
                        "title": "",
                        "body": docs[i] if i < len(docs) else "",
                        "project": (metas[i] or {}).get("project") or "",
                        "source": "chroma",
                    }
                )
        return out
    except Exception:
        return []


def content_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8", errors="ignore")).hexdigest()[:16]


def carry_pack(*, project: str = "", session_id: int = 0, max_chars: int = 1200) -> str:
    """Compressed hot/warm memory for prompt injection (JEPA-light carry)."""
    init()
    parts: list[str] = []
    with _conn() as conn:
        rows = conn.execute(
            """SELECT kind,title,body,pinned,updated_at FROM memories
               WHERE (?='' OR project=?) AND (?=0 OR session_id=? OR kind='global_goal')
               ORDER BY pinned DESC, updated_at DESC LIMIT 12""",
            (project, project, int(session_id or 0), int(session_id or 0)),
        ).fetchall()
    used = 0
    for r in rows:
        kind = r["kind"] or "memory"
        title = (r["title"] or kind)[:80]
        body = (r["body"] or "").replace("\n", " ").strip()
        # Thin: keep short for non-pinned
        limit = 220 if r["pinned"] else 120
        snippet = body[:limit]
        line = f"- [{kind}] {title}: {snippet}"
        if used + len(line) > max_chars:
            break
        parts.append(line)
        used += len(line) + 1
    return "\n".join(parts)


def thin_memories(*, older_than_days: float = 14, keep_pinned: bool = True) -> dict:
    """Demote old memories to short cold summaries (forget mechanism)."""
    init()
    cutoff = time.time() - float(older_than_days) * 86400
    thinned = 0
    with _conn() as conn:
        rows = conn.execute(
            "SELECT id,title,body,pinned FROM memories WHERE updated_at<? AND kind IN ('memory','note')",
            (cutoff,),
        ).fetchall()
        for r in rows:
            if keep_pinned and r["pinned"]:
                continue
            body = (r["body"] or "").strip()
            if len(body) <= 160:
                continue
            summary = body[:140].rsplit(" ", 1)[0] + "…"
            conn.execute(
                "UPDATE memories SET body=?, updated_at=?, source='thinned' WHERE id=?",
                (summary, time.time(), r["id"]),
            )
            conn.execute(
                "INSERT INTO memories_fts(memories_fts, rowid, title, body, folder, project) VALUES('delete', ?, NULL, NULL, NULL, NULL)",
                (r["id"],),
            )
            try:
                conn.execute(
                    "INSERT INTO memories_fts(rowid,title,body,folder,project) SELECT id,title,body,folder,project FROM memories WHERE id=?",
                    (r["id"],),
                )
            except Exception:
                pass
            thinned += 1
    return {"ok": True, "thinned": thinned}


def forget_memories(*, older_than_days: float = 90, keep_pinned: bool = True) -> dict:
    """Hard-delete cold unpinned memories past retention."""
    init()
    cutoff = time.time() - float(older_than_days) * 86400
    deleted = 0
    with _conn() as conn:
        q = "SELECT id FROM memories WHERE updated_at<? AND kind IN ('memory','note','file')"
        if keep_pinned:
            q += " AND pinned=0"
        ids = [int(r["id"]) for r in conn.execute(q, (cutoff,)).fetchall()]
    for mid in ids:
        delete_memory(mid)
        deleted += 1
    return {"ok": True, "deleted": deleted}


# ---- Netie Memory Protocol v1: structured entries on top of `memories` ----
#
# Entry shape (precise, versioned):
#   {
#     "v": 1,
#     "id": "<memories.id as str>",
#     "kind": "fact" | "preference" | "project" | "skill" | "episode",
#     "text": "...",
#     "source": {"chat_id": "...", "turn": "..."},
#     "confidence": 0.0-1.0,
#     "created_at": ISO-8601 UTC,
#     "updated_at": ISO-8601 UTC,
#     "tags": [...],
#     "links": [...],
#   }
#
# Rows written before this protocol existed (or by callers that never pass
# proto_kind/confidence/chat_id/turn/links) are "legacy": to_protocol_entry()
# infers a kind and fills defaults for them on every read, so nothing needs a
# one-off data migration and nothing breaks.


def _iso(ts: float | None) -> str:
    try:
        return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        return datetime.now(tz=timezone.utc).isoformat()


def _infer_proto_kind(row: dict) -> str:
    """Migrate-on-read: map a legacy row's `kind`/`source` to a protocol kind."""
    kind = (row.get("kind") or "").lower()
    source = (row.get("source") or "").lower()
    if kind == "global_goal":
        return "project"
    if kind == "next_action":
        return "episode"
    if source == "chat_turn":
        return "episode"
    return "fact"


def to_protocol_entry(row: dict | None) -> dict:
    """Render a `memories` row (protocol-native or legacy) as a Netie Memory
    Protocol v1 entry. Tolerant of missing fields so old rows keep working."""
    if not row:
        return {}
    proto_kind = (row.get("proto_kind") or "").strip().lower()
    if proto_kind not in PROTOCOL_KINDS:
        proto_kind = _infer_proto_kind(row)
    text = (row.get("body") or row.get("title") or "").strip()
    conf_raw = row.get("confidence")
    try:
        confidence = 0.6 if conf_raw in (None, "") else max(0.0, min(1.0, float(conf_raw)))
    except (TypeError, ValueError):
        confidence = 0.6
    links_raw = row.get("links")
    if isinstance(links_raw, list):
        links = links_raw
    else:
        try:
            links = json.loads(links_raw or "[]")
            if not isinstance(links, list):
                links = []
        except Exception:
            links = []
    tags = row.get("tags")
    if not isinstance(tags, list):
        try:
            tags = json.loads(tags or "[]")
        except Exception:
            tags = []
    created_at = row.get("created_at") or row.get("updated_at") or time.time()
    updated_at = row.get("updated_at") or created_at
    return {
        "v": PROTOCOL_VERSION,
        "id": str(row.get("id") or ""),
        "kind": proto_kind,
        "text": text,
        "source": {
            "chat_id": row.get("source_chat_id") or "",
            "turn": row.get("source_turn") or "",
        },
        "confidence": round(confidence, 3),
        "created_at": _iso(created_at),
        "updated_at": _iso(updated_at),
        "tags": tags,
        "links": links,
    }


def add_protocol_memory(
    *,
    kind: str,
    text: str,
    chat_id: str = "",
    turn: str | int | None = None,
    confidence: float = 0.6,
    tags: list | None = None,
    links: list | None = None,
    project: str = "",
    session_id: int = 0,
    folder: str = "",
    pinned: bool = False,
    source: str = "auto",
) -> dict:
    """Add a Netie Memory Protocol v1 entry. Storage is the same `memories`
    table/thinning/search machinery as everything else — this just gives
    protocol-shaped writes a dedicated, precise entry point."""
    kind = (kind or "fact").strip().lower()
    if kind not in PROTOCOL_KINDS:
        kind = "fact"
    text = (text or "").strip()
    if not text:
        return {"ok": False, "error": "empty text"}
    result = add_memory(
        kind="memory",
        title=text[:80].replace("\n", " "),
        body=text,
        project=project,
        session_id=session_id,
        folder=folder or kind,
        tags=tags,
        source=source,
        pinned=pinned,
        proto_kind=kind,
        confidence=confidence,
        chat_id=chat_id,
        turn=turn,
        links=links,
    )
    if not result.get("ok"):
        return result
    return {"ok": True, "entry": to_protocol_entry(result["item"]), "item": result["item"]}


def list_protocol_memories(
    *,
    session_id: int = 0,
    project: str = "",
    proto_kind: str = "",
    limit: int = 40,
) -> list[dict]:
    """List memories rendered as Netie Memory Protocol v1 entries (legacy rows
    are migrated on read, see to_protocol_entry)."""
    rows = list_memories(session_id=session_id, project=project, limit=limit)
    entries = [to_protocol_entry(r) for r in rows]
    if proto_kind:
        proto_kind = proto_kind.strip().lower()
        entries = [e for e in entries if e.get("kind") == proto_kind]
    return entries


# ---- Cheap heuristic extraction (no LLM call) ----
# Regex/keyword patterns only. Good enough to catch the common "I always...",
# "I prefer...", "my X is Y", "I'm building/working on...", "I know how to..."
# phrasings without paying for a model call on every turn. See the module
# docstring below auto_update_from_chat() for where a real LLM extractor would
# slot in later.

_PREF_PATTERNS = (
    re.compile(r"\bi(?:'m| am)? (?:always|never)\b[^.?!\n]{3,140}", re.I),
    re.compile(r"\bi (?:prefer|like|love|enjoy|hate|dislike|really want|want)\b[^.?!\n]{3,140}", re.I),
    re.compile(r"\bplease (?:always|never)\b[^.?!\n]{3,140}", re.I),
)
_SKILL_PATTERNS = (
    re.compile(r"\bi (?:know how to|can|am good at|am skilled (?:at|in))\b[^.?!\n]{3,140}", re.I),
)
_PROJECT_PATTERNS = (
    re.compile(r"\b(?:i'?m|we'?re) (?:working on|building|developing|shipping)\b[^.?!\n]{3,140}", re.I),
    re.compile(r"\bthis project is\b[^.?!\n]{3,140}", re.I),
)
_FACT_PATTERNS = (
    re.compile(r"\bmy ([a-z0-9_' ]{2,30}?) (?:is|are|was|were)\b[^.?!\n]{1,140}", re.I),
)

# Order matters only for which kind wins when two patterns of different kinds
# would otherwise produce the exact same snippet text (rare); dedup below is
# per normalized snippet.
_EXTRACTORS: tuple[tuple[str, tuple[re.Pattern, ...]], ...] = (
    ("preference", _PREF_PATTERNS),
    ("skill", _SKILL_PATTERNS),
    ("project", _PROJECT_PATTERNS),
    ("fact", _FACT_PATTERNS),
)


def _normalize_text(s: str) -> str:
    s = re.sub(r"\s+", " ", (s or "").lower()).strip()
    return re.sub(r"[^a-z0-9 ]", "", s)


def _extract_candidates(text: str) -> list[tuple[str, str]]:
    """Return [(proto_kind, snippet), ...] heuristic matches found in `text`."""
    out: list[tuple[str, str]] = []
    if not text:
        return out
    seen: set[str] = set()
    for kind, patterns in _EXTRACTORS:
        for pat in patterns:
            for m in pat.finditer(text):
                snippet = m.group(0).strip(" .,-\t\n")
                if len(snippet) < 6:
                    continue
                norm = _normalize_text(snippet)
                if not norm or norm in seen:
                    continue
                seen.add(norm)
                out.append((kind, snippet[:200]))
    return out


def _closest_existing(norm_text: str, rows: list[dict], threshold: float = 0.82) -> dict | None:
    """Fuzzy-match (difflib) a normalized candidate against existing rows'
    body/title. Returns the best row at/above threshold, else None."""
    best: dict | None = None
    best_ratio = 0.0
    for row in rows:
        existing_norm = _normalize_text(row.get("body") or row.get("title") or "")
        if not existing_norm:
            continue
        ratio = SequenceMatcher(None, norm_text, existing_norm).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best = row
    return best if best is not None and best_ratio >= threshold else None


def auto_update_from_chat(
    chat_text: str,
    reply_text: str,
    chat_id: str,
    *,
    project: str = "",
    session_id: int = 0,
    turn: str | int | None = None,
    max_new: int = 5,
) -> list[dict]:
    """Cheap heuristic extraction of Netie Memory Protocol entries from one
    chat turn — no LLM call. Scans `chat_text` (the user's message, higher
    confidence) and `reply_text` (the assistant's reply, lower confidence) for
    preference ("I always/never/prefer/like..."), fact ("my X is Y"), project
    ("I'm building/working on...") and skill ("I know how to...") phrasings.

    New candidates are fuzzy-matched (difflib, see _closest_existing) against
    this project/session's existing memories; a close match bumps the
    existing row's confidence/updated_at instead of inserting a duplicate.
    Growth is capped at `max_new` newly-created entries per call — thinning
    of old entries is left entirely to thin_memories()/forget_memories(),
    which this function does not touch.

    Returns the list of protocol entries that were created or refreshed.
    """
    init()
    chat_id = (chat_id or "").strip()

    candidates: list[tuple[str, str, float]] = []
    for kind, snippet in _extract_candidates(chat_text or ""):
        candidates.append((kind, snippet, 0.65))
    for kind, snippet in _extract_candidates(reply_text or ""):
        candidates.append((kind, snippet, 0.45))  # assistant paraphrase: lower confidence
    if not candidates:
        return []

    existing = list_memories(session_id=session_id, project=project, limit=200)
    results: list[dict] = []
    seen_norm: set[str] = set()
    created = 0

    for kind, snippet, base_conf in candidates:
        norm = _normalize_text(snippet)
        if not norm or norm in seen_norm:
            continue
        seen_norm.add(norm)

        match = _closest_existing(norm, existing)
        if match:
            try:
                bumped = min(1.0, float(match.get("confidence") or base_conf) + 0.05)
            except (TypeError, ValueError):
                bumped = base_conf
            upd = update_memory(
                int(match["id"]),
                confidence=bumped,
                proto_kind=(match.get("proto_kind") or kind),
            )
            if upd.get("ok"):
                results.append(to_protocol_entry(upd["item"]))
            continue

        if created >= max_new:
            continue
        added = add_protocol_memory(
            kind=kind,
            text=snippet,
            chat_id=chat_id,
            turn=turn,
            confidence=base_conf,
            tags=["auto"],
            project=project,
            session_id=session_id,
            folder="auto",
            source="auto_chat",
        )
        if added.get("ok"):
            results.append(added["entry"])
            existing.append(added["item"])  # keep this call's dedup set current
            created += 1

    return results


# A future LLM-based extractor can slot in as a drop-in alternative (or
# fallback) to _extract_candidates(): same call signature in, same
# list[(proto_kind, snippet)] out — auto_update_from_chat()'s dedup/cap/write
# logic wouldn't need to change at all.


_KIND_LABELS = {
    "fact": "Facts",
    "preference": "Preferences",
    "project": "Projects",
    "skill": "Skills",
    "episode": "Episodes",
}


def export_markdown(*, project: str = "", session_id: int = 0, limit_per_kind: int = 50) -> str:
    """Render memory as organized, foldable markdown — the human-readable form
    of the Netie Memory Protocol. One `## <Kind>` section per protocol kind,
    each wrapped in a collapsible <details> block, entries as bullet lines
    with confidence + tags so the whole thing stays skimmable and precise."""
    init()
    fetch_limit = max(limit_per_kind * len(PROTOCOL_KINDS), 200)
    rows = list_memories(session_id=session_id, project=project, limit=fetch_limit)
    by_kind: dict[str, list[dict]] = {k: [] for k in PROTOCOL_KINDS}
    for row in rows:
        entry = to_protocol_entry(row)
        if entry:
            by_kind.setdefault(entry["kind"], []).append(entry)

    lines: list[str] = ["# Netie Memory Protocol — Export", ""]
    scope_bits = []
    if project:
        scope_bits.append(f"project: `{project}`")
    if session_id:
        scope_bits.append(f"session: `{session_id}`")
    if scope_bits:
        lines.append(f"_Scope: {', '.join(scope_bits)}_")
        lines.append("")

    for kind in PROTOCOL_KINDS:
        entries = sorted(by_kind.get(kind, []), key=lambda e: e.get("updated_at", ""), reverse=True)
        entries = entries[:limit_per_kind]
        label = _KIND_LABELS.get(kind, kind.title())
        lines.append(f"## {label} ({len(entries)})")
        lines.append("")
        lines.append("<details>")
        lines.append("<summary>Show entries</summary>")
        lines.append("")
        if not entries:
            lines.append("_none_")
        for e in entries:
            tags = ", ".join(e.get("tags") or []) or "—"
            conf = e.get("confidence", 0.0)
            text = (e.get("text") or "").replace("\n", " ").strip()
            updated = (e.get("updated_at") or "")[:10]
            lines.append(f"- {text}  _(confidence: {conf:.2f}, tags: {tags}, updated: {updated})_")
        lines.append("")
        lines.append("</details>")
        lines.append("")

    return "\n".join(lines).strip() + "\n"
