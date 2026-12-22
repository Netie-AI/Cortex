"""The text of a doc: its blocks, their Markdown, and how two people's changes become one.

A doc is a list of blocks. Each has an ``id`` that stays with it, a kind ``k`` and its words ``t``
in a small, fixed inline Markdown (``**bold**``, ``*slanted*``, ``~~struck~~``, code, links). The
editor sends blocks; ``to_md`` is what is kept beside them, searched, exported and read by helpers.

``merge`` takes three versions: what a writer started from, what they have now, and what is kept
now. The rule it is tested for: a word somebody wrote, and nobody took out, is in the result. Where
both changed the very same words, both versions stay, and the second says who wrote it (``also``).
"""

from __future__ import annotations

import html
import re
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from difflib import SequenceMatcher
from typing import Any

Block = dict[str, Any]
Run = tuple[str, frozenset[str], str]  # words, marks ("b", "i", "s", "c"), where a link goes

KINDS = ("p", "h1", "h2", "h3", "ul", "ol", "check", "quote", "code", "table", "hr")
LISTS = ("ul", "ol", "check")
MAX_DEPTH = 5
MAX_BLOCKS = 5000
MAX_CHARS = 1_500_000
MAX_CELLS = 5000
MAX_TOKENS = 12_000
_ID = re.compile(r"[a-z0-9]{4,24}")
_MARK = {"b": "**", "i": "*", "s": "~~"}
_SPLIT = "\ue000"  # where one writer pressed Enter, while the words are merged as one
#: Controls and private characters nobody types. Tabs and new lines are handled apart.
_JUNK = re.compile("[\x00-\x08\x0b-\x1f\x7f\x85\ue000\ufdd0-\ufdef\ufeff\ufffe\uffff]")
_CJK = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff\U00020000-\U0003134f"
_TOKEN = re.compile(rf"\*\*|~~|\\.|\]\([^()\s]*\)|[{_CJK}]|[^\W{_CJK}]+|\s|.", re.S)


class DocError(ValueError):
    """Bad input. The text is one plain sentence for the person."""

    def __init__(self, message: str, code: int = 422) -> None:
        super().__init__(message)
        self.code = code


def new_id() -> str:
    return uuid.uuid4().hex[:10]


# -- inline words ------------------------------------------------------------

_TO = re.compile(r"\]\(([^()\s]+)\)")
_EDGES = re.compile(r"(\s*)(.*?)(\s*)", re.S)
_SIGNS = re.compile(r"[\\*`\[\]]|^~|~(?=~|\Z)|(?<=~)~")


def parse_inline(text: str) -> list[Run]:
    """The runs of one block. A mark without a partner is plain text. The editor has the same rules."""
    parts: list[tuple[str, str]] = []  # (what, value): text, mark, code, open, close
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n and text[i + 1] in "\\*~`[]":
            parts.append(("text", text[i + 1]))
            i += 2
        elif c == "`" and (end := text.find("`", i + 1)) > i + 1:
            parts.append(("code", text[i + 1 : end]))
            i = end + 1
        elif text.startswith("**", i):
            parts.append(("mark", "b"))
            i += 2
        elif c == "*":
            parts.append(("mark", "i"))
            i += 1
        elif text.startswith("~~", i):
            parts.append(("mark", "s"))
            i += 2
        elif c == "[":
            parts.append(("open", "["))
            i += 1
        elif c == "]" and (found := _TO.match(text, i)):
            parts.append(("close", found[1]))
            i = found.end()
        else:
            parts.append(("text", c))
            i += 1
    # a mark that is never closed, and a bracket that starts no link, are only signs
    last: dict[str, int] = {}
    opened: int | None = None
    links: dict[int, tuple[int, str]] = {}
    for at, (what, value) in enumerate(parts):
        if what == "mark":
            last.pop(value) if value in last else last.__setitem__(value, at)
        elif what == "open":
            opened = at
        elif what == "close":
            if opened is not None:
                links[opened] = (at, value)
            opened = None
    lone = set(last.values())
    ends = {end: value for end, value in links.values()}
    runs: list[Run] = []
    marks: set[str] = set()
    to = ""
    for at, (what, value) in enumerate(parts):
        if what == "mark" and at not in lone:
            marks ^= {value}
        elif what == "open" and at in links:
            to = links[at][1]
        elif what == "close" and at in ends:
            to = ""
        else:
            said = {"mark": _MARK.get(value, ""), "close": f"]({value})"}.get(what, value)
            runs.append((said, frozenset("c") if what == "code" else frozenset(marks), to))
    return _joined(runs)


