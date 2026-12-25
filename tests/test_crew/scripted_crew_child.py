"""Child process for the SIGKILL resume test: the real Crew app, scripted model.

Run as ``python -m tests.test_crew.scripted_crew_child --port N``. It builds the
production app (``create_app`` + ``load_settings``, so startup, the store and
``resume_interrupted`` are the real ones) and swaps only the model call for a
script keyed on how many tool results the prompt already holds:

* 0 results -> ws_write step1.txt (call id c1)
* 1 result  -> ws_write step2.txt (call id c2)
* 2 results -> phase 1: touch ``$SCRIPT_DIR/hung`` and never return, so the
  parent can SIGKILL a run that is mid-model-call after two finished tools.
  Phase 2: answer with the two tool results it was given.

Every call is appended to ``$SCRIPT_DIR/calls-<phase>.jsonl`` with the tool
call ids present in the prompt. No network, no keys, no paid model.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
from typing import Any

import uvicorn

from CortexOS.crew.config import load_settings
from CortexOS.crew.llm import LLMResult, ToolCall
from CortexOS.crew.server import create_app


class ScriptedLLM:
    def __init__(self, out_dir: Path, phase: str) -> None:
        self.out_dir = out_dir
        self.phase = phase

    async def __call__(self, model: str, messages: list[dict[str, Any]], **_kw: Any) -> LLMResult:
        results = [m for m in messages if m.get("role") == "tool"]
        with (self.out_dir / f"calls-{self.phase}.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(
                json.dumps(
                    {
                        "tool_results": [m.get("tool_call_id") for m in results],
                        "contents": [str(m.get("content")) for m in results],
                    }
                )
                + "\n"
            )
        if len(results) == 0:
            return LLMResult(
                tool_calls=[ToolCall("c1", "ws_write", {"path": "step1.txt", "content": "one"})],
                model=model,
            )
        if len(results) == 1:
            return LLMResult(
                tool_calls=[ToolCall("c2", "ws_write", {"path": "step2.txt", "content": "two"})],
                model=model,
            )
        if self.phase == "1":
            (self.out_dir / "hung").write_text("hung\n", encoding="utf-8")
            await asyncio.Event().wait()
        return LLMResult(
            text="Resumed: " + " | ".join(str(m.get("content")) for m in results),
            model=model,
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    out_dir = Path(os.environ["SCRIPT_DIR"])
    llm = ScriptedLLM(out_dir, os.environ.get("SCRIPT_PHASE", "1"))
    app = create_app(load_settings(), llm_chat=llm)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="info")


if __name__ == "__main__":
    main()
