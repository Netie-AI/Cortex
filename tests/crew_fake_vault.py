"""A small OpenVault for Crew tests: real HTTP on loopback, the answers of the real one, values in memory only.

    with fake_vault(monkeypatch, tmp_path) as ov:   # joined and ready
        ref = vault_client.put("mail", "Office", {"user": "a@b.example", "password": "..."})

``ov.sealed = True`` locks it, ``ov.stop()`` takes it away, ``ov.refuse = "text"`` makes the next add fail its test.
tests/test_crew_vault_live.py runs the same calls against the real OpenVault when it is on this machine.
"""

from __future__ import annotations

import contextlib
import json
import re
import secrets
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from CortexOS.crew import vault_client

AI = {"groq", "openai", "anthropic", "openrouter", "deepseek", "google", "cerebras", "mistral"}
SECRET_FIELDS = ("password", "key", "token", "secret")


class Say(Exception):
    def __init__(self, code: int, why: str = "", text: str = "") -> None:
        super().__init__(text)
        self.code, self.why, self.text = code, why, text


class FakeVault:
    def __init__(self) -> None:
        self.token = "ov_test_" + secrets.token_hex(16)
        self.joined = True
        self.sealed = False
        self.refuse = ""
        self.items: dict[str, dict[str, Any]] = {}
        self.values: dict[str, dict[str, Any]] = {}
        self.grants: dict[str, list[dict[str, Any]]] = {}
        self.tickets: dict[str, tuple[str, str]] = {}
        self.uses: list[dict[str, Any]] = []
        self.asked: dict[str, str] = {}
        self.proofs: dict[str, str] = {}
        self.calls: list[tuple[str, str]] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a: Any) -> None:
                return

            def _go(self) -> None:
                size = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(size) or b"{}") if size else {}
                path = urlsplit(self.path)
                fake.calls.append((self.command, path.path))
                try:
                    code, out = 200, fake.answer(self.command, path.path, body, self.headers)
                except Say as said:
                    code = said.code
                    out = {"detail": {"why": said.why, "text": said.text}} if said.why else {"detail": "Not Found"}
                raw = json.dumps(out).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = _go  # noqa: N815

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.http.shutdown()
        self.http.server_close()

    def _public(self, iid: str) -> dict[str, Any]:
        used = [u for u in self.uses if u["item_id"] == iid and u["result"] == "used"]
        return {**self.items[iid], "helpers": list(self.grants[iid]), "last_used": used[-1] if used else None}

    def answer(self, method: str, path: str, body: dict[str, Any], headers: Any) -> dict[str, Any]:
        if path == "/api/healthz":
            return {"status": "ok"}
        if path == "/api/local/grants" and method == "POST":
            gid = secrets.token_hex(6)
            self.asked[gid], self.proofs[gid] = "pending", secrets.token_hex(8)
            return {"grant_id": gid, "user_code": "AB12", "poll_secret": self.proofs[gid], "scope": body.get("scope", ""),
                    "approve_url": f"http://127.0.0.1:3010/grant/{gid}"}
        if (poll := re.fullmatch(r"/api/local/grants/(\w+)/poll", path)):
            if self.proofs.get(poll[1], "") != body.get("poll_secret"):
                raise Say(403, "not_the_asker", "Only the app that asked can collect this.")
            status = self.asked.get(poll[1], "missing")
            if status == "ready":
                self.asked[poll[1]] = "delivered"
            return {"status": status, "token": self.token if status == "ready" else None}
        if not path.startswith("/api/consumer/") or method != "POST":
            raise Say(404)
        if not self.joined or headers.get("authorization") != f"Bearer {self.token}":
            raise Say(401, "not_joined", "Not joined.")
        if self.sealed:
            raise Say(423, "sealed", "The vault is locked.")
        path = path.removeprefix("/api/consumer/")
        if path == "state":
            return {"state": "ready"}
        if path == "services":
            return {"services": [
                {"id": "mail", "name": "Mailbox", "kind": "signin", "steps": [], "fields": [
                    {"id": "user", "label": "Email address"}, {"id": "password", "label": "App password", "secret": True},
                    {"id": "host", "label": "Mail server"}]},
                {"id": "stripe", "name": "Stripe", "kind": "key", "steps": [], "fields": [{"id": "key", "label": "Key", "secret": True}]},
                {"id": "groq", "name": "Groq", "kind": "ai", "steps": [], "fields": [{"id": "key", "label": "Key", "secret": True}]},
            ]}
        if path == "items":
            return {"items": [self._public(i) for i in self.items]}
        if path == "items/add":
            return {"item": self._add(body)}
        if path == "uses":
            only = body.get("item") or ""
            return {"uses": [u for u in reversed(self.uses) if not only or u["item_id"] == only]}
        if path == "tickets":
            return self._ticket(body)
        if path == "tickets/redeem":
            iid, helper = self.tickets.pop(str(body.get("ticket")), ("", ""))
            if not iid:
                raise Say(409, "spent", "That was used already.")
            self._log(iid, helper, "used")
            return {"fields": dict(self.values[iid]), "service": self.items[iid]["service"]}
        what, iid = path.removeprefix("items/"), str(body.get("item"))
        if what not in {"get", "remove", "allow", "disallow", "replace", "test"}:
            raise Say(404)
        if iid not in self.items:
            raise Say(404, "unknown", "That is not in the vault.")
        if what == "remove":
            for held in (self.items, self.values, self.grants):
                held.pop(iid)  # type: ignore[attr-defined]
            return {"removed": True}
        if what == "allow":
            self._allow(iid, body)
        elif what == "disallow":
            self.grants[iid] = [g for g in self.grants[iid] if g["id"] != body.get("grant")]
        elif what == "replace":
            self._try()
            self.values[iid] = dict(body["fields"])
            self.items[iid]["last4"] = self._last4(body["fields"])
        elif what == "test":
            self._try()
        return {"item": self._public(iid)}

    @staticmethod
    def _last4(fields: dict[str, Any]) -> str:
        for name in SECRET_FIELDS:
            if len(str(fields.get(name) or "")) >= 16:
                return str(fields[name])[-4:]
        return ""

    def _try(self) -> None:
        if self.refuse:
            said, self.refuse = self.refuse, ""
            raise Say(422, "refused", said)

    def _allow(self, iid: str, body: dict[str, Any]) -> None:
        self.grants[iid].append({"id": secrets.token_hex(8), "helper": body["helper"], "until": body.get("until"),
                                 "service": body.get("service") or self.items[iid]["service"]})

    def _add(self, body: dict[str, Any]) -> dict[str, Any]:
        self._try()
        iid, fields = secrets.token_hex(12), body["fields"]
        self.items[iid] = {"id": iid, "service": body["service"], "service_name": str(body["service"]).title(),
                           "label": body["label"] or str(body["service"]).title(), "account": fields.get("user", ""), "site": fields.get("host", ""),
                           "last4": self._last4(fields), "tested_at": time.time(), "tested": "ok", "added_at": time.time(), "yours": True,
                           "kind": "ai" if body["service"] in AI else "key"}
        self.values[iid], self.grants[iid] = dict(fields), []
        for h in body["helpers"]:
            self._allow(iid, h)
        return self._public(iid)

    def _ticket(self, body: dict[str, Any]) -> dict[str, Any]:
        iid, helper = str(body["item"]), body["helper"]
        if iid not in self.items:
            raise Say(404, "unknown", "That is not in the vault.")
        today = time.strftime("%Y-%m-%d")
        ok = [g for g in self.grants[iid] if g["helper"] == helper and (not g["until"] or g["until"] >= today)]
        wrong = body.get("service") and body["service"] != self.items[iid]["service"]
        if not ok or wrong:
            self._log(iid, helper, "refused")
            raise Say(403, "not_allowed", f"{helper} may not use this. Allow it on the Vault page.")
        ticket = secrets.token_hex(12)
        self.tickets[ticket] = (iid, helper)
        return {"ticket": ticket, "service": self.items[iid]["service"]}

    def _log(self, iid: str, helper: str, result: str) -> None:
        self.uses.append({"item_id": iid, "label": self.items[iid]["label"], "service": self.items[iid]["service"],
                          "helper": helper, "result": result, "at": time.time(), "why": ""})


@contextlib.contextmanager
def fake_vault(monkeypatch: Any, data_dir: Path, *, joined: bool = True) -> Iterator[FakeVault]:
    ov = FakeVault()
    for name in ("OPENVAULT_BASE_URL", "OPENVAULT_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CREW_OPENVAULT", "1")
    monkeypatch.setenv("CREW_OPENVAULT_URL", ov.url)
    monkeypatch.setenv(vault_client.LINK_FILE_ENV, str(Path(data_dir) / "openvault-join.json"))
    if joined:
        vault_client._keep_link({"token": ov.token})
    try:
        yield ov
    finally:
        with contextlib.suppress(OSError):
            ov.stop()
