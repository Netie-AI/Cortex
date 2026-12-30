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

from fastapi import HTTPException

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
#: "17,013" is an amount wherever it stands, also in "Total17,013.19" and "-5,000". "12.50" is one only as a word of its own: "v2.10" is none
_GROUPED = r"(?<!\d)(?<!\d[.,])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\d|[.,]\d)"
_PLAIN = r"(?<![\w.,-])-?\d+\.\d{2}(?!\d|[.,]\d)"
_AMOUNT = re.compile(rf"{_NAMED}|{_GROUPED}|{_PLAIN}", re.IGNORECASE)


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


# -- what comes back ------------------------------------------------------------
#
# Who reads a text with its amounts covered may save it again. The covers then stand for what is kept. One rule for
# every way of saving: the gate refuses a cover on any path not named in ``_RESTORES``, so a way of saving added later
# keeps nothing until somebody gives it ``kept`` and names it here.

UNCLEAR = f"Nothing was saved, because it is not clear which amount each {HIDDEN} stands for: leave each one with its own words, or take it out."
BESIDE = f"Nothing was saved, because something stands right against {HIDDEN}: leave a space between them."
_RESTORES = re.compile(
    rf"PATCH /crew/company/(?:{_KINDS})/[^/]+|PATCH /crew/calendar/(?:events|pages)/[^/]+"
    r"|POST /crew/calendar/(?:file|pages/try)|PUT /crew/outputs/brand"
)
_MARKED = re.compile(f"{re.escape(HIDDEN)}|{_AMOUNT.pattern}", re.IGNORECASE)


def _holds(node: Any) -> bool:
    if isinstance(node, dict):
        return any(_holds(k) or _holds(v) for k, v in node.items())
    if isinstance(node, (list, tuple)):
        return any(map(_holds, node))
    return isinstance(node, str) and HIDDEN in node


def may_send(method: str, path: str, kind: str, body: bytes) -> str:
    """Why a person without Money may not send this, or nothing."""
    if _RESTORES.fullmatch(f"{method} {path}"):
        return ""
    found = False
    if "json" in kind or body[:1] in (b"{", b"["):
        try:
            found = _holds(json.loads(body))
        except (ValueError, RecursionError):
            pass
    unfolded = re.sub(rb"\r?\n[ \t]", b"", body)  # a calendar file may cut a line anywhere
    return UNCLEAR if found or HIDDEN.encode() in unfolded else ""


_WORD = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]|[^\W\u3040-\u30ff\u3400-\u9fff]+|[^\w\s]")
#: Where one statement ends and the next begins.
_PIECE = re.compile(r"\n|(?<=[.,;!?])[ \t]|[\u3002\uff0c\uff1b\uff01\uff1f\u3001]")
#: A cover: the words before it (nearest first), after it (as far as the next cover), and the statement it stands in.
Cover = tuple[list[str], list[str], tuple[str, int]]


def _around(text: str) -> list[Cover]:
    stated = []
    for piece in _PIECE.split(text):
        same = " ".join(piece.lower().split()).rstrip(".,;:!?")
        stated += [(same, n) for n in range(piece.count(HIDDEN))]
    parts = [_WORD.findall(part.lower()) for part in text.split(HIDDEN)]
    return [(before[::-1][:6], after[:6], line) for before, after, line in zip(parts[:-1], parts[1:], stated, strict=True)]


def _name(word: str) -> bool:
    """"1." says where a line stands and not what it is. "2026" and "1002" are names."""
    return any(map(str.isalpha, word)) or len(word) > 2 and word.isdigit()


def _alike(a: Cover, b: Cover) -> int:
    """How sure it is that two covers are one: the same statement, else the words their statements share, else the same
    words next to them, counted outwards until the first difference."""
    score = 1000 if a[2] == b[2] else 0
    said, kept_ = ({w for w in _WORD.findall(x[2][0].replace(HIDDEN, " ")) if _name(w)} for x in (a, b))
    score += 20 * len(said & kept_)
    for one, other in ((a[0], b[0]), (a[1], b[1])):
        for x, y in zip(one, other, strict=False):
            if x != y:
                break
            score += _name(x)
    return score


def _text(new: str, old: str, others: list[Cover]) -> str:
    """``new`` with its covers filled from ``old``. ``others``: the covers of the other fields of the same record."""
    if HIDDEN not in new or new == old:
        return new
    shown = _words(old)
    if new == shown:
        return old
    amounts = [m.group() for m in _MARKED.finditer(old)]
    was, now = _around(shown), _around(new)
    if len(now) > len(amounts) or len(was) != len(amounts):
        raise HTTPException(422, UNCLEAR)
    picked: list[int] = []
    for i, here in enumerate(now):
        scores = [_alike(here, x) for x in was]
        best = [j for j, n in enumerate(scores) if n == max(scores)]
        if len({amounts[j] for j in best}) == 1:  # one place, or places with the same amount
            j = next((j for j in best if j not in picked), best[0])
        elif scores[best[0]] >= 1000 and len(now) == len(amounts) and i in best:
            j = i  # lines with the very same words, all still there: nobody can tell them apart, and their order stands
        else:
            raise HTTPException(422, UNCLEAR)
        if j in picked or not scores[j] and (len(now) < len(amounts) and len(set(amounts)) > 1 or any(_alike(here, x) for x in others)):
            raise HTTPException(422, UNCLEAR)
        picked.append(j)
    first, *rest = new.split(HIDDEN)
    made = first + "".join(amounts[j] + part for j, part in zip(picked, rest, strict=True))
    # What is kept must read, for the person who saves it, as what they sent. A letter typed against a cover would stop the
    # amount behind it from being seen as one, and show it.
    if _words(made) != new:
        raise HTTPException(422, BESIDE)
    return made


def _back(new: Any, old: Any, others: list[Cover]) -> Any:
    if not _holds(new):
        return new
    if isinstance(new, str):
        return _text(new, old if isinstance(old, str) else "", others)
    if isinstance(new, dict):
        had = old if isinstance(old, dict) else {}
        return {k: _back(v, had.get(k), others) for k, v in new.items()}
    rows = list(old) if isinstance(old, (list, tuple)) else []
    free, out = list(rows), []
    for i, item in enumerate(new):
        if not _holds(item):
            out.append(item)
            continue
        same = next((x for x in free if _clean(x, False, True, False) == item), None)
        if same is None and len(new) != len(rows):
            raise HTTPException(422, UNCLEAR)
        if same is None:
            out.append(_back(item, rows[i], others))
        else:
            free.remove(same)
            out.append(same)
    return out


def kept(new: Any, old: Any) -> Any:
    """What a person without Money saves, with every cover in it filled from what is kept now. Call it where both are at
    hand, after the checks on what was sent, so that no answer can tell how long an amount is. Raises when a cover has
    no one amount it clearly stands for. A person with Money writes what they like."""
    from CortexOS.crew import signin

    person = signin.current()
    if person is None or person.money or not _holds(new):
        return new
    if not isinstance(new, dict):
        return _back(new, old, [])
    had = old if isinstance(old, dict) else {}
    covers = {k: _around(_words(v)) for k, v in had.items() if isinstance(v, str)}
    return {k: _back(v, had.get(k), [x for name, got in covers.items() if name != k for x in got]) for k, v in new.items()}
