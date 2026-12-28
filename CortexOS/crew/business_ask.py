"""``ask_business``: a helper puts one question to DMS and gets its checked answer.

DMS holds the connected databases, what each column means, and who may see what.
Crew only passes the question on: no SQL, no table names and no key go through a
helper. Set ``CREW_DMS_URL`` (this computer only) and ``CREW_DMS_SPACE``.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from cortex_contract.answer import Badge

from CortexOS.crew import effects, table_calc

log = logging.getLogger(__name__)

TIMEOUT_S = 150
MAX_ROWS = 100
OUT_CHARS = 7000  # the runtime cuts tool text at 8000
MAX_QUESTION = 4000  # ours, not DMS's: its ask route takes any length
# The badges that stand on an answer. Any other, one added later included, is not one.
# DMS writes its own names beside the contract's: read off its code and a live reply, 2026-12-22.
ANSWERED = frozenset(
    b.value for b in (Badge.CERTIFIED, Badge.GOVERNED_METRIC, Badge.QUERY_SKILL, Badge.SESSION, Badge.DOCUMENT)
)
DMS_ANSWERED = frozenset({"l0_certified", "l1_governed_metric", "l2_validated", "ai_sql_ran"})
REFUSED = frozenset({Badge.ABSTAIN.value, Badge.BLOCKED.value})

SPEC: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "ask_business",
        "description": (
            "Ask the company's connected business data (sales, invoices, customers, stock) one "
            "clear question in plain words. Name the period and what to count. The answer comes "
            "from the live database with the company's own definitions, so use it before "
            "guessing or asking the person for a file. One question for each call. Quote its "
            "figures exactly and tell the person which date or period they are for. If it says it cannot answer, say that. If it starts with NO ANSWER "
            "YET, it is asking back: nothing in it is a result, so ask the person which they mean."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "save_as": table_calc.SAVE_AS,
            },
            "required": ["question"],
        },
    },
}
effects.stays("ask_business")  # it only asks: crew/effects.py


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_a: Any, **_k: Any) -> None:
        return None


#: Told each answer that stands, as DMS gave it: (question, the reply, the text the helper got). ``check_proof`` keeps it, so that a person can see the query later.
HEARD: list[Callable[[str, dict[str, Any], str], None]] = []


def configured() -> bool:
    return bool(os.environ.get("CREW_DMS_URL", "").strip() and os.environ.get("CREW_DMS_SPACE", "").strip())


def _csv(rows: list[dict[str, Any]], show: Callable[[Any], Any] = lambda value: value) -> str:
    columns = list(dict.fromkeys(k for r in rows for k in r))
    buf = io.StringIO()
    out = csv.writer(buf, lineterminator="\n")
    out.writerow(map(show, columns))
    out.writerows([show(r.get(c, "")) for c in columns] for r in rows)
    return buf.getvalue()


def _table(rows: list[dict[str, Any]], there: int = 0) -> str:
    """The first of these rows. ``there``: how many there are, when more than these are known of."""
    if not rows:
        return ""
    shown, there = rows[:MAX_ROWS], max(there, len(rows))
    note = f"rows (first {len(shown)} of {there}):" if there > len(shown) else "rows:"
    return f"\n\n{note}\n{_csv(shown)}"


def _count(got: dict[str, Any], rows: list[dict[str, Any]]) -> int:
    """How many rows there are. DMS sends the first 50 of a large answer, and this number."""
    result = got.get("result")
    counts = [v.get("value") for v in got.get("values") or [] if isinstance(v, dict) and v.get("label") == "row_count"]
    counts += [result.get("row_count")] if isinstance(result, dict) else []
    return max((int(c) for c in counts if isinstance(c, (int, float))), default=0) if rows else 0


def _saved(rows: list[dict[str, Any]], there: int, save: Callable[[str], str]) -> str:
    """Every row that came, written down by code."""
    if not rows:
        return "(nothing was saved: this answer has no rows)"
    try:
        done = save(_csv(rows, lambda value: table_calc.safe_cell(value) if isinstance(value, str) else value))
    except (OSError, ValueError) as exc:
        return f"(not saved: {table_calc.no_path(exc)})"
    if there > len(rows):
        return f"({done}: only the first {len(rows)} of {there} rows. Ask for the rest in parts)"
    return f"({done}: all {len(rows)} rows)"


def reply(question: str, space: str = "") -> dict[str, Any] | str:
    """The whole answer as DMS sent it, or why there is none. ``space``: the company it is asked for, when that is not the open one."""
    text = (question or "").strip()
    if not text:
        return "DENIED: ask_business needs a question"
    if len(text) > MAX_QUESTION:
        return (
            f"DENIED: this question is too long ({len(text)} characters, the limit is {MAX_QUESTION}). "
            "Nothing was asked. Make it shorter, or ask it in parts."
        )
    if not configured():
        return "DENIED: no business data is connected yet"
    base = os.environ["CREW_DMS_URL"].strip().rstrip("/")
    where = urlsplit(base)
    if where.scheme != "http" or where.hostname not in {"127.0.0.1", "localhost", "::1"}:
        return "DENIED: CREW_DMS_URL must be an address on this computer"
    body = {"question": text, "space_id": space or os.environ["CREW_DMS_SPACE"].strip()}
    request = urllib.request.Request(  # noqa: S310 - checked above: http on this computer only
        base + "/v1/chat/ask",
        data=json.dumps(body).encode("utf-8"),
        headers={"content-type": "application/json"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=TIMEOUT_S) as answer:
            got = json.loads(answer.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        return f"DENIED: the business data refused the question (code {exc.code})"
    except (OSError, ValueError) as exc:
        return f"DENIED: the business data did not answer ({type(exc).__name__})"
    if not isinstance(got, dict) or not str(got.get("text") or "").strip():
        return "DENIED: the business data sent no answer"
    if got.get("demo_fallback_used"):
        return "DENIED: only sample data answered, not the company's own"
    return got


def run(question: str, save: Callable[[str], str] | None = None) -> str:
    """The answer in words, with its first rows. ``save`` gets all of them as CSV and says what became of it."""
    if isinstance(save, table_calc.Keeper) and (why := save.why_not()):
        return f"DENIED: {why}. Nothing was asked"  # an answer costs money and a minute
    got = reply(question)
    if isinstance(got, str):
        return got
    answer = str(got["text"]).strip()
    badge = str(got.get("badge") or "").strip().lower()
    if got.get("abstained") or badge in REFUSED:
        return f"NO ANSWER from the business data: {answer}"[:OUT_CHARS]
    if badge and badge not in ANSWERED | DMS_ANSWERED:
        return f"NO ANSWER YET: {answer}"[:OUT_CHARS]
    if isinstance(got.get("as_of"), str) and got["as_of"].strip():
        answer += f"\n(data as of {got['as_of'].strip()[:40]})"
    rows = [r for r in got["rows"] if isinstance(r, dict)] if isinstance(got.get("rows"), list) else []
    there = max(len(rows), _count(got, rows))
    if save is not None:
        answer += "\n" + _saved(rows, there, save)
    said = answer + _table(rows, there)
    said = said if len(said) <= OUT_CHARS else said[:OUT_CHARS] + "\n(cut here: ask for less)"
    for heard in list(HEARD):
        try:
            heard((question or "").strip(), got, said)
        except Exception:  # noqa: BLE001 - an answer is not lost because it could not be written down
            log.exception("ask_business: a listener failed")
    return said
