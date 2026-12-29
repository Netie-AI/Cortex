#!/usr/bin/env python3
"""Stop the Crew mistake classes agents keep repeating.

    python scripts/pstack_lint.py check              # live tree vs baseline (CI)
    python scripts/pstack_lint.py prove              # each kept rule fails on real past code
    python scripts/pstack_lint.py dump-baseline      # reprint the live sets (shrink only)

Existing cases are listed in pstack_baseline.json. A new one fails. A gone one fails
until it is dropped from the baseline (the set can only shrink).

Each finding names the file or function to use instead.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = Path(__file__).with_name("pstack_baseline.json")
SKIP_PARTS = (
    "/scripts/lint_past/",
    "/tests/lint_past/",
    "/.venv/",
    "/__pycache__/",
    "/build/",
    "/dist/",
)
# Another lane owns this file. Do not scan or rewrite it.
SKIP_FILES = frozenset({"work_map.py"})


def _posix(p: Path, repo: Path) -> str:
    return p.resolve().relative_to(repo.resolve()).as_posix()


def _crew_py(repo: Path) -> list[Path]:
    root = repo / "CortexOS" / "crew"
    if not root.is_dir():
        return []
    out: list[Path] = []
    for f in root.rglob("*.py"):
        posix = f.as_posix().replace("\\", "/")
        if any(s in posix for s in SKIP_PARTS) or f.name in SKIP_FILES:
            continue
        out.append(f)
    return out


def _parse(path: Path) -> ast.AST | None:
    try:
        return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError):
        return None


def _const_str(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _sql_text(node: ast.AST) -> str:
    got = _const_str(node)
    if got is not None:
        return got
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for value in node.values:
            bit = _const_str(value)
            parts.append(bit if bit is not None else "?")
        return "".join(parts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _sql_text(node.left) + _sql_text(node.right)
    return ""


def _kw(call: ast.Call, name: str) -> bool:
    return any(k.arg == name for k in call.keywords)


def _dropped_freeroute_kwargs(tree: ast.AST, path: str) -> list[str]:
    """chat() forwarding to ov.chat / complete without tool= and stream_cb=."""
    hits: list[str] = []
    for fn in tree.body:
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or fn.name != "chat":
            continue
        params = {a.arg for a in [*fn.args.args, *fn.args.kwonlyargs]}
        if "tool" not in params or "stream_cb" not in params:
            continue
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = (
                func.attr
                if isinstance(func, ast.Attribute)
                else func.id
                if isinstance(func, ast.Name)
                else ""
            )
            if name not in {"chat", "complete", "complete_core"}:
                continue
            missing = [k for k in ("tool", "stream_cb") if not _kw(node, k)]
            if missing:
                hits.append(
                    f"{path}:{node.lineno}: chat() calls {name}() without "
                    + " and ".join(f"{k}=" for k in missing)
                    + ". Pass tool= and stream_cb= like the direct path, or a forced "
                    "tool and stream_cb are dropped on PATH_FREEROUTE (#631)."
                )
    return hits


def check_dropped_freeroute_kwargs(repo: Path, files: list[Path] | None = None) -> list[str]:
    hits: list[str] = []
    for f in files or [repo / "CortexOS" / "crew" / "llm.py"]:
        if not f.is_file():
            continue
        tree = _parse(f)
        if tree is None:
            continue
        try:
            rel = _posix(f, repo)
        except ValueError:
            rel = str(f)
        hits.extend(_dropped_freeroute_kwargs(tree, rel))
    return hits


def _is_args_get(node: ast.AST) -> bool:
    """True for args.get(...) or args[...]."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return isinstance(node.func.value, ast.Name) and node.func.value.id == "args" and node.func.attr == "get"
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
        return node.value.id == "args"
    if isinstance(node, ast.BoolOp):
        return any(_is_args_get(v) for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _is_args_get(node.left) or _is_args_get(node.right)
    return False


def _bare_int_on_args(tree: ast.AST, path: str) -> list[str]:
    hits: list[str] = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if fn.name == "_int_arg":
            continue
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name) or node.func.id != "int":
                continue
            if node.args and _is_args_get(node.args[0]):
                hits.append(
                    f"{path}:{node.lineno}: bare int() on a tool arg. "
                    "Use _int_arg(raw, default) so a model writing '60 seconds' "
                    "does not crash the run (b0010)."
                )
    return hits