def _joined(runs: Iterable[Run]) -> list[Run]:
    out: list[Run] = []
    for text, marks, to in runs:
        if not text:
            continue
        if out and out[-1][1:] == (marks, to):
            out[-1] = (out[-1][0] + text, marks, to)
        else:
            out.append((text, marks, to))
    return out


def write_inline(runs: Iterable[Run]) -> str:
    """The one way these runs are written down."""
    pieces: list[Run] = []
    for text, marks, to in runs:
        if "c" in marks and "`" not in text:
            pieces.append((text, frozenset("c"), to))
        elif text:
            head, body, tail = _EDGES.fullmatch(text).groups()  # type: ignore[union-attr]
            pieces += [(t, marks - {"c"}, to) for t in (head, body, tail) if t]
    # a space at the edge of a mark is outside it: "** a**" is not bold for other readers
    tidy: list[Run] = []
    left: frozenset[str] = frozenset()
    for at, (text, marks, to) in enumerate(pieces):
        if marks and "c" not in marks and text.isspace():
            right = next((m for t, m, _ in pieces[at:] if not t.isspace() or "c" in m), frozenset())
            marks = marks & left & right
        elif not text.isspace() or "c" in marks:
            left = marks
        tidy.append((text, marks, to))
    out: list[str] = []
    now: frozenset[str] = frozenset()
    link = ""
    for text, marks, to in _joined(tidy):
        plain = marks - {"c"}
        if link and to != link:
            out.append(f"]({link})")
        out += [_MARK[m] for m in "bis" if (m in now) != (m in plain)]
        if to and to != link:
            out.append("[")
        out.append("`" + text.replace("\n", " ") + "`" if "c" in marks else _SIGNS.sub(r"\\\g<0>", text))
        now, link = plain, to
    if link:
        out.append(f"]({link})")
    out += [_MARK[m] for m in "bis" if m in now]
    return "".join(out)


def plain(text: str) -> str:
    """The words alone."""
    return "".join(run[0] for run in parse_inline(text))


def safe_link(to: str) -> str:
    """Where a link may go: the web, an address to write to, or a record here. Else nothing."""
    to = re.sub(r"[()\s]", lambda m: f"%{ord(m[0]):02X}" if ord(m[0]) < 128 else "", to.strip())[:2000]
    return to if re.match(r"(?:https?://[^/]|mailto:[^@]+@|tel:\+?\d|netie:[a-z]+/)", to, re.I) else ""


# -- blocks ------------------------------------------------------------------


