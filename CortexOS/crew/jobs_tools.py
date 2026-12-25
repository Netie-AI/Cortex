"""The tools of a helper in a job: few to begin with, and one that brings the others.

Each tool that is offered goes out again with every call to the model. All that a company app has was 54 tools and 8,000 tokens a call, for
work that needs two files and a sum. So a helper starts with what every step needs, its files, tables and a question to the person, and
takes out the rest by kind (``helper_kinds.USES``) when its brief needs it.

Nothing is kept from it that way. What it may use and names straight away works too (``Run.reach``), and which kinds it has is never worked
out from the words of a brief. A step without a file to work from starts with the company's facts as well, and a checker with the tools to
read what whoever made the result really looked at.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from CortexOS.crew import effects, helper_kinds

MORE = "more_tools"
#: What every step needs. A checker and a judge get of these what only reads.
DESK = frozenset("ws_ls ws_glob ws_read ws_write ws_edit table_calc ask_person".split())
#: Where a step finds facts when no file came with it.
FACTS = frozenset("business_figures ask_business find_records read_customer".split())
OTHER = "other"
effects.stays(MORE)  # it only says what this helper is offered next: crew/effects.py


def kinds(could: Iterable[str]) -> dict[str, tuple[str, list[str]]]:
    """The kinds these tools belong to: what each is for, in the words of the app, and its tools. What is in no kind comes last."""
    left, out = set(could), {}
    for key, (label, tools) in helper_kinds.USES.items():
        if here := [t for t in tools if t in left]:
            out[key] = (label, here)
            left -= set(here)
    if left:
        out[OTHER] = (", ".join(sorted(left)[:20]), sorted(left))
    return out


def near(names: Iterable[str], could: Iterable[str]) -> set[str]:
    """Of ``could``, every tool of a kind that one of ``names`` belongs to. One that is in no kind comes by itself."""
    wanted = set(names)
    return {t for key, (_, tools) in kinds(could).items() if wanted & set(tools) for t in tools if key != OTHER or t in wanted}


def spec(could: Iterable[str]) -> dict[str, Any] | None:
    """The tool that brings more, for what can still be brought. None when there is nothing."""
    there = kinds(could)
    if not there:
        return None
    lines = "\n".join(f"- {key}: {label}" for key, (label, _) in there.items())
    said = f"Your tools to begin with are for files and tables. When your work needs anything else, take it out here first, all you need at once. You have it from your next turn on. Never say that you cannot do something before you looked here.\n{lines}"
    return {"type": "function", "function": {"name": MORE, "description": said, "parameters": {
        "type": "object", "properties": {"kinds": {"type": "array", "items": {"type": "string", "enum": list(there)}}}, "required": ["kinds"],
    }}}  # fmt: skip


def take(args: Mapping[str, Any], could: Iterable[str]) -> tuple[set[str], str]:
    """(the tools that come, what the helper is told)."""
    there = kinds(could)
    asked = args.get("kinds")
    rows = [str(k).strip().lower() for k in (asked if isinstance(asked, list) else [asked]) if k]
    come = [t for k in dict.fromkeys(rows) for t in there.get(k, ("", []))[1]]
    if not come:
        return set(), f"DENIED: say which kinds: {', '.join(there) or 'there are none left'}."
    return set(come), f"You have them now: {', '.join(come)}."


__all__ = ["DESK", "FACTS", "MORE", "kinds", "near", "spec", "take"]
