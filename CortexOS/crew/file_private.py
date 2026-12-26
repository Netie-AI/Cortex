"""Find what points to one person in a text, and cover it: emails, phones, identity and passport numbers, cards, bank accounts, names.

Fixed rules and no model. A number is what the nearest word before it says (or the heading of its column): ``Tel`` makes
it a phone, ``Invoice no`` makes it nothing of ours. A number with no word near it counts only when it is written in a shape that
nothing else has, or when its check digit is right. Amounts, dates and the numbers of invoices, orders and parts stay.

Names are only offered, never taken for granted: a person ticks them. A name is what somebody says is one ("Attn: Ms Lim", ``bin``,
a column "Contact name") or a person in the company's record. Words in capitals are not a name for that alone, because most of them
are a business or a heading.

Measured in tests/test_crew_files.py on a made-up set (tests/crew_files_private.py).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass

from CortexOS.crew import secret_mask

#: kind -> what stands in its place, and how a list calls it
SAYS = {
    "email": "email", "phone": "phone", "id": "ID number", "card": "card number", "bank": "bank account", "name": "name", "word": "covered",
}  # fmt: skip
MAX = 3_000_000


@dataclass(frozen=True)
class Found:
    kind: str
    start: int
    end: int
    text: str


_SAME = {c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)} | dict.fromkeys((0x3000, 0xA0, 0x2002, 0x2003, 0x2009, 0x202F), 0x20) | dict.fromkeys((0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2212), 0x2D)

# -- what the word before a number says ----------------------------------------

_WORDS = {
    "phone": r"tel(?:e(?:phone|fon|fax))?|phone|telefon|mobile|h/p|hp|hand ?phone|cell|whats ?app|fax|faks|contact|call|sms|hubungi|office|pejabat|did|bimbit|\u7535\u8bdd|\u96fb\u8a71|\u624b\u673a|\u624b\u6a5f|\u4f20\u771f|\u8054\u7cfb\u65b9\u5f0f|\u5fae\u4fe1",
    "id": r"ic|i/c|nric|k/p|kp|my ?kad|fin|passport|pas(?:s)?port|paspor|kad pengenalan|pengenalan|identity(?: card)?|\u8eab\u4efd\u8bc1|\u8eab\u4efd\u8b49|\u62a4\u7167|\u8b77\u7167|\u8bc1\u4ef6",
    "bank": r"bank|acc|acct|account|accounts|a/c|akaun|maybank|cimb|rhb|ambank|hong leong|public bank|bsn|affin|alliance|hsbc|uob|ocbc|dbs|posb|citibank|standard chartered|stanchart|icbc|duitnow|iban|\u8d26\u53f7|\u5e33\u865f|\u5e10\u53f7|\u8d26\u6237|\u94f6\u884c|\u5361\u53f7",
    "card": r"card|kad kredit|credit card|debit card|visa|master ?card|amex|american express|\u4fe1\u7528\u5361",
    "other": r"inv(?:oice)?s?|invois|bill|order|orders|pesanan|po|p/o|so|s/o no|do|d/o|pr|rfq|quote|quotation|sebut harga|ref(?:erence)?|rujukan|receipt|resit|cheque|cek|voucher|jv|"
    r"tracking|awb|consignment|parcel|container|b/l|bl|vessel|serial|s/n|sn|imei|batch|lot|sku|barcode|ean|upc|gtin|item|part|model|type|drawing|dwg|code|kod|hs|"
    r"qty|quantity|kuantiti|amount|jumlah|total|sum|price|harga|cost|balance|baki|rm|myr|sgd|s\$|usd|us\$|rmb|cny|eur|\$|reading|meter|kwh|size|saiz|"
    r"ssm|brn|roc|uen|sst|gst|tin|vat|tax|cukai|reg(?:istration)?|licen[cs]e|permit|policy|claim|ticket|case|job|project|postcode|poskod|date|tarikh|year|version|page|"
    r"\u53d1\u7968|\u767c\u7968|\u8ba2\u5355|\u8a02\u55ae|\u5408\u540c|\u5355\u53f7|\u7f16\u53f7|\u53c2\u8003|\u6570\u91cf|\u91d1\u989d|\u5408\u8ba1|\u5355\u4ef7|\u578b\u53f7|\u6279\u53f7|\u65e5\u671f|\u7a0e\u53f7|\uffe5|\u00a5",
}
_ANY = re.compile("|".join(rf"(?P<{kind}>(?<![A-Za-z0-9])(?:{words})(?![A-Za-z]))" for kind, words in _WORDS.items()), re.I)
_UNIT = re.compile(r"\s*(?:pcs|pieces?|units?|unit|kg|kwh|km|mm|cm|ml|litres?|boxes|ctns?|cartons?|sets?|rolls?|%|x\s?\d|\u4ef6|\u4e2a|\u5143)(?![A-Za-z])", re.I)


def _said(text: str, at: int, label: str) -> str:
    """The kind of the nearest word before this place in the same line, or of the heading of its column."""
    before = text[max(0, at - 34) : at].rsplit("\n", 1)[-1]
    last = next(reversed(list(_ANY.finditer(before))), None)
    if last is not None:
        between = before[last.end() :]
        if len(between) <= 20 and not re.search(r"\d{4}|[;|]", between):
            return str(last.lastgroup)
        return ""
    return _heading(label) if not re.search(r"[A-Za-z]{3}", before) else ""


def _heading(label: str) -> str:
    kinds = [str(m.lastgroup) for m in _ANY.finditer(re.sub(r"[_\s]+", " ", label))]
    return next((k for k in ("card", "id", "phone") if k in kinds and "other" not in kinds), "bank" if "bank" in kinds and "other" not in kinds else "other" if "other" in kinds else "")


def _free(text: str, start: int, end: int) -> bool:
    """Whether it stands alone and is not the middle of a longer code, an amount or an address on the net."""
    a, b = text[max(0, start - 2) : start], text[end : end + 2]
    if re.search(r"[A-Za-z0-9]$|[A-Za-z0-9][-_/\\]$|\d[.,:]$", a):
        before = text[max(0, start - 14) : start]
        if not re.search(r"(?i)(?:tel|hp|fax|ph)[-/]$|\d{7}[,:]$|(?:\d[ -]?){7}/$", before):  # Tel/012..., or a number right after another
            return False
    return not re.match(r"[A-Za-z0-9]|[.,:]\d|[-_][A-Za-z0-9]", b) or re.match(r"[,:]\+?\d[\d -]{6}", text[end : end + 10]) is not None


# -- shapes ----------------------------------------------------------------------

_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){1,5}(?![A-Za-z0-9@])")
_IBAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?(?![A-Za-z0-9])")
_CN_ID = re.compile(r"\d{17}[\dXx]")
_NRIC = re.compile(r"[STFGMstfgm]\d{7}[A-Za-z]")
_MYKAD = re.compile(r"(?P<y>\d\d)(?P<m>\d\d)(?P<d>\d\d)(?P<gap>[ -]?)(?P<p>\d\d)(?P=gap)\d{4}")
_ID_SAID = re.compile(r"[A-Za-z]{0,2}\d(?:[ -]?\d){5,17}[A-Za-z]?")
_PLUS = re.compile(r"\+ ?(?:60[ -]?\(?0?\)?1\d[ -]?\d{3,4}[ -]?\d{4}|60[ -]?\(?0?\)?[3-9]\d?[ -]?\d{3,4}[ -]?\d{3,4}|65[ -]?\d{4}[ -]?\d{4}|86[ -]?1\d{2}[ -]?\d{4}[ -]?\d{4}|[1-9]\d{0,2}[ .-]?(?:\(\d{1,4}\)[ .-]?)?\d(?:[ .-]?\d){5,11})")
_MOBILE = re.compile(r"(?:\(?60\)?[ -]|0)1\d[ -]?\d{3,4}[ -]?\d{4}")
_LANDLINE = re.compile(r"\(?(?:0[3-79]|08\d|0[3-9])\)?[ -]?\d{3,4}[ -]?\d{3,4}")
_SG = re.compile(r"(?P<cc>\(?\+?65\)?[ -])?[3689]\d{3}(?P<gap>[ -]?)\d{4}")
_CN = re.compile(r"1[3-9]\d(?P<gap>[ -]?)\d{4}(?P=gap)\d{4}|0[1-9]\d{1,2}-\d{7,8}")
_PHONE_SAID = re.compile(r"[+(]{0,2}\d(?:[ ().-]{0,2}\d){6,13}")
_BANK_SAID = re.compile(r"\d(?:[ -]?\d){6,19}")
_CARD = re.compile(r"\d(?:[ -]?\d){12,18}")


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _a_day(d: str) -> bool:
    return bool(re.fullmatch(r"(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?:\d{4}|\d{6})?", d))


def _cn_ok(d: str) -> bool:
    total = sum(int(c) * w for c, w in zip(d[:17], (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2), strict=True))
    return d[17].upper() == "10X98765432"[total % 11] and _a_day(d[6:14])


def _nric_ok(t: str) -> bool:
    t = t.upper()
    total = sum(int(c) * w for c, w in zip(t[1:8], (2, 7, 6, 5, 4, 3, 2), strict=True)) + {"T": 4, "G": 4, "M": 3}.get(t[0], 0)
    if t[0] == "M":
        return t[8] == "KLJNPQRTUWX"[10 - total % 11]
    return t[8] == ("JZIHGFEDCBA" if t[0] in "ST" else "XWUTRQPNMLK")[total % 11]


def _mykad_ok(m: re.Match[str]) -> bool:
    month, day, place = int(m["m"]), int(m["d"]), int(m["p"])
    return 1 <= month <= 12 and 1 <= day <= 31 and 1 <= place <= 99 and place not in {0, 17, 18, 19, 20, 69, 70, 73, 80, 81, 94, 95, 96, 97}


def _iban_ok(t: str) -> bool:
    t = t.replace(" ", "")
    return 15 <= len(t) <= 34 and int("".join(str(int(c, 36)) for c in t[4:] + t[:4])) % 97 == 1


def _phone_ok(kind: str, m: re.Match[str], said: str) -> bool:
    """``kind`` is the shape it fits. Without a word that says phone, only a shape written as phones are written counts."""
    raw, d = m[0], _digits(m[0])
    apart = bool(re.search(r"[ ()-]", raw))
    if kind == "mobile":
        n = len(d) - (2 if d.startswith("60") else 1)
        return n == (10 if d[-n:].startswith("11") or d[-n:].startswith("15") and n == 10 else 9) and (d.startswith("0") or apart or said == "phone")
    if kind == "landline":
        return len(d) == (10 if d.startswith("03") else 9) and (bool(re.match(r"\(?\d+\)?[ -]", raw)) or said == "phone")
    if kind == "sg":
        return bool(m["cc"]) or said == "phone" or (bool(m["gap"]) and d[0] in "689")
    return kind == "cn" and (said == "phone" or raw[0] == "1" or apart)


# -- names -------------------------------------------------------------------------

_NAME_WORD = r"(?:[A-Z][a-z]+(?:['\u2019-][A-Za-z][a-z]+)?|[A-Z]{2,}|[A-Z]\.?(?![A-Za-z]))"
_NAME = rf"{_NAME_WORD}(?:[ ](?:(?i:bin|binti|bte?|a/l|a/p|s/o|d/o|van|de)[ ])?{_NAME_WORD}){{0,4}}"
_TITLE = r"(?:Mr|Mrs|Ms|Miss|Mdm|Madam|Dr|Encik|En|Puan|Pn|Cik|Tuan|Datuk|Datin|Dato['\u2019]?|Tan Sri|Prof|Hj|Haji|Hajah|MR|MRS|MS|MDM|ENCIK|EN|PUAN|CIK|DR)\.?"
_TITLED = re.compile(rf"(?<![A-Za-z]){_TITLE}[ ]+(?P<it>{_NAME})")
_ROLE = re.compile(
    rf"(?<![A-Za-z])(?i:attn|attention|contact(?: person| name)?|person in charge|pic|prepared by|signed by|received by|approved by|requested by|driver|pemandu|untuk perhatian|u/p|employee|staff|nama|full name|dear|hi)"
    rf"(?i:\s+name)?[ ]*(?:[:.][ ]*|[ ]+)(?:{_TITLE}[ ]+)?(?P<it>{_NAME})"
)
_CHILD_OF = re.compile(rf"(?<![A-Za-z])(?P<it>{_NAME_WORD}(?:[ ]{_NAME_WORD}){{0,3}}[ ](?i:bin|binti|bte?|a/l|a/p|s/o|d/o)[ ]{_NAME_WORD}(?:[ ]{_NAME_WORD}){{0,3}})(?![A-Za-z])")
_SURNAME = "\u738b\u674e\u5f20\u5289\u5218\u9648\u6768\u9ec4\u8d75\u5434\u5468\u5f90\u5b59\u9a6c\u6731\u80e1\u90ed\u4f55\u9ad8\u6797\u7f57\u90d1\u6881\u8c22\u5b8b\u5510\u8bb8\u97e9\u51af\u9093\u66f9\u5f6d\u66fe\u8096\u7530\u8463\u8881\u6f58\u4e8e\u848b\u8521\u4f59\u675c\u53f6\u7a0b\u82cf\u9b4f\u5415\u4e01\u4efb\u6c88\u59da\u5362\u59dc\u5d14\u949f\u8c2d\u9646\u6c6a\u8303\u91d1\u77f3\u5ed6\u8d3e\u590f\u97e6\u4ed8\u65b9\u767d\u90b9\u5b5f\u718a\u79e6\u90b1\u6c5f\u5c39\u859b\u95eb\u6bb5\u96f7\u4faf\u9f99\u53f2\u9676\u9ece\u8d3a\u987e\u6bdb\u90dd\u9f9a\u90b5\u4e07\u94b1\u4e25\u8983\u6b66\u6234\u83ab\u5b54\u5411\u6c64\u5f35\u9673\u694a\u9ec3\u8d99\u5433\u5b6b\u99ac\u8b1d\u8a31\u97d3\u9127\u8449\u8607\u9418\u8b5a\u9678"
_CJK_SAID = re.compile(r"(?:\u8054\u7cfb\u4eba|\u806f\u7d61\u4eba|\u59d3\u540d|\u6536\u4ef6\u4eba|\u6536\u8d27\u4eba|\u7ecf\u529e\u4eba|\u8d1f\u8d23\u4eba|\u53f8\u673a|\u5236\u8868|\u5ba1\u6838)[ ]*[:]?[ ]*(?P<it>[\u4e00-\u9fff]{2,4})(?![\u4e00-\u9fff])")
_CJK_TITLED = re.compile(rf"(?P<it>[{_SURNAME}][\u4e00-\u9fff]{{1,2}}?)(?=\u5148\u751f|\u5973\u58eb|\u5c0f\u59d0|\u5148\u751f|\u7ecf\u7406|\u5e08\u5085)")
_CJK_OFFICE = re.compile(r"[\u90e8\u53f8\u5ba4\u7ec4\u5e97\u5382\u5904\u79d1\u516c]$")
_COLUMN = re.compile(r"(?i)\b(?:contact|person|pic|employee|staff|worker|driver|salesman|salesperson|nama|name|full name|owner|attn)\b|\u59d3\u540d|\u8054\u7cfb\u4eba|\u5458\u5de5|\u53f8\u673a")
_COLUMN_OTHER = re.compile(r"(?i)\b(?:customer|client|supplier|vendor|company|business|item|product|part|file|sheet|account|bank|project|branch|pelanggan|pembekal|syarikat|barang|no|number|email|phone)\b|\u516c\u53f8|\u5ba2\u6237|\u54c1\u540d|\u4ea7\u54c1")
#: In a name of a business or a heading, not in the name of a person.
_NOT_A_PERSON = frozenset(
    "sdn bhd pte ltd llp plc inc corp co company syarikat perniagaan enterprise enterprises trading hardware supply supplies supplier industries industry industrial engineering services service "
    "solutions holdings group international global technology technologies tech marketing logistics transport construction kedai restoran cafe bakery shop store mart sons brothers bros and dan the of for "
    "sir madam team all customer customers sales purchasing accounts account finance department dept office manager admin hr human resources management warehouse operations reception support helpdesk "
    "total grand sub terms conditions delivery order invoice purchase quotation receipt statement note date page signature stamp bank branch malaysia singapore kuala lumpur johor penang selangor "
    "whom may concern everyone friend friends there valued partner director maintenance production quality project person name no number tel email monday tuesday wednesday thursday friday "
    "bolt nut screw steel stainless pipe valve cable paint box carton tape glove pump motor bearing washer sheet".split()
)


_BUSINESS = frozenset("sdn bhd pte ltd trading enterprise hardware supply co holdings engineering industries and sons brothers".split())


def _a_person(text: str) -> bool:
    words = [w for w in re.split(r"[ .]+", text) if w]
    low = [w.casefold().strip("'\u2019") for w in words]
    return bool(words) and not any(w in _NOT_A_PERSON for w in low) and any(len(w) > 1 for w in words) and len(text) <= 60


def _names(text: str, label: str, people: Iterable[str]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    low = text.casefold()
    for name in people:
        if name.split()[:1] and name.split()[0].casefold() not in low:
            continue
        words = name.split()
        if len("".join(words)) >= (2 if re.search(r"[\u4e00-\u9fff]", name) else 4):
            out += [m.span() for m in _look_for("name", " ".join(words)).finditer(text)]
    if _COLUMN.search(label) and not _COLUMN_OTHER.search(label):
        whole = text.strip()
        at = text.find(whole)
        titled = re.match(rf"{_TITLE}[ ]+", whole)
        core = whole[titled.end() :] if titled else whole
        if (re.fullmatch(_NAME, core) and _a_person(core) and (" " in core or titled)) or (re.fullmatch(r"[\u4e00-\u9fff]{2,4}", core) and not _CJK_OFFICE.search(core)):
            out.append((at + len(whole) - len(core), at + len(whole)))
    for rule in (_CHILD_OF, _TITLED, _ROLE):
        for m in rule.finditer(text):
            said = m["it"].split(" ")
            words = list(said)
            while words and not _a_person(" ".join(words)):
                words.pop()
            if not words or len(it := " ".join(words)) < 3:
                continue
            if any(w.casefold() in _BUSINESS for w in said[len(words) :]):
                continue  # the first half of the name of a business
            if rule is _ROLE and len(words) == 1 and re.match(r"[ ][a-z]", text[m.end("it") :]):
                continue  # "Attention: Goods once sold" is a sentence
            out.append((m.start("it"), m.start("it") + len(it)))
    out += [m.span("it") for rule in (_CJK_SAID, _CJK_TITLED) for m in rule.finditer(text) if not _CJK_OFFICE.search(m["it"])]
    return out


# -- all of it ---------------------------------------------------------------------


_DULL = re.compile(r"(?!(?:\D*\d){7})[\d.,:/ -]{1,20}")  # most cells of a table: a small number, an amount


def find(text: str, label: str = "", people: Iterable[str] = ()) -> list[Found]:
    """What points to one person, in order. ``label`` is the heading of the column when ``text`` is a cell."""
    if not text or len(text) > MAX or _DULL.fullmatch(text):
        return []
    seen = text.translate(_SAME)
    taken: list[tuple[int, int, str]] = []

    def take(kind: str, start: int, end: int) -> None:
        if not any(a < end and start < b for a, b, _ in taken):
            taken.append((start, end, kind))

    for m in _EMAIL.finditer(seen):
        take("email", m.start(), m.end() - (m[0].endswith(("-", "."))))
    for m in _IBAN.finditer(seen):
        if _iban_ok(m[0]):
            take("bank", *m.span())

    if len(re.findall(r"\d", seen)) >= 7:
        _numbers(seen, label, take)
    for a, b in _names(seen, label, people):
        take("name", a, b)
    return [Found(kind, a, b, text[a:b]) for a, b, kind in sorted(taken)]


def _numbers(seen: str, label: str, put: Callable[[str, int, int], None]) -> None:
    def each(shape: re.Pattern[str]) -> Iterator[tuple[re.Match[str], str]]:
        at = 0
        while m := shape.search(seen, at):
            at = m.start() + 1
            if _free(seen, *m.span()):
                at = m.end()
                yield m, _said(seen, m.start(), label)

    for m, said in each(_CN_ID):
        if said == "id" or (said != "other" and _cn_ok(m[0])):
            put("id", *m.span())
    for m, said in each(_NRIC):
        if said != "other" and (_nric_ok(m[0]) or said == "id"):
            put("id", *m.span())
    for m, said in each(_ID_SAID):
        if said == "id":
            put("id", *m.span())
    for m, said in each(_CARD):
        if said in {"", "card", "phone"} and secret_mask._is_card(m, label):
            put("card", *m.span())
    for m, said in each(_BANK_SAID):
        if said == "bank" and not _a_day(_digits(m[0])) or (said == "card" and len(_digits(m[0])) >= 13):
            put("bank" if said == "bank" else "card", *m.span())
    for m, _ in each(_PLUS):
        if 8 <= len(_digits(m[0])) <= 15:
            put("phone", *m.span())
    for m, said in each(_MYKAD):
        if said not in {"other", "phone"} and _mykad_ok(m) and not _a_day(_digits(m[0])):
            put("id", *m.span())
    for kind, shape in (("mobile", _MOBILE), ("landline", _LANDLINE), ("cn", _CN), ("sg", _SG)):
        for m, said in each(shape):
            if said not in {"other", "id", "bank", "card"} and not _UNIT.match(seen, m.end()) and _phone_ok(kind, m, said):
                put("phone", *m.span())
    for m, said in each(_PHONE_SAID):
        if said == "phone" and not _UNIT.match(seen, m.end()) and not _a_day(_digits(m[0])) and 7 <= len(_digits(m[0])) <= 14:
            put("phone", *m.span())


# -- covering ------------------------------------------------------------------------


def _core(text: str) -> str:
    """A phone without its country and first zero, so that +60 12-345 6789 and 012-3456789 are one."""
    d = _digits(text)
    for cc, sizes in (("60", (8, 9, 10)), ("65", (8,)), ("86", (10, 11))):
        if d.startswith(cc) and len(d) - 2 in sizes and (text.lstrip("( ").startswith(("+", cc))):
            return d[2:]
    return d[1:] if d.startswith("0") and len(d) >= 9 else d


def _look_for(kind: str, value: str) -> re.Pattern[str]:
    """Every way the same thing may stand in the file."""
    value = value.translate(_SAME).strip()
    if kind in {"phone", "id", "bank", "card"}:
        gap = r"[\s.()\-]{0,3}"
        if kind == "phone":
            return re.compile(rf"(?<![A-Za-z0-9])[+(]{{0,2}}(?:(?:60|65|86){gap})?\(?0?{gap}{gap.join(_core(value))}(?![A-Za-z0-9])")
        return re.compile(rf"(?<![A-Za-z0-9]){gap.join(re.escape(c) for c in re.sub(r'[^A-Za-z0-9]', '', value))}(?![A-Za-z0-9])", re.I)
    words = r"\s+".join(re.escape(w) for w in value.split())
    edge = r"[A-Za-z0-9]"
    return re.compile((rf"(?<!{edge})" if re.match(edge, value) else "") + words + (rf"(?!{edge})" if re.search(rf"{edge}$", value) else ""), re.I)


def same(kind: str, value: str) -> str:
    """One key for one thing, however it is written."""
    value = value.translate(_SAME)
    if kind == "phone":
        return f"phone:{_core(value)}"
    if kind in {"id", "bank", "card"}:
        return f"{kind}:{re.sub(r'[^A-Za-z0-9]', '', value).upper()}"
    return f"{kind}:{' '.join(value.split()).casefold()}"


class Cover:
    """What a person chose to cover, ready to be used on any text of the file. The same thing gets the same label everywhere."""

    def __init__(self, picks: Sequence[tuple[str, str]]) -> None:
        self.rules: list[tuple[re.Pattern[str], str, str, bool]] = []  # shape, what it says, a piece that must be there, whether that is digits
        self.count = 0
        asked = [p for p in dict.fromkeys(picks) if p[0] in SAYS and p[1].strip()]
        numbers: dict[str, int] = {}
        says: dict[tuple[str, str], int] = {}
        for pick in asked:  # numbered in the order they stand in the file
            says[pick] = numbers[pick[0]] = numbers.get(pick[0], 0) + 1
        for kind, value in sorted(asked, key=lambda p: -len(p[1])):  # looked for with the longest first: "Tan Wei Ming" before "Tan"
            number = kind in {"phone", "id", "bank", "card"}
            sign = _core(value) if kind == "phone" else _digits(value) if number else value.translate(_SAME).split()[0].casefold()
            self.rules.append((_look_for(kind, value), f"[{SAYS[kind]} {says[kind, value]}]", sign, number))

    def spans(self, text: str) -> list[tuple[int, int, str]]:
        out: list[tuple[int, int, str]] = []
        seen = text.translate(_SAME)
        low, digits = seen.casefold(), _digits(seen)
        for shape, says, sign, number in self.rules:
            if sign not in (digits if number else low):  # a list of customers has thousands of both
                continue
            out += [(*m.span(), says) for m in shape.finditer(seen) if not (number and not _free(seen, *m.span())) and not any(a < m.end() and m.start() < b for a, b, _ in out)]
        return sorted(out)

    def text(self, text: str) -> str:
        parts, at = [], 0
        for a, b, says in self.spans(text):
            parts += [text[at:a], says]
            at = b
            self.count += 1
        return "".join([*parts, text[at:]])
