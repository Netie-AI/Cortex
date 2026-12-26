"""How a thing of the company is written in text, and how it is found there again. No store, no rights: ``links.py`` has those.

A thing is a *ref*, ``kind/id``: ``accounts/A-3``, ``docs/1a2b3c4d5e6f``. In text it is a plain mark that any reader can read,
``[Harbour Cafe](netie:accounts/A-3)``, the one that docs have had from the start. The words in the brackets are only for a reader
without this app: a page shows the name of now.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping
from urllib.parse import parse_qs, quote, unquote

_HEX = r"[0-9a-f]{12}"
_ANY = r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}"
#: Every kind and what its ids look like. A ref that does not fit is no ref.
KINDS: dict[str, str] = {
    "accounts": r"A-\d{1,9}", "people": r"P-\d{1,9}", "deals": r"D-\d{1,9}", "tasks": r"T-\d{1,9}", "projects": r"J-\d{1,9}", "notes": r"N-\d{1,9}",
    "docs": _HEX, "tables": _ANY, "rows": rf"{_ANY}\.{_ANY}", "mail": r"\d{1,12}", "drafts": r"\d{1,12}", "events": _HEX,
    "items": _ANY, "places": _ANY, "orders": _ANY, "machines": _ANY, "flows": _HEX, "jobs": _ANY, "apps": _ANY, "films": r"[0-9a-f]{32}", "files": r"(?:made|own|set)-[0-9a-f]{8,64}",
    "figures": r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", "helpers": _ANY, "chats": _ANY, "skills": _ANY, "past": _ANY, "questions": _ANY, "meetings": _HEX, "web": r"[0-9a-f]{12}(?:\.\d{1,4})?",
}  # fmt: skip
_KINDS = {k: re.compile(p) for k, p in KINDS.items()}
_RECORD = {"A": "accounts", "P": "people", "D": "deals", "T": "tasks", "J": "projects", "N": "notes"}
MAX_REF = 400

_LABEL = r"\[((?:\\.|[^\[\]\\\n]){0,300})\]"
MARK = re.compile(_LABEL + r"\(netie:([a-z]{2,12}/[^()\s]{1,400})\)")
#: An id that this app gave, standing alone.
ID = re.compile(r"(?<![\w#/.:=@-])([ADJNPT])-(\d{1,9})(?![\w-]|[.,]\d)")
ADDRESS = re.compile(r"(?:https?://[^\s<>\"'()\[\]]{1,300}?|(?<![\w/#&?=.-])(?:/app)?(?:\?beside)?)#/[A-Za-z0-9_./%?=&~+-]{1,300}|https?://[^\s<>\"'()\[\]]{1,300}/crew/(?:outputs|docs)/files/[0-9a-f]{32}|(?<![\w/])/crew/(?:outputs|docs)/files/[0-9a-f]{32}")
URL = re.compile(r"(?:https?://|www\.)[^\s<>\"'\[\]]{1,2000}", re.I)
GITHUB = re.compile(r"https://github\.com/([A-Za-z0-9-]{1,39})/([\w.-]{1,100})/blob/([\w.-]{1,100})/([^\s<>\"'()#?\[\]]{1,300})(?:\?[^\s#]{0,40})?(?:#L(\d{1,7})(?:C\d+)?(?:-L?(\d{1,7})(?:C\d+)?)?)?")
CODE = re.compile(r"(?<![\w/.:#@-])([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9_.-]{1,100})/([A-Za-z0-9_./-]{1,300})#L(\d{1,7})(?:-L?(\d{1,7}))?(?!\w)")
_TICKED = re.compile(r"`[^`\n]{1,400}`")
_PIECE = re.compile(r"[A-Za-z0-9_.-]{1,100}")
_CODE_REF = re.compile(r"code/([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9_.-]{1,100})/([^\s?#()\[\]<>\"'\\]{1,400}?)(?:\?at=([A-Za-z0-9_.-]{1,100}))?(?:#L(\d{1,7})(?:-L(\d{1,7}))?)?")


def split(ref: object) -> tuple[str, str]:
    """(kind, id) of a ref that is one, else two empty words."""
    if not isinstance(ref, str) or len(ref) > MAX_REF:
        return "", ""
    kind, _, rid = ref.partition("/")
    if kind == "code":
        return ("code", rid) if code_of(ref) else ("", "")
    return (kind, rid) if kind in _KINDS and _KINDS[kind].fullmatch(rid) else ("", "")


def code_of(ref: str) -> dict[str, str | int] | None:
    """A place in code: owner, repo, path, at (a branch, or nothing) and the lines. A path that climbs is none."""
    m = _CODE_REF.fullmatch(ref)
    if m is None:
        return None
    path = unquote(m[3])
    steps = path.split("/")
    if any(s in {"", ".", ".."} or any(ord(c) < 32 or c in "\\\u2028\u2029\u202e" for c in s) for s in steps) or m[2] in {".", ".."} or m[4] in {".", ".."}:
        return None
    a = int(m[5] or 0)
    b = int(m[6] or a)
    return {"owner": m[1], "repo": m[2], "path": path, "at": m[4] or "", "from": min(a, b), "to": max(a, b)}


def _code_ref(owner: str, repo: str, path: str, at: str = "", a: str | None = None, b: str | None = None) -> str:
    ref = f"code/{owner}/{repo}/{quote(unquote(path), safe='/._-')}" + (f"?at={at}" if at else "") + (f"#L{int(a)}" + (f"-L{int(b)}" if b and int(b) != int(a) else "") if a else "")
    return ref if split(ref)[0] else ""


def _id(kind: str, rid: str) -> str:
    ref = f"{kind}/{rid}"
    return ref if split(ref)[0] else ""


def ref_of(address: str) -> str:
    """The thing that a page of this app is about, or nothing. ``address`` is what stands after ``#/``."""
    path, _, query = address.partition("?")
    try:
        q = {k: v[0] for k, v in parse_qs(query, max_num_fields=20).items()}
    except ValueError:
        q = {}
    page, _, rest = unquote(path).rstrip("/.").partition("/")
    if page == "thing":
        return rest if split(rest)[0] else ""
    if page == "mail" and rest.startswith("draft-"):
        return _id("drafts", rest[6:])
    if page in {"netie", "messages"} and (m := re.fullmatch(r"(?:netie/)?t/(.+)", rest)):
        return _id("chats", m[1])
    if page == "messages" and rest.startswith("netie"):
        return ""
    if page == "past" and rest.startswith("doc/"):
        return _id("past", rest[4:])
    if page == "web" and rest.startswith("collect/"):
        rest = rest[8:]
    if page == "tables" and rest and q.get("row"):
        return _id("rows", f"{rest}.{q['row']}")
    if page == "numbers":
        return _id("figures", q.get("figure", ""))
    if page == "stock" and rest.startswith("items/"):
        return _id("items", rest[6:])
    if page == "stock":
        return _id("places", q["at"]) if q.get("at") else ""
    if page == "plan":
        return _id("tasks", q["task"]) if q.get("task") else _id("projects", q.get("project", ""))
    kind = {"customers": "accounts", "docs": "docs", "tables": "tables", "mail": "mail", "calendar": "events", "flows": "flows", "machines": "machines", "trail": "jobs", "apps": "apps", "films": "films", "messages": "helpers", "helpers": "helpers", "skills": "skills", "web": "web", "meetings": "meetings"}.get(page, "")
    if kind == "skills" and rest == "new" or kind == "films" and not rest or kind == "tables" and rest == "when":
        return ""
    return _id(kind, rest) if kind and rest else ""


