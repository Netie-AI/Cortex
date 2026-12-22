"""The routes of the Online page, and the page in a real browser. The browser part is skipped where there is no Chromium."""

from __future__ import annotations

import json
import re
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient

from CortexOS.crew import (
    bots,
    companies,
    docs_store,
    signin,
    web_collect,
    web_find,
    web_research,
    web_routes,
    web_store,
)
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.web_store import By
from tests import crew_web_dev as dev
from tests.crew_web_fake import Net, net, seed_record, until, web  # noqa: F401

UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"
ASK = dev.QUESTION


@pytest.fixture()
def client(web: Net, tmp_path: Path) -> Iterator[TestClient]:
    made = dev.ready(web, tmp_path)
    with TestClient(made) as c:
        c.headers[companies.HEADER] = companies.current()
        c.made = made  # type: ignore[attr-defined]
        yield c


def done(c: TestClient, job: str, kind: str = "research") -> dict[str, Any]:
    until(lambda: c.get(f"/crew/web/{kind}/{job}").json()["state"] != "running")
    return c.get(f"/crew/web/{kind}/{job}").json()


def test_from_the_question_to_the_words_and_the_doc(client: TestClient) -> None:
    s = client.get("/crew/web/state").json()
    assert s["search"] == {"ready": True, "name": "your own search server"} and s["model"] is True
    v = client.post("/crew/web/research", json={"question": ASK, "depth": "quick"}).json()
    v = done(client, v["id"])
    note = v["report"]["answer"][0]["notes"][0]
    assert "412,000" in client.get(f"/crew/web/research/{v['id']}/words/{note}").json()["words"]
    doc = client.post(f"/crew/web/research/{v['id']}/doc", json={}).json()["doc"]
    assert client.post(f"/crew/web/research/{v['id']}/doc", json={}).json()["doc"] == doc  # once
    assert "netie:web/" in json.dumps(docs_store.current().get(doc)["blocks"])
    assert client.delete(f"/crew/web/research/{v['id']}").json() == {"gone": True} and client.get(f"/crew/web/research/{v['id']}").status_code == 404
    assert client.get("/crew/web/outs").json()["items"]  # what went out stays on the list


def test_a_second_look_takes_a_claim_out_and_never_puts_one_in(client: TestClient, web: Net) -> None:
    v = done(client, client.post("/crew/web/research", json={"question": ASK, "depth": "quick"}).json()["id"])
    happy = next(x for x in v["notes"] if "happy" in x["claim"])
    assert happy["state"] == "unsure" and "happy" not in json.dumps(v["report"])
    asked = json.loads(next(u for k, _, u in web.model.calls if k == "doubt").split("<web_page>\n")[1].split("\n</web_page>")[0])["notes"]
    assert {n["note"] for n in asked} <= {x["n"] for x in v["notes"] if x["state"] != "out"}  # what the code refused is not up for a vote


