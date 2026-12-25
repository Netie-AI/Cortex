"""Small, forgiving ways to drive lane C's tools and routes once they exist.

Lane E writes against the wire contract in ``SECURE_BOX_API.md`` before lane C's code exists on
this branch. The wire shapes there (``request_id``, the two HTTP routes, the tool names and their
argument names) are the part every lane promised to keep; the exact Python call signature behind
them is not written down anywhere yet. These helpers try the call signature this codebase already
uses elsewhere (``computers_tools.run_tool(name, args, who)``, ``app.dependency_overrides[dep] =
lambda: who``) and raise :class:`SeamMissing` - which the tests below turn into a skip with a
clear reason - rather than guess wrong and fail for a reason that has nothing to do with the
attack being tested.
"""

from __future__ import annotations

import inspect
from typing import Any

import pytest


class SeamMissing(Exception):
    """The module exists, but not with the call shape these helpers know how to drive."""


def call_tool(module: Any, name: str, args: dict[str, Any], who: str) -> str:
    """Run a helper tool the way ``computers_tools.run_tool`` already does in this codebase."""
    run_tool = getattr(module, "run_tool", None)
    if callable(run_tool):
        try:
            return run_tool(name, args, who)
        except TypeError:
            pass
    func = getattr(module, name, None)
    if callable(func):
        for attempt in (
            lambda: func(args, who=who),
            lambda: func(who, args),
            lambda: func(args),
        ):
            try:
                return attempt()
            except TypeError:
                continue
    raise SeamMissing(
        f"{module.__name__} has no run_tool(name, args, who) and no {name}(...) this helper knows how to call; "
        "update tests/secure_box_attack/seam.py once lane C's call shape is visible"
    )


def override_person(app: Any, module: Any, who: Any, *, names: tuple[str, ...] = ("_me", "_writer", "person")) -> list[str]:
    """Make every person/writer dependency this route module defines resolve to ``who``.

    Returns the names it actually overrode, so a test can assert at least one took effect instead
    of silently testing against the server's real default identity.
    """
    done = []
    for name in names:
        dep = getattr(module, name, None)
        if callable(dep):
            app.dependency_overrides[dep] = (lambda value=who: value)
            done.append(name)
    return done


def require(ready: bool, reason: str) -> None:
    if not ready:
        pytest.skip(reason)


def seam_or_skip(call: Any, reason_prefix: str) -> Any:
    """Call a zero-argument thunk; turn :class:`SeamMissing` into a skip instead of a failure."""
    try:
        return call()
    except SeamMissing as exc:
        pytest.skip(f"{reason_prefix}: {exc}")


def signature_names(func: Any) -> tuple[str, ...]:
    try:
        return tuple(inspect.signature(func).parameters)
    except (TypeError, ValueError):
        return ()
