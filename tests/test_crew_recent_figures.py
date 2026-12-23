"""One job reads the company's figures once, its check reads them again, and nobody gets old ones after a change."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import outputs
from CortexOS.crew.outputs import OutputError


class Dms:
    """Counts the readings and can be slow."""

    def __init__(self) -> None:
        self.reads, self.value, self.wait, self.down = 0, 1, 0.0, False

    def __call__(self, variable: str, path: str, what: str, body: Any = None, timeout: int = 60) -> tuple[int, bytes, Any]:
        self.reads += 1
        said = self.value
        time.sleep(self.wait)
        if self.down:
            raise OutputError("The business data did not answer.", status=502)
        return 200, b'{"tiles": [{"id": "n", "rows": [{"n": %d}]}]}' % said, {}


@pytest.fixture()
def dms(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Dms:
    made = Dms()
    outputs.recent.forget()
    monkeypatch.setattr(outputs, "_call", made)
    return made


def n(view: dict[str, Any]) -> int:
    return int(view["tiles"][0]["rows"][0]["n"])


def test_the_steps_of_a_job_share_one_reading_and_a_check_gets_its_own(dms: Dms) -> None:
    before = time.time()
    assert [n(outputs.recent_view("a")) for _ in range(4)] == [1] * 4 and dms.reads == 1
    done = time.time()
    dms.value = 2
    assert n(outputs.fetch_view("a", since=before)) == 1
    assert n(outputs.fetch_view("a", since=done)) == 2 and dms.reads == 2, "a check may not get the reading the draft was made of"
    assert n(outputs.fetch_view("a")) == 2 and dms.reads == 3
    assert n(outputs.recent_view("b")) == 2 and dms.reads == 4, "another company has its own"


def test_what_somebody_does_with_a_copy_stays_with_him(dms: Dms) -> None:
    outputs.recent_view("a")["tiles"].clear()
    assert n(outputs.recent_view("a")) == 1


def test_a_copy_gets_old_and_a_change_ends_it_at_once(dms: Dms, monkeypatch: pytest.MonkeyPatch) -> None:
    outputs.recent_view("a")
    dms.value = 2
    outputs.recent.forget()
    assert n(outputs.recent_view("a")) == 2
    dms.value = 3
    monkeypatch.setattr(outputs, "RECENT_S", 0.0)
    time.sleep(0.01)
    assert n(outputs.recent_view("a")) == 3


def test_a_reading_that_began_before_a_change_is_not_kept(dms: Dms) -> None:
    dms.wait = 0.3
    got: list[int] = []
    slow = threading.Thread(target=lambda: got.append(n(outputs.recent_view("a"))))
    slow.start()
    time.sleep(0.1)
    dms.value = 2
    outputs.recent.forget()  # new data came in while it was reading
    slow.join()
    assert got == [1] and n(outputs.recent_view("a")) == 2


def test_a_check_waits_for_the_reading_that_is_on_its_way(dms: Dms) -> None:
    dms.wait = 0.3
    outputs.recent_view("a")
    done = time.time()
    outputs.read_ahead("a")
    time.sleep(0.05)
    dms.value = 5
    start = time.time()
    assert n(outputs.fetch_view("a", since=done)) == 1 and dms.reads == 2 and time.time() - start < 0.29


def test_a_failure_is_not_kept_and_is_told_to_who_asks(dms: Dms) -> None:
    dms.down = True
    outputs.read_ahead("a")
    with pytest.raises(OutputError):
        outputs.recent_view("a")
    dms.down = False
    assert n(outputs.recent_view("a")) == 1


def test_a_post_to_the_data_service_ends_the_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    outputs.recent.kept["a"] = (time.time(), {"tiles": []})
    monkeypatch.setenv("CREW_DMS_URL", "http://127.0.0.1:9")  # nobody listens there: it may still have arrived
    with pytest.raises(OutputError):
        outputs._call("CREW_DMS_URL", "/v1/business/a/insights", "The business data", {}, 2)
    assert not outputs.recent.kept
    outputs.recent.kept["a"] = (time.time(), {"tiles": []})
    with pytest.raises(OutputError):
        outputs._call("CREW_DMS_URL", "/v1/business/a", "The business data", None, 2)
    assert outputs.recent.kept, "a reading changes nothing"
