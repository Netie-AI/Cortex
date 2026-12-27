"""Deterministic checks for rules/SHARED_RULES.md. Prose is not the gate."""

from __future__ import annotations

import ast
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHARED = ROOT / "rules" / "SHARED_RULES.md"
INDEX = ROOT / "rules" / "SHARED_RULES_CORTEX.md"
#: sha256 of the founder file copied unchanged. A one-byte edit fails this.
SHARED_SHA256 = "983dc7e3f922304381c74c06c53ab3ab3aae14dd929877afc3d77f80f4c819c8"

#: Unconditional pytest.mark.skip. May only shrink.
_SKIP_ALLOW = {
    "tests/crew_webkit.py",
    "tests/dms/test_s1_agents.py",
}


def test_shared_rules_bytes_are_the_founders_file() -> None:
    digest = hashlib.sha256(SHARED.read_bytes()).hexdigest()
    assert digest == SHARED_SHA256, "rules/SHARED_RULES.md must stay the founder file"


def test_index_names_every_shared_rule() -> None:
    rules = re.findall(r"^(\d+)\. ", SHARED.read_text(encoding="utf-8"), re.M)
    index = INDEX.read_text(encoding="utf-8")
    assert rules == [str(i) for i in range(1, 10)], rules
    for n in rules:
        assert re.search(rf"^{n}\. ", index, re.M), f"index missing rule {n}"


def test_index_points_at_a_real_check_or_says_not_enforced() -> None:
    body = INDEX.read_text(encoding="utf-8")
    for n, rest in re.findall(r"^(\d+)\. (.+(?:\n(?!\d+\. ).+)*)", body, re.M):
        chunk = " ".join(rest.split())
        if "Not enforced yet" in chunk or "not enforced yet" in chunk:
            continue
        named = re.findall(r"`([^`]+)`", chunk)
        files = [p.split("::", 1)[0] for p in named if p.endswith((".py", ".yml", ".md"))]
        assert files, f"rule {n} names no check path"
        for rel in files:
            assert (ROOT / rel).exists(), f"rule {n} points at missing {rel}"


def _pytest_mark_call(node: ast.AST, attr: str) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    return (
        isinstance(func, ast.Attribute)
        and func.attr == attr
        and isinstance(func.value, ast.Attribute)
        and func.value.attr == "mark"
    )


def test_unconditional_pytest_skip_is_allowlisted() -> None:
    """skipif is a machine check. skip() without a condition hides a red test."""
    offenders: list[str] = []
    for py in sorted((ROOT / "tests").rglob("*.py")):
        rel = py.relative_to(ROOT).as_posix()
        if rel in _SKIP_ALLOW:
            continue
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        for node in ast.walk(tree):
            if _pytest_mark_call(node, "skip"):
                offenders.append(f"{rel}:{node.lineno}")
    extra = [p for p in _SKIP_ALLOW if not (ROOT / p).is_file()]
    assert extra == [], f"skip allowlist names a file that is gone: {extra}"
    assert offenders == [], "unconditional pytest.mark.skip is not on the allowlist:\n" + "\n".join(
        offenders
    )


def test_skip_allowlist_may_only_shrink() -> None:
    """Pinned so a new skip cannot be hidden by growing the set in the same commit."""
    assert _SKIP_ALLOW == {
        "tests/crew_webkit.py",
        "tests/dms/test_s1_agents.py",
    }


def test_xfail_is_strict() -> None:
    """An xfail that starts passing must fail CI (strict=True), or it is a skip."""
    offenders: list[str] = []
    for py in sorted((ROOT / "tests").rglob("*.py")):
        rel = py.relative_to(ROOT).as_posix()
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        for node in ast.walk(tree):
            if not _pytest_mark_call(node, "xfail"):
                continue
            if not any(
                kw.arg == "strict"
                and isinstance(kw.value, ast.Constant)
                and kw.value.value is True
                for kw in node.keywords
            ):
                offenders.append(f"{rel}:{node.lineno}")
    assert offenders == [], "pytest.mark.xfail must set strict=True:\n" + "\n".join(offenders)


def test_route_to_metric_does_not_serve_the_cascade() -> None:
    """Keyword cascade may name a neighbour. It must not be what is served."""
    src = (ROOT / "CortexOS" / "dms" / "answer_engine.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn = next(
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name == "route_to_metric"
    )
    called = [
        node.func.id
        for node in ast.walk(fn)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    ]
    assert "_exact_declared_plan" in called
    # The cascade is only the unguarded branch, never the served path when the
    # exactness guard is on. A new keyword dict in this function fails this.
    assigns = [
        t.id
        for node in ast.walk(fn)
        if isinstance(node, ast.Assign)
        for t in node.targets
        if isinstance(t, ast.Name)
    ]
    assert "KEYWORDS" not in assigns and "SYNONYMS" not in assigns
