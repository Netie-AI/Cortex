"""USD ceiling for FreeRoute calls.

Free and local model names cost 0. DeepSeek may run only when the estimate
is at most $0.02. OpenAI and Anthropic stay off unless
CORTEX_ASK_ALLOW_PREMIUM=1. One call estimated over $0.05 is refused before
HTTP. The process stops new calls when the running estimate would pass $5.

ponytail: one process counter, not a cluster invoice. Upgrade path is
OpenVault reporting the provider's billed USD on the completion.
"""

from __future__ import annotations

import os
import threading
from typing import Any

QUESTION_CAP_USD = 0.05
PAID_CALL_CAP_USD = 0.02
RUN_CAP_USD = 5.0

# Name match is not an invoice. These are the free catalogue ids OpenVault
# already walks first (Groq, Gemini, Ollama, OpenRouter :free, Llama).
_FREE = (":free", "ollama", "gemini", "gpt-oss", "llama-3", "llama3", "qwen")
_PREMIUM = ("gpt-4", "gpt-5", "gpt-3", "o1-", "o3-", "claude", "anthropic")
# usd per million tokens (input, output). DeepSeek flash public list price.
_CHEAP = {"deepseek": (0.14, 0.28)}

_lock = threading.Lock()
_spent = 0.0


def reset() -> None:
    global _spent
    with _lock:
        _spent = 0.0


def spent() -> float:
    with _lock:
        return _spent


def _premium(model: str) -> bool:
    name = (model or "").lower()
    return any(name.startswith(p) or f"/{p}" in name for p in _PREMIUM)


def _premium_allowed() -> bool:
    return (os.environ.get("CORTEX_ASK_ALLOW_PREMIUM") or "").strip() == "1"


def estimate_usd(model: str, messages: list[Any], max_tokens: int) -> float | None:
    """Dollars for this call. 0 is free. None means the price is unknown."""
    name = (model or "").lower()
    if not name or name == "auto" or any(mark in name for mark in _FREE):
        return 0.0
    if _premium(name):
        rates = (2.5, 10.0)
    else:
        rates = next((pair for key, pair in _CHEAP.items() if key in name), None)
        if rates is None:
            return None
    chars = 0
    for msg in messages or []:
        if isinstance(msg, dict):
            chars += len(str(msg.get("content") or ""))
    prompt_tokens = max(1, chars // 4)
    output_tokens = max(1, int(max_tokens))
    inn, out = rates
    return (prompt_tokens * inn + output_tokens * out) / 1_000_000


def budget_block(model: str, messages: list[Any], max_tokens: int) -> str:
    """Empty when the call may be sent. A reason when it must not."""
    if _premium(model) and not _premium_allowed():
        return "budget: premium model stays off (set CORTEX_ASK_ALLOW_PREMIUM=1 to override)"
    est = estimate_usd(model, messages, max_tokens)
    if est is None:
        return "budget: unknown price, refused"
    if est > QUESTION_CAP_USD:
        return f"budget: question estimate {est:.4f} usd over {QUESTION_CAP_USD}"
    if est > PAID_CALL_CAP_USD:
        return f"budget: paid hop {est:.4f} usd over {PAID_CALL_CAP_USD}"
    with _lock:
        if _spent + est > RUN_CAP_USD:
            return f"budget: run estimate would pass {RUN_CAP_USD} usd"
    return ""


def note_spend(model: str, messages: list[Any], max_tokens: int) -> None:
    est = estimate_usd(model, messages, max_tokens)
    if est is None:
        est = QUESTION_CAP_USD
    if est <= 0:
        return
    global _spent
    with _lock:
        _spent += est
