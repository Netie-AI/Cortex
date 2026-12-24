"""A stand-in for an AI model, for tests and for showing the app without a key. It is no AI.

It answers by a few simple rules, on this computer, and costs nothing. Its model id is
``stand-in-simulated`` and every answer ends with a line that says so. Never use it to show what a
real model would write, how good it is, how fast it is or what it costs.

Start it::

    python -m tests.stand_in_model --port 8199

Then start Crew against it (the test and demo path, ``CREW_DEMO_DIRECT``, AGENTS.md rule 5)::

    CREW_DEMO_DIRECT=1
    CREW_OPENVAULT=0                      # so that the made-up key below is not offered to a vault
    CREW_ALLOW_OLLAMA=0
    CREW_PROVIDER=openai-compatible
    CREW_OPENAI_BASE_URL=http://127.0.0.1:8199/v1
    CREW_OPENAI_MODEL=stand-in-simulated
    OPENAI_API_KEY=no-key-needed          # the client library wants some word here
    CREW_AUDIENCE=customer                # the customer app
    CREW_ENGINE_URL=http://127.0.0.1:9    # unless DMS runs too

Leave ``CREW_MODEL`` and every other provider key unset.

What it can drive:

* **Ask**: it looks for a tool to find words and one to calculate (by their names and fields in the
  request), uses them, and answers from what they gave back, with their ``[n]`` numbers.
* **A helper job**: it lists the files, calculates a total for each group with ``table_calc``, writes
  that as a CSV file and reports.
* **The figures on Numbers** (what DMS asks): one SELECT for sales by month, by customer and by item, customers
  gone quiet, money owed, and stock to reorder, from the column names. Any other figure it cannot do, and says so.
  Give Crew and DMS the same ``CREW_FIGURES_DOOR``, and the figures come from here too.
* Anything else: one sentence.

``--like-deepseek`` makes it as strict as DeepSeek's API: it thinks unless told not to, sends
``reasoning_content``, and answers 400 when a request with tools leaves that out of an earlier turn.
``--fail 429x2 --retry-after 1`` answers the first two requests with 429. A message that contains
``/stand-in cut``, ``/stand-in empty`` or ``/stand-in bad-json`` gets an answer with that fault.
"""

from __future__ import annotations

import argparse
import json
import re
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

MODEL_ID = "stand-in-simulated"
LABEL = f"(Simulated answer from {MODEL_ID}: written by simple rules, not by an AI.)"
OUT_FILE = "stand-in summary.csv"
SECRET_THOUGHT = "PRIVATE-REASONING the person must never read this"

_WORK_WORDS = frozenset(
    "a all an and are at be by can do does each every file files for from give go have how i in is it its list make many me much my of on or our "
    "per please save show sum tell that the their them there these this to total totals us we what when where which who with write you your csv".split()
)
_TABLE = re.compile(r"^table: (\w+) \[([^\]]*)\] \((.*)\)\s*$", re.M)
_COLUMN = re.compile(r'"((?:[^"]|"")+)" (\w+)')
_NOT_A_MEASURE = re.compile(r"\b(id|no|num|number|code|year|date|phone|postcode|line)\b", re.I)
_SOURCE = re.compile(r"\[(\d{1,3})\]")


def _text(content: Any) -> str:
    if isinstance(content, list):
        return "\n".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
    return str(content or "")


def _words(text: str) -> list[str]:
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z0-9]+", text.lower().replace("_", " "))]


def _tool(tools: list[dict[str, Any]], names: str, field: str = "") -> dict[str, Any] | None:
    """The first tool whose name fits, and that has a field that fits when one is wanted."""
    for tool in tools:
        fn = tool.get("function") or {}
        fields = (fn.get("parameters") or {}).get("properties") or {}
        if re.search(names, str(fn.get("name") or "")) and (not field or any(re.fullmatch(field, f) for f in fields)):
            return fn
    return None


def _field(fn: dict[str, Any], names: str) -> str:
    return next(f for f in fn["parameters"]["properties"] if re.fullmatch(names, f))


class Turn:
    """What was asked last, and what the tools gave back since."""

    def __init__(self, messages: list[dict[str, Any]]) -> None:
        last = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
        self.asked = _text(messages[last].get("content")) if last >= 0 else ""
        self.before = "\n".join(_text(m.get("content")) for m in messages[: last + 1])
        names = {c["id"]: c["function"] for m in messages[last + 1 :] for c in m.get("tool_calls") or []}
        self.done = [
            (str(names.get(m.get("tool_call_id"), {}).get("name") or ""), str(names.get(m.get("tool_call_id"), {}).get("arguments") or ""), _text(m.get("content")))
            for m in messages[last + 1 :]
            if m.get("role") == "tool"
        ]

    def of(self, fn: dict[str, Any] | None) -> list[tuple[str, str]]:
        return [(args, text) for name, args, text in self.done if fn and name == fn["name"]]


