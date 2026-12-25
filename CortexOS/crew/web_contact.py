"""Contact details of people: which column asks for them, and where they stand inside a value.

``personal(name)`` says that a column, a heading or a label is about reaching or knowing a person.
``cover(value, column)`` takes an email, a phone number, a profile or an identity number out of a value.

A phone number has no sure mark, so the rules go by the shapes in use in Malaysia, in Singapore and abroad, and by what
stands round them. Some shapes are a phone wherever they stand (+60 12-345 6789). Others are one unless the column, the
word before or a currency says that it is a price, an order or a code (9123 4567, 212-555-0147). Eight figures in one piece
are one only where nothing else is in the cell, or after a word such as "call". It rather takes out one code too many than
leave a private number in, but prices, sizes, dates and codes that say what they are stay.
"""

from __future__ import annotations

import re
import unicodedata

HIDDEN = "[contact detail left out]"

_ABOUT_A_PERSON = re.compile(
    r"\b(?:e ?mails?|e ?mel|mails?|mailing(?: address)?|gmail|"
    r"(?:hand|tele|cell|mobile )? ?phones?|telephones?|tele?|telefon|tels|telno|no ?tel|notel|hp|h p|hp ?no|nohp|mobiles?|bimbit|cell(?:ular)?s?(?= ?(?:no|number|numbers|nombor)?$)|fax(?:es)?|faks|faksimile|facsimile|pager|sms|hotline|talian|"
    r"whats ?app|watsapp|wsap|wassap|wasap|wa|we ?chat|weixin|wx ?id|telegram|viber|skype|line id|kakao(?: ?talk)?|zalo|messenger|qq|"
    r"linked ?in|face ?book|fb|instagram|insta|ig|twitter|tik ?tok|xiao ?hong ?shu|weibo|threads|socials?$|social (?:medias?|networks?|profiles?|links?|accounts?|handles?|security)|media sosial|x (?:handle|account|profile)|user ?names?|"
    r"contacts?(?! ?lens)|kontak|hubungi|how to reach|reach (?:him|her|them)|"
    r"(?:home|house|residential|residence|private|personal|postal|correspondence) addr(?:ess(?:es)?)?|(?:address|place) of (?:home|residence)|tempat tinggal|alamat (?:rumah|kediaman|tempat tinggal|surat menyurat|peribadi)|kediaman|"
    r"birth(?:day|date|days|dates|place)?|t f|d ?o ?b|lahir|age|umur|usia|ic|i c|ic ?no|nric|my ?kad|kad pengenalan|(?:no )?k p|no ?kp|identity(?: card| number| no)?|id card|passports?|pasport|ssn|work permit|fin(?= ?(?:no|number)?$)|salary|salaries|gaji|personal)\b"
    "|\u90ae\u7bb1|\u90f5\u7bb1|\u96fb\u90f5|\u7535\u90ae|\u90ae\u4ef6|\u4fe1\u7bb1|\u7535\u8bdd|\u96fb\u8a71|\u624b\u673a|\u624b\u6a5f|\u79fb\u52a8\u53f7|\u4f20\u771f|\u50b3\u771f|\u5fae\u4fe1|\u8054\u7cfb|\u806f\u7e6b|\u806f\u7d61|\u8054\u7edc|\u8eab\u4efd\u8bc1|\u8eab\u5206\u8b49|\u8eab\u4efd\u8b49|\u62a4\u7167|\u8b77\u7167"
    "|\u4f4f\u5740|\u5bb6\u5ead\u5730\u5740|\u5bb6\u5ead\u4f4f|\u5bb6\u5ead\u5730|\u4f4f\u5b85|\u751f\u65e5|\u51fa\u751f|\u5e74\u9f84|\u5e74\u9f61|\u5de5\u8d44|\u85aa\u8d44|\u793e\u4ea4|\u9886\u82f1|\u8138\u4e66|\u5fae\u535a|\u63a8\u7279|\u5c0f\u7ea2\u4e66\u53f7",
    re.I,
)
#: A column that says it holds figures or codes. A number there is only taken out when it can be nothing but a phone.
_FIGURES = re.compile(
    r"\b(?:prices?|cost|fees?|rates?|fares?|amount|total|balance|revenue|sales|sold|budget|sku|codes?|kod|barcode|ean|upc|gtin|isbn|issn|asin|orders?|invoice|inv|po|quotation|ref|reference|parts?|models?|serial|batch|lot|tracking|awb|items? (?:no|number|id)|products? (?:no|number|id)|"
    r"catalogue|catalog|article|qty|quantity|stock|units?|pcs|moq|sizes?|dimensions?|weight|width|height|length|depth|diameter|capacity|volume|power|voltage|torque|speed|range|area|distance|dates?|years?|time|hours|views|downloads|visitors|passengers|population|followers|count|registration|reg|ssm|uen|brn|gst|sst|tin|"
    r"harga|bayaran|yuran|saiz|berat|kuantiti|jumlah|tarikh|tahun|masa|pesanan|invois|rujukan|siri|stok|pendaftaran)\b"
    "|\u4ef7|\u7f16\u53f7|\u8d27\u53f7|\u578b\u53f7|\u6761\u7801|\u8ba2\u5355|\u53d1\u7968|\u6570\u91cf|\u5c3a\u5bf8|\u89c4\u683c|\u91cd\u91cf|\u65e5\u671f|\u5e74\u4efd|\u5e93\u5b58|\u5355\u53f7|\u6ce8\u518c\u53f7",
    re.I,
)
_PEOPLE = re.compile(r"\b(?:name|names|nama|agents?|persons?|people|staff|owners?|managers?|sellers?|salesm[ae]n|teachers?|tutors?|doctors?|ejen|pengurus|pemilik|guru|contractors?)\b|\u59d3\u540d|\u540d\u5b57|\u8001\u5e08|\u7ecf\u7eaa|\u8d1f\u8d23\u4eba", re.I)

