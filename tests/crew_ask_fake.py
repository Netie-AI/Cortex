"""A model for Ask that is a script, and files that are invented. No socket is opened by any of it.

``Script`` answers by the words of the question: a list of steps, each a tool call, a text, or a function of what the
tools said so far. ``python -m tests.crew_ask_fake --port 8031 --data FOLDER`` runs the app with it, to look at.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from CortexOS.crew.llm import LLMResult, ToolCall


def call(name: str, **args: Any) -> tuple[str, dict[str, Any]]:
    return name, args


class Script:
    def __init__(self, **steps: Any) -> None:
        self.steps: dict[str, list[Any]] = {k.replace("_", " "): v for k, v in steps.items()}
        self.asked: list[dict[str, Any]] = []
        self.wait = 0.0
        self.breaks = False

    @staticmethod
    def told(messages: list[dict[str, Any]]) -> list[str]:
        """What the tools said to this question, oldest first."""
        return [str(m["content"]) for m in messages if m["role"] == "tool"]

    async def __call__(self, model: str, messages: list[dict[str, Any]], *, tools: Any = None, **_more: Any) -> LLMResult:
        self.asked.append({"model": model, "messages": [dict(m) for m in messages], "tools": [t["function"]["name"] for t in tools or []]})
        if self.wait:
            await asyncio.sleep(self.wait)
        if self.breaks:
            raise RuntimeError("the provider is away")
        question = next(str(m["content"]).rsplit("The question:\n", 1)[-1] for m in reversed(messages) if m["role"] == "user" and "The question:\n" in str(m["content"]))
        plan = next((v for k, v in self.steps.items() if k.lower() in question.lower()), ["I have no script for this."])
        at = sum(m["role"] == "assistant" and (bool(m.get("tool_calls")) or n > self._start(messages)) for n, m in enumerate(messages))
        step = plan[min(at, len(plan) - 1)]
        if isinstance(step, Callable):  # type: ignore[arg-type]
            step = step(self.told(messages))
        if isinstance(step, str):
            return LLMResult(text=step, prompt_tokens=400, completion_tokens=80, model=model)
        steps = step if isinstance(step, list) else [step]
        return LLMResult(tool_calls=[ToolCall(f"c{at}-{i}", n, a) for i, (n, a) in enumerate(steps)], prompt_tokens=400, completion_tokens=30, model=model)

    @staticmethod
    def _start(messages: list[dict[str, Any]]) -> int:
        return max(n for n, m in enumerate(messages) if m["role"] == "user" and "The question:\n" in str(m["content"]))


def table(rows: list[list[Any]]) -> bytes:
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue().encode()


QUOTES = {
    "Quote Ampang Paper.txt": "QUOTATION Q-7781\nAmpang Paper Example Sdn Bhd\nA4 paper 80 gsm, 500 boxes at RM 12.40 a box\nTotal RM 6,200.00\nDelivery 5 days. Payment 30 days after the invoice.\nValid until 15 January 2027",
    "Quote Bestari Print.txt": "QUOTATION BP-2026-119\nBestari Print Example Enterprise\nA4 paper 80 gsm, 500 boxes at RM 10.00 a box\nTotal RM 5,000.00\nDelivery 14 days. Payment before delivery.\nValid until 31 December 2026",
    "Quote Cahaya Office.txt": "QUOTATION CO/554\nCahaya Office Example\nA4 paper 80 gsm, 500 boxes at RM 11.10 a box\nTotal RM 5,550.00\nDelivery 7 days. Payment 14 days after the invoice.",
}
OWED = table([["Invoice", "Customer", "Due", "Amount", "Paid"], ["INV-1001", "Kedai Contoh Satu", "2026-10-31", "4200.00", "no"], ["INV-1002", "Demo Hardware Trading", "2026-11-15", "1850.50", "yes"], ["INV-1003", "Contoh Foods", "2026-11-30", "7310.25", "no"], ["INV-1004", "Demo Hardware Trading", "2026-12-05", "960.00", "no"], ["INV-1005", "Kedai Contoh Satu", "2026-12-20", "2480.00", "no"]])

COMPARE = """**Bestari Print is the cheapest at RM 5,000.00**, but you pay before delivery and wait 14 days [2].

