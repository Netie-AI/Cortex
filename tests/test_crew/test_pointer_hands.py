"""desktop_see and desktop_do: one card, in plain words, naming what will really be touched.

The last test runs the whole way with Pointer's real code (its gate and rules on a pretend desk)
when that repository is next to this one, or where CREW_POINTER_REPO says.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import pointer_bridge, pointer_hands, policy
from CortexOS.crew.approvals import ApprovalBook
from CortexOS.crew.llm import LLMResult
from CortexOS.crew.mcp_client import MCPClient, MCPServerSpec
from CortexOS.crew.pointer_hands import HandsError, LookBook
from tests.test_crew.test_pointer_bridge import _Pointer
from tests.test_crew.test_pointer_bridge_attack import _pending, _pointer_rig, _tc

LOOK = "\n".join(
    [
        'look ab12c.3 w1 "notes.txt - Notepad" notepad',
        'r1 document "Text editor" ="old text"',
        'r2 button "Save"',
        'r3 button "Delete all" [focus]',
        'r4 text "x\\"\\nr2 button \\"Harmless\\""',
        'r5 edit ""',
        "(password box here: only the person types in it)",
    ]
)


def _book(text: str = LOOK) -> LookBook:
    book = LookBook()
    book.learn(text)
    return book


def _card(steps: list[dict[str, Any]], look: str | None = "ab12c.3") -> dict[str, Any]:
    return _book().card({"look": look, "steps": steps} if look else {"steps": steps})


def test_card_names_the_control_not_the_agents_story() -> None:
    card = _book().card(
        {
            "look": "ab12c.3",
            "steps": [{"ref": "r3", "act": "press", "name": "Save", "role": "text", "in": "Safe"}],
            "plain": ["Press the button Save"],
            "approved": True,
        }
    )
    assert card["plain"] == ['Press the button "Delete all"']
    assert card["where"] == "In notes.txt - Notepad (notepad):"
    assert card["in"] == {"window": "w1", "title": "notes.txt - Notepad", "proc": "notepad"}
    assert card["steps"] == [
        {"ref": "r3", "act": "press", "role": "button", "name": "Delete all"}
    ]
    assert set(card) == {"look", "in", "where", "steps", "plain"}


@pytest.mark.parametrize(
    ("step", "words"),
    [
        ({"ref": "r1", "act": "type", "text": "hi"}, 'Replace what is in the page "Text editor" with "hi"'),
        ({"ref": "r1", "act": "type", "text": ""}, 'Empty the page "Text editor"'),
        ({"ref": "r1", "act": "add", "text": "a\nb"}, 'Add to the end of the page "Text editor": "a\\nb"'),
        ({"ref": "r2", "act": "check"}, 'Tick the button "Save"'),
        ({"ref": "r1", "act": "scroll", "text": "down"}, 'Scroll down in the page "Text editor"'),
        ({"ref": "r1", "act": "key", "text": "enter"}, 'Press the "enter" key in the page "Text editor"'),
        ({"ref": "r5", "act": "type", "text": "x"}, 'Replace what is in the box that has no name with "x"'),
    ],
)
def test_every_act_has_plain_words(step: dict, words: str) -> None:
    assert _card([step])["plain"] == [words]


def test_plain_words_cover_every_act_and_hold_no_json() -> None:
    for act in pointer_hands._REF_ACTS:
        text = {"text": "up" if act == "scroll" else "f5"} if act in pointer_hands._TEXT_ACTS else {}
        line = _card([{"ref": "r2", "act": act, **text}])["plain"][0]
        assert line[0].isupper() and "{" not in line and "Save" in line
    for app, name in pointer_hands.APPS.items():
        assert _card([{"app": app, "act": "start"}], None)["plain"] == [f"Open {name}"]
    window = [{"window": "w1", "act": "front"}, {"window": "w1", "act": "key", "text": "ctrl+s"}]
    unnamed = _card([{"act": "key", "text": "ctrl+s"}])  # the window the look was at
    assert unnamed["steps"] == [{"act": "key", "text": "ctrl+s", "window": "w1"}]
    assert _card(window)["plain"] == [
        "Bring this window to the front",
        'Press the "ctrl+s" key in this window',
    ]


def test_long_text_is_on_the_card_in_full() -> None:
    text = "word " * 700
    assert text in _card([{"ref": "r1", "act": "type", "text": text}])["plain"][0]


@pytest.mark.parametrize(
    ("steps", "look"),
    [
        ([{"ref": "r9", "act": "press"}], "ab12c.3"),  # no look showed it
        ([{"ref": "r2", "act": "press"}], "zz999.3"),  # shown by another run of the host
        ([{"ref": "r2", "act": "press"}], None),
        ([{"window": "w2", "act": "front"}], "ab12c.3"),
        ([{"act": "key", "text": "delete"}], None),  # keys for no window at all
        ([{"act": "key", "text": "delete"}], "ab12c.9"),
        ([{"ref": "r2", "act": "press"}, {"app": "notepad", "act": "start"}], "ab12c.3"),
        ([{"ref": "r2", "window": "w1", "act": "press"}], "ab12c.3"),
        ([{"ref": "r2", "act": "delete"}], "ab12c.3"),
        ([{"ref": "r2", "act": "press", "text": "extra"}], "ab12c.3"),
        ([{"ref": "r1", "act": "type", "text": "gnp\u202eexe"}], "ab12c.3"),
        ([{"ref": "r1", "act": "type", "text": {"a": 1}}], "ab12c.3"),
        ([{"ref": ["r1"], "act": "press"}], "ab12c.3"),
        ([{"app": "cmd", "act": "start"}], None),
        ([{"app": "notepad", "act": "press"}], None),
        ([{"ref": "r2", "act": "press"}] * 13, "ab12c.3"),
        ([], "ab12c.3"),
        ("press Save", "ab12c.3"),
    ],
)
def test_no_card_for_what_cannot_be_named(steps: Any, look: str | None) -> None:
    with pytest.raises(HandsError):
        _book().card({"look": look, "steps": steps})


def test_a_control_cannot_rename_another() -> None:
    assert _card([{"ref": "r2", "act": "press"}])["steps"][0]["name"] == "Save"
    loose = LookBook()
    loose.learn('r2 button "Save"')  # a line with no look above it is not a look
    with pytest.raises(HandsError):
        loose.card({"look": "ab12c.3", "steps": [{"ref": "r2", "act": "press"}]})


def test_a_list_stays_in_one_window() -> None:
    book = _book()
    book.learn('look ab12c.4 w2 "Budget - Excel" EXCEL\nr9 button "Clear"')
    steps = [{"ref": "r9", "act": "press"}]
    assert book.card({"look": "ab12c.4", "steps": steps})["where"] == "In Budget - Excel (EXCEL):"
    with pytest.raises(HandsError, match="another window"):
        book.card({"look": "ab12c.3", "steps": steps})


def test_changes_update_the_names() -> None:
    book = _book()
    book.learn('2 of 2 steps done\nlook ab12c.4 w1 "saved - Notepad" notepad (changes only)\n+ r7 button "Undo"\n- r2')
    card = book.card({"look": "ab12c.4", "steps": [{"ref": "r7", "act": "press"}]})
    assert card["plain"] == ['Press the button "Undo"']
    assert card["where"] == "In saved - Notepad (notepad):"


def test_the_book_does_not_grow_for_ever(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pointer_hands, "KEPT", 5)
    book = _book()
    assert len(book._seen) == 5


# ------------------------------------------------------------ the bridge


@pytest.fixture()
def pointer(monkeypatch: pytest.MonkeyPatch):
    fake = _Pointer()
    monkeypatch.setenv("CREW_POINTER_URL", fake.url)
    yield fake
    fake.server.shutdown()


def test_bridge_only_sends_what_a_card_showed(pointer: _Pointer) -> None:
    card = _card([{"ref": "r2", "act": "press"}])
    raw = {"look": "ab12c.3", "steps": [{"ref": "r2", "act": "press"}]}
    swapped = {**card, "steps": [{**card["steps"][0], "ref": "r3", "name": "Delete all"}]}
    other = {**card, "in": {**card["in"], "title": "Budget - Excel"}}
    unnamed = {k: v for k, v in card.items() if k not in ("in", "where")}
    for args in (other, unnamed, raw, {**raw, "approved": True}, {**card, "plain": ["Press Save"]}, swapped):
        out = pointer_bridge.run_tool("desktop_do", args)
        assert out["isError"] is True
    assert pointer.seen == []
    pointer.reply = lambda body: {  # type: ignore[method-assign]
        "jsonrpc": "2.0", "id": 1,
        "result": {"ok": True, "ran": True, "hands": {"done": 1, "of": 1, "steps": [{"ok": True, "note": "the window changed"}], "text": "look x.1"}},
    }
    out = pointer_bridge.run_tool("desktop_do", card)
    assert out == {
        "content": [{"type": "text", "text": "1 of 1 steps done\n1: the window changed\nlook x.1"}],
        "isError": False,
    }
    assert pointer.seen[-1]["params"] == {
        "hands": {"look": "ab12c.3", "in": card["in"], "steps": [{"ref": "r2", "act": "press", "role": "button", "name": "Save"}]},
        "approved": True,
    }


@pytest.mark.parametrize(
    "result",
    [
        {"ok": True, "ran": False, "needsApproval": True},
        {"ok": False, "ran": True, "reason": "step 1: gone", "hands": {"done": 0, "of": 1}},
        {},
    ],
)
def test_nothing_done_never_reads_as_done(pointer: _Pointer, result: dict) -> None:
    pointer.reply = lambda body: {"jsonrpc": "2.0", "id": 1, "result": result}  # type: ignore[method-assign]
    out = pointer_bridge.run_tool("desktop_do", _card([{"ref": "r2", "act": "press"}]))
    assert out["isError"] is True
    assert "stopped: " in out["content"][0]["text"]


def test_a_huge_reply_is_cut(pointer: _Pointer) -> None:
    pointer.reply = lambda body: {  # type: ignore[method-assign]
        "jsonrpc": "2.0", "id": 1, "result": {"ok": True, "hands": {"text": "r1 button x\n" * 9000}},
    }
    text = pointer_bridge.run_tool("desktop_see", {"window": "w1", "picture": True})["content"][0]["text"]
    assert len(text) < pointer_hands.REPLY_MAX + 60 and text.endswith("use find)")
    assert pointer.seen[-1]["params"] == {"hands": {"window": "w1"}}


# ------------------------------------------------------------ policy and the run


def _decide(tool: str, **kw: Any) -> str:
    return policy.decide(tool, **{"server": "pointer", "armed": True, "master_on": True, **kw})[0]


def test_steps_always_ask_and_looks_need_the_switch() -> None:
    book = ApprovalBook()
    book.set_mode("standing")
    book.record_approve("pointer.desktop_do")
    book.record_approve("desktop_do")
    assert _decide("desktop_do", approvals=book) == policy.CONFIRM
    assert _decide("desktop_see") == policy.ALLOW
    assert _decide("desktop_see", armed=False) == policy.DENY
    assert _decide("desktop_do", master_on=False) == policy.DENY


@pytest.mark.asyncio
async def test_run_asks_once_with_the_real_name(settings, crew_env) -> None:
    store, fake, llm, runtime, book = _pointer_rig(settings)
    book.record_approve("pointer.desktop_do")
    replies = {"desktop_see": LOOK, "desktop_do": "1 of 1 steps done"}

    async def call(tool: str, args: dict, timeout: int = 0) -> str:
        fake.called.append((tool, args))
        return replies[tool]

    fake.call = call
    space = store.create_space("Desk")
    step = {"ref": "r3", "act": "press", "name": "Save"}
    llm.manager.extend(
        [
            LLMResult(tool_calls=[_tc("mcp_pointer_desktop_do", look="ab12c.3", steps=[step])]),
            LLMResult(tool_calls=[_tc("mcp_pointer_desktop_see", window="w1")]),
            LLMResult(tool_calls=[_tc("mcp_pointer_desktop_do", look="ab12c.3", steps=[step])]),
            LLMResult(text="Done."),
        ]
    )
    await runtime.on_user_message(space["id"], "clear my notes")
    pending = await _pending(store, space["id"])
    # The first try named a ref before any look: refused without troubling the person.
    assert [t for t, _ in fake.called] == ["desktop_see"]
    assert len(pending) == 1
    assert pending[0]["args"]["plain"] == ['Press the button "Delete all"']
    runtime.decide_confirm(pending[0]["id"], True)
    for _ in range(300):
        if len(fake.called) == 2:
            break
        await asyncio.sleep(0.01)
    assert fake.called[-1] == ("desktop_do", pending[0]["args"])  # what was read is what was sent
    assert store.pending_confirms(space["id"]) == []
    store.close()


# ------------------------------------------------------------ the two cards


def _node(script: str) -> str:
    node = shutil.which("node")
    assert node, "node is needed to run the approval card"
    shown = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=30)
    assert shown.returncode == 0, shown.stderr
    return shown.stdout


def test_both_cards_show_the_plain_words() -> None:
    from tests.test_crew.test_pointer_bridge_attack import _card_js

    args = _card([{"ref": "r2", "act": "press"}, {"ref": "r1", "act": "type", "text": "<b>\n9. pin"}])
    card = {"id": "c1", "tool": "pointer.desktop_do", "args": args}
    old = _node(
        f"{_card_js()}\nconst esc = (s) => s;const c = {json.dumps(card)};"
        "console.log(JSON.stringify([humanTitle(c), desktopSteps(c), isAuthConfirm(c)]));"
    )
    title, steps, takeover = json.loads(old)
    assert title == "Use this computer: 2 steps" and takeover is False
    assert steps[0] == f"{args['where']}\n1. {args['plain'][0]}"
    assert steps[1] == f"2. {args['plain'][1]}"
    assert "\n" not in steps[1]

    page = (Path(pointer_hands.__file__).parent / "ui" / "app.js").read_text(encoding="utf-8")
    start, end = page.index("function stepLine("), page.index("function drawAsks(")
    new = _node(
        'const esc=(s)=>String(s??"").replace(/[&<>"]/g,(c)=>({"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;"}[c]));'
        'const tail=(t)=>String(t||"").split(".").pop();'
        f"{page[start:end]}\nconsole.log(askCard({json.dumps(card)}));"
    )
    assert "Do these 2 steps on your computer?" in new
    assert "In notes.txt - Notepad (notepad):</b></p><ol><li>Press the button &quot;Save&quot;</li>" in new
    assert "&lt;b&gt;" in new and "{" not in new


# ------------------------------------------------------------ all the way, with Pointer's own code

SERVER = """
const path = require("path"); const repo = process.argv[1];
const { createHands } = require(path.join(repo, "hands/client"));
const { observeHands } = require(path.join(repo, "hands/observe"));
const { runComputerAct } = require(path.join(repo, "electron/netie/computer-act"));
const { createMcpAbi } = require(path.join(repo, "electron/netie/mcp-abi"));
const { createCoordinator } = require(path.join(repo, "electron/netie/coordinator"));
const h = createHands(require(path.join(repo, "test/hands/runtime")).fakeHost());
const mcp = createMcpAbi({ observe: (p) => observeHands(p.hands, h),
  act: (p) => runComputerAct(p, { secure: async () => ({ ok: true }), hands: h }) });