def _select(schema: str, question: str) -> tuple[str, str, str]:
    """One SELECT for the question: (sql, what is added up, what it is grouped by). Simple word matching."""
    asked = set(_words(question)) - _WORK_WORDS
    best: tuple[int, str, str, str] | None = None
    for name, _file, inside in _TABLE.findall(schema):
        if name.startswith("stand_in_summary"):
            continue
        columns = _COLUMN.findall(inside)
        numbers = [c for c, kind in columns if kind == "REAL" and not _NOT_A_MEASURE.search(c)]
        texts = [c for c, kind in columns if kind == "TEXT" and not _NOT_A_MEASURE.search(c)]
        near = lambda c: len(asked & set(_words(c)))  # noqa: E731
        measure = max(numbers, key=near, default="")
        group = max(texts, key=near, default="")
        if not near(group) and not re.search(r"\b(by|per|each|every|which|top|most|least)\b", question.lower()):
            group = ""
        score = near(name) + near(measure) * 2 + near(group) * 2 + bool(measure)
        if best is None or score > best[0]:
            best = (score, name, measure, group)
    if best is None:
        return "", "", ""
    _, name, measure, group = best
    value = f'ROUND(SUM("{measure}"), 2) AS "total {measure}"' if measure else 'COUNT(*) AS "number of rows"'
    if group:
        return f'SELECT "{group}", {value} FROM {name} GROUP BY 1 ORDER BY 2 DESC', measure, group
    return f"SELECT {value} FROM {name}", measure, ""


def _rows(result: str) -> list[str]:
    """The CSV part of what a calculation gave back: the lines after the last empty one."""
    body = result.replace("\r", "").rstrip("\n").rsplit("\n\n", 1)[-1].split("\n")
    return [line for line in body if line.strip()]


def _bad(text: str) -> bool:
    return bool(re.match(r"\s*(denied|tool error|error|refused|no such)", text, re.I))


def _source(result: str, nth: int) -> str:
    found = _SOURCE.search(result)
    return f"[{found[1] if found else nth}]"


Answer = tuple[str, tuple[str, dict[str, Any]] | None]


def think(messages: list[dict[str, Any]], tools: list[dict[str, Any]], wants_json: bool = False) -> Answer:
    """(words, None) for an answer, or ('', (tool, arguments)) for the next step."""
    turn = Turn(messages)
    if business := {str((t.get("function") or {}).get("name")) for t in tools} & {"run_sql", "return_answer", "list_quantities", "give_insights"}:
        return _figures(messages, business)
    if wants_json:
        return "{}", None
    list_files = _tool(tools, r"(^|_)ls$|list_files")
    write = _tool(tools, r"write", "path")
    calc = _tool(tools, r"calc", "sql|query|select")
    find = _tool(tools, r"find|search", "query|q|words?|text|what|question")
    if list_files and write and calc:
        return _job(turn, list_files, write, calc)
    if find or calc:
        return _ask(turn, find, calc)
    asked = " ".join(turn.asked.split())[:120]
    return f'I read: "{asked}". I have no tool for that here. {LABEL}', None


_SCHEMA = re.compile(r"<schema>\n(.*?)</schema>", re.S)
_MONEY = re.compile(r"amount|sales|total|value|金额", re.I)
_AGO = "INTERVAL {} {}"


def _pick(columns: list[tuple[str, str]], names: str, kinds: str = "") -> str:
    return next((c for c, kind in columns if re.search(names, c, re.I) and re.match(kinds, kind)), "")


