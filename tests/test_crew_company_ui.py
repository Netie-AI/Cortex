"""The company pages: text safety, no outside addresses, every page reachable, and the served files."""

from __future__ import annotations

import json
import re
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.crew_company_fake import serve

UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"
OURS = sorted([UI / "company.js", UI / "company.css", UI / "look.css", UI / "shell.js", *UI.glob("co-*.js"), *UI.glob("co-*.css")])
SCRIPTS = [p for p in OURS if p.suffix == ".js"]
PAGES = ["today", "messages", "jobs", "mail", "calendar", "tasks", "meetings", "plan", "customers", "deals", "stock", "machines", "demo", "docs", "tables", "numbers", "billing", "bills", "flows", "constructor", "apps", "films", "web", "computers", "laptop", "skills", "past", "north-star", "trail", "setup", "vault", "activity", "care", "data", "tools"]
LATER = {"billing", "bills", "demo", "machines", "mail", "calendar", "stock", "docs", "tables", "flows", "constructor", "apps", "computers", "laptop", "web", "past", "north-star", "films", "trail", "vault"}  # in the rail, hidden until their page is there


def test_every_new_file_is_ascii_without_long_dashes() -> None:
    assert {p.name for p in SCRIPTS} >= {"company.js", "shell.js", *(f"co-{n}.js" for n in ("today", "customers", "deals", "tasks", "numbers", "setup", "activity", "find", "team", "bots"))}
    for path in OURS:
        assert path.read_text(encoding="utf-8").isascii(), path.name


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.name)
def test_nothing_is_written_into_the_page_as_markup(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "DOMParser", "createContextualFragment", "srcdoc", "eval(", "new Function"):
        assert bad not in text, f"{path.name} uses {bad}"


def test_no_outside_address_in_any_company_file_or_the_page() -> None:
    allowed = {"http://www.w3.org/2000/svg"}
    for path in [*OURS, UI / "app.html"]:
        text = path.read_text(encoding="utf-8")
        found = {u for u in re.findall(r"(?:https?:)?//[A-Za-z0-9][^\s\"'`)<>]*\.[^\s\"'`)<>]+", text) if "://" in u}
        assert found <= allowed, f"{path.name}: {found - allowed}"
        assert "@import" not in text and "url(" not in text.replace("url(#${id})", "").replace('url("data:image/svg+xml,${enc(', "").replace('url("/fonts/', "")  # a shape inside the page itself, our own icons as a mask, and the letters this server sends itself


def test_words_that_a_style_draws_belong_to_one_part() -> None:
    """``.is-over::after { content: "Drop to add" }`` for one box laid that sheet over the Check page and over every lane of a board,
    because they use the same state for something else. A state alone never draws words."""
    for path in sorted(UI.glob("*.css")):
        text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
            if re.search(r"content:\s*\"[^\"\\\\]*[A-Za-z]{2}", body):
                alone = [s.strip() for s in selectors.split(",") if re.fullmatch(r"\.(?:is|has)-[\w-]+::(?:before|after)", s.strip())]
                assert not alone, f"{path.name}: {alone}"


def test_every_page_in_the_rail_exists() -> None:
    page = (UI / "app.html").read_text(encoding="utf-8")
    rail = page[page.index('id="rail"') : page.index("</nav>")]
    links = re.findall(r'<a href="#/([a-z-]+)" data-page="([a-z-]+)"', rail)
    assert [a for a, _ in links] == PAGES
    assert all(a == b for a, b in links)
    made = {m for p in SCRIPTS for m in re.findall(r'Co\.page\("([a-z-]+)"', p.read_text(encoding="utf-8"))}
    assert set(PAGES) - LATER <= made <= set(PAGES) | {"team", "netie", "thing", "check", "suite"}  # the first two are opened from Messages, the others by a link, a button or the menu at the top left
    hidden = set(re.findall(r'data-page="([a-z-]+)"[^>]* hidden>', rail))
    assert hidden == LATER  # and shown by company.js once the page is registered
    assert "a.hidden = !pages[a.dataset.page]" in (UI / "company.js").read_text(encoding="utf-8")
    company, shell = ((UI / n).read_text(encoding="utf-8") for n in ("company.js", "shell.js"))
    assert 'for (const p of ["netie", "plan", "care"]) if (!pages[p]) page(p, Look.standIn(p));' in company
    assert "function standIn(name)" in shell and '"#/helpers"' in shell


def test_the_key_of_an_online_service_is_never_kept_on_the_page() -> None:
    text = (UI / "co-setup.js").read_text(encoding="utf-8")
    form = text[text.index("function serviceForm") : text.index("const services =")]
    assert '"password"' in form and 'autocomplete: "off"' in form
    assert form.index("wipe();") < form.index("await api(")
    assert "localStorage" not in form and "used once" in form


def test_the_real_server_serves_every_file_the_page_loads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_UI_PLAIN", "1")  # this asks for the files one by one; the packed page has its own tests
    from fastapi.testclient import TestClient

    from CortexOS.crew.config import CrewSettings
    from CortexOS.crew.server import create_app
    from tests.test_crew.conftest import FakeBridge, FakeLLM

    settings = CrewSettings(data_dir=tmp_path, port=0, engine_url="http://127.0.0.1:9", engine_session="t", master_computer_control=False)
    with TestClient(create_app(settings, llm_chat=FakeLLM(), bridge=FakeBridge())) as http:
        page = http.get("/app").text
        wanted = re.findall(r'(?:src|href)="(/[^"]+\.(?:js|css))"', page)
        assert {"/look.css", "/app.css", "/shell.js", "/company.js"} <= set(wanted) and len(wanted) >= 16
        assert wanted.index("/shell.js") < wanted.index("/company.js")
        for name in wanted:
            res = http.get(name)
            assert res.status_code == 200, name
            assert "default-src 'self'" in res.headers["content-security-policy"]
            assert res.text == (UI / name[1:]).read_text(encoding="utf-8")
        link = re.search(r'rel="manifest" href="([^"]+)"', page)
        assert link is not None
        app = http.get(link[1]).json()
        assert app["name"] == "Netie" and app["start_url"] == "/app"
        assert app["display_override"][0] == "window-controls-overlay"
        for icon in [i["src"] for i in app["icons"]] + re.findall(r'href="(/art/[^"]+)"', page):
            got = http.get(icon)
            assert got.status_code == 200 and got.content == (UI / icon[1:]).read_bytes(), icon


@pytest.fixture()
def fake() -> Iterator[str]:
    server = serve()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _ask(base: str, path: str, method: str = "GET", body: object = None) -> tuple[int, object]:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method, headers={"content-type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=5) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_the_made_up_server_refuses_a_stale_edit_and_undoes(fake: str) -> None:
    _, row = _ask(fake, "/crew/company/tasks/T-1")
    assert isinstance(row, dict)
    code, _ = _ask(fake, "/crew/company/tasks/T-1", "PATCH", {"status": "done", "version": row["version"]})
    assert code == 200
    code, stale = _ask(fake, "/crew/company/tasks/T-1", "PATCH", {"status": "todo", "version": row["version"]})
    assert code == 409 and isinstance(stale, dict) and stale["detail"]["current"]["status"] == "done"
    _, past = _ask(fake, "/crew/company/history?kind=tasks&record_id=T-1&limit=1")
    assert isinstance(past, dict)
    code, back = _ask(fake, f"/crew/company/history/{past['items'][0]['id']}/undo", "POST", {})
    assert code == 200 and isinstance(back, dict) and back["record"]["status"] == "todo"
