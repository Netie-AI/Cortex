"""A computer for one helper: a small screen, a browser, a folder and Python, behind a small HTTP server.

Every request needs the token. Without a token file it does not start. One lock: one thing is done at a time, but a
picture, a person taking over and a person's answer never wait for it.

It runs in a container without any network (see ``run.sh``). ``python3 box.py --here DIR`` runs all parts in one process
on this machine, on 127.0.0.1 only, for trying it out.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import hmac
import http.server
import json
import logging
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import door
import gate_check
import runner
from browser import HELPER, PERSON, Browser, Refusal, free_name, safe_name
from pipe import Lost, Slow, Wrong

log = logging.getLogger("box")
VERSION = "1"
MOST_BODY, MOST_FILE, MOST_FOLDER, MOST_FILES = 2 * 1024 * 1024, 60 * 1024 * 1024, 500 * 1024 * 1024, 500
TOKEN_LETTERS = 32


class Way:
    """The browser's proxy on the loopback. It carries bytes to the door and remembers why the door said no."""

    def __init__(self, out: Path) -> None:
        self.out, self.port, self.check_port = str(out), 0, 0
        self._why: dict[str, tuple[float, str]] = {}
        self._ready = threading.Event()
        threading.Thread(target=lambda: asyncio.run(self._run()), daemon=True, name="way").start()
        self._ready.wait(10)

    async def _run(self) -> None:
        server = await asyncio.start_server(self._one, "127.0.0.1", 0, limit=door.HEAD)
        self.port = server.sockets[0].getsockname()[1]
        self._ready.set()
        async with server:
            await server.serve_forever()

    async def _one(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 60)
            method, target = head.split(b"\r\n", 1)[0].decode("latin-1").split(" ")[:2]
            host = door._host_port(target, 443)[0] if method == "CONNECT" else urlsplit(target).hostname or ""
            if self.check_port and host == gate_check.HOST:
                there = await asyncio.open_connection("127.0.0.1", self.check_port, limit=door.HEAD)
                if method == "CONNECT":  # a live connection: let it through, so that the check sees it
                    writer.write(b"HTTP/1.1 200 Go\r\n\r\n")
                    head = b""
            else:
                there = await asyncio.open_unix_connection(self.out, limit=door.HEAD)
            there[1].write(head)
            first = asyncio.create_task(self._back(there[0], writer, host))
            try:
                await self._through(reader, there[1], first)
            finally:
                there[1].close()
        except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError, door.Refused):
            pass
        finally:
            writer.close()

    async def _through(self, reader: asyncio.StreamReader, up: asyncio.StreamWriter, back: asyncio.Task[None]) -> None:
        go = asyncio.create_task(door._pump(reader, up))
        try:
            await back
        finally:
            go.cancel()
            with contextlib.suppress(asyncio.CancelledError, OSError, asyncio.TimeoutError):
                await go

    async def _back(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, host: str) -> None:
        first = await reader.read(65536)
        if first.startswith(b"HTTP/1.1 403 Not opened\r\nX-Netie-Why: "):
            self._why[host] = (time.monotonic(), first.split(b"X-Netie-Why: ", 1)[1].split(b"\r\n", 1)[0].decode("latin-1"))
            for old in list(self._why)[:-200]:
                del self._why[old]
        writer.write(first)
        await writer.drain()
        await door._pump(reader, writer)

    def why(self, host: str) -> str:
        at, why = self._why.get(host, (0.0, ""))
        return why if time.monotonic() - at < 60 else ""