| | Ampang Paper | Bestari Print | Cahaya Office |
|---|---|---|---|
| Total | RM 6,200.00 [1] | RM 5,000.00 [2] | RM 5,550.00 [3] |
| Delivery | 5 days | 14 days | 7 days |
| Payment | 30 days | before delivery | 14 days |

The prices run from $5,000 to $6,200, so the gap is RM 1,200.00 [4]. Cahaya Office asked for a deposit of RM 750 last year.

- Ask Bestari Print for 14 days to pay
- Ask Cahaya Office until when the price holds"""


def script() -> Script:
    return Script(
        compare=[[call("open", file="F1"), call("open", file="F2"), call("open", file="F3")], call("calc", sql="SELECT 6200.00 - 5000.00 AS gap"), COMPARE, COMPARE],
        not_paid=[call("calc", sql="SELECT customer, SUM(amount) AS owed, COUNT(*) AS invoices, MIN(due) AS oldest FROM open_invoices WHERE paid = 'no' GROUP BY customer ORDER BY owed DESC"), call("calc", sql="SELECT SUM(amount) AS owed FROM open_invoices WHERE paid = 'no'"),
                  "Three customers have not paid, RM 14,950.25 in all [2].\n\n| Customer | Owed (RM) | Invoices | Oldest due |\n|---|---|---|---|\n| Contoh Foods | 7,310.25 | 1 | 30 Nov 2026 |\n| Kedai Contoh Satu | 6,680.00 | 2 | 31 Oct 2026 |\n| Demo Hardware Trading | 960.00 | 1 | 5 Dec 2026 |\n\nKedai Contoh Satu is the oldest [1]."],
        chinese_invoice=[call("find", words="\u5408\u8ba1 \u91d1\u989d"), call("open", file="F1"), "This is a VAT invoice of 18 October 2026, number 20263017, from \u793a\u4f8b\u4e94\u91d1\u5236\u54c1\u6709\u9650\u516c\u53f8 to Contoh Components Sdn Bhd [1].\n\n| Item | Quantity | Unit price | Amount |\n|---|---|---|---|\n| Copper terminal CT-2.5 | 12,000 | 0.35 | 4,200.00 |\n| Plastic housing PH-118 | 6,000 | 1.20 | 7,200.00 |\n| Stainless screw M3\u00d78 | 50,000 | 0.04 | 2,000.00 |\n| Wire RV-0.75 | 3,500 | 0.88 | 3,080.00 |\n| Carton K5-400 | 400 | 3.60 | 1,440.00 |\n\nThe total is 17,920.00 [1]. It was read from a picture, so compare it with the paper."],
    )  # fmt: skip


def app(folder: Path, model: Any, **env: str) -> Any:
    """The whole app, with only the model made up."""
    from CortexOS.crew.config import load_settings
    from CortexOS.crew.server import create_app
    from tests.test_crew.conftest import FakeBridge

    os.environ.update({"CREW_AUDIENCE": "customer", "CREW_DATA_DIR": str(folder), "CREW_LIVE_PROBES": "0", "CREW_ALLOW_OLLAMA": "0", "CREW_ROUTINES": "0", **env})
    return create_app(load_settings(), llm_chat=model, bridge=FakeBridge())


def main() -> None:
    import uvicorn

    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8031)
    ap.add_argument("--data", required=True)
    ap.add_argument("--signin", action="store_true")
    ap.add_argument("--no-model", action="store_true")
    ap.add_argument("--slow", type=float, default=0.7)
    got = ap.parse_args()
    folder = Path(got.data)
    folder.mkdir(parents=True, exist_ok=True)
    made = script()
    made.wait = got.slow
    env = {"CREW_SIGNIN": "1" if got.signin else "0", **({} if got.no_model else {"CREW_MODEL": "test/made-up-model"})}
    uvicorn.run(app(folder, made, **env), host="127.0.0.1", port=got.port, log_level="warning")


if __name__ == "__main__":
    main()
