"""What OpenVault and Ollama last said, so that nobody waits while Crew asks them.

Crew is one event loop. A question to the vault asked on it stops every person's page until the
vault answers, and over twenty places ask which AI is connected, a sent message among them. While
Crew runs, ``keep`` asks on a thread, and the loop reads the last answer. Off the loop, and
whenever ``keep`` does not run, a read asks as it always did.

An old answer never spends anything: FreeRoute checks the vault itself at each model call.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import threading
import time
from collections.abc import Callable
from typing import Any

#: As fresh as the caches of the vault itself (``freeroute.ARMING_TTL_S``).
FRESH_S = 5.0
#: How often Crew asks by itself, so that a quiet hour does not leave an old answer.
EVERY_S = 5.0
#: Older than this is not used at all: the reader asks, and waits.
OLDEST_S = 60.0

_log = logging.getLogger(__name__)
_lock = threading.Lock()
_keepers = 0
_asking = False
#: Goes up when a key is added or taken away, so an answer from before that is not kept.
_turn = 0
_last: tuple[float, tuple[str, ...], Any] | None = None


def _setup() -> tuple[str, ...]:
    """What the answer hangs on. Another vault address is another answer."""
    return tuple(os.environ.get(k, "") for k in ("CREW_OPENVAULT", "CREW_OPENVAULT_URL", "OPENVAULT_URL", "CREW_ALLOW_OLLAMA", "OLLAMA_HOST"))


def forget() -> None:
    """The next read asks again."""
    global _last, _turn
    with _lock:
        _last, _turn = None, _turn + 1


def _ask(ask: Callable[[], Any]) -> Any:
    global _last
    with _lock:
        turn = _turn
    began, setup, got = time.monotonic(), _setup(), ask()
    with _lock:
        if turn == _turn and (_last is None or _last[0] <= began):
            _last = (began, setup, got)
    return got


def _ask_behind(ask: Callable[[], Any]) -> None:
    global _asking
    with _lock:
        if _asking:
            return
        _asking = True

    def go() -> None:
        global _asking
        try:
            _ask(ask)
        except Exception:  # noqa: BLE001 - the last answer stays, and grows too old by itself
            _log.warning("Crew could not ask the vault what is connected", exc_info=True)
        finally:
            with _lock:
                _asking = False

    threading.Thread(target=go, daemon=True, name="vault-state").start()


def _on_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def read(ask: Callable[[], Any]) -> Any:
    """The answer of ``ask``, without a wait when the caller is the event loop."""
    if not _keepers or not _on_loop():
        return _ask(ask)
    with _lock:
        last = _last
    age = time.monotonic() - last[0] if last else OLDEST_S
    if last is None or last[1] != _setup() or age >= OLDEST_S:
        return _ask(ask)
    if age > FRESH_S:
        _ask_behind(ask)
    return last[2]


@contextlib.asynccontextmanager
async def keep(ask: Callable[[], Any]) -> Any:
    """Asks now, and again every ``EVERY_S``, for as long as Crew runs."""
    global _keepers

    async def again() -> None:
        while True:
            await asyncio.sleep(EVERY_S)
            _ask_behind(ask)

    forget()
    try:
        await asyncio.to_thread(_ask, ask)
    except Exception:  # noqa: BLE001 - Crew starts without a vault
        _log.warning("Crew could not ask the vault what is connected", exc_info=True)
    _keepers += 1
    task = asyncio.create_task(again())
    try:
        yield
    finally:
        _keepers -= 1
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        forget()
