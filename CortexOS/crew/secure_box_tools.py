"""The helper's side of the secure box: ``request_secret``, and ``fill`` as a step of ``computer_do``.

The helper gets ``{"request_id": ...}``, ``filled`` or ``refused, because ...``. It never gets a value or a vault id. The value goes
from OpenVault (or from the memory of this process) to the computer over the private wire, in one ``POST /do`` body, and is dropped.
"""

from __future__ import annotations

import copy
import json
import logging
import threading
from collections.abc import Callable, Mapping
from typing import Any

from CortexOS.crew import computers, secret_mask, secure_box, vault_client
from CortexOS.crew.computers import ComputerError, clean
from CortexOS.crew.netie_brain import ALONE
from CortexOS.crew.secure_box import SecureError

log = logging.getLogger(__name__)

TOOL_NAMES = frozenset({"request_secret"})
_S = {"type": "string"}
FILL = (
    " {do: 'fill', ref, secret: 'req:<request_id>', field?} types a secret that the person gave in the secure box into a box on the page. You never see it. "
    "A login has two boxes: fill {field: 'user'} and {field: 'password'} each once. Ask first with request_secret. It does not send anything."
)
REQUEST = {
    "type": "function",
    "function": {
        "name": "request_secret",
        "description": "Ask the person for a login, a password, an API key, a one-time code or a card number, in a card that only they see. "
        "You get a request_id, never the value. Then wait for their answer, which comes as a message, and use computer_do {do: 'fill', ref, secret: 'req:<request_id>'}. "
        "Apple or Google sign-in, passkeys and captchas are not for you: ask the person to take over the computer. A card security code is never asked for.",
        "parameters": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": list(secure_box.KINDS)},
                "site": {**_S, "description": "the site you think you are on; the card shows the real one"},
                "reason": {**_S, "description": "a short reason the person reads, at most 200 letters"},
                "ref": {**_S, "description": "the box on the page, as computer_see shows it"},
            },
            "required": ["kind", "ref", "reason"],
        },
    },
}


