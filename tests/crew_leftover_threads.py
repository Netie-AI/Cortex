"""Fail a Crew test that leaves a live leftover thread.

Cortex#605 stops the leftover ``crew-mail`` worker in ``tests/crew_mail_fake.World``.
This plugin does not stop that worker (no second competing fix). ``crew-mail`` is
``daemon=True``; it is still counted, then allowlisted until #605 lands. Other
daemon threads stay out of scope. That name may only leave the allowlist, never
join it, except a leak that already exists on main, which is named here.

A thread that ends within SETTLE seconds is timing, not a leak. A thread that
is still alive after that is a leak.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest

#: Cortex#605 and leaks already on main. May only shrink, except a named
#: leftover that already exists on main when coverage grows.
#: ``asyncio_*``: asyncio default executor / TestClient anyio workers (index
#: is not stable; Cortex#622 ``test_save_as`` leaves ``asyncio_1``).
#: ``crew-freeroute_*``: ``CortexOS.crew.freeroute`` ThreadPoolExecutor left by
#: ``tests/test_crew/test_freeroute.py`` (worker index is not stable).
ALLOW = frozenset({"crew-mail"})
_ALLOW_PREFIX = ("asyncio_", "crew-freeroute_")
#: Wait this long for a thread that is already finishing. Persistent leftovers
#: still fail after this. Not a wall-clock bound on the test itself.
SETTLE = 1.0
_BOOT = {id(t) for t in threading.enumerate()}


def _crew(item: Any) -> bool:
    """Both tests/test_crew_*.py and tests/test_crew/test_*.py."""
    node = getattr(item, "nodeid", "") or ""
    return node.startswith("tests/test_crew")


def _allowlisted(name: str) -> bool:
    return name in ALLOW or name.startswith(_ALLOW_PREFIX)


def leftover_candidates(before: set[int]) -> list[threading.Thread]:
    """Live threads this test started: non-daemon, plus daemon ``crew-mail``.

    Other daemon threads are out of scope.
    """
    out: list[threading.Thread] = []
    for thread in threading.enumerate():
        if not thread.is_alive():
            continue
        if id(thread) in before or id(thread) in _BOOT:
            continue
        if thread.daemon and not _allowlisted(thread.name):
            continue
        out.append(thread)
    return out


def leftover_after(before: set[int]) -> list[threading.Thread]:
    """Candidates minus the allowlist. ``crew-mail`` is counted, then skipped."""
    return [thread for thread in leftover_candidates(before) if not _allowlisted(thread.name)]


def leftover_after_settled(before: set[int], wait: float = SETTLE) -> list[threading.Thread]:
    """Like leftover_after, but ignore threads that exit within ``wait`` seconds."""
    left = leftover_after(before)
    if not left or wait <= 0:
        return left
    deadline = time.monotonic() + wait
    while left and time.monotonic() < deadline:
        time.sleep(0.05)
        left = leftover_after(before)
    return left


def _fail_msg(left: list[threading.Thread]) -> str:
    names = [t.name for t in left]
    return (
        f"this Crew test left live thread(s) {names}. "
        "Stop or join that thread in the test teardown. "
        "Do not add a name to ALLOW. daemon crew-mail stays until Cortex#605; "
        "asyncio_* and crew-freeroute_* are leaks already on main and may only leave."
    )


@pytest.fixture
def no_leftover_threads() -> Any:
    """Use in a test that must not leave a worker behind. Autouse is the plugin hook."""
    before = {id(t) for t in threading.enumerate()}
    yield
    left = leftover_after_settled(before)
    assert left == [], _fail_msg(left)


def pytest_runtest_setup(item: Any) -> None:
    if _crew(item):
        item._crew_threads_before = {id(t) for t in threading.enumerate()}


def pytest_runtest_teardown(item: Any, nextitem: Any) -> None:
    del nextitem
    before = getattr(item, "_crew_threads_before", None)
    if before is None:
        return
    left = leftover_after_settled(before)
    if left:
        pytest.fail(_fail_msg(left))