def test_only_a_person_on_this_page_lets_something_out(client: TestClient, web: Net) -> None:
    seed_record()
    with pytest.raises(web_find.NeedsYes) as held:
        web_find.search("Northgate news", By("helper:Buying"))
    at = f"/crew/web/asks/{held.value.ask['id']}/answer"
    assert client.post(at, json={"yes": True}).status_code == 403
    assert client.post(at, json={"yes": True}, headers={"sec-fetch-site": "same-site"}).status_code == 403
    assert client.post(at, json={"yes": True}, headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert client.post(at, json={"yes": True}, headers={"sec-fetch-site": "same-origin", companies.HEADER: "another"}).status_code == 409
    assert len(client.get("/crew/web/asks").json()) == 1 and web.queries == []
    assert client.post(at, json={"yes": True}, headers={"sec-fetch-site": "same-origin"}).json()["state"] == "yes"
    assert client.get("/crew/web/asks").json() == []


def test_the_helper_that_asked_hears_the_answer_and_not_the_words(client: TestClient) -> None:
    seed_record()
    crew = client.made.state.crew  # type: ignore[attr-defined]
    room, heard = crew.store.create_space("Buying")["id"], []

    async def on(space: str, text: str, to_agent: Any = None) -> dict[str, Any]:
        heard.append((space, text))
        return {}

    crew.runtime = SimpleNamespace(on_user_message=on, ensure_manager=lambda _s: {"id": "m"})
    with pytest.raises(web_find.NeedsYes) as held:
        web_find.search("Northgate news", By("helper:Buying", room=room))
    client.post(f"/crew/web/asks/{held.value.ask['id']}/answer", json={"yes": False})
    assert heard == [(room, "No, that may not go out. Go on without it.")]
    crew.runtime = None


def test_people_who_signed_in_see_their_own_and_a_viewer_starts_nothing(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    now = {"who": Person("ann", "Ann", "member")}
    monkeypatch.setattr(web_routes, "person", lambda: now["who"])
    monkeypatch.setattr(signin, "enabled", lambda: True)
    v = done(client, client.post("/crew/web/research", json={"question": ASK, "depth": "quick", "only_me": True}).json()["id"])
    open_one = client.post("/crew/web/collect", json={"start": "http://chairs.example/all/", "what": "product, price", "most": 2}).json()["id"]
    done(client, open_one, "collect")
    assert v["private"] and v["who"] == "Ann"
    now["who"] = Person("bob", "Bob", "owner")
    assert client.get("/crew/web/research").json()["items"] == []  # not even an owner
    note = v["notes"][0]["n"]
    page = v["pages"][0]["page"] or v["pages"][1]["page"]
    for path in (f"research/{v['id']}", f"research/{v['id']}/words/{note}", f"pages/{page}"):
        assert client.get("/crew/web/" + path).status_code == 404, path
    for path in ("stop", "go", "doc"):
        assert client.post(f"/crew/web/research/{v['id']}/{path}", json={}).status_code == 404, path
    assert client.delete(f"/crew/web/research/{v['id']}").status_code == 404
    outs = client.get("/crew/web/outs").text
    assert "ferry" not in outs and '"private":true' in outs and client.get("/crew/web/outs?q=ferry").json()["items"] == []
    assert client.get(f"/crew/web/collect/{open_one}").status_code == 200
    now["who"] = Person("cat", "Cat", "viewer")
    assert client.post("/crew/web/research", json={"question": ASK}).status_code == 403 and client.post(f"/crew/web/collect/{open_one}/again", json={}).status_code == 403
    assert client.get(f"/crew/web/collect/{open_one}").status_code == 200


def test_customer_mode_only_and_no_forbidden_words_in_the_addresses(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = [p for p in client.made.openapi()["paths"] if p.startswith("/crew/web")]  # type: ignore[attr-defined]
    assert len(paths) > 15 and not [p for p in paths if "plan" in p or "workflows" in p]
    monkeypatch.setattr(bots, "customer_mode", lambda: False)
    assert client.get("/crew/web/state").status_code == 404
    assert web_find.run_tool("web_search", {"query": "x"}, "Buying", By()).startswith("DENIED")


def test_a_failure_is_one_sentence(client: TestClient) -> None:
    for path, body in (("research", {"question": "x"}), ("research", {"question": ASK, "depth": "endless"}), ("collect", {"start": "http://10.0.0.1/", "what": "a"}), ("collect", {"start": "http://a.example/", "what": ""})):
        got = client.post("/crew/web/" + path, json=body)
        assert got.status_code == 422 and isinstance(got.json()["detail"], str) and "Traceback" not in got.text


HALF = "bad\ud83dword and more"
WRONG = [None, [], {}, [[]], True, -1, 1.5, 7, 1e308, 10**400, HALF, "\x00", "9" * 400]


def _send(c: TestClient, path: str, body: Any) -> Any:
    return c.post("/crew/web/" + path, content=json.dumps(body), headers={"content-type": "application/json"})


@pytest.mark.parametrize("wrong", WRONG, ids=lambda w: str(w)[:12].encode("ascii", "replace").decode())
def test_what_makes_no_sense_gets_a_sentence_and_is_not_kept(client: TestClient, wrong: Any) -> None:
    """Every field of every form, with a wrong kind, a number out of reach and half of an emoji."""
    job = done(client, _send(client, "research", {"question": ASK, "depth": "quick"}).json()["id"])["id"]
    held = web_store.current().ask("search", "x", [], By())["id"]
    forms = [("research", {"question": ASK, "depth": "quick"}, ("question", "depth", "only_me")), ("collect", {"start": "http://chairs.example/all/", "what": "product, price", "most": 1}, ("start", "what", "most", "only_me")), (f"research/{job}/go", {}, ("wrap",)), (f"asks/{held}/answer", {}, ("yes",))]
    for path, body, keys in forms:
        for key in keys:
            got = _send(client, path, {**body, key: wrong})
            assert got.status_code < 500, (path, key, got.text)
            if got.status_code >= 400:
                assert isinstance(got.json()["detail"], str) and got.json()["detail"].endswith("."), (path, key, got.text)
            if wrong == HALF or isinstance(wrong, (list, dict)) and key not in {"depth", "most"} or key == "most" and not (wrong is None or wrong == 7):
                assert got.status_code == 422, (path, key, got.text)
    for path in ("research", "collect", "outs", "asks", "state"):
        assert client.get("/crew/web/" + path).status_code == 200, path
    assert client.get("/crew/web/asks").json()[0]["id"] == held  # a word that is neither yes nor no is no answer
    for run in [*web_collect._running.values(), *web_research._running.values()]:
        run.cut()


@pytest.mark.parametrize("raw", [b"", b"{", b"[1]", b'"x"', b"\xff\xfe", b'{"question": "\xed\xa0\xbd"}', b"[" * 100_000, b'{"most": ' + b"9" * 6000 + b"}", b'{"question": NaN}'])
def test_a_body_that_is_no_form_gets_a_sentence(client: TestClient, raw: bytes) -> None:
    for path in ("research", "collect"):
        got = client.post("/crew/web/" + path, content=raw, headers={"content-type": "application/json"})
        assert got.status_code == 422 and isinstance(got.json()["detail"], str), got.text


@pytest.mark.parametrize("path", ["outs?before={}", "outs?limit={}", "research?limit={}", "research?offset={}", "collect?limit={}", "collect?offset={}", "research/x/words/{}"])
def test_a_wrong_number_in_an_address_gets_a_sentence(client: TestClient, path: str) -> None:
    for wrong in ("9" * 40, "abc", "-1", "1e5", "%ED%A0%BD", "%00", "1.5"):
        got = client.get("/crew/web/" + path.format(wrong))
        assert got.status_code == (404 if path.endswith("words/{}") and wrong == "" else 422) and isinstance(got.json()["detail"], str), (wrong, got.text)
    assert client.get("/crew/web/" + path.format("1")).status_code in {200, 404}


def test_only_for_me_is_never_taken_for_everybody(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(web_routes, "person", lambda: Person("ann", "Ann", "member"))
    monkeypatch.setattr(signin, "enabled", lambda: True)
    assert _send(client, "research", {"question": ASK, "depth": "quick", "only_me": "true"}).status_code == 422
    assert client.get("/crew/web/research").json()["total"] == 0


def test_another_company_has_its_own(client: TestClient, tmp_path: Path) -> None:
    done(client, client.post("/crew/web/research", json={"question": ASK, "depth": "quick"}).json()["id"])
    first = web_store.current()
    web_routes.put(web_routes.prepare(tmp_path / "other"))
    assert client.get("/crew/web/research").json()["total"] == 0 and client.get("/crew/web/outs").json()["items"] == []
    web_routes.put(first)
    assert client.get("/crew/web/research").json()["total"] == 1


def test_the_page_files_are_plain_and_write_no_markup() -> None:
    js = (UI / "co-web.js").read_text(encoding="ascii")
    css = (UI / "co-web.css").read_text(encoding="ascii")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacent|document\.write|\beval\b|new Function", js)
    assert not re.findall(r"#[0-9a-f]{3,8}\b", css)  # colours are those of look.css
    assert set(re.findall(r'"(wb-[\w-]+)', js)) >= {"wb-ask", "wb-paper", "wb-tab"}


# -- in a browser -----------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as pw:
        try:
            own = Path("/opt/pw-browsers/chromium")
            made = pw.chromium.launch(executable_path=str(own) if own.exists() else None, args=["--no-sandbox"])
        except sync.Error as exc:
            pytest.skip(f"no Chromium here: {str(exc)[:80]}")
        yield made
        made.close()


@pytest.fixture()
def at(web: Net, tmp_path: Path) -> Iterator[str]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(dev.ready(web, tmp_path), host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    until(lambda: server.started)
    yield f"http://127.0.0.1:{port}/app"
    server.should_exit = True
    thread.join(5)


def _open(browser: Any, where: str, wide: int = 1366, **more: Any) -> Any:
    page = browser.new_context(viewport={"width": wide, "height": 860}, reduced_motion="reduce", **more).new_page()
    page.wrong = []
    page.on("pageerror", lambda e: page.wrong.append(str(e)))
    page.goto(where)
    return page


def test_a_person_asks_reads_and_opens_the_words(browser: Any, at: str, web: Net) -> None:
    web.slow["news.example/ferry"] = 0.8
    p = _open(browser, at + "#/web")
    p.locator(".wb-q").fill(ASK)
    p.keyboard.press("Enter")
    p.wait_for_selector(".wb-parts li")
    assert p.locator(".wb-parts > li").count() == 3 and p.locator("[data-k=stop]").is_visible()
    p.wait_for_selector(".wb-report")
    claim = p.locator(".wb-c", has_text="An adult pays RM 18")
    claim.focus()
    p.keyboard.press("Enter")
    p.wait_for_selector(".wb-side .wb-paper mark")
    assert "RM 18 for adults" in p.locator(".wb-side mark").inner_text() and claim.get_attribute("aria-expanded") == "true"
    link = p.locator(".wb-side a.btn")
    assert (link.get_attribute("href"), link.get_attribute("rel"), link.get_attribute("referrerpolicy")) == ("http://ferry.example/fares", "noopener noreferrer nofollow", "no-referrer")
    assert "taken out" in p.locator(".wb-report").inner_text().lower() and p.wrong == []
    p.locator("button", has_text="Open in Docs").click()
    p.wait_for_selector('.dx-at[data-kind="web"]')
    p.locator('.dx-at[data-kind="web"]').first.click()
    p.wait_for_selector("dialog[open] .wb-paper mark")
    assert "412,000" in p.locator("dialog[open] mark").inner_text() and "#/docs/" in p.url and p.wrong == []
    p.context.close()


def test_words_from_a_page_are_never_markup(browser: Any, at: str, web: Net) -> None:
    from tests.crew_web_fake import article

    bad = "&lt;img src=x onerror=&quot;window.hit=1&quot;&gt;"
    web.page("news.example/ferry", article(f"Ferry {bad}", f"The North Isle ferry carried 412,000 visitors in 2025, the most since it began {bad}."))
    job = web_research.start(ASK, "quick", By())["id"]
    until(lambda: web_research.view(job, "person")["state"] == "done")
    p = _open(browser, f"{at}#/web/{job}")
    p.wait_for_selector(".wb-report")
    p.locator(".wb-c", has_text="412,000").first.click()
    p.wait_for_selector(".wb-paper mark")
    assert "<img" in p.locator(".wb-paper").first.inner_text() and p.evaluate("window.hit") is None and p.locator(".page--web img").count() == 0
    p.context.close()


def test_the_yes_on_the_page_lets_exactly_that_out(browser: Any, at: str, web: Net) -> None:
    seed_record()
    with pytest.raises(web_find.NeedsYes):
        web_find.search("Northgate news", By("helper:Buying"))
    p = _open(browser, at + "#/web")
    p.wait_for_selector(".wb-ask")
    assert p.locator(".wb-ask mark").first.inner_text() == "Northgate"
    p.locator(".wb-ask button", has_text="Let it out").click()
    until(lambda: not web_store.current().asks("person"))
    web_find.search("Northgate news", By("helper:Buying"))
    assert web.queries == ["Northgate news"] and p.wrong == []
    p.context.close()


def test_a_table_is_collected_stopped_and_downloaded(browser: Any, at: str, web: Net) -> None:
    web.slow["chairs.example/all/4"] = 5
    p = _open(browser, at + "#/web?tab=collect")
    p.locator("[data-k=wbcol]").fill("in stock, width")
    p.locator("[data-k=wburl]").fill("http://chairs.example/all/")
    p.locator(".wb-ask-box .btn--main").click()
    p.wait_for_selector(".wb-tab tbody tr:nth-child(3)")
    assert p.locator(".wb-tab th").all_inner_texts()[1:] == ["Product", "Price", "In stock", "Width"]
    p.locator("[data-k=stop]").click()
    p.wait_for_selector("[data-k=go]")
    assert next(iter(web_collect.listing("person")["items"]))["state"] == "stopped"
    with p.expect_download() as got:
        p.locator("a", has_text="Download").click()
    assert "MYR 120.00" in Path(got.value.path()).read_text(encoding="utf-8") and p.wrong == []
    p.context.close()


@pytest.mark.parametrize("wide", [390, 1366, 1920])
def test_nothing_is_cut_off_at_the_side(browser: Any, at: str, web: Net, wide: int) -> None:
    ids = dev.fill(web, "few")
    p = _open(browser, at + "#/web", wide)
    for where in ("web", "web?tab=collect", "web?tab=out", "web/" + ids["research"], "web/collect/" + ids["table"], "today"):
        p.goto(f"{at}#/{where}")
        time.sleep(0.5)
        out = p.evaluate("[...document.querySelectorAll('#page .page__in *')].filter((e) => e.offsetParent && e.getBoundingClientRect().right > innerWidth + 1 && !e.closest('.scroll')).map((e) => e.className || e.tagName).slice(0, 5)")
        if where.startswith("web") and "/" not in where:
            assert p.locator("#barName").text_content() == "Online"
        assert out == [] and p.evaluate("document.documentElement.scrollWidth <= innerWidth"), (where, out)
        assert not re.search(r"\b(undefined|null|NaN|\[object)", p.locator("#page").inner_text()), where
    assert p.wrong == []
    p.context.close()

