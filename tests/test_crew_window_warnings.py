"""What the person who runs Crew must read is in the window (and so in ``docker logs``), once."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
START = "from CortexOS.crew.config import load_settings; from CortexOS.crew.server import create_app; create_app(load_settings())"


def started(tmp_path: Path, **more: str) -> str:
    """What one start of a customer's copy writes. A process of its own: in this one the test runner listens to the logs."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CREW_", "NETIE_"))}
    env |= {"CREW_AUDIENCE": "customer", "CREW_DATA_DIR": str(tmp_path / "data"), "HOME": str(tmp_path), "PYTHONPATH": str(ROOT), **more}
    got = subprocess.run([sys.executable, "-c", START], cwd=ROOT, env=env, capture_output=True, text=True, timeout=240)
    assert got.returncode == 0, got.stderr[-3000:]
    return got.stdout + got.stderr


def test_the_setup_code_is_in_the_window_once(tmp_path: Path) -> None:
    said = started(tmp_path)
    code = (tmp_path / "data" / "signin-setup-code.txt").read_text().split()[-1]
    assert said.count(code) == 1, said[-3000:]
    assert len(re.findall("has no owner yet", said)) == 1


def test_sign_in_switched_off_is_said_in_the_window_once(tmp_path: Path) -> None:
    assert started(tmp_path, CREW_SIGNIN="0").count("SIGN-IN IS OFF") == 1


@pytest.mark.skipif(os.name != "posix", reason="folder rights are Linux and Mac")
def test_an_unsafe_data_folder_is_said_in_the_window_once(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data").chmod(0o1777)
    assert started(tmp_path).count("is a shared place") == 1
