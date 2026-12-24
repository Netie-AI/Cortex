"""What a person reads when the AI model did not answer, and what a model's tool call that cannot be read is worth.

One place, so that both ways to a model (OpenVault and the test-only direct one) say the same
thing. Each sentence says what happened and who can do something about it. Nothing here picks
another provider: a refusal is said, never walked around (KB R-0011).

DeepSeek's codes and what they mean: https://api-docs.deepseek.com/quick_start/error_codes/
(read 2026-12-24). That page names no ``Retry-After`` header, so a wait is only named when one came.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import urlsplit

FUNDS, BUSY, DOWN, LINE, LATE, KEY, REQUEST, MODEL, EMPTY, CUT, RULES = (
    "funds", "busy", "down", "line", "late", "key", "request", "model", "empty", "cut", "rules",
)  # fmt: skip

_SAYS = {
    FUNDS: "The AI service{who} did not answer, because the account that pays for it has no money left. Whoever looks after that account has to top it up.",
    BUSY: "The AI service{who} is getting too many requests at once. Try again {wait}.",
    DOWN: "The AI service{who} is not working properly right now. That is on its side. Try again in a few minutes.",
    LINE: "The AI service{who} could not be reached. Check the internet connection, then try again.",
    LATE: "The AI service{who} took too long to answer. Try again, or ask for something smaller.",
    KEY: "The AI service{who} did not accept the key it was given. Whoever set it up has to check that key.",
    REQUEST: "The AI service{who} did not accept this request. Asking again will not help. Whoever set it up has to look at the details.",
    MODEL: "The AI service{who} does not have the model that was asked for. Whoever set it up has to choose another one.",
    EMPTY: "The AI model sent back an empty answer, so there is nothing to show. Try again.",
    CUT: "The AI model used up the length of its answer before it wrote anything. Ask for something smaller.",
    RULES: "The AI service{who} held back its answer because of its own content rules. Try to ask in another way.",
}

CUT_OFF = "(This answer was cut off here, because it reached the longest length allowed. Ask me to go on.)"

#: The id of the stand-in for tests and demos (tests/stand_in_model.py). Wherever it answers, the app says that it is no AI.
STAND_IN = "stand-in-simulated"

#: Asked again by the program itself only when nothing was said yet and waiting can help.
AGAIN = frozenset({LINE, DOWN, BUSY})
LONGEST_WAIT_S = 20


def host_of(api_base: str | None) -> str:
    try:
        return (urlsplit(api_base or "").hostname or "").lower()
    except ValueError:
        return ""


def is_deepseek(model: str, api_base: str | None = None) -> bool:
    """Whether this goes to DeepSeek's own API. A DeepSeek model that somebody else hosts is not meant."""
    if host_of(api_base).endswith("deepseek.com"):
        return True
    head, slash, rest = str(model or "").strip().lower().partition("/")
    if head == "openvault":
        return rest.startswith("deepseek-")
    return head == "deepseek" if slash else head.startswith("deepseek-")


def sentence(kind: str, *, model: str = "", api_base: str | None = None, wait_s: float | None = None) -> str:
    who = " (DeepSeek)" if is_deepseek(model, api_base) else ""
    return _SAYS.get(kind, _SAYS[DOWN]).format(who=who, wait=_when(wait_s))


def _when(wait_s: float | None) -> str:
    if wait_s is None or wait_s <= 0 or wait_s > 86_400:
        return "in a minute"
    if wait_s < 90:
        n = max(1, int(-(-wait_s // 1)))
        return f"in {n} second{'' if n == 1 else 's'}"
    n = int(-(-wait_s // 60))
    return f"in {n} minutes"


_OURS = re.compile("|".join(re.escape(t).replace(r"\{who\}", r"(?: \(DeepSeek\))?").replace(r"\{wait\}", r"in (?:a minute|\d+ (?:seconds?|minutes))") for t in _SAYS.values()))


def said_in(note: str) -> str:
    """One of the sentences above, taken out of a longer note about a job that broke off, or ''. Nothing else gets through."""
    found = _OURS.search(note.split("\n", 1)[0])
    return found[0] if found else ""


def kind_of_status(status: int) -> str:
    if status == 402:
        return FUNDS
    if status == 429:
        return BUSY
    if status in {401, 403}:
        return KEY
    if status in {404, 410}:
        return MODEL
    if status in {408, 504}:
        return LATE
    if status in {400, 413, 422}:
        return REQUEST
    return DOWN


def wait_from(headers: Mapping[str, str] | None) -> float | None:
    """``Retry-After`` in seconds. A date, or anything else, is no number we act on."""
    for name, value in (headers or {}).items():
        if str(name).lower() == "retry-after" and re.fullmatch(r"\d{1,6}(\.\d+)?", str(value).strip()):
            return float(value)
    return None


def kind_of_exception(exc: BaseException) -> str:
    """For what a provider library raised. Its status code first, then what sort of failure it was."""
    name = type(exc).__name__
    if "Timeout" in name:
        return LATE
    if "Connection" in name or isinstance(exc, ConnectionError):
        return LINE
    status = getattr(exc, "status_code", None) or getattr(exc, "status", None)
    text = str(exc).lower()
    if "insufficient balance" in text or "insufficient_quota" in text:
        return FUNDS
    return kind_of_status(status) if isinstance(status, int) and status >= 400 else DOWN


#: OpenVault writes how each try ended in brackets at the end of its line about it.
_ENDED = re.compile(r"\((\w+)\)\s*$")
_HOP_KIND = {"quota_exhausted": FUNDS, "rate_limit": BUSY, "auth_fail": KEY, "auth_stale": KEY, "permanent": KEY, "model_unavailable": MODEL}


def kind_of_hops(hops: Iterable[str]) -> str:
    """Every key OpenVault tried failed. The reason, when it was the same one each time, else ''."""
    found = set()
    for line in hops:
        end = _ENDED.search(line)
        found.add(_HOP_KIND.get(end[1], DOWN) if end else BUSY if line.endswith((" parked", "key paced", "key busy")) else DOWN)
    found = found - {BUSY} if FUNDS in found else found  # a key without money is parked at the next try
    return found.pop() if len(found) == 1 else ""


def empty_kind(finish_reason: str) -> str:
    """Why an answer has no words and asks for no tool."""
    return {"length": CUT, "content_filter": RULES, "insufficient_system_resource": DOWN, "aborted": DOWN}.get(finish_reason, EMPTY)


def tool_args(raw: Any, finish_reason: str = "") -> tuple[dict[str, Any], str]:
    """A tool call's arguments, and what is wrong with them. A call with something wrong must not run."""
    if isinstance(raw, dict):
        return raw, ""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if finish_reason == "length":
            return {}, "it was cut off before its fields were written, because the answer got too long. Nothing was run. Send it again with less in it, in several smaller calls if needed."
        return {}, ""
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        if finish_reason == "length":
            return {}, "it was cut off in the middle, because the answer got too long. Nothing was run. Send it again with less in it, in several smaller calls if needed."
        return {}, "its fields were not valid JSON. Nothing was run. Send the whole call again with valid JSON."
    if not isinstance(parsed, dict):
        return {}, "its fields were not a JSON object. Nothing was run. Send the whole call again."
    return parsed, ""
