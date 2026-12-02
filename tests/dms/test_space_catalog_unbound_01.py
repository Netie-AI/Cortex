"""SPACE-CATALOG-UNBOUND-01: a Space catalog that does not bind names why.

A2's FDE arm (c) on cortexgrade (CORTEX_SPACE_CATALOG=1): hr09 got the demo
metric ``expired_last_month`` from the keyword planner, which runs only when
``current_space_catalog()`` is None. DMS stamps a signed catalog at bind, and
the journal held no signature refusal. Three of the four ways the catalog
fails to bind were silent, so the cause could not be named. Each cause now
comes back from ``unbound_reason`` and is logged once per Space by
``open_space_catalog``.
"""

from __future__ import annotations

import dataclasses
import logging

import pytest

from CortexOS.dms import space_catalog as sc
from CortexOS.execution.manifest import CATALOG_SIG_INVALID, CATALOG_SIG_MISSING
from tests.dms.test_space_catalog_01 import _catalog_b, _flag, _verified

SPACE = "space-hr"
GRANT = {"clinic_visit": "TRUE", "clinic_room": "TRUE"}


@pytest.fixture(autouse=True)
def _fresh_log_memory() -> None:
    sc._LOGGED.clear()


def _bind_and_log(verified: object, caplog: pytest.LogCaptureFixture) -> list[str]:
    """Enter the ask's binding; what bound, and the unbound lines logged."""
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=sc.__name__):
        with sc.open_space_catalog(verified):
            bound = sc.current_space_catalog()
    lines = [r.getMessage() for r in caplog.records if r.name == sc.__name__]
    return ([] if bound is None else ["BOUND"]) + lines


def _tampered(verified: object) -> object:
    manifest = verified.manifest  # type: ignore[attr-defined]
    manifest.space_catalog_sig = manifest.space_catalog_sig[:-4] + "AAAA"
    return verified


CASES = {
    "flag_off": (
        False,
        lambda: _verified(GRANT, space_id=SPACE, catalog=_catalog_b()),
        sc.UNBOUND_FLAG_OFF,
    ),
    "no_catalog": (
        True,
        lambda: _verified(GRANT, space_id=SPACE, catalog=None),
        sc.UNBOUND_NO_CATALOG,
    ),
    "no_issuer_key": (
        True,
        lambda: dataclasses.replace(
            _verified(GRANT, space_id=SPACE, catalog=_catalog_b()), issuer_public_key=None
        ),
        sc.UNBOUND_NO_ISSUER_KEY,
    ),
    "signature_missing": (
        True,
        lambda: _verified(GRANT, space_id=SPACE, catalog=_catalog_b(), sign_catalog=False),
        f"{sc.UNBOUND}:{CATALOG_SIG_MISSING}",
    ),
    "signature_invalid": (
        True,
        lambda: _tampered(_verified(GRANT, space_id=SPACE, catalog=_catalog_b())),
        f"{sc.UNBOUND}:{CATALOG_SIG_INVALID}",
    ),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_each_unbound_cause_is_named_and_logged(
    case: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    flag, make, reason = CASES[case]
    _flag(monkeypatch, flag)
    verified = make()
    assert sc.unbound_reason(verified) == reason
    seen = _bind_and_log(verified, caplog)
    assert "BOUND" not in seen, "an unbound cause still bound a catalog"
    assert any(line.startswith(reason) and f"space_id={SPACE}" in line for line in seen), seen


def test_a_verified_catalog_binds_and_logs_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _flag(monkeypatch, True)
    verified = _verified(GRANT, space_id=SPACE, catalog=_catalog_b())
    assert sc.unbound_reason(verified) == ""
    assert _bind_and_log(verified, caplog) == ["BOUND"]


def test_nothing_sent_with_the_flag_off_is_not_a_cause(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The flag-off demo path: no catalog sent, nothing to name, nothing logged."""
    _flag(monkeypatch, False)
    verified = _verified({"inventory": "TRUE"}, space_id="demo", catalog=None)
    assert sc.unbound_reason(verified) == ""
    assert sc.unbound_reason(None) == ""
    assert _bind_and_log(verified, caplog) == []


def test_a_cause_is_logged_once_per_space(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _flag(monkeypatch, True)
    first = _bind_and_log(_verified(GRANT, space_id=SPACE, catalog=None), caplog)
    again = _bind_and_log(_verified(GRANT, space_id=SPACE, catalog=None), caplog)
    other = _bind_and_log(_verified(GRANT, space_id="space-retail", catalog=None), caplog)
    assert len(first) == 1 and first[0].startswith(sc.UNBOUND_NO_CATALOG)
    assert again == []
    assert len(other) == 1 and "space_id=space-retail" in other[0]
