#!/usr/bin/env python3
"""Fail when tests/ grows a ruff finding. tests/ruff_baseline.txt may only shrink."""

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
    """Return (new findings, gone findings). New findings fail. Gone lines must leave the baseline."""
    now, then = Counter(current), Counter(allowed)
    extra = [key for key, n in (now - then).items() for _ in range(n)]
    gone = [key for key, n in (then - now).items() for _ in range(n)]
    return sorted(extra), sorted(gone)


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
    for line in extra:
        print(f"::error::{line} is a new ruff finding in tests/; the baseline may only shrink", file=sys.stderr)
    for line in gone:
        print(
            f"::error::{line} is gone; delete that line from tests/ruff_baseline.txt in this commit",
            file=sys.stderr,
        )
    if extra or gone:
        return 1
    print(f"ok {len(current)} findings, baseline unchanged")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
