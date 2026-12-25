"""Mail that wants money to go somewhere else, or that is not from who it says. By rule, no model.

A warning costs the reader a phone call; a missed one can cost the company its bank balance. So the rules look for the
few things such a mail has to say, and at who really sent it. Nothing here says that a mail is safe.

``Authentication-Results`` is believed only when the person's own mail server wrote it: the topmost one, with that
server's name. A sender can put the same header in, so a "pass" never takes a warning away, and only a "fail" counts.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

CALL = "Call them on a number you already have before you pay or answer."

_BANK = re.compile(
    r"\b(?:bank(?:ing)?\s+(?:account|a/c|details?|info(?:rmation)?|coordinates)|(?:account|a/c)\s+(?:number|no\b|details?)|(?:payment|remittance|settlement|beneficiary)\s+(?:details?|account|information|instructions?)|beneficiary|iban|swift code|(?:this|following) (?:\w+ )?account|our\s+(?:\w+\s+)?account|(?:new|different|another|updated)\s+(?:bank\s+)?account|(?:switched|changed|changing|moved) (?:\w+ )?banks?"
    r"|akaun\s+(?:bank|syarikat|baharu|baru|kami)|(?:nombor|no\.?)\s+akaun|butiran\s+(?:bank|akaun|pembayaran)|maklumat\s+(?:bank|akaun|pembayaran))\b"
    r"|(?:\u94f6\u884c|\u9280\u884c|\u6536\u6b3e|\u6c47\u6b3e|\u532f\u6b3e|\u4ed8\u6b3e)(?:\u8d26\u6237|\u5e33\u6236|\u8d26\u53f7|\u5e10\u53f7|\u5e33\u865f|\u5e10\u6237|\u8cec\u6236|\u8d44\u6599|\u4fe1\u606f|\u8cc7\u6599|\u4eba)|(?:\u65b0|\u6211\u4eec\u7684|\u6211\u53f8|\u6211\u65b9|\u53e6\u4e00\u4e2a|\u53e6\u5916\u4e00\u4e2a|\u522b)(?:\u7684)?(?:\u8d26\u6237|\u8d26\u53f7|\u5e33\u6236|\u5e33\u865f|\u5e10\u53f7|\u5e10\u6237)", re.I)
_CHANGED = re.compile(
    r"\b(?:changed?|changing|new|updated?|revised|different|another|no longer|instead of|instead|replac\w+|switch\w*|moved to|closed|under audit|effective immediately|baharu|baru|bertukar|ditukar|tukar|menukar|berubah|perubahan|dikemas\s?kini|kemas\s?kini|tidak lagi|ditutup)\b"
    r"|\u66f4\u6539|\u53d8\u66f4|\u8b8a\u66f4|\u66f4\u65b0|\u66f4\u6362|\u66f4\u63db|\u65b0|\u6539\u4e3a|\u6539\u5230|\u6539\u6210|\u505c\u7528|\u6362\u4e86|\u53e6\u4e00\u4e2a|\u53e6\u5916", re.I)
#: An account that is a person's job or a sign-in, not one at a bank.
_PERSON = re.compile(r"\baccounts? (?:manager|executive|team|department|assistant)\b|\bpengurus akaun\b|\u5ba2\u6237\u7ecf\u7406", re.I)
_SAME = re.compile(r"\b(?:not|never|hasn'?t|haven'?t|didn'?t|won'?t|no)\s+(?:\w+\s+){0,2}chang|\b(?:un|not )changed|\b(?:remains?|stays?|is|are|still) (?:the )?(?:same|as before)|\b(?:tidak|belum|tiada)\s+(?:\w+\s+)?(?:berubah|bertukar|perubahan|ditukar)|\bmasih sama|\u6ca1\u6709?(?:\u53d8|\u66f4)|\u6c92\u6709?(?:\u8b8a|\u66f4)|\u4e0d\u53d8|\u4e0d\u8b8a", re.I)
#: They ask for ours. A supplier who pays us does that.
_YOURS = re.compile(r"\byour\s+(?:\w+\s+){0,2}(?:bank|account|a/c|beneficiary|payment details|remittance)|\bakaun\s+(?:bank\s+)?(?:anda|tuan|puan|syarikat anda)|(?:nombor|no\.?) akaun (?:anda|tuan|puan)|(?:\u8d35\u53f8|\u8cb4\u53f8|\u8d35\u516c\u53f8|\u4f60\u4eec|\u4f60\u5011|\u60a8)(?:\u7684|\u6700)*(?:\u65b0\u7684?)?(?:\u94f6\u884c|\u9280\u884c|\u6536\u6b3e|\u8d26|\u5e33|\u5e10)", re.I)
_PAY = re.compile(r"\b(?:pay(?:ment)?|transfer|wire|remit(?:tance)?|bank[- ]?in|deposit|bayar(?:an|kan)?|pindahan|pindahkan (?:wang|duit)|masukkan (?:wang|duit))\b|\u4ed8\u6b3e|\u8f6c\u8d26|\u8f49\u5e33|\u8f49\u8cec|\u6c47\u6b3e|\u532f\u6b3e|\u6253\u6b3e|\u6c47\u8fc7\u6765", re.I)
_NOW = re.compile(r"\b(?:urgent(?:ly)?|immediately|right away|right now|asap|at once|within (?:the|an|one|\d+) hours?|before (?:noon|lunch|the bank closes)|segera|sekarang juga|hari ini juga|secepat mungkin|kecemasan)\b|\u7d27\u6025|\u7dca\u6025|\u9a6c\u4e0a|\u99ac\u4e0a|\u7acb\u5373|\u7acb\u523b|\u7acb\u5373|\u8d76\u5feb|\u4eca\u5929\u5185", re.I)
#: Why nobody should ask back. An ordinary reminder has no need of it.
_HUSH = re.compile(
    r"\b(?:confidential|between us|keep (?:this|it) (?:quiet|private|to yourself)|do(?:n'?t| not) (?:tell|call|discuss|mention|inform)|can(?:'?t|not) (?:talk|take calls?|be reached|speak|pick up)|in a meeting|no calls?|only (?:reply|answer) by (?:e-?mail)|phone (?:is|was) (?:off|broken|lost)"
    r"|rahsia|sulit|jangan (?:beritahu|telefon|hubungi|bincang)|(?:sedang|dalam) (?:ber)?mesyuarat|tidak (?:boleh|dapat) (?:bercakap|jawab)|telefon (?:rosak|hilang))\b"
    r"|\u4fdd\u5bc6|\u4e0d\u8981(?:\u544a\u8bc9|\u6253\u7535\u8bdd|\u58f0\u5f20)|\u522b(?:\u544a\u8bc9|\u6253\u7535\u8bdd)|\u5f00\u4f1a|\u958b\u6703|\u4e0d\u65b9\u4fbf(?:\u63a5\u7535\u8bdd|\u8bf4\u8bdd|\u901a\u8bdd)|\u624b\u673a\u574f", re.I)
_CARDS = re.compile(r"\b(?:gift\s?cards?|(?:i-?tunes|google play|steam|amazon|razer gold|apple) (?:gift )?(?:cards?|vouchers?|codes?)|kad hadiah|baucar hadiah)\b|\u793c\u54c1\u5361|\u79ae\u54c1\u5361|\u5145\u503c\u5361|\u70b9\u5361|\u9ede\u6578\u5361|\u8d2d\u7269\u5361", re.I)
_BUY = re.compile(r"\b(?:buy|purchase|get me|pick up|need (?:\w+ ){0,3}(?:cards?|vouchers?)|scratch|send (?:me )?(?:the |a )?(?:codes?|photos?|pictures?)|beli(?:kan)?|gores|hantar kod)\b|\u4e70|\u8cb7|\u8d2d\u4e70|\u522e\u5f00|\u522e\u958b|\u5bc6\u7801\u53d1", re.I)

_TWO = frozenset("com co org net edu gov ac sch or ne go mil biz".split())
_FREE = frozenset("gmail.com googlemail.com outlook.com hotmail.com live.com yahoo.com ymail.com icloud.com me.com aol.com proton.me protonmail.com gmx.com mail.com zoho.com qq.com 163.com 126.com sina.com foxmail.com".split())
#: Letters that pass for others, from the alphabets a name server takes.
_PASS_FOR = str.maketrans({
    "0": "o", "1": "i", "3": "e", "5": "s", "7": "t", "8": "b", "9": "g", "$": "s", "|": "i", "\u0430": "a", "\u0435": "e", "\u043e": "o", "\u0440": "p", "\u0441": "c", "\u0445": "x", "\u0443": "y",
    "\u0456": "i", "\u0458": "j", "\u04cf": "i", "\u0501": "d", "\u0261": "g", "\u026f": "w", "\u03bf": "o", "\u03b1": "a", "\u03bd": "v", "\u0131": "i", "\u0142": "l",
})  # fmt: skip


def site(domain: str) -> str:
    """The part of a domain that somebody buys: ``mail.limandsons.com.my`` is ``limandsons.com.my``."""
    parts = domain.lower().strip(".").split(".")
    if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in _TWO:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _name(domain: str) -> str:
    return site(domain).split(".")[0]


def _seems(name: str) -> str:
    """What a hurried eye reads: 1imandsons, l\u00edmandsons and lirnandsons all read as one name."""
    if name.startswith("xn--"):
        try:
            name = name.encode("ascii").decode("idna")
        except UnicodeError:
            pass
    plain = "".join(c for c in unicodedata.normalize("NFKD", name.lower()) if not unicodedata.combining(c)).translate(_PASS_FOR)
    return plain.replace("rn", "m").replace("vv", "w").replace("cl", "d").replace("l", "i").replace("-", "").replace("_", "")


def _near(a: str, b: str) -> bool:
    """One letter more, less, other, or two that changed places."""
    if abs(len(a) - len(b)) > 1 or a == b:
        return a == b
    if len(a) == len(b):
        off = [i for i in range(len(a)) if a[i] != b[i]]
        return len(off) == 1 or (len(off) == 2 and off[1] == off[0] + 1 and a[off[0]] == b[off[1]] and a[off[1]] == b[off[0]])
    if len(a) > len(b):
        a, b = b, a
    i = next((i for i in range(len(a)) if a[i] != b[i]), len(a))
    return a[i:] == b[i + 1 :]


@lru_cache(maxsize=50_000)
def looks_like(domain: str, known: frozenset[str]) -> str:
    """The known domain this one could be taken for, or nothing. A known one is never a look-alike."""
    mine = site(domain)
    sites = {site(k) for k in known} - _FREE
    if not mine or mine in sites or mine in _FREE:
        return ""
    name = _name(mine)
    for other in sorted(sites):
        real = _name(other)
        if len(real) < 5:  # too short to say anything: abc and abd are two companies
            continue
        if name == real:  # limandsons.co for limandsons.com. A company's own office abroad does this too, once
            return other
        a, b = _seems(name), _seems(real)
        if a == b or (len(b) >= 7 and _near(a, b)) or (len(b) >= 7 and re.fullmatch(rf"{re.escape(real)}-?(?:billing|accounts?|payments?|finance|invoices?|group|office|mail|secure|sg|my|asia)", name)):
            return other
    return ""


@dataclass(frozen=True)
class Known:
    """Who the company knows: customers' and people's names and addresses, and the sites (see ``site``) it writes to, its own among them."""

    addresses: Mapping[str, str] = field(default_factory=dict)  # address: name of the customer
    people: Mapping[str, str] = field(default_factory=dict)  # name in small letters: address
    domains: frozenset[str] = frozenset()


def failed(heads: Mapping[str, Sequence[str]], servers: Iterable[str]) -> str:
    """What the person's own mail server says was wrong with the sender, or nothing."""
    trusted = {site(s) for s in servers if s}
    for name, own in (("gmail.com", "google.com"), ("googlemail.com", "google.com"), ("office365.com", "outlook.com"), ("me.com", "icloud.com")):
        if name in trusted:
            trusted.add(own)
    for text in heads.get("authentication-results", []):
        flat = " ".join(re.sub(r"\([^()]*\)", " ", text).split()).lower()
        first = flat.split(";")[0].strip().split(" ")[0]
        unnamed = "=" in first  # Microsoft leaves its name out
        if not (site(first) in trusted if not unnamed else "outlook.com" in trusted):
            continue
        said = dict(reversed([(m[1], m[2]) for m in re.finditer(r"\b(spf|dkim|dmarc)\s*=\s*([a-z]+)", flat)]))
        if said.get("dmarc") == "fail":
            return "dmarc"
        if "dmarc" not in said or said["dmarc"] in {"none", "temperror", "permerror"}:
            if said.get("spf") == "fail" and said.get("dkim") != "pass":
                return "spf"
            if said.get("dkim") == "fail" and said.get("spf") != "pass":
                return "dkim"
        return ""  # only the topmost one it wrote
    return ""


