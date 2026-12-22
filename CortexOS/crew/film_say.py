"""English words to the sounds the voice reads (the phone letters of Kokoro).

A dictionary does most of it: ``us_gold`` and its three sisters from misaki 0.9.4 (Apache-2.0), read as data.
No code of misaki is used, and none of the GPL programs that are often put here (espeak-ng, phonemizer).
Numbers, money, dates and short forms are turned into words first. A word that is in no list is built from a
known one ("orders", "bookshelf"), spelled out when it is short capitals, and else read letter by letter by the
plain rules at the end. Those last ones are guesses, so they are named: a person can write how to say them.

``sayable`` keeps which sounds belong to which word on the screen, so the words can be timed afterwards.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

#: The tables below are written with plain letters. ``P`` turns them into the phone letters of the dictionaries.
_PHONE = str.maketrans("a&c@e3yU^gNrRSZJCTD01',:", "\u0251\u00e6\u0254\u0259\u025b\u025c\u026a\u028a\u028c\u0261\u014b\u0279\u027e\u0283\u0292\u02a4\u02a7\u03b8\u00f0\u1d4a\u1d7b\u02c8\u02cc\u02d0")


def P(text: str) -> str:  # noqa: N802 - it stands a hundred times in the tables
    return text.translate(_PHONE)


VOWELS = set(P("AIOQWYiou&c@e3yU^10") + P("a") + "a\u0252")
#: Pauses. Everything else that is not a letter or a figure is not said.
STOPS = {".": ".", ",": ",", "?": "?", "!": "!", ";": ";", ":": ":"}

_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_ORDER = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}
_MONEY = {
    "RM": "ringgit", "MYR": "ringgit", "S$": "Singapore dollars", "SGD": "Singapore dollars", "US$": "US dollars", "USD": "US dollars", "$": "dollars",
    "EUR": "euros", "GBP": "pounds", "\u20ac": "euros", "\u00a3": "pounds", "IDR": "rupiah", "THB": "baht", "CNY": "yuan", "HKD": "Hong Kong dollars", "AUD": "Australian dollars", "JPY": "yen",
}  # fmt: skip
_SHORT = {
    "&": "and", "+": "plus", "=": "is", "vs": "versus", "vs.": "versus", "no.": "number", "bhd": "berhad", "sdn": "sendirian", "ltd": "limited", "pte": "private", "co.": "company", "inc": "incorporated",
    "mr.": "mister", "mrs.": "missis", "dr.": "doctor", "etc": "et cetera", "etc.": "et cetera", "e.g.": "for example", "i.e.": "that is", "km": "kilometres", "kg": "kilos", "am": "am", "pm": "p m",
}  # fmt: skip
_MONTHS = "january february march april may june july august september october november december jan feb mar apr jun jul aug sep sept oct nov dec".split()
_BIG = {"thousand", "million", "billion", "k", "m", "bn"}
_NUMBER = r"\d[\d,]*(?:\.\d+)?"
_CODE = r"(?:RM|S\$|US\$|\$|\u20ac|\u00a3|(?:MYR|SGD|USD|EUR|GBP|IDR|THB|CNY|HKD|AUD|JPY)(?![A-Za-z]))"
#: One word on the screen. An amount stays with its currency, and with "million" when that follows.
PIECES = re.compile(rf"{_CODE}[ \u00a0]?-?{_NUMBER}(?:[ \u00a0](?:thousand|million|billion)\b)?\S*|\S+")


def whole(n: int, british: bool = False) -> str:
    """A whole number in words."""
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + (f" {_ONES[n % 10]}" if n % 10 else "")
    if n < 1000:
        rest = n % 100
        return f"{_ONES[n // 100]} hundred" + (f"{' and' if british else ''} {whole(rest)}" if rest else "")
    for size, name in ((10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (1000, "thousand")):
        if n >= size:
            rest = n % size
            link = " and" if british and 0 < rest < 100 else ""
            return f"{whole(n // size, british)} {name}" + (f"{link} {whole(rest, british)}" if rest else "")
    return str(n)


def figure(text: str, british: bool = False) -> str:
    """"1,204.50" in words. Figures after the point are read one by one."""
    left, _, right = text.replace(",", "").partition(".")
    if len(left) > 15:
        return " ".join(_ONES[int(c)] for c in left)
    said = " ".join(_ONES[int(c)] for c in left) if len(left) > 1 and left[0] == "0" else whole(int(left), british)
    return said + (" point " + " ".join(_ONES[int(c)] for c in right) if right.strip("0") else "")


def _year(text: str) -> str:
    n = int(text)
    if n % 1000 < 10:
        return whole(n)
    return f"{whole(n // 100)} " + (whole(n % 100) if n % 100 >= 10 else "hundred" if n % 100 == 0 else f"oh {_ONES[n % 100]}")


def _spoken(token: str, before: str, british: bool) -> str:
    """A token as words only. ``before`` is the token before it: "in 2026" is a year, "2026 orders" is not."""
    low = token.lower()
    if low in _SHORT:
        return _SHORT[low]
    if m := re.fullmatch(rf"({_CODE})\s?(-?)({_NUMBER})(?:\s?(thousand|million|billion|k|m|bn))?", token, re.I if token[:2].lower() == "rm" else 0):
        size = {"k": "thousand", "m": "million", "bn": "billion"}.get((m[4] or "").lower(), m[4] or "")
        cents = re.search(r"\.(\d\d)$", m[3])
        name = _MONEY[m[1].upper()]
        if cents and not size and m[1].upper() in {"RM", "MYR", "S$", "SGD", "$", "US$", "USD", "AUD"} and int(cents[1]):
            return f"{'minus ' if m[2] else ''}{figure(m[3][:-3], british)} {name} and {whole(int(cents[1]))} {'sen' if name == 'ringgit' else 'cents'}"
        return " ".join(p for p in ("minus" if m[2] else "", figure(m[3], british), size, name) if p)
    if m := re.fullmatch(rf"([+-]?)({_NUMBER})\s?(%|x|k|m|bn|km|kg|am|pm)?", token, re.I):
        sign = {"-": "minus ", "+": "plus "}.get(m[1], "")
        unit = {"%": " percent", "x": " times", "k": " thousand", "m": " million", "bn": " billion", "km": " kilometres", "kg": " kilos", "am": " a m", "pm": " p m"}.get((m[3] or "").lower(), "")
        plain = m[2]
        if not m[1] and not m[3] and re.fullmatch(r"(?:19|20)\d\d", plain) and re.sub(r"\W", "", before.lower()) in {*_MONTHS, "in", "since", "by", "until", "from", "of", "year", "before", "after"}:
            return _year(plain)
        return sign + figure(plain, british) + unit
    if m := re.fullmatch(r"(\d{1,3})(?:st|nd|rd|th)", low):
        parts = whole(int(m[1]), british).split()
        last = parts[-1]
        parts[-1] = _ORDER.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th")
        return " ".join(parts)
    if m := re.fullmatch(r"(\d{1,2})[:.](\d\d)(am|pm)?", low):
        tail = f" {m[3][0]} m" if m[3] else ""
        return whole(int(m[1])) + (" " + (whole(int(m[2])) if m[2][0] != "0" else f"oh {_ONES[int(m[2][1])]}") if int(m[2]) else "" if tail else " o clock") + tail
    return token


# -- a word to its sounds --------------------------------------------------------


class Words:
    """The dictionaries of one accent."""

    def __init__(self, lists: list[Mapping[str, Any]], british: bool) -> None:
        self.lists, self.british = lists, british

    def _held(self, word: str) -> str:
        for one in self.lists:
            found = one.get(word)
            if isinstance(found, Mapping):
                found = found.get("DEFAULT")
            if found:
                return str(found)
        return ""

    def known(self, word: str) -> str:
        """From the lists, or built from a word that is in them. Empty when neither gives it."""
        low = word.lower().replace("\u2019", "'")
        if low in _HERE:
            return _HERE[low].replace(P("ar"), P("a:")).replace(P("@r"), P("@")).replace(P("cr"), P("c:")).replace("O", "Q") if self.british else _HERE[low]
        exact = low if len(word) > 1 and word.isupper() else word.replace("\u2019", "'")
        if found := self._held(exact) or self._held(low):
            return found
        for end in ("'s", "s'", "es", "s"):
            if low.endswith(end) and len(low) > len(end) + 1:
                stems = [low[: -len(end)], low[:-1] if end == "es" else ""]
                if end == "es" and low.endswith("ies"):
                    stems.append(low[:-3] + "y")
                for stem in filter(None, stems):
                    if base := self._held(stem):
                        return base + (P("1z") if base[-1] in P("szSZCJ") else "s" if base[-1] in P("ptkfT") else "z")
        for end, sound in (("ed", ""), ("ing", P("yN")), ("ly", "li"), ("er", P("@") if self.british else P("@r"))):
            if not low.endswith(end) or len(low) < len(end) + 3:
                continue
            stem = low[: -len(end)]
            for try_ in (stem, stem + "e", stem[:-1] if stem[-1:] == stem[-2:-1] else "", stem[:-1] + "y" if stem.endswith("i") else ""):
                if try_ and (base := self._held(try_)):
                    return base + (sound or (P("1d") if base[-1] in "td" else "t" if base[-1] in P("pkfsSCT") else "d"))
        for cut in range(len(low) - 4, 2, -1):
            first, second = self._held(low[:cut]), self._held(low[cut:])
            if first and second:
                return first + second.replace(P("'"), P(","))
        return ""

    def letters(self, word: str) -> str:
        names = [self._held(c.upper()) for c in word if c.isalpha()]
        return "".join(n.replace(P("'"), P(",")) for n in names[:-1]) + (names[-1] if names else "")

    def one(self, word: str) -> tuple[str, bool]:
        """(sounds, whether they are a guess)."""
        if found := self.known(word):
            return found, False
        plain = re.sub(r"[^A-Za-z]", "", word)
        if not plain:
            return "", False
        if (plain.isupper() and len(plain) <= 5) or not re.search(r"[aeiouy]", plain, re.I):
            return self.letters(plain), False
        if len(parts := re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", plain)) > 1:  # "WhatsApp"
            made = [self.one(p) for p in parts]
            return "".join(s for s, _ in made), any(g for _, g in made)
        return guess(plain, self.british), True


@lru_cache(maxsize=2)
def words(folder: Path, british: bool) -> Words:
    side = "gb" if british else "us"
    return Words([json.loads((folder / f"{side}_{kind}.json").read_text(encoding="utf-8")) for kind in ("gold", "silver")], british)


#: Places and words of this region that English lists do not have, or have as something else.
_HERE = {
    "kuala": P("kw'al@"), "lumpur": P("l'UmpUr"), "petaling": P("p@t'alyN"), "jaya": P("J'Ij@"), "selangor": P("s@l'aNcr"), "johor": P("J@h'cr"), "bahru": P("b'aru"), "melaka": P("m@l'ak@"), "ipoh": P("'ipO"), "klang": P("kl'&N"), "subang": P("s'ubaN"),
    "sabah": P("s'ab@"), "sarawak": P("s@r'aw@k"), "kuching": P("k'uCyN"), "cyberjaya": P("s'Ib@rJ'Ij@"), "putrajaya": P("p,utr@J'Ij@"), "jalan": P("J'alan"), "taman": P("t'aman"), "berhad": P("b@rh'ad"), "sendirian": P("s,endyr'i@n"), "sen": P("s'en"), "raya": P("r'Ij@"),
    "serangoon": P("s'er@Ng,un"), "changi": P("C'aNi"), "jurong": P("J'UraN"), "netie": P("n'eti"),
}  # fmt: skip

#: Letters to sounds for names that are in no list. Vowels are the plain ones of Malay, Spanish or Italian,
#: which is right for most names of places and people here and never far off.
_LETTERS = [
    ("tion", P("S@n")), ("eigh", "A"), ("sch", P("S")), ("tch", P("C")), ("dge", P("J")), ("ngg", P("Ng")), ("ch", P("C")), ("sh", P("S")), ("th", P("T")), ("ph", "f"), ("ck", "k"), ("qu", "kw"), ("ng", P("N")), ("ny", "nj"), ("sy", P("S")), ("wh", "w"),
    ("kh", "k"), ("gh", P("g")), ("dh", "d"), ("ee", "i"), ("oo", "u"), ("ea", "i"), ("ai", "I"), ("ay", "A"), ("au", "W"), ("ow", "W"), ("oi", "Y"), ("oy", "Y"), ("ou", "u"), ("ei", "A"), ("ie", "i"), ("aa", P("a")), ("ii", "i"), ("uu", "u"),
    ("a", P("a")), ("b", "b"), ("c", "k"), ("d", "d"), ("e", P("e")), ("f", "f"), ("g", P("g")), ("h", "h"), ("i", "i"), ("j", P("J")), ("k", "k"), ("l", "l"), ("m", "m"), ("n", "n"), ("o", "O"), ("p", "p"), ("q", "k"), ("r", P("r")), ("s", "s"), ("t", "t"),
    ("u", "u"), ("v", "v"), ("w", "w"), ("x", "ks"), ("y", "j"), ("z", "z"),
]  # fmt: skip


def guess(word: str, british: bool = False) -> str:
    low, out, at = re.sub(r"(.)\1(?=[^aeiou]|$)", r"\1", word.lower()), [], 0
    while at < len(low):
        if low[at : at + 2] == "ay" and low[at + 2 : at + 3] in set("aeiou"):
            letters, sound = "ay", "Ij"
        elif low[at] == "c" and low[at + 1 : at + 2] in {"e", "i", "y"}:
            letters, sound = "c", "s"
        elif low[at] == "y" and at and low[at - 1] not in "aeiou":
            letters, sound = "y", "i"
        elif low[at] == "e" and at == len(low) - 1 and at > 2 and low[at - 1] not in "aeiou":
            letters, sound = "e", ""  # the silent one at the end
        else:
            letters, sound = next(((a, b) for a, b in _LETTERS if low.startswith(a, at)), (low[at], ""))
        out.append("Q" if british and sound == "O" else sound)
        at += len(letters)
    loud = [i for i, s in enumerate(out) if s and s[0] in VOWELS]
    if loud:
        i = loud[-2] if len(loud) > 1 else loud[0]
        out[i] = P("'") + out[i]
    return "".join(out)


# -- a sentence -----------------------------------------------------------------


def sayable(text: str, lists: Words, say: Mapping[str, str] | None = None) -> dict[str, Any]:
    """``{sounds, words: [{text, from, to}], guessed}``. ``from`` and ``to`` are places in ``sounds``.

    ``say`` is how a person wrote a name: ``{"Tembusu": "tem boo soo"}``.
    """
    own = {k.lower(): v for k, v in (say or {}).items() if v.strip()}
    pieces: list[tuple[str, str, str]] = []  # the word on the screen, its sounds, the pause after it
    guessed: list[str] = []
    before = ""
    for m in PIECES.finditer(text.replace("\u2019", "'")):
        token = m[0]
        stop = STOPS.get(token.rstrip("\"')]}")[-1:], "")
        core = token if token.lower() in _SHORT else token.strip("\"'()[]{}<>*_~.,;:!?")
        if token in {"-", "\u2013", "\u2014"}:
            stop, core = ",", ""
        elif token.lower() in _SHORT and token[-1] == ".":
            stop = ""
        said = own.get(core.lower()) or _spoken(core, before, lists.british)
        sounds = []
        for word in re.findall(r"[A-Za-z][A-Za-z'\u2019]*|\d+", re.sub(r"[-/_]", " ", said)):
            if word.isdigit():
                sounds += [lists.one(w)[0] for w in figure(word, lists.british).split()]
                continue
            sound, unsure = lists.one(word)
            low = word.lower()
            if low == "a" and len(said) == 1:
                sound = P("@")
            elif low in {"the", "to"}:
                sound = f"?{low}"  # settled when the next word is known
            if unsure and core.lower() not in own and core not in guessed:
                guessed.append(core)
            sounds.append(sound)
        pieces.append((token, " ".join(s for s in sounds if s), stop))
        before = core
    line = ""
    held: list[dict[str, Any]] = []
    for i, (token, sound, stop) in enumerate(pieces):
        ahead = " ".join(s for _, s, _ in pieces[i + 1 : i + 3])
        for part in re.findall(r"\?\w+", sound):
            after = (sound.split(part, 1)[1] + " " + ahead).strip(P(" ',"))
            open_ = after[:1] in VOWELS
            sound = sound.replace(part, {"?the": P("Di") if open_ else P("D@"), "?to": P("tU") if open_ else P("t@")}[part], 1)
        if line and sound:
            line += " "
        start = len(line)
        line += sound
        held.append({"text": token, "from": start, "to": len(line)})
        if stop and line and line[-1] not in STOPS:
            line += stop
    if line and line[-1] not in ".?!":
        line = line.rstrip(",;:") + "."
    for i, one in enumerate(held):  # a mark with no sound of its own appears with the word after it, or before it
        if one["from"] == one["to"]:
            near = next((h for h in [*held[i + 1 :], *reversed(held[:i])] if h["to"] > h["from"]), None)
            if near:
                one |= {"from": near["from"], "to": near["to"], "still": True}
    return {"sounds": line, "words": held, "guessed": guessed}
