"""Shipped records never name a model or a provider."""

from __future__ import annotations

from pathlib import Path

import yaml

from CortexOS.crew.registry.catalog import (
    FORBIDDEN_RECORD_KEYS,
    MODEL_OR_PROVIDER_MARKERS,
    OPENVAULT_ROLE_NAMES,
    RECORDS_DIR,
    looks_like_model_or_provider,
)
from CortexOS.crew.registry.loader import load_registry


def test_no_record_names_a_model_or_provider() -> None:
    records = load_registry()
    assert records
    for record in records:
        assert record.openvault_role in OPENVAULT_ROLE_NAMES
        assert not looks_like_model_or_provider(record.openvault_role)
        dumped = record.model_dump()
        assert FORBIDDEN_RECORD_KEYS.isdisjoint(dumped)

    for path in sorted(RECORDS_DIR.glob("*.yaml")):
        text = path.read_text(encoding="utf-8")
        lowered = text.lower()
        for marker in MODEL_OR_PROVIDER_MARKERS:
            assert marker not in lowered, f"{path.name} names {marker!r}"
        raw = yaml.safe_load(text)
        assert isinstance(raw, dict)
        assert FORBIDDEN_RECORD_KEYS.isdisjoint(raw)
        assert raw["openvault_role"] in OPENVAULT_ROLE_NAMES


def test_prompt_files_do_not_pin_a_model() -> None:
    folder = Path(__file__).resolve().parents[2] / "CortexOS" / "crew" / "registry" / "prompts"
    for path in sorted(folder.glob("*.md")):
        lowered = path.read_text(encoding="utf-8").lower()
        for marker in MODEL_OR_PROVIDER_MARKERS:
            assert marker not in lowered, f"{path.name} names {marker!r}"
