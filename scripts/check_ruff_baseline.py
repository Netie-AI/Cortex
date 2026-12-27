#!/usr/bin/env python3
"""Fail when tests/ grows a ruff finding. tests/ruff_baseline.txt may only shrink.

A line move of the same path:CODE is not a new finding (no line numbers).
A finding that disappeared is a warning: delete that line from the baseline.
Only a new path:CODE fails the check.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def findings(ruff_json: str, root: Path) -> list[str]:
    rows = json.loads(ruff_json or "[]")
    out: list[str] = []
    for row in rows:
        rel = Path(row["filename"]).resolve().relative_to(root).as_posix()
        out.append(f"{rel}:{row['code']}")
    return sorted(out)


def load_baseline(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.strip() and not line.startswith("#")]


def diff(current: list[str], allowed: list[str]) -> tuple[list[str], list[str]]:
    """Return (new findings, gone findings). New findings fail. Gone lines are a warning."""
    now, then = Counter(current), Counter(allowed)
    extra = [key for key, n in (now - then).items() for _ in range(n)]
    gone = [key for key, n in (then - now).items() for _ in range(n)]
    return sorted(extra), sorted(gone)


def report(extra: list[str], gone: list[str], current_n: int) -> int:
    """Print what to change. Exit 1 only for new findings."""
    for line in extra:
        msg = (
            f"new ruff finding {line}. Fix it (`ruff check tests`) or, if it "
            f"already exists on main, add the exact line {line} to tests/ruff_baseline.txt"
        )
        print(f"::error::{msg}", file=sys.stderr)
        print(msg, file=sys.stderr)
    for line in gone:
        msg = f"{line} is gone from tests/; you may delete that line from tests/ruff_baseline.txt"
        print(f"::warning::{msg}", file=sys.stderr)
        print(msg, file=sys.stderr)
    if extra:
        return 1
    print(f"ok {current_n} findings" + (f", {len(gone)} gone from baseline" if gone else ""))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(ROOT))
    args = parser.parse_args(argv)
    root = Path(args.root)
    got = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "tests", "--output-format=json"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if got.returncode not in (0, 1):
        sys.stderr.write(got.stderr or got.stdout or "ruff failed\n")
        return got.returncode
    current = findings(got.stdout, root)
    allowed = load_baseline((root / "tests" / "ruff_baseline.txt").read_text(encoding="utf-8"))
    extra, gone = diff(current, allowed)
    return report(extra, gone, len(current))


if __name__ == "__main__":
    raise SystemExit(main())
