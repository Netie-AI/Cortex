"""What a helper of a job wants from a person goes with the job, in every part of the app where it can ask, and a yes that comes in the same
moment starts nothing any more. While the job runs, the question whether something may go out to the internet stands on the job itself."""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import (
    companies,
    computers,
    jobs,
    jobs_asks,
    laptop,
    trail,
    web_find,
    web_read,
    web_research,
    web_store,
)
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.web_store import By
from tests.crew_jobs_model import Hold, Shop, asks_first, one, step, text_of
from tests.crew_team_fake import call
from tests.crew_web_fake import (  # noqa: F401 - ``net`` is a fixture
    SEARCH,
    Model,
    Net,
    article,
    ferry,
    net,
    until,
)
from tests.test_crew_computers import TOKEN, Stand
from tests.test_crew_jobs_restart import HOW, cut

pytest_plugins = ["tests.test_crew.conftest"]
SAVED = call("ws_write", path="a.md", content="# A\n\nAll of it.\n")
POTS = "http://pots.example/list?size=40"  # an address that a helper put together, with something in it that could carry a word away
READ = call("web_read", url=POTS)
ME = Person("person", "person")


@pytest.fixture()
def shop(tmp_path: Path, crew_env: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[Shop]:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    for name in ("CREW_JOB_TOKENS", "CREW_ROUTINES", "CREW_DMS_SPACE", "CREW_MANY_COMPANIES"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "token").write_text(TOKEN + "\n")
    box = Stand()  # a computer for helpers that is none
    monkeypatch.setenv(computers.LIST_ENV, f"Box 1=http://127.0.0.1:{box.port}")
    monkeypatch.setenv(computers.TOKEN_ENV, str(tmp_path / "token"))
    monkeypatch.setattr(computers, "_CURRENT", None)
    here = Shop(tmp_path / "shop")
    here.box = box  # type: ignore[attr-defined]
    yield here
    here.close()
    box.close()


def begin(shop: Shop, *ann: Any, anew: list[Any] | None = None) -> dict[str, Any]:
    """A job of two steps side by side: Ann, who does this, and ``anew`` when she is asked again, and Ben, who works until he is let go."""
    shop.model.plans = [{"title": "Two", "steps": [step("a", "Look at the pots", "Ann", "a.md", "Write it."), step("b", "Wait", "Ben", "b.md", "Write it.")]}]
    shop.model.turns = {"Ann": [list(ann), *([anew] if anew else [])], "Ben": [[shop.ben, call("ws_write", path="b.md", content="# B\n\nAll.\n"), "B is there."]]}  # type: ignore[attr-defined]
    return shop.start(shop.make("What do pots cost?", room=""))


@pytest.fixture(autouse=True)
def ben(shop: Shop) -> Iterator[Hold]:
    shop.ben = Hold(call("ws_ls"))  # type: ignore[attr-defined]
    yield shop.ben  # type: ignore[attr-defined]
    shop.ben.go()  # type: ignore[attr-defined]


def works(shop: Shop, job: dict[str, Any], name: str) -> bool:
    return any(shop.crew.runtime.is_running(a["id"]) for a in shop.crew.store.list_agents(job["room"]) if a["name"] == name)


def now(shop: Shop, *do: Callable[[], Any]) -> None:
    """Done by the server in one go, with nothing in between."""
    shop.http.portal.call(lambda: [x() for x in do])


# -- may this go out ------------------------------------------------------------------------------------------------


def test_whether_it_may_go_out_stands_on_the_job_and_a_yes_lets_the_helper_go_on_where_it_was(shop: Shop, net: Net) -> None:  # noqa: F811
    net.page("pots.example/list?size=40", article("Pots", "A 40 litre stock pot costs RM 289 at this shop."))
    job = begin(shop, READ, SAVED, "It is written.")
    ask = shop.until(job["id"], lambda j: bool(j["asks"]))["asks"][0]
    assert (ask["kind"], ask["step"], ask["card"]["title"]) == ("approval", "a", "Ann wants to open this address on the internet") and net.asked == []
    assert ask["card"]["shows"] == [{"label": "Address", "text": POTS}, {"label": "Why", "text": "It is long and nobody typed it, so it could carry something away."}]
    assert (ask["card"]["yes"], ask["card"]["no"], ask["card"]["always"]) == ("Let it out", "Keep it here", None)
    assert shop.http.get("/crew/web/asks").json() == []  # it is asked in one place
    assert shop.http.post(f"/crew/confirms/{ask['card']['id']}", json={"approved": True}).status_code == 200
    shop.ben.go()  # type: ignore[attr-defined]
    done = shop.until(job["id"], "ready")
    assert "RM 289" in text_of(shop.model.said_to("Ann")[1]) and one(done, "a")["state"] == "done" and len(net.paths("pots.example")) >= 1
    assert [d["text"] for d in one(done, "a")["did"]] == ["Reading pots.example", "Writing a.md"]


def test_in_a_chat_it_stands_on_the_page_online_and_the_helper_of_that_chat_hears_the_answer(shop: Shop, net: Net) -> None:  # noqa: F811
    """Nothing is different there, but that the answer finds its way to the chat of every helper, and not only to Netie's."""
    net.page("pots.example/list?size=40", article("Pots", "A 40 litre stock pot costs RM 289 at this shop."))
    shop.model.lead = [READ, "I asked whether that may go out.", READ, "A pot costs RM 289."]
    assert shop.http.post(f"/crew/spaces/{shop.chat}/messages", json={"text": "What does a pot cost there?"}).status_code == 200
    [ask] = until(lambda: shop.http.get("/crew/web/asks").json())
    said = lambda words: any(words in str(m["content"]) for m in shop.crew.store.list_messages(shop.chat))  # noqa: E731
    until(lambda: said("I asked whether") and not shop.crew.runtime._space_run.get(shop.chat))
    res = shop.http.post(f"/crew/web/asks/{ask['id']}/answer", json={"yes": True}, headers={"origin": "http://testserver", "sec-fetch-site": "same-origin", companies.HEADER: companies.current()})
    assert res.status_code == 200 and res.json()["room"] == shop.chat, res.text
    until(lambda: said("A pot costs RM 289."))
    assert said("Yes, that may go out.") and net.paths("pots.example") == ["robots.txt", "list?size=40"]


def test_a_no_is_told_and_nothing_goes_out(shop: Shop, net: Net) -> None:  # noqa: F811
    job = begin(shop, READ, SAVED, "It is written without the page.")
    ask = shop.until(job["id"], lambda j: bool(j["asks"]))["asks"][0]
    assert shop.http.post(f"/crew/confirms/{ask['card']['id']}", json={"approved": False}).status_code == 200
    shop.until(job["id"], lambda j: one(j, "a")["state"] == "done")
    assert "DENIED: the person said no" in text_of(shop.model.said_to("Ann")[1]) and net.asked == []


# -- everything that can be left behind ----------------------------------------------------------------------------------


def question(shop: Shop, room: str) -> Callable[[], bool]:
    row = shop.jobs.questions.ask(room, "Ann", {"question": "Which one?", "options": [{"label": "This"}, {"label": "That"}]})
    return lambda: shop.jobs.questions.get(row["id"])["state"] == "open"


def approval(shop: Shop, room: str) -> Callable[[], bool]:
    store = shop.crew.store
    row = store.create_confirm(room, run_id=None, agent_id=store.get_agent_by_name(room, "Ann")["id"], tool="web_fetch", args={"url": "https://x.example/"})
    return lambda: store.get_confirm(row["id"])["status"] == "pending"


def going_out(shop: Shop, room: str) -> Callable[[], bool]:
    """On the Online page, from a helper that asked before this version or in some other way."""
    store, by = web_store.current(), By("helper:Ann", "", room)
    ask = store.ask("page", POTS, [{"kind": "long", "text": POTS}], by)
    return lambda: store.one_ask(ask["id"], "person")["state"] == "open"


def said_yes(shop: Shop, room: str) -> Callable[[], bool]:
    """A yes that nobody has used yet."""
    store, by = web_store.current(), By("helper:Ann", "", room)
    store.answer(store.ask("page", POTS, [{"kind": "long", "text": POTS}], by)["id"], "person", True, "person")
    with_ = lambda sql: sqlite3.connect(store.path).execute(sql, (room,)).fetchone()[0]  # noqa: E731
    return lambda: with_("SELECT COUNT(*) FROM asks WHERE room = ? AND state = 'yes'") == 1


def research(shop: Shop, room: str) -> Callable[[], bool]:
    """It runs by itself, and waits for a yes of its own."""
    store, by = web_store.current(), By("helper:Ann", "", room)
    job = store.new_job("research", "Pots", by, {"why": ""}, state=web_store.NEEDS_YOU)
    ask = store.ask("research", "pot prices Harbour Lane", [{"kind": "customer", "text": "Harbour Lane"}], by, job)
    return lambda: store.job(job)["state"] == web_store.NEEDS_YOU or store.one_ask(ask["id"], "person")["state"] == "open"


def own_computer(shop: Shop, room: str) -> Callable[[], bool]:
    book = computers.current()
    with book.db() as db:
        job = db.execute("INSERT INTO jobs (box, company, space, who, owner, began, seen) VALUES ('box-1', ?, ?, 'Ann', '', ?, ?)", (companies.current(), room, time.time(), time.time())).lastrowid
        db.execute("INSERT INTO asks (id, job, box, hold, digest, at, shows) VALUES ('ask1', ?, 'box-1', 'h1', 'd', ?, '{}')", (job, time.time()))
        db.execute("INSERT INTO asks (id, job, box, hold, digest, at, shows, state) VALUES ('ask2', ?, 'box-1', 'h2', 'd', ?, '{}', 'held')", (job, time.time()))
        db.execute("INSERT INTO line VALUES (?, ?, 'Ann', '', ?, ?)", (companies.current(), room, time.time(), time.time()))
    return lambda: bool(book.asks() or book.asks(state="held") or book.job_of(room) or book.rows("SELECT * FROM line WHERE space = ?", room))


def laptop_yes(shop: Shop, room: str) -> Callable[[], bool]:
    """It counts for two minutes, for exactly these steps."""
    store, laptops = shop.crew.store, laptop.current()
    row = store.create_confirm(room, run_id=None, agent_id=store.get_agent_by_name(room, "Ann")["id"], tool="pointer.desktop_do", args={"plain": ["Open Notepad"]})
    store.decide_confirm(row["id"], True)
    with laptops._db(write=True) as db:
        db.execute("INSERT INTO yeses (id, laptop, who, who_name, helper, hash, at) VALUES (?, 'l1', 'person', 'person', 'Two', 'h', ?)", (row["id"], time.time()))
    return lambda: bool(sqlite3.connect(laptops.path).execute("SELECT COUNT(*) FROM yeses WHERE id = ?", (row["id"],)).fetchone()[0])


def campaign(shop: Shop, room: str) -> Callable[[], bool]:
    trails = trail.current()
    made = trails.open("campaign", "Pots for all", "Ann", [("message", "Pick the message", "crew"), ("slides", "Make the slides", "deck")], room=room)
    trails.move(made, "message", "needs_you")
    return lambda: trails.get(made)["state"] == "needs_you"


KINDS = [question, approval, going_out, said_yes, research, own_computer, laptop_yes, campaign]
WAYS = {
    "the job is stopped": lambda shop, job: shop.post(f"/{job['id']}/stop"),
    "the step is stopped": lambda shop, job: shop.post(f"/{job['id']}/steps/a/stop"),
    "its source is made again": lambda shop, job: shop.http.portal.call(shop.jobs._drop, job["id"], shop.jobs.db.step(job["id"], "a")),
}


@pytest.mark.parametrize("kind", KINDS, ids=lambda k: k.__name__)
def test_whatever_it_still_asks_goes_with_the_job_or_the_step(shop: Shop, kind: Callable[..., Callable[[], bool]]) -> None:
    for way, stop in WAYS.items():
        hold = Hold(call("ws_ls"))
        shop.ben = Hold(call("ws_ls"))  # type: ignore[attr-defined]
        job = begin(shop, hold, SAVED, "It is written.")
        assert hold.reached.wait(15) and shop.ben.reached.wait(15)  # type: ignore[attr-defined]
        elsewhere = shop.crew.store.create_space("Another chat")["id"]
        shop.crew.store.upsert_agent(elsewhere, "Ann")
        other = kind(shop, elsewhere) if kind is not own_computer else lambda: True  # there is only the one computer
        still = kind(shop, job["room"])
        assert still(), "the test itself is wrong"
        stop(shop, job)
        assert not still(), f"{kind.__name__} is still there although {way}"
        assert other(), "it is somebody else's"
        assert shop.get(job["id"])["asks"] == []
        until(lambda job=job: not works(shop, job, "Ann"), 5)
        hold.go()
        shop.ben.go()  # type: ignore[attr-defined]
        if shop.get(job["id"])["can"]["stop"]:
            shop.post(f"/{job['id']}/stop")
        if kind is own_computer:
            with computers.current().db() as db:
                db.execute("DELETE FROM asks")


def test_one_part_that_breaks_does_not_keep_the_others_open(shop: Shop, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    hold = Hold(call("ws_ls"))
    job = begin(shop, hold, SAVED, "It is written.")
    assert hold.reached.wait(15)
    still = [kind(shop, job["room"]) for kind in (question, approval, going_out, own_computer, campaign)]
    missing = laptop.LaptopError("My laptop is not set up in this copy of Netie.", 503)

    def breaks(exc: Exception) -> Callable[..., Any]:
        def raises(*_a: Any, **_k: Any) -> Any:
            raise exc

        return raises

    monkeypatch.setattr(laptop, "current", breaks(missing))
    monkeypatch.setattr(web_store.Store, "take_back", breaks(sqlite3.OperationalError("disk I/O error")))
    shop.post(f"/{job['id']}/stop")
    assert [x() for x in still] == [False, False, True, False, False]
    said = [r.getMessage() for r in caplog.records if "taken back" in r.getMessage()]
    assert said and set(said) == {"jobs: what a helper asked could not be taken back everywhere (online)"}  # a part that is not here is no news


def test_what_another_helper_of_the_job_asks_stays_when_one_step_is_stopped(shop: Shop) -> None:
    hold = Hold(call("ws_ls"))
    job = begin(shop, hold, SAVED, "It is written.")
    assert hold.reached.wait(15) and shop.ben.reached.wait(15)  # type: ignore[attr-defined]
    row = shop.jobs.questions.ask(job["room"], "Ben", {"question": "Which one?", "options": [{"label": "This"}, {"label": "That"}]})
    shop.post(f"/{job['id']}/steps/a/stop")
    assert shop.jobs.questions.get(row["id"])["state"] == "open"
    hold.go()


# -- in the same moment -----------------------------------------------------------------------------------------------------


def test_a_yes_and_a_stop_in_the_same_moment_start_nothing(shop: Shop, net: Net) -> None:  # noqa: F811
    net.page("pots.example/list?size=40", article("Pots", "A 40 litre stock pot costs RM 289."))
    asks_first(shop.crew)
    for act in (READ, call("web_fetch", url="https://port.example/x"), PRESS):
        for first in ("yes", "stop"):
            shop.model.calls.clear()
            hold = Hold(act)
            job = begin(shop, *([call("computer_see")] if act is PRESS else []), hold, SAVED, "It is written.")
            assert hold.reached.wait(15)
            if act is PRESS:
                held(shop)
            hold.go()
            turns = len(shop.model.said_to("Ann"))
            card = shop.until(job["id"], lambda j: bool(j["asks"]))["asks"][0]["card"]
            yes, stop = (lambda card=card: shop.crew.runtime.decide_confirm(card["id"], True)), (lambda job=job: shop.jobs.stop(shop.jobs.db.job(job["id"]), ME))
            now(shop, *((yes, stop) if first == "yes" else (stop, yes)))
            time.sleep(0.4)
            got = shop.get(job["id"])
            assert got["state"] == "stopped" and got["asks"] == [] and net.asked == [] and len(shop.model.said_to("Ann")) == turns
            assert computers.current().asks() == [] == computers.current().asks(state="held") and not any(x["yes"] for x in shop.box.asked("/answer"))  # type: ignore[attr-defined]
            assert not [m for m in shop.crew.store.list_messages(job["room"]) if "40 foot container" in str(m["content"])]
            with sqlite3.connect(web_store.current().path) as db:
                assert not db.execute("SELECT * FROM asks WHERE state IN ('open', 'held', 'yes')").fetchall()
            # And a press on a card that is still on somebody's screen does nothing.
            shop.http.post(f"/crew/confirms/{card['id']}", json={"approved": True})
            time.sleep(0.1)
            assert net.asked == [] and len(shop.model.said_to("Ann")) == turns


def test_an_answer_and_a_stop_in_the_same_moment_wake_nobody(shop: Shop) -> None:
    job = begin(shop, call("ask_person", question="Which one?", options=[{"label": "This"}, {"label": "That"}]), "I asked.", SAVED, "It is written.")
    card = shop.until(job["id"], lambda j: bool(j["asks"]))["asks"][0]["card"]
    calls = len(shop.model.said_to("Ann"))
    shop.jobs.questions.answer(card["id"], [card["options"][0]["id"]], "", "person")
    shop.post(f"/{job['id']}/stop")
    said = shop.http.post(f"/crew/questions/{card['id']}/answer", json={"picks": [card["options"][0]["id"]]})
    time.sleep(0.4)
    assert said.status_code == 409 and len(shop.model.said_to("Ann")) == calls and shop.get(job["id"])["state"] == "stopped"


# -- a page on its own computer waits for a yes ------------------------------------------------------------------------------

PRESS = call("computer_do", steps=[{"do": "press", "ref": "r1"}])


def held(shop: Shop) -> None:
    """The next press on the computer wants to send something."""
    shop.box.hold("h1")  # type: ignore[attr-defined]
    shop.box.next = [{"did": 'Pressed r1 button "Next".', "url": "https://shop.example.com/cart", "title": "Cart", "notes": ["HELD h1: this press sends something."], "text": ""}]  # type: ignore[attr-defined]


def looked(shop: Shop) -> Hold:
    """A helper that has its computer already: a new one is wiped first, and what waited there with it."""
    return Hold(call("computer_see"))


def test_what_a_page_wants_to_send_stands_on_the_job_with_every_field_and_goes_once_with_the_yes(shop: Shop) -> None:
    hold = Hold(PRESS)
    job = begin(shop, call("computer_see"), hold, SAVED, "It is ordered.")
    assert hold.reached.wait(15)
    held(shop)
    hold.go()
    got = shop.until(job["id"], lambda j: j["state"] == "needs_you")
    ask = got["asks"][0]
    assert (ask["kind"], ask["step"], ask["card"]["title"], ask["card"]["yes"]) == ("approval", "a", "Ann wants to press Next on shop.example.com", "Yes, send it")
    assert ask["card"]["shows"] == [
        {"label": "Goes to", "text": "POST https://shop.example.com/order"}, {"label": "Amount", "text": "40"}, {"label": "Card", "text": "Typed by a person, not shown (hidden on the page)"},
    ]  # fmt: skip
    # Once: not with the computer too, and for as long as the helper stands there nobody takes the computer away.
    assert shop.http.get("/crew/computers/asks").json()["asks"] == [] and shop.http.get("/crew/jobs/next").json()["kind"] == "approval"
    with computers.current().db() as db:
        db.execute("UPDATE jobs SET seen = seen - ?", (computers.IDLE_S + 1,))
    computers.current().tick()
    assert computers.current().job_of(job["room"]) is not None and shop.http.portal.call(shop.jobs.runs[job["id"]].still) == 0.0
    assert shop.http.post(f"/crew/confirms/{ask['card']['id']}", json={"approved": True}).status_code == 200
    done = shop.until(job["id"], lambda j: one(j, "a")["state"] == "done")
    assert "h1: The person said yes. It was sent." in text_of(shop.model.said_to("Ann")[2]) and len(one(done, "a")["tries"]) == 1
    assert shop.box.asked("/answer") == [{"hold": "h1", "digest": "dh1", "yes": True}]  # type: ignore[attr-defined]
    # Whoever checks it and whoever writes the last words know that it went out: no file can show it, and otherwise the end would say that nothing did.
    shop.ben.go()  # type: ignore[attr-defined]
    shop.until(job["id"], "ready")
    fact = "Ann pressed Next on shop.example.com. It was sent. The website answered and took it (200)."
    asked = [text_of(messages) for _who, messages, _how in shop.model.calls]
    assert [t for t in asked if "The result: a.md" in t and f"- {fact}" in t] and [t for t in asked if "The result is answer.md" in t and f"- {fact}" in t]
    assert [t for t in asked if f'"done with a yes": ["{fact}"]' in t] and not [t for t in asked if "The result: b.md" in t and fact in t]
    # What stood in the fields is nobody's business any more, wherever the job keeps something.
    for path in (computers.current().path, shop.folder / "crew.db"):
        assert b"shop.example.com/order" not in path.read_bytes()


def test_what_went_out_before_a_step_was_done_again_is_not_forgotten(shop: Shop) -> None:
    hold = Hold(PRESS)
    job = begin(shop, call("computer_see"), hold, SAVED, "It is ordered.")
    assert hold.reached.wait(15)
    held(shop)
    hold.go()
    card = shop.until(job["id"], lambda j: bool(j["asks"]))["asks"][0]["card"]
    shop.http.post(f"/crew/confirms/{card['id']}", json={"approved": True})
    shop.until(job["id"], lambda j: one(j, "a")["state"] == "done")
    shop.model.turns["Ann 2"] = [[SAVED, "It is written."]]
    shop.post(f"/{job['id']}/steps/a/again")
    shop.ben.go()  # type: ignore[attr-defined]
    shop.until(job["id"], "ready")
    assert [m for _w, m, _h in shop.model.calls if '"done with a yes": ["Ann pressed Next on shop.example.com. It was sent.' in text_of(m)]


def test_nobody_says_that_nothing_was_sent_when_that_is_not_known(shop: Shop) -> None:
    """The computer was gone the moment the yes came. It may have gone out."""
    hold = Hold(PRESS)
    job = begin(shop, call("computer_see"), hold, SAVED, "I do not know whether it is ordered.")
    assert hold.reached.wait(15)
    held(shop)
    hold.go()
    card = shop.until(job["id"], lambda j: bool(j["asks"]))["asks"][0]["card"]
    shop.box.broken = True  # type: ignore[attr-defined]
    shop.http.post(f"/crew/confirms/{card['id']}", json={"approved": True})
    shop.ben.go()  # type: ignore[attr-defined]
    shop.until(job["id"], "ready")
    said = text_of(shop.model.said_to("Ann")[2])
    assert "h1: The person said yes." in said and "It is not known whether it was sent: look at the page." in said
    assert [m for _w, m, _h in shop.model.calls if '"done with a yes": ["Ann pressed Next on shop.example.com. It is not known whether it was sent."]' in text_of(m)]


def test_when_the_helpers_are_begun_again_the_same_page_is_asked_about_anew(shop: Shop) -> None:
    hold, second = Hold(PRESS), Hold(PRESS)
    job = begin(shop, call("computer_see"), hold, anew=[call("computer_see"), second, SAVED, "It is ordered."])
    assert hold.reached.wait(15)
    held(shop)
    hold.go()
    first = shop.until(job["id"], lambda j: bool(j["asks"]))["asks"][0]["card"]["id"]
    shop.http.portal.call(shop.jobs._heal, job["id"])
    assert second.reached.wait(15) and shop.crew.store.get_confirm(first)["status"] == "denied"
    held(shop)
    second.go()
    card = shop.until(job["id"], lambda j: bool(j["asks"]))["asks"][0]["card"]
    assert card["id"] != first and card["title"] == "Ann wants to press Next on shop.example.com"
    shop.http.post(f"/crew/confirms/{card['id']}", json={"approved": True})
    shop.until(job["id"], lambda j: one(j, "a")["state"] == "done")


@pytest.mark.parametrize("way", ["no", "nobody answers"])
def test_without_a_yes_nothing_is_sent_and_the_helper_goes_on(shop: Shop, way: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page waits a quarter of an hour: it may change, and somebody else may need the computer."""
    if way == "nobody answers":
        monkeypatch.setattr(computers, "ASK_S", 0.4)
    hold = Hold(PRESS)
    job = begin(shop, call("computer_see"), hold, SAVED, "It is written, and nothing was ordered.")
    assert hold.reached.wait(15)
    held(shop)
    hold.go()
    if way == "no":
        card = shop.until(job["id"], lambda j: bool(j["asks"]))["asks"][0]["card"]
        shop.http.post(f"/crew/confirms/{card['id']}", json={"approved": False})
    shop.until(job["id"], lambda j: one(j, "a")["state"] == "done")
    assert "h1: There was no yes, so do not try it another way. It was not sent." in text_of(shop.model.said_to("Ann")[2])
    assert [x["yes"] for x in shop.box.asked("/answer")] == [False] and shop.get(job["id"])["asks"] == []  # type: ignore[attr-defined]


def test_a_press_that_is_on_its_way_when_the_job_is_stopped_asks_nobody(shop: Shop) -> None:
    hold = Hold(PRESS)
    job = begin(shop, call("computer_see"), hold, "The order waits.")
    assert hold.reached.wait(15)
    held(shop)
    shop.box.slow = 0.7  # type: ignore[attr-defined]
    hold.go()
    until(lambda: shop.box.asked("/do"))  # type: ignore[attr-defined]
    shop.post(f"/{job['id']}/stop")
    shop.box.slow = 0.0  # type: ignore[attr-defined]
    until(lambda: len(shop.box.asked("/state")) > 1)  # type: ignore[attr-defined] # its own call has come back and looked at what waits
    time.sleep(0.5)
    assert computers.current().asks() == [] and computers.current().job_of(job["room"]) is None


@pytest.mark.parametrize("way", WAYS)
def test_what_comes_too_late_is_taken_back_by_the_watch(shop: Shop, way: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A call that was already on its way can still ask something a moment after the stop, in a part that knows nothing of jobs. What a
    person let go on since then goes on, and so does what the same helper asks once it works again."""
    monkeypatch.setattr(jobs, "WATCH_S", 0.05)
    shop.restart()
    hold, second = Hold(call("ws_ls")), Hold(call("ws_ls"))
    job = begin(shop, hold, anew=[second, SAVED, "It is written."])
    assert hold.reached.wait(15)
    ran = research(shop, job["room"])
    WAYS[way](shop, job)
    late = [question(shop, job["room"]), going_out(shop, job["room"]), own_computer(shop, job["room"])]
    until(lambda: not any(still() for still in late), 5)
    assert not ran()
    store = web_store.current()
    [old] = store.jobs("research", None)[0]
    with store.db() as db:  # begun before the stop, and only then let go on: the watch looks every 50 ms, also between two lines of a test
        db.execute("UPDATE jobs SET made_at = '2026-01-01T00:00:00+00:00'")
    store.change(old["id"], state=web_store.PAUSED)  # as after Go on, on the Online page
    time.sleep(0.3)
    assert store.job(old["id"])["state"] == web_store.PAUSED
    if way == "the job is stopped":
        shop.start(shop.get(job["id"]))
        assert second.reached.wait(15)  # from here on it is a new beginning
        still = question(shop, job["room"])
        time.sleep(0.3)
        assert still()


# -- after a restart ---------------------------------------------------------------------------------------------------------


@HOW
def test_after_a_restart_nothing_waits_that_nobody_hears_and_it_is_asked_anew(shop: Shop, net: Net, how: str) -> None:  # noqa: F811
    net.page("pots.example/list?size=40", article("Pots", "A 40 litre stock pot costs RM 289."))
    job = begin(shop, READ, anew=[READ, SAVED, "It is written."])
    first = shop.until(job["id"], lambda j: bool(j["asks"]))["asks"][0]["card"]
    cut(shop, how)
    second = shop.until(job["id"], lambda j: bool(j["asks"]) and j["asks"][0]["card"]["id"] != first["id"])["asks"]
    assert len(second) == 1 and shop.crew.store.get_confirm(first["id"])["status"] == "denied" and net.asked == []
    with sqlite3.connect(web_store.current().path) as db:
        assert [r[0] for r in db.execute("SELECT state FROM asks ORDER BY rowid")] == ["gone" if how == "killed" else "no", "held"]


# -- research and collecting run by themselves ---------------------------------------------------------------------------------


@pytest.fixture()
def looks_up(shop: Shop, net: Net, monkeypatch: pytest.MonkeyPatch) -> Iterator[Net]:  # noqa: F811
    monkeypatch.setenv(web_find.URL_ENV, SEARCH)
    monkeypatch.setattr(web_read, "GAP_S", 0.01)
    monkeypatch.setattr(web_read, "pace", web_read.Pace())
    net.model = Model()
    monkeypatch.setattr(web_research, "parts", web_research.Parts(model=net.model))
    ferry(net)
    yield net
    for run in [*web_research._running.values()]:
        run.cut()
    until(lambda: not web_research._running)


ASK = call("research", question="How many visitors came to North Isle by ferry in 2025?", depth="quick")


def test_a_research_in_a_job_comes_back_with_its_report(shop: Shop, looks_up: Net) -> None:
    """In a chat the helper is asked for it later. In a job nobody does that."""
    job = begin(shop, ASK, SAVED, "It is written.")
    done = shop.until(job["id"], lambda j: one(j, "a")["state"] == "done")
    said = text_of(shop.model.said_to("Ann")[1])
    assert "412,000 visitors" in said and "STARTED" not in said and len(one(done, "a")["tries"]) == 1
    assert [d["text"] for d in one(done, "a")["did"]][-1] == "Writing a.md"


def test_what_a_research_wants_to_know_is_asked_on_the_job_and_no_is_no(shop: Shop, looks_up: Net) -> None:
    looks_up.model.split[1]["query"] = "ferry ticket price Harbour Lane"
    shop.http.post("/crew/company/accounts", json={"name": "Harbour Lane", "status": "customer"})
    job = begin(shop, ASK, SAVED, "It is written.")
    ask = shop.until(job["id"], lambda j: bool(j["asks"]))["asks"][0]
    assert ask["step"] == "a" and ask["card"]["title"] == "Ann wants to search for this on the internet"
    assert ask["card"]["shows"] == [{"label": "Words", "text": "ferry ticket price Harbour Lane"}, {"label": "Why", "text": "Harbour Lane: the name of a customer."}]
    assert shop.http.get("/crew/web/asks").json() == [] and not any("Harbour" in q for q in looks_up.queries)
    [seen] = shop.http.get("/crew/web/research").json()["items"]
    assert shop.http.get(f"/crew/web/research/{seen['id']}").json()["why"] == "Its question stands in the job it belongs to, on the page Jobs."
    shop.http.post(f"/crew/confirms/{ask['card']['id']}", json={"approved": False})
    shop.until(job["id"], lambda j: one(j, "a")["state"] == "done")
    assert "412,000 visitors" in text_of(shop.model.said_to("Ann")[1]) and not any("Harbour" in q for q in looks_up.queries)


def test_a_question_with_a_customer_in_it_is_researched_after_the_yes_and_stopped_with_the_job(shop: Shop, looks_up: Net) -> None:
    shop.http.post("/crew/company/accounts", json={"name": "Harbour Lane", "status": "customer"})
    looks_up.model.slow = 0.6
    job = begin(shop, call("research", question="How many visitors does Harbour Lane get by ferry?", depth="quick"), SAVED, "It is written.")
    card = shop.until(job["id"], lambda j: bool(j["asks"]))["asks"][0]["card"]
    assert card["title"] == "Ann wants to research this on the internet" and looks_up.queries == []
    shop.http.post(f"/crew/confirms/{card['id']}", json={"approved": True})
    [row] = until(lambda: web_store.current().jobs("research", None)[0] and web_research._running and web_store.current().jobs("research", None)[0])
    shop.post(f"/{job['id']}/stop")
    until(lambda: not web_research._running)
    kept = web_store.current().job(row["id"])
    assert kept["state"] == "stopped" and kept["body"]["why"] == "The helper it was for was stopped. What it found is kept."
    assert {t["state"] for t in trail.current().find(kind="research")} <= {"stopped"}  # none when it had not come so far


def test_a_yes_that_comes_as_a_research_is_stopped_begins_nothing_and_a_stopped_one_asks_nobody(shop: Shop, looks_up: Net, monkeypatch: pytest.MonkeyPatch) -> None:
    shop.http.post("/crew/company/accounts", json={"name": "Harbour Lane", "status": "customer"})
    by, store = By("helper:Ann", "", "some room"), web_store.current()
    job = web_research.start("How many visitors does Harbour Lane get by ferry?", "quick", by)
    yes, change = store.answer(job["ask"]["id"], "person", True, "person"), web_store.Store.change

    def stopped_first(self: web_store.Store, *a: Any, **k: Any) -> bool:
        monkeypatch.setattr(web_store.Store, "change", change)
        web_research.stop(job["id"], None)
        return change(self, *a, **k)

    monkeypatch.setattr(web_store.Store, "change", stopped_first)
    web_research.answered(yes)
    assert store.job(job["id"])["state"] == "stopped" and not web_research._running and looks_up.queries == [] and looks_up.model.calls == []
    # Its last call was on the way when it was stopped, and wants to know something now.
    late = store.ask("search", "ferry Harbour Lane", [{"kind": "customer", "text": "Harbour Lane"}], by, job["id"])
    assert late["state"] == "gone" and store.asks("person") == []


@pytest.mark.parametrize("moment", ["its line is opened", "it asks something"])
def test_a_research_that_is_stopped_the_moment_that_leaves_no_line_that_waits_for_ever(shop: Shop, looks_up: Net, moment: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The list of jobs is another file, so the stop can come between the two."""
    shop.http.post("/crew/company/accounts", json={"name": "Harbour Lane", "status": "customer"})
    looks_up.model.split[0]["query"] = "ferry visitors Harbour Lane"
    name = "open" if moment == "its line is opened" else "move"
    does, stopped = getattr(trail.Trails, name), []

    def then_stop(self: trail.Trails, *a: Any, **k: Any) -> Any:
        if not stopped and (name == "open" or a[2] == trail.NEEDS_YOU):
            stopped.append(True)
            if name == "open":
                made = does(self, *a, **k)
                web_research.stop(web_store.current().jobs("research", None)[0][0]["id"], None)
                return made
            web_research.stop(web_store.current().jobs("research", None)[0][0]["id"], None)
        return does(self, *a, **k)

    monkeypatch.setattr(trail.Trails, name, then_stop)
    job = web_research.start("How many visitors came to North Isle by ferry in 2025?", "quick", By("helper:Ann", "", "some room"))
    until(lambda: stopped and not web_research._running)
    assert web_store.current().job(job["id"])["state"] == "stopped" and web_store.current().asks("person") == []
    [line] = trail.current().find(kind="research")
    assert line["state"] == "stopped" and line["steps"][0]["note"] == "You stopped it."


def test_steps_on_a_laptop_are_no_secret_to_the_end_either(shop: Shop) -> None:
    room = shop.crew.store.create_space("Two")["id"]
    ann, tool = shop.crew.store.upsert_agent(room, "Ann")["id"], {"tool": "pointer.desktop_do", "args": {"plain": ["Open Notepad", "Type hello"]}}
    for words in ("DENIED: operator denied.", "Done, 2 of 2."):
        shop.crew.store.add_message(room, "tool", words, agent_id=ann, meta=tool)
    assert jobs_asks.with_a_yes(shop.crew, room, ["Ann"]) == ["On the laptop: Open Notepad; Type hello."] and jobs_asks.with_a_yes(shop.crew, room, ["Ben"]) == []
