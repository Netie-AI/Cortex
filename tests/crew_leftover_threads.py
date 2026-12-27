"""Fail a Crew test that leaves a live non-daemon thread.

Cortex#605 stops the leftover ``crew-mail`` worker in ``tests/crew_mail_fake.World``.
This plugin does not stop that worker (no second competing fix). It still names
``crew-mail`` so a test that inherits one does not fail until #605 lands. That
name may only leave the allowlist, never join it.
"""

from __future__ import annotations

import threading
from typing import Any

import pytest

#: Cortex#605. May only shrink.
ALLOW = frozenset({"crew-mail"})
_BOOT = {id(t) for t in threading.enumerate()}


def _crew(item: Any) -> bool:
    name = getattr(item, "module", None) and item.module.__name__
    if not name:
        node = getattr(item, "nodeid", "")
        return "/test_crew" in node or node.startswith("tests/test_crew")
    return name.rpartition(".")[2].startswith("test_crew")


def leftover_after(before: set[int]) -> list[threading.Thread]:
    """Non-daemon threads this test started that are still alive."""
    out: list[threading.Thread] = []
    for thread in threading.enumerate():
        if not thread.is_alive() or thread.daemon:
            continue
        if id(thread) in before or id(thread) in _BOOT:
            continue
        if thread.name in ALLOW:
            continue
        out.append(thread)
    return out


@pytest.fixture
def no_leftover_threads() -> Any:
    """Use in a test that must not leave a worker behind. Autouse is the plugin hook."""
    before = {id(t) for t in threading.enumerate()}
    yield
    left = leftover_after(before)
    assert left == [], f"left live non-daemon threads: {[t.name for t in left]}"


def pytest_runtest_setup(item: Any) -> None:
    if _crew(item):
        item._crew_threads_before = {id(t) for t in threading.enumerate()}


def pytest_runtest_teardown(item: Any, nextitem: Any) -> None:
    del nextitem
    before = getattr(item, "_crew_threads_before", None)
    if before is None:
        return
    left = leftover_after(before)
    if left:
        pytest.fail(f"left live non-daemon threads: {[t.name for t in left]}")
