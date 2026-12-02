"""L1/L2: categoty synonym + spend must not compile outbound revenue.

No DuckDB: match_certified reads YAML; skill find uses a tmp sqlite.
Live ranks stay on POST /v1/chat/ask (verify_l2_vs_l1).
"""

from __future__ import annotations

import pytest

from CortexOS.dms.answer_engine import match_certified
from packs.dms.semantic import query_skills
from packs.dms.semantic.loader import reload

TOP3_CATEGORY_SALES_PHRASES = (
    "show top 3 category sales",
    "show top 3 categoty sales",
    "top 3 categoty sales",
    "top 3 category sales",
    "top 3 categories by sales value",
)


@pytest.fixture(autouse=True)
def _reload_pack():
    reload()
    yield


@pytest.mark.parametrize("phrase", TOP3_CATEGORY_SALES_PHRASES)
def test_match_certified_hits_top3_category_sales(phrase: str):
    cq = match_certified(phrase)
    assert cq is not None, phrase
    assert cq.id == "cq_top3_category_sales"
    compact = " ".join(cq.sql.split()).lower()
    assert "select distinct sku, category from inventory" in compact
    assert "join inventory i on t.sku = i.sku" not in compact


def test_total_spend_is_certified_inventory_join_not_revenue():
    cq = match_certified("What is our total spend?")
    assert cq is not None
    assert cq.id == "cq_spend_total"
    compact = " ".join(cq.sql.split()).lower()
    assert "inventory" in compact
    assert "suppliers" in compact
    assert "revenue_myr" not in compact
    assert "txn_type" not in compact


def test_spend_skill_does_not_bind_revenue_total(tmp_path, monkeypatch):
    db = tmp_path / "ops_spend.db"
    monkeypatch.setenv("DMS_OPS_DB", str(db))
    query_skills.reset_schema_cache()
    query_skills.clear_all()
    captured = query_skills.capture(
        "What is our total spend?",
        metric_id="revenue_total",
        params={},
        sql="SELECT 1 AS revenue_myr FROM transactions WHERE txn_type = 'OUT'",
        layer="query_skill",
    )
    assert captured is None
    query_skills.capture(
        "What was total revenue?",
        metric_id="revenue_total",
        params={},
        sql="SELECT 1 AS revenue_myr FROM transactions WHERE txn_type = 'OUT'",
        layer="query_skill",
    )
    con = query_skills._connect()
    try:
        query_skills.ensure_schema(con)
        con.execute(
            "INSERT INTO dms_query_skills "
            "(id, trigger_text, embedding, metric_id, params_json, sql_template, "
            "layer, support_count, active, last_used_at, created_at) "
            "VALUES ('plant-spend', 'what is our total spend', '[]', "
            "'revenue_total', '{}', 'SELECT 1 AS revenue_myr', 'query_skill', "
            "1, 1, 't', 't')"
        )
        con.commit()
    finally:
        con.close()
    assert query_skills.find("What is our total spend?") is None
    hit = query_skills.find("What was total revenue?")
    assert hit is not None
    assert hit["metric_id"] == "revenue_total"


def test_match_certified_storage_and_delayed():
    cold = match_certified("Which locations are cold storage?")
    assert cold is not None
    assert cold.id == "cq_cold_storage"
    delayed = match_certified("How many delayed shipments are there?")
    assert delayed is not None
    assert delayed.id == "cq_delayed_count"
    assert "DELAYED" in delayed.sql
    bins = match_certified("What is total stock value by storage bin?")
    assert bins is not None
    assert bins.id == "cq_stock_by_bin"
    assert "storage_bin" in bins.sql
    how_full = match_certified("how full are the warehouses")
    assert how_full is not None
    assert how_full.id == "cq_capacity_utilisation"