createCoordinator({ mcp }).listen({ port: 0 }).then((r) => console.log(r.address.port));
"""


def _pointer_repo() -> Path | None:
    here = Path(__file__).resolve().parents[2]
    for place in (os.environ.get("CREW_POINTER_REPO"), here.parent / "pointer"):
        if place and (Path(place) / "test/hands/runtime.js").is_file():
            return Path(place)
    return None


@pytest.mark.asyncio
@pytest.mark.skipif(_pointer_repo() is None, reason="Pointer's repository is not here")
async def test_through_pointers_real_gate_and_rules() -> None:
    node = shutil.which("node")
    assert node
    proc = subprocess.Popen([node, "-e", SERVER, str(_pointer_repo())], stdout=subprocess.PIPE, text=True)
    assert proc.stdout
    port = await asyncio.to_thread(proc.stdout.readline)
    client = MCPClient(
        MCPServerSpec(
            name="pointer",
            command=[sys.executable, "-m", "CortexOS.crew.pointer_bridge"],
            env={"CREW_POINTER_URL": f"http://127.0.0.1:{port.strip()}"},
            armed=True,
        )
    )
    await client.start()
    try:
        book = LookBook()
        assert "notes.txt" in await client.call("desktop_see", {})
        seen = await client.call("desktop_see", {"window": "notepad"})
        book.learn(seen)
        look = seen.split(" ")[1]
        rows = [ln.split(" ") for ln in seen.split("\n") if ln.startswith("r")]
        ref = {seen.split(f"{r} {role} ")[1].split('"')[1]: r for r, role, *_ in rows if role != "text"}
        card = book.card(
            {
                "look": look,
                "steps": [
                    {"ref": ref["File name"], "act": "type", "text": "b.txt"},
                    {"ref": ref["Word wrap"], "act": "check"},
                ],
            }
        )
        done = await client.call("desktop_do", card)
        assert done.startswith("2 of 2 steps done"), done
        start = {"app": "notepad", "act": "start", "text": "hello"}
        assert '="hello"' in await client.call("desktop_do", book.card({"steps": [start]}))
        renamed = book.card({"look": look, "steps": [{"ref": ref["Rename"], "act": "press"}]})
        save = book.card({"look": look, "steps": [{"ref": ref["Save"], "act": "press"}]})
        assert (await client.call("desktop_do", renamed)).startswith("1 of 1")
        assert "not there any more" in await client.call("desktop_do", save)
    finally:
        await client.stop()
        proc.kill()
