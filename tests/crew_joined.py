"""The whole company app at once, as a person runs it: the real server, sign-in, a mail server and a vault on this
machine, and a model that is a script. Used by the tests that are about what only shows when the parts are together."""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import uvicorn

from tests.crew_fake_vault import FakeVault
from tests.crew_mail_fake import ME, PASSWORD, seed_mail
from tests.crew_netie_fake import SGT, SPACE, Clock, Dms, Model
from tests.mail_servers import MailHost

WORDS = "four plain words here"


class Joined:
    """``owner``, ``ben`` and ``ann`` (members) and ``vic`` (viewer) are signed in; with sign-in off there is only ``owner``."""

    def __init__(self, folder: Path, patch: Any, *, people: bool = True) -> None:
        from CortexOS.crew import mail, signin, vault_client
        from CortexOS.crew.config import load_settings
        from CortexOS.crew.server import create_app
        from tests.test_crew.conftest import FakeBridge

        mail.stop()  # an app that another test built may have left its sender running, and it would send first
        self.folder, self.model, self.host, self.vault, self.people = folder, Model(), MailHost(), FakeVault(), people
        self.model.other = {"You sort business mail": "info", "You write one reply": "{}", **dict.fromkeys(("You plan a small web page", "You change a small web page", "You turn one sentence", "You change one piece of work"), "{}")}  # what the parts ask by themselves takes no step of a chat
        self.dms = Dms(Clock(datetime.now(SGT)))
        self.box = self.host.box(ME, PASSWORD)
        for name in ("CREW_PROVIDER", "ANTHROPIC_API_KEY", "CREW_TRUSTED_PROXY"):
            patch.delenv(name, raising=False)
        for name, value in {
            "CREW_AUDIENCE": "customer", "CREW_DATA_DIR": str(folder), "CREW_MODEL": "test/made-up", "CREW_LIVE_PROBES": "0", "CREW_ALLOW_OLLAMA": "0", "CREW_ROUTINES": "0",
            "CREW_DMS_SPACE": SPACE, "CREW_DMS_URL": self.dms.base, "CREW_DECK_URL": self.dms.base, "CREW_SIGNIN": "1" if people else "0", "CREW_MAIL_TEST_HOSTS": "1",
            "CREW_MAIL_CA": str(self.host.ca), "CREW_OPENVAULT": "1", "CREW_OPENVAULT_URL": self.vault.url, "CREW_VAULT_LINK_FILE": str(folder / "openvault-join.json"),
        }.items():  # fmt: skip
            patch.setenv(name, value)
        patch.setattr(signin, "SCRYPT_N", 2**10)
        patch.setattr(signin, "SCRYPT_P", 1)
        vault_client._keep_link({"token": self.vault.token})
        seed_mail(self.host, datetime.now(timezone.utc))
        self.app = create_app(load_settings(), llm_chat=self.model, bridge=FakeBridge())
        self.crew = self.app.state.crew
        self.server = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=0, log_config=None, timeout_graceful_shutdown=1))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.02)
        self.base = f"http://127.0.0.1:{self.server.servers[0].sockets[0].getsockname()[1]}"
        self.clients: list[httpx.Client] = []
        self.owner = self.client()
        if people:
            code = (folder / "signin-setup-code.txt").read_text(encoding="utf-8").strip()
            assert self.owner.post("/crew/signin/setup", json={"code": code, "name": "Olga Owner", "email": "olga@x.example", "password": WORDS}).status_code == 200
            self.ben, self.ann, self.vic = self.join("member", "Ben Member"), self.join("member", "Ann Member"), self.join("viewer", "Vic Viewer")
            # A viewer starts without Money and the Activity log (test_crew_trust). Vic was given both here.
            vic = self.vic.get("/crew/signin/me").json()["person"]["id"]
            assert self.owner.patch(f"/crew/signin/people/{vic}", json={"money": True, "activity": True}).status_code == 200

    def client(self) -> httpx.Client:
        made = httpx.Client(base_url=self.base, timeout=60, trust_env=False, headers={"origin": self.base, "sec-fetch-site": "same-origin", "x-netie-company": SPACE})
        self.clients.append(made)
        return made

    def join(self, role: str, name: str) -> httpx.Client:
        token = self.owner.post("/crew/signin/links", json={"role": role, "note": name}).json()["token"]
        made = self.client()
        assert made.post("/crew/signin/join", json={"token": token, "name": name, "email": name.split()[0].lower() + "@x.example", "password": WORDS}).status_code == 200
        return made

    def mailbox(self) -> dict[str, Any]:
        return {"address": ME, "name": "Ani Rahman", "password": PASSWORD, "imap_host": "localhost", "imap_port": self.host.imap_port, "smtp_host": "localhost", "smtp_port": self.host.smtp_port}

    def connect(self, by: httpx.Client | None = None) -> int:
        """The mailbox, read in full."""
        from CortexOS.crew import mail

        got = (by or self.owner).post("/crew/mail/accounts", json=self.mailbox())
        assert got.status_code == 200, got.text
        mail.current().undo_s = 0
        (by or self.owner).post("/crew/mail/sync", json={})
        self.until(lambda: self.owner.get("/crew/mail/threads").json()["total"] > 3)
        return int(got.json()["id"])

    @staticmethod
    def until(true: Any, seconds: float = 30) -> Any:
        end = time.time() + seconds
        while time.time() < end:
            if got := true():
                return got
            time.sleep(0.05)
        raise AssertionError("it did not come")

    def private(self, who: httpx.Client) -> str:
        return str(who.post("/crew/netie/threads", json={}).json()["id"])

    def say(self, who: httpx.Client, thread: str, text: str, *steps: Any) -> None:
        """Write in the company room, or in a private thread, and wait until the model has done ``steps``. Where several people
        work that room is everyone's, and Netie is named there, because it answers only then."""
        if self.people and not thread and "netie" not in text.lower():
            text = f"Netie, {text}"
        self.model.room = list(steps)
        got = who.post("/crew/netie/room", json={"text": text, "thread": thread})
        assert got.status_code == 201, got.text
        self.idle(thread or who.get("/crew/netie/room").json()["space_id"])

    def idle(self, space: str) -> None:
        time.sleep(0.1)
        self.until(lambda: not self.crew.runtime._space_run.get(space))

    def told(self, space: str) -> list[str]:
        """What the tools said in this chat, oldest first."""
        return [str(m["content"]) for m in self.crew.store.list_messages(space, limit=10_000) if m["role"] == "tool"]

    def close(self) -> None:
        from CortexOS.crew import computers_routes, mail, netie_brain

        for one in self.clients:
            one.close()
        self.server.should_exit = True
        self.thread.join(10)
        mail.stop()
        computers_routes.stop_for(self.folder)
        mail.configure(self.folder)
        mail._root = None
        netie_brain._open.clear()
        self.dms.server.shutdown()
        self.dms.server.server_close()
        self.vault.stop()
        self.host.__exit__()
        os.environ.pop("CREW_MAIL_TEST_HOSTS", None)
