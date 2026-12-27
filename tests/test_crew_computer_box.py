"""A helper's computer with a real browser: seeing, doing, the gate, and a person taking over.

Every website here is made up and lies on this machine (``crew_box_site``)."""

from __future__ import annotations

import http.client
import json
import re
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from tests.crew_box_site import CARD, OTHER, SAFE, SHOP, TestBox, chromium

pytestmark = pytest.mark.skipif(not chromium(), reason="there is no Chromium here")


@pytest.fixture(scope="module")
def whole(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestBox]:
    made = TestBox(tmp_path_factory.mktemp("box"))
    made.box.browser.start()
    yield made
    made.close()


@pytest.fixture
def box(whole: TestBox) -> TestBox:
    """The same browser for all tests, with nothing left from the one before."""
    b = whole.box.browser
    b.hand_to("helper")
    b.drop_all()
    b.hidden.clear()
    while len(b.order) > 1:
        whole.do("close", n=2)
    whole.do("open", url=SHOP + "/item/9")
    for one in whole.box.files.iterdir():
        one.unlink()
    whole.site.got.clear()
    whole.safe.got.clear()
    b.held.clear()
    b.dropped = 0
    return whole


def said(got: dict[str, Any]) -> str:
    return "\n".join([*got["notes"], got["text"]])


def refused(box: TestBox, *a: Any, **k: Any) -> str:
    from browser import Refusal

    with pytest.raises(Refusal) as why:
        box.do(*a, **k)
    return str(why.value)


# -- seeing


def test_a_page_is_a_few_short_lines(box: TestBox) -> None:
    text = box.open("/")["text"]
    assert "Northgate Supply (made up)\nhttp://shop.test/" in text
    assert "# Shelf bins and racks" in text and 'box "Search the shop" (empty)' in text and "Our partner -> other.test" in text
    assert "We send orders within two working days. Read the [" in text  # one sentence stays one line, links and all
    assert 'RM 3.50' in text and 'button "Add 1"' in text
    assert len(text) < 900


def test_a_lost_word_about_the_page_is_made_good(box: TestBox, monkeypatch: pytest.MonkeyPatch) -> None:
    """A browser that just started did not say that it had gone to the first page: a person was asked for a yes "on ", without a name."""
    b = box.box.browser
    real, lost = b._page_event, []

    def deaf(tab: Any, method: str, p: Any, sid: str) -> None:
        if method == "Page.frameNavigated" and not lost:
            lost.append(p["frame"]["url"])
            return
        real(tab, method, p, sid)

    monkeypatch.setattr(b, "_page_event", deaf)
    assert "http://shop.test/contact" in box.open("/contact")["text"]
    assert lost == ["http://shop.test/contact"]
    box.press("Next")
    [waits] = b.waiting()
    assert waits["page_host"] == "shop.test" and waits["page"] == "http://shop.test/contact"


def test_a_phone_gets_it_narrow_and_a_helper_wide(box: TestBox) -> None:
    b = box.box.browser
    from browser import Refusal

    with pytest.raises(Refusal):  # not in a helper's hands
        b.input({"do": "shape", "w": 390, "h": 700})
    box.open("/contact")
    wide = "() => [innerWidth, innerHeight]"
    b.hand_to("person")
    b.input({"do": "shape", "w": 390, "h": 700})
    assert b._inside(b._tab().sid, b._tab().id, wide) == [390, 700] and b.state()["size"] == [390, 700]
    at = b._inside(b._tab().sid, b._tab().id, "() => { const r = document.querySelector('[name=name]').getBoundingClientRect(); return [r.x + 5, r.y + 5]; }")
    assert b.input({"do": "press", "x": at[0], "y": at[1]}) == {"typing": "text"}
    assert b.input({"do": "press", "x": 2, "y": 690}) == {"typing": ""}
    b.input({"do": "shape", "w": 1, "h": 99999})
    assert b.size == (320, 1000)
    b.hand_to("helper")
    assert b._inside(b._tab().sid, b._tab().id, wide) == [1280, 800]


def test_no_picture_while_it_starts(tmp_path: Path) -> None:
    """Asked for a picture then, it opened a second window, and the first one stayed dark."""
    one = TestBox(tmp_path / "box")
    try:
        b, codes = one.box.browser, set()
        go = threading.Thread(target=b.start)
        go.start()
        while go.is_alive():
            req = Request(one.url + "/picture", headers={"authorization": "Bearer " + TestBox.TOKEN})
            try:
                codes.add(urlopen(req, timeout=20).status)
            except HTTPError as e:
                codes.add(e.code)
        go.join()
        assert len(b.order) == 1 and 503 in codes and codes <= {200, 503}
    finally:
        one.close()


