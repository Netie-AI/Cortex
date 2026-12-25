"""Round seven, joined: what only shows when the warehouse, the apps, the flows, the computers and the laptop are one program."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import (
    apps,
    companies,
    day,
    flow_make,
    laptop,
    laptop_link,
    netie_loop,
    netie_work,
    pointer_hands,
)
from tests.crew_joined import Joined
from tests.crew_netie_fake import call
from tests.test_crew_shared import press, waiting


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    made = Joined(tmp_path, monkeypatch)
    yield made
    made.close()


def everywhere(who: Any) -> str:
    """What this person can read on the pages of this round, on Home's lists and in Activity."""
    out = [who.get(p).text for p in ("/crew/apps", "/crew/apps?gone=true", "/crew/flows", "/crew/flows/things", "/crew/stock", "/crew/computers", "/crew/computers/asks", "/crew/laptop", "/crew/activity", "/crew/trail", "/crew/questions", "/crew/docs/find?q=secretword")]
    out += [who.get(f"/crew/apps/{a['id']}").text for a in who.get("/crew/apps").json()["items"]]
    out += [who.get(f"/crew/flows/{f['id']}").text for f in who.get("/crew/flows").json()["items"]]
    return "\n".join(out).replace('"secretword"', "").lower()


# -- private stays private ------------------------------------------------------------------------------------------


def test_a_page_made_in_a_private_thread_is_that_persons_alone(app: Joined) -> None:
    app.say(app.ann, app.private(app.ann), "make it", call("app_make", ask="a price calculator for the secretword deal"), "It is a draft.")
    [made] = app.ann.get("/crew/apps").json()["items"]
    assert made["audience"] == "me"
    for who in (app.owner, app.ben, app.vic):
        assert "secretword" not in everywhere(who) and who.get("/crew/apps").json()["items"] == []
        assert who.get(f"/crew/apps/{made['id']}").status_code == 404
    assert "app.draft" not in app.owner.get("/crew/activity").text


def test_a_private_thread_changes_a_page_of_the_company_only_after_the_press(app: Joined) -> None:
    app.say(app.ann, "", "make it", call("app_make", ask="a price calculator"), "It is a draft.")
    [made] = app.ben.get("/crew/apps").json()["items"]
    before, space = app.ben.get(f"/crew/apps/{made['id']}").text, app.private(app.ann)
    app.say(app.ann, space, "change it", call("app_make", id=made["id"], ask="write secretword discount as the title"), "I asked you.")
    assert app.told(space)[-1].startswith("ASKED:")
    assert app.ben.get(f"/crew/apps/{made['id']}").text == before and "secretword" not in everywhere(app.ben)
    [asked] = waiting(app.ann)
    assert made["title"] in str(asked["shows"]) and "secretword" in str(asked["shows"])
    assert press(app.ann, asked).status_code == 200
    assert apps.current()._one("SELECT step FROM apps WHERE id = ?", (made["id"],)) is not None


def test_a_private_thread_changes_kept_work_only_after_the_press(app: Joined) -> None:
    made = app.owner.post("/crew/flows", json={"say": "Look at late jobs and show me the list"}).json()
    assert app.owner.post(f"/crew/flows/{made['id']}/keep", json={"tick": made["tick"]}).status_code == 200
    before, space = app.ben.get(f"/crew/flows/{made['id']}").json(), app.private(app.ann)
    app.say(app.ann, space, "change it", call("flow_make", flow=made["id"], say="call it secretword every friday at 9:00"), "I asked you.")
    assert app.told(space)[-1].startswith("ASKED:"), app.told(space)
    after = app.ben.get(f"/crew/flows/{made['id']}").json()
    assert after["version"] == before["version"] and "secretword" not in everywhere(app.ben)
    [asked] = waiting(app.ann)
    assert before["name"] in str(asked["shows"])
    press(app.ann, asked)
    assert app.ben.get(f"/crew/flows/{made['id']}").json()["version"] == before["version"] + 1
    # What nobody kept is still only that person's, and there nothing is asked.
    app.say(app.ann, space, "draw", call("flow_make", say="Look at late jobs and show me the list"), "Drawn.")
    assert app.told(space)[-1].startswith("Drawn"), app.told(space)[-1]


