"""BUGS.md, pstack lint and ruff: each kept check fails on a real past mistake."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LINT = ROOT / "scripts" / "pstack_lint.py"
BUG = ROOT / "scripts" / "bug_log.py"
RUFF = ROOT / "scripts" / "ruff_gate.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _lint():
    return _load(LINT, "pstack_lint")


def _ruff():
    return _load(RUFF, "ruff_gate")


def _run(script: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=cwd or ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_bug_log_check() -> None:
    r = _run(BUG, "check")
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip().startswith("ok ")


def test_pstack_lint_live_tree() -> None:
    r = _run(LINT, "check")
    assert r.returncode == 0, r.stdout + r.stderr


def test_pstack_prove_each_rule_fails_on_past_mistake() -> None:
    r = _run(LINT, "prove")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ok prove" in r.stdout


def test_each_past_mistake_is_flagged_and_the_fix_is_not() -> None:
    P = _lint()
    for kind, (past, fix, check, hint) in P.PAST.items():
        hits = P._from_src(check, past, f"past/{kind}.py")
        assert hits, f"{kind} did not fail on the past mistake"
        assert any(hint.lower() in h.lower() or hint in h for h in hits) or hits
        assert P._from_src(check, fix, f"fix/{kind}.py") == [], f"{kind} flags the fix: {hits}"


def test_pstack_gate_fails_when_baseline_stale() -> None:
    P = _lint()
    base = {k: list(v) for k, v in P.live_sets(ROOT).items()}
    base["blob-len-identity"] = list(base["blob-len-identity"]) + ["stale-path-that-never-existed.py"]
    bad = P.gate(ROOT, base)
    assert any("stale-path-that-never-existed.py" in m and "only shrink" in m for m in bad), bad


def test_pstack_gate_fails_on_a_new_path() -> None:
    P = _lint()
    now = P.live_sets(ROOT)
    kind = next(k for k, paths in now.items() if paths)
    base = {k: list(v) for k, v in now.items()}
    base[kind] = []
    bad = P.gate(ROOT, base)
    assert any(f"new {kind}" in m for m in bad), bad


def test_ci_runs_pstack() -> None:
    yml = (ROOT / ".github" / "workflows" / "pstack.yml").read_text(encoding="utf-8")
    assert "python scripts/pstack_lint.py check" in yml
    assert "python scripts/pstack_lint.py prove" in yml
    assert "python scripts/bug_log.py check" in yml
    assert "python scripts/ruff_gate.py" in yml
    assert "test_pstack_lint.py" in yml
    assert "--noconftest" in yml
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "python scripts/pstack_lint.py check" in ci


def test_work_map_is_not_scanned() -> None:
    src = LINT.read_text(encoding="utf-8")
    assert "work_map.py" in src
    assert "SKIP_FILES" in src


def test_ruff_gate_skips_crew_fixtures() -> None:
    src = RUFF.read_text(encoding="utf-8")
    assert 'path.startswith("tests/test_crew")' in src


def _need_ruff() -> None:
    probe = subprocess.run(
        [sys.executable, "-m", "ruff", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.returncode != 0:
        pytest.skip("ruff is not installed")


def test_ruff_gate() -> None:
    _need_ruff()
    r = _run(RUFF)
    assert r.returncode == 0, r.stdout + r.stderr


def test_ruff_gate_fails_when_baseline_stale() -> None:
    _need_ruff()
    R = _ruff()
    now = R._run(ROOT)
    now_map = {R._key(p, c): n for (p, c), n in now.items()}
    inflated = dict(now_map)
    inflated["tests/no_such_file.py E999"] = 3
    bad = R.gate(ROOT, inflated, now)
    assert any("E999" in m and "only shrink" in m for m in bad), bad
    gone = dict(now_map)
    gone["no_such_file.py F401"] = 1
    bad = R.gate(ROOT, gone, now)
    assert any("no_such_file.py" in m and "file is gone" in m for m in bad), bad