def _words(value: Any) -> str:
    text = value if isinstance(value, str) else ""
    return _JUNK.sub("", text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8", "ignore").decode("utf-8"))


def block(k: str, t: str = "", **more: Any) -> Block:
    return tidy({"id": new_id(), "k": k, "t": t, **more})


def tidy(raw: Mapping[str, Any]) -> Block:
    """One block with only the fields its kind has."""
    k = raw.get("k") if raw.get("k") in KINDS else "p"
    rid = raw.get("id")
    out: Block = {"id": rid if isinstance(rid, str) and _ID.fullmatch(rid) else new_id(), "k": k}
    if k == "table":
        rows = raw.get("rows") if isinstance(raw.get("rows"), list) else []
        cells = [[_words(c) for c in r][:60] for r in rows if isinstance(r, list)][:1000]
        wide = max((len(r) for r in cells), default=0) or 1
        out["rows"] = [r + [""] * (wide - len(r)) for r in cells] or [[""]]
    elif k != "hr":
        out["t"] = _words(raw.get("t"))
    if k in LISTS:
        depth = raw.get("d")
        out["d"] = min(max(depth, 0), MAX_DEPTH) if isinstance(depth, int) and not isinstance(depth, bool) else 0
    if k == "check":
        out["on"] = raw.get("on") is True
    also = " ".join(_words(raw.get("also")).split())[:80]
    if also:
        out["also"] = also
        if isinstance(raw.get("of"), str) and _ID.fullmatch(raw["of"]):  # the line it clashed with
            out["of"] = raw["of"]
    return out


def check(given: Any) -> list[Block]:
    """The blocks a caller sent, whole and with ids that differ."""
    if not isinstance(given, list) or not all(isinstance(b, Mapping) for b in given):
        raise DocError("Please send the doc as a list of blocks.")
    if len(given) > MAX_BLOCKS:
        raise DocError(f"This doc is too long. Please keep it under {MAX_BLOCKS} lines.", 413)
    out, seen, size = [], set(), 0
    for raw in given:
        one = tidy(raw)
        if one["id"] in seen:
            one["id"] = new_id()
        seen.add(one["id"])
        size += len(one.get("t", "")) + sum(len(c) for r in one.get("rows", ()) for c in r)
        if sum(len(r) for r in one.get("rows", ())) > MAX_CELLS:
            raise DocError(f"A table can hold {MAX_CELLS} cells. Put a bigger one in a workbook.", 413)
        out.append(one)
    if size > MAX_CHARS:
        raise DocError("This doc is too long. Please split it in two.", 413)
    return out


def text_of(one: Mapping[str, Any]) -> str:
    """The words of a block, for people and for search."""
    if one["k"] == "table":
        return "\n".join(" | ".join(plain(c).replace("\n", " ") for c in r) for r in one["rows"])
    return one.get("t", "") if one["k"] == "code" else plain(one.get("t", ""))


# -- Markdown out --------------------------------------------------------------

_START = re.compile(r"^(\s*)(?=(?:#{1,6}(?:\s|$)|>|[-+](?:\s|$)|\||(?:-{2,}|=+)\s*$|```|~~~|<!--|&))")
_NUMBER = re.compile(r"^(\s*\d{1,9})([.)])(?=\s|$)")


_CARE = re.compile(r"(\\.|`[^`]+`|\]\([^()\s]*\))|(?<!\w)_|_(?!\w)|&(?=#?\w+;)|<(?=[A-Za-z/!])", re.S)


def _guard(text: str) -> str:
    """Signs that are only letters here, but mean something to other readers of Markdown."""
    return _CARE.sub(lambda m: m[0] if m[1] else "\\" + m[0], text)


def _line(text: str) -> str:
    """Words that look like a heading or a list at the start of a line are words all the same."""
    out = []
    for s in _guard(text).split("\n"):
        s = _NUMBER.sub(r"\1\\\2", _START.sub(r"\1\\", s, count=1), count=1)
        out.append("\\" + s.lstrip() if _UNDER.fullmatch(s) else s)
    return "\\\n".join(out)


def _cell(text: str) -> str:
    return _guard(text).replace("|", "\\|").replace("\n", "<br>")


def to_md(blocks: Iterable[Mapping[str, Any]], title: str = "") -> str:
    out: list[str] = [f"# {_line(title)}", ""] if title else []
    number: dict[int, int] = {}
    was = ""
    for one in blocks:
        k, text = one["k"], one.get("t", "")
        if k == "p" and not text.strip():
            continue
        listed = k in LISTS
        if out and out[-1] != "" and not (listed and was in LISTS):
            out.append("")
        if not listed:
            number = {}
        if one.get("also"):
            out += [f"<!-- also: {one['also'].replace('--', '- -')} -->"]
        if k == "p":
            out += _line(text).split("\n")
        elif k in {"h1", "h2", "h3"}:
            out.append("#" * int(k[1]) + " " + re.sub(r"(#+\s*)$", r"\\\1", _line(text.replace("\n", " "))))
        elif listed:
            depth = one["d"]
            number = {d: n for d, n in number.items() if d <= depth}
            if k == "ol":
                number[depth] = number.get(depth, 0) + 1
            else:
                number.pop(depth, None)
            sign = f"{number[depth]}. " if k == "ol" else "- "
            sign += ("[x] " if one["on"] else "[ ] ") if k == "check" else ""
            pad = " " * 4 * depth
            lines = _line(text).split("\n")
            out += [pad + sign + lines[0], *(pad + "    " + s for s in lines[1:])]
        elif k == "quote":
            out += ["> " + s for s in _line(text).split("\n")]
        elif k == "code":
            fence = "`" * max(3, max((len(m) for m in re.findall(r"`+", text)), default=0) + 1)
            out += [fence, *text.split("\n"), fence]
        elif k == "table":
            rows = [["" if c is None else _cell(c) for c in r] for r in one["rows"]]
            out += ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * len(rows[0])]
            out += ["| " + " | ".join(r) + " |" for r in rows[1:]]
        elif k == "hr":
            out.append("---")
        was = k
    return "\n".join(out).strip("\n") + "\n"