def check_bare_int_on_args(repo: Path, files: list[Path] | None = None) -> list[str]:
    hits: list[str] = []
    for f in files or [repo / "CortexOS" / "crew" / "runtime.py"]:
        if not f.is_file():
            continue
        tree = _parse(f)
        if tree is None:
            continue
        try:
            rel = _posix(f, repo)
        except ValueError:
            rel = str(f)
        hits.extend(_bare_int_on_args(tree, rel))
    return hits


def _cmp_sides(node: ast.Compare) -> list[ast.AST]:
    return [node.left, *node.comparators]


def _is_st_size(node: ast.AST) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "st_size"


def _is_len_call(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "len"


def _blob_len_identity(tree: ast.AST, path: str) -> list[str]:
    hits: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        sides = _cmp_sides(node)
        if any(_is_st_size(s) for s in sides) and any(_is_len_call(s) for s in sides):
            hits.append(
                f"{path}:{node.lineno}: compares a stored file to new bytes by length. "
                "Compare the hash (keep() already hashed the bytes), or a damaged file "
                "of the same size is treated as good (b0084)."
            )
    return hits


def check_blob_len_identity(repo: Path, files: list[Path] | None = None) -> list[str]:
    hits: list[str] = []
    for f in files or _crew_py(repo):
        tree = _parse(f)
        if tree is None:
            continue
        try:
            rel = _posix(f, repo)
        except ValueError:
            rel = str(f)
        hits.extend(_blob_len_identity(tree, rel))
    return hits


def _sqlite_ascii_lower(tree: ast.AST, path: str) -> list[str]:
    hits: list[str] = []
    for node in ast.walk(tree):
        text = _sql_text(node) if isinstance(node, (ast.Constant, ast.JoinedStr, ast.BinOp)) else ""
        if not text:
            continue
        folded = text.lower()
        if re.search(r"\blower\s*\(", folded) is None:
            continue
        if re.search(r"\b(title|name|link|subject)\b", folded) is None:
            continue
        # Skip docstrings that talk about the bug. Real hits are SQL.
        if not any(tok in folded for tok in ("instr(", "select ", "where ", "from ")):
            continue
        hits.append(
            f"{path}:{getattr(node, 'lineno', 0)}: SQL uses lower() on a title/name. "
            "SQLite lower() only folds ASCII A-Z. Casefold in Python so "
            "ÜBERSICHT still matches (b0086)."
        )
    return hits


def check_sqlite_ascii_lower(repo: Path, files: list[Path] | None = None) -> list[str]:
    hits: list[str] = []
    for f in files or _crew_py(repo):
        tree = _parse(f)
        if tree is None:
            continue
        try:
            rel = _posix(f, repo)
        except ValueError:
            rel = str(f)
        hits.extend(_sqlite_ascii_lower(tree, rel))
    return hits


def _first_row_advice(tree: ast.AST, path: str) -> list[str]:
    hits: list[str] = []
    for fn in tree.body:
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or fn.name != "_by_rule":
            continue
        called = {
            n.func.id
            for n in ast.walk(fn)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        }
        if "_below_level" in called:
            continue
        for node in ast.walk(fn):
            if not isinstance(node, ast.Subscript):
                continue
            sl = node.slice
            if not (isinstance(sl, ast.Constant) and sl.value == 0):
                continue
            val = node.value
            if not (isinstance(val, ast.Attribute) and val.attr == "rows"):
                continue
            owner = val.value
            if isinstance(owner, ast.Name) and owner.id == "stock":
                hits.append(
                    f"{path}:{node.lineno}: _by_rule uses stock.rows[0] as the reorder. "
                    "Filter to rows at or below the reorder level first; rows[0] can "
                    "still be above its level (b0110)."
                )
    return hits


def check_first_row_advice(repo: Path, files: list[Path] | None = None) -> list[str]:
    hits: list[str] = []
    for f in files or [repo / "CortexOS" / "crew" / "outputs_deck.py"]:
        if not f.is_file():
            continue
        tree = _parse(f)
        if tree is None:
            continue
        try:
            rel = _posix(f, repo)
        except ValueError:
            rel = str(f)
        hits.extend(_first_row_advice(tree, rel))
    return hits


def _page_total_continue(tree: ast.AST, path: str) -> list[str]:
    """A Page total footer must continue a multi-page table, like carried forward."""
    assigned: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in {"_CARRY", "_PAGE_TOTAL"} for t in node.targets):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    assigned.add(t.id)
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.target.id in {"_CARRY", "_PAGE_TOTAL"}:
                assigned.add(node.target.id)
    if "_CARRY" not in assigned:
        return []
    used_page = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "_PAGE_TOTAL" and isinstance(node.ctx, ast.Load):
            used_page = True
            break
    if used_page:
        return []
    return [
        f"{path}: a Page total footer is not in the join check. "
        "Keep _PAGE_TOTAL next to _CARRY so a printed page total does not split "
        "the table and blame the grand total (b0107)."
    ]


