"""A stand-in Meetings server: the routes Crew asks, with the same rules for pieces of a recording, kept in memory."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

TOKEN = "stand-in-token"
TURNS = [
    {"start": 0.0, "end": 3.0, "spk": 0, "text": "We agreed to move the launch to the new shop."},
    {"start": 3.0, "end": 7.0, "spk": 1, "text": "I will send the price list on Friday."},
    {"start": 7.0, "end": 9.0, "spk": 0, "text": "Mei, please call the printer."},
]


class FakeMeetings:
    def __init__(self, folder: Path) -> None:
        self.meetings: dict[str, dict[str, Any]] = {}
        self.turns, self.speakers = TURNS, [{"spk": 0, "name": "Jian", "label": "Speaker 1"}, {"spk": 1, "name": "", "label": "Speaker 2"}]
        self.down, self.status = False, "done"
        self.asked: list[tuple[str, str]] = []
        self.token_file = folder / "meetings.token"
        self.token_file.write_text(TOKEN + "\n", encoding="utf-8")
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a: Any) -> None:
                pass

            def _say(self, body: Any, code: int = 200, kind: str = "application/json") -> None:
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _take(self) -> None:
                u = urlparse(self.path)
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                fake.asked.append((self.command, u.path))
                if fake.down:
                    return self._say({}, 502)
                if self.headers.get("X-Meet-Token") != TOKEN:
                    return self._say({"error": "no"}, 401)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                code, answer, kind = fake.route(self.command, u.path, q, body)
                self._say(answer, code, kind)

            do_GET = do_POST = do_PUT = do_DELETE = _take

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def route(self, method: str, path: str, q: dict[str, str], body: bytes) -> tuple[int, Any, str]:
        js, parts = "application/json", path.strip("/").split("/")
        if path == "/api/whoami":
            return 200, {"via": "token"}, js
        if path == "/api/rec/new":
            mid = f"20260101-1200-{len(self.meetings):04x}"
            self.meetings[mid] = {"status": "recording", "segs": {}, "body": json.loads(body), "audio": b""}
            return 201, {"id": mid}, js
        if path == "/api/upload":
            mid = f"20260101-1300-{len(self.meetings):04x}"
            self.meetings[mid] = {"status": self.status, "segs": {}, "body": q, "audio": body}
            return 201, {"id": mid}, js
        m = self.meetings.get(parts[2]) if len(parts) > 2 else None
        if m is None:
            return 404, {}, js
        if parts[1] == "rec" and parts[3] == "chunk":
            have = m["segs"].setdefault(int(q["seg"]), [])
            if int(q["n"]) != len(have):
                return 409, {"ok": False, "next": len(have)}, js
            have.append(body)
            return 200, {"ok": True, "next": len(have)}, js
        if parts[1] == "rec" and parts[3] == "done":
            if m["status"] == "recording":
                m["audio"] = b"".join(b"".join(v) for _, v in sorted(m["segs"].items()))
                m["status"] = self.status
            return 200, {"id": parts[2]}, js
        if method == "DELETE":
            del self.meetings[parts[2]]
            return 200, {"ok": True}, js
        if len(parts) == 4 and parts[3] == "audio":
            return 200, m["audio"], "audio/webm"
        done = m["status"] == "done"
        return 200, {"id": parts[2], "status": m["status"], "has_audio": True, "duration": 9 if done else 0, "turns": self.turns if done else [], "speakers": self.speakers if done else []}, js

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
