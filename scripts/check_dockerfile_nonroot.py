#!/usr/bin/env python3
"""Fail when a Dockerfile's final stage runs as root.

The last ``USER`` of the last ``FROM`` stage must be present and must not be
root / uid 0. Build stages may still be root. Offenders that cannot be
changed yet belong in ``scripts/dockerfile_root_baseline.txt`` (shrink-only:
a listed path that is now clean, or a new offender that is not listed, fails).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "scripts" / "dockerfile_root_baseline.txt"


def _git_files(root: Path) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files"],
        capture_output=True,
        text=True,
        cwd=root,
        check=True,
    ).stdout
    return [line.strip() for line in out.splitlines() if line.strip()]


def dockerfile_paths(root: Path) -> list[str]:
    found: list[str] = []
    for rel in _git_files(root):
        name = Path(rel).name
        if name == "Dockerfile" or name.startswith("Dockerfile."):
            found.append(rel.replace("\\", "/"))
    return sorted(found)


def final_user(text: str) -> str | None:
    """Last USER of the last FROM stage. None if that stage has no USER."""
    user: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        instruction, _, rest = line.partition(" ")
        kind = instruction.upper()
        if kind == "FROM":
            user = None
        elif kind == "USER":
            token = rest.strip().split()[0] if rest.strip() else ""
            user = token
    return user


def is_root_user(user: str | None) -> bool:
    if user is None or user == "":
        return True
    uid = user.split(":", 1)[0].strip().lower()
    return uid in {"root", "0"}


def offenders(root: Path) -> list[str]:
    bad: list[str] = []
    for rel in dockerfile_paths(root):
        user = final_user((root / rel).read_text(encoding="utf-8"))
        if is_root_user(user):
            shown = "missing" if user is None else user
            bad.append(f"{rel} (USER {shown})")
    return bad


def load_baseline(path: Path) -> list[str]:
    if not path.is_file():
        return []
    out: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        out.append(line.replace("\\", "/"))
    return out


def run(root: Path | None = None) -> list[str]:
    root = root or ROOT
    baseline_path = root / "scripts" / "dockerfile_root_baseline.txt"
    listed = load_baseline(baseline_path)
    listed_set = set(listed)
    if len(listed_set) != len(listed):
        return ["dockerfile_root_baseline.txt: duplicate paths"]
    found = offenders(root)
    found_paths = {line.split(" (", 1)[0] for line in found}
    problems: list[str] = []
    for line in found:
        rel = line.split(" (", 1)[0]
        if rel not in listed_set:
            problems.append(f"Dockerfile final stage runs as root: {line}")
    for rel in listed:
        if rel not in found_paths:
            problems.append(
                f"dockerfile_root_baseline.txt: {rel} is not an offender; remove it"
            )
    return problems


def main() -> int:
    problems = run(ROOT)
    if problems:
        print("DOCKERFILE USER CHECK FAILED:")
        for item in problems:
            print(f"  - {item}")
        return 1
    print("dockerfile user check clean (final stages non-root, or baselined)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