def check_page_total_continue(repo: Path, files: list[Path] | None = None) -> list[str]:
    hits: list[str] = []
    for f in files or [repo / "CortexOS" / "crew" / "gather_pdf_tables.py"]:
        if not f.is_file():
            continue
        tree = _parse(f)
        if tree is None:
            continue
        try:
            rel = _posix(f, repo)
        except ValueError:
            rel = str(f)
        hits.extend(_page_total_continue(tree, rel))
    return hits


def _bare_alter_add(tree: ast.AST, path: str) -> list[str]:
    if path.endswith("sqlite_columns.py"):
        return []
    hits: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = (
            func.attr
            if isinstance(func, ast.Attribute)
            else func.id
            if isinstance(func, ast.Name)
            else ""
        )
        if name not in {"execute", "executescript"} or not node.args:
            continue
        text = _sql_text(node.args[0]).upper()
        if "ALTER TABLE" in text and "ADD COLUMN" in text:
            hits.append(
                f"{path}:{node.lineno}: bare ALTER TABLE ... ADD COLUMN. "
                "Use sqlite_columns.add so a second opener on the same file does "
                "not raise duplicate column."
            )
    return hits


def check_bare_alter_add(repo: Path, files: list[Path] | None = None) -> list[str]:
    hits: list[str] = []
    for f in files or _crew_py(repo):
        tree = _parse(f)
        if tree is None:
            continue
        try:
            rel = _posix(f, repo)
        except ValueError:
            rel = str(f)
        hits.extend(_bare_alter_add(tree, rel))
    return hits


def _is_columns_get(node: ast.AST) -> bool:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args:
        key = _const_str(node.args[0])
        return key == "columns"
    if isinstance(node, ast.BoolOp):
        return any(_is_columns_get(v) for v in node.values)
    return False


def _comp_iters(node: ast.AST) -> list[ast.AST]:
    if isinstance(node, ast.For):
        return [node.iter]
    gens = getattr(node, "generators", None)
    if gens:
        return [g.iter for g in gens]
    return []


def _columns_not_a_list(tree: ast.AST, path: str) -> list[str]:
    hits: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.For, ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            continue
        if any(_is_columns_get(it) for it in _comp_iters(node)):
            hits.append(
                f"{path}:{node.lineno}: iterates w.get('columns') which a fuzz body "
                "can set to an int. Take a list (or skip when it is not one) so "
                "columns() cannot raise TypeError (BUGS.md int-not-iterable)."
            )
    return hits


def check_columns_not_a_list(repo: Path, files: list[Path] | None = None) -> list[str]:
    hits: list[str] = []
    for f in files or [repo / "CortexOS" / "crew" / "flow_words.py"]:
        if not f.is_file():
            continue
        tree = _parse(f)
        if tree is None:
            continue
        try:
            rel = _posix(f, repo)
        except ValueError:
            rel = str(f)
        hits.extend(_columns_not_a_list(tree, rel))
    return hits


def _silent_except(tree: ast.AST, path: str) -> list[str]:
    hits: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler):
            continue
        typ = node.type
        is_broad = typ is None or (isinstance(typ, ast.Name) and typ.id in {"Exception", "BaseException"})
        if not is_broad:
            continue
        body = [s for s in node.body if not isinstance(s, ast.Pass)]
        if body:
            continue
        hits.append(
            f"{path}:{node.lineno}: except Exception: pass hides a failure. "
            "Log or re-raise, or catch the named error that this path can take."
        )
    return hits