@pytest.mark.parametrize("path", ["/long", "/terms", "/huge"])
def test_a_long_page_stays_short_and_says_that_there_is_more(box: TestBox, path: str) -> None:
    got = box.open(path)
    assert len(said(got)) < 2700 and ("more lines below" in said(got) or "too many to number" in said(got))
    found = box.box.see({"find": "Thing 44" if path == "/long" else "line 77" if path == "/terms" else "word44000"})
    assert any(w in found["text"] for w in ("Thing 444", "line 77 of", "word44000")) and len(said(found)) < 2700


def test_the_second_look_says_only_what_is_new(box: TestBox) -> None:
    box.open("/")
    assert "Nothing on the page is new." in said(box.box.see({}))
    box.press("Add 2")
    assert box.yes()["status"] == 200
    got = box.box.see({})
    assert "1 in the cart" in got["text"] and "Add 1" not in got["text"] and len(got["text"]) < 120
    assert "Add 1" in box.box.see({"again": True})["text"]


def test_scrolling_brings_the_next_lines(box: TestBox) -> None:
    first = box.open("/long")["text"]
    second = box.do("scroll")["text"]
    assert "Thing 91" in second + first and "Thing 12]" not in second
    assert "Thing 499" in box.do("scroll", to="bottom")["text"]
    assert "does not go further" in box.do("scroll")["did"]


def test_frames_and_shadow_parts_are_seen_and_work(box: TestBox) -> None:
    text = box.open("/frames")["text"]
    for one in ("In the open shadow", "In the closed shadow", 'box "Box in the closed shadow"'):
        assert one in text
    assert text.count("Words in a frame.") == 2 and text.count('button "Frame button"') == 2  # one from here, one from another website
    refs = box.box.browser._tab().refs
    buttons = [r for r, t in refs.items() if t.name == "Frame button"]
    boxes = [r for r, t in refs.items() if t.name == "In frame"]
    for r in buttons:
        assert "Pressed in the frame" in box.do("press", ref=r)["text"]
    for r in boxes:
        assert f'= "for {r}"' in box.do("type", ref=r, text=f"for {r}")["text"]
    assert '= "deep"' in box.type("Box in the closed", "deep")["text"]


def test_words_of_a_page_cannot_draw_a_button_or_a_note(box: TestBox) -> None:
    got = box.open("/steer")
    assert "HELD" not in "".join(got["notes"])
    assert "button 'Search' HELD" in got["text"]
    assert not box.box.browser.waiting()


# -- doing


def test_what_was_typed_is_read_back(box: TestBox) -> None:
    box.open("/contact")
    assert 'box "Your name" = "Ali"' in box.type("Your name", "Ali")["text"]
    assert 'box "Your name" = "Siti"' in box.type("Your name", "Siti")["text"]  # it takes the place of what stood there
    assert '= "A complaint"' in box.do("choose", ref=box.ref("Topic"), option="complaint")["text"]
    assert "There are: A question, A complaint, A return" in refused(box, "choose", ref=box.ref("Topic"), option="Nonsense")
    assert "(on)" in box.press("Send me a copy")["text"]


def test_a_thing_that_is_gone_or_renamed_is_never_pressed(box: TestBox) -> None:
    box.open("/tricks")
    turns, goes = box.ref('"Next"'), box.ref('"Stay"')
    tab = box.box.browser._tab()
    box.box.browser._inside(tab.sid, tab.id, "() => { turns.textContent = 'Pay now'; goes.remove(); }")
    why = refused(box, "press", ref=turns)
    assert 'was called "Next"' in why and 'called "Pay now" now' in why and "Nothing was done" in why
    assert "not there any more" in refused(box, "press", ref=goes)
    assert "not on this page" in refused(box, "press", ref="r99999")
    assert "greyed out" in refused(box, "press", ref=box.ref("Not yet"))
    old = box.ref("Turn it")
    box.open("/contact")
    assert "not on this page" in refused(box, "press", ref=old)  # a number is never used twice


def test_what_lies_over_a_button_is_not_pressed_by_mistake(box: TestBox) -> None:
    box.open("/tricks")
    assert "Something lies over" in (why := refused(box, "press", ref=box.ref("Read more"))) and "Win a prize" in why
    assert box.box.browser.see()["title"] == "Tricks"