def _of_address(text: str) -> str:
    if m := re.search(r"/crew/(outputs|docs)/files/([0-9a-f]{32})$", text):
        return _id("files", ("made-" if m[1] == "outputs" else "own-") + m[2])
    return ref_of(text.split("#/", 1)[1])


def _host(address: str) -> str:
    m = re.match(r"https?://([^/?#]+)", address)
    return m[1].lower() if m else ""


def _trim(address: str) -> str:
    """Without the full stop or the bracket that ends the sentence."""
    while address and address[-1] in ".,;:!?'\"" or address.endswith(")") and address.count("(") < address.count(")"):
        address = address[:-1]
    return address


Span = tuple[int, int, str, str]  # from, to, how it stands there ("mark", "address", "code", "id", "plain"), the ref. "plain" is left alone


def spans(text: str, *, outside: bool = False, own: Iterable[str] = ()) -> Iterator[Span]:
    """What is written as a link, in order, and the pieces no name may be looked for in ("plain"). ``own`` are the hosts this app answers at.

    With ``outside`` a mark, an id and a place in code are plain letters: only this app writes those.
    """
    found: list[Span] = []
    homes = {h.lower() for h in own}
    for m in MARK.finditer(text):
        found.append((m.start(), m.end(), "plain" if outside or not split(m[2])[0] else "mark", m[2]))
    for m in _TICKED.finditer(text):
        found.append((m.start(), m.end(), "plain", ""))
    for m in ADDRESS.finditer(text):
        said = _trim(m[0])
        host = _host(said)
        ref = _of_address(said) if not host or host in homes else ""
        found.append((m.start(), m.start() + len(said), "address" if ref else "plain", ref))
    for m in GITHUB.finditer(text):
        said = _trim(m[0])
        ref = "" if outside else _code_ref(m[1], m[2], _trim(m[4]) if len(said) < len(m[0]) else m[4], m[3], m[5], m[6])
        found.append((m.start(), m.start() + len(said), "code" if ref else "plain", ref))
    for m in URL.finditer(text):
        found.append((m.start(), m.start() + len(_trim(m[0])), "plain", ""))
    if not outside:
        for m in CODE.finditer(text):
            ref = _code_ref(m[1], m[2], m[3], "", m[4], m[5])
            found.append((m.start(), m.end(), "code" if ref else "plain", ref))
        for m in ID.finditer(text):
            found.append((m.start(), m.end(), "id", f"{_RECORD[m[1]]}/{m[0]}"))
    end = 0
    order = {"mark": 0, "code": 1, "address": 1, "plain": 2, "id": 3}
    for one in sorted(found, key=lambda s: (s[0], order[s[2]], -s[1])):
        if one[0] >= end and one[1] > one[0]:
            end = one[1]
            yield one