_MAIL = re.compile(r"(?:mailto:)?[\w.+-]{1,64}\s?(?:@|\uff20|\[\s?at\s?\]|\(\s?at\s?\)|\{\s?at\s?\})\s?[\w-]{1,63}(?:\s?(?:\.|\[\s?dot\s?\]|\(\s?dot\s?\))\s?[\w-]{2,63}){1,4}|\b[\w.+-]{2,64} at [\w-]{2,63} dot [\w-]{2,63}(?: dot [\w-]{2,63})?\b", re.I)
_PROFILE = re.compile(
    r"(?<![\w-])(?:https?://)?(?:[a-z]{1,3}\.|www\.|web\.|mobile\.)?(?:linkedin\.com/(?!company|jobs|school|learning)|(?:facebook|instagram|twitter|weibo|threads|tiktok|pinterest)\.(?:com|net|cn)/|(?:fb\.(?:com|me)|x\.com|t\.me|telegram\.me|wa\.me|api\.whatsapp\.com|chat\.whatsapp\.com|m\.me|lnkd\.in|line\.me|u\.wechat\.com|join\.skype\.com|xhslink\.com|xiaohongshu\.com/user)/|youtube\.com/@)[^\s,;<>\"')\]]+",
    re.I,
)
_HANDLE = re.compile(
    r"(?:\b(?:whats ?app|we ?chat|weixin|wx|telegram|skype|line id|viber|zalo|qq|instagram|insta|ig|facebook|fb|linked ?in|twitter|tik ?tok|weibo|x)\b(?: (?:id|no|number|handle|name))?\.?|\u5fae\u4fe1\u53f7?|\u5fae\u535a|\u5c0f\u7ea2\u4e66|QQ)\s*[:\uff1a]\s*(?P<it>(?!(?:yes|no|none|ya|tidak|available|n/a|https?)\b)@?[A-Za-z0-9][\w.-]{2,40})"
    r"|\b(?:whats ?app|we ?chat|weixin|telegram|skype|viber|zalo|instagram|facebook|linked ?in|twitter|tik ?tok)(?: id)? (?P<after>@[A-Za-z][\w.]{2,30}|(?=[a-z_.]*\d)[a-z][\w.]{3,30})(?!\w)"
    r"|^\s*(?P<lone>@[A-Za-z][\w.]{2,30})\s*$",
    re.I,
)
#: A word that says what the number after it is.
_CALLS = re.compile(
    r"(?:\b(?:tele?|tels|telefon|telephone|(?:hand|cell|mobile )?phone|phones|hp|h/p|h\.p|m|t|f|mobile|cell|bimbit|fax|faks|call|calls|ring|dial|text|sms|pager|contact|hubungi|talian|hotline|helpline|whats ?app|wa|wasap|wsap|telegram|viber|qq)\b"
    "|\u7535\u8bdd|\u96fb\u8a71|\u624b\u673a|\u624b\u6a5f|\u4f20\u771f|\u50b3\u771f|\u5fae\u4fe1|\u70ed\u7ebf|\u71b1\u7dda|\u8054\u7cfb|\u806f\u7d61|\u81f4\u7535)"
    r"(?:[ /&,]{1,3}(?:whats ?app|sms|text|fax|call|tel))?(?: ?(?:no|num|number|nombor|us|me|him|her|at|on|now|line|direct))*\s*\.?\s*[:\uff1a.#()/\[\]-]{0,3}\s*\+?$",
    re.I,
)
_LETTER_CALLS = re.compile(r"\b[mtf]\s*\.?\s*[:\uff1a]?\s*\+?$|\b(?:hp|wa)\s*$", re.I)  # "HP 8000" may be a printer, and "M 1234" a screw
_IDENTITY = re.compile(r"(?:\b(?:ic|i/c|nric|mykad|kad pengenalan|k/p|kp|passport|pasport|identity card)\b|\u8eab\u4efd\u8bc1|\u8eab\u5206\u8b49|\u62a4\u7167)(?: ?(?:no|number|nombor|\u53f7))?\s*\.?\s*[:\uff1a#-]?\s*(?P<it>[A-Z]{0,2}\d(?:[ -]?\d){5,17}[A-Z]?)(?!\w)", re.I)
#: A word that says that the number after it is no phone.
_CODES = re.compile(
    r"(?:\b(?:iso|iec|en|bs|din|astm|ansi|jis|sku|model|part|p/n|pn|s/n|sn|serial|siri|ref|reference|rujukan|order|orders|pesanan|invoice|inv|invois|po|so|do|awb|tracking|batch|lot|barcode|ean|upc|gtin|isbn|issn|asin|item|code|kod|art|article|catalogue|cat|id|version|ver|reg|registration|ssm|uen|account|acc|akaun|a/c|toner|size|saiz|weight|year)\b"
    "|\u7f16\u53f7|\u8d27\u53f7|\u578b\u53f7|\u6761\u7801|\u8ba2\u5355\u53f7?|\u53d1\u7968\u53f7?|\u5355\u53f7)"
    r"(?: ?(?:no|num|number|nombor|id|code))?\s*\.?\s*[:\uff1a#-]?\s*$",
    re.I,
)
_MONEY = re.compile(r"(?:RM|MYR|S\$|SGD|US\$|USD|EUR|GBP|HK\$|CNY|RMB|IDR|Rp\.?|THB|INR|Rs\.?|[$\u20ac\u00a3\u00a5\u20b9])\s?(?:\d[\d.,]*\s?(?:-|to)\s?)?$", re.I)
_UNIT = re.compile(r"\s?(?:mm|cm|m2|sqm|sq|kg|g|ml|l|litres?|liters?|w|kw|v|mah|btu|rpm|psi|nm|hz|lm|k|pcs|units?|pieces|sets?|pairs?|people|visitors|views|downloads|years?|hours?|hrs|days?|RM|MYR|SGD|USD|EUR|\u5143|\u4eba|\u4ef6|\u4e2a)\b", re.I)
_LINK = re.compile(r"https?://\S+", re.I)
_RUN = re.compile("(?<![\\w+])(?<!\\d[.,/-])[+\uff0b]?[(\uff08]?\\d(?:[ .()\uff08\uff09\u00a0\u2010-\u2015-]{0,3}\\d)*(?!\\w)")
_COUNTRY = frozenset("44 61 62 63 64 66 81 82 84 86 91 852 853 855 856 880 886 971 673 95 94 92 90 49 33 39 34 31 46 47 45 41 43 48 7".split())