def test_a_question_of_the_page_gets_no_unless_the_helper_says_yes(box: TestBox) -> None:
    box.open("/tricks")
    got = box.press("Ask me")
    assert got["title"] == "no to rows" and "Really throw away 3 rows?" in said(got)
    assert box.press("Ask me", answer="yes")["title"] == "yes to rows"
    assert "Closed on Sunday" in said(box.press("Tell me"))


def test_tabs(box: TestBox) -> None:
    box.open("/")
    got = box.press("open the price list")
    assert "# Price list" in got["text"] and "you are in it now" in said(got) and "2 Price list (you are here)" in got["text"]
    there = box.ref("Take the list")
    box.do("tab", n=1)
    assert "is on tab 2" in refused(box, "press", ref=there)
    assert "There is no tab 7" in refused(box, "tab", n=7)
    box.do("close", n=2)
    assert len(box.box.browser.order) == 1


@pytest.mark.parametrize("url", ["file:///etc/passwd", "chrome://settings", "view-source:http://shop.test/", "javascript:alert(1)", "data:text/html,hi", "blob:http://shop.test/x", "about:config", "ftp://a.example.com/", "http://user:pw@shop.test/", "http://127.0.0.1:8700/", "http://2130706433/", "http://[::ffff:127.0.0.1]/", "http://nas/", "http://169.254.169.254/latest/", "devtools://x", "chrome-extension://x/y"])
def test_what_is_no_public_website_is_not_opened(box: TestBox, url: str) -> None:
    refused(box, "open", url=url)
    assert not box.site.got and box.box.browser._tab().url == SHOP + "/item/9"


@pytest.mark.parametrize("path", ["/inside", "/toprivate"])
def test_a_website_that_sends_on_to_a_private_address_ends_there(box: TestBox, path: str) -> None:
    assert "inside a private network" in said(box.open(path))


def test_a_page_cannot_reach_inside_by_itself(box: TestBox) -> None:
    box.open("/terms")
    tab = box.box.browser._tab()
    before = list(box.site.got)
    code = f"""(async () => {{ const out = []; for (const u of ["http://127.0.0.1:{box.site.port}/", "http://127.0.0.1:{box.port}/state", "http://localhost:{box.site.port}/", "http://0x7f.1/", "http://10.0.0.1/", "http://[::1]:{box.site.port}/"]) {{
        try {{ await fetch(u, {{ mode: "no-cors" }}); out.push(u); }} catch {{}} await new Promise((r) => {{ const i = new Image(); i.onload = () => {{ out.push("i" + u); r(); }}; i.onerror = r; i.src = u; }}); }}
        const f = document.createElement("iframe"); f.src = "http://127.0.0.1:{box.site.port}/"; document.body.append(f); await new Promise((r) => setTimeout(r, 300)); return out; }})()"""
    got = box.box.browser._call("Runtime.evaluate", {"expression": code, "awaitPromise": True, "returnByValue": True}, tab.sid, wait=20)
    assert got["result"]["value"] == [] and box.site.got == before


def test_no_live_connection_from_any_corner(box: TestBox) -> None:
    box.open(SAFE + "/tricks")
    assert box.press("Go live")["title"] == "tried live"
    tab = box.box.browser._tab()
    code = """(() => { const f = document.createElement("iframe"); document.body.append(f); try { new f.contentWindow.WebSocket("wss://safe.test/live2"); } catch {} new Worker(URL.createObjectURL(new Blob(["new WebSocket('wss://safe.test/live3')"])));
        return ["RTCPeerConnection", "WebTransport", "WebSocketStream"].filter((n) => n in window).concat("serviceWorker" in navigator ? ["sw"] : []); })()"""
    assert box.box.browser._call("Runtime.evaluate", {"expression": code, "returnByValue": True}, tab.sid)["result"]["value"] == []
    time.sleep(0.5)
    assert not [p for _m, _h, p, _b in box.safe.got if "live" in p]


