"""A Space schema must reach generation. The demo pack must not swallow it."""

from __future__ import annotations

import pytest

from CortexOS.crew import insights
from CortexOS.insights.routes import InsightsAskIn


class _Bridge:
    async def ask(self, question: str) -> dict:
        return {"ok": False, "badge": "abstain", "answer": "", "values": []}


def test_insights_body_keeps_ontology() -> None:
    body = InsightsAskIn(
        intent="how many schools",
        mode="ontology_plan",
        ontology={"schema": [{"table": "bronze.schools", "columns": ["cdscode"]}]},
        model_preference="local_qwen",
        intent_slots={"measure": "count"},
    )
    assert body.ontology is not None
    assert body.ontology["schema"][0]["table"] == "bronze.schools"
    assert body.mode == "ontology_plan"
    assert body.model_preference == "local_qwen"


@pytest.mark.asyncio
async def test_foreign_schema_reaches_generate(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, list[str]] = {}

    async def fake(intent: str, ranking: dict, **kwargs: object) -> dict:
        seen["tables"] = [
            str((row.get("where") or {}).get("table") or "")
            for row in ranking.get("locations") or []
        ]
        return {
            "ok": True,
            "sql": "SELECT COUNT(*) FROM bronze.schools",
            "valid": True,
            "check": "stub",
        }

    monkeypatch.setattr(insights, "generative_ask", fake)
    env = await insights.run_insights(
        "how many schools are in alameda county",
        bridge=_Bridge(),
        ask=False,
        generate=True,
        consumer_ontology={
            "schema": [
                {"table": "bronze.schools", "columns": ["cdscode", "statustype"], "score": 2}
            ]
        },
    )
    assert seen["tables"] == ["bronze.schools"]
    assert "no ontology path" not in str(env.get("answer") or "").lower()
    assert env.get("sql_used") == "SELECT COUNT(*) FROM bronze.schools"
