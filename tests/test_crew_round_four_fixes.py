"""What an independent look at round four found, one test for each finding."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import netie_loop
from tests.crew_whole import Whole, chromium


@pytest.fixture()
def whole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., Whole]]:
    made: list[Whole] = []

    def build(**more: Any) -> Whole:
        for one in made:
            one.close()
        made.append(Whole(tmp_path, monkeypatch, **more))
        return made[-1]

    yield build
    for one in made:
        one.close()
    netie_loop._loop = None


# -- a form by its link, in a real browser ---------------------------------------------


@pytest.mark.parametrize("signed", [False, True])
def test_a_form_is_sent_from_a_real_browser_on_a_lan_name_and_on_this_computer(whole: Any, signed: bool) -> None:
    app = whole(signed=signed)
    with app.serve() as base:
        owner = app.owner()
        form = owner.post("/crew/docs/forms", json={"title": "New customer", "target": "customers", "questions": [{"label": "Your company", "type": "line", "to": "name"}]}).json()
        link = owner.post(f"/crew/docs/forms/{form['id']}/link", json={"on": True}).json()["link"]
        port, seen = base.rsplit(":", 1)[1], []
        with chromium("--host-resolver-rules=MAP shop 127.0.0.1") as browser:
            for host in ("shop", "localhost", "127.0.0.1"):
                for width, height in ((1366, 768), (390, 844)):
                    page = browser.new_page(viewport={"width": width, "height": height})
                    page.on("request", lambda r: seen.append(r.all_headers().get("origin")) if r.method == "POST" else None)
                    page.goto(f"http://{host}:{port}/form/{link}")
                    page.locator("input.input").first.fill(f"Kedai {host} {width}")
                    page.click("button[type=submit]")
                    page.wait_for_url("**?sent=1", timeout=5000)
                    assert "Your answer was sent" in page.inner_text("body")
                    page.close()
        assert "null" not in seen and len(seen) == 6
        got = owner.get(f"/crew/docs/forms/{form['id']}").json()["answers"]
        assert len(got) == 6 and {a["state"] for a in got} == {"waiting"}
        # a page that hides where it comes from is still refused, whatever else the request says
        for more in ({}, {"sec-fetch-site": "same-origin"}):
            assert owner.post(f"/form/{link}", data={"x": "y"}, headers={"origin": "null", **more}).status_code == 403


# -- private threads when sign-in is turned off ----------------------------------------


def test_private_threads_stay_closed_when_sign_in_is_turned_off_and_open_again_with_it(whole: Any) -> None:
    app = whole(signed=True)
    owner = app.owner()
    ann = app.join(owner, "Ann Member")
    thread = ann.post("/crew/netie/threads", json={}).json()["id"]
    app.model.room = ["PRIVREPLY noted"]
    ann.post("/crew/netie/room", json={"text": "Netie, PRIVMSG my pay is wrong", "thread": thread})
    app.idle(thread)
    assert "PRIVREPLY" in ann.get(f"/crew/spaces/{thread}/messages").text

    app = whole(signed=False)
    one = app.owner()
    closed = [f"/crew/spaces/{thread}/{p}" for p in ("messages", "threads", "agents", "events", "memory/search?q=pay")]
    closed += [f"/crew/bots/{thread}/chat", f"/crew/team/{thread}", f"/crew/trail/room/{thread}", f"/crew/confirms?space_id={thread}", f"/crew/netie/room?thread={thread}", f"/crew/commands?space_id={thread}"]
    for path in closed:
        assert one.get(path).status_code == 404, path
    assert one.post(f"/crew/spaces/{thread}/messages", json={"text": "hello"}).status_code == 404
    assert one.get("/crew/search?q=PRIV").json() == []
    for path in ("/crew/search?q=Private", "/crew/spaces", "/crew/bots", "/crew/docs/find?q=PRIVMSG", "/crew/netie/room", "/crew/belt", "/v1/belt", "/crew/team", "/crew/trail", "/crew/activity", "/crew/company/today"):
        said = one.get(path).text
        assert thread not in said and "PRIVREPLY" not in said and "my pay" not in said, path
    care = next(c for c in one.get("/crew/care").json()["health"]["checks"] if c["id"] == "sign_in")
    assert care["state"] == "warn" and care["say"].startswith("1 private thread ") and "CREW_SIGNIN=1" in care["do"]
    # the one person's own thread is theirs, and is found
    mine = one.post("/crew/netie/threads", json={}).json()["id"]
    app.model.room = ["Yes."]
    one.post("/crew/netie/room", json={"text": "OWNWORDS here", "thread": mine})
    app.idle(mine)
    assert one.get(f"/crew/spaces/{mine}/messages").status_code == 200
    assert {h["space_id"] for h in one.get("/crew/search?q=OWNWORDS").json()} == {mine}

    app = whole(signed=True)
    ann = app.client()
    assert ann.post("/crew/signin/enter", json={"email": "ann@x.example", "password": "four plain words here"}).status_code == 200
    assert "PRIVREPLY" in ann.get(f"/crew/spaces/{thread}/messages").text
    assert ann.get(f"/crew/spaces/{mine}/messages").status_code == 404
