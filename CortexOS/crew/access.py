"""Two rights beside the role: ``money`` and ``activity``. The gate (``signin.py``) asks here on every request.

Off means the server does not say it, not that a menu hides it. Money is closed by default: a part that is not named in
``_WITHOUT_MONEY`` is refused, so a page added later is closed to a person without Money until somebody opens it here.
What does stay open is written again on the way out without its money fields, and with amounts inside written words
covered. That second step reads words by their shape, so an amount written as a plain whole number or spelled out in a
note gets through. Chats, files, documents and tables are words of that kind, which is why they are closed.
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import unquote

SAFE = frozenset({"GET", "HEAD"})
HIDDEN = "[amount hidden]"
NO_MONEY = "Money is switched off for you, so this part is closed. An owner can switch it on."
NO_ACTIVITY = "The activity log is switched off for you. An owner can switch it on."

_KINDS = "accounts|people|tasks|projects|notes"
#: What a person without Money may still ask for under ``/crew`` and ``/apps``. Everything else is refused.
_WITHOUT_MONEY = re.compile(
    rf"/crew/company/(?:today|workspace|pins|{_KINDS}|(?:{_KINDS})/[^/]+|accounts/[^/]+/story|history)"
    r"|/crew/calendar(?:/.*)?|/crew/day|/crew/outputs/brand|/crew/signin(?:/.*)?|/crew/pack|/crew/bells(?:/[A-Za-z0-9_-]+)?|/crew/suite"
    r"|/crew/activity(?:/|/verify)?"
)
#: What may also be read, never changed, without Money. The part leaves the amounts out itself (machines.py).
_READ_WITHOUT_MONEY = re.compile(r"/crew/machines(?:/(?!choices$)[^/]+)?")
#: Readings of a machine are numbers, "1,250" and "4.25" among them. There only an amount that names its money is covered.
_READINGS = re.compile(r"/crew/machines(?:/.*)?")
#: The log of who did what, and every place that reads it out.
_ACTIVITY = re.compile(r"/crew/(?:activity|trail|check|company/history|appshell/audit)(?:/.*)?")
#: Lists the app asks for as it starts. Closed, and answered empty so that the rest of the app still opens.
_EMPTY: dict[str, Any] = {
    "/crew/bots": [],
    "/crew/bots/templates": [],
    "/crew/bots/kinds": [],
    "/crew/bots/status": {"model_ok": True, "model_detail": "", "pointer": {"available": False}, "routines_on": False},
    "/crew/questions": [],
    "/crew/jobs": {"jobs": [], "counts": {}, "read_at": ""},
    "/crew/jobs/next": None,
    "/crew/push": {"can": False},
}


def refusal(money: bool, activity: bool, method: str, path: str) -> str:
    """Why this person may not, or nothing."""
    if not activity and _ACTIVITY.fullmatch(path):
        return NO_ACTIVITY
    if money or not (path == "/crew" or path.startswith(("/crew/", "/apps/", "/v1/")) or path in {"/apps", "/v1"}):
        return ""
    reading = method in SAFE and _READ_WITHOUT_MONEY.fullmatch(path)
    return "" if reading or _WITHOUT_MONEY.fullmatch(path) else NO_MONEY


def empty_answer(method: str, path: str) -> tuple[bool, Any]:
    if method not in SAFE or path not in _EMPTY:
        return False, None
    if path == "/crew/bots/status":  # whether an AI is connected is not money, and Home says so to everybody
        from CortexOS.crew.config import active_provider

        return True, {**_EMPTY[path], "model_ok": active_provider() is not None}
    return True, _EMPTY[path]


# -- what goes out ------------------------------------------------------------

_MONEY_KEYS = frozenset(
    {"amount", "currency", "price", "cost", "cost_usd", "value", "total_amount", "money", "balance", "revenue", "salary",
     "rate", "owed", "debt", "paid", "worth"}
)
_CODES = r"(?:RM|MYR|S\$|SGD|US\$|USD|HK\$|HKD|A\$|AUD|EUR|GBP|IDR|Rp\.?|THB|CNY|RMB|JPY|\$|\u20ac|\u00a3|\u00a5)"
_NUMBER = r"\d(?:[\d,.\u00a0 ]*\d)?(?:\s?(?:k|m|bn|million|thousand|juta|ribu)\b)?"
_NAMED = (
    rf"(?<![A-Za-z]){_CODES}[\s\u00a0]?-?{_NUMBER}"
    rf"|(?<![\w.-]){_NUMBER}[\s\u00a0]?(?:{_CODES}(?![A-Za-z])|ringgit|dollars?)"
)
_NAMED_AMOUNT = re.compile(_NAMED, re.IGNORECASE)
_AMOUNT = re.compile(_NAMED + r"|(?<![\w.,-])(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d{2})(?![\d]|[.,]\d)", re.IGNORECASE)


def _words(text: str, *, readings: bool = False) -> str:
    """``text`` with its amounts covered. ``readings``: a plain number is a measurement there, not money."""
    return (_NAMED_AMOUNT if readings else _AMOUNT).sub(HIDDEN, text)


def _clean(node: Any, money: bool, activity: bool, story: bool, readings: bool = False) -> Any:
    if isinstance(node, list):
        out = [_clean(x, money, activity, story, readings) for x in node]
        return out if money else [x for x in out if not (isinstance(x, dict) and x.get("kind") == "deals")]
    if isinstance(node, str):
        return node if money else _words(node, readings=readings)
    if not isinstance(node, dict):
        return node
    made: dict[str, Any] = {}
    changed_money = not money and str(node.get("field", "")) in _MONEY_KEYS
    for key, value in node.items():
        if not money and key in _MONEY_KEYS:
            continue
        if not money and key in {"deals", "deals_no_next_step"}:
            made[key] = []
        elif changed_money and key in {"before", "after"}:
            made[key] = None
        elif story and not activity and key == "events":
            made[key] = []
        else:
            made[key] = _clean(value, money, activity, story, readings)
    if changed_money and "what" in made:
        made["what"] = "Changed"
    return made


#: Lines of a calendar file that hold moments, rules and ids. Every other line holds words.
_ICS_PLAIN = re.compile(r"(?:BEGIN|END|VERSION|PRODID|CALSCALE|METHOD|UID|DTSTAMP|DTSTART|DTEND|DURATION|RRULE|RDATE|EXDATE|RECURRENCE-ID|CREATED|LAST-MODIFIED|SEQUENCE|TZ[A-Z]+)[:;]")


def _ics_line(line: str) -> str:
    """A calendar file writes "17,013" as "17\\,013" and a new line as two signs, so read it as words first."""
    if _ICS_PLAIN.match(line):
        return line
    head = re.match(r'(?:[^:"]|"[^"]*")*:', line)
    name, value = (line[: head.end()], line[head.end() :]) if head else ("", line)
    plain = re.sub(r"\\(.)", lambda m: "\n" if m[1] in "nN" else m[1], value)
    covered = _words(plain)
    if covered != plain:
        value = covered.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    return _words(name) + value


def _fold(line: str) -> str:
    """At most 75 bytes on one line of a calendar file, and no sign cut in two."""
    out, part, size = [], "", 0
    for sign in line:
        more = len(sign.encode())
        if size + more > 75:
            out.append(part)
            part, size = " ", 1
        part, size = part + sign, size + more
    return "\r\n".join([*out, part])


def _ics(text: str) -> str:
    lines = re.sub(r"\r?\n[ \t]", "", text).splitlines()
    return "".join(f"{_fold(_ics_line(line))}\r\n" for line in lines)


def file_name(disposition: str) -> str:
    """A download's name is made from a title, so it can say an amount too."""
    name = unquote(disposition)
    return 'attachment; filename="calendar.ics"' if _words(name) != name else disposition


def rewrite(money: bool, activity: bool, path: str, kind: str, body: bytes) -> bytes:
    """The answer as this person may have it. ``kind`` is its content type."""
    story = path.endswith("/story")
    if money and (activity or not story):
        return body
    if "json" in kind:
        try:
            got = json.loads(body)
        except ValueError:
            return b'{"detail": "That could not be shown."}'
        return json.dumps(_clean(got, money, activity, story, bool(_READINGS.fullmatch(path))), ensure_ascii=False, separators=(",", ":")).encode()
    if not money and kind.startswith("text/calendar"):
        return _ics(body.decode("utf-8", "replace")).encode()
    if not money and kind.startswith("text/"):
        return _words(body.decode("utf-8", "replace")).encode()
    return body if money or not body else HIDDEN.encode()
