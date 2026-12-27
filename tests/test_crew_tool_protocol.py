"""Provider tool-call protocol: signatures come back, a busy host is retried.

The production fix is Cortex#622 (ToolCall.extra + llm.said + _BUSY HTTP codes).
These fail on main; strict xfail turns green into a fail when that PR lands.
"""

from __future__ import annotations

import ast
import dataclasses
import re
from pathlib import Path

import pytest

NEED_622 = pytest.mark.xfail(strict=True, reason="Cortex#622")
ROOT = Path(__file__).resolve().parents[1]


def _busy_literal(src: str) -> str:
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "_BUSY" for t in node.targets
        ):
            call = node.value
            if isinstance(call, ast.Call) and call.args:
                arg = call.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    return arg.value
    raise AssertionError("_BUSY assignment not found")


@NEED_622
def test_tool_call_keeps_provider_extra() -> None:
    from CortexOS.crew.llm import ToolCall

    names = {f.name for f in dataclasses.fields(ToolCall)}
    assert "extra" in names


@NEED_622
def test_assistant_message_forwards_extra_content() -> None:
    from CortexOS.crew import llm

    assert hasattr(llm, "said")
    tc = llm.ToolCall(
        id="1",
        name="company_find",
        args={},
        extra={"google": {"thought_signature": "sig"}},
    )
    got = llm.said(llm.LLMResult(tool_calls=[tc]))
    assert got["tool_calls"][0]["extra_content"] == {"google": {"thought_signature": "sig"}}


@NEED_622
def test_busy_pattern_retries_openvault_http_limits() -> None:
    src = (ROOT / "CortexOS" / "crew" / "runtime.py").read_text(encoding="utf-8")
    pattern = _busy_literal(src)
    assert re.search(r"429", pattern)
    assert re.search(r"502", pattern)
    assert re.search(r"503", pattern)
