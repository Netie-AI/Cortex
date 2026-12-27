"""``save_as``: code writes the rows of an answer down. What it may not do is take the place of somebody's file, or go on after Stop."""

from __future__ import annotations

import asyncio
import json
import threading
import time
import tracemalloc
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import business_ask, table_calc
from CortexOS.crew.llm import LLMResult, ToolCall
from CortexOS.crew.workspace import SpaceWorkspace, workspace_for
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


def test_a_file_that_the_person_sends_again_is_theirs(shop: Any) -> None:  # noqa: F811
    """A helper made the list. The person puts an amount right in it, and sends it again under the same name."""
    sql, chat = "SELECT 'Seri' AS who, 100 AS owed", f"/crew/spaces/{shop.chat}/messages"
    folder = workspace_for(shop.crew.settings.data_dir, shop.chat)

    def told(want: int) -> list[str]:
        shop.model.lead = [call("table_calc", sql=sql, save_as="Owed.csv"), "It is there."]
        assert shop.http.post(chat, json={"text": "Make the list"}).status_code == 200
        for _ in range(500):
            all_ = shop.crew.store.list_messages(shop.chat, limit=200)
            if sum(m["content"] == "It is there." for m in all_) == want:
                return [m["content"] for m in all_ if m["role"] == "tool"]
            time.sleep(0.01)
        raise AssertionError(all_)

    assert "(wrote Owed.csv" in told(1)[0] and "(wrote Owed.csv" in told(2)[1]
    assert shop.http.post(f"/crew/bots/{shop.chat}/files", params={"name": "Owed.csv"}, content=b"who,owed\nSeri,90\n").status_code == 200
    assert told(3)[2] == "DENIED: Owed.csv is there already and stays as it is. Save under another name"
    assert folder.resolve("Owed.csv").read_text("utf-8") == "who,owed\nSeri,90\n"


def test_what_a_step_works_from_stays_as_it_is_on_its_desk(shop: Any) -> None:  # noqa: F811
    """What it saved there under the name of a file that came along would have counted as that file in its next sum."""
    first = [call("table_calc", sql="SELECT 1 AS a", save_as=name) for name in ("stock.csv", "Stock.csv", "to-order.csv", "to-order.csv")]
    shop.model.turns["Stock checker"] = [[*first, "One."]]
    shop.run()
    said = max(([str(m["content"]).splitlines() for m in msgs if m.get("role") == "tool"] for who, msgs, _ in shop.model.calls if who == "Stock checker"), key=len)
    assert ["DENIED: stock.csv is there already and stays as it is. Save under another name"] in said and ["DENIED: stock.csv is the table stock already. Save under another name"] in said
    assert [t[1].split(" (")[0] for t in said if t[0].startswith("rows: 1")] == ["(wrote to-order.csv"] * 2, "what it made itself can be made again"


@pytest.mark.parametrize("name", [".csv", ".hidden.csv", "list.md", "list", "a\nb.csv", "x" * 300 + ".csv", "../out.csv", "C:/out.csv", "sub/../../out.csv", ".git/out.csv"])
def test_a_name_that_is_none_is_said_so_and_nothing_is_asked(ws: SpaceWorkspace, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setattr(business_ask, "reply", lambda *_: pytest.fail("it was asked"))
    for out in (business_ask.run("who owes us?", table_calc.Keeper(ws, name)), table_calc.run(ws, "SELECT 1 AS a", table_calc.Keeper(ws, name))):
        assert out.startswith("DENIED: ") and str(ws.root) not in out, out
    assert list(ws.root.iterdir()) == []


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
    cells = ['=HYPERLINK("http://x.example","Pay here")', "@SUM(1+1)", "+cmd|' /C calc'!A0", "-2+3+cmd", "+60 12-345 6789", "+60123456789", "-5", "- 5.50", "-", "'quoted'", "Seri"]
    ws.write("in.csv", table_calc._line(["t", "n"]) + "".join(table_calc._line([c, n]) for n, c in enumerate(cells)))
    save = table_calc.Keeper(ws, "out.csv")
    table_calc.run(ws, 'SELECT t, n FROM "in" ORDER BY n', save)
    kept = table_calc.read_csv(ws.resolve("out.csv").read_text("utf-8"))[1]
    assert [r[0] for r in kept] == [f"'{c}" for c in cells[:4]] + cells[4:]
    again = table_calc.run(ws, "SELECT t FROM out ORDER BY n").split("\n\n", 1)[1]
    assert [r[0] for r in table_calc.read_csv(again)[1]] == cells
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
    assert "is there already" in business_ask.run("who owes us?", table_calc.Keeper(ws, "owing.csv"))
