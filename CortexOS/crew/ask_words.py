"""The words beside a figure that say how it is meant: a loss or a gain, about or more than, and figures written as words.

English, Malay and Chinese. Used by ``ask_figures`` only. Every rule looks at the words of the answer, never at what a model says about them.
"""

from __future__ import annotations

import re
from decimal import Decimal

# -- up or down ----------------------------------------------------------------------------------

#: A figure that the files hold only with a minus may stand without it beside one of these.
_DOWN = (
    r"loss(?:es)?|los[et]|losing|credit(?:s|ed)?|refund(?:s|ed)?|return(?:s|ed)|reversed|reversal|write[- ]?off|written off|below|down|less|fewer|lower|smaller|short(?:fall|age)?|under|behind|fell|falls?|fallen|dropp?(?:ed|s)?|decreased?|declined?|"
    r"reduced|reduction|shrank|negative|minus|deficit|overdrawn|deduct(?:ed|ion)?|discount|rebate|chargeback|cheaper|saves?|saved|savings?|gap|differ(?:s|ence)?|apart|between|late|overdue|ago|early|needs?|needed|missing|lacks?|lacking|"
    r"rugi|kerugian|kurang|kekurangan|berkurang|turun|penurunan|menurun|merosot|susut|jatuh|kredit|pulangan|(?:di)?pulangkan|bayaran balik|defisit|rendah|potongan|ditolak|tolak|diskaun|murah|jimat|beza|perbezaan|jurang|lewat|bawah|perlu|perlukan"
)
_DOWN_ZH = "缺|需要|需|亏损|虧損|亏|虧|损失|損失|减少|減少|减|減|下降|下跌|下滑|降低|降|跌|退款|退货|退貨|退|贷记|貸記|负|負|赤字|低于|低於|少|差|便宜|节省|節省|省|逾期|晚|折扣|扣|短缺"
_UP = (
    r"profit(?:s|able|ed)?|gain(?:s|ed)?|surplus|up|rose|rises?|risen|increased?|grew|grown?|growth|growing|more|higher|bigger|above|over|ahead|earned|earnings|positive|"
    r"untung|keuntungan|laba|naik|kenaikan|meningkat|peningkatan|bertambah|lebih|tinggi|atas|surplus"
)
_UP_ZH = "盈利|利润|利潤|盈余|盈餘|盈|赚|賺|增长|增長|增加|增|上升|上涨|上漲|涨|漲|高于|高於|多|超过|超過"
_TONE = re.compile(rf"(?P<down>\b(?:{_DOWN})\b|{_DOWN_ZH})|(?P<up>\b(?:{_UP})\b|{_UP_ZH})", re.I)
#: In a file: a loss that is written without a minus. Only the words that leave no doubt.
_LOSS = re.compile(r"\b(?:net loss|loss(?:es)?|deficit|rugi|kerugian|defisit)\b|亏损|虧損|赤字", re.I)
_PROFIT = re.compile(r"\b(?:profits?|surplus|gains?|untung|keuntungan)\b|盈利|利润|利潤|盈余|损益|損益", re.I)
_END = re.compile(r"[.!?](?=\s+[^\sa-z\d]|\s*$)|[。！？;；\n]")
_CLAUSE = re.compile(r"[,，、:：]|\b(?:and|but|while|dan|tetapi|manakala)\b|和|而|但", re.I)
FAR = 70


def sentence(text: str, start: int, end: int) -> tuple[int, int]:
    """Where the sentence of this place begins and ends."""
    a = max((m.end() for m in _END.finditer(text, max(0, start - 600), start)), default=max(0, start - 600))
    m = _END.search(text, end)
    return a, m.start() if m else len(text)


def cell(text: str, start: int, end: int) -> tuple[str, str, str] | None:
    """(this cell, its row, the heading over it) when the place stands in a table."""
    a, z = text.rfind("\n", 0, start) + 1, text.find("\n", end)
    row = text[a : z if z >= 0 else len(text)]
    if not row.lstrip().startswith("|"):
        return None
    n = text.count("|", a, start)
    top = a
    while top > 0:
        before = text.rfind("\n", 0, top - 1) + 1
        if not text[before : top - 1].lstrip().startswith("|"):
            break
        top = before
    heads = text[top : text.find("\n", top) if text.find("\n", top) >= 0 else len(text)].split("|")
    cells = row.split("|")
    return cells[n] if n < len(cells) else "", row, heads[n] if n < len(heads) and top != a else ""


