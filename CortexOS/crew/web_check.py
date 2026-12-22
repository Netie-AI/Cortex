"""The check of a claim against the words it came from. Code only: no model is asked if a model was right.

``note(claim, words, page)`` says ``ok``, ``unsure`` or ``out``, with one sentence. ``out``: the words are not on the page, or
the claim has a figure, a date or a link that is not in the words. ``unsure``: the words are there and every figure fits, and
still the claim may say something else (a "not" more or less, up for down, another unit, hardly a word in common).

What it cannot see: a claim with the right words and figures that joins them wrongly. So the report shows the words.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from decimal import Decimal

from CortexOS.crew import web_text
from CortexOS.crew.mail_draft import Facts, _has
from CortexOS.crew.mail_draft import facts as _facts

OK, UNSURE, OUT = "ok", "unsure", "out"
SHORTEST, LONGEST = 8, 700

_NOT = re.compile(
    r"\b(?:not|no|never|none|nobody|nothing|neither|nor|without|cannot|\w+n't|tidak|tak|tiada|bukan|belum|tanpa|jangan|nicht|kein\w*|pas|sans)\b|[\u4e0d\u6ca1\u6c92\u672a\u65e0\u7121\u975e\u522b]",
    re.I,
)
_UP = re.compile(r"\b(?:rose|rise|rises|rising|grew|grow|grows|growth|increas\w*|gain\w*|climb\w*|jump\w*|higher|up|naik|meningkat|bertambah)\b|[\u589e\u6da8\u6f32\u5347]", re.I)
_DOWN = re.compile(r"\b(?:fell|fall|falls|falling|drop\w*|declin\w*|decreas\w*|shr[aiu]nk\w*|lower|down|cut|cuts|turun|menurun|berkurang)\b|[\u51cf\u8dcc\u964d]", re.I)
_MONEY = {
    "dollar": r"dollar|\$|usd|sgd", "ringgit": r"ringgit|\brm|myr", "euro": r"euro?|\u20ac", "pound": r"pound|\u00a3|gbp", "yuan": r"yuan|rmb|cny|\u00a5|\u5143", "yen": r"yen|jpy|\u00a5|\u5186",
    "rupiah": r"rupiah|\brp|idr", "baht": r"baht|thb", "won": r"\bwon\b|krw",
}  # fmt: skip
_UNITS = ("percent %", "km kilomet", "mile", "metre meter m", "cm centimet", "mm millimet", "kg kilogram kilo", "tonne ton", "litre liter l", "hour hr", "minute min", "second", "day", "week", "month", "year yr", "kw kilowatt", "mw megawatt",
          "people person visitor", "degree")  # fmt: skip
_LINK = re.compile(r"https?://|www\.|\b[\w.+-]+@[\w-]+\.[\w.]+", re.I)
_CJK = re.compile("[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_SMALL = frozenset(
    "every everyone everybody everything anyone somebody someone something people very much many the and for with that this from are was were has have had its their they been will would can could may about into over than then more most some such also when where which while who whose what how "
    "yang dan untuk dengan dari pada ini itu adalah akan telah oleh ialah dalam kepada lebih".split()
)


_SUM = re.compile(
    r"(?P<cur>rm|myr|s?\$|sgd|usd|us\$|eur|\u20ac|gbp|\u00a3|rp|cny|\u00a5)?\s?(?P<a>\d[\d,]*(?:\.\d+)?)\s*[x\u00d7*]\s*(?P<b>\d{1,4})(?:\s*(?:days?|weeks?|months?|hours?|hari|minggu|bulan|jam|\u5929|\u5468|\u4e2a\u6708|\u500b\u6708))?"
    r"\s*=\s*(?P<cur2>rm|myr|s?\$|sgd|usd|us\$|eur|\u20ac|gbp|\u00a3|rp|cny|\u00a5)?\s?(?P<c>\d[\d,]*(?:\.\d+)?)",
    re.I,
)
_TIMES = frozenset({7, 12, 24, 30, 31, 52, 365})  # days, weeks, months and hours: what turns a price for a day into one for a month


def facts(text: str) -> Facts:
    """As for a mail, and "RM5/pallet" is an amount, not a code."""
    return _facts(re.sub(r"(?<=\d)\s*/\s*(?=[^\W\d_])", " / ", text))


def without_sums(text: str) -> str:
    """The text without what a shown sum gives: of "about RM150 a month (RM5 x 30 days = RM150)" only the RM5 is left to look for on the page.

    Only a sum that is right, from one amount to the same amount for another stretch of time. A wrong one stays and is refused as a figure that is nowhere.
    """
    made: set[str] = set()

    def one(m: re.Match[str]) -> str:
        a, b, c = (Decimal(m[k].replace(",", "")) for k in "abc")
        same = not m["cur2"] or not m["cur"] or m["cur"].casefold() == m["cur2"].casefold()
        if int(b) not in _TIMES or a * b != c or not same:
            return m[0]
        made.add(m["c"])
        return f"{m['cur'] or ''}{m['a']}"

    left = _SUM.sub(one, text)
    for c in made:
        left = re.sub(rf"(?:(?:rm|myr|s?\$|sgd|usd|us\$|eur|\u20ac|gbp|\u00a3|rp|cny|\u00a5)\s?)?(?<![\d.,]){re.escape(c)}(?![\d]|[.,]\d)", "", left, flags=re.I)
    return left


def content(text: str) -> set[str]:
    """The words that carry a meaning, by their first letters, so "opened" and "opening" are the same. Chinese in pairs."""
    low = text.casefold()
    out = {w[:5] for w in re.findall(r"[^\W\d_]{3,}", low) if w not in _SMALL and not _CJK.search(w)}
    for run in re.findall("[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]+", low):
        out |= {run[i : i + 2] for i in range(len(run) - 1)} or {run}
    return out


def _missing(claim: str, words: str) -> str:
    """The first figure, date or time in the claim that is not in the words."""
    there = facts(words)
    for kind, value, said in facts(claim).said:
        if said.isalpha() and re.search(rf"\d\s?{re.escape(said)}", claim):
            continue  # the "thousand" of "412 thousand", which is in the figure already
        if not _has(kind, value, there):
            return said
        if kind == "number" and value[1] - {"%"} and not there.numbers.get(value[0], set()) - {"", "%"}:
            return said  # the figure is there, the currency was added
    return ""


def fits(claim: str, words: str) -> tuple[str, str]:
    """Whether the claim says no more than the words."""
    claim = without_sums(claim)
    if _LINK.search(claim):
        return OUT, "It holds a link or an address, and a claim may not."
    if web_text.steers(claim) or web_text.steers(words):
        return OUT, "These words were written to steer a program."
    if gone := _missing(claim, words):
        return OUT, f'It says "{gone}", and that is not in the words from the page.'
    for name, signs in _MONEY.items():
        if re.search(rf"\b{name}s?\b", claim, re.I) and not re.search(signs, words, re.I):
            return OUT, f"It says {name}, and the words from the page do not."
    for unit in _UNITS:
        names = "|".join(re.escape(u) for u in unit.split())
        said = re.search(rf"\d\s*(?:{names})\w{{0,6}}(?!\w)", claim, re.I)
        if said and not re.search(rf"(?:^|[\W\d])(?:{names})", words, re.I) and re.search(r"\d", words) and not _CJK.search(words):
            return UNSURE, "It gives a unit that is not in the words from the page."
    if len(_NOT.findall(claim)) % 2 != len(_NOT.findall(words)) % 2 and bool(_NOT.search(claim)) != bool(_NOT.search(words)):
        return UNSURE, 'There is a "not" in one of the two and not in the other.'
    up, down = bool(_UP.search(claim)), bool(_DOWN.search(claim))
    if up != down and bool(_UP.search(words)) != bool(_DOWN.search(words)) and up != bool(_UP.search(words)):
        return UNSURE, "One says up and the other says down."
    mine, theirs = content(claim), content(words)
    same_letters = bool(_CJK.search(claim)) == bool(_CJK.search(words))
    if same_letters and mine and len(mine & theirs) * 3 < len(mine):
        return UNSURE, "It has hardly a word in common with the page."
    return OK, "" if same_letters else "The page is in another language, so only the figures were compared."


def note(claim: str, words: str, page: str) -> tuple[str, str]:
    claim, words = claim.strip(), words.strip()
    bare = re.sub(r"\W", "", words)
    if not claim or len(bare) < (4 if _CJK.search(words) else SHORTEST):
        return OUT, "It came without words from the page."
    if len(words) > LONGEST:
        return OUT, "It points at a whole piece of the page, not at the words that say it."
    if web_text.find(page, words) is None:
        return OUT, "These words are not on the page."
    return fits(claim, words)


def figures(text: str) -> set[tuple[str, object]]:
    """Amounts, counts and percentages. A date is no figure that needs a second source."""
    return {(kind, value) for kind, value, _ in facts(without_sums(text)).said if kind == "number"}


def backing(point: str, notes: Iterable[tuple[int, str, str, str]]) -> dict[str, int]:
    """Who says so, and in which note: the owners of the addresses whose words hold every figure of the point and are about the same thing.

    ``notes`` are (number, owner, claim, words). The same sentence on two sites is one source: one of them copied it.
    """
    point = without_sums(point)
    want, about = facts(point).said, content(point)
    seen: set[str] = set()
    out: dict[str, int] = {}
    for number, owner, claim, words in notes:
        there = facts(words)
        if not all(_has(kind, value, there) for kind, value, _ in want if kind == "number"):
            continue
        if len(about & (content(words) | content(claim))) < min(2, len(about)):
            continue
        plain = re.sub(r"\W+", "", words.casefold())
        if plain in seen:
            continue
        seen.add(plain)
        out.setdefault(owner, number)
    return out