def _figure(schema: str, question: str) -> str:
    """The SELECT for one figure of Numbers, or '' when the columns do not hold it. Made for simple files, not clever."""
    q = question.lower()
    for block in schema.strip().split("\n\n"):
        table, *lines = block.strip().split("\n")
        columns = [(m[1], m[2]) for m in (re.match(r"\s+(\S+) ([A-Z]+)", x) for x in lines) if m]
        due, day = _pick(columns, r"due", "DATE"), _pick([c for c in columns if "due" not in c[0]], r"date|_on$|日期", "DATE")
        who, what = _pick(columns, r"customer|client|客户", "VARCHAR"), _pick(columns, r"categor|item|product|产品", "VARCHAR")
        money = _pick(columns, _MONEY.pattern, r"DECIMAL|DOUBLE|BIGINT|INTEGER")
        have, least = _pick(columns, r"on_hand|quantity|qty|stock"), _pick(columns, r"reorder")
        # Two currencies in one column are never added up: only the one the company sells in most is, with the rows that name none.
        coin = _pick(columns, rf"^{money}_currency$") if money else ""
        only = f"(\"{coin}\" IS NULL OR \"{coin}\" = (SELECT MODE(\"{coin}\") FROM {table}))" if coin else "TRUE"
        year = f'"{day}" > (SELECT MAX("{day}") FROM {table}) - {_AGO.format(12, "MONTH")}'
        top = 'GROUP BY LOWER("{0}") ORDER BY sales DESC LIMIT 10'
        if "reorder level" in q and have and least:
            return f'SELECT "{what}" AS product, "{have}", "{least}" FROM {table} WHERE "{have}" <= "{least}" ORDER BY "{have}" - "{least}" LIMIT 10'
        if not (day and money) or re.search(r"expense|purchase|payment|spend|target|invoices_found", table):
            continue  # money that is not a sale
        if "total sales in each calendar month" in q:
            return f"SELECT STRFTIME(\"{day}\", '%Y-%m') AS month, SUM(\"{money}\") AS sales FROM {table} WHERE {only} GROUP BY 1 ORDER BY 1"
        if "top 10 customers" in q and who:
            return f'SELECT MAX("{who}") AS customer, SUM("{money}") AS sales FROM {table} WHERE {only} AND {year} ' + top.format(who)
        if "product category" in q and what:
            return f'SELECT MAX("{what}") AS category, SUM("{money}") AS sales FROM {table} WHERE {only} AND {year} ' + top.format(what)
        if "last 90 days" in q and who:
            return (
                f'SELECT MAX("{who}") AS customer, MAX("{day}") AS last_purchase, SUM("{money}") AS sales FROM {table} WHERE {only} '
                f'GROUP BY LOWER("{who}") HAVING MAX("{day}") < (SELECT MAX("{day}") FROM {table}) - {_AGO.format(90, "DAY")} ORDER BY sales DESC LIMIT 10'
            )
        paid = _pick(columns, r"paid|settled", "VARCHAR")
        if due and paid and re.search(r"owe us in total|owe the most", q):
            open_, late = f"LOWER(COALESCE(\"{paid}\", '')) NOT IN ('y', 'yes', 'paid')", f'"{due}" < (SELECT MAX("{day}") FROM {table})'
            if "in total" in q:
                return f'SELECT SUM("{money}") AS outstanding_amount, SUM("{money}") FILTER (WHERE {late}) AS overdue_amount FROM {table} WHERE {only} AND {open_}'
            if who:
                return (
                    f'SELECT MAX("{who}") AS customer, SUM("{money}") AS overdue_amount, COUNT(*) AS overdue_invoices, MIN("{due}") AS earliest_due '
                    f'FROM {table} WHERE {only} AND {open_} AND {late} GROUP BY LOWER("{who}") ORDER BY 2 DESC LIMIT 10'
                )
    return ""


def _figures(messages: list[dict[str, Any]], names: set[str]) -> Answer:
    """What DMS asks in turn: the SELECT, a sentence about its rows, and which numbers that sentence states."""
    said = "\n".join(_text(m.get("content")) for m in messages)
    if "list_quantities" in names:
        return "", ("list_quantities", {"quantities": []})
    if "give_insights" in names:
        return "", ("give_insights", {"insights": []})
    if "return_answer" in names:
        return "", ("return_answer", {"direct_answer": "The rows are in the table.", "explanation": LABEL, "chart_hint": "none", "caveats": "none", "figures": []})
    schema = _SCHEMA.search(said)
    sql = _figure(schema[1], said.rsplit("<question>", 1)[-1].split("</question>")[0]) if schema else ""
    if sql and not any(m.get("role") == "tool" for m in messages):
        return "", ("run_sql", {"sql": sql})
    return f"The tables here do not hold that. {LABEL}", None


