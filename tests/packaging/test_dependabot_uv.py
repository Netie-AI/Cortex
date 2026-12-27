"""Pip Dependabot rewrote image locks and failed check_supply_chain.py every week."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_root_updates_use_uv_not_pip() -> None:
    text = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    assert "package-ecosystem: pip" not in text
    assert 'package-ecosystem: uv\n    directory: "/"' in text


def test_old_pip_ecosystem_would_fail() -> None:
    """Weekly pip updates rewrote image locks. That config must not return."""
    old = "package-ecosystem: pip\n    directory: /\n"
    assert "package-ecosystem: pip" in old
    text = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    assert "package-ecosystem: pip" not in text


def test_nvidia_pins_are_ignored_until_torch_moves() -> None:
    text = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    assert 'dependency-name: "nvidia-*"' in text
    assert 'dependency-name: "cuda-toolkit"' in text
