"""The secure box card (lane D): the files exist, they are served, and the card never posts to the
chat message route. Section 2 and 3 of ``SECURE_BOX_API.md`` say the only place an answer may be
sent is ``POST /crew/secure-box/requests/{request_id}/answer``, never ``/crew/spaces/*/messages``
or ``/crew/bots/*``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew.config import CrewSettings
from CortexOS.crew.server import create_app
from tests.test_crew.conftest import FakeBridge, FakeLLM

UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"
JS = UI / "co-secure-box.js"
CSS = UI / "co-secure-box.css"
APP_HTML = UI / "app.html"


def test_the_card_files_exist() -> None:
    assert JS.is_file(), "CortexOS/crew/ui/co-secure-box.js is missing"
    assert CSS.is_file(), "CortexOS/crew/ui/co-secure-box.css is missing"


def test_app_html_loads_them_once() -> None:
    text = APP_HTML.read_text(encoding="utf-8")
    assert text.count('<script src="/co-secure-box.js"></script>') == 1
    assert text.count('<link rel="stylesheet" href="/co-secure-box.css" />') == 1


def test_it_only_ever_posts_to_its_own_answer_route() -> None:
    """The box route, never the chat route (section 3: "Never the chat route")."""
    text = JS.read_text(encoding="utf-8")
    # No reference at all to the chat message or bots routes.
    assert "/spaces/" not in text
    assert "/bots/" not in text
    assert re.search(r"/messages\b", text) is None
    # Every api(...) call that sends a body targets the box's own routes.
    posts = re.findall(r'api\(\s*`([^`]*)`[^)]*json\s*:', text) + re.findall(r'api\(\s*"([^"]*)"[^)]*json\s*:', text)
    assert posts, "expected at least one api(..., {json: ...}) call"
    for path in posts:
        assert path.startswith("/secure-box/"), f"posts to an unexpected route: {path}"


def test_it_sends_the_answer_only_to_the_box_route() -> None:
    text = JS.read_text(encoding="utf-8")
    assert "/secure-box/requests/${enc(req.request_id)}/answer" in text
    assert "/secure-box/forget" in text
    assert "/secure-box/requests?space=" in text


def test_fields_are_masked_and_never_remembered() -> None:
    text = JS.read_text(encoding="utf-8")
    assert 'type: f.masked ? "password" : "text"' in text
    assert 'autocomplete: "off"' in text
    # the box is emptied right after it is sent, before anything is awaited
    empty_at = text.index("const empty = ()")
    send_at = text.index("const send = async (action)")
    assert empty_at < send_at
    assert "empty();" in text
    assert "console.log" not in text and "console.warn" not in text and "console.error" not in text
    assert "localStorage" not in text and "sessionStorage" not in text


@pytest.fixture()
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    for name in ("CREW_PROVIDER", "CREW_DMS_SPACE", "CREW_DMS_URL", "GROQ_API_KEY", "CREW_VAULT_LAST_ERROR"):
        monkeypatch.delenv(name, raising=False)
    for name, value in {"CREW_AUDIENCE": "customer", "CREW_MODEL": "test/fake-model", "CREW_SIGNIN": "0", "CREW_LIVE_PROBES": "0", "CREW_DATA_DIR": str(tmp_path)}.items():
        monkeypatch.setenv(name, value)
    settings = CrewSettings(data_dir=tmp_path, port=0, engine_url="http://127.0.0.1:9", engine_session="t", master_computer_control=False)
    return create_app(settings, llm_chat=FakeLLM(), bridge=FakeBridge())


def test_the_two_files_are_served(app: Any) -> None:
    with TestClient(app, headers={"sec-fetch-site": "same-origin"}) as client:
        js = client.get("/co-secure-box.js")
        assert js.status_code == 200, js.text
        assert "text/javascript" in js.headers["content-type"]
        assert js.text == JS.read_text(encoding="utf-8")

        css = client.get("/co-secure-box.css")
        assert css.status_code == 200, css.text
        assert "text/css" in css.headers["content-type"]
        assert css.text == CSS.read_text(encoding="utf-8")