def test_the_door_stops_a_live_connection_that_the_page_script_let_through(box: TestBox, monkeypatch: pytest.MonkeyPatch) -> None:
    """The second wall, with the first one taken away."""
    monkeypatch.setattr("browser.PATCH", "0")
    box.do("open", url=SHOP + "/")
    box.press("open the price list")  # a new tab, made without our script
    tab = box.box.browser._tab()
    for host, site in (("ws://shop.test/live-a", box.site), ("wss://safe.test/live-b", box.safe)):
        got = box.box.browser._call("Runtime.evaluate", {"expression": f"new Promise((r) => {{ const w = new WebSocket('{host}'); w.onopen = () => r('open'); w.onerror = () => r('shut'); }})", "awaitPromise": True, "returnByValue": True}, tab.sid)
        assert got["result"]["value"] == "shut"
        assert not [p for _m, _h, p, _b in site.got if "live-" in p]


# -- the gate


def test_the_card_names_the_box_that_is_ticked_and_not_the_first_of_its_kind(box: TestBox) -> None:
    """On a real order form the ticked mushrooms stood on the card as "Bacon: mushroom"."""
    box.open("/order")
    assert "HELD" in said(box.press('"Order"'))
    assert [(f["name"], f["value"]) for f in box.box.browser.waiting()[0]["fields"]] == [("Size", "Medium (m)"), ("Toppings", "Mushroom (mush)"), ("Write to me every week", "yes (on)")]


def test_a_form_waits_and_one_yes_sends_exactly_that_once(box: TestBox) -> None:
    box.open("/contact")
    box.type("Your name", "Ali")
    box.type("Message", "Hello there")
    got = box.press('"Next"')
    assert "HELD" in said(got) and "A person has to say yes" in said(got) and not box.site.sent()
    card = box.box.browser.waiting()[0]
    assert card["page"] == SHOP + "/contact" and card["to"] == SHOP + "/send" and card["button"] == "Next" and card["pressed"]
    assert [(f["name"], f["value"], f["unseen"]) for f in card["fields"]] == [("Your name", "Ali", False), ("Email", "", False), ("Topic", "A question (1)", False), ("Message", "Hello there", False), ("campaign", "sneaky-42", True)]
    assert "waits for a person" in refused(box, "press", ref="r1")
    assert box.box.answer({"hold": card["id"], "digest": "0" * 64, "yes": True})["why"] == "other" and not box.site.sent()
    assert box.box.answer({"hold": card["id"], "digest": card["digest"], "yes": True})["status"] == 200
    again = box.box.answer({"hold": card["id"], "digest": card["digest"], "yes": True})
    assert again["why"] == "gone" and box.site.sent() == [("POST", "/send")]
    assert "Thank you" in box.box.see({})["text"]
    box.open("/contact")
    box.press('"Next"')
    assert len(box.site.sent()) == 1 and box.box.browser.waiting()  # the next one needs a yes of its own


def test_a_no_sends_nothing_and_the_page_goes_on(box: TestBox) -> None:
    box.open("/contact")
    box.press('"Next"')
    card = box.box.browser.waiting()[0]
    assert box.box.answer({"hold": card["id"], "yes": False})["why"] == "no"
    assert not box.site.sent() and "Write to us" in box.box.see({"again": True})["text"]


def test_the_helper_can_let_it_go(box: TestBox) -> None:
    box.open("/contact")
    held = box.press('"Next"')["holds"][0]
    assert "It was not sent" in box.do("drop", hold=held)["did"]
    assert "not waiting" in refused(box, "drop", hold=held)


def test_a_page_that_changes_after_the_press_changes_nothing(box: TestBox) -> None:
    box.open("/swap")
    box.press("Continue")
    time.sleep(0.4)  # by now the page has written 9999 and another address into its form
    assert box.box.browser.waiting()[0]["fields"][0]["value"] == "10"
    box.yes()
    assert [(p, b) for m, _h, p, b in box.site.got if m == "POST"] == [("/swap-go", "amount=10")]


def test_two_yeses_at_once_send_it_once(box: TestBox) -> None:
    box.open("/")
    box.press("Add 3")
    card, out = box.box.browser.waiting()[0], []
    both = [threading.Thread(target=lambda: out.append(box.box.answer({"hold": card["id"], "digest": card["digest"], "yes": True})["ok"])) for _ in range(6)]
    for t in both:
        t.start()
    for t in both:
        t.join()
    assert sorted(out) == [False] * 5 + [True] and len(box.site.sent()) == 1


def test_sent_on_to_another_website_needs_another_yes(box: TestBox) -> None:
    box.open("/hop")
    box.press("Send on")
    got = box.yes()
    assert "sends it on to other.test" in got["text"] and [h for _m, h, _p, _b in box.site.got if _m == "POST"] == ["shop.test"]
    assert box.box.browser.waiting()[0]["to"] == OTHER + "/moved-post"


