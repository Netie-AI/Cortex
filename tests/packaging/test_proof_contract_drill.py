"""Contract 1.13.0: figure_drill and refusal_evidence, omitted when empty."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from cortex_contract.answer import (
    Answer,
    FigureDrill,
    FigureDrillFilter,
    RefusalEvidence,
)
from cortex_contract.version import CONTRACT_VERSION
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]

_BASE = {
    "answer": "a",
    "audit_id": "x",
    "route": "r",
    "provenance": {"layer": "l", "badge": "session"},
}

# Same object as Netie-AI/dms#852 (head 55eebb11) envelope fixtures.
_FILTER = {"column": "n", "op": "eq", "value": 42}
_FIGURE = {
    "figure_ref": "n",
    "token": "dt_fig_n",
    "filter": _FILTER,
    "row_count": 1,
}
_EVIDENCE = {
    "code": "missing_key",
    "label": "2 of 10 rows point at missing locations",
    "numerator": 2,
    "denominator": 10,
    "source_table": "stock",
    "source_column": "location_id",
}


def test_contract_version_is_1_13_0() -> None:
    assert CONTRACT_VERSION == "1.13.0"


def test_empty_figure_drill_and_refusal_evidence_are_omitted() -> None:
    got = Answer.model_validate(_BASE)
    dumped = got.model_dump()
    as_json = json.loads(got.model_dump_json())
    assert "figure_drill" not in dumped
    assert "refusal_evidence" not in dumped
    assert "figure_drill" not in as_json
    assert "refusal_evidence" not in as_json
    prior = json.loads((ROOT / "contract" / "openapi-1.12.0.json").read_text(encoding="utf-8"))
    prior_keys = set(prior["components"]["schemas"]["Answer"]["properties"])
    assert set(dumped) <= prior_keys
    assert "figure_drill" not in prior_keys
    assert "refusal_evidence" not in prior_keys


def test_dms_852_envelope_items_validate() -> None:
    """Byte-level match with the dicts dms#852 passes through the envelope."""
    got = Answer.model_validate(
        {**_BASE, "figure_drill": [_FIGURE], "refusal_evidence": [_EVIDENCE]}
    )
    dumped = json.loads(got.model_dump_json())
    assert dumped["figure_drill"] == [_FIGURE]
    assert dumped["refusal_evidence"] == [_EVIDENCE]


def test_populated_figure_drill_round_trips() -> None:
    got = Answer.model_validate({**_BASE, "figure_drill": [_FIGURE]})
    dumped = got.model_dump()
    assert dumped["figure_drill"] == [_FIGURE]
    again = Answer.model_validate_json(got.model_dump_json())
    assert again.figure_drill[0].figure_ref == "n"
    assert again.figure_drill[0].filter.value == 42
    assert again.figure_drill[0].filter.op == "eq"


def test_populated_refusal_evidence_round_trips() -> None:
    got = Answer.model_validate({**_BASE, "refusal_evidence": [_EVIDENCE]})
    dumped = got.model_dump()
    assert dumped["refusal_evidence"] == [_EVIDENCE]
    again = Answer.model_validate_json(got.model_dump_json())
    assert again.refusal_evidence[0].numerator == 2
    assert again.refusal_evidence[0].denominator == 10


def test_filter_rejects_raw_sql_text() -> None:
    with pytest.raises(ValidationError):
        FigureDrill.model_validate(
            {
                "figure_ref": "n",
                "token": "dt_fig_n",
                "filter": "n = 42",
                "row_count": 1,
            }
        )


def test_filter_rejects_a_list() -> None:
    with pytest.raises(ValidationError):
        FigureDrill.model_validate(
            {
                "figure_ref": "n",
                "token": "dt_fig_n",
                "filter": [_FILTER],
                "row_count": 1,
            }
        )


def test_empty_filter_is_refused() -> None:
    with pytest.raises(ValidationError):
        FigureDrillFilter.model_validate({})


@pytest.mark.parametrize(
    "payload",
    [
        {"column": "sku", "op": "eq"},
        {"column": "sku", "op": "neq", "value": "SKU-ALPHA"},
        {"column": "sku", "op": "gt", "value": 1},
        {"column": "sku", "op": "gte", "value": 1},
        {"column": "sku", "op": "lt", "value": 1},
        {"column": "sku", "op": "lte", "value": 1},
        {"column": "sku", "op": "in", "value": "SKU-ALPHA"},
        {"column": "sku", "op": "not_in", "value": "SKU-ALPHA"},
        {"column": "qty", "op": "between", "value": 1},
        {"column": "loc", "op": "is_null", "value": "x"},
        {"column": "loc", "op": "is_not_null", "value": "x"},
    ],
)
def test_filter_is_eq_with_a_value(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        FigureDrillFilter.model_validate(payload)


def test_fields_are_optional_on_the_answer() -> None:
    schema = Answer.model_json_schema(mode="serialization")
    assert "figure_drill" in schema["properties"]
    assert "refusal_evidence" in schema["properties"]
    required = set(schema.get("required") or [])
    assert "figure_drill" not in required
    assert "refusal_evidence" not in required


def test_published_1_13_spec_declares_the_fields() -> None:
    spec = json.loads((ROOT / "contract" / "openapi-1.13.0.json").read_text(encoding="utf-8"))
    assert spec["info"]["version"] == "1.13.0"
    answer = spec["components"]["schemas"]["Answer"]
    assert "figure_drill" in answer["properties"]
    assert "refusal_evidence" in answer["properties"]
    assert "figure_drill" not in (answer.get("required") or [])
    assert "refusal_evidence" not in (answer.get("required") or [])
    figure = spec["components"]["schemas"]["FigureDrill"]
    assert set(figure["required"]) == {"figure_ref", "token", "filter", "row_count"}
    filt = figure["properties"]["filter"]
    assert filt.get("type") != "array"
    assert filt.get("$ref") == "#/components/schemas/FigureDrillFilter"
    op = spec["components"]["schemas"]["FigureDrillFilter"]["properties"]["op"]
    assert op.get("enum") == ["eq"] or op.get("const") == "eq"
    assert "values" not in spec["components"]["schemas"]["FigureDrillFilter"]["properties"]
    evidence = spec["components"]["schemas"]["RefusalEvidence"]
    assert set(evidence["required"]) == {
        "code",
        "label",
        "numerator",
        "denominator",
        "source_table",
        "source_column",
    }
    prior = json.loads((ROOT / "contract" / "openapi-1.12.0.json").read_text(encoding="utf-8"))
    assert "figure_drill" not in prior["components"]["schemas"]["Answer"]["properties"]
    assert "refusal_evidence" not in prior["components"]["schemas"]["Answer"]["properties"]


def test_new_names_are_on_the_published_surface() -> None:
    import cortex_contract as cc

    assert cc.FigureDrill is FigureDrill
    assert cc.FigureDrillFilter is FigureDrillFilter
    assert cc.RefusalEvidence is RefusalEvidence
    assert "FigureDrill" in cc.__all__
    assert "FigureDrillFilter" in cc.__all__
    assert "RefusalEvidence" in cc.__all__
    assert "FigureDrillClause" not in cc.__all__