def _plain(name: str) -> str:
    """``handphoneNo``, ``tel_no2`` and ``H.P.`` as words."""
    name = "".join(c for c in unicodedata.normalize("NFKC", str(name)) if unicodedata.category(c) != "Cf")
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)
    name = " ".join(re.sub(r"[^\w]+|[_\d]+", " ", name).split())
    return re.sub(r"\b(?:\w ){3,}\w\b", lambda m: m[0].replace(" ", ""), name)  # e m a i l


def personal(name: str) -> bool:
    return bool(_ABOUT_A_PERSON.search(_plain(name)))


def _day(six: str) -> bool:
    return 1 <= int(six[2:4]) <= 12 and 1 <= int(six[4:6]) <= 31


def _nric(text: str) -> bool:
    """A Singapore number has a last letter that is worked out from the others, so a code seldom looks like one."""
    if not re.fullmatch(r"[STFG]\d{7}[A-Z]", text):
        return False
    n = sum(int(d) * w for d, w in zip(text[1:8], (2, 7, 6, 5, 4, 3, 2), strict=True)) + (4 if text[0] in "TG" else 0)
    return text[8] == ("JZIHGFEDCBA" if text[0] in "ST" else "XWUTRQPNMLK")[n % 11]


SURE, LIKELY, WEAK = 3, 2, 1