def _job(turn: Turn, list_files: dict[str, Any], write: dict[str, Any], calc: dict[str, Any]) -> Answer:
    sql = _field(calc, "sql|query|select")
    listed, sums, wrote = turn.of(list_files), turn.of(calc), turn.of(write)
    if not listed:
        return "", (list_files["name"], {})
    if not re.search(r"\.(csv|tsv|xlsx?)\b", listed[0][1], re.I):
        return f"I looked at the files and found no table to work with.\n\n{listed[0][1][:600]}\n\n{LABEL}", None
    if not sums:
        return "", (calc["name"], {sql: ""})
    if len(sums) == 1:
        select, _, _ = _select(sums[0][1], turn.asked)
        if not select:
            return f"I found the files but no table in them that I could read. {LABEL}", None
        return "", (calc["name"], {sql: select})
    if _bad(sums[1][1]):
        return f"The calculation did not work, so I made no file. {LABEL}", None
    rows = _rows(sums[1][1])
    if not wrote:
        return "", (write["name"], {"path": OUT_FILE, "content": "\n".join(rows) + "\n"})
    if _bad(wrote[0][1]):
        return f"I worked out the numbers but could not save them. {LABEL}", None
    shown = "\n".join(f"- {line}" for line in rows[1:6])
    more = f"\n- and {len(rows) - 6} more in the file" if len(rows) > 6 else ""
    return f"I listed the files, worked out {rows[0]}, and saved it as {OUT_FILE}.\n\n{shown}{more}\n\n{LABEL}", None


def _ask(turn: Turn, find: dict[str, Any] | None, calc: dict[str, Any] | None) -> Answer:
    counting = bool(re.search(r"how (many|much)|total|sum\b|average|highest|lowest|most|least|top\b|by |per |which", turn.asked.lower()))
    if calc and counting:
        sql, sums = _field(calc, "sql|query|select"), turn.of(calc)
        schema = "\n".join([turn.before, *(text for _, text in sums)])
        if not _TABLE.search(schema) and not sums:
            return "", (calc["name"], {sql: ""})
        select, measure, group = _select(schema, turn.asked)
        ran = [text for args, text in sums if select and select in json.loads(args or "{}").get(sql, "")]
        if select and not ran:
            return "", (calc["name"], {sql: select})
        if ran and not _bad(ran[0]) and len(rows := _rows(ran[0])) > 1:
            n = _source(ran[0], 1)
            if group:
                parts = "\n".join(f"- {line.replace(',', ': ', 1)} {n}" for line in rows[1:6])
                return f"Total {measure or 'rows'} by {group}, highest first:\n\n{parts}\n\n{LABEL}", None
            return f"The total {measure or 'number of rows'} is {rows[1]} {n}.\n\n{LABEL}", None
    if find:
        field, found = _field(find, "query|q|words?|text|what|question"), turn.of(find)
        if not found:
            words = [w for w in re.findall(r"[\w-]+", turn.asked) if w.lower() not in _WORK_WORDS and len(w) > 2][:6]
            many = find["parameters"]["properties"][field].get("type") == "array"
            return "", (find["name"], {field: words if many else " ".join(words) or turn.asked[:80]})
        lines = [ln.strip() for ln in found[0][1].splitlines() if len(ln.strip()) > 20]
        asked = set(_words(turn.asked)) - _WORK_WORDS
        best = max(lines, key=lambda ln: len(asked & set(_words(ln))), default="")
        if best and not _bad(found[0][1]) and asked & set(_words(best)):
            said = _SOURCE.sub("", best).strip(" -:\t")[:240]
            return f'The files say: "{said}" {_source(best if _SOURCE.search(best) else found[0][1], 1)}\n\n{LABEL}', None
    return f"I did not find that in what I was given.\n\n{LABEL}", None


# -- the server ---------------------------------------------------------------


