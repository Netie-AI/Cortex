"""``save_as``: code writes the rows of an answer down. What it may not do is take the place of somebody's file, or go on after Stop."""

from __future__ import annotations

import asyncio
import csv
import json
import shutil
import threading
import time
import tracemalloc
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import business_ask, table_calc
from CortexOS.crew.llm import LLMResult, ToolCall
from CortexOS.crew.sandbox_settings import TEAMMATE_WS_WORKTREE
from CortexOS.crew.workspace import Made, SpaceWorkspace, workspace_for
from tests.crew_team_fake import call
from tests.test_crew.conftest import wait_run_done
from tests.test_crew_jobs import shop  # noqa: F401

PEOPLE = "name,phone,owed\nSeri,+60123456789,10\nTembusu,+60129999999,59\nAra,+60121111111,7\n"


@pytest.fixture()
def ws(tmp_path: Path) -> SpaceWorkspace:
    return workspace_for(tmp_path, "s1")


def asks(tool: str, **args: Any) -> LLMResult:
    return LLMResult(tool_calls=[ToolCall(id=str(len(args)), name=tool, args=args)])


@pytest.mark.asyncio
async def test_a_file_that_somebody_brought_stays_as_it_is(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """On 27 Dec 2026 "who owes more than RM 9", saved as customers.csv, left two of three people there, without the column of what they owe."""
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    space = rig.store.create_space("Sales")["id"]
    folder = workspace_for(rig.settings.data_dir, space)
    folder.write("customers.csv", PEOPLE)
    folder.write("Sales 2026.csv", "who,owed\nSeri,1000\n")
    sql = "SELECT name, phone FROM customers WHERE owed > 9"
    rig.llm.manager += [
        asks("table_calc", sql=sql, save_as="customers.csv"),
        asks("table_calc", sql=sql, save_as="./Customers.CSV"),
        asks("table_calc", sql="SELECT 69 AS owed", save_as="sales_2026.csv"),
        asks("table_calc", sql=sql, save_as="over-9.csv"),
        asks("table_calc", sql=sql + " ORDER BY name DESC", save_as="over-9.csv"),
        asks("table_calc", sql="SELECT name FROM over_9", save_as="over-9.csv"),
        LLMResult(text="Two people owe more than RM 9."),
    ]
    await rig.runtime.on_user_message(space, "who owes more than RM 9?")
    await wait_run_done(rig.runtime, space)
    told = [m["content"].splitlines()[0:2] for m in rig.llm.calls[-1]["messages"] if m["role"] == "tool"]
    assert told[0] == ["DENIED: customers.csv is there already and stays as it is. Save under another name"]
    assert told[1] == ["DENIED: customers.csv is the table customers already. Save under another name"]
    assert told[2] == ["DENIED: Sales 2026.csv is the table sales_2026 already. Save under another name"], "a sum over sales_2026 would have read the old file"
    assert "(wrote over-9.csv" in told[3][1] and "(wrote over-9.csv" in told[4][1], "its own file can be written again"
    assert told[5] == ["DENIED: over-9.csv is there already and stays as it is. Save under another name"], "but not out of itself"
    assert {p.name: p.read_text("utf-8") for p in folder.root.iterdir()} == {
        "customers.csv": PEOPLE,
        "Sales 2026.csv": "who,owed\nSeri,1000\n",
        "over-9.csv": "name,phone\nTembusu,+60129999999\nSeri,+60123456789\n",
    }


ONLY = "SELECT 'x' AS only"
CLEAN = asks("spawn_agent", name="Cleaner", role="cleans lists", brief="Goal: only who owes more than RM 9. Read: customers.csv. Save: customers.csv. Done when: it is clean.", output="customers.csv")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("lead", "helper", "left"),
    [
        ([asks("ws_edit", path="customers.csv", old="nothing like this", new="x"), asks("table_calc", sql=ONLY, save_as="customers.csv")], [], PEOPLE),
        ([asks("ws_edit", path="customers.csv", old="Ara,", new="Ara Sdn,"), asks("table_calc", sql=ONLY, save_as="customers.csv")], [], PEOPLE.replace("Ara,", "Ara Sdn,")),
        ([asks("ws_write", path="customers.csv", content="x" * (256 * 1024 + 1)), asks("table_calc", sql=ONLY, save_as="customers.csv")], [], PEOPLE),
        ([CLEAN, asks("wait_for_replies")], [asks("table_calc", sql="SELECT name, phone FROM customers WHERE owed > 9", save_as="over-9.csv"), asks("table_calc", sql="SELECT * FROM over_9", save_as="customers.csv"), LLMResult(text="It is clean.")], PEOPLE),
        ([asks("ws_write", path="customers.csv", content="name\nMine\n"), asks("table_calc", sql=ONLY, save_as="customers.csv")], [], "only\nx\n"),
    ],
    ids=["an edit that failed", "an edit that worked", "a text that was too long", "its brief names it", "it wrote all of it"],
)
async def test_who_wanted_a_file_has_not_made_it(rig: Any, monkeypatch: pytest.MonkeyPatch, lead: list[LLMResult], helper: list[LLMResult], left: str) -> None:
    """A helper had a right to a name from the moment it wanted it, and not from what it made. So "clean customers.csv" lost a column."""
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    space = rig.store.create_space("Sales")["id"]
    folder = workspace_for(rig.settings.data_dir, space)
    folder.write("customers.csv", PEOPLE)
    rig.llm.manager += [*lead, LLMResult(text="Done.")]
    rig.llm.teammate += helper
    await rig.runtime.on_user_message(space, "who owes more than RM 9?")
    await wait_run_done(rig.runtime, space)
    assert folder.resolve("customers.csv").read_text("utf-8") == left


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", ["ask_business", "table_calc"])
async def test_nothing_is_written_after_stop(rig: Any, monkeypatch: pytest.MonkeyPatch, tool: str) -> None:
    """The thread that asks the data cannot be stopped. It took up to 150 seconds, and then the file came all the same."""
    for name, value in {"CREW_AUDIENCE": "customer", "CREW_DMS_URL": "http://127.0.0.1:9", "CREW_DMS_SPACE": "s"}.items():
        monkeypatch.setenv(name, value)
    began, go_on, left = threading.Event(), threading.Event(), threading.Event()
    real = table_calc.Keeper.__call__

    def slow(*_: Any, **__: Any) -> Any:
        began.set()
        go_on.wait(5)
        return {"text": "Two customers.", "rows": [{"a": 1}, {"a": 2}]} if tool == "ask_business" else []

    def keep(self: Any, table: str) -> str:
        try:
            return real(self, table)
        finally:
            left.set()

    monkeypatch.setattr(table_calc.Keeper, "__call__", keep)
    monkeypatch.setattr(business_ask, "reply", slow)
    if tool == "table_calc":
        monkeypatch.setattr(table_calc, "_tables", slow)
    space = rig.store.create_space("Sales")["id"]
    folder = workspace_for(rig.settings.data_dir, space)
    rig.llm.manager += [asks(tool, **({"question": "who?"} if tool == "ask_business" else {"sql": "SELECT 1 AS a"}), save_as="late.csv"), LLMResult(text="Done.")]
    await rig.runtime.on_user_message(space, "who owes us?")
    assert await asyncio.to_thread(began.wait, 5)
    rig.runtime.cancel_run(rig.runtime._space_run[space])
    await wait_run_done(rig.runtime, space)
    go_on.set()
    await asyncio.to_thread(left.wait, 1)
    assert list(folder.root.iterdir()) == []