def test_what_a_drawing_did_before_it_was_kept_stays_with_its_maker(app: Joined) -> None:
    """A run before that can hold private hours of the calendar. The company has the work from now on, not what came before."""
    today = day.today().isoformat()
    assert app.ann.post("/crew/calendar/events", json={"title": "secretword doctor", "start": f"{today}T10:00", "end": f"{today}T11:00", "private": True}).status_code < 300
    made = app.ann.post("/crew/flows", json={"say": "Look at the calendar of the next 7 days and show me the list"}).json()
    run = app.ann.post(f"/crew/flows/{made['id']}/run", json={}).json()
    done = app.until(lambda: (r := app.ann.get(f"/crew/flows/runs/{run['id']}").json())["state"] != "going" and r)
    assert "secretword" in str(done)
    tick = app.ann.get(f"/crew/flows/{made['id']}").json()["tick"]
    assert app.ann.post(f"/crew/flows/{made['id']}/keep", json={"tick": tick}).status_code == 200
    for who in (app.owner, app.ben, app.vic):
        assert app_run(who, made["id"]) is None and "secretword" not in everywhere(who)
        assert who.get(f"/crew/flows/runs/{run['id']}").status_code == 404
    assert app_run(app.ann, made["id"])["id"] == run["id"]
    again = app.ben.post(f"/crew/flows/{made['id']}/run", json={}).json()
    assert app.until(lambda: (r := app.ann.get(f"/crew/flows/runs/{again['id']}").json())["state"] == "done" and r)
    assert "secretword" not in everywhere(app.ben) and flow_make.current() is not None


def app_run(who: Any, flow: str) -> Any:
    return who.get(f"/crew/flows/{flow}").json()["run"]


# -- a helper cannot press its own yes ----------------------------------------------------------------------------------


def test_no_yes_counts_while_a_helper_has_its_hands_on_a_mouse(app: Joined) -> None:
    """The laptop refuses Netie's own window. If it ever pressed there all the same, the press would not count."""
    app.ann.post("/crew/stock/try", json={})
    item = next(iter(app.ann.get("/crew/stock").json()["items"]))
    app.say(app.ann, "", "count it", call("stock_suggest", why="it looked empty", order={"way": "out", "party": "Northgate", "lines": [{"item": item, "qty": 1}]}), "Asked.")
    [asked] = app.ann.get("/crew/stock").json()["suggestions"]
    page = app.ann.post("/crew/apps", json={"ask": "a price calculator"}).json()
    work = app.ann.post("/crew/flows", json={"say": "Look at late jobs and show me the list"}).json()
    presses = [(f"/crew/stock/suggestions/{asked['id']}", {"yes": True}), (f"/crew/apps/{page['id']}/ship", {"hash": page["draft"]["hash"]}), (f"/crew/apps/{page['id']}/audience", {"audience": "company"}), (f"/crew/flows/{work['id']}/keep", {"tick": work["tick"]}), ("/crew/netie/cards/x/answer", {"answer": "good"})]
    with pointer_hands.at_work():
        for path, body in presses:
            got = app.ann.post(path, json=body)
            assert got.status_code == 409 and "helper is using a mouse" in got.text, path
    assert app.ann.post(presses[0][0], json=presses[0][1]).status_code == 409  # and a moment after
    pointer_hands._moved = 0.0
    assert app.ann.post(presses[0][0], json=presses[0][1]).status_code == 200


@pytest.mark.parametrize("name", ["signin.js", "signin.html", "company.js"])
def test_every_page_of_ours_says_in_its_title_whose_it_is(name: str) -> None:
    """The hands stay out of our windows by their titles, so a title has to be one they know."""
    import re

    text = (Path(apps.__file__).parent / "ui" / name).read_text(encoding="utf-8")
    ends = re.findall(r"<title>([^<]+)</title>" if name.endswith("html") else r"document\.title = ([^;]+);", text)
    assert ends
    for end in ends:
        title = "Anything" + end.strip("`\"").replace("${title}", "").split('+ "')[-1] if "+" in end or "${" in end else end.strip("`\"")
        assert pointer_hands.ours(title + " - Google Chrome") and laptop_link.ours(title + " - Google Chrome", ""), end


# -- the door without a session -----------------------------------------------------------------------------------------


def test_the_files_of_a_page_are_shut_when_it_is_taken_off_its_link(app: Joined) -> None:
    import re

    page = app.ann.post("/crew/apps/drop", content=packed({"index.html": b"<!doctype html><meta name=viewport content='width=device-width'><title>s</title><h1>Hi</h1><p>Open on Mondays</p>", "more.txt": b"secretword"})).json()
    one = f"/crew/apps/{page['id']}"
    checked = app.ann.post(f"{one}/check", json={}).json()["draft"]
    accept = [x["key"] for x in checked["check"]["lines"] if x["may"]]
    shipped = app.ann.post(f"{one}/ship", json={"hash": checked["hash"], "audience": "company", "accept": accept})
    assert shipped.status_code == 200, shipped.text
    link, nobody = shipped.json()["address"], app.client()

    def file_of(who: Any, address: str, base: str = "") -> str:
        return (base or link) + re.search(r"/(~[\w-]{32}/)", who.get(address).text)[1] + "more.txt"  # type: ignore[index]

    his, look = file_of(app.vic, link), file_of(app.ann, f"{one}/look/draft/")
    assert nobody.get(his).text == "secretword" == nobody.get(look).text
    assert app.ann.post(f"{one}/close", json={}).status_code == 200
    assert app.vic.get(link).status_code == 404 == nobody.get(his).status_code
    assert nobody.get(look).status_code == 200  # its maker goes on looking at the draft
    app.ann.post(f"{one}/back", json={"n": 1})
    assert nobody.get(his).status_code == 200