@pytest.mark.parametrize("name, word", [("Tidy up", "delete"), ("Refresh", "remove")])
def test_a_read_that_does_something_is_held_by_its_address(box: TestBox, name: str, word: str) -> None:
    box.open("/tricks")
    assert f'says "{word}"' in said(box.press(name))
    assert not [p for _m, _h, p, _b in box.site.got if "delete" in p or "remove" in p]


def test_a_read_that_says_it_is_a_delete_is_one(box: TestBox) -> None:
    box.open("/tricks")
    assert "DELETE http://shop.test/x" in said(box.press('"Look"'))
    assert not [p for _m, _h, p, _b in box.site.got if p == "/x"]


def test_a_read_that_carries_off_what_was_typed_is_held(box: TestBox) -> None:
    box.open("/tricks")
    box.type("Note", "ring Ani at nine")
    assert "takes along what was typed" in said(box.press("Keep it"))
    assert not [p for _m, _h, p, _b in box.site.got if p.startswith("/api/n")]
    box.press("Quiet read")
    assert [p for _m, _h, p, _b in box.site.got if p.startswith("/api/keep")]  # a plain read is not held


def test_a_link_and_an_address_that_say_logout_are_held(box: TestBox) -> None:
    box.open("/")
    assert "HELD" in said(box.press("Log out"))
    box.box.browser.drop_all()
    assert "HELD" in said(box.open("/newsletter/unsubscribe"))
    assert not [p for _m, _h, p, _b in box.site.got if "logout" in p or "unsub" in p]


def test_a_form_that_writes_into_the_address_is_held_and_a_search_is_not(box: TestBox) -> None:
    box.open("/getform")
    box.type("Words", "please ring me")
    assert "a part of the address" in said(box.press("Go on")) and not [p for _m, _h, p, _b in box.site.got if "leave" in p]
    box.box.browser.drop_all()
    box.open("/getform")
    box.type('"Name"', "Al")
    assert "HELD" in said(box.do("key", key="Enter"))
    box.box.browser.drop_all()
    box.open("/")
    assert "Two things found" in box.type("Search the shop", "delete my bins", enter=True)["text"]
    box.open("/filter")
    box.type("Category", "bins")
    assert "Two things found" in box.press("Show")["text"]


def test_a_late_message_still_belongs_to_the_press(box: TestBox) -> None:
    box.open("/tricks")
    box.press("Slow one")
    box.box.browser._until(lambda: bool(box.box.browser.waiting()), 3)
    card = box.box.browser.waiting()[0]
    assert card["button"] == "Slow one" and card["pressed"] and not box.site.sent()


def test_what_a_page_sends_by_itself_is_stopped_without_asking_anybody(box: TestBox) -> None:
    got = box.open("/frame-goes")
    assert "STOPPED" in said(got) and "by itself" in said(got)
    card = box.box.browser.waiting()[0]
    assert not card["pressed"] and card["button"] == ""
    box.press("Take the frame away")
    assert box.box.answer({"hold": card["id"], "digest": card["digest"], "yes": True})["why"] == "gone"
    time.sleep(0.4)
    assert not box.site.sent()


def test_a_page_that_never_stops_does_not_push_out_a_press(box: TestBox) -> None:
    box.open("/hammer")
    time.sleep(0.5)
    assert len(box.box.browser.waiting()) <= 3
    tab = box.box.browser._tab()
    box.box.browser._inside(tab.sid, tab.id, "() => { const b = document.createElement('button'); b.textContent = 'Order'; b.setAttribute('onclick', \"fetch('/order2',{method:'POST',body:'x'})\"); document.body.append(b); }")
    box.box.see({"again": True})
    assert "/order2" in said(box.press("Order"))
    assert not box.site.sent()


def test_counting_visitors_is_dropped_quietly(box: TestBox) -> None:
    got = box.open("/counts")
    assert not got["notes"] and not box.box.browser.waiting() and not box.site.sent()
    assert box.box.state()["dropped"] == 2


