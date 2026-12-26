"""Only a person works in Netie's own window: a helper's hands are refused there, and a press while they move counts for nothing."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import mcp_client, pointer_bridge, pointer_hands, runtime
from CortexOS.crew.pointer_hands import HandsError, LookBook, ours
from tests.crew_mail_fake import SPACE, World
from tests.test_crew_mail_send import PAGE, draft_of, press

BODY = '\nr1 button "Send"\nr2 edit "Subject"'


@pytest.fixture(autouse=True)
def still(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pointer_hands, "_moved", 0.0)
    monkeypatch.setattr(pointer_hands, "_moving", 0)
    monkeypatch.setattr(pointer_hands, "_own", {"127.0.0.1:18797", "netie-pc.office.example:8790"})


def card(title: str, proc: str = "chrome", body: str = BODY, **step: Any) -> dict[str, Any]:
    book = LookBook()
    book.learn(f'look ab12c.3 w1 {pointer_hands._quote(title)} {proc}{body}')
    return book.card({"look": "ab12c.3", "steps": [step or {"ref": "r1", "act": "press"}]})


OURS = [
    ("Mail - Netie", "msedge"), ("Netie", "chrome"), ("Netie - Mail - Netie", "chrome"), ("Mail - Netie - Google Chrome", "chrome"), ("Mail - Netie \u2014 Mozilla Firefox", "firefox"), ("(3) Mail - Netie - Google Chrome", "chrome"),
    ("Mail - Netie and 4 more pages - Personal - Microsoft\u200b Edge", "msedge"), ("mail - NETIE", "brave"), ("Mail - Ne\u200btie - Google Chrome", "chrome"), ("Cortex Crew - Google Chrome", "chrome"), ("Today - Netie | Vivaldi", "vivaldi"),
    ("127.0.0.1:18797/app#/mail - Google Chrome", "chrome"), ("http://localhost:9999/app - Opera", "opera"), ("netie-pc.office.example:8790 - Google Chrome", "chrome"),
]  # fmt: skip
OTHERS = [
    ("notes.txt - Notepad", "notepad"), ("Inbox - Outlook", "outlook"), ("Netie proposal.docx - Word", "winword"), ("Offer to Netie Sdn Bhd - Google Chrome", "chrome"), ("127.0.0.1:5000/app2 - Google Chrome", "chrome"), ("Budget 2027 - Excel", "excel"),
    ("Our work with netie-like tools - Google Chrome", "chrome"),
]  # fmt: skip


@pytest.mark.parametrize(("title", "proc"), OURS)
@pytest.mark.parametrize("step", [{"ref": "r1", "act": "press"}, {"window": "w1", "act": "key", "text": "enter"}, {"window": "w1", "act": "front"}, {"ref": "r2", "act": "type", "text": "x"}])
def test_no_card_is_made_for_our_own_window(title: str, proc: str, step: dict[str, Any]) -> None:
    with pytest.raises(HandsError, match="Netie's own window"):
        card(title, proc, **step)


@pytest.mark.parametrize(("title", "proc"), OTHERS)
def test_other_windows_are_worked_in_as_before(title: str, proc: str) -> None:
    assert card(title, proc)["plain"] == ['Press the button "Send"']


def test_a_window_whose_address_bar_shows_this_app() -> None:
    """A title can be anything. What the address bar holds counts too."""
    for value in ("127.0.0.1:18797/app#/mail", "https://netie-pc.office.example:8790/", "localhost:4000/app#/mail/3"):
        with pytest.raises(HandsError, match="own window"):
            card("Untitled - Google Chrome", body=f'\nr7 edit "Address and search bar" ="{value}"' + BODY)
    assert card("Untitled - Google Chrome", body='\nr7 edit "Address and search bar" ="shop.example/app#/mail"' + BODY)


@pytest.mark.parametrize("step", [{"ref": "r5", "act": "press"}, {"ref": "r6", "act": "press"}, {"ref": "r7", "act": "type", "text": "127.0.0.1:18797/app#/mail"}, {"ref": "r7", "act": "add", "text": "http://localhost:4000/app"}])
def test_no_way_there_from_another_window(step: dict[str, Any]) -> None:
    body = '\nr5 tab "Mail - Netie"\nr6 button "Netie - 1 running window"\nr7 edit "Address and search bar" ="shop.example"'
    with pytest.raises(HandsError, match="own window"):
        card("Shop - Google Chrome", body=body, **step)
    assert card("Budget - Excel", "excel", body='\nr7 edit "Cell"', ref="r7", act="type", text="Netie")["plain"]  # the word itself may be typed


def test_the_bridge_refuses_it_again_after_a_yes() -> None:
    where = {"window": "w1", "title": "Mail - Netie", "proc": "chrome"}
    steps = [{"ref": "r1", "act": "press", "role": "button", "name": "Send"}]
    sent = {"look": "ab12c.3", "in": where, "where": "In Mail - Netie (chrome):", "steps": steps, "plain": ['Press the button "Send"']}
    assert "own window" in pointer_bridge.run_tool("desktop_do", sent)["content"][0]["text"]


@pytest.mark.parametrize("args", [{"instruction": "click Send in Netie"}, {"actions": [{"type": "focus", "title": "Mail - Netie"}]}, {"actions": [{"type": "open", "url": "http://127.0.0.1:18797/app"}]}, {"actions": [{"type": "type", "value": "127.0.0.1:18797/app"}]}])
def test_the_older_hand_is_refused_when_it_names_us(args: dict[str, Any]) -> None:
    with pytest.raises(pointer_bridge.BridgeError, match="own window"):
        pointer_bridge.one_request(args)
    assert pointer_bridge.one_request({"actions": [{"type": "click", "x": 4, "y": 5}, {"type": "type", "value": "Netie"}]})


def test_the_titles_are_the_ones_the_pages_set() -> None:
    ui = Path(pointer_hands.__file__).parent / "ui"
    assert '.title + " - Netie"' in (ui / "company.js").read_text(encoding="utf-8")
    for name in ("app.html", "index.html"):
        text = (ui / name).read_text(encoding="utf-8")
        assert ours(text.split("<title>")[1].split("</title>")[0]), name


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    for name in ("CREW_AUDIENCE", "CREW_DMS_SPACE", "CREW_MAIL_TEST_HOSTS", "CREW_MAIL_CA"):
        monkeypatch.setenv(name, "")
    made = World(tmp_path)
    made.connect()
    made.here.undo_s = 0
    made.here.sync(1)
    made.here.ready()
    yield made
    made.close()


def test_a_click_at_a_position_while_a_helper_moves_the_mouse_sends_nothing(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """``pointer_act`` clicks where it is told and sees no window. The browser calls that click a real one."""
    page = TestClient(world.app)
    draft = ready_draft(page, world)
    client = mcp_client.MCPClient(mcp_client.MCPServerSpec(name="pointer", command=["x"]))
    client._proc, client.status = object(), "ready"  # type: ignore[assignment]
    got: list[Any] = []

    async def request(_method: str, params: dict[str, Any]) -> dict[str, Any]:
        got.append(press(page, draft))
        return {"content": []}

    monkeypatch.setattr(client, "_request", request)
    with pointer_hands.hands_for("pointer_act"):
        asyncio.run(client.call("pointer_act", {"actions": [{"type": "click", "x": 700, "y": 700}]}))
    got.append(press(page, draft))  # it was still on its way when the call came back
    assert [g.status_code for g in got] == [409, 409] and "may not be yours" in got[0].json()["detail"]
    assert not world.here.store.rows("SELECT 1 FROM outbox")
    monkeypatch.setattr(pointer_hands, "QUIET_S", 0.0)
    world.here.undo_s = 60  # so that there is still time to take it back
    with pointer_hands.hands_for("pointer_observe"):  # looking presses nothing
        asyncio.run(client.call("pointer_observe", {}))
    sent = got[-1]
    assert sent.status_code == 200
    with pointer_hands.at_work():  # taking back is always possible
        assert page.post(f"/crew/mail/sends/{sent.json()['items'][0]['send']['id']}/undo", json={}, headers={**PAGE, "x-netie-company": SPACE}).status_code == 200


def test_every_outside_tool_is_called_with_its_hands_marked() -> None:
    """A server that drives the screen is marked for everyone. The other two ways are in test_press_hold.py."""
    source = Path(runtime.__file__).read_text(encoding="utf-8")
    assert source.count("client.call(") == 1
    assert re.search(
        r'if pointer_hands\.drives_screen\(server, spec, getattr\(client, "tools", \[\]\)\):\n\s+held = pointer_hands\.hands_for\(real_tool\)\n'
        r".*?held = nullcontext\(\)\n.*?held = pointer_hands\.in_room\(ctx\.space_id\)\n"
        r"\s+with held:\n\s+outcome = await client\.call\(real_tool, args\)",
        source,
        re.S,
    )


def ready_draft(page: TestClient, world: World) -> dict[str, Any]:
    draft = draft_of(page, world, "INV-2041")
    return page.patch(f"/crew/mail/drafts/{draft['id']}", json={"version": draft["version"], "body": "Salam Farid."}).json()