class Box:
    def __init__(self, token: str, home: Path, files: Path, browser: str, way: Way, run_with: Any, *, headless: bool, display: str = "", sandbox: bool = True, check: bool = True, **for_tests: Any) -> None:
        self.token, self.files, self.home, self.way, self.run_with = token.encode(), files, home, way, run_with
        self.lock = threading.Lock()
        self.gate = "checking" if check else "open"
        self.begun = time.time()
        self.browser = Browser(browser, home, files, f"http://127.0.0.1:{way.port}", headless=headless, display=display, sandbox=sandbox, why_refused=way.why, **for_tests)
        if check:
            threading.Thread(target=self._check, daemon=True, name="gate check").start()

    def _check(self) -> None:
        """At the start, before anybody may do anything: is the gate really shut?"""
        with self.lock:
            site = gate_check.Site()
            kept, holes = self.browser.known_hosts, ["the check did not end"]
            try:
                self.way.check_port = site.port
                self.browser.known_hosts = kept | {gate_check.HOST}
                own = self.browser.home
                self.browser.home = own / "check"
                try:
                    self.browser.start()
                    holes = gate_check.run(self.browser, site)
                except (Lost, Slow, Wrong, OSError):
                    with contextlib.suppress(OSError):
                        log.error("what the browser said: %s", (own / "check" / "browser.log").read_text(errors="replace")[-1500:])
                    raise
                finally:
                    self.browser.stop()
                    shutil.rmtree(own / "check", ignore_errors=True)
                    self.browser.home = own
            except (Lost, Slow, Wrong, Refusal, OSError, KeyError) as exc:
                holes = [f"the browser did not work: {exc}"]
            finally:
                self.way.check_port = 0
                self.browser.known_hosts = kept
                self.browser.held.clear()
                self.browser.dropped = 0
                site.close()
            self.gate = "shut" if not holes else "It did not pass its check: " + "; ".join(holes)[:400]
            log.info("the gate: %s", self.gate)
            if not holes:
                with contextlib.suppress(Lost, Slow, Wrong):
                    self.browser.start()

    def _open(self) -> None:
        if self.gate == "checking":
            raise Busy("This computer is still starting. Try again in a few seconds.")
        if self.gate != "shut" and self.gate != "open":
            raise Refusal("This computer keeps its browser shut, because it could not make sure that nothing is sent without a yes. Whoever looks after it finds the reason in its state.")
        self.browser.ready()

    # -- what can be asked for

    def state(self) -> dict[str, Any]:
        files = self.listing()
        return {"version": VERSION, "gate": self.gate, "python": self.run_with is not None, "since": self.begun, **self.browser.state(), "waiting": self.browser.waiting() if self.browser.alive else [], "files": len(files), "bytes": sum(f["size"] for f in files)}

    def see(self, body: dict[str, Any]) -> dict[str, Any]:
        with self._hold():
            self._open()
            return self.browser.see(again=body.get("again") is True, find=str(body.get("find") or ""), long=body.get("long") is True)

    def do(self, body: dict[str, Any]) -> dict[str, Any]:
        with self._hold():
            self._open()
            return self.browser.do(body)

    def _hold(self) -> Any:
        if not self.lock.acquire(timeout=1 if self.gate == "checking" else 40):
            raise Busy("This computer is still starting. Try again in a few seconds." if self.gate == "checking" else "This computer is still busy with the step before.")
        return contextlib.closing(_Unlock(self.lock))

    def answer(self, body: dict[str, Any]) -> dict[str, Any]:
        return self.browser.say(str(body.get("hold") or ""), body.get("yes") is True, str(body.get("digest") or ""))

    def profile(self, body: dict[str, Any]) -> dict[str, Any]:
        """Open the browser profile of one helper and person. A profile is only ever opened under its own key."""
        key = str(body.get("key") or "")
        if key and not re.fullmatch(r"[0-9a-f]{32}", key):
            raise Refusal("That is not a profile.")
        with self._hold():
            b = self.browser
            if key != b.profile:
                b.close()
                b.profile, b.held, b.dropped = key, {}, 0
                if self.gate in {"shut", "open"}:
                    b.start()
        return {"ok": True}

    def forget(self, body: dict[str, Any]) -> dict[str, Any]:
        with self._hold():
            return self.browser.forget_site(str(body.get("site") or ""))

    def hand(self, body: dict[str, Any]) -> dict[str, Any]:
        to = body.get("to")
        if to not in {HELPER, PERSON}:
            raise Refusal("It can be handed to the person or to the helper.")
        if to == PERSON:
            self._open()
        self.browser.hand_to(to)
        return {"mode": self.browser.mode}

    def input(self, body: dict[str, Any]) -> dict[str, Any]:
        self._open()
        return self.browser.input(body)

    def run(self, body: dict[str, Any]) -> dict[str, Any]:
        self.browser._no_person()
        code = str(body.get("code") or "")
        if not code.strip():
            raise Refusal("There is no program.")
        if self.run_with is None:
            raise Refusal("Programs are switched off on this computer, because it cannot give them a place without a network.")
        with self._hold():
            before = {f["name"]: (f["size"], f["at"]) for f in self.listing()}
            try:
                got = self.run_with(code)
            except (OSError, ValueError) as exc:
                raise Refusal("The part of this computer that runs programs does not answer.") from exc
            got["files"] = [f["name"] for f in self.listing() if before.get(f["name"]) != (f["size"], f["at"])]
        return {**got, "out": self.browser.hide(got["out"])}

    def clean(self) -> dict[str, Any]:
        """As new: the browser with all it knew, the folder, and everything remembered."""
        with self._hold():
            if self.browser.profile:
                self.browser.close()
                self.browser.profile = ""
            self.browser.stop()
            for folder in (self.home, self.files):
                for one in folder.iterdir() if folder.is_dir() else ():
                    if one == self.home / "profiles":  # kept sign-ins, each opened only under its own key
                        continue
                    shutil.rmtree(one, ignore_errors=True) if one.is_dir() and not one.is_symlink() else one.unlink(missing_ok=True)
            b = self.browser
            b.hidden, b.held, b.saved, b.coming, b.dropped, b.mode, b.typed_since = set(), {}, [], {}, 0, HELPER, False
            if self.gate in {"shut", "open"}:
                b.start()
        return {"ok": True}

    # -- the folder

    def listing(self) -> list[dict[str, Any]]:
        out = []
        for one in sorted(self.files.iterdir()) if self.files.is_dir() else ():
            with contextlib.suppress(OSError):
                if one.is_file() and not one.is_symlink() and not one.name.startswith("."):
                    seen = one.stat()
                    out.append({"name": one.name, "size": seen.st_size, "at": seen.st_mtime})
        return out[:MOST_FILES]

    def path(self, raw: str) -> Path:
        name = safe_name(raw)
        path = self.files / name
        if not name or name != raw or path.is_symlink() or not path.is_file():
            raise Missing("There is no file with that name in the folder.")
        return path

    def put(self, raw: str, data: bytes) -> dict[str, Any]:
        name = safe_name(raw)
        if not name:
            raise Refusal("Give the file a name.")
        there = self.listing()
        if len(there) >= MOST_FILES or sum(f["size"] for f in there) + len(data) > MOST_FOLDER:
            raise Refusal("The folder of this computer is full.")
        name = free_name(self.files, name)
        (self.files / name).write_bytes(data)
        return {"name": name, "size": len(data)}


