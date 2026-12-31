"""Asks OpenVault ahead of time, on threads, so that nobody's page waits for its answer.

Crew is one event loop. Over twenty places ask on it which AI is connected, a sent message among
them. Each answer is kept for five seconds, and the first read after that asked again while
everybody waited. Here the kept answers are renewed before they run out.

An answer is never older than it was before this. While nobody uses Crew, nothing is asked.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

from CortexOS.crew import freeroute, openvault
from CortexOS.integrations import freeroute as core

if TYPE_CHECKING:
    from starlette.types import ASGIApp, Receive, Scope, Send

#: A new round starts this often, whether or not the last one is back. One round takes at most 3 s
#: (two questions of 1.5 s each), so an answer is at most 4.5 s old. It counts for 5 s (``core.ARMING_TTL_S``).
EVERY_S = 1.5
#: This long after the last request the rounds stop.
QUIET_S = 60.0

_log = logging.getLogger(__name__)


def _ask_armed() -> None:
    core.arming(fresh=True)


def _ask_rows() -> None:
    openvault.list_vault_keys(fresh=True)


class Warm:
    """The rounds run while requests come in. The first request after a quiet time waits for the first round, alone."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._seen = 0.0
        self._rounds: asyncio.Task[None] | None = None
        self._first: asyncio.Event | None = None
        self._threads = ThreadPoolExecutor(max_workers=6, thread_name_prefix="vault-warm")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and str(scope["path"]).startswith("/crew/") and not freeroute.crew_off():
            self._seen = time.monotonic()
            if self._rounds is None or self._rounds.done():
                self._first = asyncio.Event()
                self._rounds = asyncio.create_task(self._go(self._first))
            if self._first is not None and not self._first.is_set():
                await self._first.wait()
        await self.app(scope, receive, send)

    async def _round(self) -> None:
        loop = asyncio.get_running_loop()
        for got in await asyncio.gather(
            *(loop.run_in_executor(self._threads, ask) for ask in (_ask_armed, _ask_rows)), return_exceptions=True
        ):
            if isinstance(got, Exception):  # the page that needs it asks by itself, and says what is wrong
                _log.warning("Crew could not ask the vault ahead of time: %s", type(got).__name__)

    async def _go(self, first: asyncio.Event) -> None:
        going: set[asyncio.Task[None]] = set()
        try:
            while time.monotonic() - self._seen < QUIET_S and not freeroute.crew_off():
                task = asyncio.create_task(self._round())
                going.add(task)
                task.add_done_callback(going.discard)
                task.add_done_callback(lambda _: first.set())
                await asyncio.sleep(EVERY_S)
        finally:
            first.set()
            for task in list(going):
                task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.gather(*going, return_exceptions=True)