def check_silent_except(repo: Path, files: list[Path] | None = None) -> list[str]:
    hits: list[str] = []
    for f in files or _crew_py(repo):
        tree = _parse(f)
        if tree is None:
            continue
        try:
            rel = _posix(f, repo)
        except ValueError:
            rel = str(f)
        hits.extend(_silent_except(tree, rel))
    return hits


CHECKS = (
    ("dropped-freeroute-kwargs", check_dropped_freeroute_kwargs),
    ("bare-int-on-args", check_bare_int_on_args),
    ("blob-len-identity", check_blob_len_identity),
    ("sqlite-ascii-lower", check_sqlite_ascii_lower),
    ("first-row-advice", check_first_row_advice),
    ("page-total-continue", check_page_total_continue),
    ("bare-alter-add", check_bare_alter_add),
    ("columns-not-a-list", check_columns_not_a_list),
    ("silent-except", check_silent_except),
)


def live_sets(repo: Path) -> dict[str, list[str]]:
    """The sets the baseline stores: paths, not full messages."""
    out: dict[str, list[str]] = {}
    for kind, fn in CHECKS:
        paths = sorted({m.split(":", 1)[0] for m in fn(repo)})
        out[kind] = paths
    return out


def _gone(now: list[str], old: list[str]) -> list[str]:
    return [x for x in old if x not in now]


def _shrink_msg(kind: str, name: str) -> str:
    return (
        f"pstack_baseline.json {kind} {name} is gone. Drop it from the baseline. "
        "The set can only shrink."
    )


_FIX = {
    "dropped-freeroute-kwargs": (
        "Pass tool= and stream_cb= through ov.chat / complete_core, "
        "or a forced tool and stream are dropped on PATH_FREEROUTE (#631)."
    ),
    "bare-int-on-args": "Use _int_arg(raw, default) so '60 seconds' does not crash the run (b0010).",
    "blob-len-identity": "Compare the hash, not the length (b0084).",
    "sqlite-ascii-lower": "Casefold in Python; SQLite lower() is ASCII-only (b0086).",
    "first-row-advice": "Filter to rows at or below reorder first (b0110).",
    "page-total-continue": "Keep _PAGE_TOTAL next to _CARRY in the join check (b0107).",
    "bare-alter-add": "Use sqlite_columns.add so a second opener is quiet.",
    "columns-not-a-list": "Require columns to be a list before iterating (int-not-iterable).",
    "silent-except": "Log or re-raise; do not except Exception: pass.",
}


def gate(repo: Path, baseline: dict) -> list[str]:
    now = live_sets(repo)
    bad: list[str] = []
    for kind, _fn in CHECKS:
        current = now.get(kind) or []
        old = list(baseline.get(kind) or [])
        for path in [x for x in current if x not in old]:
            bad.append(f"{path}: new {kind}. {_FIX[kind]} Do not add a row to the baseline.")
        for path in _gone(current, old):
            bad.append(_shrink_msg(kind, path))
    return bad


def _from_src(check, src: str, path: str) -> list[str]:
    tree = ast.parse(src)
    inner = {
        check_dropped_freeroute_kwargs: _dropped_freeroute_kwargs,
        check_bare_int_on_args: _bare_int_on_args,
        check_blob_len_identity: _blob_len_identity,
        check_sqlite_ascii_lower: _sqlite_ascii_lower,
        check_first_row_advice: _first_row_advice,
        check_page_total_continue: _page_total_continue,
        check_bare_alter_add: _bare_alter_add,
        check_columns_not_a_list: _columns_not_a_list,
        check_silent_except: _silent_except,
    }[check]
    return inner(tree, path)


