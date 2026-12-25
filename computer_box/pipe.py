"""Chromium, started here and spoken to over a pipe that nothing else can reach.

There is no debugging port: a port could be found by a page or by a program in the box. The browser reads its orders
from one file number and answers on another, and both belong to this process alone.
"""

from __future__ import annotations

import contextlib
import fcntl
import itertools
import json
import logging
import os
import signal
import subprocess
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

log = logging.getLogger("box")
LARGEST = 256 * 1024 * 1024


class Lost(Exception):
    """The browser, or the page in it, is not there any more."""


class Slow(Exception):
    """No answer in time."""


class Wrong(Exception):
    """The browser refused an order."""


def _reserve() -> None:
    """File numbers 3 and 4 belong to the browser's pipe, so nothing of ours may land on them."""
    while True:
        fd = os.open(os.devnull, os.O_RDONLY)
        if fd > 4:
            os.close(fd)
            return
        os.set_inheritable(fd, False)


class Chromium:
    def __init__(self, command: list[str], env: Mapping[str, str], on_event: Callable[[dict[str, Any]], None], log_to: Path) -> None:
        _reserve()
        to_read, self._out = os.pipe()
        self._in, to_write = os.pipe()
        theirs = [fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 20) for fd in (to_read, to_write)]
        os.close(to_read)
        os.close(to_write)

        def wire() -> None:
            os.dup2(theirs[0], 3)
            os.dup2(theirs[1], 4)

        with log_to.open("wb") as errors:
            self.process = subprocess.Popen(command, env=dict(env), preexec_fn=wire, pass_fds=(3, 4), stdin=subprocess.DEVNULL, stdout=errors, stderr=errors, start_new_session=True)  # noqa: PLW1509 - the pipe has to have these two numbers
        for fd in theirs:
            os.close(fd)
        self.on_event, self.alive = on_event, True
        self._ids = itertools.count(1)
        self._lock, self._came = threading.Lock(), threading.Condition()
        self._answers: dict[int, dict[str, Any] | None] = {}
        threading.Thread(target=self._read, daemon=True, name="browser").start()

    def _read(self) -> None:
        rest = bytearray()
        try:
            while piece := os.read(self._in, 1 << 20):
                rest += piece
                if len(rest) > LARGEST:
                    log.error("the browser sent more than fits; it is started again")
                    break
                while (end := rest.find(b"\0")) >= 0:
                    raw = bytes(rest[:end])
                    del rest[: end + 1]
                    self._take(raw)
        except OSError:
            pass
        with self._came:
            self.alive = False
            self._came.notify_all()
        self.kill()
        os.close(self._in)
        self._event({"method": "Browser.gone", "params": {}})

    def _take(self, raw: bytes) -> None:
        try:
            message = json.loads(raw)
        except ValueError:
            return
        if "id" in message:
            with self._came:
                if message["id"] in self._answers:
                    self._answers[message["id"]] = message
                    self._came.notify_all()
        else:
            self._event(message)

    def _event(self, message: dict[str, Any]) -> None:
        try:
            self.on_event(message)
        except Lost:
            pass
        except Exception:  # noqa: BLE001 - one odd event must not end the thread that hears all others
            log.exception("event %s", message.get("method"))

    def cast(self, method: str, params: Mapping[str, Any] | None = None, sid: str = "", *, _id: int = 0) -> None:
        """An order without waiting. The only kind an event may give."""
        order: dict[str, Any] = {"id": _id or next(self._ids), "method": method, "params": params or {}}
        if sid:
            order["sessionId"] = sid
        raw = json.dumps(order).encode() + b"\0"
        with self._lock:
            if not self.alive:
                raise Lost("the browser is not running")
            try:
                sent = 0
                while sent < len(raw):
                    sent += os.write(self._out, raw[sent:])
            except OSError as exc:
                raise Lost("the browser is not running") from exc

    def call(self, method: str, params: Mapping[str, Any] | None = None, sid: str = "", wait: float = 15) -> dict[str, Any]:
        n = next(self._ids)
        with self._came:
            self._answers[n] = None
        try:
            self.cast(method, params, sid, _id=n)
            with self._came:
                self._came.wait_for(lambda: self._answers[n] is not None or not self.alive, wait)
                answer = self._answers[n]
        finally:
            with self._came:
                self._answers.pop(n, None)
        if answer is None:
            raise (Slow(method) if self.alive else Lost("the browser is not running"))
        if "error" in answer:
            said = str(answer["error"].get("message") or "")
            raise Lost(said) if "ession with given id" in said or "Target closed" in said else Wrong(f"{method}: {said}")
        return dict(answer.get("result") or {})

    def kill(self) -> None:
        """At once, so that no page gets to say a last word."""
        with contextlib.suppress(OSError):
            os.killpg(self.process.pid, signal.SIGKILL)
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.process.wait(5)
        with self._lock:
            if self._out >= 0:
                with contextlib.suppress(OSError):
                    os.close(self._out)
                self._out = -1
            self.alive = False
