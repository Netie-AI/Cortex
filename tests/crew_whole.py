"""The whole app as a person meets it: create_app with every layer, sign-in on or off, a scripted model, a folder that stays.

Used by the tests of round four's fixes. ``serve()`` puts it on a port for a real browser.
"""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from CortexOS.crew import activity, company, companies, docs_store, find_index, outputs, signin
from CortexOS.crew.config import CrewSettings
from CortexOS.crew.server import create_app
from tests.crew_netie_fake import Model
from tests.test_crew.conftest import FakeBridge

PASSWORD = "four plain words here"
SPACE = "tembusu_warehouse"


class Whole:
    def __init__(self, folder: Path, patch: pytest.MonkeyPatch, *, signed: bool = False, **env: str) -> None:
        for name in ("CREW_PROVIDER", "CREW_DMS_URL", "CREW_DECK_URL", "CREW_TRUSTED_PROXY", "CREW_HOSTS", "ANTHROPIC_API_KEY", "GROQ_API_KEY"):
            patch.delenv(name, raising=False)
        for name, value in {
            "CREW_AUDIENCE": "customer", "CREW_MODEL": "test/made-up", "CREW_SIGNIN": "1" if signed else "0", "CREW_LIVE_PROBES": "0", "CREW_ALLOW_OLLAMA": "0",
            "CREW_OPENVAULT": "0", "CREW_ROUTINES": "0", "CREW_DATA_DIR": str(folder), "CREW_DMS_SPACE": SPACE, **env,
        }.items():  # fmt: skip
            patch.setenv(name, value)
        for module, name in ((company, "_store"), (activity, "_log"), (docs_store, "_CURRENT"), (find_index, "_CURRENT"), (outputs, "_CURRENT")):
            patch.setattr(module, name, None)
        patch.setattr(signin, "SCRYPT_N", 2**10)
        patch.setattr(signin, "SCRYPT_P", 1)
        self.folder, self.signed, self.model = folder, signed, Model()
        self.app = create_app(
            CrewSettings(data_dir=folder, port=0, engine_url="http://127.0.0.1:9", engine_session="t", master_computer_control=False), llm_chat=self.model, bridge=FakeBridge(),
        )  # fmt: skip
        self.crew = self.app.state.crew
        self.base = "http://127.0.0.1"
        self._open: list[TestClient] = []
        self._server: Any = None

    def client(self) -> Any:
        """Somebody with a browser of their own, not signed in yet."""
        headers = {"origin": self.base, "sec-fetch-site": "same-origin", companies.HEADER: SPACE}
        if self._server:
            return httpx.Client(base_url=self.base, timeout=60, trust_env=False, headers=headers)
        made = TestClient(self.app, base_url=self.base, client=("127.0.0.1", 5555), headers=headers, raise_server_exceptions=False)
        if not self._open:  # the first one starts and stops the app
            made.__enter__()
            self._open.append(made)
        return made

    def owner(self) -> Any:
        one = self.client()
        if self.signed:
            code = (self.folder / "signin-setup-code.txt").read_text().strip()
            res = one.post("/crew/signin/setup", json={"code": code, "name": "Olga Owner", "email": "olga@x.example", "password": PASSWORD})
            assert res.status_code == 200, res.text
        return one

    def join(self, owner: Any, name: str, role: str = "member") -> Any:
        token = owner.post("/crew/signin/links", json={"role": role, "note": name}).json()["token"]
        one = self.client()
        res = one.post("/crew/signin/join", json={"token": token, "name": name, "email": f"{name.split()[0].lower()}@x.example", "password": PASSWORD})
        assert res.status_code == 200, res.text
        return one

    def idle(self, space: str, most: float = 20) -> None:
        end = time.monotonic() + most
        while time.monotonic() < end and self.crew.runtime._space_run.get(space):
            time.sleep(0.02)

    def close(self) -> None:
        for one in self._open:
            one.__exit__(None, None, None)
        self._open.clear()
        if docs_store._CURRENT is not None:
            find_index.current().close()
            company.default_store().close()

    @contextmanager
    def serve(self) -> Iterator[str]:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=port, log_level="error", timeout_graceful_shutdown=1))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while not server.started:
            time.sleep(0.02)
        self._server, self.base = server, f"http://127.0.0.1:{port}"
        try:
            yield self.base
        finally:
            server.should_exit = True
            thread.join(5)
            self._server = None


@contextmanager
def chromium(*args: str) -> Iterator[Any]:
    """A real browser, or the test is skipped."""
    sync = pytest.importorskip("playwright.sync_api")
    own = next((p for p in ("/opt/pw-browsers/chromium", "/usr/bin/google-chrome") if Path(p).exists()), None)
    with sync.sync_playwright() as pw:
        try:
            made = pw.chromium.launch(executable_path=own, args=["--no-sandbox", "--no-proxy-server", *args])
        except sync.Error as exc:
            pytest.skip(f"no Chromium here: {str(exc)[:80]}")
        yield made
        made.close()
