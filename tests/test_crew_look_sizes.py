"""The look of Crew has six text sizes and three weights, and it says so in its CSS (crew issue #9).

Reads every stylesheet that app.html loads (a new one is covered without a line here) and fails on a font size or
weight outside the list. Sizes: 12, 13, 14, 15, 20 and 28 px, or a --s-* token whose value is one of them. Two
exceptions with a reason: a field is 16 px so a phone does not zoom into it, and the tab labels of the phone menu
are 11 px. A drawing that scales with its frame (a cq unit: the miniature of a film frame or a page) is a picture,
not text of the app. What is only printed is not on a screen. No browser needed.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

UI = Path(__file__).resolve().parents[1] / "CortexOS" / "crew" / "ui"
SIZES = {12, 13, 14, 15, 20, 28}
WEIGHTS = {"400", "500", "600", "normal", "inherit"}
FIELD = re.compile(r"\b(input|textarea|select)\b|\.input\b|\[contenteditable")
_SIZE = re.compile(r"^(?:\d*\.?\d+(?:px|pt|em|rem|%)|0|var\(--s-[a-z]+(?:,[^)]*)?\)|inherit|x?x-small|small|medium|large|x?x-large|smaller|larger|(?:calc|clamp|max|min)\(.*\)|\S*cq[wih]\S*)$")


def sheets() -> list[str]:
    return re.findall(r'<link rel="stylesheet" href="/([\w-]+\.css)" />', (UI / "app.html").read_text(encoding="utf-8"))


def declarations(css: str) -> Iterator[tuple[tuple[str, ...], str, str]]:
    """(the selector and the at-rules it is inside, innermost last; property; value) for each declaration."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    stack: list[str] = []
    start = 0
    for at, ch in enumerate(css):
        if ch == "{":
            stack.append(" ".join(css[start:at].split()))
            start = at + 1
        elif ch in ";}":
            part = css[start:at].strip()
            if ":" in part and stack and not stack[-1].startswith("@media") and not stack[-1].startswith("@supports"):
                prop, _, value = part.partition(":")
                yield tuple(stack), prop.strip().lower(), " ".join(value.replace("!important", "").split())
            if ch == "}" and stack:
                stack.pop()
            start = at + 1


def shorthand(value: str) -> tuple[str | None, str | None]:
    """(weight, size) of a ``font:`` shorthand; (None, None) for a keyword such as inherit."""
    value = re.sub(r"\([^()]*\)", lambda m: m[0].replace(" ", ""), value)
    head = re.split(r'\s(?=["\w-]*(?:var\(--sans|var\(--show|ui-monospace|monospace|system-ui|sans-serif|serif|"))', value, maxsplit=1)[0]
    words = head.replace("/", " / ").split()
    if "/" in words:
        words = words[: words.index("/")]
    if not words:
        return None, None
    weight = next((w for w in words[:-1] if re.fullmatch(r"\d{3}|bold|bolder|lighter|normal", w)), None)
    return weight, words[-1]


def size_wrong(where: tuple[str, ...], size: str, tokens: dict[str, str]) -> str | None:
    if any(w.startswith("@media print") for w in where):
        return None
    if not _SIZE.match(size):
        return f"cannot read {size!r}"
    if "cq" in size or size in {"inherit", "0"}:
        return None
    token = re.fullmatch(r"var\((--s-[a-z]+)(?:,[^)]*)?\)", size)
    if token:
        return None if token[1] in tokens else f"{token[1]} is not a size token"
    got = re.fullmatch(r"(\d*\.?\d+)px", size)
    if not got:
        return f"{size} is not in px"
    px = float(got[1])
    if px in SIZES:
        return None
    phone = any(w.startswith("@media") and "max-width" in w for w in where)
    if px == 16 and FIELD.search(where[-1]):
        return None
    if px == 11 and phone and ".rail" in where[-1]:
        return None
    return f"{size} is not one of {sorted(SIZES)}"


def wrong_sizes(css: str, tokens: dict[str, str]) -> list[str]:
    out = []
    for where, prop, value in declarations(css):
        size = value if prop == "font-size" else shorthand(value)[1] if prop == "font" else None
        if size is not None and (why := size_wrong(where, size, tokens)):
            out.append(f"{where[-1][:70]} {{ {prop}: {value} }}: {why}")
    return out


def wrong_weights(css: str) -> list[str]:
    out = []
    for where, prop, value in declarations(css):
        weight = value if prop == "font-weight" else shorthand(value)[0] if prop == "font" else None
        if weight is not None and weight not in WEIGHTS and not any(w.startswith(("@media print", "@font-face")) for w in where):
            out.append(f"{where[-1][:70]} {{ {prop}: {value} }}")
    return out


def size_tokens() -> dict[str, str]:
    look = (UI / "look.css").read_text(encoding="utf-8")
    root = look[look.index(":root {") : look.index("\n}", look.index(":root {"))]
    return dict(re.findall(r"(--s-[a-z]+): ([^;]+);", root))


def test_the_size_tokens_are_the_six_sizes() -> None:
    tokens = size_tokens()
    assert set(tokens) == {"--s-table", "--s-body", "--s-talk", "--s-section", "--s-page", "--s-hero"}, tokens
    assert {int(v.removesuffix("px")) for v in tokens.values()} <= SIZES, tokens


def test_every_text_size_is_one_of_the_six() -> None:
    tokens = size_tokens()
    assert len(sheets()) > 20, "app.html loads its stylesheets as <link rel=stylesheet>"
    wrong = {name: got for name in sheets() if (got := wrong_sizes((UI / name).read_text(encoding="utf-8"), tokens))}
    assert not wrong, wrong


def test_three_weights() -> None:
    wrong = {name: got for name in sheets() if (got := wrong_weights((UI / name).read_text(encoding="utf-8")))}
    assert not wrong, wrong


def test_the_check_can_fail() -> None:
    """A 17px rule, a 10.8px rule and a 700 weight are caught, wherever they are written; the exceptions hold."""
    tokens = size_tokens()
    assert wrong_sizes(".x { color: red; font-size: 17px; }", tokens)
    assert wrong_sizes("@media (max-width: 760px) { .a b { font: 600 10.8px/1 var(--sans); } }", tokens)
    assert wrong_sizes(".a { font-size: .92em; }", tokens) and wrong_sizes(".a { font-size: var(--s-huge); }", tokens)
    assert wrong_sizes(".a { font-size: 16px; }", tokens), "16 is for a field only"
    assert not wrong_sizes("@media (max-width: 760px) { .ms-write textarea { font-size: 16px; } .rail a { font-size: 11px; } }", tokens)
    assert not wrong_sizes("@media print { .doc { font-size: 11pt; } } .film b { font-size: 4.6cqw; } .a { font: 500 var(--s-table)/1.4 var(--sans); }", tokens)
    assert wrong_weights(".a { font-weight: 700; } .b { font: 650 13px/1 var(--sans); }") == [".a { font-weight: 700 }", ".b { font: 650 13px/1 var(--sans) }"]
    assert not wrong_weights(".a { font-weight: 500; } .b { font: 600 20px/1.2 var(--show); } .c { font: inherit; }")
