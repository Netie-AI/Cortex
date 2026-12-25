"""What a mail wants the person to decide, as two or three choices, and what a draft may never promise.

Netie does not know if Wednesday is free or if 5% off is fine. So a question that wants a date, a price, a discount or a
yes is not answered: the draft has a gap there, and each choice is a sentence that fills it when the person presses it. A draft
with a gap cannot be sent. The one exception is a question whose date or figure stands in what the company itself wrote
down: a note, a figure, or a mail it sent. A next step or a task is a wish and answers nothing.

Everything here is by rule. The model never sees the choices and cannot make one.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from CortexOS.crew import mail_draft
from CortexOS.crew.mail_draft import Source
from CortexOS.crew.mail_read import line

MOST = 3
_ASK = re.compile(r"[?\uff1f]|\b(?:can|could|would|will|may|shall|do|are|is) (?:you|we|i|it|this|that)\b|\b(?:please|kindly) (?:confirm|approve|agree|let (?:me|us) know if)|\bis it possible\b|\b(?:boleh(?:kah)?|adakah|mohon (?:sahkan|pengesahan|kelulusan)|sila sahkan|setuju(?:kah)?)\b|\u53ef\u4ee5\u5417|\u53ef\u5426|\u80fd\u5426|\u80fd\u4e0d\u80fd|\u662f\u5426|\u53ef\u4e0d\u53ef\u4ee5|\u8bf7\u786e\u8ba4|\u8acb\u78ba\u8a8d|\u5417|\u55ce", re.I)
_DISCOUNT = re.compile(r"\b(?:discount|cheaper|(?:better|lower|best|special|reduce(?: the)?) price|price match|\d+\s?% (?:off|less)|diskaun|potongan(?: harga)?|kurang(?:kan)? harga|harga (?:lebih )?(?:murah|rendah|istimewa))\b|\u6298\u6263|\u4fbf\u5b9c|\u4f18\u60e0|\u512a\u60e0|\u6253\u6298|\u964d\u4ef7", re.I)
_PRICE = re.compile(r"\b(?:price|cost|rate|fee|quot(?:e|ation)|harga|kos|sebut harga)\b|\u4ef7\u683c|\u50f9\u683c|\u5355\u4ef7|\u62a5\u4ef7|\u5831\u50f9|\u591a\u5c11\u94b1|\u8d39\u7528", re.I)
_YES = re.compile(r"\b(?:agree|approve|accept|confirm|ok(?:ay)? (?:with|for)|fine with|happy with|can we|could we|may we|shall we|can i|could i|may i|is it possible|allow|go ahead|include|credit terms?|refund|return|replace|cancel|exchange|setuju|sahkan|kelulusan|luluskan|dibenarkan|termasuk|boleh kami|boleh saya|boleh kita|batal(?:kan)?|tukar|pulangkan)\b|\u540c\u610f|\u6279\u51c6|\u786e\u8ba4|\u78ba\u8a8d|\u53ef\u5426|\u80fd\u5426|\u53ef\u4ee5|\u80fd\u4e0d\u80fd|\u5305\u62ec|\u5305\u542b|\u9000\u8d27|\u9000\u6b3e|\u53d6\u6d88|\u6539\u5230|\u6539\u4e3a", re.I)
#: Sending a paper again, or calling back, is work and not a decision.
_ERRAND = re.compile(r"\b(?:send|resend|forward|share|attach|call|email|tell me who|let me know when|hantar|kirim|telefon|kongsi)\b|\u53d1\u7ed9|\u53d1\u4e00|\u5bc4|\u9644\u4e0a|\u6253\u7535\u8bdd", re.I)

#: What nobody but the person may say. Sentences that ask are left alone.
_PROMISE = re.compile(
    r"(?:^|[.!,;]\s*)(?:yes|sure|of course|certainly|absolutely|agreed|no problem|deal|done)\b|\b(?:works? for (?:us|me)|(?:is|are) (?:fine|ok(?:ay)?|good|possible|confirmed|approved|agreed|included|available|still valid)|(?:we|i)(?:'ll| will| shall| can| are able to| are (?:holding|working|happy to|ready)| am (?:happy to|able to)| have (?:reserved|booked|approved|confirmed|arranged|sent|shipped))"
    r"|(?:we|i) (?:agree|accept|confirm|approve|guarantee|promise|offer)|guarantee[ds]?|you can count on|no charge|free of charge|will be (?:ready|delivered|sent|there|done|reserved)|see you (?:on|at|then|there|tomorrow))\b"
    r"|\b(?:ya,|baik,|boleh,|sudah tentu|tiada masalah|kami (?:akan|setuju|boleh|sahkan|terima|bersetuju)|saya (?:akan|setuju|boleh|sahkan|terima)|disahkan|dijamin|akan (?:dihantar|siap|disediakan|dibuat)|pasti|jumpa (?:pada|esok))"
    r"|\u6ca1\u95ee\u9898|\u6c92\u554f\u984c|(?:^|[\uff0c\u3002\uff01\s])(?:\u53ef\u4ee5|\u597d\u7684|\u884c|\u5f53\u7136)|\u6211\u4eec?(?:\u4f1a|\u540c\u610f|\u53ef\u4ee5|\u80fd|\u63a5\u53d7|\u786e\u8ba4|\u4fdd\u8bc1)|\u4fdd\u8bc1|\u4e00\u5b9a|\u5df2\u5b89\u6392|\u5df2\u786e\u8ba4", re.I | re.M)

_SAY: dict[str, dict[str, Any]] = {
    "en": {
        "hello": "Dear {who},", "thanks": "Thank you for your mail.", "bye": "Kind regards,",
        "date": [("Yes, {short}", "Yes, {what} is fine for us."), ("Another time", "{What} does not suit us. Could you suggest another time?"), ("No", "I am sorry, we cannot do this.")],
        "price": [("Yes, {short}", "Yes, {what} is right."), ("Another price", "The price is now [new price]."), ("Let me check", "I need to check this first. I will write to you again.")],
        "discount": [("Yes, {short}", "Yes, {what} is fine."), ("No discount", "I am sorry, we cannot lower the price."), ("Let me check", "I need to check this first. I will write to you again.")],
        "open_discount": [("Yes, a discount", "Yes, we can offer you [how much]."), ("No discount", "I am sorry, we cannot lower the price."), ("Let me check", "I need to check this first. I will write to you again.")],
        "yes": [("Yes", "{About}yes, that is fine."), ("No", "{About}I am sorry, that is not possible."), ("Let me check", "{About}I need to check this first. I will write to you again.")],
        "about": 'On your question "{q}": ',
    },
    "ms": {
        "hello": "Salam {who},", "thanks": "Terima kasih atas e-mel anda.", "bye": "Terima kasih,",
        "date": [("Ya, {short}", "Ya, {what} sesuai untuk kami."), ("Masa lain", "Maaf, {what} tidak sesuai. Boleh cadangkan masa lain?"), ("Tidak", "Maaf, kami tidak dapat melakukannya.")],
        "price": [("Ya, {short}", "Ya, {what} adalah betul."), ("Harga lain", "Harga sekarang ialah [harga baru]."), ("Saya semak dahulu", "Saya perlu semak dahulu dan akan tulis semula.")],
        "discount": [("Ya, {short}", "Ya, {what} boleh diterima."), ("Tiada diskaun", "Maaf, kami tidak dapat mengurangkan harga."), ("Saya semak dahulu", "Saya perlu semak dahulu dan akan tulis semula.")],
        "open_discount": [("Ya, beri diskaun", "Ya, kami boleh beri [berapa]."), ("Tiada diskaun", "Maaf, kami tidak dapat mengurangkan harga."), ("Saya semak dahulu", "Saya perlu semak dahulu dan akan tulis semula.")],
        "yes": [("Ya", "{About}ya, boleh."), ("Tidak", "{About}maaf, tidak boleh."), ("Saya semak dahulu", "{About}saya perlu semak dahulu dan akan tulis semula.")],
        "about": 'Tentang soalan "{q}": ',
    },
    "zh": {
        "hello": "{who}\uff0c\u60a8\u597d\uff1a", "thanks": "\u8c22\u8c22\u60a8\u7684\u6765\u4fe1\u3002", "bye": "\u8c22\u8c22\uff0c",
        "date": [("\u53ef\u4ee5\uff0c{short}", "{what}\u53ef\u4ee5\u3002"), ("\u6362\u4e2a\u65f6\u95f4", "{what}\u4e0d\u592a\u65b9\u4fbf\uff0c\u53ef\u4ee5\u6362\u4e2a\u65f6\u95f4\u5417\uff1f"), ("\u4e0d\u884c", "\u62b1\u6b49\uff0c\u6211\u4eec\u65e0\u6cd5\u5b89\u6392\u3002")],
        "price": [("\u662f\uff0c{short}", "\u662f\u7684\uff0c{what}\u6ca1\u6709\u53d8\u3002"), ("\u4ef7\u683c\u4e0d\u540c", "\u73b0\u5728\u7684\u4ef7\u683c\u662f[\u65b0\u4ef7\u683c]\u3002"), ("\u6211\u5148\u786e\u8ba4", "\u6211\u5148\u6838\u5b9e\u4e00\u4e0b\uff0c\u518d\u56de\u590d\u60a8\u3002")],
        "discount": [("\u53ef\u4ee5\uff0c{short}", "{what}\u53ef\u4ee5\u3002"), ("\u4e0d\u6253\u6298", "\u62b1\u6b49\uff0c\u4ef7\u683c\u4e0d\u80fd\u518d\u4f4e\u4e86\u3002"), ("\u6211\u5148\u786e\u8ba4", "\u6211\u5148\u6838\u5b9e\u4e00\u4e0b\uff0c\u518d\u56de\u590d\u60a8\u3002")],
        "open_discount": [("\u53ef\u4ee5\u4f18\u60e0", "\u53ef\u4ee5\u7ed9\u60a8[\u591a\u5c11]\u7684\u4f18\u60e0\u3002"), ("\u4e0d\u6253\u6298", "\u62b1\u6b49\uff0c\u4ef7\u683c\u4e0d\u80fd\u518d\u4f4e\u4e86\u3002"), ("\u6211\u5148\u786e\u8ba4", "\u6211\u5148\u6838\u5b9e\u4e00\u4e0b\uff0c\u518d\u56de\u590d\u60a8\u3002")],
        "yes": [("\u53ef\u4ee5", "{About}\u53ef\u4ee5\u3002"), ("\u4e0d\u884c", "{About}\u62b1\u6b49\uff0c\u4e0d\u884c\u3002"), ("\u6211\u5148\u786e\u8ba4", "{About}\u6211\u5148\u6838\u5b9e\u4e00\u4e0b\uff0c\u518d\u56de\u590d\u60a8\u3002")],
        "about": "\u5173\u4e8e\u201c{q}\u201d\uff1a",
    },
}  # fmt: skip


#: These want to know something, not a yes. The draft leaves a blank for what is not known.
_OPEN = re.compile(r"\b(?:when|what|which|how|who|why|where|bila|berapa|apa|bagaimana|siapa|mana)\b|\u4ec0\u4e48|\u4ec0\u9ebc|\u591a\u5c11|\u591a\u4e45|\u51e0|\u5e7e|\u600e\u4e48|\u54ea", re.I)


def language(text: str) -> str:
    if len(re.findall("[\u4e00-\u9fff]", text)) >= 4:
        return "zh"
    return "ms" if len(re.findall(r"\b(?:salam|kami|saya|sila|akaun|untuk|dan|anda|telah|sudah|boleh|tolong|mohon|bayaran|terima|kasih|harga|yang|akan|hantar|dengan|puan|encik|kepada|hari|tarikh|tukar|esok|ini)\b", text, re.I)) >= 2 else "en"


def _parts(text: str) -> list[str]:
    return [p for p in (line(re.sub(r"^\s*(?:\d{1,2}[.)]|[-*\u2022])\s+", "", x), 220) for x in re.split(r"(?<=[!?\u3002\uff01\uff1f])\s*|(?<=\.)\s+|\n+", text)) if len(p) > 3]


def _spoken(said: Sequence[tuple[str, Any, str]], text: str, kinds: set[str]) -> tuple[str, str]:
    """``(as they wrote it, short for a button)`` for the last date or figure they ask about."""
    found = [(k, w) for k, _, w in said if k in kinds]
    if not found:
        return "", ""
    if kinds & {"date", "day", "soon", "time"}:
        # "from Tuesday to Wednesday 30 December at 10:30" asks about the second one
        spots = sorted((text.find(w), w) for _, w in found if w in text)
        cut = max((m.end() for m in re.finditer(r"\b(?:to|instead|on|by|before|kepada|ke|pada|sebelum)\b|\u6539\u5230|\u6539\u4e3a|\u5230", text, re.I)), default=0) if len(spots) > 2 else 0
        after = re.search(r"\b(?:to|kepada|ke)\b|\u6539\u5230|\u6539\u4e3a|\u5230", text, re.I)
        if after and any(i > after.end() for i, _ in spots):
            cut = after.end()
        spots = [s for s in spots if s[0] >= cut] or spots
        first, last = spots[0], spots[-1]
        words = text[first[0] : last[0] + len(last[1])] if last[0] - first[0] < 60 else first[1]
        words = words.strip(" ,.?")
        short = re.sub(r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|isnin|selasa|rabu|khamis|jumaat|sabtu|ahad)\b,?\s*(?=\d)", "", words, flags=re.I)
        short = re.sub(r"\b(january|february|march|april|june|july|august|september|october|november|december|januari|februari|ogos|oktober|disember)\b", lambda m: m[0][:3], short, flags=re.I)
        return words, line(re.sub(r"\s+(?:at|on|jam|pukul|pada)\s+", " ", re.sub(r"\s+20\d\d\b", "", short)), 34)
    return found[-1][1], line(found[-1][1], 34)


def find(text: str, sources: Sequence[Source], *, tag: str = "") -> list[dict[str, Any]]:
    """The questions that are the person's to answer, at most three. ``settled`` text is what the company wrote down."""
    lang = tag or language(text)
    say = _SAY[lang]
    settled = mail_draft.facts("\n".join(s.settled for s in sources))
    out: list[dict[str, Any]] = []
    for part in _parts(text):
        if not _ASK.search(part) or len(out) >= MOST:
            continue
        said = mail_draft.facts(part).said
        when = {k for k, _, _ in said} & {"date", "day", "soon", "time"}
        money = [s for s in said if s[0] == "number" and s[1][1]]  # with a currency or %
        if _DISCOUNT.search(part):
            kind, (what, short) = "discount", _spoken(money, part, {"number"})
        elif when and not (_OPEN.search(part) and not _YES.search(part)) and not (_ERRAND.search(part) and not _YES.search(part)):
            kind, (what, short) = "date", _spoken(said, part, {"date", "day", "soon", "time"})
        elif money and _PRICE.search(part):
            kind, (what, short) = "price", _spoken(money, part, {"number"})
        elif _YES.search(part) and not _OPEN.search(part) and not (_ERRAND.search(part) and not re.search(r"\b(?:confirm|approve|agree|accept|setuju|sahkan)\b|\u540c\u610f|\u6279\u51c6", part, re.I)):
            kind, what, short = "yes", "", ""
        else:
            continue
        told = False
        asked = [s for s in said if s[0] in {"date", "time", "number", "code"}]
        if kind != "discount" and asked and all(mail_draft._has(k, v, settled) for k, v, _ in asked) and not re.search(r"\b(?:move|change|instead|tukar|pindah)\b|\u6539", part, re.I):
            told = True  # what they ask stands in what the company wrote down
        name = kind if what or kind == "yes" else "open_discount" if kind == "discount" else "yes"
        about = say["about"].format(q=line(part.rstrip("?\uff1f. "), 90)) if name == "yes" else ""
        options = []
        for label, words in say[name]:
            made = words.format(what=what, What=what[:1].upper() + what[1:], About=about, short=short)
            options.append({"label": label.format(short=short), "text": made})
        if not told:
            out.append({"id": f"d{len(out) + 1}", "kind": kind, "question": part, "mark": f"[Your answer {len(out) + 1}]", "options": options, "chosen": None})
        rest = part.partition(",")[2]
        if name == "price" and re.search(r"\b(?:and|dan)\b|\u8fd8\u6709", rest, re.I) and _YES.search(rest) and len(out) < MOST:  # "still the price, and does it include assembly?"
            q = line(re.sub(r"^\s*(?:and|dan)\s+", "", rest, flags=re.I).rstrip("?\uff1f. "), 90)
            about = say["about"].format(q=q)
            out.append({"id": f"d{len(out) + 1}", "kind": "yes", "question": q[:1].upper() + q[1:] + "?", "mark": f"[Your answer {len(out) + 1}]", "options": [{"label": a, "text": b.format(About=about)} for a, b in say["yes"]], "chosen": None})
    return out


