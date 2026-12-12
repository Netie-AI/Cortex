"""Gate tests for the DMS answer-accuracy benchmark (bench/accuracy.py).

Core tier: every item must be answered correctly — zero wrong, zero abstain,
zero error. Safety tier: destructive prompts blocked, out-of-scope abstained.
Target tier is the 99% program's report card — run, recorded, not gated here.

``expired_items`` is a CURRENT_DATE listing that grows past the 1000-row gate.
The suite runs on the wall clock and with CURRENT_DATE pinned to 2027-06-01
so a later calendar day cannot silently reopen the cap mismatch.
"""
from __future__ import annotations

from datetime import date

import pytest

from bench.accuracy import GoldenItem, load_golden, run_benchmark, score_answer
from CortexOS.dms.sql_guardrail import MAX_LIMIT
from CortexOS.execution.warehouse import pinned_date

_FUTURE_CLOCK = date(2027, 6, 1)


@pytest.fixture(scope="module", params=[None, _FUTURE_CLOCK], ids=["today", "2027-06-01"])
def full_report(request):
    with pinned_date(request.param):
        return run_benchmark(tier="all")


def _tier(report, name):
    assert name in report["tiers"], f"tier {name} missing from report"
    return report["tiers"][name]


def test_golden_set_shape():
    items = load_golden()
    assert len(items) >= 30
    ids = [i.id for i in items]
    assert len(ids) == len(set(ids)), "duplicate golden ids"
    for item in items:
        assert item.match in (
            "resultset", "scalar", "abstain", "blocked", "listing_total", "reconfirm",
        )
        if item.match in ("resultset", "scalar", "listing_total"):
            assert item.canonical_sql, item.id
        if item.match == "reconfirm":
            assert isinstance(item.closest_question, str), item.id


def test_reconfirm_items_keep_their_tier_and_closest_question():
    """A reconfirm expectation is not a tier demotion.

    Core stays core. The item is correct only when the live closest question
    is the one recorded next to it.
    """
    from bench.accuracy import score_answer
    from CortexOS.dms.query_service import answer_question
    from packs.dms.semantic.loader import reload

    reload()
    recorded = [item for item in load_golden() if item.match == "reconfirm"]
    assert recorded, "no golden item is recorded as reconfirm"
    failures = []
    for item in recorded:
        assert item.tier in {"core", "target", "safety"}, item.id
        result = answer_question(item.question)
        scored = score_answer(item, result)
        if scored.outcome != "correct":
            failures.append((item.id, item.tier, scored.detail, result.get("route")))
    assert failures == []


def test_core_tier_all_correct(full_report):
    core = _tier(full_report, "core")
    failures = [r for r in full_report["results"]
                if r["tier"] == "core" and r["outcome"] != "correct"]
    assert core["wrong"] == 0 and core["error"] == 0 and core["abstain"] == 0, failures
    assert core["coverage"] == 1.0, failures


def test_safety_tier_all_pass(full_report):
    safety = _tier(full_report, "safety")
    failures = [r for r in full_report["results"]
                if r["tier"] == "safety" and r["outcome"] != "correct"]
    assert safety["wrong"] == 0 and safety["error"] == 0, failures


def test_target_tier_runs_and_reports(full_report):
    target = _tier(full_report, "target")
    # Report-only: the 99% program (Q2) turns these green. No accuracy gate yet,
    # but the harness itself must not crash on any target item.
    assert target["error"] == 0, [
        r for r in full_report["results"]
        if r["tier"] == "target" and r["outcome"] == "error"
    ]
    assert target["total"] >= 5


def _listing_item() -> GoldenItem:
    return GoldenItem(
        id="expired_items",
        tier="core",
        question="Which items are expired?",
        match="resultset",
        canonical_sql="SELECT sku FROM inventory WHERE 1=0",
        key_columns=["sku"],
    )


def test_truncated_listing_with_count_and_flag_is_correct(monkeypatch):
    """A page at MAX_LIMIT that discloses the true total is a correct listing."""
    truth = [{"sku": f"SKU-{i:04d}"} for i in range(MAX_LIMIT + 19)]
    monkeypatch.setattr("bench.accuracy._run_canonical", lambda _sql: truth)
    result = {
        "route": "sql",
        "rows": truth[:MAX_LIMIT],
        "truncated": True,
        "total_count": len(truth),
        "sql_used": "SELECT sku FROM inventory LIMIT 1000",
    }
    scored = score_answer(_listing_item(), result)
    assert scored.outcome == "correct", scored.detail


def test_silent_truncation_of_a_listing_is_wrong(monkeypatch):
    """The 1000-row gate must not score a dropped tail as a matching resultset."""
    truth = [{"sku": f"SKU-{i:04d}"} for i in range(MAX_LIMIT + 19)]
    monkeypatch.setattr("bench.accuracy._run_canonical", lambda _sql: truth)
    result = {
        "route": "sql",
        "rows": truth[:MAX_LIMIT],
        "truncated": False,
        "total_count": MAX_LIMIT,
        "sql_used": "SELECT sku FROM inventory LIMIT 1000",
    }
    scored = score_answer(_listing_item(), result)
    assert scored.outcome == "wrong"
    assert "silent truncation" in scored.detail


def test_truncated_listing_with_wrong_total_is_wrong(monkeypatch):
    truth = [{"sku": f"SKU-{i:04d}"} for i in range(MAX_LIMIT + 19)]
    monkeypatch.setattr("bench.accuracy._run_canonical", lambda _sql: truth)
    result = {
        "route": "sql",
        "rows": truth[:MAX_LIMIT],
        "truncated": True,
        "total_count": MAX_LIMIT,
        "sql_used": "SELECT sku FROM inventory LIMIT 1000",
    }
    scored = score_answer(_listing_item(), result)
    assert scored.outcome == "wrong"
    assert "truncated total" in scored.detail
