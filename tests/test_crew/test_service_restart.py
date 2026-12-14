"""Crew survives a SIGTERM and a restart with its data intact (ticket 1.1b).

Starts the real ``python -m CortexOS.crew`` entry point as a child process on
an ephemeral loopback port, with a temp data dir and no provider keys. Creates
a space through the public API, sends SIGTERM, and checks the shutdown was
graceful. Then restarts on a new port with the same data dir and checks the
space is still listed.

Clean shutdown means: the process ends within 10 s with returncode 0 or
-SIGTERM (uvicorn re-raises the captured signal after a completed graceful
shutdown; systemd counts SIGTERM death as success), and uvicorn printed both
``Application shutdown complete.`` (the lifespan shutdown, so the store was
closed) and ``Finished server process``. Anything else fails. Observed on
main: returncode -15 with both lines.
"""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
# Live services on the work VM. The test must never bind one of these.
FORBIDDEN_PORTS = frozenset({8010, 8020, 8022, 8023, 8090, 5000, 3010})
SHUTDOWN_LINES = ("Application shutdown complete.", "Finished server process")
START_TIMEOUT_S = 60.0
STOP_TIMEOUT_S = 10.0


def _free_port() -> int:
    while True:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = int(sock.getsockname()[1])
        if port not in FORBIDDEN_PORTS:
            return port


def _child_env(home: Path, data_dir: Path) -> dict[str, str]:
    """Explicit minimal env: no provider keys, no live probes, no vault calls."""
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "CREW_DATA_DIR": str(data_dir),
        "CREW_OPENVAULT": "0",
        "CREW_LIVE_PROBES": "0",
        "PYTHONUNBUFFERED": "1",
        "PYTHONPATH": str(REPO_ROOT),
    }


def _start(port: int, env: dict[str, str], log: Path) -> subprocess.Popen[bytes]:
    assert port not in FORBIDDEN_PORTS
    with log.open("wb") as out:
        return subprocess.Popen(
            [sys.executable, "-m", "CortexOS.crew", "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=out,
            stderr=subprocess.STDOUT,
        )


def _wait_ready(proc: subprocess.Popen[bytes], base: str, log: Path) -> None:
    deadline = time.monotonic() + START_TIMEOUT_S
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            pytest.fail(
                f"crew exited early rc={proc.returncode}:\n{log.read_text(errors='replace')}"
            )
        try:
            if httpx.get(f"{base}/crew/spaces", timeout=2.0).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    pytest.fail(f"crew not ready in {START_TIMEOUT_S}s:\n{log.read_text(errors='replace')}")


def _sigterm_and_wait(proc: subprocess.Popen[bytes], log: Path) -> str:
    proc.send_signal(signal.SIGTERM)
    try:
        rc = proc.wait(timeout=STOP_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        pytest.fail(f"crew did not exit within {STOP_TIMEOUT_S}s of SIGTERM")
    output = log.read_text(errors="replace")
    assert rc in (0, -signal.SIGTERM), f"unexpected returncode {rc}:\n{output}"
    for line in SHUTDOWN_LINES:
        assert line in output, f"missing shutdown line {line!r}:\n{output}"
    return output


def _kill(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is not None and proc.poll() is None:
        proc.kill()
        proc.wait(timeout=10)


def test_space_survives_sigterm_and_restart(tmp_path: Path) -> None:
    data_dir = tmp_path / "data" / "crew"
    env = _child_env(tmp_path, data_dir)
    first: subprocess.Popen[bytes] | None = None
    second: subprocess.Popen[bytes] | None = None
    try:
        port1 = _free_port()
        log1 = tmp_path / "crew1.log"
        first = _start(port1, env, log1)
        base1 = f"http://127.0.0.1:{port1}"
        _wait_ready(first, base1, log1)

        created = httpx.post(f"{base1}/crew/spaces", json={"title": "restart-probe"}, timeout=10.0)
        assert created.status_code == 200, created.text
        space = created.json()
        assert space["title"] == "restart-probe"

        _sigterm_and_wait(first, log1)
        assert (data_dir / "crew.db").is_file()

        port2 = _free_port()
        while port2 == port1:
            port2 = _free_port()
        log2 = tmp_path / "crew2.log"
        second = _start(port2, env, log2)
        base2 = f"http://127.0.0.1:{port2}"
        _wait_ready(second, base2, log2)

        listed = httpx.get(f"{base2}/crew/spaces", timeout=10.0)
        assert listed.status_code == 200, listed.text
        by_id = {row["id"]: row for row in listed.json()}
        assert space["id"] in by_id, listed.json()
        assert by_id[space["id"]]["title"] == "restart-probe"

        _sigterm_and_wait(second, log2)
    finally:
        _kill(first)
        _kill(second)
