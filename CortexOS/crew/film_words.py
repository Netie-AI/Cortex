"""The words of a film: the shapes a story can have, a first text from the slides, and the rules it is held to.

The first text is written by code from what the slides hold. Where they give nothing true to say, the line stays
empty and says what belongs there. A person writes the rest.

A figure that is not in the slides stops the text: ``video.strangers`` compares, and here a figure written as words
("twenty percent", "doubled") counts as well. A film without slides has no source for a figure, so there the
person says where each one is from, and that is kept with the film.

What this does not catch: a right figure in a wrong sentence. A person reads the text before the film is made.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from decimal import Decimal
from typing import Any

from CortexOS.crew import film_draw, video
from CortexOS.crew.outputs_figures import clean

MOST_LINE = 24
#: "Under 60 words in 30 seconds": a scene lasts at least this long for each word that is said in it.
WORDS_A_SECOND = 2.0
#: How fast words come on the screen when nobody reads them aloud.
SILENT_WORDS, SILENT_SIGNS = 2.5, 4.0
LANGUAGES = {"en": "English", "ms": "Malay", "zh": "Chinese"}

#: The shapes of a story. Each beat: (what it is for, what a person should write there, where the picture comes from).
STORIES: dict[str, dict[str, Any]] = {
    "question": {
        "name": "Question first", "about": "Ask what your customer asks, then answer it with one figure.", "from": "any",
        "beats": [("The question", "Ask one thing your customer wants to know.", "title"), ("The answer", "Say the answer first, with its figure.", "slide"), ("Why it is so", "One reason, in plain words.", "slide"), ("What to do now", "One thing the viewer can do.", "end")],
    },
    "before_after": {
        "name": "Before and after", "about": "How it was, how it is now, and what made the difference.", "from": "any",
        "beats": [("Before", "How it was. No blame.", "slide"), ("After", "How it is now.", "slide"), ("What changed", "The one thing you did differently.", "slide"), ("What to do now", "One thing the viewer can do.", "end")],
    },
    "object": {
        "name": "One object through the day", "about": "Follow one thing you make or sell, from morning to evening.", "from": "clips",
        "beats": [("Morning", "Where the object is when you open.", "clip"), ("Midday", "Who has it in their hands now?", "clip"), ("Evening", "Where it ends up.", "clip"), ("Whose it is", "Your name and what you do.", "end")],
    },
    "number": {
        "name": "The number that surprises", "about": "One large figure, then what is behind it.", "from": "slides",
        "beats": [("The number", "Say the figure and what it counts.", "title"), ("What is behind it", "Where it comes from.", "slide"), ("What it means for you", "Why the viewer should care.", "slide"), ("What to do now", "One thing the viewer can do.", "end")],
    },
    "customer": {
        "name": "A customer's day", "about": "A real customer, filmed with their yes, and where you help.", "from": "clips",
        "beats": [("Who they are", "A real customer who said yes to this film.", "clip"), ("What was hard", "The problem, in their words.", "clip"), ("What is easier now", "What you do for them.", "clip"), ("What to do now", "One thing the viewer can do.", "end")],
    },
}  # fmt: skip


# -- figures -----------------------------------------------------------------------------

_UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if i > 1}
_SIZES = {"hundred": 100, "thousand": 1000, "million": 10**6, "billion": 10**9}
_TIMES = re.compile(r"\b(doubl(?:e[ds]?|ing)|tripl(?:e[ds]?|ing)|halv(?:e[ds]?|ing)|half|twice|thrice|dozens?|hundreds|thousands|millions|quarter of|third of|two[- ]thirds|tenfold)\b", re.I)
_PERCENT = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s?(?:%|per ?cent\b|peratus\b)", re.I)
_MONTH = "(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
#: The day and the month of a date, also "until the 26th", but not "our 26th shop". The year stays: "in 2026" is said without them.
_DATE = re.compile(
    rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH}\b|\b{_MONTH}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b(?!,?\d)|\b\d{{1,2}}(?:st|nd|rd|th)\b(?!\s+(?!of\b)[a-z])"
    r"|(?<=\b\d{4})-\d\d-\d\d\b|\b\d{1,2}[/.]\d{1,2}(?=[/.]\d{4}\b)|\d{1,2}\u6708\d{1,2}\u65e5",
    re.I,
)


def _undated(value: Any) -> Any:
    """The same without the day of each date: the 26 in "26 December" counts nothing, so on that day "26 shops" is not on the slides."""
    if isinstance(value, Mapping):
        return {k: _undated(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_undated(v) for v in value]
    return _DATE.sub(" ", value) if isinstance(value, str) else value


def said_figures(text: str) -> set[Decimal]:
    """The figures in a sentence, also those written as words. "One" alone is a word, not a figure."""
    return set(video.figures(text)) | {n for n, _share in _in_words(text)}


def _in_words(text: str) -> Iterator[tuple[Decimal, bool]]:
    """The figures that are written as words, and whether each is a percentage."""
    run: list[str] = []
    words = [*re.findall(r"[a-z]+", text.lower()), "."]
    for i, word in enumerate(words):
        if word in _UNITS or word in _TENS or (word in _SIZES and run) or (word == "and" and run and run[-1] in _SIZES):
            run.append(word)
            continue
        share = word in {"percent", "peratus"} or words[i : i + 2] == ["per", "cent"]
        if run and (share or run != ["one"]):
            total, part = 0, 0
            for w in run:
                if w in _SIZES:
                    part = max(1, part) * _SIZES[w]
                    if _SIZES[w] > 100:
                        total, part = total + part, 0
                elif w != "and":
                    part += _UNITS.get(w, _TENS.get(w, 0))
            yield Decimal(total + part), share
        run = []


def _all_text(value: Any) -> str:
    if isinstance(value, Mapping):
        joined = f"{value.get('value', '')}{value.get('unit', '')}" if "unit" in value else ""
        return " ".join([joined, *(_all_text(v) for k, v in value.items() if k not in {"src", "logo"})])
    if isinstance(value, list | tuple):
        return " ".join(_all_text(v) for v in value)
    return value if isinstance(value, str) else ""


def unsourced(text: str, sources: Mapping[str, str] | None) -> list[str]:
    """The figures of a line in a film without slides that nobody has said the source of."""
    told = {Decimal(k.replace(",", "")) for k, v in (sources or {}).items() if v.strip() and re.fullmatch(r"\d[\d,]*(?:\.\d+)?", k)}
    return [_name(n) for n in sorted(said_figures(text) - told)]


def _name(n: Decimal) -> str:
    return f"{n:,}"


def wrong_on_screen(text: str, deck: Mapping[str, Any] | None, sources: Mapping[str, str] | None = None) -> list[str]:
    """The same question for words that stand on the picture. How long they are is no matter here."""
    return [w.replace("so the voice will not say", "so the picture may not show") for w in wrong(text, deck, sources) if not w.startswith("This line has ")]


def wrong(text: str, deck: Mapping[str, Any] | None, sources: Mapping[str, str] | None = None) -> list[str]:
    """What stops this line, in plain words. An empty list is a line that may be read out."""
    if not text.strip():
        return []
    out = []
    n = len(film_draw.tokens(text)) if not re.search(r"[\u3040-\u9fff]", text) else video._count(text)
    if n > MOST_LINE:
        out.append(f"This line has {n} words. Use at most {MOST_LINE}: one short sentence for each picture.")
    found = said_figures(text)
    if deck is not None:
        # The same question that guards the pictures, asked about the voice: written figures, then those in words.
        written = video.strangers({"slides": [{"text": text}]}, deck)
        known = video.figures({"slides": deck.get("slides"), "meta": deck.get("meta")})
        counted = video.figures(_undated({"slides": deck.get("slides"), "meta": deck.get("meta")}))
        odd = sorted(set(written) | (found - known) | (said_figures(_undated(text)) - counted))
        if odd:
            out.append(f"{' and '.join(_name(n) for n in odd)} {'is' if len(odd) == 1 else 'are'} not on your slides, so the voice will not say {'it' if len(odd) == 1 else 'them'}. Use a figure that is, or change the slides.")
        whole = _all_text([deck.get("slides"), deck.get("meta")])
        shares = {Decimal(m.replace(",", "")) for m in _PERCENT.findall(whole)}
        told = [Decimal(m.replace(",", "")) for m in _PERCENT.findall(text)] + [n for n, share in _in_words(text) if share]
        loose = [_name(n) for n in told if n not in odd and n not in shares]
        if loose:
            out.append(f"{loose[0]} is on your slides, but not as a percentage.")
        for m in _TIMES.findall(text):
            if m.lower() not in whole.lower():
                out.append(f'"{m}" is a figure too, and your slides do not say it. Say the figure itself.')
    else:
        if missing := unsourced(text, sources):
            out.append(f"Where is {' and '.join(missing)} from? Write it down first: this film has no slides to check a figure with.")
    return out


# -- a first text from the slides --------------------------------------------------------------------


def _line(text: str) -> str:
    text = clean(text, 200).rstrip(" .,;:")
    words = text.split()
    if len(words) > MOST_LINE:
        return ""
    return text[:1].upper() + text[1:] + "." if text else ""


def _kpis(slide: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [k for b in slide.get("blocks") or [] if isinstance(b, Mapping) and b.get("type") == "kpis" for k in b.get("items") or [] if isinstance(k, Mapping)]


def _value(kpi: Mapping[str, Any]) -> str:
    return " ".join(p for p in (clean(kpi.get("value"), 30), clean(kpi.get("unit"), 20)) if p)


def _of_kpi(kpi: Mapping[str, Any], about: str = "") -> str:
    """A key figure as a sentence. ``about`` is what the chart beside it counts, such as "Sales by month (RM)"."""
    label, value = clean(kpi.get("label"), 60), _value(kpi)
    if m := re.fullmatch(r"Against (.+)", label):
        sales = about.startswith("Sales")
        way = {"+": "higher" if sales else "more", "-": "lower" if sales else "less"}.get(value[:1])
        what = "Sales were" if sales else "That is"
        return _line(f"{what} {value[1:]} {way} than in {m[1]}") if way else ""
    if (m := re.fullmatch(r"(.+?), of (.+)", label)) and value.endswith("%"):
        return _line(f"Of {m[2]}, {value} is {m[1][:1].lower() + m[1][1:] if m[1][1:2].islower() else m[1]}")
    if m := re.fullmatch(r"(.+?), ([A-Z][a-z]+ \d{4})", label):
        return _line(f"{m[1]} in {m[2]}: {value}")
    return _line(f"{label}: {value}") if label and value else ""


def _about(slide: Mapping[str, Any]) -> str:
    return next((clean(b.get("title"), 60) for b in slide.get("blocks") or [] if isinstance(b, Mapping) and b.get("type") == "chart"), "")


def line_for(slide: Mapping[str, Any]) -> str:
    """One true sentence about a slide that does not only repeat its title."""
    title = clean(slide.get("title"), 160)
    on_top, about = video.figures(title), _about(slide)
    for kpi in _kpis(slide):
        if not video.figures(_value(kpi)) & on_top and (made := _of_kpi(kpi, about)):
            return made
    chart = next((b for b in slide.get("blocks") or [] if isinstance(b, Mapping) and b.get("type") == "chart" and b.get("chart") == "hbar"), None)
    if chart and len(chart.get("categories") or []) > 1:
        first, second = (clean(c, 40) for c in chart["categories"][:2])
        return _line(f"{first} comes first, then {second}")
    items = video._items(slide, [b for b in slide.get("blocks") or [] if isinstance(b, Mapping)])
    if items and slide.get("layout") == "closing":
        return _line(items[0]["title"])
    return _line(title)


_INSIDE = re.compile(
    r"\b(?:ow(?:e|es|ed|ing)|past (?:its )?due|overdue|late money|late customers?|largest customers?|best customers?|top customers?|gone quiet|profits?|margins?|suppliers?|stock|reorder|payments?|invoices?|receivables?|payables?"
    r"|pipeline|deals?|negotiat\w*|quoted|quotes?|quotations?|win rate|won|lost|leads?|forecasts?|targets?|budgets?|costs?|cash|debts?|loans?|salar\w+|payroll|wages?|staff|headcount|churn|complaints?|refunds?"
    r"|untung|rugi|hutang|gaji|kos|pembekal|stok|invois|sebut harga)\b|\u5229\u6da6|\u6210\u672c|\u6b20|\u4f9b\u5e94\u5546|\u5e93\u5b58|\u5de5\u8d44|\u5546\u673a|\u62a5\u4ef7|\u9884\u6d4b|\u9884\u7b97",
    re.I,
)


def inside(slide: Mapping[str, Any]) -> bool:
    """It names customers, debts, profit, stock or suppliers: fine for the company's own people, not for others."""
    words = [slide.get("title"), slide.get("kicker"), *(k.get("label") for k in _kpis(slide))]
    words += [b.get("title") for b in slide.get("blocks") or [] if isinstance(b, Mapping)]
    return bool(_INSIDE.search(" ".join(clean(w, 200) for w in words if w)))


