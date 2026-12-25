"""CREW-UI-05: every static Crew button id has a Playwright row.

This file is the CI-safe half of tests/ui/crew-every-control.spec.ts.
It does not start a browser. A new <button id=...> in index.html without a
matching `sel: '#id'` row in the spec fails here.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
UI = REPO / "CortexOS" / "crew" / "ui" / "index.html"
SPEC = Path(__file__).resolve().parent / "crew-every-control.spec.ts"


def _markup_button_ids() -> list[str]:
    html = UI.read_text(encoding="utf-8")
    markup, _sep, _script = html.partition("<script>")
    return re.findall(r"<button\b[^>]*\bid=\"([^\"]+)\"", markup)


def _spec_sels() -> set[str]:
    text = SPEC.read_text(encoding="utf-8")
    return set(re.findall(r"sel:\s*\"([^\"]+)\"", text))


def test_every_control_spec_exists() -> None:
    text = SPEC.read_text(encoding="utf-8")
    assert SPEC.is_file()
    assert "table covers every button id after boot" in text
    assert "click ${row.sel}" in text
    assert "390" in text
    config = Path(__file__).resolve().parent / "playwright.config.ts"
    cfg = config.read_text(encoding="utf-8")
    assert "1280" in cfg
    assert "390" in cfg
    html = UI.read_text(encoding="utf-8")
    assert 'id="agentProgress"' in html
    assert 'id="crewNoticeRetry"' in html
    assert "Working..." in html


def test_spec_covers_every_static_button_id() -> None:
    ids = _markup_button_ids()
    assert ids, "no button ids in Crew markup"
    sels = _spec_sels()
    missing = [f"#{i}" for i in ids if f"#{i}" not in sels]
    assert missing == [], "add a row to crew-every-control.spec.ts for " + ", ".join(missing)


def test_tokens_css_exists() -> None:
    css = UI.parent / "tokens.css"
    text = css.read_text(encoding="utf-8")
    assert "--crew-control-h-default" in text
    assert "--crew-touch-target" in text
    assert "--crew-type-body" in text
    assert "--crew-field-bg" in text


def test_spec_covers_every_data_nav() -> None:
    html = UI.read_text(encoding="utf-8")
    markup, _sep, _script = html.partition("<script>")
    nav = sorted(set(re.findall(r'data-nav="([^"]+)"', markup)))
    assert nav
    sels = _spec_sels()
    missing = [n for n in nav if f"[data-nav={n}]" not in sels]
    assert missing == [], "add a data-nav row for " + ", ".join(missing)
