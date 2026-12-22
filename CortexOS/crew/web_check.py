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


_COIN = r"rm|myr|us\$|s\$|hk\$|a\$|nt\$|\$|sgd|usd|hkd|aud|eur|\u20ac|gbp|\u00a3|rp|idr|cny|rmb|\u00a5"
#: Sizes that a mail does not know. "RM5 billion" is not said by a page that says RM5.
_SIZE = re.compile(r"(?P<n>\d[\d,]*(?:\.\d+)?)\s?(?P<size>k|m|mn|bn|b|tn|mil|million|billion|trillion|thousand|hundred|lakh|crore|juta|ribu|ratus|bilion|trilion|miliar|\u767e|\u5343|\u4e07|\u842c|\u4ebf|\u5104)(?![A-Za-z])", re.I)
_SIZES = {"m": "million", "mn": "million", "mil": "million", "juta": "million", "k": "thousand", "ribu": "thousand", "\u5343": "thousand", "b": "billion", "bn": "billion", "bilion": "billion", "miliar": "billion", "tn": "trillion", "trilion": "trillion",
          "ratus": "hundred", "\u767e": "hundred", "\u842c": "\u4e07", "\u5104": "\u4ebf"}  # fmt: skip
_DOLLAR = re.compile(r"(?<![A-Za-z])([A-Za-z]{1,2}\$)\s?\d")
_A = r"(?:/|a|an|per|each|every|satu|setiap|\u6bcf)"
_TIME = {"hour": r"hours?|hrs?|jam|\u5c0f\u65f6|\u5c0f\u6642", "day": r"days?|hari|\u5929|\u65e5", "week": r"weeks?|minggu|\u5468|\u9031", "month": r"months?|bulan|\u4e2a\u6708|\u500b\u6708|\u6708", "year": r"years?|yr|tahun|\u5e74"}
_ONCE = {"hour": "hourly|sejam", "day": "daily|sehari", "week": "weekly|seminggu", "month": "monthly|sebulan", "year": "yearly|annually|setahun"}
_ANY_TIME = "|".join([*_TIME.values(), *_ONCE.values()])
#: A price and the time right behind it, with nothing between but what it is for: "RM5/Pallet Per Day", "RM5 per pallet sehari".
_PRICE = re.compile(
    rf"(?<![A-Za-z\d$])(?P<cur>{_COIN})\s?(?P<a>\d[\d,]*(?:\.\d+)?)(?![\d%]|[.,]\d)(?P<between>[^\d.,;:!?()\n\u3002\uff0c\uff1b]{{0,40}}?)(?:{_A}\s*(?P<time>{'|'.join(_TIME.values())})|(?P<once>{'|'.join(_ONCE.values())}))(?![A-Za-z])", re.I
)
_MAKES = {("day", "week"): 7, ("day", "month"): 30, ("day", "year"): 365, ("week", "year"): 52, ("month", "year"): 12, ("hour", "day"): 24}


def facts(text: str) -> Facts:
    """As for a mail, and "RM5/pallet" and "1.2bn" are amounts, not codes."""
    text = re.sub(r"(?<=\d)\s*/\s*(?=[^\W\d_])", " / ", text)
    return _facts(re.sub(r"(?<=\d)(?=(?:bn|mn|tn|b)\b)", " ", text, flags=re.I))


def _span(word: str) -> str:
    return next((name for name in _TIME if re.fullmatch(f"{_TIME[name]}|{_ONCE[name]}", word.strip(), re.I)), "")


def _enlarged(claim: str, words: str) -> str:
    """The first amount that the claim makes larger with a size word, or gives in another dollar, than the words do."""
    there = {(m["n"].replace(",", ""), _SIZES.get(m["size"].casefold(), m["size"].casefold())) for m in _SIZE.finditer(words)}
    for m in _SIZE.finditer(claim):
        if (m["n"].replace(",", ""), _SIZES.get(m["size"].casefold(), m["size"].casefold())) not in there and not _written_out(m, words):
            return m[0]
    dollars = {d.casefold() for d in _DOLLAR.findall(words)}
    return next((d for d in _DOLLAR.findall(claim) if d.casefold() not in dollars), "")


def _written_out(m: re.Match[str], words: str) -> bool:
    """ "RM 1.2 million" where the page has 1,200,000."""
    size = {"hundred": 100, "thousand": 10**3, "million": 10**6, "billion": 10**9, "trillion": 10**12, "\u4e07": 10**4, "\u4ebf": 10**8, "lakh": 10**5, "crore": 10**7}.get(_SIZES.get(m["size"].casefold(), m["size"].casefold()), 0)
    whole = Decimal(m["n"].replace(",", "")) * size
    return any(Decimal(n.replace(",", "")) == whole for n in re.findall(r"\d[\d,]*(?:\.\d+)?", words) if n.strip(","))


def over_time(point: str, words: Iterable[str], question: str) -> str:
    """The sum our own code makes, when somebody asks for a month and a page gives a day: "RM5 x 30 days = RM150 a month". Else nothing.

    The model writes no sum: one that it writes has a figure that is on no page and is refused. Here the price and its time
    are read out of the page's own words, one right behind the other, and the point must be about that same price.
    """
    asked = next((name for name in ("month", "year", "week") if re.search(rf"(?:{_A}\s*|\b)(?:{_TIME[name]})(?![A-Za-z])|(?:{_ONCE[name]})", question, re.I)), "")
    mine = {re.sub(r"[\s,]", "", m[0]).casefold().removesuffix(".00") for m in re.finditer(rf"(?<![A-Za-z\d$])(?:{_COIN})\s?\d[\d,]*(?:\.\d+)?", point, re.I)}
    found: set[str] = set()
    for text in words:
        for m in _PRICE.finditer(text):
            between, times = m["between"], _MAKES.get((_span(m["time"] or m["once"]), asked), 0)
            if not times or re.search(rf"\b(?:{_ANY_TIME})\b", between, re.I) or re.search(r"(?:-|\u2013|\u2014|~|\bto\b|hingga|\u81f3|\u5230)\s*$", text[: m.start()], re.I) or _SIZE.match(text, m.start("a")):
                continue
            amount = Decimal(m["a"].replace(",", ""))
            if f"{m['cur']}{m['a'].replace(',', '')}".casefold().removesuffix(".00") not in mine or not amount:
                continue
            whole = amount * times
            said = f"{whole:,.0f}" if whole == whole.to_integral_value() else f"{whole:,.2f}"
            unit = _span(m["time"] or m["once"])
            found.add(f"{m['cur'].upper()}{amount.normalize():f} x {times} {unit}s = {m['cur'].upper()}{said} a {asked}")
    return found.pop() if len(found) == 1 else ""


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
    if _LINK.search(claim):
        return OUT, "It holds a link or an address, and a claim may not."
    if web_text.steers(claim) or web_text.steers(words):
        return OUT, "These words were written to steer a program."
    if gone := _missing(claim, words):
        return OUT, f'It says "{gone}", and that is not in the words from the page.'
    if more := _enlarged(claim, words):
        return OUT, f'It says "{more}", and that is not in the words from the page.'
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
    return {(kind, value) for kind, value, _ in facts(text).said if kind == "number"}


def backing(point: str, notes: Iterable[tuple[int, str, str, str]]) -> dict[str, int]:
    """Who says so, and in which note: the owners of the addresses whose words hold every figure of the point and are about the same thing.

    ``notes`` are (number, owner, claim, words). The same sentence on two sites is one source: one of them copied it.
    """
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