class _Unlock:
    def __init__(self, lock: threading.Lock) -> None:
        self.close = lock.release


class Busy(Exception):
    pass


class Missing(Exception):
    pass


def handler(box: Box) -> type[http.server.BaseHTTPRequestHandler]:
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 60
        server_version, sys_version = "box", ""

        def log_message(self, *_a: Any) -> None:  # what is asked for is nobody's business but Crew's
            pass

        def address_string(self) -> str:
            return "crew"

        def _say(self, code: int, body: Any = None, kind: str = "application/json", more: dict[str, str] | None = None) -> None:
            raw = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else b""
            self.send_response(code)
            for k, v in {"content-type": kind, "content-length": str(len(raw)), "cache-control": "no-store", "x-content-type-options": "nosniff", **(more or {})}.items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(raw)

        def _body(self, most: int) -> bytes | None:
            size = self.headers.get("content-length") or "0"
            if self.headers.get("transfer-encoding") or not size.isdigit() or int(size) > most:
                self.close_connection = True
                left = int(size) if size.isdigit() and int(size) < 4 * most else 0
                while left > 0 and (piece := self.rfile.read(min(left, 1 << 20))):  # heard out, so that the answer is heard too
                    left -= len(piece)
                self._say(413, {"error": "That is too much at once."})
                return None
            return self.rfile.read(int(size))

        def _any(self) -> None:
            given = (self.headers.get("authorization") or "").encode("latin-1", "replace")
            if not hmac.compare_digest(hashlib.sha256(given).digest(), hashlib.sha256(b"Bearer " + box.token).digest()):
                time.sleep(0.5)
                self.close_connection = True
                self._say(401, {"error": "The token is missing or wrong."})
                return
            path = urlsplit(self.path).path
            try:
                self._route(f"{self.command} {path}", path)
            except Refusal as exc:
                self._say(409, {"error": str(exc)})
            except Missing as exc:
                self._say(404, {"error": str(exc)})
            except Busy as exc:
                self._say(503, {"error": str(exc)})
            except (Lost, Slow, Wrong) as exc:
                log.warning("%s: %s", path, exc)
                self._say(503, {"error": "The browser did not answer. Look again; it starts anew if it has to."})
            except OSError as exc:
                log.warning("%s: %s", path, exc)
                with contextlib.suppress(OSError):
                    self._say(507, {"error": "The disk of this computer did not take that."})
            except Exception:
                log.exception("%s", path)
                self._say(500, {"error": "Something in this computer went wrong. It is written in its log."})

        def _route(self, asked: str, path: str) -> None:
            if asked == "GET /state":
                return self._say(200, box.state())
            if asked == "GET /picture":
                return self._picture()
            if path.startswith("/files"):
                return self._files(path)
            posts = {"/see": box.see, "/do": box.do, "/answer": box.answer, "/hand": box.hand, "/input": box.input, "/run": box.run, "/forget": box.forget, "/profile": box.profile}
            if self.command == "POST" and (path in posts or path == "/clean"):
                raw = self._body(MOST_BODY)
                if raw is None:
                    return None
                try:
                    body = json.loads(raw or b"{}")
                except (ValueError, RecursionError):
                    body = None
                if not isinstance(body, dict):
                    return self._say(400, {"error": "Send one JSON object."})
                return self._say(200, box.clean() if path == "/clean" else posts[path](body))
            self.close_connection = True
            return self._say(404, {"error": "There is nothing here."})

        def _picture(self) -> None:
            if box.gate == "checking" or not box.browser.alive or not box.browser.up:
                return self._say(503, {"error": "There is no picture yet."})
            data = box.browser.picture()
            mark = '"' + hashlib.sha256(data).hexdigest()[:24] + '"'
            if self.headers.get("if-none-match") == mark:
                return self._say(304, b"", "image/jpeg", {"etag": mark})
            return self._say(200, data, "image/jpeg", {"etag": mark})

        def _files(self, path: str) -> None:
            if path == "/files" and self.command == "GET":
                return self._say(200, {"files": box.listing()})
            name = unquote(path.removeprefix("/files/"))
            if self.command == "PUT":
                data = self._body(MOST_FILE)
                return None if data is None else self._say(200, box.put(name, data))
            if self.command == "GET":
                return self._say(200, box.path(name).read_bytes(), "application/octet-stream")
            if self.command == "DELETE":
                box.path(name).unlink()
                return self._say(200, {"ok": True})
            return self._say(405, {"error": "That cannot be done with a file."})

        do_GET = do_POST = do_PUT = do_DELETE = _any

    return Handler


