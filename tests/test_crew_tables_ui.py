"""Tables in a real browser: written in like a sheet, pasted into, two people at once, a cut line, and 5,000 rows.

Skipped where there is no Chromium.
"""

from __future__ import annotations

import json
import random
import socket
import threading
import time
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from CortexOS.crew import activity, company, docs_store, find_index, outputs, tables_store, when
from tests.crew_tables_dev import app
from tests.test_crew_docs_ui import browser  # noqa: F401  the one Chromium of these tests
from tests.test_crew_tables import ME, T


@pytest.fixture()
def serve(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    monkeypatch.setenv("CREW_AUDIENCE", "customer")
    monkeypatch.setenv("CREW_SIGNIN", "0")
    for module, name in ((company, "_store"), (activity, "_log"), (docs_store, "_CURRENT"), (find_index, "_CURRENT"), (outputs, "_CURRENT"), (tables_store, "_CURRENT")):
        monkeypatch.setattr(module, name, None)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    made = app(tmp_path)
    server = uvicorn.Server(uvicorn.Config(made, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    made.state.base = f"http://127.0.0.1:{port}"
    yield made
    server.should_exit = True
    thread.join(5)
    find_index.current().close()
    tables_store.current().close()
    company.default_store().close()


class Page:
    """One person's browser with a table open."""

    def __init__(self, browser: Any, base: str, path: str, **more: Any) -> None:  # noqa: F811
        self.context = browser.new_context(**{"viewport": {"width": 1366, "height": 860}, "permissions": ["clipboard-read", "clipboard-write"], **more})
        self.page = self.context.new_page()
        self.wrong: list[str] = []
        self.page.on("pageerror", lambda e: self.wrong.append(str(e)))
        self.keys = self.page.keyboard
        self.page.goto(f"{base}/app#/tables/{path}")

    def ask(self, js: str) -> Any:
        return self.page.evaluate(js)

    def until(self, js: str, seconds: float = 12) -> Any:
        end = time.monotonic() + seconds
        while not (got := self.ask(js)):
            assert time.monotonic() < end, (js, self.wrong, self.ask("document.querySelector('.tb-state')?.textContent"))
            time.sleep(0.03)
        return got

    def ready(self) -> Page:
        self.until("!!Co.tables.open()?.box && document.activeElement === Co.tables.open().input")
        return self

    def saved(self) -> None:
        self.until("(() => { const g = Co.tables.open(); return !g.waiting && !g.pend.size })()")

    def press(self, *keys: str) -> None:
        for k in keys:
            self.keys.press(k)

    def grid(self) -> list[list[str]]:
        """What stands on the page itself, row by row."""
        return self.ask("[...document.querySelectorAll('.tg-row[data-r]')].sort((a, b) => a.ariaRowIndex - b.ariaRowIndex).map((r) => [...r.querySelectorAll('.tg-c')].map((c) => c.classList.contains('tg-c--yes') ? (c.querySelector('.is-on') ? 'x' : '') : c.innerText.trim()))")

    def at(self) -> list[int]:
        return self.ask("(() => { const s = Co.tables.open().sel; return [s.r, s.c, s.r2, s.c2]; })()")

    def go(self, r: int, c: int) -> None:
        self.ask(f"Co.tables.open().go({r}, {c})")

    def paste(self, text: str) -> None:
        self.ask(f"(() => {{ const d = new DataTransfer(); d.setData('text/plain', {json.dumps(text)}); document.activeElement.dispatchEvent(new ClipboardEvent('paste', {{ clipboardData: d, bubbles: true, cancelable: true }})); }})()")

    def close(self) -> None:
        assert not self.wrong, self.wrong
        self.context.close()


def _vans(rows: int = 3) -> T:
    t = T(tables_store.current(), "Vans", [{"name": "Name", "type": "text"}, {"name": "Km", "type": "number"}, {"name": "Day", "type": "date"}, {"name": "State", "type": "choice", "options": ["In use", "Broken"]}, {"name": "Paid", "type": "yes"}])
    t.formula("Twice", "[Km] * 2")
    for n in range(rows):
        t.add(Name=f"Van {n}", Km=str(n * 10))
    return t


def _kept(t: T) -> list[dict[str, Any]]:
    t.s.sheets.look()
    names = {v: k for k, v in t.cols.items()}
    return [{names[c]: v for c, v in r["c"].items()} for r in t.s.sheets.delta(t.id)["rows"]]


def test_written_in_with_the_keyboard_like_a_sheet(browser: Any, serve: Any) -> None:  # noqa: F811
    t, year = _vans(), date.today().year + 1  # the year stands there only when it is not this one
    p = Page(browser, serve.state.base, t.id).ready()
    p.keys.type("Lorry")
    p.press("Tab")
    p.keys.type("1,250.5")
    p.press("Tab")
    p.keys.type(f"5/1/{year}")
    p.press("Tab")
    p.keys.type("brok")
    p.press("Tab", "Space")
    p.saved()
    assert _kept(t)[0] == {"Name": "Lorry", "Km": "1250.5", "Day": f"{year}-01-05", "State": t.s.columns(t.id)[3]["options"][1]["id"], "Paid": True, "Twice": {"n": "2501"}}
    assert p.grid()[0] == ["Lorry", "1,250.5", f"5 Jan {year}", "Broken", "x", "2,501"]
    p.press("Home", "ArrowDown", "F2", "End")
    p.keys.type(" b")
    p.press("Enter")
    assert p.at()[:2] == [2, 0]
    p.press("Delete", "Control+End")
    p.press("Home")
    p.keys.type("New one")
    p.press("Enter")
    p.saved()
    assert [r.get("Name") for r in _kept(t)] == ["Lorry", "Van 1 b", None, "New one"]
    p.press("F2")
    p.keys.type("never")
    p.press("Escape")
    p.saved()
    assert len(_kept(t)) == 4
    p.close()


def test_enter_takes_who_was_typed_and_not_who_stood_first(browser: Any, serve: Any) -> None:  # noqa: F811
    """The list follows what is typed, a moment later. Whoever typed a name and pressed Enter at once got the first line of the list
    before: another customer."""
    ids = {n: company.default_store().create("accounts", {"name": n}, "person")["id"] for n in ("Alpha Foods", "Beta Tools", "Northgate")}
    t = T(tables_store.current(), "Visits", [{"name": "Name", "type": "text"}, {"name": "Who", "type": "link", "to": "accounts", "single": True}, {"name": "Also", "type": "link", "to": "accounts"}])
    for n in range(3):
        t.add(Name=f"Visit {n}")
    p = Page(browser, serve.state.base, t.id).ready()
    p.ask("(() => { const f = window.fetch; window.fetch = async (u, o) => { if (String(u).includes('/linkable')) await new Promise((r) => setTimeout(r, 300)); return f(u, o); }; })()")
    p.go(0, 1)
    p.keys.type("north")
    p.press("Enter")
    p.keys.type("beta")  # on, as in a sheet: into the cell under it
    p.until("Co.tables.open().sel.r === 1 && Co.tables.open().input.value === 'beta'")
    p.press("Enter")
    p.until("Co.tables.open().sel.r === 2")
    p.go(2, 2)
    p.keys.type("north")
    p.press("Enter")
    p.until("Co.tables.open().ed?.picked.length === 1")
    p.press("Tab")
    p.saved()
    assert [(r.get("Who"), r.get("Also")) for r in _kept(t)] == [([ids["Northgate"]], None), ([ids["Beta Tools"]], None), (None, [ids["Northgate"]])]

    p.ask("Co.tables.open().panel(Co.tables.open().lines[2].r.i)")
    field = p.page.locator("dialog .tb-links input").first
    field.focus()
    p.page.wait_for_selector(".tg-opt >> text=Alpha Foods")
    p.keys.type("beta")
    p.press("Enter")
    p.until("document.querySelectorAll('dialog .tb-link').length === 2")
    p.saved()
    assert _kept(t)[2]["Who"] == [ids["Beta Tools"]]
    p.close()


def test_a_late_list_keeps_the_line_somebody_went_to(browser: Any, serve: Any) -> None:  # noqa: F811
    """The same place in the list was kept, and there stood another customer when the answer for the last letter came."""
    ids = {n: company.default_store().create("accounts", {"name": n}, "person")["id"] for n in ("Alpha North", "Beta Tools", "Gamma Thai", "Northgate")}
    t = T(tables_store.current(), "Visits", [{"name": "Name", "type": "text"}, {"name": "Who", "type": "link", "to": "accounts", "single": True}])
    t.add(Name="Visit")
    p = Page(browser, serve.state.base, t.id).ready()
    p.go(0, 1)
    p.keys.type("t")
    p.page.wait_for_selector(".tg-opt >> text=Gamma Thai")
    p.ask("(() => { const f = window.fetch; window.fetch = async (u, o) => { if (String(u).includes('/linkable')) await new Promise((r) => setTimeout(r, 400)); return f(u, o); }; })()")
    there = p.page.locator(".tg-opt").all_inner_texts()
    p.keys.type("h")
    for _ in range(next(i for i, x in enumerate(there) if "Gamma Thai" in x)):
        p.press("ArrowDown")
    p.page.wait_for_selector(".tg-opt >> text=Beta Tools", state="detached")
    assert "Gamma Thai" in p.page.locator(".tg-opt[aria-selected=true]").inner_text()
    p.press("Enter")
    p.saved()
    assert _kept(t)[0]["Who"] == [ids["Gamma Thai"]]
    p.close()


def test_a_list_that_could_not_be_read_is_not_an_empty_one(browser: Any, serve: Any) -> None:  # noqa: F811
    """ "Nothing in Customers has that name" stood there when the customers could not be read."""
    company.default_store().create("accounts", {"name": "Northgate"}, "person")
    t = T(tables_store.current(), "Visits", [{"name": "Name", "type": "text"}, {"name": "Who", "type": "link", "to": "accounts", "single": True}])
    t.add(Name="Visit")
    p = Page(browser, serve.state.base, t.id).ready()
    p.ask("(() => { const f = window.fetch; window.fetch = (u, o) => String(u).includes('/linkable') && !window.well ? Promise.resolve(new Response('{\"detail\": \"broken\"}', { status: 500, headers: { 'content-type': 'application/json' } })) : f(u, o); })()")
    p.go(0, 1)
    p.keys.type("n")
    p.page.wait_for_selector("text=Customers could not be read just now")
    p.ask("window.well = true")
    p.keys.type("o")
    p.page.wait_for_selector(".tg-opt >> text=Northgate")
    p.close()


def test_undo_and_again_step_by_step(browser: Any, serve: Any) -> None:  # noqa: F811
    t = _vans()
    p = Page(browser, serve.state.base, t.id).ready()
    p.keys.type("A")
    p.press("Enter")
    p.keys.type("B")
    p.press("Enter", "Control+-")
    p.saved()
    assert [r["Name"] for r in _kept(t)] == ["A", "B"]
    for want in (["A", "B", "Van 2"], ["A", "Van 1", "Van 2"], ["Van 0", "Van 1", "Van 2"]):
        p.press("Control+z")
        p.saved()
        p.until("true")
        assert [r["Name"] for r in _kept(t)] == want
    p.press("Control+y", "Control+y")
    p.saved()
    p.until("document.querySelectorAll('.tg-row[data-r]').length === 3")
    assert [r["Name"] for r in _kept(t)] == ["A", "B", "Van 2"]
    p.close()


def test_a_block_from_a_sheet_lands_and_one_undo_takes_it_back(browser: Any, serve: Any) -> None:  # noqa: F811
    t = _vans()
    before = _kept(t)
    p = Page(browser, serve.state.base, t.id).ready()
    p.go(1, 0)
    p.paste('"two\nlines"\tRM 5\t1/2/2026\tIn use\r\n"say ""hi"""\t7\t31/2/2026\tNew kind\r\nlast\t8\t\t\tyes\r\n')
    p.saved()
    rows = _kept(t)
    assert [r["Name"] for r in rows] == ["Van 0", "two lines", 'say "hi"', "last"]
    assert (rows[1]["Km"], rows[2]["Km"], rows[3]["Km"], rows[3]["Paid"]) == ("10", "7", "8", True), "an amount of money is not a plain number, so the old one stays"
    bad = p.ask("[...document.querySelectorAll('.tg-c.is-bad')].map((c) => [c.innerText, c.title])")
    assert [b[0] for b in bad] == ["RM 5", "31/2/2026"] and "Money column" in bad[0][1]
    assert "2 cells could not be read" in p.ask("document.getElementById('said').innerText")
    assert [o["name"] for o in t.s.columns(t.id)[3]["options"]] == ["In use", "Broken", "New kind"]
    p.press("Control+z")
    p.saved()
    assert _kept(t) == before
    p.close()


def test_five_thousand_rows_can_be_pasted_at_once(browser: Any, serve: Any) -> None:  # noqa: F811
    t = _vans(0)
    p = Page(browser, serve.state.base, t.id).ready()
    began = time.monotonic()
    p.paste("\n".join(f"Row {i}\t{i}" for i in range(5000)))
    p.until("Co.tables.open().rows.size === 5000 && !Co.tables.open().waiting", 40)
    print(f"\n5,000 pasted rows on the page and on the disk after {time.monotonic() - began:.2f} s")
    assert _kept(t)[4999] == {"Name": "Row 4999", "Km": "4999", "Twice": {"n": "9998"}}
    p.close()


def test_copy_and_paste_inside_keeps_every_kind(browser: Any, serve: Any) -> None:  # noqa: F811
    t = _vans(4)
    rows = [r["i"] for r in t.s.sheets.delta(t.id)["rows"]]
    t.set(rows[0], Name="=1+1", Km="3", Day="2026-05-01", State="Broken", Paid=True)
    p = Page(browser, serve.state.base, t.id).ready()
    p.press("Shift+Space", "Control+c")
    p.go(2, 0)
    p.press("Control+v")
    p.saved()
    p.until("Co.tables.open().shown[2].c[Co.tables.open().meta.columns[0].id] === '=1+1'")
    kept = _kept(t)
    assert kept[2] == kept[0]
    p.go(0, 1)
    p.press("Shift+ArrowDown", "Shift+ArrowDown", "Shift+ArrowDown", "Control+d")
    p.saved()
    assert [r["Km"] for r in _kept(t)] == ["3", "3", "3", "3"]
    p.close()


def test_two_people_in_one_cell_are_asked_and_nothing_is_lost(browser: Any, serve: Any) -> None:  # noqa: F811
    t = _vans()
    a, b = (Page(browser, serve.state.base, t.id).ready() for _ in range(2))
    a.press("F2")
    b.keys.type("From B")
    b.press("Enter")
    b.saved()
    a.press("Control+a")
    a.keys.type("From A")
    a.press("Enter")
    a.until("!!document.querySelector('dialog[open] .tb-two')")
    said = a.ask("document.querySelector('dialog[open]').innerText")
    assert "From A" in said and "From B" in said and _kept(t)[0]["Name"] == "From B"
    a.page.get_by_role("button", name="Use mine").click()
    a.until("Co.tables.open().shown[0].c[Co.tables.open().meta.columns[0].id] === 'From A'")
    b.until("Co.tables.open().shown[0].c[Co.tables.open().meta.columns[0].id] === 'From A'", 12)  # arrives by itself
    assert _kept(t)[0]["Name"] == "From A"
    a.close()
    b.close()


def test_a_cut_line_keeps_the_changes_and_sends_them_once(browser: Any, serve: Any) -> None:  # noqa: F811
    t = _vans()
    p = Page(browser, serve.state.base, t.id).ready()
    p.context.set_offline(True)
    p.keys.type("Offline 1")
    p.press("Enter")
    p.keys.type("Offline 2")
    p.press("Enter", "Control+End", "Home")
    p.keys.type("Offline 3")
    p.press("Enter")
    p.until("document.querySelector('.tb-state').textContent.startsWith('No connection. 3 changes wait')")
    p.context.set_offline(False)
    p.until("!Co.tables.open().waiting", 30)
    assert [r["Name"] for r in _kept(t)] == ["Offline 1", "Offline 2", "Van 2", "Offline 3"]
    p.close()


def test_an_answer_that_got_lost_does_not_add_a_row_twice(browser: Any, serve: Any) -> None:  # noqa: F811
    t = _vans(0)
    p = Page(browser, serve.state.base, t.id).ready()
    lost = []

    def once(route: Any) -> None:
        if not lost:
            lost.append(1)
            route.fetch()  # the server did it, and the page never hears
            route.abort()
        else:
            route.continue_()

    p.page.route("**/edit", once)
    p.keys.type("Only one")
    p.press("Enter")
    p.until("!Co.tables.open().waiting && Co.tables.open().rows.size > 0", 20)
    assert lost and [r["Name"] for r in _kept(t)] == ["Only one"]
    p.close()


def test_an_input_method_writes_whole_words(browser: Any, serve: Any) -> None:  # noqa: F811
    t = _vans()
    p = Page(browser, serve.state.base, t.id).ready()
    cdp = p.context.new_cdp_session(p.page)
    for text in ("n", "ni", "\u4f60"):
        cdp.send("Input.imeSetComposition", {"text": text, "selectionStart": len(text), "selectionEnd": len(text)})
    cdp.send("Input.insertText", {"text": "\u4f60\u597d"})
    p.press("Enter")
    p.saved()
    assert _kept(t)[0]["Name"] == "\u4f60\u597d"
    p.close()


def test_filter_sort_group_and_totals_and_a_kept_view(browser: Any, serve: Any) -> None:  # noqa: F811
    t = _vans(6)
    c = t.cols
    rows = [r["i"] for r in t.s.sheets.delta(t.id)["rows"]]
    for n, r in enumerate(rows):
        t.set(r, State="In use" if n % 2 else "Broken")
    p = Page(browser, serve.state.base, t.id).ready()
    p.ask(f"Co.tables.open().look({{ filter: [{{ col: '{c['Km']}', op: 'ge', value: '20' }}], sort: [{{ col: '{c['Km']}', down: true }}], totals: {{ '{c['Km']}': 'sum', '{c['Twice']}': 'average' }} }})")
    assert [g[0] for g in p.grid()] == ["Van 5", "Van 4", "Van 3", "Van 2"]
    foot = p.ask("document.querySelector('.tg-foot').innerText")
    assert "4 of 6 rows" in foot and "140" in foot and "70.00" in foot
    p.page.get_by_role("button", name="Keep this view").click()
    p.until("!Co.tables.open().dirty")
    assert t.s.views(t.id)[0]["filter"] == [{"col": c["Km"], "op": "ge", "value": "20"}]
    p.ask(f"Co.tables.open().look({{ group: '{c['State']}' }})")
    assert p.ask("[...document.querySelectorAll('.tg-group')].map((g) => g.querySelector('.tg-fold').innerText.replace(/\\s+/g, ' '))") == ["In use 2 rows", "Broken 2 rows"]
    p.go(4, 1)
    p.press("ArrowUp")
    assert p.at()[0] == 2, "a heading is stepped over"
    p.close()


def test_the_page_and_the_program_filter_the_same_way(browser: Any, serve: Any) -> None:  # noqa: F811
    rng = random.Random(4)
    s = tables_store.current()
    acc = [company.default_store().create("accounts", {"name": n}, ME)["id"] for n in ("North", "South")]
    t = T(s, "Every kind", [{"name": "Name", "type": "text"}, {"name": "N", "type": "number"}, {"name": "M", "type": "money"}, {"name": "D", "type": "date"}, {"name": "Y", "type": "yes"}, {"name": "C", "type": "choice", "options": ["a", "b"]}, {"name": "K", "type": "many", "options": ["x", "y"]}, {"name": "L", "type": "link", "to": "accounts"}, {"name": "P", "type": "person"}])
    for name, text in {"FN": "[N] / [M] * [M] / 3", "FM": "[M] * [N]", "FD": "[D] + 7", "FY": "[N] > 2", "FT": '[Name] & "-" & [N]', "FX": 'if([Y], [N], "words")'}.items():
        t.formula(name, text)
    today = s.today()

    def some(kind: str) -> Any:
        return {
            "text": rng.choice(["Alpha", "alpha 2", "", "B\u00c9ta", "7"]), "number": rng.choice(["", "0", "2", "2.50", "-3"]), "money": rng.choice(["", "0", "5", "10.10"]), "date": rng.choice(["", *((today + timedelta(days=n)).isoformat() for n in (-9, -1, 0, 3, 8, 40))]),
            "yes": rng.random() < 0.5, "choice": rng.choice(["", "a", "b"]), "many": rng.choice([None, ["x"], ["x", "y"]]), "link": rng.choice([None, [acc[0]], acc]), "person": rng.choice(["", "Aina"]),
        }[kind]  # fmt: skip

    for _ in range(60):
        t.add(**{c["name"]: some(c["type"]) for c in s.columns(t.id) if c["type"] != "formula"})
    columns = {c["id"]: c for c in s.columns(t.id)}
    rules = []
    for c in columns.values():
        kind = tables_store.rule_kind(c)
        for op in tables_store.RULES[kind]:
            for _ in range(3):
                value: Any = {"text": rng.choice(["alpha", "7", "b\u00e9", "words", "-"]), "number": rng.choice(["0", "2.5", "5", "-3"]), "date": (today + timedelta(days=rng.choice([-1, 0, 3, 10]))).isoformat(), "choice": rng.choice(c.get("options") or [{"id": ""}])["id"], "many": rng.choice(c.get("options") or [{"id": ""}])["id"], "link": acc[0]}.get(kind)
                rules += tables_store.check_rules([{"col": c["id"], "op": op, "value": 7 if op == "next" else value}], columns, t.id)
    p = Page(browser, serve.state.base, t.id).ready()
    got = p.ask(f"(() => {{ const g = Co.tables.open(); return {json.dumps(rules)}.map((r) => [...g.rows.values()].filter((x) => Co.tables.fits(r, g.col(r.col), x.c[r.col], g.today)).map((x) => x.i).sort()); }})()")
    s.sheets.look()
    seen = 0
    for rule, page in zip(rules, got, strict=True):
        mine = sorted(r for r in s.sheets.rows(t.id) if s.sheets.matches(t.id, r, [rule]))
        assert page == mine, (columns[rule["col"]]["name"], rule)
        seen += 0 < len(mine) < 60
    assert seen > len(rules) / 3
    p.close()


def test_somebody_who_may_only_read_gets_no_way_to_write(browser: Any, serve: Any, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    from CortexOS.crew import tables_routes
    from CortexOS.crew.netie_brain import Person

    t = _vans()
    for route in serve.routes:
        assert route is not None
    monkeypatch.setattr(tables_routes, "person", lambda: Person("v", "Vera", "viewer"))
    p = Page(browser, serve.state.base, t.id).ready()
    p.keys.type("x")
    p.press("Enter", "Delete")
    p.paste("a\tb")
    p.saved()
    assert [r["Name"] for r in _kept(t)] == ["Van 0", "Van 1", "Van 2"]
    assert p.ask("document.querySelectorAll('.tg-add, .tg-addc, .tb-plus').length") == 0
    p.close()


def test_a_file_is_looked_at_and_then_brought_in(browser: Any, serve: Any, tmp_path: Path) -> None:  # noqa: F811
    path = tmp_path / "fleet.csv"
    path.write_text("Fleet,,\n\nPlate,Km,Bought\nA 1,100,5/1/2024\nA 2,about 5,31/2/2024\nA 3,7,6/1/2024\nA 4,7,6/1/2024\nA 5,7,6/1/2024\nTotal,121,\n", encoding="utf-8")
    p = Page(browser, serve.state.base, "")
    p.page.get_by_role("button", name="Bring in a file").wait_for()
    with p.page.expect_file_chooser() as chosen:
        p.page.get_by_role("button", name="Bring in a file").click()
    chosen.value.set_files(str(path))
    p.until("!!document.querySelector('dialog[open] .tb-lcols')")
    said = p.ask("document.querySelector('dialog[open]').innerText")
    for part in ("Left out from above the headings: Fleet", '"about 5" in line 5', '"31/2/2024" in line 5', "Bring in 5 rows", "nothing is lost"):
        assert part in said, part
    p.page.get_by_role("button", name="Bring in 5 rows").click()
    p.until("Co.tables.open()?.rows.size === 5")
    assert tables_store.current().listing()[0]["rows"] == 5
    p.close()


def test_a_formula_is_tried_while_it_is_written(browser: Any, serve: Any) -> None:  # noqa: F811
    t = _vans()
    p = Page(browser, serve.state.base, t.id).ready()
    p.page.get_by_role("button", name="Add a column").first.click()
    p.page.get_by_role("radio", name="Formula").click()
    p.page.get_by_label("Name of the column").fill("Share")
    area = p.page.get_by_label("Formula", exact=True).last
    area.fill("100 / [Km")
    p.until("document.querySelector('.tb-try').innerText.includes('never closed')")
    area.fill("100 / [Km]")
    p.until("document.querySelector('.tb-try').innerText.includes('Cannot divide by 0: Km is 0.')")
    p.page.get_by_role("button", name="Add the column").click()
    p.until("Co.tables.open().meta.columns.length === 7")
    assert [r["Share"] for r in _kept(t)] == [{"e": "Cannot divide by 0: Km is 0."}, {"n": "10"}, {"n": "5"}]
    assert "Cannot divide by 0" in p.grid()[0][6]
    p.close()


def test_an_automation_is_made_read_back_and_turned_on(browser: Any, serve: Any) -> None:  # noqa: F811
    t = _vans()
    p = Page(browser, serve.state.base, f"when/new?table={t.id}")
    p.page.get_by_label("What needs doing").wait_for()
    p.page.get_by_label("Value").first.fill("5")
    p.page.get_by_label("What needs doing").fill("Look at ")
    p.page.get_by_role("button", name="Name", exact=True).first.click()
    p.until("document.querySelector('.wh-read').innerText.includes('Km is below 5, add the task \"Look at {Name}\" for you, due in 3 days.')")
    assert "1 time in the last 30 days" in p.ask("document.querySelector('.wh-read').innerText.replace(/\\s+/g, ' ')")
    assert when.current().listing() == [], "nothing is kept by looking"
    assert "only a few seconds in between can be missed" in p.ask("document.querySelector('.wh-part').innerText")
    p.page.get_by_role("button", name="Turn it on").click()
    p.until("location.hash === '#/tables/when' && !!document.querySelector('.wh-list .is-on')")
    when.current().turn()
    r = [x["i"] for x in t.s.sheets.delta(t.id)["rows"]][2]
    t.set(r, Km="1")
    when.current().turn()
    assert [x["title"] for x in company.default_store().open_tasks()] == ["Look at Van 2"]
    p.close()


OPEN = "async () => { const t = performance.now(); location.hash = '#/tables/' + ID; while (!document.querySelector('.tg-row[data-r]')) await new Promise(requestAnimationFrame); await new Promise(requestAnimationFrame); return performance.now() - t; }"
SCROLL = """async () => { const g = Co.tables.open(), box = g.box, end = box.scrollHeight - box.clientHeight, gaps = [], own = [], jumps = [], paint = g.paint.bind(g); let blank = 0, n = 0; g.paint = () => { const a = performance.now(); paint(); (n < 120 ? own : jumps).push(performance.now() - a); };
  let was = await new Promise(requestAnimationFrame); while (n < 240) { box.scrollTop = n < 120 ? n * 140 : end * ((n - 119) / 121); n++; const t = await new Promise(requestAnimationFrame); gaps.push(t - was); was = t; }
  await new Promise((r) => setTimeout(r, 60)); const r = box.getBoundingClientRect(), seen = document.elementFromPoint(r.left + 90, r.top + 120)?.closest('.tg-row, .tg-add'); if (!seen) blank++; delete g.paint; gaps.sort((a, b) => a - b); own.sort((a, b) => a - b); jumps.sort((a, b) => a - b);
  return { frames: gaps.length, middle: gaps[120], p95: gaps[228], longest: gaps.at(-1), own_middle: own[own.length >> 1], own_p95: own[Math.floor(own.length * .95)], jump_middle: jumps[jumps.length >> 1], rows_in_page: document.querySelectorAll('.tg-row').length, blank, end }; }"""


def test_five_thousand_rows_open_and_scroll(browser: Any, serve: Any) -> None:  # noqa: F811
    t = T(tables_store.current(), "Log", [{"name": "Name", "type": "text"}, {"name": "Day", "type": "date"}, {"name": "State", "type": "choice", "options": ["a", "b", "c"]}, {"name": "N", "type": "number"}, {"name": "Price", "type": "money"}, {"name": "Paid", "type": "yes"}, {"name": "Who", "type": "person"}, {"name": "Note", "type": "text"}])
    t.formula("Total", "[N] * [Price]")
    c = t.cols
    t.s.edit(t.id, ME, adds=[{"set": {c["Name"]: f"DO-{n}", c["Day"]: (date(2026, 1, 1) + timedelta(days=n % 300)).isoformat(), c["State"]: "abc"[n % 3], c["N"]: str(n), c["Price"]: "2.50", c["Paid"]: n % 2 == 0, c["Who"]: "Aina", c["Note"]: "Leave at the gate"}} for n in range(5000)])
    p = Page(browser, serve.state.base, "")
    p.until("!!document.querySelector('.tb-wall')")
    opened = p.ask(OPEN.replace("ID", json.dumps(t.id)))
    p.ready()
    got = p.ask(SCROLL)
    typed = time.monotonic()
    p.press("Control+Home")
    p.go(2500, 0)
    p.keys.type("Right here")
    p.press("Enter")
    p.saved()
    typed = time.monotonic() - typed
    print(f"\n5,000 rows, 9 columns: open {opened:.0f} ms; an edit in the middle, saved, {typed * 1000:.0f} ms; scroll {({k: round(v, 1) for k, v in got.items()})}")
    assert got["rows_in_page"] < 60 and not got["blank"]
    assert opened < 4000 and got["own_p95"] < 40  # a slow machine shared with others: far above what was measured
    assert _kept(t)[2500]["Name"] == "Right here"
    p.close()


SIZES = [(390, 844), (1366, 860), (1920, 1080)]


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("count", [0, 5])
def test_nothing_is_cut_off_or_wider_than_the_window(browser: Any, serve: Any, size: tuple[int, int], count: int) -> None:  # noqa: F811
    t = _vans(count)
    phone = size[0] < 500
    more = {"viewport": {"width": size[0], "height": size[1]}, "has_touch": phone, "is_mobile": phone}
    for path in ("", t.id, "when", f"when/new?table={t.id}"):
        p = Page(browser, serve.state.base, path, **more)
        p.until("!!document.querySelector('.page--tables')?.childElementCount && !document.querySelector('.loading')")
        time.sleep(0.4)
        wide = p.ask("[document.documentElement.scrollWidth, document.getElementById('page').scrollWidth - document.getElementById('page').clientWidth]")
        assert wide[0] <= size[0] and wide[1] <= 1, (path, wide)
        cut = p.ask("[...document.querySelectorAll('.page--tables .btn, .page--tables .tb-tool, .page--tables h2')].filter((b) => { const r = b.getBoundingClientRect(); return r.width && (r.left < 0 || r.right > innerWidth + 1); }).map((b) => b.textContent)")
        assert not cut, (path, cut)
        p.close()


def test_on_a_phone_a_second_tap_writes_and_the_number_opens_the_row(browser: Any, serve: Any) -> None:  # noqa: F811
    t = _vans()
    p = Page(browser, serve.state.base, t.id, viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    p.until("document.querySelectorAll('.tg-row[data-r]').length === 3")
    cell = p.page.locator('.tg-row[data-r] .tg-c[data-c="1"]').nth(1)
    cell.tap()
    assert p.at()[:2] == [1, 1] and p.ask("!Co.tables.open().ed")
    cell.tap()
    p.until("!!Co.tables.open().ed")
    p.press("Control+a")
    p.keys.type("77")
    p.press("Enter")
    p.saved()
    assert _kept(t)[1]["Km"] == "77"
    p.page.locator(".tg-row[data-r] button.tg-gut").first.tap()
    p.page.get_by_label("Km", exact=True).fill("5")
    p.page.get_by_label("Km", exact=True).press("Enter")
    p.saved()
    assert _kept(t)[0]["Km"] == "5"
    p.close()


def test_the_title_stands_where_every_page_has_it_and_a_phone_gets_44_px(browser: Any, serve: Any) -> None:  # noqa: F811
    """Crew issue #11: on a laptop the list says Tables at the title line, as Customers does; on a phone the title is
    in the bar, New table stands beside the two tabs, and every press in the list and the grid is 44 px."""
    t = _vans()
    p = Page(browser, serve.state.base, "", viewport={"width": 1440, "height": 900})
    p.until("!!document.querySelector('.tb-wall')")
    title = p.ask("(() => { const e = document.querySelector('.page--tables > .head h1'); return [e.textContent, e.getBoundingClientRect().width > 1]; })()")
    assert title == ["Tables", True], title
    assert "before anything is made" in p.ask("document.querySelector('.tb-start--file').innerText")
    p.close()
    p = Page(browser, serve.state.base, "", viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    p.until("!!document.querySelector('.tb-wall')")
    time.sleep(0.4)
    got = p.ask("(() => { const b = document.querySelector('.tb-head .acts .btn').getBoundingClientRect(), s = document.querySelector('.tb-head .switch').getBoundingClientRect(), f = document.querySelector('.tb-foot a').getBoundingClientRect(); return [Math.round(b.height), Math.abs(b.top + b.height / 2 - s.top - s.height / 2) < 4, b.right <= innerWidth, Math.round(f.height)]; })()")
    assert got == [44, True, True, 44], got
    assert p.ask("document.getElementById('barName').textContent") == "Tables"
    p.close()
    p = Page(browser, serve.state.base, t.id, viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    p.until("document.querySelectorAll('.tg-row[data-r]').length === 3")
    small = p.ask("[...document.querySelectorAll('.tb-views button[role=tab], .tb-tool, .tg-th__b, .tb-find .input, .tg-row[data-r] button.tg-gut')].filter((e) => e.checkVisibility()).map((e) => [e.className, Math.round(e.getBoundingClientRect().width), Math.round(e.getBoundingClientRect().height)]).filter(([, w, h]) => w < 44 || h < 43)")
    assert small == [], small
    p.close()
