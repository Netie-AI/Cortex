"""Netie Control is a Cortex app feature. Display only. Does not start :8040."""

from packs.dms.constructor_routes import _control_embed_html


def test_cortex_control_embed_is_display_iframe() -> None:
    html = _control_embed_html()
    assert "controlFrame" in html
    assert "http://127.0.0.1:8040/" in html
    assert "does not start Control" in html
    assert "<form" not in html.lower()
    assert "R-0015" in html
