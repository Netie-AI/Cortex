"""One question to the model from a route that runs in a thread. Nothing here keeps, sends or decides anything."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from CortexOS.crew import llm as llm_mod

Model = Callable[[str, str, int], str]


class Loop:
    """A FastAPI dependency that remembers the loop the app runs in, so that a thread can ask on it."""

    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None

    async def __call__(self) -> None:
        self.loop = asyncio.get_running_loop()


def model_of(crew: Any, loop: Loop, wait_s: float) -> Model | None:
    """The way to ask, or None when no model is connected. The ask raises when there is no answer: the caller has a floor."""
    from CortexOS.crew.config import active_provider

    if getattr(crew, "runtime", None) is None or active_provider() is None:
        return None

    def ask(system: str, user: str, most: int) -> str:
        if loop.loop is None or not loop.loop.is_running():
            raise RuntimeError("no loop to ask on")
        route = llm_mod.resolve_route()
        call: Any = crew.runtime._llm(route.model, [{"role": "system", "content": system}, {"role": "user", "content": user}], api_base=route.api_base, max_tokens=most, timeout=min(wait_s, crew.settings.llm_timeout_s))
        got: Any = asyncio.run_coroutine_threadsafe(call, loop.loop).result(wait_s)
        llm_mod.record_usage(got)
        return str(got.text)

    return ask