class _Unix(http.server.ThreadingHTTPServer):
    address_family = socket.AF_UNIX
    daemon_threads = True

    def server_bind(self) -> None:
        Path(self.server_address).unlink(missing_ok=True)  # type: ignore[arg-type]
        self.socket.bind(self.server_address)
        self.server_name, self.server_port = "box", 0


class _Tcp(http.server.ThreadingHTTPServer):
    daemon_threads = True


# -- starting


def read_token(path: str) -> str:
    """The token, or an end with one sentence. A short one is no token."""
    if not path:
        raise SystemExit("There is no token. Name a file that holds one in CREW_BOX_TOKEN_FILE. Without it the computer does not start.")
    try:
        token = Path(path).read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError) as exc:
        raise SystemExit(f"The token file {path} cannot be read: {getattr(exc, 'strerror', '') or 'it is not plain text'}.") from None
    if len(token) < TOKEN_LETTERS or token.split() != [token]:
        raise SystemExit(f"The token in {path} is too short. Make one with: openssl rand -hex 32")
    return token


def find_browser() -> str:
    for one in (os.environ.get("CREW_BOX_BROWSER", ""), "/usr/lib/chromium/chromium", "chromium", "chromium-browser", "google-chrome"):
        if one and (found := shutil.which(one)):
            return found
    raise SystemExit("There is no Chromium on this computer.")


def can_sandbox() -> bool:
    """Whether Chromium may build its own walls inside the container. They need a namespace of the user's own."""
    if os.geteuid() == 0:
        return False
    tool = shutil.which("unshare")
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        return tool is not None and subprocess.run([tool, "--user", "--map-root-user", "--pid", "--net", "--fork", "true"], capture_output=True, timeout=10, check=False).returncode == 0
    return False


