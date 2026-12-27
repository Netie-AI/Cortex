"""Collect Cortex SQLite ``_SCHEMA`` strings, including concatenation and joins."""

from __future__ import annotations

import ast
import importlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def _fold(node: ast.AST) -> str | None:
    """Constant string, ``a + b``, or ``sep.join([...])`` of constants. Else None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            else:
                return None
        return "".join(parts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _fold(node.left), _fold(node.right)
        if left is not None and right is not None:
            return left + right
        return None
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    if not (isinstance(func, ast.Attribute) and func.attr == "join" and node.args):
        return None
    sep = _fold(func.value)
    seq = node.args[0]
    if sep is None or not isinstance(seq, (ast.List, ast.Tuple)):
        return None
    parts = [_fold(elt) for elt in seq.elts]
    if any(part is None for part in parts):
        return None
    return sep.join(parts)  # type: ignore[arg-type]


def _module_name(rel: str) -> str:
    return rel[:-3].replace("/", ".") if rel.endswith(".py") else rel.replace("/", ".")


def schemas(root: Path = ROOT) -> list[tuple[str, str]]:
    """Repo-relative path and CREATE script for every ``_SCHEMA`` assignment."""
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
            folded = _fold(node.value)
            if folded is not None:
                out.append((rel, folded))
                continue
            try:
                mod = importlib.import_module(_module_name(rel))
            except Exception:
                continue
            value = getattr(mod, "_SCHEMA", None)
            if isinstance(value, str) and value.strip():
                out.append((rel, value))
    return out


def store_openers() -> list[tuple[str, Callable[[Path], Any]]]:
    """Named constructors that open a store on a folder. Each is run twice."""
    from CortexOS.crew import company, signin, tables_store
    from CortexOS.crew.when import When

    return [
        ("CortexOS.crew.company.CompanyStore", lambda folder: company.CompanyStore(folder)),
        (
            "CortexOS.crew.when.When",
            lambda folder: When(tables_store.Store(folder)),
        ),
        ("CortexOS.crew.signin.SigninStore", lambda folder: signin.SigninStore(folder)),
        ("CortexOS.crew.tables_store.Store", lambda folder: tables_store.Store(folder)),
    ]
