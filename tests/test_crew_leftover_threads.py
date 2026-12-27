"""The leftover-thread fixture fails on the old behaviour: a live leftover thread."""

from __future__ import annotations

import threading
import time
import types

from tests.crew_leftover_threads import (
    ALLOW,
    _allowlisted,
    _crew,
    leftover_after,
    leftover_after_settled,
    leftover_candidates,
)


def test_crew_mail_allowlist_may_only_shrink() -> None:
    assert "crew-mail" in ALLOW


def test_named_leaks_already_on_main_are_allowlisted() -> None:
    """Coverage of tests/test_crew/ found these leftovers on current main."""
    assert _allowlisted("asyncio_0")
    assert _allowlisted("asyncio_1")
    assert _allowlisted("crew-freeroute_0")
    assert _allowlisted("crew-freeroute_1")
    assert not _allowlisted("Thread-1")


def test_asyncio_1_is_allowlisted_and_a_new_non_daemon_name_still_fails() -> None:
    """Worker index is not stable; a new name is still a leak."""
    stop = threading.Event()

    def hang() -> None:
        while not stop.is_set():
            time.sleep(0.05)

    before = {id(t) for t in threading.enumerate()}
    allowed = threading.Thread(target=hang, name="asyncio_1", daemon=False)
    leftover = threading.Thread(target=hang, name="left-behind", daemon=False)
    allowed.start()
    leftover.start()
    try:
        names = [t.name for t in leftover_after(before)]
        assert "asyncio_1" not in names
        assert "left-behind" in names
    finally:
        stop.set()
        allowed.join(2)
        leftover.join(2)


def test_nodeid_covers_both_crew_layouts() -> None:
    nested = types.SimpleNamespace(
        nodeid="tests/test_crew/test_store.py::test_x",
        module=types.SimpleNamespace(__name__="tests.test_crew.test_store"),
    )
    top = types.SimpleNamespace(
        nodeid="tests/test_crew_mail.py::test_x",
        module=types.SimpleNamespace(__name__="tests.test_crew_mail"),
    )
    other = types.SimpleNamespace(
        nodeid="tests/packaging/test_check_bugs.py::test_x",
        module=types.SimpleNamespace(__name__="tests.packaging.test_check_bugs"),
    )
    assert _crew(nested) and _crew(top) and not _crew(other)


def test_leftover_after_reports_a_live_non_daemon_thread() -> None:
    stop = threading.Event()

    def hang() -> None:
        while not stop.is_set():
            time.sleep(0.05)

    before = {id(t) for t in threading.enumerate()}
    thread = threading.Thread(target=hang, name="left-behind", daemon=False)
    thread.start()
    try:
        names = [t.name for t in leftover_after(before)]
        assert "left-behind" in names
    finally:
        stop.set()
        thread.join(2)


def test_daemon_crew_mail_is_counted_then_allowlisted() -> None:
    stop = threading.Event()

    def hang() -> None:
        while not stop.is_set():
            time.sleep(0.05)

    before = {id(t) for t in threading.enumerate()}
    thread = threading.Thread(target=hang, name="crew-mail", daemon=True)
    thread.start()
    try:
        assert any(t.name == "crew-mail" for t in leftover_candidates(before))
        assert leftover_after(before) == []
    finally:
        stop.set()
        thread.join(2)


def test_other_daemon_threads_are_out_of_scope() -> None:
    stop = threading.Event()

    def hang() -> None:
        while not stop.is_set():
            time.sleep(0.05)

    before = {id(t) for t in threading.enumerate()}
    thread = threading.Thread(target=hang, name="other-daemon", daemon=True)
    thread.start()
    try:
        assert leftover_candidates(before) == []
        assert leftover_after(before) == []
    finally:
        stop.set()
        thread.join(2)


def test_settled_ignores_a_thread_that_ends() -> None:
    before = {id(t) for t in threading.enumerate()}
    thread = threading.Thread(target=lambda: None, name="dies-soon", daemon=False)
    thread.start()
    left = leftover_after_settled(before, wait=0.5)
    assert left == []
    thread.join(2)


def test_settled_still_reports_a_thread_that_stays() -> None:
    stop = threading.Event()

    def hang() -> None:
        while not stop.is_set():
            time.sleep(0.05)

    before = {id(t) for t in threading.enumerate()}
    thread = threading.Thread(target=hang, name="left-behind", daemon=False)
    thread.start()
    try:
        names = [t.name for t in leftover_after_settled(before, wait=0.15)]
        assert "left-behind" in names
    finally:
        stop.set()
        thread.join(2)
