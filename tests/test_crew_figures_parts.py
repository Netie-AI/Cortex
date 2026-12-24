"""The business data beside the app: its words, its way to the AI model, its copy, and what a page says without it."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import app_parts, care_backup, company_app, figures_door
from CortexOS.crew import llm as llm_mod
from CortexOS.crew.outputs_figures import Scale
from tests.stand_in_model import think

OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


@pytest.fixture
def shared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("NETIE_BETWEEN", str(tmp_path / "between"))
    return tmp_path / "between"


# -- the words -------------------------------------------------------------------


def test_a_word_is_made_once_and_only_its_owner_can_read_it(shared: Path) -> None:
    got: list[str] = []
    many = [threading.Thread(target=lambda: got.append(app_parts.key("model"))) for _ in range(12)]
    [t.start() for t in many]
    [t.join() for t in many]
    assert len(got) == 12 and len(set(got)) == 1, "parts that start together must not each have a word of their own"
    assert got[0].startswith("ov_") and len(got[0]) == 51 and app_parts.key("engine") != got[0]
    assert sorted(p.name for p in shared.iterdir()) == ["engine.key", "model.key"]
    if os.name == "posix":
        assert (shared / "model.key").stat().st_mode & 0o777 == 0o600


def test_a_word_that_was_cut_off_stops_the_start(shared: Path) -> None:
    shared.mkdir()
    (shared / "engine.key").write_text("ov_12", encoding="ascii")
    with pytest.raises(app_parts.PartError, match="not whole"):
        app_parts.key("engine")


@pytest.mark.parametrize("name", ["../up", "Crew", "postgres", "saved", "a b"])
def test_a_name_for_the_figures_is_never_a_path_or_a_database_of_postgres(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv("NETIE_DATA", name)
    with pytest.raises(app_parts.PartError):
        app_parts.name()


# -- the door to the AI model ----------------------------------------------------


@pytest.fixture
def door(shared: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    asked: list[dict[str, Any]] = []

    async def chat(model: str, messages: list[dict[str, Any]], **how: Any) -> llm_mod.LLMResult:
        asked.append({"model": model, "messages": messages, **how})
        if messages[0]["content"] == "fail":
            raise llm_mod.LLMError("The AI service is getting too many requests at once.", kind="busy")
        return llm_mod.LLMResult(tool_calls=[llm_mod.ToolCall("c1", "run_sql", {"sql": "SELECT '金额'"})], finish_reason="tool_calls", prompt_tokens=7, completion_tokens=2, model="m")

    monkeypatch.setattr(llm_mod, "resolve_route", lambda: llm_mod.Route("x", "openvault/auto", None, "test", "openvault"))
    monkeypatch.setattr(llm_mod, "record_usage", lambda got, **_k: asked.append({"counted": got.prompt_tokens}))
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    made = figures_door.Door(0, app_parts.key("model"), loop, chat)
    made.asked = asked  # type: ignore[attr-defined]
    yield made
    made.close()
    loop.call_soon_threadsafe(loop.stop)


def ask(door: Any, body: Any, word: str | None = None, path: str = figures_door.PATH) -> tuple[int, dict[str, Any]]:
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    head = {"Authorization": f"Bearer {app_parts.key('model') if word is None else word}", "content-type": "application/json"}
    try:
        with OPEN(urllib.request.Request(f"http://127.0.0.1:{door.port}{path}", data=data, headers=head), timeout=10) as reply:
            return reply.status, json.loads(reply.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_the_figures_ask_the_model_that_the_app_uses(door: Any) -> None:
    tools = [{"type": "function", "function": {"name": "run_sql"}}]
    code, got = ask(door, {"role": "sql", "messages": [{"role": "user", "content": "q"}], "tools": tools, "max_tokens": 999999})
    call = got["choices"][0]["message"]["tool_calls"][0]["function"]
    assert code == 200 and call["name"] == "run_sql" and json.loads(call["arguments"]) == {"sql": "SELECT '金额'"}
    assert door.asked[0]["model"] == "openvault/auto" and door.asked[0]["tools"] == tools and door.asked[0]["max_tokens"] == figures_door.MAX_TOKENS
    assert door.asked[1] == {"counted": 7}, "what the figures cost is counted with the rest"


@pytest.mark.parametrize("word", ["", "ov_" + "0" * 48, "wörd"])
def test_nobody_else_can_use_the_model_through_it(door: Any, word: str) -> None:
    assert ask(door, {"messages": []}, word=word.encode("utf-8").decode("latin-1"))[0] == 401
    assert door.asked == []


def test_it_does_one_thing_and_only_on_this_computer(door: Any) -> None:
    assert door.server.server_address[0] == "127.0.0.1"
    assert ask(door, {"messages": []}, path="/v1/models")[0] == 404
    assert [ask(door, b)[0] for b in (b"{", b"[]", {"messages": [], "max_tokens": "many"})] == [400, 400, 400]
    assert door.asked == []


def test_why_the_model_was_silent_is_kept_for_the_page(door: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    assert ask(door, {"messages": [{"role": "user", "content": "fail"}]})[0] == 429
    assert door.problem == "The AI service is getting too many requests at once."

    def none() -> None:
        raise llm_mod.LLMError("no model provider configured (set CREW_PROVIDER ...)")

    monkeypatch.setattr(llm_mod, "resolve_route", none)
    assert ask(door, {"messages": [{"role": "user", "content": "q"}]})[0] == 502
    assert door.problem == figures_door.NO_MODEL and "Vault" in door.problem and "CREW_" not in door.problem


# -- the page --------------------------------------------------------------------


class Dms:
    """Business data on this computer that can be silent, gone, or without a model."""

    def __init__(self) -> None:
        self.fit, self.view = "model_unavailable", 200
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a: object) -> None:
                return

            def say(self, code: int, body: dict[str, Any]) -> None:
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                tile = {"id": "owed", "group": "money", "kind": "totals", "title": "Owed", "question": "q", "status": "unfitted", "columns": [], "rows": []}
                self.say(outer.view, {"tiles": [tile]})

            def do_POST(self) -> None:
                self.rfile.read(int(self.headers["content-length"]))
                self.say(200, {"status": outer.fit})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"


@pytest.fixture
def dms() -> Iterator[Dms]:
    made = Dms()
    yield made
    made.server.shutdown()
    made.server.server_close()


@pytest.fixture
def client(tmp_path: Path, dms: Dms, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    from CortexOS.crew.server import create_app

    for name, value in {"CREW_AUDIENCE": "customer", "CREW_DATA_DIR": str(tmp_path / "data"), "CREW_DMS_URL": dms.url, "CREW_DMS_SPACE": "mine"}.items():
        monkeypatch.setenv(name, value)
    with TestClient(create_app()) as made:
        yield made


def built(client: TestClient) -> dict[str, Any]:
    client.post("/crew/company/numbers/build")
    for _ in range(100):
        state = client.get("/crew/company/numbers").json()["building"]
        if not state["running"]:
            return state
        time.sleep(0.05)
    raise AssertionError("the figures were never done")


def test_figures_without_a_model_say_so_and_are_not_called_done(client: TestClient, dms: Dms) -> None:
    state = built(client)
    assert state["problems"] == 1 and state["why"] == company_app.NO_ANSWER
    dms.fit = "ok"
    assert built(client)["why"] == ""


def test_each_way_to_have_no_figures_has_a_sentence_of_its_own(client: TestClient, dms: Dms, monkeypatch: pytest.MonkeyPatch) -> None:
    views = company_app._views

    def said() -> tuple[int, str]:
        views.kept.clear()
        got = client.get("/crew/company/numbers")
        return got.status_code, got.json()["detail"]

    dms.view = 404
    code, words = said()
    assert code == 404 and "does not know this company" in words and "load your files again" in words
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        monkeypatch.setenv("CREW_DMS_URL", f"http://127.0.0.1:{s.getsockname()[1]}")
        code, words = said()
        assert code == 502 and "does not answer now" in words and "goes on working" in words
    monkeypatch.setenv("CREW_DMS_URL", "")
    code, words = said()
    assert code == 503 and "not connected yet" in words and "work without it" in words
    monkeypatch.setenv("CREW_DMS_URL", dms.url)
    monkeypatch.setenv("CREW_DMS_SPACE", "")
    assert said() == (409, "No company data is loaded yet. Open Set up first.")


# -- the copy --------------------------------------------------------------------


def test_a_backup_takes_the_copy_of_the_figures_along_and_puts_it_where_they_look(shared: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    data, there = tmp_path / "crew", shared / app_parts.SAVED
    data.mkdir()
    (data / "a.txt").write_text("a", encoding="utf-8")
    assert care_backup.main(["make", "--data", str(data), "--to", str(tmp_path / "without.zip")]) == 0
    assert "Without the figures" in capsys.readouterr().out, "a backup that lacks something says so"
    (there / "files").mkdir(parents=True)
    (there / "files" / "dms.duckdb").write_bytes(b"rows")
    (there / app_parts.LIST).write_text(json.dumps({"made_at": "2026-12-24T20:00:00+00:00"}), encoding="utf-8")
    assert care_backup.main(["make", "--data", str(data), "--to", str(tmp_path / "x.zip")]) == 0
    assert "2026-12-24T20:00:00" in capsys.readouterr().out
    assert care_backup.main(["restore", str(tmp_path / "x.zip"), "--data", str(tmp_path / "restored-1")]) == 0
    assert "NETIE_DATA=restored-1" in capsys.readouterr().out
    assert (shared / "restored-1" / "files" / "dms.duckdb").read_bytes() == b"rows"
    if os.name == "posix":
        assert (shared / "restored-1").stat().st_mode & 0o777 == 0o700
    assert sorted(p.name for p in (tmp_path / "restored-1").iterdir()) == ["a.txt", "care.db"], "the app's own folder holds only its own"
    assert care_backup.main(["restore", str(tmp_path / "x.zip"), "--data", str(tmp_path / "other"), "--figures", "restored-1"]) == 1, "never over something"
    assert care_backup.main(["restore", str(tmp_path / "x.zip"), "--data", str(tmp_path / "Not a name")]) == 1
    assert care_backup.main(["restore", str(tmp_path / "without.zip"), "--data", str(tmp_path / "bare")]) == 0
    assert not (shared / "bare").exists()


# -- numbers and the stand-in ----------------------------------------------------


def test_a_half_goes_up_on_a_slide_as_it_does_in_excel() -> None:
    rows = [Decimal("8950.50"), Decimal("12728.50"), Decimal("20934.50"), Decimal("-8950.50")]
    scale = Scale.of(rows, "MYR")
    assert [scale.plot(v) for v in rows] == [8951.0, 12729.0, 20935.0, -8951.0]
    assert scale.text(rows[0]) == "RM 8,951"


def test_the_stand_in_writes_a_figure_only_from_columns_that_are_there() -> None:
    schema = "<schema>\nbronze.expenses\n  date DATE samples: x\n  amount DECIMAL(38,2) samples: 1\n\nbronze.orders\n  date DATE samples: x\n  customer VARCHAR samples: x\n  amount DECIMAL(38,2) samples: 1\n  amount_currency VARCHAR samples: MYR, $\n</schema>"
    tools = [{"type": "function", "function": {"name": "run_sql"}}]

    def said(question: str) -> Any:
        return think([{"role": "system", "content": schema}, {"role": "user", "content": f"<question>\n{question}\n</question>"}], tools)

    sql = said("What were total sales in each calendar month?")[1][1]["sql"]
    assert "bronze.orders" in sql and "expenses" not in sql and "MODE" in sql, "two currencies are not added up"
    words, call = said("Which suppliers deliver late?")
    assert call is None and "not by an AI" in words
