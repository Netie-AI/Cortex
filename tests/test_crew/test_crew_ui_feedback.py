"""CREW-UI-03/04 (#521, #522): Crew says what to do, in plain words.

Browser-free half of tests/ui/crew-failures.spec.ts and crew-labels.spec.ts.
The Playwright suite proves the click effects. These tests pin the rules:

- one rule for input-needed buttons: an inline ``data-field-error`` slot under
  the field, and focus moves to the field (no toast-only validation);
- server errors map from status + route to one lookup table, never from the
  server's message text, and every route the table names answers that status;
- each AppShell page title has a one-line plain description.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew.server import create_app
from tests.test_crew.conftest import FakeLLM

UI = Path(__file__).resolve().parents[2] / "CortexOS" / "crew" / "ui" / "index.html"


def _split() -> tuple[str, str]:
    html = UI.read_text(encoding="utf-8")
    markup, _sep, script = html.partition("<script>")
    return markup, script


def _missing_branch(script: str, button_id: str, field: str) -> str:
    """The ``if (!value) { ... return; }`` branch of a handler that names ``field``."""
    start = script.index(f'$("{button_id}").onclick')
    end = script.index("try {", start)
    call = script.index(f'setFieldError("{field}", "', start, end)
    head = script.rindex("if (!", start, call)
    return script[head : script.index("return;", call)]


def _reason_table(script: str) -> dict[str, str]:
    block = re.search(r"const REASON_SAY = \{(.*?)\};", script, re.S)
    assert block, "REASON_SAY lookup table is missing"
    return dict(re.findall(r'"([^"]+)":\s*"([^"]+)"', block.group(1)))


@pytest.fixture()
def client(settings, crew_env) -> Iterator[SimpleNamespace]:
    app = create_app(settings, llm_chat=FakeLLM())
    with TestClient(app) as tc:
        yield SimpleNamespace(http=tc, app=app)


def test_every_field_error_has_a_slot_and_a_field() -> None:
    markup, script = _split()
    called = set(re.findall(r'setFieldError\("([A-Za-z]+)"', script))
    assert {"memName", "spawnName", "assignBrief"} <= called
    for field in called:
        assert f'data-field-error="{field}"' in markup, field
        assert re.search(rf'<(input|textarea)\b[^>]*\bid="{field}"', markup), field


@pytest.mark.parametrize(
    ("button", "field"),
    [("memSave", "memName"), ("spawnTeammate", "spawnName"), ("assignGo", "assignBrief")],
)
def test_missing_input_is_explained_inline_not_toasted(button: str, field: str) -> None:
    _markup, script = _split()
    branch = _missing_branch(script, button, field)
    assert "toast(" not in branch


def test_setfielderror_focuses_the_field() -> None:
    _markup, script = _split()
    body = script[script.index("function setFieldError") :]
    body = body[: body.index("\n    }\n")]
    assert ".focus()" in body


def test_error_branches_never_show_raw_server_text() -> None:
    _markup, script = _split()
    # Every failing response goes through the one table; data.detail is not shown.
    assert re.search(r"toast\(\(?data\.detail \|\| \(\"(claim|build) \"", script) is None
    assert "No silent retry.\", \"bad\")" not in script
    for line in script.splitlines():
        if "!resp.ok" in line or "!r.ok" in line:
            continue
        if "toast(" in line and "data.detail" in line and '"bad"' in line:
            pytest.fail("raw server detail in an error toast: " + line.strip())
    generic = script[script.index("function sayHttpError") :]
    generic = generic[: generic.index("\n    }\n")]
    assert "Copy this id" in generic
    assert "detail" not in generic.split("return mapped")[0].split("REASON_SAY")[-1]


def test_reason_table_routes_answer_the_status_they_map(client) -> None:
    """Each table key is status:route. The route must really return that status."""
    _markup, script = _split()
    table = _reason_table(script)
    routed = {k: v for k, v in table.items() if ":" in k}
    assert set(routed) == {
        "409:/crew/tickets/scale",
        "409:/crew/tickets/{id}/claim",
        "409:/crew/tickets/{id}/release",
        "403:/crew/tickets/{id}/release",
        "409:/crew/tickets/build",
    }
    assert routed["409:/crew/tickets/scale"] == "No tickets are ready to assign"
    server = (UI.parents[1] / "server.py").read_text(encoding="utf-8")
    build = server[server.index('@router.post("/tickets/build")') :]
    build = build[: build.index("return {")]
    assert "409 if" in build, "/crew/tickets/build no longer answers 409"

    http = client.http
    space = http.post("/crew/spaces", json={"title": "UI feedback"}).json()["id"]
    scale = http.post("/crew/tickets/scale", json={"space_id": space, "limit": 3})
    assert scale.status_code == 409

    ticket = "ui-feedback-1"
    lease = {"worker": "Ada", "name": "Ada", "ttl_s": 900}
    assert http.post(f"/crew/tickets/{ticket}/claim", json=lease).status_code == 200
    other = {"worker": "Bo", "name": "Bo", "ttl_s": 900}
    assert http.post(f"/crew/tickets/{ticket}/claim", json=other).status_code == 409
    assert http.post(f"/crew/tickets/{ticket}/release", json=other).status_code == 403
    assert http.post(f"/crew/tickets/{ticket}/release", json=lease).status_code == 200
    assert http.post(f"/crew/tickets/{ticket}/release", json=lease).status_code == 409


class _Planes(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.planes: dict[str, list[tuple[str, str]]] = {}
        self._plane: str | None = None
        self._tag: str | None = None
        self._depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "section" and "shell-plane" in (a.get("class") or ""):
            self._plane = a.get("id") or ""
            self.planes[self._plane] = []
            self._depth = 0
        if self._plane is None:
            return
        if tag == "section":
            self._depth += 1
        if tag == "h1" or (tag == "p" and "hint" in (a.get("class") or "")):
            self._tag = tag

    def handle_endtag(self, tag: str) -> None:
        if self._plane is not None and tag == "section":
            self._depth -= 1
            if self._depth == 0:
                self._plane = None
        if tag in ("h1", "p"):
            self._tag = None

    def handle_data(self, data: str) -> None:
        if self._plane is not None and self._tag and data.strip():
            self.planes[self._plane].append((self._tag, data.strip()))


def test_every_page_title_has_a_plain_one_line_description() -> None:
    markup, _script = _split()
    parser = _Planes()
    parser.feed(markup)
    assert {"plane-home", "plane-apps", "plane-control", "plane-audit"} <= set(parser.planes)
    # plane-crew is the chat itself; its heading is the open space's name.
    parser.planes.pop("plane-crew", None)
    for plane, items in parser.planes.items():
        tags = [t for t, _ in items]
        assert tags[:2] == ["h1", "p"], f"{plane}: title then one-line description"
        hint = items[1][1]
        assert len(hint) <= 140, f"{plane}: keep it to one line: {hint}"
        # Internals that the audit (#521) called out as unreadable copy.
        for internal in ("GET ", "POST ", ":80", "=", "FreeRoute", "HITL"):
            assert internal not in hint, f"{plane}: {internal!r} in {hint!r}"