def for_us(scenes: Sequence[Mapping[str, Any]], deck: Mapping[str, Any] | None) -> list[int]:
    """The scenes that show what is only for the company's own people, counted from 1: by their slide, or by the words on them."""
    slides = (deck or {}).get("slides") or []
    out = []
    for i, scene in enumerate(scenes, 1):
        n = scene.get("slide")
        by_slide = scene.get("kind") == "slide" and isinstance(n, int) and 0 <= n < len(slides) and inside(slides[n])
        if by_slide or _INSIDE.search(" ".join(str(scene.get(k) or "") for k in ("large", "small", "title", "line"))):
            out.append(i)
    return out


def usable(deck: Mapping[str, Any], shape: str = "16:9") -> list[dict[str, Any]]:
    """Each slide with whether it can be a scene, and whether it is only for the company's own people."""
    out = []
    for n, slide in enumerate(deck.get("slides") or []):
        why = "The film makes its own first picture." if slide.get("layout") == "cover" else video.why_not(slide, shape)
        out.append({"n": n, "title": clean(slide.get("title"), 90), "why": why, "inside": inside(slide)})
    return out


def suggested(deck: Mapping[str, Any], shape: str = "16:9", most: int = 3) -> list[int]:
    """Slides for a short film: those with a chart first, in their own order. What is only for the company's own people
    stays out unless there is nothing else, and so does the summary that repeats the others."""
    held = [u for u in usable(deck, shape) if not u["why"]]
    good = [u["n"] for u in held if not u["inside"]] or [u["n"] for u in held]
    slides = deck["slides"]
    own = [n for n in good if slides[n].get("kicker") != "The main message"] or good
    first = sorted(own, key=lambda n: (not any(b.get("type") == "chart" for b in slides[n].get("blocks") or [] if isinstance(b, Mapping)), n))[:most]
    return sorted(first)