def _shape(groups: list[str], marks: list[str], plus: bool, bracket: bool) -> int:
    """How sure it is that these groups of figures are a phone or an identity number."""
    whole, sizes = "".join(groups), [len(g) for g in groups]
    n, many = len(whole), len(groups) > 1
    dots, spaces = "." in "".join(marks), all(m.isspace() for m in marks)
    thousands = many and spaces and sizes[0] <= 3 and all(s == 3 for s in sizes[1:])
    if plus:
        return SURE if 8 <= n <= 15 and not (thousands and whole.endswith("000")) else 0
    if whole.startswith("00") and many and 10 <= n <= 16 and sizes[0] <= 5:
        return SURE if whole[2] != "0" else 0
    if sizes == [6, 2, 4] and _day(whole[:6]):
        return SURE
    if sizes == [12] and _day(whole):
        return WEAK
    if whole[:2] == "60" and ((whole[2:3] == "1" and n in {11, 12}) or (whole[2:3] in {"3", "4", "5", "6", "7", "8", "9"} and n in {10, 11})) and (not many or sizes[0] in {2, 3, 4, 5}):
        return SURE if many and not thousands else LIKELY
    if whole[:2] == "65" and n == 10 and whole[2] in "3689" and (not many or sizes[0] in {2, 6}):
        return SURE if many and not thousands else LIKELY
    if whole[0] == "0" and whole[1:2] not in {"", "0"}:
        if not many:
            return LIKELY if n in {9, 10, 11} or (whole[1] == "8" and n == 12) else 0
        if sizes == [2, 2, 2, 2, 2]:
            return LIKELY
        if 9 <= n <= 13 and 2 <= sizes[0] <= 5 and len(groups) <= 4 and all(3 <= s <= 8 for s in sizes[1:]):
            return SURE if bracket or (whole[1] == "1" and n in {10, 11} and sizes[0] == 3) else LIKELY
        return 0
    if whole[0] == "1" and n == 11 and whole[1] in "3456789" and (not many or sizes == [3, 4, 4]):
        return LIKELY
    if groups[0] in {"1300", "1700", "1800"} and n == 10 and many and len(groups) <= 4:
        return LIKELY
    if groups[:2] in (["1", "300"], ["1", "700"], ["1", "800"]) and n in {10, 11} and len(groups) <= 5:
        return LIKELY
    if not many:
        return WEAK if n == 8 and whole[0] in "3689" else 0
    if thousands:
        return 0
    if sizes == [4, 4] and whole[0] in "3689" and not dots:
        return LIKELY
    if sizes == [5, 5] and whole[0] in "6789" and not dots:
        return LIKELY
    if sizes in ([3, 3, 4], [1, 3, 3, 4]) and groups[-3][0] in "23456789" and groups[-2][0] in "23456789" and (sizes[0] == 3 or groups[0] == "1"):
        return SURE if bracket else LIKELY
    if groups[0] in _COUNTRY and 8 <= n - sizes[0] <= 11 and all(2 <= s <= 10 for s in sizes[1:]) and sizes[-1] >= 3 and not dots:
        return LIKELY
    return 0