class StandIn:
    """``with StandIn() as s:`` runs it on a free port. ``s.seen`` holds the requests, ``s.url`` ends in /v1."""

    def __init__(self, port: int = 0, *, like_deepseek: bool = False, fail: int = 0, times: int = 0, retry_after: str = "") -> None:
        self.like_deepseek, self.fail, self.times, self.retry_after = like_deepseek, fail, times, retry_after
        self.seen: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_a: Any) -> None:  # a request holds what people wrote
                return

            def do_GET(self) -> None:
                self._json(200, {"object": "list", "data": [{"id": MODEL_ID, "object": "model", "owned_by": "stand-in"}]})

            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if not self.path.rstrip("/").endswith("/chat/completions"):
                    return self._json(404, {"error": {"message": "only /v1/chat/completions is here"}})
                try:
                    body = json.loads(raw)
                except ValueError:
                    return self._json(400, {"error": {"message": "the body is not JSON"}})
                status, answer = outer.reply(body)
                if status != 200:
                    return self._json(status, answer, {"Retry-After": outer.retry_after} if outer.retry_after else {})
                if not body.get("stream"):
                    return self._json(200, answer)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                for chunk in outer.chunks(answer, bool((body.get("stream_options") or {}).get("include_usage"))):
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")
                self.close_connection = True

            def _json(self, status: int, body: dict[str, Any], more: dict[str, str] | None = None) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                for name, value in {"Content-Type": "application/json", "Content-Length": str(len(data)), **(more or {})}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def __enter__(self) -> StandIn:
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_a: Any) -> None:
        self.server.shutdown()
        self.server.server_close()

    def reply(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        with self._lock:
            self.seen.append(body)
            failing = self.times > 0
            self.times -= failing
        if failing:
            return self.fail, {"error": {"message": f"{MODEL_ID}: told to answer {self.fail}", "type": "stand_in_error"}}
        messages, tools = list(body.get("messages") or []), list(body.get("tools") or [])
        thinking = self.like_deepseek and (body.get("thinking") or {}).get("type") != "disabled"
        if thinking and tools and any(m.get("role") == "assistant" and "reasoning_content" not in m for m in messages):
            return 400, {"error": {"message": "The `reasoning_content` in the thinking mode must be passed back to the API.", "type": "invalid_request_error"}}
        text, call = think(messages, tools, (body.get("response_format") or {}).get("type") == "json_object")
        finish, arguments = "tool_calls" if call else "stop", json.dumps(call[1]) if call else ""
        fault = re.search(r"/stand-in (cut|empty|bad-json)", Turn(messages).asked)
        if fault and fault[1] == "cut" and not call:
            text, finish = text[:60], "length"
        elif fault and fault[1] == "empty":
            text, call, finish = "", None, "stop"
        elif fault and call and not Turn(messages).done:
            arguments = '{"path": "x'
        message: dict[str, Any] = {"role": "assistant", "content": text or None if call else text}
        if thinking:
            message["reasoning_content"] = SECRET_THOUGHT
        if call:
            message["tool_calls"] = [{"id": f"call_{len(self.seen)}", "type": "function", "function": {"name": call[0], "arguments": arguments}}]
        used, wrote = len(json.dumps([messages, tools])) // 4, max(1, len(json.dumps(message)) // 4)
        return 200, {
            "id": f"stand-in-{len(self.seen)}", "object": "chat.completion", "created": int(time.time()), "model": MODEL_ID,
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": {"prompt_tokens": used, "completion_tokens": wrote, "total_tokens": used + wrote},
        }  # fmt: skip

    def chunks(self, answer: dict[str, Any], usage: bool) -> Iterator[dict[str, Any]]:
        head = {k: answer[k] for k in ("id", "created", "model")} | {"object": "chat.completion.chunk"}
        message, finish = answer["choices"][0]["message"], answer["choices"][0]["finish_reason"]

        def part(delta: dict[str, Any], end: str | None = None) -> dict[str, Any]:
            return {**head, "choices": [{"index": 0, "delta": delta, "finish_reason": end}]}

        yield part({"role": "assistant", "content": ""})
        for piece in re.findall(r"\S+\s*", message.get("reasoning_content") or ""):
            yield part({"reasoning_content": piece})
        for piece in re.findall(r"\S+\s*|\s+", message.get("content") or ""):
            yield part({"content": piece})
        for i, call in enumerate(message.get("tool_calls") or []):
            written = call["function"]["arguments"]
            yield part({"tool_calls": [{"index": i, "id": call["id"], "type": "function", "function": {"name": call["function"]["name"], "arguments": written[:9]}}]})
            yield part({"tool_calls": [{"index": i, "function": {"arguments": written[9:]}}]})
        yield part({}, finish)
        if usage:
            yield {**head, "choices": [], "usage": answer["usage"]}


def main() -> None:
    parser = argparse.ArgumentParser(description="A stand-in for an AI model. It is no AI.")
    parser.add_argument("--port", type=int, default=8199)
    parser.add_argument("--like-deepseek", action="store_true")
    parser.add_argument("--fail", default="", help="for example 429x2: answer the first two requests with 429")
    parser.add_argument("--retry-after", default="")
    given = parser.parse_args()
    code, _, times = given.fail.partition("x")
    served = StandIn(given.port, like_deepseek=given.like_deepseek, fail=int(code or 0), times=int(times or bool(code)), retry_after=given.retry_after)
    print(f"{MODEL_ID} (no AI) at {served.url}", flush=True)
    try:
        served.server.serve_forever()
    except KeyboardInterrupt:
        served.server.server_close()


if __name__ == "__main__":
    main()
