"""The Constructor inside the whole app: who may do what, another website, two companies, a helper, and a restart."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import constructor
from tests.crew_constructor_fake import Company, Knows, trading
from tests.crew_joined import Joined
from tests.crew_netie_fake import SPACE, call


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    constructor.maps.forget()
    made = Joined(tmp_path, monkeypatch)
    made.dms.more = Knows({SPACE: trading()})
    yield made
    made.close()
    constructor.maps.forget()


def test_who_may_look_and_who_may_draw(app: Joined) -> None:
    for who, may in ((app.owner, True), (app.ann, True), (app.vic, False)):
        got = who.get("/crew/constructor?across=3").json()
        assert got["state"] == "told" and got["can_change"] is may and len(got["map"]["cards"]) == 6 and got["here"]["things"]
        assert "ask" not in got["things"][0]
    assert app.vic.post("/crew/constructor/start", json={"thing": "t-order"}).status_code == 403
    assert app.vic.post("/crew/constructor/say", json={"say": "list every order"}).status_code == 403
    stranger = app.client()
    assert stranger.get("/crew/constructor").status_code == 401 and stranger.post("/crew/constructor/start", json={"thing": "t-order"}).status_code == 401
    assert app.ann.get("/co-constructor.js").status_code == 200 and app.ann.get("/co-constructor.css").status_code == 200


def test_another_website_cannot_draw(app: Joined) -> None:
    for bad in ({"sec-fetch-site": "cross-site", "origin": "https://elsewhere.example"}, {"origin": "https://elsewhere.example"}):
        assert app.ann.post("/crew/constructor/start", json={"thing": "t-order"}, headers=bad).status_code == 403
    assert app.ann.post("/crew/constructor/start", content="thing=t-order", headers={"content-type": "text/plain"}).status_code in {400, 415, 422}


def test_it_is_a_part_of_the_customer_app_only(app: Joined, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_AUDIENCE", "operator")
    assert app.owner.get("/crew/constructor").status_code == 404


def test_from_a_press_to_a_kept_routine_and_nobody_sees_a_drawing(app: Joined) -> None:
    made = app.ann.post("/crew/constructor/start", json={"figure": "m-sales", "by": "t-customer", "down": True, "at": "08:00", "days": ["mon"]})
    assert made.status_code == 201, made.text
    flow = made.json()
    assert flow["only_you"] and app.ben.get(f"/crew/flows/{flow['id']}").status_code == 404
    run = app.ann.post(f"/crew/flows/{flow['id']}/try", json={}).json()
    done = app.until(lambda: (r := app.ann.get(f"/crew/flows/runs/{run['id']}").json())["state"] != "going" and r)
    assert done["state"] == "done" and done["result"]["title"] == "Sales for each Customer"
    kept = app.ann.post(f"/crew/flows/{flow['id']}/keep", json={"tick": flow["tick"]}).json()
    assert kept["routine"]["on"] and app.ben.get(f"/crew/flows/{flow['id']}").json()["name"] == "Sales for each Customer"


def test_wrong_things_in_the_request(app: Joined) -> None:
    for body in ({}, {"thing": ""}, {"thing": ["t-order"]}, {"thing": {"a": 1}}, {"thing": 5}, {"figure": "m-sales", "by": ["x"]}, {"thing": "t-order", "beside": "t-item"}, {"thing": "t-order", "at": "25:99"}, {"thing": "x" * 9000}):
        got = app.ann.post("/crew/constructor/start", json=body)
        assert got.status_code == 422 and isinstance(got.json()["detail"], str | dict), (body, got.text)
    for body in ({}, {"say": 5}, {"say": " "}, {"say": None}):
        assert app.ann.post("/crew/constructor/say", json=body).status_code == 422
    assert app.ann.get("/crew/constructor?across=-5&focus=" + "x" * 5000).status_code == 200


def test_words_go_to_the_rules_when_the_model_says_nothing_useful(app: Joined) -> None:
    got = app.ann.post("/crew/constructor/say", json={"say": "Show me sales for each customer"})
    assert got.status_code == 201 and got.json()["steps"][0]["with"]["by"] == "t-customer"
    no = app.ann.post("/crew/constructor/say", json={"say": "list the suppliers"})
    assert no.status_code == 422 and 'Nobody has confirmed "Supplier"' in str(no.json()["detail"])


def test_a_helper_draws_on_the_map_and_cannot_run_it(app: Joined) -> None:
    space = app.private(app.ann)
    app.say(app.ann, space, "draw it", call("flow_make", say="Show me stock on hand for each item"), "I drew it.")
    drawn = app.ann.get(f"/crew/flows/in/{space}").json()["items"]
    assert drawn and drawn[0]["steps"][0]["with"]["measure"] == "m-stock" and drawn[0]["run"] is None and not drawn[0]["kept"]


def test_twenty_at_once_ask_dms_once(app: Joined) -> None:
    constructor.maps.forget()
    knows: Any = app.dms.more
    knows.reads.clear()
    got: list[int] = []
    many = [threading.Thread(target=lambda: got.append(app.ann.get("/crew/constructor").status_code)) for _ in range(20)]
    for t in many:
        t.start()
    for t in many:
        t.join()
    assert got == [200] * 20 and knows.reads.count("/v1/ontology/review") == 1


def test_another_company_has_another_map(app: Joined, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew.company_app import open_company

    monkeypatch.setenv("CREW_MANY_COMPANIES", "1")
    theirs = Company()
    theirs.thing("t-ship", "Ship", "id", 4)
    app.dms.more.companies["second_company"] = theirs  # type: ignore[attr-defined]
    flow = app.owner.post("/crew/constructor/start", json={"thing": "t-order"}).json()
    open_company(app.crew, "second_company", chosen=True)
    there = {"x-netie-company": "second_company"}
    got = app.owner.get("/crew/constructor", headers=there).json()
    assert [t["name"] for t in got["things"]] == ["Ship"] and app.owner.get(f"/crew/flows/{flow['id']}", headers=there).status_code == 404
    assert app.owner.post("/crew/constructor/start", json={"thing": "t-order"}).status_code == 409  # a page left open from the first company
    open_company(app.crew, SPACE, chosen=True)
    assert app.owner.get(f"/crew/flows/{flow['id']}").status_code == 200