def draft(story: str, deck: Mapping[str, Any] | None, picks: Sequence[int], clips: Sequence[Mapping[str, Any]], company: str = "") -> list[dict[str, Any]]:
    """The scenes of a story with a first text. A line the slides cannot give is left empty with its hint."""
    beats = STORIES[story]["beats"]
    middle: list[dict[str, Any]] = [{"kind": "slide", "slide": n} for n in picks] + [{"kind": c["kind"], "clip": c["id"], "start": 0.0, "end": min(6.0, c["seconds"]) if c["kind"] == "clip" else 0.0} for c in clips]
    slides = (deck or {}).get("slides") or []
    title = clean(((deck or {}).get("meta") or {}).get("title"), 90)
    scenes: list[dict[str, Any]] = []
    body = [b for b in beats if b[2] not in {"title", "end"}]
    for role, hint, kind in beats:
        if kind == "title":
            scene: dict[str, Any] = {"kind": "title", "role": role, "hint": hint, "large": "", "small": company, "line": ""}
            if story == "number":
                found = next(((k, slides[n]) for n in picks for k in _kpis(slides[n])), None)
                if found:
                    kpi, slide = found
                    scene |= {"large": _value(kpi), "small": clean(kpi.get("label"), 60), "line": _of_kpi(kpi, _about(slide))}
            elif picks:
                # A question made of the slide's own words: what it is about, never what it says.
                topic = clean(slides[picks[0]].get("kicker") or "", 40).lower()
                said = {"sales": "How are sales going?", "customers": "Who buys the most?", "money owed": "Who still has to pay?", "what people buy": "What do people buy most?"}.get(topic, "")
                scene |= {"large": said, "line": said}
            scenes.append(scene)
        elif kind == "end":
            offer = next((video._items(s, [])[0]["title"] for s in slides if s.get("layout") == "closing" and s.get("kicker") == "For you" and video._items(s, [])), "")
            scenes.append({"kind": "end", "role": role, "hint": hint, "large": company or title or "Thank you", "small": "", "line": _line(offer)})
        elif body and body[0][0] == role:
            for i, picture in enumerate(middle):
                r, h, _ = body[min(i, len(body) - 1)]
                scenes.append({**picture, "role": r, "hint": h, "line": line_for(slides[picture["slide"]]) if picture["kind"] == "slide" else ""})
            for r, h, _ in body[len(middle) :] if not middle else []:
                scenes.append({"kind": "title", "role": r, "hint": h, "large": "", "small": "", "line": ""})
    seen: set[str] = set()
    for scene in scenes:  # never the same sentence twice in one film
        if scene["line"] in seen:
            other = _line(clean(slides[scene["slide"]].get("title"), 160)) if scene["kind"] == "slide" else ""
            scene["line"] = "" if other in seen else other
        seen.add(scene["line"])
    return scenes


# -- when each word shows -----------------------------------------------------------------------------


def silent(text: str) -> tuple[list[dict[str, Any]], float]:
    """Words with times to read them by, when nobody reads them aloud. (words, seconds)."""
    out, at = [], 0.0
    for word in film_draw.tokens(text):
        signs = len(re.findall(r"[\u3040-\u9fff]", word))
        took = max(signs, 1) / SILENT_SIGNS if signs else (0.5 + 0.5 * min(2.0, len(word) / 5)) / SILENT_WORDS
        took += 0.25 if re.search(r"[.,;:?!\u3002\uff0c]$", word) else 0.0
        out.append({"text": word, "at": round(at, 3), "until": round(at + took, 3)})
        at += took
    return out, round(at, 3)


def shown_words(made: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The words of a voice as they stand on the screen."""
    return [{"text": w["text"], "at": w["at"], "until": w["until"]} for w in made]