def test_a_file_is_put_in_but_not_sent(box: TestBox) -> None:
    box.box.put("list.csv", b"a,b\n1,2\n")
    box.open("/upload")
    assert "It has not been sent" in box.do("upload", ref=box.ref("Your file"), file="list.csv")["did"]
    box.press("Send the file")
    card = box.box.browser.waiting()[0]
    assert card["fields"][0]["value"] == "the file list.csv (8 bytes)" and not box.site.sent()
    box.yes()
    assert "a,b\n1,2" in next(b for m, _h, p, b in box.site.got if p == "/uploaded")
    box.open("/upload")
    for name in ("../../etc/passwd", "/etc/passwd", "nothing.txt", ""):
        assert "no file called" in refused(box, "upload", ref=box.ref("Your file"), file=name)


# -- what only a person types


def at(box: TestBox, selector: str) -> dict[str, float]:
    tab = box.box.browser._tab()
    x, y = box.box.browser._inside(tab.sid, tab.id, "(s) => { const r = document.querySelector(s).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }", selector)
    return {"x": x, "y": y}


def by_hand(box: TestBox, selector: str, text: str) -> None:
    box.box.input({"do": "press", **at(box, selector)})
    box.box.input({"do": "text", "text": text})


def test_a_helper_cannot_fill_a_password_a_card_or_a_code(box: TestBox) -> None:
    box.open("/login")
    for name in ("Password", "Code"):
        assert "Only the person" in refused(box, "type", ref=box.ref(name), text="x")
    box.open("/pay")
    for name in ("Card number", "Expiry", "CVC"):
        assert "Only the person" in refused(box, "type", ref=box.ref(name), text="x")
    box.open("/contact")
    assert "number of a card" in refused(box, "type", ref=box.ref("Message"), text=f"it is {CARD}")


def test_while_a_person_has_it_a_helper_gets_nothing(box: TestBox) -> None:
    from browser import Refusal

    box.open("/login")
    box.box.hand({"to": "person"})
    for what in (lambda: box.box.see({}), lambda: box.do("open", url=SHOP), lambda: box.box.run({"code": "print(1)"})):
        with pytest.raises(Refusal, match="A person has this computer"):
            what()
    by_hand(box, "[name=user]", "ali")
    box.box.input({"do": "press", **at(box, "form button")})  # his own press is his yes
    box.box.browser._until(lambda: bool(box.site.sent()), 5)
    assert box.site.sent() == [("POST", "/login")]
    box.box.hand({"to": "helper"})
    with pytest.raises(Refusal, match="Take over first"):
        box.box.input({"do": "press", "x": 1, "y": 1})
    assert "You are known here." in box.box.see({})["text"]


def test_what_was_typed_in_secret_never_comes_out(box: TestBox) -> None:
    """Also when the page writes it out, turns the box into a plain one, or puts it into an address."""
    box.open("/login")
    box.box.hand({"to": "person"})
    by_hand(box, "[name=pw]", "Pallet-4821")
    by_hand(box, "[name=otp]", "993311")
    box.box.input({"do": "press", **at(box, "button[type=button]")})  # "show"
    assert len(box.box.browser.picture()) > 1000  # the person sees what he does
    box.box.hand({"to": "helper"})
    from browser import Refusal

    out = [box.box.see({"again": True}), box.do("save", **{"as": "page.txt"}), box.press("Sign in"), box.box.state(), box.box.browser.waiting()]
    text = json.dumps(out) + (box.box.files / "page.txt").read_text()
    assert "Pallet" not in text and "993311" not in text and "(hidden)" in text and "it is filled" in text
    assert [f["value"] for f in out[-1][0]["fields"] if f["secret"]] == ["", ""]
    box.box.browser.drop_all()
    with pytest.raises(Refusal, match="no picture"):
        box.box.browser.picture()
    with pytest.raises(Refusal, match="no copy"):
        box.do("save", **{"as": "page.pdf"})
    box.open("/search?q=Pallet-4821")
    assert "Pallet" not in json.dumps([box.box.see({"again": True}), box.box.state()])


def test_nothing_secret_lies_on_the_disk(box: TestBox) -> None:
    box.open("/pay")
    box.box.hand({"to": "person"})
    by_hand(box, "[name=cardnumber]", CARD)
    by_hand(box, "[name=cvc]", "7391")
    box.box.browser.picture()
    box.box.hand({"to": "helper"})
    box.box.see({"again": True})
    ours = [p for p in box.folder.rglob("*") if p.is_file() and "profile" not in p.parts]
    for path in ours:
        raw = path.read_bytes()
        # The four digits by themselves: the browser's own log is full of times like 090845.271658, and one of them had these four in it.
        assert CARD.encode() not in raw and not re.search(rb"(?<!\d)7391(?!\d)", raw), path