def receiver(heads: Mapping[str, Sequence[str]]) -> str:
    """The server that took the mail in: the ``by`` of the topmost line that names one."""
    for line in heads.get("received", [])[:2]:
        found = re.search(r"\bby\s+((?:[a-z0-9-]+\.)+[a-z]{2,})\b", line, re.I)
        if found:
            return found[1].lower()
    return ""


def _sentences(text: str) -> list[str]:
    flat = re.sub(r"[ \t\u00a0]+", " ", text)
    return [s.strip() for s in re.split(r"(?<=[.!?\u3002\uff01\uff1f;\uff1b])\s*(?=\S)|\n\s*\n|\n(?=[-*\u2022\d])", flat) if s.strip()]


def about_money(subject: str, text: str, *, known: bool) -> list[tuple[str, str]]:
    """``(kind, sentence)`` for what the words ask."""
    out = []
    parts = [subject, *_sentences(re.sub(r"(?<!\n)\n(?!\n)", " ", text))]
    whole = f"{subject}\n{text}"
    for part in (_PERSON.sub(" ", p) for p in parts):
        if _BANK.search(part) and _CHANGED.search(part) and not _SAME.search(part) and not _YOURS.search(part):
            out.append(("bank", "It says that the bank account to pay into has changed. That is the most common payment fraud, also from a real address that was broken into."))
            break
    hush = bool(_HUSH.search(whole))
    if not out and any(_PAY.search(p) and _NOW.search(p) for p in parts) and (hush or not known) and not _reminder(whole):
        out.append(("urgent", "It wants money sent at once" + (" and gives a reason why you should not call." if hush else ", and the sender is not in your records.")))
    if any(_CARDS.search(p) and _BUY.search(p) for p in parts) or _CARDS.search(whole) and hush:
        out.append(("cards", "It asks for gift cards or their codes. No company pays that way."))
    return out