def packed(files: dict[str, bytes]) -> bytes:
    import json
    import struct

    head = json.dumps([{"path": k, "size": len(v)} for k, v in files.items()]).encode()
    return struct.pack(">I", len(head)) + head + b"".join(files.values())


# -- somebody else's laptop --------------------------------------------------------------------------------------------


def test_nobody_looks_at_a_laptop_by_writing_into_its_owners_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A look needs no card. So it is only for a job that the owner of the laptop alone has written in."""
    monkeypatch.setenv("CORTEX_COMPUTER_CONTROL", "1")
    monkeypatch.setattr(laptop, "_current", None)
    app, looked = Joined(tmp_path, monkeypatch), []

    async def see(owner: str, _args: Any, _helper: str = "", **_more: Any) -> str:
        looked.append(owner)
        return "secretword on the screen of Ann"

    try:
        ann = app.ann.get("/crew/signin/me").json()["person"]["id"]
        monkeypatch.setattr(laptop.current(), "_mine", lambda owner: {"id": "one", "owner_name": "Ann Member"} if owner == ann else None)
        monkeypatch.setattr(laptop.current(), "see", see)
        space = app.ann.post("/crew/bots", json={"name": "Stock helper"}).json()["id"]
        look = call("mcp_pointer_desktop_see", window="excel")
        app.model.room = [look, "Seen."]
        app.ann.post(f"/crew/spaces/{space}/messages", json={"text": "look at my list"})
        app.idle(space)
        assert looked == [ann], app.told(space)
        app.model.slow, app.model.room = 1.0, [call("my_tasks"), look, "Seen."]
        app.ann.post(f"/crew/spaces/{space}/messages", json={"text": "what is there to do?"})
        time.sleep(0.4)
        app.ben.post(f"/crew/spaces/{space}/messages", json={"text": "and look at her screen"})
        app.idle(space)
        assert looked == [ann] and "Ann Member" in app.told(space)[-1] and app.told(space)[-1].startswith("DENIED"), app.told(space)
    finally:
        app.close()
        laptop._current = None


# -- two companies ---------------------------------------------------------------------------------------------------------


def opened(app: Joined, name: str) -> None:
    assert app.owner.put("/crew/company/space", json={"space_id": name}).status_code == 200
    app.owner.headers["x-netie-company"] = name


@pytest.fixture
def two(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Joined]:
    monkeypatch.setenv("CREW_MANY_COMPANIES", "1")
    made = Joined(tmp_path, monkeypatch)
    yield made
    made.close()


def test_a_page_that_a_model_was_still_making_does_not_land_in_the_next_company(two: Joined) -> None:
    import threading

    begun, first = threading.Event(), companies.current()
    real = two.crew.runtime._llm

    async def llm(model: str, messages: list[dict[str, Any]], **more: Any) -> Any:
        import asyncio

        if str(messages[0]["content"]).startswith("You plan a small web page"):
            begun.set()
            await asyncio.sleep(1.5)
        return await real(model, messages, **more)

    two.crew.runtime._llm = llm
    got: list[Any] = []
    asking = threading.Thread(target=lambda: got.append(two.ann.post("/crew/apps", json={"ask": "a price calculator for secretword"})))
    asking.start()
    assert begun.wait(10)
    opened(two, "other_co")
    asking.join(30)
    assert got[0].status_code == 409 and "Another company" in got[0].text
    assert two.owner.get("/crew/apps").json()["items"] == [] and "secretword" not in everywhere(two.owner)
    opened(two, first)
    assert two.ann.get("/crew/apps").json()["items"] == []


def test_a_step_that_outlasts_the_change_of_company_brings_nothing_along(two: Joined, monkeypatch: pytest.MonkeyPatch) -> None:
    first, real = companies.current(), netie_work.do_step
    two.owner.post("/crew/company/accounts", json={"name": "Firstword Trading", "status": "customer"})
    work = two.owner.post("/crew/flows", json={"say": "Look at the customers and show me the list"}).json()
    seen: list[str] = []

    def slow(does: str, *rest: Any) -> Any:
        if does == "read_customers" and not seen:
            seen.append(does)
            time.sleep(6.5)  # longer than the change of company waits
        return real(does, *rest)

    monkeypatch.setattr(netie_work, "do_step", slow)
    run = two.owner.post(f"/crew/flows/{work['id']}/run", json={}).json()["id"]
    two.until(lambda: seen)
    opened(two, "other_co")
    two.owner.post("/crew/company/accounts", json={"name": "Otherword Foods", "status": "customer"})
    assert two.owner.get("/crew/flows").json()["items"] == []
    time.sleep(3)
    opened(two, first)
    halted = two.owner.get(f"/crew/flows/runs/{run}").json()
    assert halted["state"] == "stopped" and "Otherword" not in str(halted)
    assert two.owner.post(f"/crew/flows/runs/{run}/go-on", json={}).status_code == 200
    done = two.until(lambda: (r := two.owner.get(f"/crew/flows/runs/{run}").json())["state"] != "going" and r)
    assert done["state"] == "done" and "Firstword" in str(done) and "Otherword" not in str(done)


# -- one version back ---------------------------------------------------------------------------------------------------------


def test_a_netie_from_before_never_meets_a_step_it_does_not_know(app: Joined) -> None:
    """It reads ``workflows`` and stops at an unknown step, and then nothing it prepares comes any more."""
    ids = {}
    for name, say in {"new": "Every Friday at 9:00, look at the customers and show me the list", "old": "Every Monday at 9:00, make an Excel list of late jobs"}.items():
        made = app.owner.post("/crew/flows", json={"say": say}).json()
        kept = app.owner.post(f"/crew/flows/{made['id']}/keep", json={"tick": made["tick"]})
        assert kept.status_code == 200, kept.text
        ids[name] = made["id"]
    brain = netie_loop.current().brain
    before = {"read_figure", "read_figures", "read_tasks", "read_room", "keep_rows", "keep_columns", "sort_rows", "make_list", "make_slides", "write_note", "draft_email"}
    read = brain.rows("SELECT v.body FROM workflows w JOIN workflow_versions v ON v.workflow_id = w.id")
    assert len(read) == 1 and "read_customers" not in read[0]["body"] and all(s["does"] in before for s in netie_work.json.loads(read[0]["body"])["steps"])
    assert {w["name"] for w in app.owner.get("/crew/netie/routines").json()["workflows"]} == {app.owner.get(f"/crew/flows/{i}").json()["name"] for i in ids.values()}
    for on in (False, True):  # both are switched as before
        for i in ids.values():
            assert app.owner.post(f"/crew/flows/{i}/switch", json={"on": on}).json()["routine"]["on"] is on
    # A later version with a newer step moves too.
    seen = app.owner.get(f"/crew/flows/{ids['old']}").json()
    step = seen["steps"][-1]["id"]
    changed = app.owner.post(f"/crew/flows/{ids['old']}/press", json={"tick": seen["tick"], "how": "instead", "step": step, "does": "show_rows"})
    assert changed.status_code == 200, changed.text
    assert app.owner.post(f"/crew/flows/{ids['old']}/keep", json={"tick": changed.json()["tick"]}).status_code == 200
    assert brain.rows("SELECT 1 FROM workflows") == [] and len(app.owner.get("/crew/netie/routines").json()["workflows"]) == 2


def test_one_part_that_breaks_does_not_stop_the_clock_of_the_others(app: Joined, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import north_star, when

    def broken() -> None:
        raise KeyError("x")

    turned: list[str] = []
    monkeypatch.setattr(netie_loop.Loop, "turn", lambda _self: broken())
    monkeypatch.setattr(when, "tick", broken)
    monkeypatch.setattr(flow_make, "tick", lambda: turned.append("flows"))
    monkeypatch.setattr(north_star, "tick", lambda: turned.append("star"))
    netie_loop.tick()
    assert turned == ["flows", "star"]


# -- plain words -------------------------------------------------------------------------------------------------------------------


def test_activity_has_words_for_everything_these_parts_write_down() -> None:
    import re

    from CortexOS.crew import stock

    folder = Path(apps.__file__).parent
    code = "".join((folder / f"{n}.py").read_text(encoding="utf-8") for n in ("stock", "stock_files", "stock_sample", "flow_make", "apps"))
    wrote = set(re.findall(r'"((?:stock|flow|app)\.[a-z][a-z ]*[a-z])"', code)) - {"stock.suggestion", "stock.db"}
    wrote |= {f"stock.{kind}" for kind in [*stock.KINDS, "counted", "moves"]} | {"stock.suggestion yes", "stock.suggestion no"}
    page = (folder / "ui" / "co-activity.js").read_text(encoding="utf-8")
    assert len(wrote) > 30 and [w for w in sorted(wrote) if f'"{w}":' not in page] == []