def screen(folder: Path) -> str:
    """A small screen that nobody sees. Without one the browser draws in memory only."""
    if (tool := shutil.which("Xvfb")) is None:
        return ""
    read, write = os.pipe()
    with (folder / "screen.log").open("wb") as out:
        subprocess.Popen([tool, "-displayfd", str(write), "-screen", "0", "1280x920x24", "-nolisten", "tcp"], pass_fds=(write,), stdout=out, stderr=out, start_new_session=True)
    os.close(write)
    os.set_blocking(read, False)
    for _ in range(100):
        time.sleep(0.05)
        with contextlib.suppress(BlockingIOError):
            if said := os.read(read, 20):
                return ":" + said.decode().strip()
            break
    return ""


def main() -> int:
    ask = argparse.ArgumentParser(description="A computer for a helper.")
    ask.add_argument("--here", metavar="DIR", help="run all parts in one process on 127.0.0.1, with everything in DIR")
    ask.add_argument("--port", type=int, default=8700)
    ask.add_argument("--healthy", action="store_true", help="say whether the box in this container answers")
    got = ask.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stderr)
    env = os.environ
    token = read_token(env.get("CREW_BOX_TOKEN_FILE", ""))
    wire = Path(env.get("CREW_BOX_WIRE") or "/wire")
    if got.healthy:
        return _healthy(token, wire / "in.sock")
    browser = find_browser()
    if got.here:
        folder = Path(got.here).resolve()
        home, files, wire = folder / "home", folder / "files", Path(tempfile.mkdtemp(prefix="box-"))
        _door_here(door.Door(shut=door.networks(env.get("CREW_BOX_ALSO_SHUT", ""))), wire / "out.sock")
        before = runner.alone()
        run_with = None if before is None else (lambda code: runner.run(code, files, before))
    else:
        home, files = Path(env.get("CREW_BOX_HOME") or "/home/box"), Path(env.get("CREW_BOX_FILES") or "/files")
        links = {name for _n, name in socket.if_nameindex()} - {"lo", "tunl0", "sit0", "ip6tnl0", "gre0", "gretap0", "erspan0", "ip_vti0", "ip6_vti0", "ip6gre0"}
        if links:
            print(f"This container has a network ({', '.join(sorted(links))}). A box runs only without one: start it with run.sh.", file=sys.stderr)
            return 2
        run_path = env.get("CREW_BOX_RUN") or "/run-wire/run.sock"
        run_with = lambda code: runner.ask(run_path, code)  # noqa: E731
    for one in (home, files):
        one.mkdir(parents=True, exist_ok=True)
    display = "" if env.get("CREW_BOX_HEADLESS") == "1" else screen(home)
    box = Box(token, home, files, browser, Way(wire / "out.sock"), run_with, headless=not display, display=display, sandbox=can_sandbox())
    server: http.server.ThreadingHTTPServer
    if got.here:
        server = _Tcp(("127.0.0.1", got.port), handler(box))
        print(f"http://127.0.0.1:{got.port}", flush=True)
    else:
        old = os.umask(0o077)
        server = _Unix(str(wire / "in.sock"), handler(box))  # type: ignore[arg-type]
        os.umask(old)

    def end(*_a: Any) -> None:
        box.browser.stop()
        os._exit(0)

    signal.signal(signal.SIGTERM, end)
    signal.signal(signal.SIGINT, end)
    server.serve_forever()
    return 0


def _door_here(one: door.Door, path: Path) -> None:
    ready = threading.Event()

    async def go() -> None:
        server = await asyncio.start_unix_server(one.out, str(path), limit=door.HEAD)
        ready.set()
        async with server:
            await server.serve_forever()

    threading.Thread(target=lambda: asyncio.run(go()), daemon=True, name="door").start()
    ready.wait(10)


def _healthy(token: str, path: Path) -> int:
    with contextlib.suppress(OSError), socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(10)
        s.connect(str(path))
        s.sendall(f"GET /state HTTP/1.1\r\nHost: box\r\nAuthorization: Bearer {token}\r\nConnection: close\r\n\r\n".encode())
        return 0 if b" 200 " in s.recv(64) else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
