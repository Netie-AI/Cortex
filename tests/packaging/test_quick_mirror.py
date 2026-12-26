"""CI takes Ubuntu's packages from a mirror that is quick (scripts/linux/ci_quick_mirror.sh)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "linux" / "ci_quick_mirror.sh"
FIRST = "http://azure.archive.ubuntu.com/ubuntu/\tpriority:1\nhttp://archive.ubuntu.com/ubuntu/\tpriority:2\n"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="a script for the Linux machines of CI")


def _run(tmp_path: Path, answers: dict[str, str], *, listed: bool = True) -> tuple[str, str]:
    """The script with a made-up curl. What it says, and what apt's list of mirrors is afterwards."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    cases = "".join(f'  *//{host}/*) printf "{said}" ;;\n' for host, said in answers.items())
    (bin_ / "curl").write_text(f'#!/bin/bash\ncase "${{@: -1}}" in\n{cases}  *) printf "000 0" ;;\nesac\nexit 28\n', encoding="utf-8")
    (bin_ / "curl").chmod(0o755)
    mirrors = tmp_path / "apt-mirrors.txt"
    if listed:
        mirrors.write_text(FIRST, encoding="utf-8")
    env = {**os.environ, "PATH": f"{bin_}{os.pathsep}{os.environ['PATH']}", "APT_MIRRORS": str(mirrors), "SUDO": ""}
    done = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=30, check=False)
    assert done.returncode == 0 and done.stderr == "", done.stderr
    return done.stdout, mirrors.read_text(encoding="utf-8") if mirrors.exists() else ""


def test_a_quick_mirror_is_kept(tmp_path: Path) -> None:
    said, mirrors = _run(tmp_path, {"azure.archive.ubuntu.com": "200 45000000.5", "archive.ubuntu.com": "200 90000000"})
    assert "45000 kB/s" in said and "http" not in said and mirrors == FIRST


def test_a_slow_one_goes_behind_a_quick_one(tmp_path: Path) -> None:
    said, mirrors = _run(tmp_path, {"azure.archive.ubuntu.com": "200 146000", "archive.ubuntu.com": "200 9200000"})
    assert "9200 kB/s instead of 146" in said
    assert [line.split("\t") for line in mirrors.splitlines()][:2] == [
        ["http://archive.ubuntu.com/ubuntu/", "priority:1"],
        ["http://azure.archive.ubuntu.com/ubuntu/", "priority:2"],
    ]


@pytest.mark.parametrize("other", ["200 200000", "404 9200000", "000 0"])
def test_nothing_changes_when_the_other_is_no_better(tmp_path: Path, other: str) -> None:
    assert _run(tmp_path, {"azure.archive.ubuntu.com": "200 146000", "archive.ubuntu.com": other})[1] == FIRST


def test_a_mirror_that_does_not_answer_goes_behind(tmp_path: Path) -> None:
    assert _run(tmp_path, {"archive.ubuntu.com": "200 9200000"})[1].startswith("http://archive.ubuntu.com/ubuntu/\tpriority:1")


def test_a_machine_without_a_list_is_left_alone(tmp_path: Path) -> None:
    said, mirrors = _run(tmp_path, {}, listed=False)
    assert "nothing to choose" in said and mirrors == ""


def test_every_job_that_fetches_packages_asks_first() -> None:
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    jobs = [f"{name}{body}" for name, body in _jobs(text) if "apt-get install" in body or "--with-deps" in body]
    assert len(jobs) >= 4
    for job in jobs:
        first = min(i for i in (job.find("apt-get"), job.find("--with-deps")) if i >= 0)
        assert -1 < job.find("ci_quick_mirror.sh") < first, job.splitlines()[0]


def _jobs(text: str) -> list[tuple[str, str]]:
    parts = text.split("\njobs:\n", 1)[1]
    out: list[tuple[str, str]] = []
    for line in parts.splitlines():
        if line.startswith("  ") and not line.startswith("   ") and line.rstrip().endswith(":"):
            out.append((line.strip(), "\n"))
        elif out:
            out[-1] = (out[-1][0], out[-1][1] + line + "\n")
    return out
