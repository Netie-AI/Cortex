"""PLAN-SQL-CACHE-LAYOUT-NL67: shared catalog prefix for Anthropic prompt cache.

SQL-path prompts send one catalog system block (schema + sampled values) with
``cache_control``, then the stage instruction, then the user turn. The catalog
bytes are identical across plan, first reading, second reading and reconfirm
for one request. First and second reading hashes still differ because the
stage block differs. Sampling SQL is ordered so the same request twice yields
the same catalog.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from cortex_contract.answer import AskPayload

from CortexOS.dms import plan_sql_ask
from CortexOS.plan_sql import payload as plan_payload

CACHE = {"type": "ephemeral"}
QUESTION = "kg of SKU-ZZZZZ"
VALUES = {"transactions": {"sku": ("SKU-00001", "SKU-00002")}}
PAYLOAD: dict[str, Any] = {
    "tables": [
        {
            "name": "transactions",
            "columns": [
                {"name": "txn_type", "type": "VARCHAR", "masked": False},
                {"name": "sku", "type": "VARCHAR", "masked": False},
            ],
        },
        {
            "name": "inventory",
            "columns": [
                {"name": "sku", "type": "VARCHAR", "masked": False},
                {"name": "quantity_kg", "type": "DOUBLE", "masked": False},
            ],
        },
    ],
    "joins": [
        {
            "left_table": "transactions",
            "left_column": "sku",
            "right_table": "inventory",
            "right_column": "sku",
        }
    ],
}


def _request(**extra: Any) -> plan_payload.PlanSqlRequest:
    return plan_payload.PlanSqlRequest(
        QUESTION,
        AskPayload.model_validate(PAYLOAD),
        column_values=VALUES,
        **extra,
    )


def _catalog_text(request: plan_payload.PlanSqlRequest) -> str:
    schema = plan_payload.schema_block(request)
    values = plan_payload.values_block(request)
    return schema if not values else f"{schema}\n\n{values}"


def _builders(request: plan_payload.PlanSqlRequest) -> dict[str, list[dict[str, Any]]]:
    return {
        "plan": plan_payload.plan_messages(request),
        "sql": plan_payload.sql_messages(request, ()),
        "second": plan_payload.second_reading_messages(request),
        "reconfirm": plan_payload.reconfirm_messages(request, ["EMPTY_RESULT"]),
    }


def test_catalog_block_bytes_identical_across_stages() -> None:
    """Plan, first reading, second reading and reconfirm share one catalog prefix."""
    request = _request()
    expected = _catalog_text(request)
    builders = _builders(request)
    catalogs = [msgs[0]["content"] for msgs in builders.values()]
    assert catalogs == [expected] * 4
    assert len(set(catalogs)) == 1


def test_cache_control_on_catalog_not_on_last_block() -> None:
    """Explicit breakpoint on the catalog system message; never on the last block."""
    for name, msgs in _builders(_request()).items():
        assert msgs[0]["role"] == "system", name
        assert msgs[0].get("cache_control") == CACHE, name
        assert msgs[1]["role"] == "system", name
        assert "cache_control" not in msgs[1], name
        assert msgs[-1]["role"] == "user", name
        assert "cache_control" not in msgs[-1], name
        assert "cache_control" not in msgs[-1].get("content", "")


def test_second_reading_does_not_put_question_before_catalog() -> None:
    """QUESTION is in the user turn, after the catalog, never before it."""
    request = _request()
    second = plan_payload.second_reading_messages(request)
    catalog = second[0]["content"]
    user = second[-1]["content"]
    assert catalog.startswith("TABLES (use only these):")
    assert plan_payload.schema_block(request) in catalog
    assert plan_payload.values_block(request) in catalog
    assert "QUESTION:" in user
    assert "QUESTION:" not in catalog
    # Old layout put QUESTION then TABLES in one user string. Catalog is now
    # the first system block, so TABLES must not appear in the user turn.
    assert "TABLES (use only these):" not in user
    assert not user.startswith(plan_payload.schema_block(request))


def test_first_and_second_reading_hashes_differ() -> None:
    """Vote rule: stage instruction differs, so the two readings are two prompts."""
    request = _request()
    first = plan_payload.sql_messages(request, ())
    second = plan_payload.second_reading_messages(request)
    assert first[0]["content"] == second[0]["content"]
    assert first[1]["content"] != second[1]["content"]
    assert plan_payload.prompt_sha256(first) != plan_payload.prompt_sha256(second)
    assert "independently" in second[1]["content"]
    assert "independently" not in first[1]["content"]


def test_volatile_fields_after_catalog_breakpoint() -> None:
    """Question, plan steps and prior failures sit in the user turn, after the mark."""
    request = _request(prior_failures=("GATE: x",))
    plan = ["1. filter sku", "2. sum kg"]
    sql = plan_payload.sql_messages(request, plan, prior_violations=["GATE: y"])
    catalog = sql[0]["content"]
    user = sql[-1]["content"]
    assert "QUESTION:" in user
    assert "PLAN:" in user
    assert "1. filter sku" in user
    assert "PREVIOUS VALIDATION ERRORS (fix these):\n- GATE: y" in user
    assert QUESTION in user
    assert "QUESTION:" not in catalog
    assert "PLAN:" not in catalog
    assert "GATE: y" not in catalog
    planned = plan_payload.plan_messages(request)
    assert "PREVIOUS FAILURES (avoid these):\n- GATE: x" in planned[-1]["content"]
    assert "GATE: x" not in planned[0]["content"]


def test_same_request_twice_identical_catalog_block() -> None:
    first = _request()
    second = _request()
    builders_a = _builders(first)
    builders_b = _builders(second)
    for name in builders_a:
        assert builders_a[name][0]["content"] == builders_b[name][0]["content"], name
    assert plan_payload.schema_block(first) == plan_payload.schema_block(second)
    assert plan_payload.values_block(first) == plan_payload.values_block(second)


def test_schema_block_sorts_tables_by_name_and_keeps_column_ordinal() -> None:
    """Table order is by name, not payload list order. Columns stay in listed order."""
    payload = AskPayload.model_validate(PAYLOAD)
    assert [t.name for t in payload.tables] == ["transactions", "inventory"]
    request = plan_payload.PlanSqlRequest("q", payload)
    lines = plan_payload.schema_block(request).splitlines()
    table_lines = [line for line in lines if line.startswith("- ") and "(" in line]
    assert table_lines[0].startswith("- inventory(")
    assert table_lines[1].startswith("- transactions(")
    assert "sku VARCHAR, quantity_kg DOUBLE" in table_lines[0]
    assert "txn_type VARCHAR, sku VARCHAR" in table_lines[1]


def test_sampling_sql_contains_order_by(monkeypatch: pytest.MonkeyPatch) -> None:
    """``SELECT DISTINCT ... ORDER BY 1 LIMIT n`` so sampled values are stable."""
    probed: list[str] = []

    def run(verified, sql, **kwargs):  # noqa: ANN001
        probed.append(sql)
        return ([{"v": "SKU-00001"}, {"v": "SKU-00002"}], 0.0, 0.0)

    from CortexOS.execution import submit

    monkeypatch.setenv(plan_sql_ask.CATALOG_ENV, "1")
    monkeypatch.setattr(submit, "execute_sql", run)
    payload = AskPayload.model_validate(
        {
            "tables": [
                {
                    "name": "transactions",
                    "columns": [{"name": "sku", "type": "VARCHAR", "masked": False}],
                }
            ]
        }
    )
    grant = SimpleNamespace(row_predicates={"transactions": "TRUE"})
    sampled, _reason = plan_sql_ask._sample_values(
        grant, plan_payload.PlanSqlRequest("q", payload)
    )
    assert len(probed) == 1
    sql = probed[0]
    assert "SELECT DISTINCT" in sql
    assert "ORDER BY 1" in sql
    assert sql.index("ORDER BY 1") < sql.index("LIMIT ")
    assert sampled == {"transactions": {"sku": ("SKU-00001", "SKU-00002")}}
