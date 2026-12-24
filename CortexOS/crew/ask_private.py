"""What of a chat's files does not go out in a search for the web: names of people and companies, emails, phones, identity and order
numbers, addresses, and amounts. ``held_in(query, books, asked)`` gives those that a search holds and the person did not type in the question.

Found by fixed rules: the headings of columns (name, staff, customer, supplier, nama, pelanggan and their Chinese words), the rules of
``file_private`` for text, the endings of company names, and amounts compared as numbers, so 8123.45 is 8,123.45. Rules miss things.
Other words of a file, a product or a city, may go out, and the page says so.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING

from CortexOS.crew import ask_figures, file_private, gather_clean, web_find

if TYPE_CHECKING:
    from CortexOS.crew.ask_read import Book

_NAMED = re.compile(
    r"(?i)\b(?:names?|full ?name|staff|employees?|workers?|customers?|clients?|suppliers?|vendors?|compan(?:y|ies)|contacts?|persons?|pic|attn|attention|drivers?|sales ?(?:man|person|rep)|agents?|buyers?|sellers?|owners?|directors?|managers?|"
    r"tenants?|landlords?|patients?|students?|members?|guests?|debtors?|creditors?|payees?|payers?|bill(?:ed)? to|ship(?:ped)? to|sold to|consignees?|shippers?|senders?|recipients?|receivers?|beneficiar(?:y|ies)|partners?|contractors?|account holder|"
    r"nama|pelanggan|pembekal|syarikat|kakitangan|pekerja|pemandu|penerima|penghantar|pengarah|pengurus|pemilik|penyewa|ahli|wakil)\b"
    "|\u59d3\u540d|\u540d\u5b57|\u5ba2\u6237|\u5ba2\u6236|\u987e\u5ba2|\u4f9b\u5e94\u5546|\u4f9b\u61c9\u5546|\u516c\u53f8|\u8054\u7cfb\u4eba|\u806f\u7d61\u4eba|\u5458\u5de5|\u54e1\u5de5|\u804c\u5458|\u53f8\u673a|\u6536\u4ef6\u4eba|\u6536\u8d27\u4eba|\u4e1a\u52a1\u5458|\u8d1f\u8d23\u4eba|\u7ecf\u529e\u4eba"
    "|\u4ed8\u6b3e\u4eba|\u6536\u6b3e\u4eba|\u4e70\u65b9|\u5356\u65b9|\u7532\u65b9|\u4e59\u65b9|\u5382\u5546|\u5ee0\u5546|\u5f80\u6765\u5355\u4f4d|\u8d2d\u8d27\u5355\u4f4d|\u5355\u4f4d\u540d\u79f0"
)
_NOT_NAMED = re.compile(
    r"(?i)\b(?:products?|items?|parts?|goods|barang|produk|files?|sheets?|types?|groups?|categor(?:y|ies)|status|ratings?|count|number of|no of|since|date|notes?|remarks?|jenis|city|country|state|bank name|brand|model)\b|\u4ea7\u54c1|\u54c1\u540d|\u5546\u54c1|\u7c7b\u578b|\u6570\u91cf|\u65e5\u671f|\u5907\u6ce8|\u7c7b\u522b"
)
_WHERE = re.compile(r"(?i)\b(?:address|alamat|street|jalan)\b|\u5730\u5740|\u4f4f\u5740")
_NOBODY = frozenset("cash|walk in|walkin|others|other|total|misc|na|nil|none|retail|online|various|tunai|lain lain|unknown|new|tbc".split("|"))
_FIRM = re.compile("(?:[A-Z][\\w&'.-]*[ \t]+){1,5}(?i:sdn\\.?[ \t]*bhd|berhad|pte\\.?[ \t]*ltd|enterprise|trading|limited|ltd|llc|inc|corp(?:oration)?|gmbh)\\b|[\u4e00-\u9fff]{2,14}(?:\u6709\u9650\u516c\u53f8|\u516c\u53f8|\u5546\u884c|\u5382)")
_ROAD = r"(?:Jalan|Jln\.?|Lorong|Lrg\.?|Persiaran|Lebuhraya|Lebuh|Taman|Tmn\.?|Kampung|Lengkok|Medan)"
_PLACE = re.compile(
    rf"(?:(?:No\.?|Lot|Blk|Block|Unit)?[ ]?[A-Z]?\d[\w/-]*,?[ ]+)?{_ROAD}[ ]+[^\n|,;]{{2,50}}|(?:(?:Blk|Block|Unit|Lot|No\.?)[ ])?#?\d[\w/-]*,?[ ]+(?:[A-Z][\w'.-]*[ ]+){{1,4}}(?:Road|Rd|Street|St|Avenue|Ave|Drive|Dr|Lane|Crescent|Close|Way|Boulevard|Blvd|Link|Walk)\b[^\n|;]{{0,40}}"
    "|[\u4e00-\u9fff]{2,12}(?:\u7701|\u5e02|\u533a|\u53bf|\u93ae|\u9547)[\u4e00-\u9fff]{1,20}(?:\u8def|\u8857|\u9053|\u5df7)(?:\\d+\u53f7?)?"
)
_ROADS = frozenset("jalan jln lorong lrg persiaran lebuhraya lebuh taman tmn kampung lengkok medan".split())
_CODE = re.compile(r"(?<![a-z0-9])[a-z0-9]+(?:[-/._][a-z0-9]+)*(?![a-z0-9])")
_STANDARD = re.compile(r"(?i)\b(?:iso|iec|en|astm|din|jis|bs|ms|gb(?:/t)?|ansi|ieee|ral|hs(?: code)?)[ -]?$")
_BEFORE = frozenset(
    "from to dear by the at for with and of our your their a an as in on per via attn hi re between under against supplier customer vendor client buyer seller invoice quotation quote order receipt letter contract agreement payment price "
    "regards sincerely daripada kepada untuk oleh dari pembekal pelanggan invois".split()
)
_JOINS = frozenset("bin binti bte bt mr mrs ms miss mdm madam dr encik en puan pn cik tuan datuk datin dato".split())


@dataclass
class Private:
    """What one file holds of this, ready to be looked for in a search."""

    record: web_find.Record = field(default_factory=web_find.Record)
    people: dict[frozenset[str], str] = field(default_factory=dict)  # the words of a name, in any order
    first: dict[str, str] = field(default_factory=dict)  # one word of a name that is long enough to point to it
    codes: dict[str, str] = field(default_factory=dict)
    known: ask_figures.Known = field(default_factory=ask_figures.Known)

    def name(self, text: str) -> None:
        text = " ".join(text.split())[:120]
        words = web_find._key(text)
        if not any(c.isalpha() for c in text) or " ".join(words) in _NOBODY:
            return
        self.record.name(text, "customer")
        if file_private._a_person(text) and not _FIRM.search(text):
            own = [w for w in words if w not in _JOINS and len(w) > 1]
            if len(own) > 1:
                self.people[frozenset(own)] = text
                for w in own:
                    if len(w) >= 4 and w.isalpha() and w not in web_find._COMMON:
                        self.first.setdefault(w, text)

    def firm(self, text: str) -> None:
        """Words in front of it that do not belong to it are taken off: "From Falcon Berhad"."""
        words = text.split()
        while len(words) > 2 and words[0].casefold().strip(".") in _BEFORE:
            words = words[1:]
        self.record.name(" ".join(words), "customer")

    def place(self, text: str) -> None:
        words = web_find._key(text)[:12]
        if web_find._CJK.search(text):
            self.record.solid.append(("".join(words), text, "address"))
            return
        for n, word in enumerate(words[:-1]):
            if word in _ROADS and not words[n + 1].isdigit():  # the name of the road alone
                self.record._put(words[n : n + 2], text[:80], "address")
        for n in range(len(words) - 2):
            if any(len(w) > 2 and not w.isdigit() for w in words[n : n + 3]):
                self.record.streets[tuple(words[n : n + 3])] = text[:80]

    def text(self, text: str, label: str = "") -> None:
        for f in file_private.find(text, label):
            if f.kind == "name":
                self.name(f.text)
            elif f.kind == "email":
                self.record.emails.add(f.text.casefold())
            elif f.kind == "phone":
                self.record.phones[re.sub(r"\D", "", f.text)[-8:]] = f.text
            else:
                self.codes[_bare(f.text)] = f.text


def _bare(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def _codes(text: str) -> Iterable[tuple[str, str]]:
    """Numbers of papers and people: INV-1003, 880101-14-5566. No date, no amount."""
    for m in _CODE.finditer(text.casefold()):
        digits = sum(c.isdigit() for c in m[0])
        if digits >= 4 and (re.search(r"[a-z]", m[0]) or (digits >= 9 and "-" in m[0])) and not ask_figures._PRICED.fullmatch(m[0]) and not ask_figures._COUNTED.fullmatch(m[0]):
            yield _bare(m[0]), m[0]


def of(book: Book) -> Private:
    out = Private()
    for page in book.read.pages:
        out.text(page.text)
        out.known.add(page.text)
        for m in _FIRM.finditer(page.text):
            out.firm(m[0])
        for m in _PLACE.finditer(page.text):
            out.place(m[0])
    for n, table in enumerate(book.read.tables):
        typed, values = book.typed(n)
        for i, label in enumerate(table.labels or table.columns):
            cells = list(dict.fromkeys(c for row in table.rows if (c := row[i])))
            if typed.types[i] == "REAL":
                for v in {v for v in values[i] if v is not None}:
                    out.known.numbers.setdefault(abs(Decimal(repr(v))).normalize(), set()).add(ask_figures.Seen())
                if not re.search(r"(?i)phone|tel|mobile|\bic\b|contact|\bhp\b|\u7535\u8bdd|\u624b\u673a", label):
                    continue
            said = label.replace("_", " ")
            named = gather_clean.is_party(label) or bool(_NAMED.search(said) and not _NOT_NAMED.search(said))
            for cell in cells:
                if named:
                    out.name(cell)
                if _WHERE.search(said):
                    out.place(cell)
                out.text(cell, said)
            solid = " \u00a6 ".join(cells)
            for m in _FIRM.finditer(solid):
                out.firm(m[0])
            for m in _PLACE.finditer(solid):
                out.place(m[0])
            out.known.add("\n".join(c for c in cells if re.search(r"\d", c)), words=False)
    whole = book.solid
    out.record.emails.update(web_find._EMAIL.findall(whole))
    for digits in re.findall(r"\+?\d[\d\s().-]{5,18}\d", whole):
        bare = re.sub(r"\D", "", digits)
        if len(bare) >= 9:
            out.record.phones.setdefault(bare[-8:], digits)
    for bare, code in _codes(whole):
        out.codes.setdefault(bare, code)
    return out


def _amounts(query: str, held: Private, typed: ask_figures.Known) -> Iterable[str]:
    for f in ask_figures.figures(query):
        if f.kind != "number" or f.percent or typed.has(f) or _STANDARD.search(query[: f.start]):
            continue
        value, step = f.values[0]
        if not (f.money or step != 1 or value >= 1000):  # 500 boxes is no secret, RM 500 may be one
            continue
        near = [v for v, _ in held.known._near(value, step)]
        if any(v == value or step <= 1 for v in near):
            yield f.said


def held_in(query: str, books: Sequence[Book], asked: str) -> list[str]:
    """What this search would carry out of the files, unless the person typed it in the question."""
    said, own = web_find._key(query), set(web_find._key(asked))
    typed = ask_figures.Known()
    typed.add(asked)
    typed_codes, typed_solid = {bare for bare, _ in _codes(asked)}, "".join(web_find._key(asked))
    out: list[str] = []
    for book in books:
        held = book.private()
        by_hand = {h["text"] for h in held.record.look(asked)}
        for h in held.record.look(query):
            # A name of which only one word was typed goes out with that word and no more.
            words = set(web_find._key(h["text"])) & set(said)
            if h["text"] in by_hand and words <= own | {w for w in words if web_find._CJK.search(w) and w in typed_solid}:
                continue
            out.append(h["text"])
        out += [name for words, name in held.people.items() if words <= set(said) and not words <= own]
        out += [held.first[w] for w in said if w in held.first and w not in own]
        out += [code for bare, code in _codes(query) if bare in held.codes and bare not in typed_codes]
        out += _amounts(query, held, typed)
    return list(dict.fromkeys(out))
