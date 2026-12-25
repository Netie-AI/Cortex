"""An AI key goes into OpenVault through the join, never through the door that needs its admin token."""

from __future__ import annotations

from pathlib import Path

import pytest

from CortexOS.crew import keys
from tests.crew_fake_vault import fake_vault


def test_an_ai_key_goes_through_the_join(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    with fake_vault(monkeypatch, tmp_path) as ov:
        out = keys._ai_key("GROQ_API_KEY", "gsk_test_not_real_0123")
        assert out["ok"] is True and out["provider"] == "groq" and out["id"].startswith("ov:")
        assert "gsk_test_not_real_0123" not in str(out)
        assert not any("/api/keyvault" in path or path == "/api/keys" for _, path in ov.calls)
        ov.sealed = True
        locked = keys._ai_key("GROQ_API_KEY", "gsk_test_not_real_0124")
        assert locked["ok"] is False and locked["locked"] is True and "locked" in locked["detail"]
    assert keys._ai_key("CURSOR_API_KEY", "x" * 20)["ok"] is False