def refs_in(text: str, own: Iterable[str] = ()) -> list[str]:
    """Everything that a text of ours names by a mark, an address or an id, once each."""
    return list(dict.fromkeys(ref for _a, _b, how, ref in spans(text, own=own) if how != "plain"))


def unescaped(label: str) -> str:
    return re.sub(r"\\([\\*~`\[\]])", r"\1", label)


def plain(text: str) -> str:
    """The text for somebody who reads words: a mark is its label."""
    return MARK.sub(lambda m: unescaped(m[1]), text) if "](netie:" in text else text


def labels_in(text: str) -> dict[str, str]:
    """What each thing is called where it is marked, the first time."""
    out: dict[str, str] = {}
    for m in MARK.finditer(text):
        out.setdefault(m[2], unescaped(m[1]))
    return out


def relabel(text: str, labels: Mapping[str, str]) -> str:
    """The same text with other words in its marks. A mark of something that ``labels`` does not know stays."""
    return MARK.sub(lambda m: mark(m[2], labels[m[2]]) if m[2] in labels else m[0], text) if "](netie:" in text else text


def mark(ref: str, label: str) -> str:
    """The mark for one thing. The label cannot end the mark or start another one."""
    said = " ".join("".join(c if c.isprintable() else " " for c in label).split())[:160] or "a link"
    safe = re.sub(r"([\\\[\]*`~])", r"\\\1", said)
    return f"[{safe}](netie:{ref})"
