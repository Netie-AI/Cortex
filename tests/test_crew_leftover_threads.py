"""The leftover-thread fixture fails on the old behaviour: a live non-daemon thread."""

from __future__ import annotations

import threading
import time

from tests.crew_leftover_threads import ALLOW, leftover_after


def test_crew_mail_allowlist_may_only_shrink() -> None:
    assert ALLOW == frozenset({"crew-mail"})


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
