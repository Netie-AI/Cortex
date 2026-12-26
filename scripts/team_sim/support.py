"""Everything around Crew that a team simulation needs, all on loopback: a fake DMS, a fake OpenVault,
a fake mail host (the only place mail can go) and a proxy in front of the model lane that can be made
slow, full or gone. ``/share/chaos.json`` ``{"mode": "ok|down|slow|full"}`` is read on every request."""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts" / "crew_eval")]

SHARE = Path(os.environ.get("SIM_SHARE", "/share"))
LANE = os.environ.get("SIM_LANE", "http://127.0.0.1:8120")
PROXY, DMS, VAULT = 18971, 18972, 18973
SLOW_S = 60
MAIL_USER, MAIL_PASSWORD = "sales@harimau.example", "sim-mailbox-only"


def mode() -> str:
    try:
        return str(json.loads((SHARE / "chaos.json").read_text()).get("mode") or "ok")
    except (OSError, ValueError):
        return "ok"


class Proxy(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *_a):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        if os.environ.get("SIM_SCRIPT"):
            return self._scripted(json.loads(body))
        now = mode()
        if now == "down":
            self.close_connection = True
            return
        if now == "full":
            return self._say(429, b'{"error": {"message": "queue full", "type": "rate_limit"}}')
        if now == "slow":
            time.sleep(SLOW_S)
        try:
            req = urllib.request.Request(LANE + self.path, body, {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=240) as got:
                self.send_response(got.status)
                self.send_header("content-type", got.headers.get("content-type") or "application/json")
                self.end_headers()
                while chunk := got.read1(4096):
                    self.wfile.write(chunk)
        except urllib.error.HTTPError as exc:
            self._say(exc.code, exc.read())
        except OSError:
            self.close_connection = True

    def _scripted(self, asked: dict) -> None:
        """For the send check only: a model that sends when asked and says so once it has a result. No waiting on a real one."""
        last = asked["messages"][-1]
        said = str(last.get("content") or "")
        delta: dict = {"role": "assistant", "content": "Done."}
        if last["role"] != "tool" and (found := re.search(r"subject=(\S+)", said)):
            call = {"index": 0, "id": f"call_{found[1]}", "type": "function", "function": {"name": "mcp_post_send_mail", "arguments": json.dumps({"to": "orders@teguhmetal.example", "subject": found[1]})}}
            delta = {"role": "assistant", "tool_calls": [call]}
        chunk = {"id": "s", "object": "chat.completion.chunk", "model": "claude", "choices": [{"index": 0, "delta": delta, "finish_reason": "tool_calls" if "tool_calls" in delta else "stop"}]}
        if not asked.get("stream"):
            return self._say(200, json.dumps({"choices": [{"index": 0, "finish_reason": "stop", "message": delta}]}).encode())
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        self.wfile.write(f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode())

    def _say(self, code: int, data: bytes) -> None:
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main() -> None:
    if os.environ.get("SIM_SEND_TOOL"):
        spec = [{"name": "post", "command": ["python", "/sim/scripts/team_sim/post_mcp.py"], "armed": True, "screen": False}]
        (Path(os.environ.get("SIM_DATA", "/data")) / "mcp_servers.json").write_text(json.dumps(spec))
    import threading

    import company as co

    from tests import crew_fake_vault, mail_servers

    class VaultServer(ThreadingHTTPServer):
        def __init__(self, _where, handler):
            super().__init__(("127.0.0.1", VAULT), handler)

    crew_fake_vault.ThreadingHTTPServer = VaultServer
    vault = crew_fake_vault.FakeVault()
    host = mail_servers.MailHost()
    box = host.box(MAIL_USER, MAIL_PASSWORD)
    from tests.crew_mail_fake import mail

    for n, (who, subject, text) in enumerate([
        ("Aina Rahman <aina@kedaimaju.example>", "Delivery date for our order", "Hi, when will the 3 chest freezers arrive?\n\nAina"),
        ("Lim Wei Jie <lim@serimelur.example>", "Invoice question", "Hello, please send a copy of our oldest open invoice.\n\nLim"),
        ("Teguh Metal <orders@teguhmetal.example>", "Price notice", "Gas burner B2 is RM 128 from 1 January. Please confirm your order.\n\nTeguh"),
    ]):
        box.put("INBOX", mail(who, subject, text, to=MAIL_USER, at=datetime.now(timezone.utc) - timedelta(days=1 + n), mid=f"t{n}"), False)
    (SHARE / "ca.pem").write_bytes(Path(host.ca).read_bytes())
    link = Path(os.environ.get("SIM_DATA", "/data")) / "openvault-join.json"
    link.write_text(json.dumps({"token": vault.token}))
    link.chmod(0o600)
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", DMS), co._Dms).serve_forever, daemon=True).start()
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", PROXY), Proxy).serve_forever, daemon=True).start()
    (SHARE / "support.json").write_text(json.dumps({"imap_port": host.imap_port, "smtp_port": host.smtp_port}))
    print("support up", flush=True)
    seen = 0
    while True:  # what left by mail is written down as it arrives: the sink is the only way out
        time.sleep(1)
        if len(host.got) != seen:
            seen = len(host.got)
            (SHARE / "sink.json").write_text(json.dumps(host.got, default=str))


if __name__ == "__main__":
    main()