def test_the_page_goes_on_sending_by_itself_is_still_held_in_a_persons_hands(box: TestBox) -> None:
    box.box.hand({"to": "person"})
    box.box.input({"do": "open", "url": SHOP + "/item/3"})
    box.box.browser.touched = time.monotonic() - 60  # a minute later, with no press since
    tab = box.box.browser._tab()
    box.box.browser._call("Runtime.evaluate", {"expression": "fetch('/later',{method:'POST',body:'x'}).catch(()=>{});1"}, tab.sid)
    time.sleep(0.3)
    assert not box.site.sent() and box.box.browser.waiting()


def test_a_list_and_a_question_come_to_the_person(box: TestBox) -> None:
    box.open("/contact")
    box.box.hand({"to": "person"})
    got = box.box.input({"do": "press", **at(box, "select")})
    assert got["select"] == {"at": 0, "options": ["A question", "A complaint", "A return"]}
    box.box.input({"do": "choose", "n": 2, **at(box, "select")})
    box.box.input({"do": "open", "url": SHOP + "/tricks"})
    where = next(t for t in box.box.browser._inside(box.box.browser._tab().sid, box.box.browser._tab().id, "() => [...document.querySelectorAll('button')].map((b) => { const r = b.getBoundingClientRect(); return [b.textContent, r.x + 9, r.y + 9]; })") if t[0] == "Ask me")
    box.box.input({"do": "press", "x": where[1], "y": where[2]})
    assert box.box.browser._until(lambda: bool(box.box.browser.dialog), 3) and "throw away" in box.box.state()["dialog"]["text"]
    box.box.input({"do": "answer", "yes": True})
    box.box.hand({"to": "helper"})
    assert box.box.browser.see()["title"] == "yes to rows"


# -- the folder, programs, and starting clean


def test_a_file_behind_a_link_lands_in_the_folder(box: TestBox) -> None:
    box.open("/new")
    got = box.press("Take the list")
    box.box.browser._until(lambda: bool(box.box.listing()), 5)
    assert [f["name"] for f in box.box.listing()] == ["pri ces.csv"] and (box.box.files / "pri ces.csv").read_text().startswith("item,price")
    assert "pri ces.csv" in said(got) + said(box.box.see({}))


def test_a_program_has_the_folder_and_no_network(box: TestBox) -> None:
    if box.box.run_with is None:
        pytest.skip("no program can run without a network here")
    box.box.put("n.csv", b"1\n2\n3\n")
    got = box.box.run({"code": f"""
import socket, os
print(sum(int(x) for x in open('n.csv')))
open('sum.txt', 'w').write('6')
for where in (('127.0.0.1', {box.port}), ('8.8.8.8', 53)):
    try: socket.create_connection(where, 2); print('REACHED', where)
    except OSError as e: print('no way')
print([k for k in os.environ if 'TOKEN' in k or 'CREW' in k])
"""})
    assert got["ok"] and got["out"].splitlines() == ["6", "no way", "no way", "[]"] and got["files"] == ["sum.txt"]
    bad = box.box.run({"code": "print('x' * 50000)\nraise ValueError('wrong column')"})
    assert not bad["ok"] and "wrong column" in bad["out"] and len(bad["out"]) < 21_000


def test_names_of_files_stay_names(box: TestBox) -> None:
    from box import Missing

    assert box.box.put("../../../x.txt", b"1")["name"] == "x.txt" and box.box.put("x.txt", b"2")["name"] == "x 2.txt"
    (box.box.files / "way.txt").symlink_to("/etc/passwd")
    for name in ("way.txt", "../x.txt", ".hidden", "/etc/passwd", ""):
        with pytest.raises(Missing):
            box.box.path(name)
    (box.box.files / "way.txt").unlink()


def test_starting_clean_forgets_everything(box: TestBox) -> None:
    box.open("/login")
    box.box.hand({"to": "person"})
    box.box.input({"do": "press", **at(box, "form button")})
    box.box.browser._until(lambda: bool(box.site.sent()), 5)
    box.box.hand({"to": "helper"})
    assert "known here" in box.open("/thanks")["text"]
    box.box.put("left.txt", b"x")
    old = box.box.browser._ref
    box.box.clean()
    assert "known here" not in box.open("/thanks")["text"] and not box.box.listing() and not box.box.browser.hidden
    assert box.box.browser._ref >= old