def _nearest(text: str, start: int, end: int, a: int, z: int) -> str:
    """The word of this stretch that stands nearest, words in front a little before those behind."""
    best: tuple[int, str] = (FAR, "")
    for m in _TONE.finditer(text, a, z):
        if m.start() < end and start < m.end():
            continue
        before = m.end() <= start
        between = text[m.end() : start] if before else text[end : m.start()]
        far = len(between) + 18 * len(_CLAUSE.findall(between)) + (0 if before else 6)
        if far < best[0]:
            best = (far, str(m.lastgroup))
    return best[1]


def tone(text: str, start: int, end: int) -> str:
    """"down", "up" or "": what the words beside a figure say. In a table those of its row and its heading, else the line over a list."""
    if at := cell(text, start, end):
        row = text.rfind("\n", 0, start) + 1
        stop = text.find("\n", end)
        found = _nearest(text, start, end, row, stop if stop >= 0 else len(text))
        said = next(iter(_TONE.finditer(at[2])), None)
        return found or (str(said.lastgroup) if said else "")
    a, z = sentence(text, start, end)
    if found := _nearest(text, start, end, a, z):
        return found
    for line in reversed(text[:a].splitlines()):
        line = line.strip(" *_")
        if line and (line.startswith("#") or line.endswith((":", "："))):
            said = next(iter(_TONE.finditer(line)), None)
            return str(said.lastgroup) if said else ""
        if line and not re.match(r"[-•\d]", line):
            break
    return ""


def a_loss(line: str) -> bool:
    """A line of a file that calls its amount a loss, and not "profit or loss"."""
    return bool(_LOSS.search(line)) and not _PROFIT.search(line)


# -- about, more than, nearly ----------------------------------------------------------------------

_ABOUT = re.compile(
    r"(?:(?P<up>\b(?:over|more than|above|at least|upwards of|lebih daripada|melebihi)|超过|超過|逾)"
    r"|(?P<down>\b(?:nearly|almost|just under|under|less than|below|close to|hampir|kurang daripada)|将近|將近|接近|不到|(?<!最)近|几乎)"
    r"|(?P<both>\b(?:about|around|roughly|approximately|approx\.?|circa|some|kira-kira|lebih kurang|sekitar|dalam lingkungan|anggaran)|约|約|大约|大概|[~\u2248\u223c]))"
    r"[\s*]*$",
    re.I,
)
_ABOUT_AFTER = re.compile(r"\s*(?:左右|上下|(?P<up>多|余)|\bor so\b)")


def about(text: str, start: int, end: int) -> str:
    """"up" for more than, "down" for nearly, "both" for about, "" when the figure is meant as it stands."""
    if m := _ABOUT.search(text[max(0, start - 24) : start]):
        return str(m.lastgroup)
    if m := _ABOUT_AFTER.match(text, end):
        return "up" if m["up"] else "both"
    return ""


# -- figures as words ------------------------------------------------------------------------------

_ONES = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * n for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_BIG = {"thousand": 10**3, "million": 10**6, "billion": 10**9}
_EN = "|".join(sorted([*_ONES, *_TENS, "hundred", *_BIG], key=len, reverse=True))
_ENGLISH = re.compile(rf"\b(?:(?:half\s+a|an?)\s+(?=hundred\b|thousand\b|million\b|billion\b))?(?:{_EN})\b(?:(?:\s+and\s+|[\s-]+)(?:{_EN})\b)*", re.I)
_SATU = {w: n for n, w in enumerate("kosong satu dua tiga empat lima enam tujuh lapan sembilan".split())} | {"delapan": 8}
_MS = "|".join([*_SATU, "sepuluh", "sebelas", "belas", "puluh", "seratus", "ratus", "seribu", "ribu", "sejuta", "juta"])
_MALAY = re.compile(rf"\b(?:setengah\s+(?=juta\b))?(?:{_MS})\b(?:\s+(?:{_MS})\b)*", re.I)
_HAN = dict(zip("零一二两兩三四五六七八九", (0, 1, 2, 2, 2, 3, 4, 5, 6, 7, 8, 9), strict=True))
_HAN_BIG = {"万": 10**4, "萬": 10**4, "亿": 10**8, "億": 10**8}
_CHINESE = re.compile("(?<![一二两兩三四五六七八九十百千万萬亿億第])(?=[一二两兩三四五六七八九十]+[百千万萬亿億])[一二两兩三四五六七八九十][零一二两兩三四五六七八九十百千万萬亿億]*")


