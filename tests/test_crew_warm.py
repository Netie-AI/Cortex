"""The model library takes about 40 s to load on a busy machine. Nobody's first chat waits for it.

It was loaded at the first model call, on the loop that serves every page, so right after a restart the
whole app stopped answering. It is loaded before the server listens, so it is not healthy until then.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from CortexOS.crew import llm, server, signin

ROOT = Path(__file__).resolve().parents[1]
LOADED = """
import socket, sys
def refuse(*a, **k): raise AssertionError("warm() used the network")
socket.socket.connect = refuse
from CortexOS.crew import llm
assert "litellm" not in sys.modules
llm.warm()
print(sorted(m for m in ("litellm", "litellm.main") if m in sys.modules))
"""


def test_warm_loads_the_library_without_the_network() -> None:
    got = subprocess.run([sys.executable, "-c", LOADED], cwd=ROOT, capture_output=True, text=True, timeout=300, check=False)
    assert got.stdout.strip() == "['litellm', 'litellm.main']", got.stderr[-2000:]


def test_it_is_loaded_before_the_server_listens(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import uvicorn

    order: list[str] = []
    monkeypatch.setenv("CREW_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["crew", "--port", "1"])
    monkeypatch.setattr(llm, "warm", lambda: order.append("warm"))
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: order.append("listen"))
    monkeypatch.setattr(server, "create_app", lambda *_a, **_k: None)
    monkeypatch.setattr(signin, "guard_host", lambda _h: None)
    server.main()
    assert order == ["warm", "listen"]
