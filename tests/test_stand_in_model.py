"""The stand-in model: it is what it says it is, and good enough to drive Ask and a helper job."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

import httpx
import pytest

from CortexOS.crew import model_words
from tests.stand_in_model import MODEL_ID, OUT_FILE, StandIn, think

SCHEMA = 'table: sales_2026 [Sales 2026.xlsx] ("Order No" REAL, "Customer" TEXT, "Region" TEXT, "Amount" REAL)\ntable: stock [stock.csv] ("sku" TEXT, "qty" REAL)'


def tool(name: str, **fields: str) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "parameters": {"type": "object", "properties": {k: {"type": v} for k, v in fields.items()}}}}


def play(question: str, tools: list[dict[str, Any]], answers: dict[str, list[str]], system: str = "") -> tuple[str, list[tuple[str, dict[str, Any]]]]:
    """Run it to its last words. ``answers`` are what each tool gives back, in order."""
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}, {"role": "user", "content": question}]
    steps: list[tuple[str, dict[str, Any]]] = []
    for n in range(12):
        text, call = think(messages, tools)
        if call is None:
            return text, steps
        steps.append(call)
        messages.append({"role": "assistant", "content": "", "tool_calls": [{"id": f"c{n}", "type": "function", "function": {"name": call[0], "arguments": json.dumps(call[1])}}]})
        messages.append({"role": "tool", "tool_call_id": f"c{n}", "content": answers[call[0]].pop(0)})
    raise AssertionError("it never came to an end")


ASK_TOOLS = [tool("find_words", words="string"), tool("open_place", place="string"), tool("calculate", sql="string")]


def test_ask_uses_the_tools_it_sees_and_names_its_source() -> None:
    said, steps = play("What is the total amount by region?", ASK_TOOLS, {"calculate": [f"[2] rows: 2 truncated: false\n{SCHEMA}\n\nRegion,total Amount\nNorth,1300\nSouth,300\n"]}, SCHEMA)
    assert steps == [("calculate", {"sql": 'SELECT "Region", ROUND(SUM("Amount"), 2) AS "total Amount" FROM sales_2026 GROUP BY 1 ORDER BY 2 DESC'})]
    assert "North: 1300 [2]" in said and "South: 300 [2]" in said


def test_ask_looks_at_the_tables_first_when_nobody_named_them() -> None:
    said, steps = play("How much stock is there in total?", ASK_TOOLS, {"calculate": [SCHEMA, f"rows: 1\n{SCHEMA}\n\ntotal qty\n7\n"]})
    assert [s[1]["sql"] for s in steps] == ["", 'SELECT ROUND(SUM("qty"), 2) AS "total qty" FROM stock'] and "is 7 [1]" in said


def test_ask_quotes_what_was_found_and_says_when_nothing_was() -> None:
    found = "[3] lease.pdf, page 2: The deposit is three months of rent, paid back within 30 days.\n[4] other words that do not matter here"
    said, steps = play("What does the lease say about the deposit?", ASK_TOOLS, {"find_words": [found]})
    assert steps == [("find_words", {"words": "lease say about deposit"})] and "three months of rent" in said and "[3]" in said
    nothing, _ = play("What about parking?", ASK_TOOLS, {"find_words": ["Nothing was found."]})
    assert "I did not find that" in nothing


def test_every_answer_says_that_no_ai_wrote_it() -> None:
    assert MODEL_ID == model_words.STAND_IN
    for tools, answers in ((ASK_TOOLS, {"find_words": ["none"]}), ([], {}), ([tool("ws_ls"), tool("ws_write", path="string"), tool("table_calc", sql="string")], {"ws_ls": ["(empty)"]})):
        said, _ = play("Hello there friend", tools, answers)
        assert MODEL_ID in said and "not by an AI" in said


def test_a_table_it_made_itself_is_not_read_as_new_data() -> None:
    mine = f'table: stand_in_summary [{OUT_FILE}] ("Region" TEXT, "total amount" REAL)\n{SCHEMA}'
    _, steps = play("total amount by region", [tool("calculate", sql="string")], {"calculate": ["x\n\nRegion,t\nNorth,1\n"]}, mine)
    assert "sales_2026" in steps[0][1]["sql"]


def test_over_http_streamed_and_not_with_usage() -> None:
    body = {"model": MODEL_ID, "messages": [{"role": "user", "content": "total by region"}], "tools": ASK_TOOLS}
    with StandIn() as model, httpx.Client(trust_env=False) as http:
        whole = http.post(f"{model.url}/chat/completions", json=body).json()
        assert whole["model"] == MODEL_ID and whole["usage"]["total_tokens"] > 0
        lines = http.post(f"{model.url}/chat/completions", json={**body, "stream": True, "stream_options": {"include_usage": True}}).text.split("\n\n")
        chunks = [json.loads(x[6:]) for x in lines if x.startswith("data: {")]
        parts = [c["choices"][0]["delta"] for c in chunks if c["choices"]]
        name = whole["choices"][0]["message"]["tool_calls"][0]["function"]
        said = "".join(t["function"].get("arguments", "") for p in parts for t in p.get("tool_calls", []))
        assert said == name["arguments"] and chunks[-1]["usage"]["prompt_tokens"] > 0 and lines[-2] == "data: [DONE]"
        assert http.get(f"{model.url}/models").json()["data"][0]["id"] == MODEL_ID


@pytest.mark.parametrize("extra", [["--fail", "429x1", "--retry-after", "3"]])
def test_it_starts_from_the_command_line(extra: list[str]) -> None:
    proc = subprocess.Popen([sys.executable, "-m", "tests.stand_in_model", "--port", "0", *extra], stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout is not None
        line = proc.stdout.readline()
        assert "(no AI)" in line
        url = line.split()[-1]
        with httpx.Client(trust_env=False) as http:
            first, second = (http.post(f"{url}/chat/completions", json={"messages": [{"role": "user", "content": "hi"}]}) for _ in range(2))
        assert (first.status_code, first.headers["retry-after"], second.status_code) == (429, "3", 200)
    finally:
        proc.terminate()
        proc.wait(5)