PAST = {
    "dropped-freeroute-kwargs": (
        "async def chat(model, messages, *, tools=None, tool='', stream_cb=None):\n"
        "    from CortexOS.crew import openvault as ov\n"
        "    return await ov.chat(messages, tools=tools)\n",
        "async def chat(model, messages, *, tools=None, tool='', stream_cb=None):\n"
        "    from CortexOS.crew import openvault as ov\n"
        "    return await ov.chat(messages, tools=tools, tool=tool, stream_cb=stream_cb)\n",
        check_dropped_freeroute_kwargs,
        "tool=",
    ),
    "bare-int-on-args": (
        "def run(self, args):\n"
        "    timeout = int(args.get('timeout_seconds') or 60)\n"
        "    return timeout\n",
        "def run(self, args):\n"
        "    timeout = _int_arg(args.get('timeout_seconds'), 60, lo=1, hi=120)\n"
        "    return timeout\n",
        check_bare_int_on_args,
        "_int_arg",
    ),
    "blob-len-identity": (
        "def keep(self, data):\n"
        "    if path.is_file() and path.stat().st_size == len(data):\n"
        "        return sha\n",
        "def keep(self, data):\n"
        "    if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == sha:\n"
        "        return sha\n",
        check_blob_len_identity,
        "hash",
    ),
    "sqlite-ascii-lower": (
        "def listing(self, q):\n"
        "    sql = \"AND instr(lower(a.title || ' ' || a.link), ?) > 0\"\n"
        "    return sql\n",
        "def listing(self, q):\n"
        "    word = q.casefold()\n"
        "    return word in title.casefold()\n",
        check_sqlite_ascii_lower,
        "Casefold",
    ),
    "first-row-advice": (
        "def _by_rule(deck):\n"
        "    stock = deck.figures.get('low_stock')\n"
        "    return stock.rows[0]\n",
        "def _below_level(stock):\n"
        "    return [r for r in stock.rows if r['have'] <= r['want']]\n"
        "def _by_rule(deck):\n"
        "    stock = deck.figures.get('low_stock')\n"
        "    return _below_level(stock)[0]\n",
        check_first_row_advice,
        "below",
    ),
    "page-total-continue": (
        "_CARRY = 1\n"
        "def tables():\n"
        "    return _CARRY\n",
        "_CARRY = 1\n"
        "_PAGE_TOTAL = 1\n"
        "def tables():\n"
        "    return _CARRY and _PAGE_TOTAL\n",
        check_page_total_continue,
        "_PAGE_TOTAL",
    ),
    "bare-alter-add": (
        "def open(db):\n"
        "    db.execute('ALTER TABLE files ADD COLUMN private_to TEXT')\n",
        "def open(db):\n"
        "    sqlite_columns.add(db, 'files', 'private_to', 'TEXT')\n",
        check_bare_alter_add,
        "sqlite_columns.add",
    ),
    "columns-not-a-list": (
        "def columns(w, came):\n"
        "    return [c for said in w.get('columns') or [] if c]\n",
        "def columns(w, came):\n"
        "    cols = w.get('columns')\n"
        "    if not isinstance(cols, (list, tuple)):\n"
        "        return None\n"
        "    return [c for said in cols if c]\n",
        check_columns_not_a_list,
        "isinstance",
    ),
    "silent-except": (
        "def load():\n"
        "    try:\n"
        "        return 1\n"
        "    except Exception:\n"
        "        pass\n",
        "def load():\n"
        "    try:\n"
        "        return 1\n"
        "    except OSError as exc:\n"
        "        log.warning('load failed: %s', type(exc).__name__)\n",
        check_silent_except,
        "Log",
    ),
}


def prove(_repo: Path) -> list[str]:
    """Each kept rule must fail on the past mistake and pass on the fix shape."""
    bad: list[str] = []
    for kind, (past, fix, check, _hint) in PAST.items():
        hits = _from_src(check, past, f"past/{kind}.py")
        if not hits:
            bad.append(f"prove: rule {kind} did not fail on the past mistake. The check is blind.")
        fixed = _from_src(check, fix, f"fix/{kind}.py")
        if fixed:
            bad.append(f"prove: rule {kind} flags the fix shape: {fixed}")
    return bad


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", type=Path, default=ROOT)
    ap.add_argument("cmd", choices=("check", "prove", "dump-baseline"))
    args = ap.parse_args(argv)
    repo = args.repo.resolve()
    if args.cmd == "dump-baseline":
        print(json.dumps(live_sets(repo), indent=2))
        return 0
    if args.cmd == "prove":
        bad = prove(repo)
        print("\n".join(bad) if bad else "ok prove")
        return 1 if bad else 0
    baseline = json.loads(BASE.read_text(encoding="utf-8"))
    bad = gate(repo, baseline)
    print("\n".join(bad) if bad else f"ok {len(live_sets(repo))} sets")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