def promises(body: str) -> list[str]:
    """The sentences of a draft that agree, promise or say that something was done."""
    plain = re.sub(r"\[[^\]\n]{2,80}\]", " ", body)
    plain = re.sub(r"\b(?:when|once|if|until|whether|after) (?:it|they|this|that|the \w+(?: \w+)?) (?:is|are) \w+", " ", plain, flags=re.I)  # "send it when it is confirmed" promises nothing
    parts = [p.strip() for p in re.split(r"(?<=[.!?\u3002\uff01\uff1f])\s*|\n+", plain) if p.strip()]
    return [line(p, 160) for p in parts if not p.endswith(("?", "\uff1f")) and _PROMISE.search(p)]


def plain(text: str, who: str, asks: Sequence[dict[str, Any]], sign: str) -> str:
    """The draft made by rule: a greeting, one gap for each answer, a close. It agrees to nothing."""
    say = _SAY[language(text)]
    return "\n\n".join([say["hello"].format(who=who), say["thanks"], *(a["mark"] for a in asks), say["bye"] + (f"\n{sign}" if sign else "")]) + "\n"


def wary(text: str, who: str, sign: str) -> str:
    """The only answer Netie begins for a mail with a warning, and only when the person asks for one."""
    say = {
        "en": "Thank you for your mail. We do not act on payment details that come by mail. We will call you on the number we already have.",
        "ms": "Terima kasih atas e-mel anda. Kami tidak bertindak atas butiran bayaran yang dihantar melalui e-mel. Kami akan telefon anda di nombor yang kami sudah ada.",
        "zh": "\u8c22\u8c22\u60a8\u7684\u6765\u4fe1\u3002\u6211\u4eec\u4e0d\u4f1a\u6309\u90ae\u4ef6\u91cc\u7684\u4ed8\u6b3e\u8d44\u6599\u529e\u7406\u3002\u6211\u4eec\u4f1a\u62e8\u6253\u5df2\u6709\u7684\u7535\u8bdd\u4e0e\u60a8\u6838\u5b9e\u3002",
    }[language(text)]
    words = _SAY[language(text)]
    return "\n\n".join([words["hello"].format(who=who), say, words["bye"] + (f"\n{sign}" if sign else "")]) + "\n"


def choose(body: str, asks: Sequence[dict[str, Any]], ask: dict[str, Any], option: int) -> str | None:
    """The draft with this choice in its gap, or in the place of the choice before it. None when the place is gone."""
    said = [a["mark"] if a["chosen"] is None else a["options"][a["chosen"]]["text"] for a in asks]
    at = next(i for i, a in enumerate(asks) if a["id"] == ask["id"])
    pieces = body.split(said[at])
    nth = said[:at].count(said[at])  # two questions can have the same answer: change the right one
    if len(pieces) < nth + 2:
        return None
    return said[at].join(pieces[: nth + 1]) + ask["options"][option]["text"] + said[at].join(pieces[nth + 1 :])
