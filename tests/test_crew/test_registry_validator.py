"""One failing case per validator rule."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew.registry.errors import RegistryValidationError
from CortexOS.crew.registry.loader import parse_record, validate_record


def _prompt(tmp_path: Path) -> str:
    path = tmp_path / "sample.v1.md"
    path.write_text("You are a test agent.\n", encoding="utf-8")
    return "prompts/sample.v1.md"


def _valid(tmp_path: Path, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": "sample",
        "name": "Sample",
        "role": "One sentence role.",
        "description": "A test record.",
        "system_prompt": _prompt(tmp_path),
        "openvault_role": "reason",
        "tools": {"http": [{"method": "GET", "path": "/crew/health"}], "mcp": []},
        "skills": ["build"],
        "workflow": [
            {
                "id": "produce",
                "inputs": ["brief"],
                "outputs": ["artifact"],
                "end": {"kind": "output_set", "field": "artifact"},
            }
        ],
        "triggers": [{"kind": "manual"}],
        "spawn": {
            "when": "on_spawn",
            "by": ["operator"],
            "max_concurrent": 1,
            "lifetime": "one-shot",
        },
        "approvals": [],
        "owner": "crew",
    }
    body.update(overrides)
    return body


def _issues(tmp_path: Path, **overrides: Any) -> list[str]:
    data = _valid(tmp_path, **overrides)
    try:
        record = parse_record(data, source="test")
    except RegistryValidationError as exc:
        return [item.code for item in exc.issues]
    found = validate_record(record, prompts_dir=tmp_path)
    return [item.code for item in found]


def test_unknown_skill(tmp_path: Path) -> None:
    codes = _issues(tmp_path, skills=["not-a-skill"])
    assert "unknown_skill" in codes


def test_unknown_tool(tmp_path: Path) -> None:
    codes = _issues(
        tmp_path,
        tools={"http": [{"method": "GET", "path": "/not-a-real-path"}], "mcp": []},
    )
    assert "unknown_tool" in codes


def test_unknown_mcp_tool(tmp_path: Path) -> None:
    codes = _issues(
        tmp_path,
        tools={
            "http": [],
            "mcp": [{"server": "windows-mcp", "tools": ["NotARealTool"]}],
        },
    )
    assert "unknown_tool" in codes


def test_undeclared_predicate_field(tmp_path: Path) -> None:
    codes = _issues(
        tmp_path,
        triggers=[
            {
                "kind": "condition",
                "declared_fields": ["row_count"],
                "predicate": {"field": "department", "op": "exists"},
            }
        ],
    )
    assert "undeclared_predicate_field" in codes


def test_workflow_step_missing_end(tmp_path: Path) -> None:
    codes = _issues(
        tmp_path,
        workflow=[{"id": "produce", "inputs": ["brief"], "outputs": ["artifact"]}],
    )
    assert "missing_end" in codes


def test_model_name_where_role_required(tmp_path: Path) -> None:
    codes = _issues(tmp_path, openvault_role="gpt-4o")
    assert "model_not_role" in codes


def test_provider_pin_where_role_required(tmp_path: Path) -> None:
    codes = _issues(tmp_path, openvault_role="anthropic/claude-sonnet-5")
    assert "model_not_role" in codes


def test_valid_sample_has_no_issues(tmp_path: Path) -> None:
    data = _valid(tmp_path)
    record = parse_record(data)
    assert validate_record(record, prompts_dir=tmp_path) == []


def test_error_payload_has_no_traceback() -> None:
    with pytest.raises(RegistryValidationError) as caught:
        parse_record({"id": "bad"}, source="test")
    body = caught.value.public()
    assert body["ok"] is False
    assert body["error"] == "invalid_registry"
    blob = str(body)
    assert "Traceback" not in blob
    assert "pydantic" not in blob.lower()
