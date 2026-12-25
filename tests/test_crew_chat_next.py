"""What a person writes while a helper works: it waits as "Next", and it is either read or taken back, never both."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import a2a, chat_next
from CortexOS.crew.llm import LLMError
from tests.crew_chat_fake import Chats, call
from tests.crew_netie_fake import World


@pytest.fixture()
def c(tmp_path: Path) -> Iterator[Chats]:
    w = World(tmp_path / "data")
    with TestClient(w.app) as http:
        w.http = http
        made = Chats(w)
        made.helper("Ops", "Keeps the work moving.")
        yield made
        for gate in made.model.gate.values():
            gate.set()
    w.close()


def held(c: Chats, *steps: Any, name: str = "Ops") -> threading.Event:
    """A job that stands still inside the AI until the test lets it go on."""
    gate = c.model.gate[name] = threading.Event()
    before = len(c.model.calls)
    c.say(name, "Make the delivery list.", *steps, wait=False)
    c.until(lambda: len(c.model.calls) > before)
    return gate


def write(c: Chats, text: str, name: str = "Ops") -> str:
    c.w.ask("POST", f"/spaces/{c.ids[name]}/messages", {"text": text})
    return str(next(m["id"] for m in c.chat(name)["next"] if m["text"] == text))


def said(c: Chats, name: str = "Ops") -> list[str]:
    return [i["text"] for i in c.chat(name)["items"] if i["kind"] in {"you", "said"} and i["text"]]


def test_a_message_waits_beside_the_talk_until_it_is_read(c: Chats) -> None:
    gate = held(c, "The list is ready.", "Penang is on it too.")
    write(c, "Also the Penang branch")
    assert [m["text"] for m in c.chat("Ops")["next"]] == ["Also the Penang branch"]
    assert said(c) == ["Make the delivery list."]  # not in the talk: nobody has read it
    gate.set()
    c.idle("Ops")
    # What it had ready is said, and the line that waited stands behind it, where it was read.
    assert c.chat("Ops")["next"] == [] and said(c) == ["Make the delivery list.", "The list is ready.", "Also the Penang branch", "Penang is on it too."]
    assert any("Also the Penang branch" in t for t in c.model.heard("Ops"))


def test_what_is_written_meanwhile_does_not_cut_the_job_in_two(c: Chats) -> None:
    """One answer, with every step of the job and the time from its beginning."""
    c.file("Ops", "a.csv", "x\n1\n")
    clock = c.w.clock
    gate = held(c, [call("ws_read", path="a.csv")], [call("ws_write", path="b.md", content="B")], "Penang is on it too.")
    clock.at += timedelta(seconds=20)
    write(c, "Also Penang")
    clock.at += timedelta(seconds=22)
    gate.set()
    c.idle("Ops")
    got = [i for i in c.chat("Ops")["items"] if i["kind"] in {"you", "said"}]
    assert [i["kind"] for i in got] == ["you", "you", "said"] and [r["text"] for r in got[-1]["results"]] == ["Read a.csv", "Saved b.md"]
    assert got[-1]["seconds"] == 42 and [r["file"] for r in got[-1]["results"]] == [False, True]
    c.say("Ops", "And Ipoh?", call("ws_read", path="a.csv"), "Ipoh is fine.")  # the next job is one of its own
    assert [r["text"] for r in c.chat("Ops")["items"][-1]["results"]] == ["Read a.csv"]


def test_what_is_taken_back_never_reaches_the_helper(c: Chats) -> None:
    gate = held(c, "The list is ready.")
    gone = write(c, "Tell Farid he is fired")
    c.w.ask("DELETE", f"/bots/{c.ids['Ops']}/next/{gone}")
    assert c.chat("Ops")["next"] == []
    gate.set()
    c.idle("Ops")
    assert not any("Farid" in t for t in c.model.heard("Ops")) and said(c) == ["Make the delivery list.", "The list is ready."]
    assert not any("Farid" in str(m["content"]) for m in c.w.crew.store.list_messages(c.ids["Ops"]))
    c.w.ask("DELETE", f"/bots/{c.ids['Ops']}/next/{gone}", None, 404)


def test_what_it_has_read_cannot_be_taken_back_or_changed(c: Chats) -> None:
    gate = held(c, "The list is ready.", "Done with Penang.")
    late = write(c, "Also Penang")
    gate.set()
    c.idle("Ops")
    for verb, body in (("DELETE", None), ("PATCH", {"text": "Not Penang"})):
        assert c.w.ask(verb, f"/bots/{c.ids['Ops']}/next/{late}", body, 409)["detail"] == chat_next.READ
    assert "Also Penang" in said(c)


def test_other_words_take_the_place_of_the_first_and_a_password_in_them_is_covered(c: Chats) -> None:
    gate = held(c, "The list is ready.", "Done.")
    space = c.ids["Ops"]
    c.w.ask("POST", f"/spaces/{space}/messages", {"text": "Also Penang\n\nFiles added: van.csv"})
    one = c.chat("Ops")["next"][0]["id"]
    got = c.w.ask("PATCH", f"/bots/{space}/next/{one}", {"text": "Also Ipoh. The mail password is Tr0ub4dor&3x"})
    assert "Tr0ub4dor" not in got["text"]
    waits = c.chat("Ops")["next"][0]
    assert waits["text"].startswith("Also Ipoh.") and [f["path"] for f in waits["files"]] == ["van.csv"]
    c.w.ask("PATCH", f"/bots/{space}/next/{one}", {"text": "   "}, 422)
    gate.set()
    c.idle("Ops")
    heard = " ".join(c.model.heard("Ops"))
    assert "Also Ipoh." in heard and "Files added: van.csv" in heard and "Also Penang" not in heard and "Tr0ub4dor" not in heard


def test_they_are_read_in_the_order_they_were_put_in(c: Chats) -> None:
    gate = held(c, "The list is ready.", "All three.")
    space, ids = c.ids["Ops"], [write(c, t) for t in ("first", "second", "third")]
    wanted = [ids[2], ids[0], ids[1]]
    c.w.ask("PUT", f"/bots/{space}/next", {"ids": wanted})
    assert [m["text"] for m in c.chat("Ops")["next"]] == ["third", "first", "second"]
    c.w.ask("PUT", f"/bots/{space}/next", {"ids": wanted[:2]}, 409)  # one of them is not named: somebody else was faster
    gate.set()
    c.idle("Ops")
    heard = [t.split("] ")[-1] for t in c.model.heard("Ops") if t.split("] ")[-1] in {"first", "second", "third"}]
    assert heard == ["third", "first", "second"] and said(c)[1:5] == ["The list is ready.", "third", "first", "second"]
    rows = c.w.crew.store.list_messages(space)
    assert [m["seq"] for m in rows] == sorted(m["seq"] for m in rows) and [m["created_at"] for m in rows] == sorted(m["created_at"] for m in rows)


def test_after_a_stop_what_waited_still_waits_and_is_read_by_a_press(c: Chats) -> None:
    held(c, "never said")
    write(c, "Also Penang")
    space = c.ids["Ops"]
    c.w.ask("POST", f"/runs/{c.chat('Ops')['run_id']}/cancel", {})
    c.idle("Ops")
    got = c.chat("Ops")
    assert [m["text"] for m in got["next"]] == ["Also Penang"] and not got["busy"]  # a stop is a stop: nothing goes on by itself
    assert got["items"][-1]["kind"] == "stop"
    c.model.gate.pop("Ops")
    c.model.scripts["Ops"] = ["Penang is on it."]
    assert c.w.ask("POST", f"/bots/{space}/next/go", {})["run_id"]
    c.idle("Ops")
    assert c.chat("Ops")["next"] == [] and said(c)[-2:] == ["Also Penang", "Penang is on it."]
    assert c.w.ask("POST", f"/bots/{space}/next/go", {})["run_id"] is None


def test_after_a_job_that_broke_off_it_waits_too(c: Chats) -> None:
    gate = held(c, LLMError("the provider said 503 overloaded"))
    write(c, "Also Penang")
    gate.set()
    c.idle("Ops")
    got = c.chat("Ops")
    assert [m["text"] for m in got["next"]] == ["Also Penang"]
    note = next(i for i in got["items"] if i["kind"] == "note")
    assert note["failed"] and note["retry"] and note["text"] == "The AI service is busy."


def test_a_job_that_broke_off_is_tried_again_without_saying_it_twice(c: Chats) -> None:
    c.say("Ops", "Make the delivery list.", LLMError("the provider said 503 overloaded"))
    assert c.w.ask("GET", "/bots")[0]["state"] == "failed" and c.w.ask("GET", "/bots")[0]["line"] == "The AI service is busy."
    c.model.scripts["Ops"] = ["The list is ready."]
    assert c.w.ask("POST", f"/bots/{c.ids['Ops']}/next/go", {})["run_id"]
    c.idle("Ops")
    assert said(c) == ["Make the delivery list.", "The list is ready."] and c.w.ask("GET", "/bots")[0]["state"] == ""
    assert c.model.heard("Ops").count("Make the delivery list.") == 2  # once for each try
    assert c.w.ask("POST", f"/bots/{c.ids['Ops']}/next/go", {})["run_id"] is None  # it is done, so there is nothing to try again


def test_nothing_can_be_taken_back_between_the_end_of_one_job_and_the_start_of_the_next(c: Chats, monkeypatch: pytest.MonkeyPatch) -> None:
    """The job is over, a message still lies there, and the job that reads it is made but has not had its first turn."""
    from CortexOS.crew.netie_routes import person

    runtime, tried = c.w.crew.runtime, []
    start = runtime._start_run

    def and_now(space_id: str, *a: Any, **k: Any) -> str:
        run_id = start(space_id, *a, **k)
        try:
            chat_next.Next(c.w.crew).take_back(space_id, late[0], person())
            tried.append("taken back")
        except chat_next.NextError as exc:
            tried.append(str(exc))
        return run_id

    gate = held(c, "The list is ready.", "Penang too.")
    late: list[str] = []
    # It comes while the last words are being written, after the last look into the mailbox.
    bump, runs = runtime._park_life, []

    def last(row: dict[str, Any]) -> None:
        if not runs:
            runs.append(1)
            store = c.w.crew.store
            msg = store.add_message(c.ids["Ops"], "user", "Also Penang", to_agent_id=row["id"], meta={"a2a": {"kind": "user"}})
            late.append(msg["id"])
            from CortexOS.crew import a2a

            runtime.switch.deliver(a2a.Envelope(id=msg["id"], kind=a2a.USER, from_id="operator", from_name="operator", to_id=row["id"], to_name="Manager", text="Also Penang", seq=msg["seq"]))
            monkeypatch.setattr(runtime, "_start_run", and_now)
        bump(row)

    monkeypatch.setattr(runtime, "_park_life", last)
    gate.set()
    c.until(lambda: said(c)[-1:] == ["Penang too."])
    assert tried == [chat_next.READ]


def test_nothing_can_be_taken_back_while_a_job_begins_with_it(c: Chats, monkeypatch: pytest.MonkeyPatch) -> None:
    """The history is built and has the message, and the first call to the AI waits: that message is read."""
    held(c, "never said")
    write(c, "Also Penang")
    space, one = c.ids["Ops"], c.chat("Ops")["next"][0]["id"]
    c.w.ask("POST", f"/runs/{c.chat('Ops')['run_id']}/cancel", {})
    c.idle("Ops")
    c.model.gate.pop("Ops")
    c.model.scripts["Ops"] = ["Penang is on it."]
    gate, runtime = threading.Event(), c.w.crew.runtime
    plain = runtime._within_budget

    async def waits(ctx: Any) -> bool:
        import asyncio

        while not gate.is_set():
            await asyncio.sleep(0.005)
        return bool(await plain(ctx))

    monkeypatch.setattr(runtime, "_within_budget", waits)
    c.w.ask("POST", f"/bots/{space}/next/go", {})
    time.sleep(0.1)
    assert c.chat("Ops")["next"] == []
    c.w.ask("DELETE", f"/bots/{space}/next/{one}", None, 409)
    gate.set()
    c.idle("Ops")
    assert any("Also Penang" in t for t in c.model.heard("Ops"))


def test_reading_and_taking_back_at_the_same_moment_have_one_winner(c: Chats) -> None:
    """Each round moves the press a little towards the side that lost, so the rounds stay at the edge where both happen."""
    seen, head = {True: 0, False: 0}, 0.0
    for n in range(30):
        gate = held(c, "The list is ready.", "And that.")
        words = f"Extra stop number {n}"
        one, code = write(c, words), []

        def press(one: str = one, code: list[int] = code, after: float = max(0.0, -head)) -> None:
            time.sleep(after)
            code.append(c.w.http.delete(f"/crew/bots/{c.ids['Ops']}/next/{one}").status_code)

        hand = threading.Thread(target=press)
        hand.start()
        time.sleep(max(0.0, head))
        gate.set()
        hand.join()
        c.idle("Ops")
        taken, read = code == [200], any(words in t for t in c.model.heard("Ops"))
        assert taken != read, (n, code, read)
        assert (words in said(c)) == read
        seen[taken] += 1
        head += -0.0006 if taken else 0.0006
        c.model.calls.clear()
    assert min(seen.values()) >= 5, seen  # both happened, so the test looked at the edge and not beside it


def test_a_message_to_somebody_in_the_team_is_read_as_soon_as_that_one_has_it(c: Chats) -> None:
    c.model.scripts["Checker"] = ["Two are late.", "Then three."]
    c.model.gate["Checker"] = threading.Event()
    c.say("Ops", "Check it.", [call("spawn_agent", name="Checker", role="", brief="Find what is late.", output="")], call("wait_for_replies"), "Two are late.", "Three.", wait=False)
    c.until(lambda: any(x["who"] == "Checker" for x in c.model.calls))
    c.w.ask("POST", f"/spaces/{c.ids['Ops']}/messages", {"text": "@Checker also look at Ipoh"})
    c.model.gate["Checker"].set()
    c.until(lambda: any("Ipoh" in t for t in c.model.heard("Checker")))
    assert c.chat("Ops")["next"] == []
    c.idle("Ops")


def test_only_who_wrote_it_changes_it_and_an_owner_may_take_it_away(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from CortexOS.crew import runtime

    w = World(tmp_path / "data", people=True)
    monkeypatch.setattr(runtime, "signin", w.signin)  # it asks who writes, and that is whoever the test signed in
    with TestClient(w.app) as http:
        w.http = http
        c = Chats(w)
        w.signin.sign_in("Aina Rahman")
        c.helper("Ops")
        gate = held(c, "Ready.", "Yes.")
        mine = write(c, "Also Penang")
        w.signin.sign_in("Ben Ooi")
        assert c.chat("Ops")["next"][0]["by"] == "Aina Rahman"
        path = f"/bots/{c.ids['Ops']}/next/{mine}"
        assert w.ask("PATCH", path, {"text": "Not Penang"}, 403)["detail"] == chat_next.NOT_YOURS
        w.ask("DELETE", path, None, 403)
        w.signin.current().role = "owner"
        w.ask("PATCH", path, {"text": "Not Penang"}, 403)  # nobody writes in somebody else's name
        w.ask("DELETE", path)
        gate.set()
        c.idle("Ops")
    w.close()


def test_what_a_message_taught_netie_goes_with_it(tmp_path: Path) -> None:
    w = World(tmp_path / "data")
    with TestClient(w.app) as http:
        w.http = http
        c = Chats(w)
        w.ask("POST", "/netie/room", {"text": "Remember that our warehouse is in Klang"})
        room = w.ask("GET", "/netie/room")["space_id"]
        c.until(lambda: not w.crew.runtime._space_run.get(room))
        known = lambda: [k["text"] for k in w.ask("GET", "/netie/known")["items"]]  # noqa: E731
        before = known()
        gate = c.model.gate[""] = threading.Event()
        w.ask("POST", "/netie/room", {"text": "Which bolts are short?"})
        c.until(lambda: w.crew.runtime._space_run.get(room))
        w.ask("POST", "/netie/room", {"text": "Remember that our warehouse is in Ipoh"})
        assert known() != before
        waits = w.ask("GET", "/netie/room")["next"]
        assert [m["text"] for m in waits] == ["Remember that our warehouse is in Ipoh"]
        w.ask("DELETE", f"/bots/{room}/next/{waits[0]['id']}")
        assert known() == before
        w.ask("POST", "/netie/room", {"text": "Remember that our warehouse is in Penang"})
        one = w.ask("GET", "/netie/room")["next"][0]["id"]
        got = w.ask("PATCH", f"/bots/{room}/next/{one}", {"text": "Remember that my bank account is 5123 4567 8901"})
        assert known() == before and "bank account" in got["refused"][0]
        gate.set()
        c.until(lambda: not w.crew.runtime._space_run.get(room))
    w.close()


def test_a_job_belongs_to_whoever_wrote_what_it_reads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A member may answer the questions of a job that only they asked for. For a line that had waited the job was whoever's who pressed
    "Read it now", so a member could say yes to what the words of an owner wanted; and nobody's when it went on by itself."""
    from CortexOS.crew import runtime

    w = World(tmp_path / "data", people=True)
    monkeypatch.setattr(runtime, "signin", w.signin)
    with TestClient(w.app) as http:
        w.http = http
        c, ids = Chats(w), {}
        for name in ("Ben Ooi", "Aina Rahman"):
            w.signin.sign_in(name)
            ids[name] = w.signin.current().id
        c.helper("Ops")
        space, aina = c.ids["Ops"], {ids["Aina Rahman"]}

        def stopped(line: str) -> None:
            """A line of hers that waits after a stop."""
            w.signin.sign_in("Aina Rahman")
            held(c, "never said")
            write(c, line)
            w.ask("POST", f"/runs/{c.chat('Ops')['run_id']}/cancel", {})
            c.idle("Ops")
            c.model.gate.pop("Ops")

        def press(*steps: Any) -> set[str]:
            c.model.scripts["Ops"] = list(steps)
            run = w.ask("POST", f"/bots/{space}/next/go", {})["run_id"]
            c.idle("Ops")
            return set(w.crew.runtime.run_writers[run])

        stopped("Also Penang")
        assert press("Penang too.") == aina, "her words, her press"
        stopped("Also Ipoh")
        w.signin.sign_in("Ben Ooi")
        assert press(LLMError("the provider said 503 overloaded")) == set(ids.values()), "her words, his press"
        assert press("Ipoh too.") == set(ids.values()), "the same words once more"

        def says(line: str) -> set[str]:
            """He writes something new instead of pressing, and his job reads hers with it."""
            w.signin.sign_in("Ben Ooi")
            c.model.scripts["Ops"] = ["Both."]
            run = w.ask("POST", f"/spaces/{space}/messages", {"text": line})["run_id"]
            c.idle("Ops")
            assert c.chat("Ops")["next"] == [], "nothing waits any more"
            return set(w.crew.runtime.run_writers[run])

        stopped("Also Taiping")
        assert says("Carry on") == set(ids.values()), "her words and his, in one job"
        assert says("Anything else?") == {ids["Ben Ooi"]}, "his alone"
        ops = w.crew.store.upsert_agent(space, "Packer")
        w.signin.sign_in("Aina Rahman")
        w.crew.runtime.switch.deliver(a2a.Envelope(id=late(w, space), kind=a2a.USER, from_id="operator", from_name="operator", to_id=ops["id"], to_name="Packer", text="Also Muar"))
        w.signin.sign_in("Ben Ooi")
        run = w.ask("POST", f"/spaces/{space}/messages", {"text": "Go on"})["run_id"]
        assert w.crew.runtime.run_writers[run] == set(ids.values()), "hers waits with one of the helpers"
        c.idle("Ops")
        w.crew.runtime.switch.mailbox(ops["id"]).covered(10**9)

        w.signin.sign_in("Aina Rahman")
        w.crew.runtime.switch.deliver(a2a.Envelope(id=late(w, space), kind=a2a.USER, from_id="operator", from_name="operator", to_id=lead(w, space), to_name="Manager", text="Also Muar"))
        w.signin.sign_in("Ben Ooi")
        c.model.scripts["Ops"] = ["Muar too."]
        run = http.portal.call(w.crew.runtime.read_waiting, space)  # as at the end of a job: nobody pressed
        c.idle("Ops")
        assert w.crew.runtime.run_writers[run] == aina
    w.close()


def lead(w: World, space: str) -> str:
    return str(w.crew.store.get_agent_by_name(space, "Manager")["id"])


def late(w: World, space: str) -> str:
    """A line that came as the job before it ended."""
    return str(w.crew.store.add_message(space, "user", "Also Muar", to_agent_id=lead(w, space), meta={"by": w.signin.current().id, "by_name": "Aina Rahman"})["id"])
