"""An answer that ends at its length limit is not finished: half a sentence is no answer, and half a call for a tool is not run.

Whoever works with a model in a loop goes on like this: the chat and the helpers of a job (``runtime.py``), and the try of a skill
(``skill_try.py``).

    cut = CutOff()
    got = await cut.wait(model(messages))
    if cut.goes_on(got, messages):
        continue
    got = cut.whole(got)
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable
from dataclasses import replace
from typing import Any

from CortexOS.crew import llm as llm_mod
from CortexOS.crew.llm import LLMError, LLMResult

log = logging.getLogger(__name__)

#: What a provider says about an answer that ended there (``finish_reason``).
LENGTH = "length"
#: How often in a row a model is told to go on.
MOST = 4

WORDS = "[your answer was cut off at its length limit. Go on exactly where it stopped, also in the middle of a word, and repeat nothing]"
BLANK = "[your answer was cut off at its length limit before it said a word. Answer now, shorter, or use a tool]"
CALL = (
    "NOT RUN: your answer was cut off at its length limit while you wrote this, so nothing was done. Write less at once. Never type rows of data: "
    "a tool that has them saves them (save_as), and table_calc works with the file. A long text goes in parts: write the first part, then "
    "put the next part after its last line with ws_edit."
)
#: What a person reads when it did not work out.
NOT_ALL = "(This is not the whole answer. The rest of it did not come. Ask me to go on.)"
GAVE_UP = "I could not finish this. What I wanted to write was too long, also when I tried again, so the last step was not done. Ask me for a smaller part of it."


class CutOff:
    """The answers of one model in one loop."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.times = 0

    async def wait(self, answer: Awaitable[LLMResult]) -> LLMResult:
        """When the rest does not come, what was said before stays."""
        try:
            return await answer
        except LLMError as exc:
            if not self.parts:
                raise
            log.warning("crew: the rest of an answer did not come: %s", exc)
            self.times = MOST
            return LLMResult(finish_reason=LENGTH, prompt_tokens=0, completion_tokens=0)

    def goes_on(self, got: LLMResult, messages: list[dict[str, Any]]) -> bool:
        """This answer was cut off, and ``messages`` tells the model to go on. The next one is the rest of it."""
        if got.finish_reason != LENGTH or self.times >= MOST:
            return False
        self.times += 1
        log.warning("crew: an answer was cut off at its length limit")
        if got.tool_calls:
            self.parts.clear()
            messages += [llm_mod.said(got), *({"role": "tool", "tool_call_id": tc.id, "content": CALL} for tc in got.tool_calls)]
        elif got.text:
            self.parts.append(got.text)
            messages += [{"role": "assistant", "content": got.text}, {"role": "user", "content": WORDS}]
        else:
            messages.append({"role": "user", "content": BLANK})
        return True

    def whole(self, got: LLMResult) -> LLMResult:
        """The answer with the parts before it. One that never came to its end says so, and what it wanted to do is not done."""
        parts, half = "".join(self.parts), got.finish_reason == LENGTH
        self.parts.clear()
        if not half:
            self.times = 0
            return got if got.tool_calls else replace(got, text=parts + got.text)
        if got.tool_calls:
            return replace(got, text=GAVE_UP, tool_calls=[])
        text = (parts + got.text).rstrip()
        return replace(got, text=f"{text}\n\n{NOT_ALL}" if text else "")

    def left(self) -> str:
        """What it had said when a limit ended the loop before the rest came."""
        return self.whole(LLMResult(finish_reason=LENGTH)).text