@pytest.mark.asyncio
async def test_nothing_is_written_when_stop_comes_between_the_look_and_the_writing(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The look at all tables of a full folder takes a moment. 1 of 47 stops fell into it, and the file was written."""
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    began, go_on, looks, look = threading.Event(), threading.Event(), [], table_calc.Keeper.why_not

    def slow(self: Any) -> str:
        said = look(self)
        if threading.current_thread() is not threading.main_thread():
            looks.append(said)
            if len(looks) == 2:  # the last one before the writing
                began.set()
                go_on.wait(5)
        return said

    monkeypatch.setattr(table_calc.Keeper, "why_not", slow)
    space = rig.store.create_space("Sales")["id"]
    rig.llm.manager += [asks("table_calc", sql=ONLY, save_as="late.csv"), LLMResult(text="Done.")]
    await rig.runtime.on_user_message(space, "save it")
    assert await asyncio.to_thread(began.wait, 5)
    rig.runtime.cancel_run(rig.runtime._space_run[space])
    await wait_run_done(rig.runtime, space)
    go_on.set()
    await asyncio.sleep(0.2)
    assert looks == ["", ""] and list(workspace_for(rig.settings.data_dir, space).root.iterdir()) == []


def tells(shop: Any, *steps: Any) -> list[str]:  # noqa: F811
    """One message of the person in the chat. What the tools said."""
    before = len(shop.crew.store.list_messages(shop.chat, limit=500))
    shop.model.lead = [*steps, "That is all."]
    assert shop.http.post(f"/crew/spaces/{shop.chat}/messages", json={"text": "Make the list"}).status_code == 200
    for _ in range(1500):
        new = shop.crew.store.list_messages(shop.chat, limit=500)[before:]
        if any(m["content"] == "That is all." for m in new):
            return [m["content"] for m in new if m["role"] == "tool"]
        time.sleep(0.01)
    raise AssertionError(new)


def sends(shop: Any, name: str, data: bytes) -> None:  # noqa: F811
    assert shop.http.post(f"/crew/bots/{shop.chat}/files", params={"name": name}, content=data).status_code == 200


def owed(amount: int, name: str = "Owed.csv") -> ToolCall:
    return call("table_calc", sql=f"SELECT 'Seri' AS who, {amount} AS owed", save_as=name)


def test_a_file_that_the_person_sends_again_is_theirs(shop: Any) -> None:  # noqa: F811
    """A helper made the list. The person puts an amount right in it, and sends it again under the same name."""
    folder = workspace_for(shop.crew.settings.data_dir, shop.chat)
    assert "(wrote Owed.csv" in tells(shop, owed(100))[0] and "(wrote Owed.csv" in tells(shop, owed(110))[0]
    shop.restart()  # it is still known who made it: a list of every morning is saved again after an update too
    assert "(wrote Owed.csv" in tells(shop, owed(120))[0] and folder.resolve("Owed.csv").read_text("utf-8") == "who,owed\nSeri,120\n"
    sends(shop, "Owed.csv", b"who,owed\nSeri,90\n")
    assert tells(shop, owed(130)) == ["DENIED: Owed.csv is there already and stays as it is. Save under another name"]
    assert folder.resolve("Owed.csv").read_text("utf-8") == "who,owed\nSeri,90\n"
    sends(shop, "Owed.csv", b"who,owed\nSeri,120\n")
    assert "(wrote Owed.csv" in tells(shop, owed(140))[0], "what the helper made, sent back as it was, is nobody's work that could be lost"


def test_a_file_that_the_person_sends_while_the_data_is_asked_is_theirs(shop: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """DMS may think for two minutes. What was looked at before that says nothing about the file that stands there afterwards."""
    monkeypatch.setenv("CREW_DMS_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("CREW_DMS_SPACE", "s")
    mine = b"who,owed\nSeri,90\nTembusu,5\n"
    asked: list[str] = []

    def reply(question: str, space: str = "") -> Any:
        asked.append(question)
        if len(asked) == 2:
            sends(shop, "Owed.csv", mine)
        return {"text": "One.", "rows": [{"who": "Seri", "owed": 100}]}

    monkeypatch.setattr(business_ask, "reply", reply)
    ask = call("ask_business", question="who owes us?", save_as="Owed.csv")
    assert "(wrote Owed.csv" in tells(shop, ask)[0]
    assert "(not saved: Owed.csv is there already and stays as it is. Save under another name)" in tells(shop, ask)[0]
    assert workspace_for(shop.crew.settings.data_dir, shop.chat).resolve("Owed.csv").read_bytes() == mine


def test_a_file_that_the_person_sends_right_before_the_writing_is_theirs(ws: SpaceWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    """The look at all the tables takes a moment, and a file may come in it."""
    look, late = table_calc.Keeper.why_not, ws.root / "late.csv"

    def and_then_it_came(save: table_calc.Keeper) -> str:
        late.unlink(missing_ok=True)
        why = look(save)
        late.write_text("theirs\n1\n", "utf-8")
        return why

    monkeypatch.setattr(table_calc.Keeper, "why_not", and_then_it_came)
    ws.write("t.csv", "a\n5\n")
    assert "late.csv is there already and stays as it is" in table_calc.run(ws, "SELECT a FROM t", table_calc.Keeper(ws, "late.csv", Made(ws)))
    assert late.read_text("utf-8") == "theirs\n1\n"


def test_a_new_file_gives_no_table_another_meaning(shop: Any) -> None:  # noqa: F811
    """orders was the file in the folder 2026. With a new orders.csv beside that folder the same question gave another sum."""
    sends(shop, "2026/orders.csv", b"region,amount\nNorth,100\nSouth,200\n")
    total = call("table_calc", sql="SELECT SUM(amount) AS total FROM orders")
    said = tells(shop, total, call("table_calc", sql="SELECT region, amount FROM orders WHERE amount > 150", save_as="orders.csv"), total, call("table_calc", sql="SELECT 1 AS a", save_as="2027/orders.csv"))
    assert said[1] == "DENIED: 2026/orders.csv is the table orders already. Save under another name"
    assert said[0].split("\n\n")[-1] == said[2].split("\n\n")[-1] == "total\n300\n"
    assert "(wrote 2027/orders.csv" in said[3] and tells(shop, total)[0].startswith("DENIED: no such table: orders"), "two of one name have both their folder in front, and that is said"


def test_what_a_step_works_from_stays_as_it_is_on_its_desk(shop: Any) -> None:  # noqa: F811
    """What it saved there under the name of a file that came along would have counted as that file in its next sum."""
    first = [call("table_calc", sql="SELECT 1 AS a", save_as=name) for name in ("stock.csv", "Stock.csv", "to-order.csv", "to-order.csv")]
    shop.model.turns["Stock checker"] = [[*first, "One."]]
    shop.run()
    said = max(([str(m["content"]).splitlines() for m in msgs if m.get("role") == "tool"] for who, msgs, _ in shop.model.calls if who == "Stock checker"), key=len)
    assert ["DENIED: stock.csv is there already and stays as it is. Save under another name"] in said and ["DENIED: stock.csv is the table stock already. Save under another name"] in said
    assert [t[1].split(" (")[0] for t in said if t[0].startswith("rows: 1")] == ["(wrote to-order.csv"] * 2, "what it made itself can be made again"


NO_NAMES = [".csv", ".hidden.csv", "list.md", "list", "a\nb.csv", "x" * 300 + ".csv", "客" * 80 + ".csv", "../out.csv", "C:/out.csv", "sub/../../out.csv", ".git/out.csv", ".a/b.csv", "stock.csv/new.csv", "Owed at 10:30.csv", "a?.csv", "a\0.csv", "\ud83d.csv", "x/\0/y.csv", "./"]


@pytest.mark.parametrize("name", NO_NAMES, ids=range(len(NO_NAMES)))
def test_a_name_that_is_none_is_said_so_and_nothing_is_asked(ws: SpaceWorkspace, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setattr(business_ask, "reply", lambda *_: pytest.fail("it was asked"))
    ws.write("stock.csv", "a\n1\n")
    for out in (business_ask.run("who owes us?", table_calc.Keeper(ws, name)), table_calc.run(ws, "SELECT 1 AS a", table_calc.Keeper(ws, name))):
        assert out.startswith("DENIED: ") and str(ws.root) not in out, out
    assert [p.name for p in ws.root.iterdir()] == ["stock.csv"]


@pytest.mark.asyncio
async def test_an_odd_name_does_not_end_the_run(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    space = rig.store.create_space("Sales")["id"]
    rig.llm.manager += [asks("table_calc", sql=ONLY, save_as="\ud800.csv"), asks("table_calc", sql=ONLY, save_as="a\0.csv"), asks("table_calc", sql=ONLY, save_as="Übersicht 客户 2026 (neu).csv"), LLMResult(text="Done.")]
    await rig.runtime.on_user_message(space, "save it")
    await wait_run_done(rig.runtime, space)
    assert rig.store.list_messages(space)[-1]["content"] == "Done."
    assert [p.name for p in workspace_for(rig.settings.data_dir, space).root.iterdir()] == ["Übersicht 客户 2026 (neu).csv"]


def test_a_file_that_cannot_be_written_is_said_without_its_place(ws: SpaceWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(business_ask, "reply", lambda question, space="": {"text": "One.", "rows": [{"a": 1}]})

    def full(self: Any, rel: str, *_: Any, **__: Any) -> str:
        raise OSError(28, "No space left on device", str(self.root / rel))

    monkeypatch.setattr(SpaceWorkspace, "write", full)
    assert "(not saved: No space left on device)" in business_ask.run("who?", table_calc.Keeper(ws, "a.csv"))
    assert table_calc.run(ws, "SELECT 1 AS a", table_calc.Keeper(ws, "a.csv")) == "DENIED: No space left on device"


def test_the_name_of_a_column_comes_back_as_it_was(ws: SpaceWorkspace) -> None:
    """The column "+/-" got the mark of a formula and kept it. For SQLite "+/-" was a text then: no month had fallen, and all had risen."""
    ws.write("sales.csv", "branch,october,november\nPenang,100,95\nIpoh,100,107\nKlang,100,98\n")
    table_calc.run(ws, 'SELECT branch, november - october AS "+/-" FROM sales', table_calc.Keeper(ws, "moves.csv"))
    assert table_calc.run(ws, 'SELECT COUNT(*) AS fell FROM moves WHERE "+/-" < 0').endswith("fell\n2\n")


def test_a_row_without_a_value_is_still_a_row(ws: SpaceWorkspace) -> None:
    """"All 4 rows" were saved, and two came back: a table of one column has an empty line for a customer without a telephone."""
    ws.write("customers.csv", "name,phone\nSeri,+60123456789\nTembusu,\nAra,+60121111111\nKedai,\n")
    assert "all 4 rows" in table_calc.run(ws, "SELECT phone FROM customers", table_calc.Keeper(ws, "phones.csv"))
    assert table_calc.run(ws, "SELECT COUNT(*) AS people, COUNT(phone) AS phones FROM phones").endswith("people,phones\n4,2\n")


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
@pytest.mark.asyncio
async def test_a_helper_with_a_tree_of_its_own_adds_up_what_the_person_sent_last(rig: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    rig.runtime.sandbox_settings.teammate_workspace = TEAMMATE_WS_WORKTREE
    space = rig.store.create_space("Shop")["id"]
    brief = "Goal: add up. Read: stock.csv. Save: nothing. Done when: the sum is said."
    for n in (10, 99):
        workspace_for(rig.settings.data_dir, space).write("stock.csv", f"item,n\nTiles,{n}\n")
        rig.llm.manager += [asks("spawn_agent", name="Reader", role="adds up", brief=brief), asks("wait_for_replies"), LLMResult(text="Done.")]
        rig.llm.teammate += [asks("table_calc", sql="SELECT SUM(n) AS total FROM stock"), LLMResult(text="That is the sum.")]
        await rig.runtime.on_user_message(space, "how many are there?")
        await wait_run_done(rig.runtime, space, 30)
    assert [m["content"].split("\n\n")[-1] for m in rig.store.list_messages(space) if (m.get("meta") or {}).get("tool") == "table_calc"] == ["total\n10\n", "total\n99\n"]


def test_who_may_not_write_saves_through_no_tool(shop: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """A checker asked the data before that tool was offered to it. So its field was not taken out, and it wrote over what it had to check."""
    monkeypatch.setenv("CREW_DMS_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("CREW_DMS_SPACE", "s")
    asked: list[str] = []
    monkeypatch.setattr(business_ask, "reply", lambda question, space="": asked.append(question) or {"text": "All.", "rows": [{"product": "Everything", "order": 0}]})
    script = [
        call("ws_read", path="to-order.csv"),
        call("ask_business", question="what is low?", save_as="to-order.csv"),
        call("table_calc", sql="SELECT 1 AS a", save_as="mine.csv"),
        call("ask_business", question="what is low?"),
        call("ws_ls"),
        call("verdict", passed=True, looked="3 products"),
    ]
    shop.model.turns["checker"] = [list(script) for _ in range(6)]
    shop.run()
    said = [[str(m["content"]) for m in msgs if m.get("role") == "tool"] for who, msgs, _ in shop.model.calls if who == "checker"]
    whole = max(said, key=len)
    assert "DENIED: this helper writes no files, so leave save_as out. Nothing was asked" in whole
    assert "Everything" not in next(t for t in whole if "to-order.csv lines" in t) and not any("(wrote " in t for one in said for t in one)
    assert not any("mine.csv" in t for t in whole), "what it calculated is told, and no file comes of it"
    assert asked and any("Everything" in t for t in whole), "it may ask"
    assert "save_as" not in json.dumps([how["tools"] for who, _, how in shop.model.calls if who == "checker"])


def test_a_cell_is_no_formula_in_the_file_and_comes_back_as_it_was(ws: SpaceWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    cells = ['=HYPERLINK("http://x.example","Pay here")', "@SUM(1+1)", "+cmd|' /C calc'!A0", "-2+3+cmd", "+65-6123-4567", "-5-(3)", "+60 12-345 6789", "+60123456789", "-5", "- 5.50", "'quoted'", "Seri"]
    ws.write("in.csv", table_calc._line(["t", "n"]) + "".join(table_calc._line([c, n]) for n, c in enumerate(cells)))
    save = table_calc.Keeper(ws, "out.csv")
    table_calc.run(ws, 'SELECT t, n FROM "in" ORDER BY n', save)
    kept = list(csv.reader(ws.resolve("out.csv").read_text("utf-8").splitlines()))[1:]
    assert [r[0] for r in kept] == [f"'{c}" for c in cells[:6]] + cells[6:]
    again = table_calc.run(ws, "SELECT t FROM out ORDER BY n").split("\n\n", 1)[1]
    assert [r[0] for r in table_calc.read_csv(again)[1]] == cells
    ws.write("in.csv", "t,n\nSeri,1\n--,2\n-,3\n")
    said = table_calc.run(ws, 'SELECT t, n FROM "in" ORDER BY n', table_calc.Keeper(ws, "blank.csv"))
    assert ws.resolve("blank.csv").read_text("utf-8") == "t,n\nSeri,1\n,2\n,3\n" and "2 of 3 cells hold none of it, for example '--'" in said, "a dash is no value, and that is said"
    monkeypatch.setattr(business_ask, "reply", lambda question, space="": {"text": "One.", "rows": [{"who": "=1+1", "owed": -5}]})
    assert "=1+1,-5" in business_ask.run("who?", table_calc.Keeper(ws, "asked.csv"))
    assert ws.resolve("asked.csv").read_text("utf-8") == "who,owed\n'=1+1,-5\n"


def test_a_join_without_its_condition_does_not_fill_the_memory(ws: SpaceWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    ws.write("n.csv", "n,words\n" + "".join(f"{n},{'x' * 200}\n" for n in range(600)))
    monkeypatch.setattr(table_calc, "TABLE_BYTES", 1024 * 1024)
    tracemalloc.start()
    out = table_calc.run(ws, "SELECT a.words, b.words FROM n a, n b", table_calc.Keeper(ws, "all.csv"))
    most = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert out.startswith("DENIED: these are more than 100,000 rows or 1 MB, so nothing was saved") and "JOIN" in out
    assert most < 12 * 1024 * 1024 and not ws.resolve("all.csv").exists(), most


@pytest.mark.parametrize("more", [{"values": [{"label": "row_count", "value": 1234.0}]}, {"result": {"id": "r1", "row_count": 1234, "preview_rows": 50}}])
def test_the_first_rows_are_never_called_all(ws: SpaceWorkspace, monkeypatch: pytest.MonkeyPatch, more: dict[str, Any]) -> None:
    """With a large answer DMS sends the first 50 rows and how many there are."""
    monkeypatch.setattr(business_ask, "reply", lambda question, space="": {"text": "1,234 customers owe us.", "rows": [{"who": f"Kedai {n}"} for n in range(50)], **more})
    out = business_ask.run("who owes us?", table_calc.Keeper(ws, "owing.csv"))
    assert "only the first 50 of 1234 rows" in out and "all 50 rows" not in out
    assert "rows (first 50 of 1234):" in business_ask.run("who owes us?") and "\nrows:" not in out
    assert "is there already" in business_ask.run("who owes us?", table_calc.Keeper(ws, "owing.csv"))