def _reminder(text: str) -> bool:
    """An unpaid invoice with its number is a reminder, also when it is pressing. A changed account is looked at before this."""
    return bool(re.search(r"\b(?:overdue|outstanding|past due|reminder|tertunggak|peringatan|belum dijelaskan)\b|\u903e\u671f|\u50ac\u6b3e|\u672a\u4ed8", text, re.I) and re.search(r"\b(?:inv\w*|invoi[cs]e?|invois|statement|penyata|PO)\b[\s.:#-]*[A-Z]*[-/]?\d{2,}|\u53d1\u7968|\u767c\u7968", text, re.I)) and not _HUSH.search(text)


def look(row: Mapping[str, Any], known: Known, *, reply_to: Sequence[str] = ()) -> list[dict[str, str]]:
    """Every reason to stop and call, for one mail that came in. ``row`` has from_name, from_addr, subject, new, auth and bulk."""
    address = str(row["from_addr"]).lower()
    domain = address.rsplit("@", 1)[-1] if "@" in address else ""
    customer = known.addresses.get(address, "")
    out = [{"kind": k, "text": t} for k, t in about_money(row["subject"], row["new"] or row["text"], known=bool(customer) or site(domain) in known.domains - _FREE)]
    if row["auth"]:
        out.append({"kind": "auth", "text": f"Your mail server could not confirm that it really comes from {domain or 'its sender'}."})
    twin = looks_like(domain, known.domains)
    if twin:
        out.append({"kind": "twin", "text": f"It comes from {domain}, which looks like {twin}, the one you know, but is another."})
    shown = " ".join(str(row["from_name"]).split()).casefold()
    real = known.people.get(shown, "")
    if real and not twin and site(real.rsplit("@", 1)[-1]) != site(domain) and address not in known.addresses and site(domain) not in known.domains - _FREE:
        out.append({"kind": "name", "text": f"The name is {row['from_name']}, but you know them at {real}, not at {domain or 'this address'}."})
    said_name = re.findall(r"[\w.+-]+@((?:[\w-]+\.)+[a-z]{2,})", str(row["from_name"]).lower())
    if said_name and site(said_name[0]) != site(domain):
        out.append({"kind": "name", "text": f"It shows the address of {said_name[0]} as its name, but it comes from {domain}."})
    for other in reply_to:
        place = other.lower().rsplit("@", 1)[-1]
        if site(place) == site(domain) or other.lower() in known.addresses:
            continue
        twin = looks_like(place, known.domains) or looks_like(place, frozenset({domain}))
        if customer or twin:
            out.append({"kind": "reply", "text": f"Answers would go to {other}, not to {address}" + (f", the address you know for {customer}." if customer else ".")})
            break
    return out