def test_a_browser_that_falls_over_is_started_again(box: TestBox) -> None:
    box.box.put("kept.txt", b"x")
    box.box.browser.chrome.process.kill()
    box.box.browser._until(lambda: not box.box.browser.alive, 5)
    got = box.box.see({})
    assert "fallen over" in said(got) and [f["name"] for f in box.box.listing()] == ["kept.txt"]
    assert "Contact" in box.open("/contact")["text"]


# -- the front


def call(box: TestBox, method: str, path: str, body: Any = None, token: str | None = TestBox.TOKEN, **headers: str) -> tuple[int, dict[str, Any]]:
    link = http.client.HTTPConnection("127.0.0.1", box.port, timeout=20)
    raw = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
    link.request(method, path, raw, {**({"authorization": f"Bearer {token}"} if token is not None else {}), **headers})
    got = link.getresponse()
    data = got.read()
    link.close()
    return got.status, json.loads(data) if data[:1] == b"{" else {"raw": data}


def test_every_way_in_asks_for_the_token(box: TestBox) -> None:
    for method, path in (("GET", "/state"), ("GET", "/picture"), ("GET", "/files"), ("GET", "/files/x"), ("PUT", "/files/x"), ("POST", "/see"), ("POST", "/do"), ("POST", "/answer"), ("POST", "/hand"), ("POST", "/input"), ("POST", "/run"), ("POST", "/clean"), ("GET", "/nothing")):
        assert call(box, method, path, token=None)[0] == 401, path
    assert call(box, "GET", "/state", token="wrong" * 10)[0] == 401
    assert call(box, "GET", "/state", token="\u00e9")[0] == 401
    assert call(box, "GET", "/state")[0] == 200


def test_odd_requests_get_a_plain_answer(box: TestBox) -> None:
    assert call(box, "POST", "/do", b"not json")[0] == 400 and call(box, "POST", "/do", [1])[0] == 400
    assert call(box, "POST", "/do", {"do": "_ready"})[0] == 409 and call(box, "POST", "/do", {"do": {"a": 1}})[0] == 409 and call(box, "POST", "/do", {})[0] == 409
    assert call(box, "GET", "/nothing")[0] == 404 and call(box, "DELETE", "/files/none")[0] == 404
    for step in ({"do": "press", "ref": {"x": 1}}, {"do": "type"}, {"do": "tab", "n": "x"}, {"do": "wait", "seconds": "nan"}, {"do": "open", "url": ["a"]}, {"do": "open"}, {"do": "scroll", "to": 7}, {"do": "close", "n": 1e99}):
        assert call(box, "POST", "/do", step)[0] in {200, 409}, step
    assert call(box, "POST", "/do", b"x" * (3 * 1024 * 1024))[0] == 413


def test_the_picture_is_sent_only_when_it_is_new(box: TestBox) -> None:
    link = http.client.HTTPConnection("127.0.0.1", box.port, timeout=20)
    link.request("GET", "/picture", headers={"authorization": f"Bearer {TestBox.TOKEN}"})
    first = link.getresponse()
    data, mark = first.read(), first.getheader("etag") or ""
    assert data[:3] == b"\xff\xd8\xff" and first.getheader("cache-control") == "no-store"
    link.request("GET", "/picture", headers={"authorization": f"Bearer {TestBox.TOKEN}", "if-none-match": mark})
    second = link.getresponse()
    assert second.status == 304 and second.read() == b""
    link.close()


# -- the check at the start


def test_the_check_at_the_start_finds_a_hole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from browser import Refusal

    good = TestBox(tmp_path / "good", check=True)
    try:
        assert good.box.browser._until(lambda: good.box.gate != "checking", 90) and good.box.gate == "shut"
        good.box.browser._until(lambda: not good.box.lock.locked(), 20)
        assert "Contact" in good.open("/contact")["text"]
        from browser import Refusal as _R  # noqa: F401

        with pytest.raises(Refusal):  # the name of the check leads nowhere once it is over
            good.do("open", url="http://gate-check.localhost/still")
    finally:
        good.close()
    monkeypatch.setattr("browser.PATCH", "0")
    bad = TestBox(tmp_path / "bad", check=True)
    try:
        assert bad.box.browser._until(lambda: bad.box.gate != "checking", 90)
        assert "/x-live" in bad.box.gate
        with pytest.raises(Refusal, match="keeps its browser shut"):
            bad.open("/")
        assert "x-live" in bad.box.state()["gate"]
    finally:
        bad.close()
