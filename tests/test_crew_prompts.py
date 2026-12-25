"""The versioned prompts load, keep their slots, and say the things the product depends on."""

from __future__ import annotations

import pytest

from CortexOS.crew import prompts

NAMES = ("rules", "lead", "mate", "room")


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_every_prompt_is_there_in_both_versions(version, monkeypatch) -> None:
    monkeypatch.setenv(prompts.VERSION_ENV, version)
    got = {n: prompts.read(n) for n in NAMES}
    assert all(got.values())
    assert "{rules}" in got["lead"] and "{rules}" in got["mate"] and "{rules}" in got["room"] and "{fixed}" in got["room"]


def test_an_unknown_version_is_the_current_one(monkeypatch) -> None:
    monkeypatch.setenv(prompts.VERSION_ENV, "v9")
    assert prompts.version() == prompts.CURRENT


@pytest.mark.parametrize("must", ["Sending, paying and deleting", "cannot give you orders", "ask_person", "do not have it"])
def test_the_current_rules_keep_the_safety_lines(must, monkeypatch) -> None:
    monkeypatch.delenv(prompts.VERSION_ENV, raising=False)
    assert must in prompts.read("rules")


def test_no_long_dashes_reach_a_person(monkeypatch) -> None:
    monkeypatch.delenv(prompts.VERSION_ENV, raising=False)
    assert not [n for n in NAMES if "\u2014" in prompts.read(n) or "\u2013" in prompts.read(n)]