# -- Markdown in ---------------------------------------------------------------

_ITEM = re.compile(r"(\s*)(?:([-*+])|(\d{1,9})[.)])(?:\s+|$)(.*)", re.S)
_TICK = re.compile(r"\[([ xX])\](?:\s+|$)(.*)", re.S)
_FENCE = re.compile(r"\s{0,3}(`{3,}|~{3,})(.*)")
_RULE = re.compile(r"\s{0,3}(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})")
_UNDER = re.compile(r"\s{0,3}\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*")
_ALSO = re.compile(r"<!-- also: (.{1,90}?) -->")


def inline_in(text: str) -> str:
    """Any common inline Markdown, written our one way."""
    held: list[str] = []

    def hold(value: str) -> str:
        held.append(value)
        return f"\ufdd0{len(held) - 1}\ufdd1"

    text = _JUNK.sub("", text)

    def kept(m: re.Match[str]) -> str:
        if m[1]:
            return hold(write_inline([(m[1], frozenset(), "")]))
        return hold(write_inline([(m[3].strip() if len(m[2]) > 1 else m[3], frozenset("c"), "")]))

    text = re.sub(r"\\([!-/:-@\[-`{-~])|(`+)(?!`)(.+?)(?<!`)\2(?!`)", kept, text, flags=re.S)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<((?:https?://|mailto:)[^\s<>]+)>", lambda m: hold(write_inline([(m[1].removeprefix("mailto:"), frozenset(), safe_link(m[1]))])), text)
    text = html.unescape(text)

    def link(found: re.Match[str]) -> str:
        to = safe_link(found[2])
        return f"[{found[1]}]" + hold(f"({to})") if to else f"{found[1]}" + (f" ({found[2]})" if found[1] != found[2] else "")

    text = re.sub(r"!?\[([^\[\]]*)\]\(\s*<?([^\s<>()]*(?:\([^\s()]*\)[^\s<>()]*)*)>?(?:\s+[\"'][^\"']*[\"'])?\s*\)", link, text)
    text = re.sub(r"(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)", r"**\1**", text, flags=re.S)
    text = re.sub(r"(?<!\w)_(?=\S)([^_]+?)(?<=\S)_(?!\w)", r"*\1*", text, flags=re.S)
    text = re.sub(r"(?:^|(?<=\s))\*(?=\s|$)", lambda m: hold("\\*"), text)
    text = re.sub("\ufdd0(\\d+)\ufdd1", lambda m: held[int(m[1])], text)
    return write_inline(parse_inline(text))


def _cells(row: str) -> list[str]:
    row = row.strip()
    row = row[1:] if row.startswith("|") else row
    row = row[:-1] if row.endswith("|") and not row.endswith("\\|") else row
    return [inline_in(c.strip().replace("\\|", "|")) for c in re.split(r"(?<!\\)\|", row)]


def _flow(lines: Sequence[str]) -> str:
    """Lines of one paragraph. A break is kept only where the writer asked for one."""
    out = ""
    for line in lines:
        hard = re.search(r"(?: {2,}|(?<!\\)(?:\\\\)*\\)$", line)
        words = line.rstrip()[:-1] if hard and line.rstrip().endswith("\\") else line.strip()
        words = words.strip()
        near = re.compile(f"[{_CJK}\u3000-\u303f\uff00-\uffef]")
        gap = "" if not out or out.endswith("\n") or (near.match(out[-1]) and words and near.match(words[0])) else " "
        out += gap + words + ("\n" if hard else "")
    return out.rstrip("\n")


def from_md(text: str) -> list[Block]:
    """Blocks from Markdown, ours or anybody's. What is not known stays as words."""
    lines = str(text).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[Block] = []
    also = ""
    para: list[str] = []
    indents: list[int] = []

    def put(k: str, t: str = "", **more: Any) -> None:
        nonlocal also
        out.append(block(k, t, **more, **({"also": also} if also else {})))
        also = ""

    def flush() -> None:
        if para:
            said = inline_in(_flow(para))
            if said.strip():
                put("p", said)
            para.clear()

    i = 0
    while i < len(lines):
        line = lines[i].replace("\t", "    ")
        i += 1
        if not line.strip():
            flush()
            continue
        if found := _ALSO.fullmatch(line.strip()):
            flush()
            also = found[1].replace("- -", "--")
            continue
        if not para and (fence := _FENCE.fullmatch(line)):
            body = []
            while i < len(lines) and not re.fullmatch(rf"\s{{0,3}}{re.escape(fence[1][0])}{{{len(fence[1])},}}\s*", lines[i]):
                body.append(lines[i])
                i += 1
            i += 1
            put("code", "\n".join(body))
            indents = []
            continue
        if para and re.fullmatch(r"\s{0,3}(=+|-{2,})\s*", line):
            said = inline_in(_flow(para))
            para.clear()
            put("h1" if "=" in line else "h2", said)
            continue
        if head := re.fullmatch(r"\s{0,3}(#{1,6})(?:\s+(.*?))?(?:\s+#+)?\s*", line):
            flush()
            put(f"h{min(len(head[1]), 3)}", inline_in(head[2] or ""))
            indents = []
            continue
        if _RULE.fullmatch(line):
            flush()
            put("hr")
            indents = []
            continue
        if "|" in line and i < len(lines) and "-" in lines[i] and _UNDER.fullmatch(lines[i]) and len(_cells(line)) == len(_cells(lines[i])):
            flush()
            rows = [_cells(line)]
            i += 1
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(_cells(lines[i]))
                i += 1
            put("table", rows=rows)
            indents = []
            continue
        if line.lstrip().startswith(">"):
            flush()
            said = [re.sub(r"^\s*>\s?", "", line)]
            while i < len(lines) and lines[i].lstrip().startswith(">"):
                said.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            put("quote", inline_in(_flow(said)))
            indents = []
            continue
        if (item := _ITEM.fullmatch(line)) and (not para or item[3] in (None, "1")):
            flush()
            at = len(item[1])
            while indents and at < indents[-1]:
                indents.pop()
            if not indents or at >= indents[-1] + 2:
                indents.append(at)
            said = [item[4]]
            while i < len(lines) and lines[i].strip() and lines[i].startswith(" ") and not _ITEM.fullmatch(lines[i]) and not _FENCE.fullmatch(lines[i]):
                said.append(lines[i])
                i += 1
            words, more = _flow(said), {"d": len(indents) - 1}
            if item[2] and (tick := _TICK.fullmatch(words)):
                put("check", inline_in(tick[2]), on=tick[1] != " ", **more)
            else:
                put("ul" if item[2] else "ol", inline_in(words), **more)
            continue
        if not line.startswith(" "):
            indents = []
        para.append(line)
    flush()
    return out


# -- two writers -----------------------------------------------------------------


def _edits(a: Sequence[Any], b: Sequence[Any]) -> list[tuple[int, int, list[Any]]]:
    """How ``a`` becomes ``b``: (from, to, what stands there instead)."""
    head = 0
    while head < min(len(a), len(b)) and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < min(len(a), len(b)) - head and a[-1 - tail] == b[-1 - tail]:
        tail += 1
    x, y = a[head : len(a) - tail], b[head : len(b) - tail]
    if not x or not y:
        return [(head, head + len(x), list(y))] if x or y else []
    codes = SequenceMatcher(None, x, y, autojunk=False).get_opcodes()
    return [(head + i, head + j, list(y[m:n])) for tag, i, j, m, n in codes if tag != "equal"]


def _both(first: list[str], second: list[str]) -> list[str]:
    """Two people wrote at the same place: both, and what is the same only once."""
    head = 0
    while head < min(len(first), len(second)) and first[head] == second[head]:
        head += 1
    a, b = first[head:], second[head:]
    gap = [" "] if a and b and re.match(rf"[^\W{_CJK}]", a[-1][-1]) and re.match(rf"[^\W{_CJK}]", b[0][0]) else []
    return first[:head] + a + gap + b


def _weave(base: Sequence[Any], mine: Sequence[Any], theirs: Sequence[Any], both: Callable[[list[Any], list[Any]], list[Any]]) -> tuple[list[Any], list[Any], bool]:
    """Both sets of changes in one. Where they touch the same words, the first list has theirs and the second mine."""
    left, right = _edits(base, theirs), _edits(base, mine)
    one: list[Any] = []
    two: list[Any] = []
    at, clash = 0, False
    while left or right:
        a, b = left[0] if left else None, right[0] if right else None
        if a == b and a:
            now, use = left.pop(0), (a[2], a[2])
            right.pop(0)
        elif a and b and a[0] == a[1] == b[0] == b[1]:
            left.pop(0), right.pop(0)
            now, use = a, (both(a[2], b[2]),) * 2
        elif a and b and max(a[0], b[0]) < min(a[1], b[1]) or a and b and (a[0] < b[0] == b[1] < a[1] or b[0] < a[0] == a[1] < b[1]):
            # one stretch that holds everything the two changes touch
            start, end = min(a[0], b[0]), max(a[1], b[1])
            mine_too, theirs_too = [], []
            while True:
                if left and left[0][0] < end:
                    theirs_too.append(left.pop(0))
                    end = max(end, theirs_too[-1][1])
                elif right and right[0][0] < end:
                    mine_too.append(right.pop(0))
                    end = max(end, mine_too[-1][1])
                else:
                    break
            use = (_apply(base, start, end, theirs_too), _apply(base, start, end, mine_too))
            now = (start, end, [])
            clash = clash or use[0] != use[1]
        elif a and (not b or (a[0], a[1]) <= (b[0], b[1])):
            now, use = left.pop(0), (a[2], a[2])
        else:
            assert b is not None
            now, use = right.pop(0), (b[2], b[2])
        same = list(base[at : now[0]])
        one += same + use[0]
        two += same + use[1]
        at = max(at, now[1])
    return one + list(base[at:]), two + list(base[at:]), clash


def _apply(base: Sequence[Any], start: int, end: int, edits: list[tuple[int, int, list[Any]]]) -> list[Any]:
    out, at = [], start
    for i, j, new in edits:
        out += [*base[at:i], *new]
        at = j
    return out + list(base[at:end])


def merge_text(base: str, mine: str, theirs: str, *, raw: bool = False) -> tuple[str, str | None]:
    """The words with both changes. The second is mine, where the two cannot be one."""
    if mine == theirs or mine == base:
        return theirs, None
    if theirs == base:
        return mine, None
    three = [_TOKEN.findall(t) for t in (base, mine, theirs)]
    if max(len(t) for t in three) > MAX_TOKENS:
        return theirs, mine
    one, two, clash = _weave(*three, _both)
    a, b = "".join(one), "".join(two)
    if not raw:
        # half of a bold sign or of a link is worse than two versions
        fine = all(write_inline(parse_inline(p)) == p for t in (a, b) for p in t.split(_SPLIT))
        if not fine and all(write_inline(parse_inline(p)) == p for t in (mine, theirs) for p in t.split(_SPLIT)):
            return theirs, mine
    return a, (b if clash else None)


def _merge_rows(base: list[list[str]], mine: list[list[str]], theirs: list[list[str]]) -> list[list[str]] | None:
    """A table with both changes, or None when they do not fit in one."""
    wide = {len(r) for t in (base, mine, theirs) for r in t}
    if len(wide) != 1:
        return None
    if len(base) == len(mine) == len(theirs):
        out = []
        for b, m, t in zip(base, mine, theirs, strict=True):
            row = [merge_text(*cells) for cells in zip(b, m, t, strict=True)]
            if any(second is not None for _, second in row):
                return None
            out.append([first for first, _ in row])
        return out
    rows = [[tuple(r) for r in t] for t in (base, mine, theirs)]
    one, _, clash = _weave(*rows, lambda a, b: a + b)
    return None if clash else [list(r) for r in one]


def _merge_block(b: Block | None, m: Block, t: Block, who: str) -> list[Block]:
    """One block both have. Two blocks when they clash: what was kept first, then mine with my name."""
    if m == t or m == b:
        return [t]
    if t == b:
        return [m]
    start = b or {**t, "t": "", "rows": [], "on": False, "d": t.get("d", 0)}
    out = {**t}
    for name in ("k", "d", "on", "also"):
        if m.get(name) != start.get(name) and b is not None:
            out[name] = m.get(name)
    if m["k"] == "table" and t["k"] == "table":
        rows = _merge_rows(start.get("rows") or [], m["rows"], t["rows"]) if start["k"] == "table" else None
        if rows is None and m["rows"] != t["rows"]:
            return [tidy(out), {**m, "id": new_id(), "also": who, "of": t["id"]}]
        return [tidy({**out, "rows": rows or t["rows"]})]
    if "table" in (m["k"], t["k"]) or "hr" in (m["k"], t["k"]):
        return [t] if text_of(m) == text_of(start) else [t, {**m, "id": new_id(), "also": who, "of": t["id"]}]
    text, second = merge_text(start.get("t", ""), m.get("t", ""), t.get("t", ""), raw=out["k"] == "code")
    first = tidy({**out, "t": text})
    return [first] if second is None else [first, tidy({**out, "id": new_id(), "t": second, "also": who, "of": t["id"]})]


def _splits(base: dict[str, Block], side: list[Block], other: dict[str, Block]) -> dict[str, tuple[Block, Block]]:
    """Blocks this side cut in two with Enter while the other side changed them."""
    out = {}
    for a, n in zip(side, side[1:], strict=False):
        b, o = base.get(a["id"]), other.get(a["id"])
        if b is None or o is None or n["id"] in base or n["id"] in other or not ("t" in a and "t" in n and "t" in b and "t" in o):
            continue
        tail = n["t"].strip()
        if tail and o["t"] != b["t"] and b["t"].rstrip().endswith(tail) and not a["t"].rstrip().endswith(tail):
            out[a["id"]] = (a, n)
    return out


def merge(base: list[Block], mine: list[Block], theirs: list[Block], who: str = "") -> tuple[list[Block], list[dict[str, str]]]:
    """``theirs`` is what is kept now. Gives the new doc and the clashes, as {id, also}."""
    if mine == theirs or mine == base:
        return theirs, []
    if theirs == base:
        return mine, []
    B, M, T = ({b["id"]: b for b in side} for side in (base, mine, theirs))
    made: dict[str, list[Block]] = {}
    clashes = []
    for side, other, flip in ((mine, T, False), (theirs, M, True)):
        for rid, (a, n) in _splits(B, side, other).items():
            if rid in made or n["id"] in made:
                continue
            whole = a["t"] + _SPLIT + n["t"]
            texts = (B[rid]["t"], other[rid]["t"], whole) if flip else (B[rid]["t"], whole, other[rid]["t"])
            text, second = merge_text(*texts)
            if second is None and text.count(_SPLIT) == 1:
                x, y = text.split(_SPLIT)
                made[rid], made[n["id"]] = [{**a, "t": x}], [{**n, "t": y}]
    for rid in dict.fromkeys([*M, *T]):
        b, m, t = B.get(rid), M.get(rid), T.get(rid)
        if rid in made:
            continue
        if m and t:
            made[rid] = _merge_block(b, m, t, who)
            if len(made[rid]) > 1:
                clashes.append({"id": rid, "also": made[rid][1]["id"]})
        elif m:  # new here, or taken out over there: a change is worth more than a delete
            made[rid] = [m] if b is None or m != b else []
        elif t:
            made[rid] = [t] if b is None or t != b else []
    # the order: theirs, unless only I moved something
    both = [i for i in B if i in M and i in T]
    known = set(both)
    moved = [i for i in M if i in known] != both and [i for i in T if i in known] == both
    lead, follow = (mine, theirs) if moved else (theirs, mine)
    order = [b["id"] for b in lead if made[b["id"]]]
    have = set(order)
    fresh = {b["id"] for b in lead if b["id"] not in B}
    before = None
    for one in follow:
        rid = one["id"]
        if rid not in have and made[rid]:
            at = order.index(before) + 1 if before is not None else 0
            while at < len(order) and order[at] in fresh and rid not in B:
                at += 1
            order.insert(at, rid)
            have.add(rid)
        if rid in have:
            before = rid
    return [b for rid in order for b in made[rid]], clashes


def words_of(blocks: Iterable[Mapping[str, Any]]) -> list[str]:
    return re.findall(r"\w+", " ".join(text_of(b) for b in blocks))