def _english(words: list[str]) -> int:
    whole = part = 0
    for w in words:
        if w in _ONES or w in _TENS:
            part += _ONES.get(w, 0) + _TENS.get(w, 0)
        elif w == "hundred":
            part = (part or 1) * 100
        elif w in _BIG:
            whole, part = whole + (part or 1) * _BIG[w], 0
    return whole + part


def _malay(words: list[str]) -> int:
    whole = part = one = 0
    for w in words:
        if w in _SATU:
            one = _SATU[w]
        elif w in {"sepuluh", "sebelas", "seratus"}:
            part += {"sepuluh": 10, "sebelas": 11, "seratus": 100}[w]
        elif w in {"belas", "puluh", "ratus"}:
            part, one = part + (10 + one if w == "belas" else (one or 1) * (10 if w == "puluh" else 100)), 0
        elif w in {"seribu", "sejuta"}:
            whole += 10**3 if w == "seribu" else 10**6
        else:
            whole, part, one = whole + ((part + one) or 1) * (10**3 if w == "ribu" else 10**6), 0, 0
    return whole + part + one


def _chinese(text: str) -> int:
    whole = part = one = 0
    for c in text:
        if c in _HAN:
            one = _HAN[c]
        elif c in "十百千":
            part, one = part + (one or 1) * {"十": 10, "百": 100, "千": 1000}[c], 0
        else:
            whole, part, one = (whole + part + one) * _HAN_BIG[c], 0, 0
    return whole + part + one


def spoken(text: str) -> list[tuple[int, int, Decimal, Decimal]]:
    """(start, end, value, step) of each figure from eleven on that is written in words. The step is the last word: "fifty thousand" is meant in thousands."""
    out = []
    for m in _ENGLISH.finditer(text):
        words = re.findall(r"[a-z]+", m[0].lower())
        if words[0] == "hundred" or words[0] in _BIG:  # the "million" of 35.6 million
            continue
        value = Decimal(_english([w for w in words if w not in {"a", "an", "half", "and"}]))
        if re.match(r"\s+(?:percent|per cent|thanks|%)", text[m.end() :], re.I) and words[0] in {"a", "an", "one"}:
            continue
        out.append((m.start(), m.end(), *((value / 2, value / 20) if words[0] == "half" else (value, Decimal(_BIG.get(words[-1], 1))))))
    for m in _MALAY.finditer(text):
        words = m[0].lower().split()
        if words[0] in {"belas", "puluh", "ratus", "ribu", "juta"}:
            continue
        half = words[0] == "setengah"
        step = {"ribu": 10**3, "seribu": 10**3, "juta": 10**6, "sejuta": 10**6}.get(words[-1], 1)
        value = Decimal(_malay(words[half:]))
        out.append((m.start(), m.end(), *((value / 2, value / 20) if half else (value, Decimal(step)))))
    for m in _CHINESE.finditer(text):
        out.append((m.start(), m.end(), Decimal(_chinese(m[0])), Decimal(_HAN_BIG.get(m[0][-1], 1000 if m[0][-1] == "千" else 1))))
    return [x for x in out if x[2] >= 11]


# -- where a source is named ---------------------------------------------------------------------------

_MARKS = re.compile(r"\[\d{1,3}\](?:\s*\[\d{1,3}\])*")


def cited(text: str, start: int, end: int) -> set[int]:
    """The source numbers that a figure stands on: the first ones after it, in its sentence or right behind it, and in a table in its own cell."""
    if at := cell(text, start, end):
        return {int(n) for n in re.findall(r"\[(\d+)\]", at[0])}
    _, z = sentence(text, start, end)
    m = _MARKS.search(text, end)
    if m is None or (m.start() > z and text[z : m.start()].strip(" .!?。！？")):
        return set()
    return {int(n) for n in re.findall(r"\d+", m[0])}


