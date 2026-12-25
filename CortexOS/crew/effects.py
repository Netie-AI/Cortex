"""What a tool can change, as its own definition declares it.

A restart may run a tool again only when the tool says it changes nothing outside the conversation it
was called in. A tool that says nothing is taken to have an effect: a send, a delete, a share, a
payment or a write elsewhere must never happen twice because the service stopped.
"""

from __future__ import annotations

_STAYS: set[str] = set()


def stays(name: str) -> None:
    """Said where a tool is defined: it only reads, or writes only inside its own conversation."""
    _STAYS.add(name)


def declared_to_stay(name: str) -> bool:
    return name in _STAYS


#: The model is told this in place of a result when the call was started before a restart.
NOT_AGAIN = (
    "NOT RUN AGAIN: this was started before a restart and may already have happened. Do not repeat it. "
    "Tell the person 'I may have already done this, please check' and ask whether to do it again."
)


def told(name: str, args: dict[str, object]) -> str:
    """The line the person reads about it."""
    said = ", ".join(str(args[k])[:80] for k in ("to", "title", "name", "subject") if args.get(k))
    what = name.split("__")[-1].replace("_", " ") + (f" ({said})" if said else "")
    return f"I may have already done this before I was restarted: {what}. I have not tried it again. Please check, and tell me if I should do it again."
