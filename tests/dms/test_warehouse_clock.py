"""Warehouse CURRENT_DATE pin: tests freeze the clock, sql_used does not."""

from __future__ import annotations

from datetime import date

from CortexOS.execution.warehouse import as_of_date, bind_clock, pinned_date

_PINNED = date(2026, 12, 1)
_EXPIRED = (
    "SELECT sku FROM inventory WHERE expiry_date IS NOT NULL "
    "AND CAST(expiry_date AS DATE) < CURRENT_DATE"
)


def test_bind_clock_is_identity_on_the_wall_clock() -> None:
    assert as_of_date() is None
    assert bind_clock(_EXPIRED) == _EXPIRED
    assert bind_clock("SELECT sku FROM inventory") == "SELECT sku FROM inventory"


def test_bind_clock_rewrites_current_date_when_pinned() -> None:
    with pinned_date(_PINNED):
        assert as_of_date() == _PINNED
        rewritten = bind_clock(_EXPIRED)
        assert "CURRENT_DATE" not in rewritten.upper()
        assert "DATE '2026-12-01'" in rewritten
        assert bind_clock("SELECT now()") == "SELECT TIMESTAMP '2026-12-01 12:00:00'"
    assert as_of_date() is None
    assert bind_clock(_EXPIRED) == _EXPIRED


def test_pinned_date_none_is_the_wall_clock() -> None:
    with pinned_date(None):
        assert as_of_date() is None
        assert bind_clock(_EXPIRED) == _EXPIRED