def _round(groups: list[str], marks: list[str]) -> bool:
    """8000-9500 and 250 500 1000 are sizes or a range from one figure to another."""
    if all(len(g) >= 3 and g.endswith("0") for g in groups) and groups[0][0] != "0":
        return True
    return len(groups) == 2 and "-" in marks[0] and groups[0].endswith("00") and groups[1].endswith("99") and groups[0] < groups[1]


def _numbers(value: str, column: str) -> list[tuple[int, int]]:
    links = [m.span() for m in _LINK.finditer(value)]
    said = _plain(column)
    figures, people = bool(_FIGURES.search(said)), bool(_PEOPLE.search(said))
    out: list[tuple[int, int]] = []
    for run in _RUN.finditer(value):
        if any(a <= run.start() < b for a, b in links):
            continue
        spans = [(run.start() + m.start(), run.start() + m.end()) for m in re.finditer(r"\d+", run[0])]
        groups = ["".join(str(unicodedata.digit(c)) for c in value[a:b]) for a, b in spans]
        marks = [value[a[1] : b[0]] for a, b in zip(spans, spans[1:], strict=False)]
        before = value[max(0, run.start() - 60) : run.start()]
        called = bool(_CALLS.search(before)) and not (_LETTER_CALLS.search(before) and len(groups) == 1 and len(groups[0]) != 8 and groups[0][0] not in "06")
        if re.search(r"[A-Za-z][-_/]$", before) and not called:
            continue  # AB-9123-4567 is a code
        coded = bool(_CODES.search(before))
        if sum(map(len, groups)) == 13 and "".join(groups)[:3] in {"978", "979"} and not called:
            continue  # the number of a book
        if not called and groups[0][0] != "0" and re.search(r"4{3}", "".join(str(min(9, len(g))) for g in groups)) and not _twin(groups):
            continue  # a parcel or a card in groups of four
        at = 0
        while at < len(groups):
            for end in range(min(len(groups), at + 7), at, -1):
                part, between = groups[at:end], marks[at : end - 1]
                first = at == 0
                held = value[max(0, spans[at][0] - 1) : spans[end - 1][0]]
                sure = _shape(part, between, first and run[0][0] in "+\uff0b", "(" in held or "\uff08" in held)
                if first and called and 7 <= sum(map(len, part)) <= 15 and end == len(groups):
                    sure = SURE
                if not sure:
                    continue
                left, right = value[: spans[at][0]], value[spans[end - 1][1] :]
                if sure < SURE and (
                    figures or (coded and first) or _MONEY.search(left) or _UNIT.match(right) or re.match(r"[.,/]\d|\s?%", right) or _round(part, between)
                ):
                    continue
                if sure == WEAK and not (people or not re.search(r"\w", (left + right).replace(HIDDEN, ""))):
                    continue
                out.append((spans[at][0], spans[end - 1][1]))
                at = end
                break
            else:
                at += 1
    return out


def _twin(groups: list[str]) -> bool:
    """Two phones one after the other: 9123 4567 8123 4567."""
    return len(groups) % 2 == 0 and all(g[0] in "3689" for g in groups[::2]) and len(groups) <= 4


def cover(value: str, column: str = "") -> str:
    """``value`` without the contact details in it."""

    def handle(m: re.Match[str]) -> str:
        name = next(k for k, v in m.groupdict().items() if v)  # the word before it stays: "WeChat: [...]"
        a, b = m.start(name) - m.start(), m.end(name) - m.start()
        return m[0][:a] + HIDDEN + m[0][b:]

    value = "".join(c for c in value[:2000] if unicodedata.category(c) != "Cf")
    for shape in (_MAIL, _PROFILE):
        value = shape.sub(HIDDEN, value)
    value = _IDENTITY.sub(handle, value)
    value = re.sub(r"(?<!\w)[STFG]\d{7}[A-Z](?!\w)", lambda m: HIDDEN if _nric(m[0]) else m[0], value)
    value = re.sub(r"(?<!\w)\d{6}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\w)", HIDDEN, value)
    out, at = [], 0
    for a, b in _numbers(value, column):
        a -= 1 if a and value[a - 1] in "(\uff08" and (")" in value[a:b] or "\uff09" in value[a:b]) else 0
        a -= 1 if a and value[a - 1] in "+\uff0b" else 0
        out += [value[at:a], HIDDEN]
        at = b
    return _HANDLE.sub(handle, "".join(out) + value[at:])  # last, or it takes the first half of a number
