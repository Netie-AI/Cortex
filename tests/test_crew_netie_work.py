"""Day rules for a workflow changed in words. 'Every day except Sunday' must leave Sunday out."""

from __future__ import annotations

from typing import Any

import pytest

from CortexOS.crew import netie_work
from CortexOS.crew.netie_brain import BrainError

WEEKDAYS = list(netie_work.DAYS[:5])
MON_SAT = list(netie_work.DAYS[:6])


def _flow(days: list[str] | None = None) -> dict[str, Any]:
    return netie_work.check_workflow(
        {
            "name": "Morning stock",
            "at": "08:15",
            "days": WEEKDAYS if days is None else days,
            "steps": [
                {"id": "a", "does": "read_figures", "with": {}},
                {"id": "b", "does": "make_slides", "with": {"figures": {"from": "a"}}},
            ],
        }
    )


def test_every_day_except_sunday_leaves_sunday_out() -> None:
    got = netie_work.edit_in_words(_flow(), "Every day except Sunday", None)
    assert got["days"] == MON_SAT
    assert "sun" not in got["days"]
    said = netie_work.when_words(got)
    assert "Sunday" not in said and not said.startswith("Every day ")


@pytest.mark.parametrize(
    ("words", "days"),
    [
        ("every day except Sundays", MON_SAT),
        ("daily except Sunday", MON_SAT),
        ("Every day except Saturday and Sunday", WEEKDAYS),
        ("every day except Sunday and Monday", list(netie_work.DAYS[1:6])),
        ("skip Sunday every day", MON_SAT),
        ("without Sunday, every day", MON_SAT),
        ("not on Sunday every day", MON_SAT),
        ("Every day except Friday, Saturday and Sunday", list(netie_work.DAYS[:4])),
    ],
)
def test_every_day_except_named_days(words: str, days: list[str]) -> None:
    # Start from all seven so an except that lands on weekdays is still a change.
    assert netie_work.edit_in_words(_flow([]), words, None)["days"] == days


def test_every_day_without_except_still_means_all_seven() -> None:
    got = netie_work.edit_in_words(_flow(), "every day", None)
    assert got["days"] == []
    assert netie_work.when_words(got) == "Every day at 08:15"


@pytest.mark.parametrize("start", [WEEKDAYS, [], ["sun"], ["mon"]])
def test_every_day_except_sunday_starts_from_all_seven(start: list[str]) -> None:
    """A weekday (or any) routine becomes Mon-Sat, not the current days minus Sunday."""
    got = netie_work.edit_in_words(_flow(start), "Every day except Sunday", None)
    assert got["days"] == MON_SAT


def test_except_sunday_without_every_day_drops_from_current_days() -> None:
    assert netie_work.edit_in_words(_flow([]), "except Sunday", None)["days"] == MON_SAT
    with pytest.raises(BrainError, match="did not understand"):
        netie_work.edit_in_words(_flow(WEEKDAYS), "except Sunday", None)


def test_every_day_except_every_named_day_is_not_silently_every_day() -> None:
    with pytest.raises(BrainError):
        netie_work.edit_in_words(
            _flow(),
            "every day except Monday Tuesday Wednesday Thursday Friday Saturday Sunday",
            None,
        )
