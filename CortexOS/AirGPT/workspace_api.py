"""OpenIDE workspace: repo bind, path-jailed filesystem, checkpoints."""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path

from config import DATA_DIR

WORKSPACE_FILE = DATA_DIR / "workspace.json"
CHECKPOINT_DIR = DATA_DIR / "checkpoints"
DENY_NAMES = frozenset(
    {
        "env.local",
        ".env",
        "license.json",
        "agents.db",
        "clipdrop.db",
    }
)


def _load() -> dict:
    if WORKSPACE_FILE.is_file():
        try:
            return json.loads(WORKSPACE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _save(data: dict) -> dict:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    WORKSPACE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return data


def get_workspace() -> dict:
    d = _load()
    root = str(d.get("root") or "")
    if root and Path(root).is_dir():
        return {"ok": True, "root": root, "name": d.get("name") or Path(root).name}
    return {"ok": False, "root": "", "name": ""}


def open_workspace(path: str, *, name: str = "") -> dict:
    p = Path(path).resolve()
    if not p.is_dir():
        return {"ok": False, "error": "not a directory"}
    data = {"root": str(p), "name": (name or p.name)[:120], "opened_at": time.time()}
    _save(data)
    return {"ok": True, **data}


def _root() -> Path | None:
    ws = get_workspace()
    if not ws.get("ok"):
        return None
    return Path(ws["root"]).resolve()


def resolve_rel(rel: str) -> tuple[Path | None, str | None]:
    root = _root()
    if not root:
        return None, "no workspace open"
    rel = (rel or "").replace("\\", "/").lstrip("/")
    if ".." in rel.split("/"):
        return None, "path escape denied"
    target = (root / rel).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        return None, "path escape denied"
    if target.name in DENY_NAMES:
        return None, "path denied"
    return target, None


def list_tree(rel: str = "", *, max_depth: int = 6) -> dict:
    root = _root()
    if not root:
        return {"ok": False, "error": "no workspace", "entries": []}
    base, err = resolve_rel(rel)
    if err or not base:
        return {"ok": False, "error": err or "invalid path", "entries": []}
    if not base.is_dir():
        return {"ok": False, "error": "not a directory", "entries": []}

    def walk(dir_path: Path, depth: int) -> list[dict]:
        out: list[dict] = []
        if depth > max_depth:
            return out
        try:
            items = sorted(dir_path.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
        except OSError:
            return out
        for p in items:
            if p.name.startswith(".") and p.name not in (".airgpt",):
                continue
            if p.name in DENY_NAMES:
                continue
            rel_p = str(p.relative_to(root)).replace("\\", "/")
            if p.is_dir():
                out.append({"name": p.name, "path": rel_p, "type": "dir", "children": walk(p, depth + 1)})
            else:
                try:
                    out.append({"name": p.name, "path": rel_p, "type": "file", "size": p.stat().st_size})
                except OSError:
                    pass
        return out

    return {"ok": True, "root": str(root), "path": rel, "entries": walk(base, 0)}


def read_file(rel: str, *, max_bytes: int = 512_000) -> dict:
    target, err = resolve_rel(rel)
    if err or not target:
        return {"ok": False, "error": err or "invalid"}
    if not target.is_file():
        return {"ok": False, "error": "not a file"}
    try:
        data = target.read_bytes()[:max_bytes]
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return {"ok": False, "error": "binary file"}
        return {"ok": True, "path": rel, "content": text, "truncated": target.stat().st_size > max_bytes}
    except OSError as e:
        return {"ok": False, "error": str(e)[:200]}


def write_file(rel: str, content: str, *, apply: bool = True) -> dict:
    target, err = resolve_rel(rel)
    if err or not target:
        return {"ok": False, "error": err or "invalid"}
    if not apply:
        return {"ok": True, "preview": True, "path": rel, "bytes": len(content or "")}
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content or "", encoding="utf-8")
        return {"ok": True, "path": rel, "bytes": len(content or "")}
    except OSError as e:
        return {"ok": False, "error": str(e)[:200]}


def patch_file(rel: str, old: str, new: str, *, apply: bool = True) -> dict:
    rf = read_file(rel)
    if not rf.get("ok"):
        return rf
    content = rf.get("content") or ""
    if old not in content:
        return {"ok": False, "error": "old text not found"}
    updated = content.replace(old, new, 1)
    diff = {"path": rel, "before_len": len(content), "after_len": len(updated)}
    if not apply:
        return {"ok": True, "preview": True, "diff": diff, "content": updated}
    return {**write_file(rel, updated, apply=True), "diff": diff}


def search_files(query: str, *, glob_pat: str = "**/*") -> dict:
    root = _root()
    if not root:
        return {"ok": False, "error": "no workspace", "matches": []}
    q = (query or "").lower()
    matches: list[dict] = []
    try:
        for p in root.glob(glob_pat):
            if not p.is_file() or p.name in DENY_NAMES:
                continue
            if p.name.startswith("."):
                continue
            try:
                text = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if q in text.lower():
                rel_p = str(p.relative_to(root)).replace("\\", "/")
                idx = text.lower().find(q)
                matches.append({"path": rel_p, "excerpt": text[max(0, idx - 40) : idx + 120]})
            if len(matches) >= 40:
                break
    except OSError:
        pass
    return {"ok": True, "matches": matches}


def find_paths(query: str, *, limit: int = 30) -> dict:
    """Filename / relative-path matcher for @file picker."""
    root = _root()
    if not root:
        return {"ok": False, "error": "no workspace", "matches": []}
    q = (query or "").lower().replace("\\", "/")
    matches: list[dict] = []
    try:
        for p in root.rglob("*"):
            if not p.is_file() or p.name in DENY_NAMES or p.name.startswith("."):
                continue
            rel_p = str(p.relative_to(root)).replace("\\", "/")
            if not q or q in rel_p.lower() or q in p.name.lower():
                matches.append({"path": rel_p, "name": p.name})
            if len(matches) >= limit:
                break
    except OSError:
        pass
    return {"ok": True, "matches": matches}


def glob_paths(pattern: str) -> dict:
    root = _root()
    if not root:
        return {"ok": False, "error": "no workspace", "paths": []}
    paths: list[str] = []
    try:
        for p in root.glob(pattern or "**/*"):
            if p.is_file() and p.name not in DENY_NAMES:
                paths.append(str(p.relative_to(root)).replace("\\", "/"))
            if len(paths) >= 200:
                break
    except OSError:
        pass
    return {"ok": True, "paths": paths}


def checkpoint_create(label: str = "") -> dict:
    root = _root()
    if not root:
        return {"ok": False, "error": "no workspace"}
    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
    cid = f"cp_{int(time.time())}"
    dest = CHECKPOINT_DIR / cid
    try:
        shutil.copytree(root, dest, ignore=shutil.ignore_patterns("__pycache__", "node_modules", ".git"), dirs_exist_ok=True)
        meta = {"id": cid, "label": (label or "")[:120], "root": str(root), "created_at": time.time()}
        (CHECKPOINT_DIR / f"{cid}.json").write_text(json.dumps(meta), encoding="utf-8")
        return {"ok": True, **meta}
    except OSError as e:
        return {"ok": False, "error": str(e)[:200]}


def rules_text() -> str:
    root = _root()
    if not root:
        return ""
    rules = root / ".airgpt" / "rules.md"
    if rules.is_file():
        try:
            return rules.read_text(encoding="utf-8")[:8000]
        except OSError:
            pass
    return ""
