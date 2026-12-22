"""The guidebook and the white paper say what the code says."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from bench.pdf_tables import score
from CortexOS.crew import care, care_docs

ROOT = Path(__file__).resolve().parents[1]
GUIDE = (ROOT / "docs" / "GUIDEBOOK.md").read_text(encoding="utf-8")
PAPER = (ROOT / "docs" / "WHITEPAPER.md").read_text(encoding="utf-8")


def test_both_are_up_to_date() -> None:
    assert care_docs.stale() == [], "run python -m CortexOS.crew.care_docs"


def test_a_change_in_the_code_makes_them_stale(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(care, "CALLS_A_MINUTE", 61)
    assert care_docs.stale() == ["GUIDEBOOK.md", "WHITEPAPER.md"]


def test_every_command_in_the_guide_names_something_that_is_there() -> None:
    for module in set(re.findall(r"python -m ((?:CortexOS|bench)[\w.]*)", GUIDE + PAPER)):
        path = ROOT / module.replace(".", "/")
        assert path.with_suffix(".py").is_file() or (path / "__main__.py").is_file(), module
    for name in set(re.findall(r"(?:scripts|bench|tests|CortexOS)[/\\][\w./\\-]+\.(?:py|ps1|cmd|service)", GUIDE + PAPER)):
        assert (ROOT / name.replace("\\", "/")).is_file(), name
    for name in set(re.findall(r"crew\.care check (\w+)", GUIDE)):
        assert name in care.CHECKS
    served = {(m, a) for p in (ROOT / "CortexOS" / "crew").glob("*.py") for m, a in care_docs._routes(p)}
    for address in set(re.findall(r"curl -fsS http://127\.0\.0\.1:\d+(/\S+)", GUIDE)):
        assert any(a.endswith(address.removeprefix("/crew")) for m, a in served if m == "GET"), address


def test_the_pdf_numbers_in_the_white_paper_are_what_the_bench_gives() -> None:
    made = [score.score(p) for p in sorted((ROOT / "bench" / "pdf_tables" / "heldout").glob("*.pdf"))]
    right, read, true = (sum(r[k] for r in made) for k in ("right", "read", "true"))
    said = re.search(r"Precision ([\d.]+), recall ([\d.]+)", PAPER)
    assert said and (said[1], said[2]) == (f"{right / read:.3f}", f"{right / true:.3f}")
    assert f"{len(made)} invented documents" in PAPER


def test_plain_words_and_plain_letters() -> None:
    for text in (GUIDE, PAPER, *(p.read_text(encoding="utf-8") for p in care.GUIDE_DIR.glob("*.md"))):
        assert text.isascii()
    assert "## What is not proven" in PAPER and "One copy for each company" in GUIDE
    # The guide is given to the engineer's assistant, so nothing in it may be a real key.
    assert not re.search(r"\b(sk-[A-Za-z0-9]{16}|ghp_[A-Za-z0-9]{20}|netie-(support|data)-[A-Za-z0-9_-]{30})", GUIDE)
