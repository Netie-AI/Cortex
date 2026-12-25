"""Runs a helper's Python in the folder, in a container of its own with no network, no browser and no token in it.

The box hands over the program through a socket in a folder that only the two share, and gets back what it printed.
Started without a container (``box.py --here``) the same is done in a process with a network of its own, which is empty.
Where that cannot be had, no program runs.
"""

from __future__ import annotations

import contextlib
import json
import os
import resource
import shutil
import signal
import socket
import socketserver
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

SECONDS, OUT, CODE = 60, 20_000, 60_000
MEMORY, FILE = 1024 * 1024 * 1024, 100 * 1024 * 1024


def _limits() -> None:
    resource.setrlimit(resource.RLIMIT_CPU, (SECONDS, SECONDS + 5))
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE, FILE))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))


def alone() -> list[str] | None:
    """What stands before a program so that it has no network. None when this computer cannot do that."""
    if (tool := shutil.which("unshare")) is None:
        return None
    before = [tool, "--user", "--map-root-user", "--net", "--"]
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        if subprocess.run([*before, "true"], capture_output=True, timeout=10, check=False).returncode == 0:
            return before
    return None


def run(code: str, folder: Path, before: list[str]) -> dict[str, Any]:
    """The program in ``folder``. What it printed, the end of it when that is long, and how it ended."""
    if len(code) > CODE:
        return {"ok": False, "out": f"The program is longer than {CODE:,} letters.", "seconds": 0}
    begin = time.monotonic()
    with tempfile.TemporaryDirectory() as own, tempfile.TemporaryFile() as out:
        program = Path(own) / "program.py"
        program.write_text(code, encoding="utf-8")
        env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": own, "TMPDIR": own, "LANG": "C.UTF-8", "PYTHONIOENCODING": "utf-8", "MPLBACKEND": "agg"}
        process = subprocess.Popen([*before, sys.executable, "-B", "-u", str(program)], cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, preexec_fn=_limits, start_new_session=True)  # noqa: PLW1509
        late = False
        try:
            process.wait(SECONDS)
        except subprocess.TimeoutExpired:
            late = True
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        size = out.seek(0, 2)
        out.seek(max(0, size - OUT))
        text = out.read().decode("utf-8", "replace").replace(str(program), "program.py")
    if size > OUT:
        text = f"(Only the end: {size:,} bytes were printed.)\n" + text
    if late:
        text += f"\nIt was stopped after {SECONDS} seconds."
    return {"ok": process.returncode == 0 and not late, "out": text.strip(), "seconds": round(time.monotonic() - begin, 1)}


def ask(path: str, code: str) -> dict[str, Any]:
    """The box's side: hand a program to the container beside it."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(SECONDS + 20)
        s.connect(path)
        s.sendall(json.dumps({"code": code}).encode() + b"\n")
        raw = b""
        while piece := s.recv(65536):
            raw += piece
            if len(raw) > 4 * OUT + 4096:
                break
    got = json.loads(raw)
    return {"ok": got.get("ok") is True, "out": str(got.get("out") or "")[: OUT + 200], "seconds": float(got.get("seconds") or 0)}


class _One(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        with contextlib.suppress(OSError, ValueError, KeyError):
            asked = json.loads(self.rfile.readline(CODE * 8))
            self.wfile.write(json.dumps(run(str(asked["code"]), Path(os.environ.get("CREW_BOX_FILES") or "/files"), [])).encode())


def main() -> int:
    """In its container. It looks first that there really is no way out: only a loopback and nothing else."""
    links = {name for _n, name in socket.if_nameindex()}
    if any(n not in {"lo", "tunl0", "sit0", "ip6tnl0", "gre0", "gretap0", "erspan0", "ip_vti0", "ip6_vti0", "ip6gre0"} for n in links):
        print(f"This container has a network ({', '.join(sorted(links))}). Programs run only without one: start it with --network none.", file=sys.stderr)
        return 2
    path = Path(os.environ.get("CREW_BOX_RUN") or "/run-wire/run.sock")
    path.unlink(missing_ok=True)
    os.umask(0o077)
    with socketserver.UnixStreamServer(str(path), _One) as server:  # one at a time
        print("Programs can run now.", flush=True)
        server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
