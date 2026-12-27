"""Collect Cortex SQLite ``_SCHEMA`` strings and apply each twice on one database."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def schemas(root: Path = ROOT) -> list[tuple[str, str]]:
    """Repo-relative path and CREATE script for every ``_SCHEMA`` string constant."""
    out: list[tuple[str, str]] = []
    for py in sorted((root / "CortexOS").rglob("*.py")):
        text = py.read_text(encoding="utf-8")
        if "_SCHEMA" not in text:
            continue
        tree = ast.parse(text, filename=str(py))
        rel = py.relative_to(root).as_posix()
        for node in tree.body:
            if not isinstance(node, ast.Assign):
                continue
            if not any(isinstance(t, ast.Name) and t.id == "_SCHEMA" for t in node.targets):
                continue
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                out.append((rel, node.value.value))
    return out
