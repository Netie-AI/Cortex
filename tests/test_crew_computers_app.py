"""A helper with a computer of its own in the whole app: the real runtime, sign-in, a real browser, and a model that is a script.

``as_joined`` does what "For the joiner" in docs/COMPANY_APP_7.md says. It does nothing once that is done."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import (
    company_app,
    computers,
    computers_tools,
    helper_kinds,
    netie_loop,
    policy,
    shared,
    signin,
)
from tests.crew_box_site import SHOP, TestBox, chromium
from tests.crew_computers_dev import joined, settings
from tests.crew_docs_dev import UI
from tests.crew_joined import Joined
from tests.crew_netie_fake import call

pytestmark = pytest.mark.skipif(not chromium(), reason="there is no Chromium here")


def as_joined(patch: Any, app: Any = None) -> None:
    if "computer_see" not in company_app.TOOL_NAMES:
        plain, offered = company_app._do, company_app.specs
        patch.setattr(company_app, "TOOL_NAMES", company_app.TOOL_NAMES | computers_tools.TOOL_NAMES)
        patch.setattr(company_app, "_do", lambda name, args, who: computers_tools.run_tool(name, args, who) if name in computers_tools.TOOL_NAMES else plain(name, args, who))
        patch.setattr(company_app, "specs", lambda: [*offered(), *computers_tools.specs()])
        patch.setattr(policy, "INTERNAL_TOOLS", policy.INTERNAL_TOOLS | computers_tools.TOOL_NAMES)
        patch.setattr(netie_loop, "ROOM_TOOLS", netie_loop.ROOM_TOOLS | computers_tools.TOOL_NAMES)
        patch.setitem(helper_kinds.USES, "own_computer", ("A computer of its own, sends only with your yes", tuple(sorted(computers_tools.TOOL_NAMES))))
        patch.setattr(signin, "PARTS", (*signin.PARTS, "/crew/computers"))
        for name in computers_tools.TOOL_NAMES:
            patch.setitem(shared.SEEN_BY, name, shared.THREAD)
    if app is not None and not any(str(getattr(r, "path", "")).startswith("/crew/computers") for r in app.routes):
        from CortexOS.crew.computers_routes import build_computers_router

        app.include_router(build_computers_router(app.state.crew))


def _instead(body: str, kind: str) -> Any:
    return lambda route: route.fulfill(body=body, content_type=kind)


@pytest.fixture()
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    box = TestBox(tmp_path / "box")
    for name in (computers.LIST_ENV, computers.TOKEN_ENV):
        monkeypatch.setenv(name, "")
    settings([box], tmp_path)
    monkeypatch.setattr(computers, "_CURRENT", None)
    as_joined(monkeypatch)
    made = Joined(tmp_path / "crew", monkeypatch)
    as_joined(monkeypatch, made.app)
    made.computer = box  # type: ignore[attr-defined]
    try:
        yield made
    finally:
        made.close()
        computers._CURRENT = None
        box.close()


def test_from_a_sentence_to_a_yes(app: Joined) -> None:
    box: TestBox = app.computer  # type: ignore[attr-defined]
    space = app.private(app.ann)
    app.say(app.ann, space, "ask the shop for a price", call("computer_do", steps=[{"do": "open", "url": SHOP + "/contact"}]), "Looking.")
    assert 'box "Your name"' in app.told(space)[-1]
    assert "computer_do" in app.model.calls[-1]["tools"]
    refs = {t.name: r for r, t in box.box.browser._tab().refs.items()}
    app.say(app.ann, space, "go on", call("computer_do", steps=[{"do": "type", "ref": refs["Your name"], "text": "Aina"}, {"do": "press", "ref": refs["Next"]}]), "I asked you to say yes.")
    assert "HELD" in app.told(space)[-1] and not box.site.sent()

    [ask] = app.ann.get("/crew/computers/asks").json()["asks"]
    assert [f["value"] for f in ask["fields"] if f["name"] == "Your name"] == ["Aina"]
    for who in (app.owner, app.ben, app.vic):  # it is her private thread
        assert who.get("/crew/computers/asks").json()["asks"] == []
        assert who.get("/crew/computers").json()["computers"][0]["private"] is True
        assert who.get("/crew/computers/computer-1/picture").status_code == 403
        assert who.get(f"/crew/computers/chat/{space}").json()["now"] is None
        assert who.post(f"/crew/computers/asks/{ask['id']}", json={"yes": True}).status_code in {403, 404}
    assert app.ann.get("/crew/computers/computer-1/picture").content[:3] == b"\xff\xd8\xff"
    assert app.ann.post(f"/crew/computers/asks/{ask['id']}", json={"yes": True}, headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert not box.site.sent()

    app.model.room = ["The shop has your question."]
    assert app.ann.post(f"/crew/computers/asks/{ask['id']}", json={"yes": True}).json()["ok"]
    app.idle(space)
    assert box.site.sent() == [("POST", "/send")]
    said = [str(m["content"]) for m in app.crew.store.list_messages(space, limit=1000)]
    print('SAID', [s[:200] for s in said[-3:]], flush=True)
    assert any(s.startswith('About the computer: yes to "Next" on shop.test. It was sent.') for s in said) and said[-1] == "The shop has your question."
    job = app.ann.get(f"/crew/computers/chat/{space}").json()["now"]["job"]
    assert [s["by"] for s in job["steps"]][-1] == "Ann Member"
    log = app.owner.get("/crew/activity?limit=200").text
    assert "Aina" not in log and "shop.test" not in log


def test_a_viewer_and_a_stranger_get_nowhere(app: Joined) -> None:
    app.say(app.ben, "", "Netie, look at the shop", call("computer_do", steps=[{"do": "open", "url": SHOP + "/"}]), "Done.")
    assert app.vic.get("/crew/computers").json()["computers"][0]["job"]["who"]
    for path in ("computer-1/take", "computer-1/stop", "computer-1/pause", "computer-1/input", "computer-1/wipe"):
        assert app.vic.post(f"/crew/computers/{path}", json={}).status_code == 403, path
    stranger = app.client()
    for path in ("", "/computer-1", "/computer-1/picture", "/asks", "/rent"):
        assert stranger.get("/crew/computers" + path).status_code == 401, path


def test_the_chat_shows_it_live(app: Joined) -> None:
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright

    space = app.private(app.ann)
    app.say(app.ann, space, "look at the shop", call("computer_do", steps=[{"do": "open", "url": SHOP + "/contact"}]), "Here it is.")
    with sync_playwright() as play:
        browser = play.chromium.launch(executable_path=chromium())
        try:
            for name, size, scheme in (("strip", (1366, 650), "light"), ("strip-phone", (390, 844), "dark")):
                context = browser.new_context(viewport={"width": size[0], "height": size[1]}, color_scheme=scheme)  # type: ignore[arg-type]
                context.add_cookies([{"name": c.name, "value": c.value, "url": app.base} for c in app.ann.cookies.jar])
                page = context.new_page()
                for file, kind in (("app.html", "text/html"), ("co-bots.js", "text/javascript"), ("co-computers.js", "text/javascript"), ("co-computers.css", "text/css")):
                    body = joined((UI / file).read_text(encoding="utf-8"), file)
                    page.route("**/" + file.replace("app.html", "app"), _instead(body, kind))
                page.goto(f"{app.base}/app#/netie/t/{space}")
                page.locator(".cp-strip .has-pic img").wait_for(timeout=20_000)
                assert page.locator(".cp-strip").count() == 1 and "Look and take over" in page.locator(".cp-strip").inner_text()
                assert not page.evaluate("document.documentElement.scrollWidth > innerWidth")
                if (folder := Path("/home/claude/r7-shots/box")).is_dir():
                    page.screenshot(path=str(folder / f"{name}.png"))
                context.close()
        finally:
            browser.close()