def offered(specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The computer's tools with ``fill`` taught to ``computer_do``, and ``request_secret`` beside them. Nothing without a computer."""
    if not specs:
        return specs
    out = copy.deepcopy(specs)
    for spec in out:
        if spec["function"]["name"] == "computer_do":
            spec["function"]["description"] += FILL
            item = spec["function"]["parameters"]["properties"]["steps"]["items"]["properties"]
            item["secret"] = {**_S, "description": "req:<request_id>, for fill"}
            item["field"] = {**_S, "description": "which box of the request, for fill"}
    return [*out, REQUEST]


def _who(who: str) -> tuple[str, str, str, str]:
    """``(space, helper as OpenVault knows it, helper as the card says it, person)`` for the chat this tool runs in."""
    from CortexOS.crew import shared, signin
    from CortexOS.crew.computers_tools import _here

    space, owner = _here(who)
    helper = vault_client.ASKING.get() or vault_client.helper_name(clean(who.removeprefix("helper:"), 60), space)
    shown = clean(helper.rsplit(":", 1)[0], 60) or "Helper"
    asker = signin.current() if signin.enabled() else None  # who the running job was started by
    return space, helper, shown, owner or shared.owner_here() or (asker.id if asker else "" if signin.enabled() else ALONE)


def _no(text: str) -> str:
    return f"refused, because {text}"


def run_tool(name: str, args: Any, who: str) -> str:
    from CortexOS.crew import bots

    if not bots.customer_mode() or name not in TOOL_NAMES:
        return f"DENIED: there is no tool named {str(name)[:60]!r} here"
    args = args if isinstance(args, Mapping) else {}
    kind, ref = str(args.get("kind") or "").strip().lower(), str(args.get("ref") or "").strip()
    if kind not in secure_box.KINDS:
        return _no(f"the kind must be one of {', '.join(secure_box.KINDS)}")
    if not secure_box._REF.fullmatch(ref):
        return _no("ref must be the box as computer_see shows it, for example e12")
    reason = clean(secret_mask.mask(str(args.get("reason") or "")).text, 200)
    space, helper, shown, person = _who(who)
    if not person:  # one request is for one person: a job nobody started has nobody to ask
        return _no("there is no person in this chat to ask; wait until somebody writes here")
    book = computers.current()
    job = book.job_of(space)
    if job is None:
        return _no("you have no computer in this chat yet")
    try:
        book.may_work(job["id"])
        got = book.wire(job["box"]).json("POST", "/do", {"do": "frame_host", "ref": ref}, wait=20)
    except ComputerError:
        return _no("the computer could not say which site that box is on")
    host = secure_box.normal_host(got.get("host"))
    if not host or str(got.get("scheme") or "https").lower() != "https":
        return _no("that box is not on an https site")
    if secure_box.needs_person(host, str(got.get("kind") or "")):
        return secure_box.NEEDS_PERSON
    try:
        req = secure_box.current().new(kind=kind, site=host, helper=helper, shown=shown, person=person, space=space, box=str(job["box"]), ref=ref, reason=reason)
    except SecureError as exc:
        return _no(str(exc))
    book.step(job["id"], f"Asked the person for a {kind.replace('_', ' ')} on {host}")
    return json.dumps({"request_id": req.id})


def run_computer(name: str, args: Any, who: str, inner: Callable[[str, Any, str], str]) -> str:
    """``computer_do`` as it was, except that a step ``fill`` goes through the secure box."""
    steps = args.get("steps") if isinstance(args, Mapping) else None
    if isinstance(steps, Mapping):
        steps = [steps]
    if not isinstance(steps, list) or not any(isinstance(s, Mapping) and str(s.get("do") or "").lower() == "fill" for s in steps):
        return inner(name, args, who)
    out: list[str] = []
    batch: list[Any] = []
    for n, step in enumerate(steps):
        if isinstance(step, Mapping) and str(step.get("do") or "").lower() == "fill":
            if batch:
                out.append(said := inner(name, {"steps": batch}, who))
                batch = []
                if said.startswith(("DENIED", "WAIT", "NOT DONE")) or "HELD" in said:
                    return _stopped(out, len(steps) - n)
            out.append(said := _fill(step, who))
            if said != "filled":
                return _stopped(out, len(steps) - n - 1)
        else:
            batch.append(step)
    if batch:
        out.append(inner(name, {"steps": batch}, who))
    return "\n".join(x for x in out if x)


def _stopped(out: list[str], left: int) -> str:
    return "\n".join([*out, *([f"The {left} step{'s' if left > 1 else ''} after it were not done."] if left > 0 else [])])


def _fill(step: Mapping[str, Any], who: str) -> str:
    from CortexOS.crew import bots
    from CortexOS.crew.computers_tools import _here

    if not bots.customer_mode():
        return _no("there is no secure box here")
    ref, secret = str(step.get("ref") or "").strip(), str(step.get("secret") or "").strip()
    if not secure_box._REF.fullmatch(ref) or not secret:
        return _no("a fill needs ref and secret")
    space, helper, _shown, person = _who(who)
    _space, owner = _here(who)
    book = computers.current()
    value = ""
    try:
        with book.lock:
            turn = book.turns.setdefault(space, threading.Lock())
        if not turn.acquire(timeout=1):
            return _no("your computer is still busy with the call before this one")
        try:
            job = book.job_of(space)
            if job is None:
                return _no("you have no computer in this chat")
            row = book.may_work(job["id"], steps=1)
            value, site = secure_box.current().redeem(secret, helper=helper, space=space, box=str(job["box"]), owner=owner or person, name=str(step.get("field") or "").strip())
            book._spend(job["id"])
            return _send(book, row, ref, site, value)
        finally:
            turn.release()
    except SecureError as exc:
        return _no(str(exc))
    except vault_client.VaultProblem as exc:
        return _no(str(exc))
    except ComputerError as exc:
        return _no(clean(str(exc).replace(value, "") if value else str(exc), 300))
    finally:
        value = ""


def _send(book: computers.Computers, job: Mapping[str, Any], ref: str, site: str, value: str) -> str:
    """The one place a value leaves for the computer, in a body that nothing else sees."""
    body = {"do": "fill_secret", "ref": ref, "site": site, "value": value}
    try:
        got = book.wire(job["box"]).json("POST", "/do", body, wait=30)
    finally:
        body.clear()
    did = clean(str(got.get("did") or "").replace(value, ""), 300) if value else ""
    if did == "filled":
        book.step(job["id"], f"Filled in a box on {site}")
        return "filled"
    book.step(job["id"], f"Could not fill in a box on {site}", ok=False)
    return did if did.startswith("refused, because") else _no("the computer did not fill it")
