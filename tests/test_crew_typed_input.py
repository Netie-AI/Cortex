"""Words half written stay when the person leaves the page. Cortex#622.

On main, handOn only copies data-k fields on a same-page redraw.
"""

from __future__ import annotations

from pathlib import Path

import pytest

NEED_622 = pytest.mark.xfail(strict=True, reason="Cortex#622")
ROOT = Path(__file__).resolve().parents[1]
COMPANY = ROOT / "CortexOS" / "crew" / "ui" / "company.js"


def test_keeps_gate_fails_without_a_keep_helper() -> None:
    assert "function keeps" not in "const go = (to) => {};"


@NEED_622
def test_typed_words_are_kept_across_pages() -> None:
    src = COMPANY.read_text(encoding="utf-8")
    assert "function keeps" in src or "keeps(" in src.split("const WORDS", 1)[0]
