"""The Online part inside the whole app. Skipped until the lines "For the joiner" in docs/COMPANY_APP_6_ONLINE.md are in."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import (
    company_app,
    helper_kinds,
    policy,
    shared,
    signin,
    web_find,
    web_read,
    web_research,
    web_store,
)
from CortexOS.crew.bots import BotStore
from CortexOS.crew.netie_brain import HERE
from tests.crew_web_fake import (  # noqa: F401
    SEARCH,
    Model,
    Net,
    ferry,
    net,
    seed_record,
    until,
)
from tests.crew_whole import Whole

pytestmark = pytest.mark.skipif("web_search" not in company_app.TOOL_NAMES, reason="not joined yet")


@pytest.fixture()
def whole(net: Net, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Whole]:  # noqa: F811
    monkeypatch.setattr(web_store, "_CURRENT", None)
    monkeypatch.setattr(web_read, "GAP_S", 0.01)
    ferry(net)
    monkeypatch.setenv("CREW_UI_PLAIN", "1")  # this asks which files the page loads; the packed page has its own tests
    made = Whole(tmp_path, monkeypatch, signed=True, **{web_find.URL_ENV: SEARCH})
    yield made
    made.close()


def test_every_tool_is_offered_allowed_and_known(whole: Whole) -> None:
    whole.owner()
    assert web_find.TOOL_NAMES <= {t["function"]["name"] for t in company_app.specs()}
    for name in web_find.TOOL_NAMES:
        assert policy.decide(name, server=None, armed=False, master_on=False)[0] == policy.ALLOW and shared.SEEN_BY[name] == shared.THREAD
        assert name in helper_kinds.USES["web"][1] if hasattr(helper_kinds, "USES") else True


def test_the_page_is_there_and_a_viewer_only_reads(whole: Whole) -> None:
    owner = whole.owner()
    member, viewer = whole.join(owner, "Mia Member"), whole.join(owner, "Vic Viewer", "viewer")
    assert viewer.get("/crew/web/state").status_code == 403  # a viewer without Money has no web page (test_crew_trust)
    assert owner.patch(f"/crew/signin/people/{viewer.get('/crew/signin/me').json()['person']['id']}", json={"money": True}).status_code == 200
    assert "/co-web.js" in owner.get("/app").text and owner.get("/co-web.js").status_code == 200 and owner.get("/co-web.css").status_code == 200
    assert member.get("/crew/web/state").json()["search"]["ready"] and viewer.get("/crew/web/state").status_code == 200
    assert viewer.post("/crew/web/collect", json={"start": "http://a.example/", "what": "x"}).status_code == 403
    assert whole.client().get("/crew/web/state").status_code == 401


def test_a_search_in_a_private_thread_is_nobody_elses(whole: Whole, net: Net) -> None:  # noqa: F811
    owner = whole.owner()
    member = whole.join(owner, "Mia Member")
    mia = next(p["id"] for p in signin.SigninStore(whole.crew.settings.data_dir).people() if p["name"] == "Mia Member")
    room = BotStore(whole.crew.store).make_room("Mine", mia)
    token = HERE.set(room)
    try:
        said = company_app.run_tool("web_search", {"query": "ferry visitors"}, "Netie")
        page = company_app.run_tool("web_read", {"url": "http://blog.example/trip"}, "Netie")
    finally:
        HERE.reset(token)
    assert "Ferry has a busy year" in said and "fifty minutes" in page
    mine, hers = owner.get("/crew/web/outs"), member.get("/crew/web/outs")
    assert "ferry visitors" in hers.text and "blog.example" in hers.text
    assert "ferry" not in mine.text and "blog.example" not in mine.text and len(mine.json()["items"]) == 2
    assert "ferry" not in json.dumps(owner.get("/crew/activity").json()) and "blog.example" not in owner.get("/crew/activity").text


def test_research_goes_through_the_models_of_the_app(whole: Whole, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every call goes by the one door of the runtime, where secrets are covered."""
    owner, reader = whole.owner(), Model()
    seen: list[str] = []

    class Got:
        def __init__(self, text: str) -> None:
            self.text, self.prompt_tokens, self.completion_tokens, self.cost_usd, self.model = text, 10, 5, None, "test"

    async def llm(_model: str, messages: list[dict[str, Any]], **_more: Any) -> Got:
        seen.append(messages[0]["content"][:20])
        return Got(reader(messages[0]["content"], messages[1]["content"], 0).text)

    monkeypatch.setattr(whole.crew.runtime, "_llm", llm)
    job = owner.post("/crew/web/research", json={"question": "How busy is the ferry to North Isle?", "depth": "quick"}).json()["id"]
    until(lambda: owner.get(f"/crew/web/research/{job}").json()["state"] != "running", 30)
    v = owner.get(f"/crew/web/research/{job}").json()
    assert v["state"] == "done", v["why"]
    assert "412,000" in json.dumps(v["report"]) and len(seen) >= 5 and web_research._running == {}
