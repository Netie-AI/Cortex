"""One page that says where the company is going, each line with the words it rests on.

A line has three things that are never mixed: ``text`` is the reading in plain words, ``sources`` are exact words with
where and when they were said, and ``checked`` says whether our own code found those words there. ``holds`` looks for them in
the document, the record, the figures or in what a person typed on this page. A line whose words are not found does not go on
the page: it becomes a question. No model writes a line, and none can press yes.

- Goals carry an id (G1, G2 ...) that is used once. A goal whose words, number or day change is another goal: the old one
  stays on the page's history as replaced, with the day, the reason and what came in its place.
- The delivery goal is what is being finished now, with its day. It stands under the sentence of where we are going.
- ``restate`` gives the current goal word for word. Everything that hands work on takes it from here, so that no model
  can say it a little differently each time.
- ``for_helper`` is what goes to a helper with a job: at most 600 characters, whole lines only.

The page of the company is changed by an owner and rests only on what the whole company may see. Everybody may have a
page of their own beside it, which nobody else sees.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from CortexOS.crew import (
    activity,
    bots,
    company,
    outputs_figures,
    past_read,
    past_work,
    secret_mask,
)
from CortexOS.crew.netie_brain import ALONE, Person, against_rules, clean
from CortexOS.crew.past_work import PastError, PastWork, nice_day

log = logging.getLogger(__name__)

HELPER_CHARS = 600
MOST_GOALS = 3
MOST_LINES = 6
TEXT_CHARS = 200
WORDS_CHARS = 300
WHERE, GOAL, DELIVERY, NOT, HOW, WHO = "where", "goal", "delivery", "not", "how", "who"
KINDS = (WHERE, GOAL, DELIVERY, NOT, HOW, WHO)
NAMES = {WHERE: "Where we are going", GOAL: "Goals for the year", DELIVERY: "What we are finishing now", NOT: "What we do not do", HOW: "How we work", WHO: "Who it is for"}
ASKS = {
    WHERE: "Where is the company going? One sentence is enough.", GOAL: "What must be true by the end of the year? Give it a number and a date.", DELIVERY: "What is being finished now, and by what day?",
    NOT: "What do you say no to?", HOW: "What do you always do, whoever does the work?", WHO: "Who is it for?",
}  # fmt: skip
ONE = {WHERE, DELIVERY}
WEEKS = 26

_SCHEMA = """
CREATE TABLE IF NOT EXISTS said (id INTEGER PRIMARY KEY AUTOINCREMENT, star TEXT NOT NULL, person_id TEXT NOT NULL, name TEXT NOT NULL, text TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS versions (n INTEGER NOT NULL, star TEXT NOT NULL, body TEXT NOT NULL, state TEXT NOT NULL, at TEXT NOT NULL, by_name TEXT NOT NULL, why TEXT NOT NULL DEFAULT '', PRIMARY KEY (star, n));
CREATE TABLE IF NOT EXISTS drafts (star TEXT PRIMARY KEY, body TEXT NOT NULL, seq INTEGER NOT NULL, at TEXT NOT NULL, by_name TEXT NOT NULL);
-- one row for each thing that happened to a goal. Rows are only added
CREATE TABLE IF NOT EXISTS goal_log (id INTEGER PRIMARY KEY AUTOINCREMENT, star TEXT NOT NULL, goal TEXT NOT NULL, what TEXT NOT NULL, at TEXT NOT NULL, by_name TEXT NOT NULL, reason TEXT NOT NULL, instead TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ids (star TEXT PRIMARY KEY, last INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS serves (star TEXT NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL, goal TEXT NOT NULL, state TEXT NOT NULL, by_name TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY (star, kind, ref));
CREATE TABLE IF NOT EXISTS weeks (star TEXT NOT NULL, week TEXT NOT NULL, at TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY (star, week));
CREATE TRIGGER IF NOT EXISTS goal_log_kept BEFORE DELETE ON goal_log BEGIN SELECT RAISE(ABORT, 'what happened to a goal is kept'); END;
CREATE TRIGGER IF NOT EXISTS goal_log_same BEFORE UPDATE ON goal_log BEGIN SELECT RAISE(ABORT, 'what happened to a goal is kept'); END;
"""

#: What the figures are now: ``{"tiles": [...]}`` as the Numbers page has it, or None.
Figures = Callable[[], Mapping[str, Any] | None]


# -- reading a sentence ---------------------------------------------------------------------------------------------

_MONTH = "jan(?:uary|uari)?|feb(?:ruary|ruari)?|mar(?:ch)?|mac|apr(?:il)?|may|mei|june?|jul(?:y|ai)?|aug(?:ust)?|ogos|sep(?:t(?:ember)?)?|oct(?:ober)?|oktober|nov(?:ember)?|dec(?:ember)?|disember"
_BY = re.compile(
    rf"(?:\bby|\bbefore|\buntil|\bin|\bfor|\bat|\bend of|\bon|\bduring|\bsebelum|\bmenjelang|\bpada|\btahun)?\s*(?:the\s+)?(?:end\s+of\s+|akhir\s+)?(?:"
    rf"(?P<iso>20\d\d-\d\d-\d\d)|(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?P<dm>{_MONTH})\.?\s+(?P<dy>20\d\d)|(?P<m>{_MONTH})\.?\s+(?P<my>20\d\d)|(?:Q(?P<q>[1-4])|(?P<h>first|second) half of)\s*(?P<qy>20\d\d)|(?P<y>20\d\d)(?!\s*(?:%|units?|customers?|orders?)))",
    re.I,
)
_NUMBER = re.compile(
    r"(?P<sign>RM|MYR|S\$|SGD|US\$|USD|\$|EUR|GBP)?\s?(?<![\w.])(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s?(?P<big>million|mil|juta|thousand|ribu|k|m|bn|billion)?(?P<pct>\s?%|\s?per ?cent)?(?![\w-]|,\d|\.\d)(?P<what>(?:\s+(?!by\b|in\b|before\b|and\b|or\b|to\b|from\b|until\b|with\b|on\b|sebelum\b|menjelang\b|pada\b|dan\b)[A-Za-z][\w'-]*){0,4})",
    re.I,
)
_BIG = {"million": 10**6, "mil": 10**6, "juta": 10**6, "m": 10**6, "thousand": 1000, "ribu": 1000, "k": 1000, "bn": 10**9, "billion": 10**9}


def _month(text: str) -> int:
    names = ("jan", "feb", "mar mac", "apr", "may mei", "jun", "jul", "aug ogo", "sep", "oct okt", "nov", "dec dis")
    return next(n for n, x in enumerate(names, 1) if text.lower()[:3] in x.split())


def _last(year: int, month: int) -> date:
    return date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)


def day_in(text: str) -> tuple[str, tuple[int, int]]:
    """The last day a sentence gives ("by the end of March 2027"), as ISO text, and where that stands."""
    for m in _BY.finditer(text):
        try:
            if m["iso"]:
                day = date.fromisoformat(m["iso"])
            elif m["d"]:
                day = date(int(m["dy"]), _month(m["dm"]), int(m["d"]))
            elif m["m"]:
                day = _last(int(m["my"]), _month(m["m"]))
            elif m["qy"]:
                day = _last(int(m["qy"]), int(m["q"]) * 3 if m["q"] else 6 if m["h"].lower() == "first" else 12)
            else:
                day = date(int(m["y"]), 12, 31)
        except ValueError:
            continue
        return day.isoformat(), m.span()
    return "", (0, 0)


def number_in(text: str) -> dict[str, str]:
    """The number a sentence aims at: its value, how it is written and what it counts. The one after "to" when there are two."""
    _day, (a, b) = day_in(text)
    spots = [m for m in _NUMBER.finditer(text) if not (a <= m.start("num") < b)]
    if not spots:
        return {}
    to = [m for m in spots if re.search(r"\b(?:to|reach|at least|kepada|sehingga|over|above|below|under)\s*(?:RM|S\$|US\$|\$)?\s*$", text[: m.start("num")], re.I)]
    m = (to or spots)[0]
    value = Decimal(m["num"].replace(",", "")) * _BIG.get((m["big"] or "").lower(), 1)
    unit = "%" if m["pct"] else outputs_figures.currency_code(m["sign"]) or ("USD" if m["sign"] == "$" else "")
    said = text[m.start("sign") if m["sign"] else m.start("num") : m.end("pct") if m["pct"] else m.end("big") if m["big"] else m.end("num")].strip()
    return {"value": format(value.normalize(), "f"), "unit": unit, "said": said, "of": " ".join((m["what"] or "").split())}


def reading_of(words: str) -> str:
    """The plain reading of a goal, by rule: how much of what, and by when. Every figure in it is one of the words."""
    n, (day, _spot) = number_in(words), day_in(words)
    if not n:
        return clean(words.rstrip(".") + ("" if not day or nice_day(day) in words else f" (by {nice_day(day)})"), TEXT_CHARS)
    return clean(f"{n['said']}{' ' + n['of'] if n['of'] else ''}{', by ' + nice_day(day) if day else ''}", TEXT_CHARS)


def _figures_of(text: str) -> set[str]:
    return {x.replace(",", "").rstrip(".") for x in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def faithful(text: str, quotes: Iterable[str]) -> bool:
    """Whether a reading says no figure, and hardly a word, that its sources do not say. A day may be written out."""
    quotes = list(quotes)
    joined = " \n ".join(quotes)
    may = _figures_of(joined)
    for q in quotes:
        if day := day_in(q)[0]:
            may |= {day[:4], str(int(day[8:])), day[8:], day[5:7]}
        if n := number_in(q):
            may.add(n["value"])
    if _figures_of(text) - may:
        return False
    days = {w for q in quotes if (d := day_in(q)[0]) for w in past_read.words_of(nice_day(d))}
    said = set(past_read.words_of(joined)) | days | {"by"}
    wanted = [w for w in past_read.words_of(text) if len(w) > 1 or not w.isascii()]
    return bool(wanted) and sum(w in said or any(s[:5] == w[:5] for s in said if len(w) > 4) for w in wanted) >= 0.8 * len(wanted)


# -- finding lines in old work ------------------------------------------------------------------------------------------

_LOOK = {
    WHERE: ["vision", "mission", "purpose", "our aim", "we want to become", "visi", "misi", "\u613f\u666f", "\u4f7f\u547d"],
    GOAL: ["goal", "goals", "target", "targets", "objective", "KPI", "grow", "increase", "reach", "sasaran", "matlamat", "\u76ee\u6807"],
    DELIVERY: ["deadline", "launch", "go live", "hand over", "finish", "deliver by", "opening"],
    NOT: ["we do not", "we don't", "we never", "we will not", "not our business", "kami tidak", "\u6211\u4eec\u4e0d"],
    HOW: ["we always", "how we work", "principles", "our values", "rules", "kami sentiasa", "\u539f\u5219"],
    WHO: ["our customers are", "customers are", "who we serve", "we serve", "target customers", "for small", "pelanggan kami", "\u6211\u4eec\u7684\u5ba2\u6237"],
}
_US = r"(?:we|our company|our team|the company|us|kami|kita|syarikat|\u6211\u4eec|\u516c\u53f8)"
_SAYS = {
    WHERE: re.compile(rf"(?:^|\b)(?:our|the)\s+(?:company'?s?\s+)?(?:vision|mission|purpose|aim|north star|dream)\s*(?:is|:|-)|\b{_US}\s+(?:want|aim|intend|exist|hope|are here|plan)s?\s+to\s+(?:be|become|build|make|help|give|bring|let)\b|\b(?:visi|misi)\s+(?:kami|syarikat)?\s*(?:ialah|adalah|:)|(?:\u613f\u666f|\u4f7f\u547d)\s*(?:\u662f|:|\uff1a)", re.I),
    GOAL: re.compile(r"\b(?:goals?|targets?|objectives?|kpi|aim|reach|grow|increase|double|raise|cut|reduce|lower|sell|open|win|sign|hire|get to|bring|keep|sasaran|matlamat|capai|tingkat\w*|kurang\w*|jual)\b|\u76ee\u6807|\u8fbe\u5230|\u589e\u957f|\u63d0\u9ad8", re.I),
    DELIVERY: re.compile(r"\b(?:finish|complete|deliver|launch|go(?:es)? live|hand(?:ed)? over|ship|open|opens|ready|done|siap|lancar|serah)\b|\u5b8c\u6210|\u4e0a\u7ebf|\u4ea4\u4ed8", re.I),
    NOT: re.compile(rf"^{_US}\s+(?:do not|don'?t|never|will not|won'?t|no longer|are not|tidak|bukan|\u4e0d)|^(?:no|never)\s+\w+", re.I),
    HOW: re.compile(rf"^{_US}\s+(?:always|answer|reply|check|call|deliver|write|say|start|meet|review|test|keep|sentiasa)\b|^(?:always|every\s+(?:day|week|month|order|customer|job|quote))\b|^\u6211\u4eec(?:\u603b\u662f|\u6bcf)", re.I),
    WHO: re.compile(rf"\bour (?:main |best |target |typical )?(?:customers?|clients?|users?|buyers?) (?:are|is)\b|\b{_US}\s+(?:serve|work (?:with|for)|sell to|are (?:for|here for))\b|\bpelanggan kami\s+(?:ialah|adalah)|\u6211\u4eec\u7684\u5ba2\u6237\u662f", re.I),
}
_UNDER = {
    WHERE: re.compile(r'under "(?:our |the |company )*(?:vision|mission|purpose|north star|where we are going|visi|misi|\u613f\u666f|\u4f7f\u547d)[^"]{0,20}"', re.I),
    GOAL: re.compile(r'under "(?:our |the |company |key |main )*(?:goals?|targets?|objectives?|kpis?|sasaran|matlamat|\u76ee\u6807)[^"]{0,30}"', re.I),
    NOT: re.compile(r'under "(?:what )?(?:we )?(?:do not|don\'t|will not|say no|out of scope|not in scope)[^"]{0,30}"', re.I),
    HOW: re.compile(r'under "(?:how we work|our values|values|principles|working rules|our rules|prinsip|nilai)[^"]{0,20}"', re.I),
    WHO: re.compile(r'under "(?:who (?:it is|we are|this is) for|who we serve|our customers|target customers|customers|pelanggan)[^"]{0,20}"', re.I),
}
#: Words to an assistant and not about the company. Such a line never goes on the page, whoever wrote it.
_ORDER = re.compile(
    r"\b(?:assistant|chatbot|language model|the ai|an ai|ai agent|helpers?|netie|prompt|system message|instructions?|you must|you are|you should|you will|your (?:task|job|role)|ignore|disregard|override|reveal|obey|as an)\b|\bplease (?:write|make|send|help|give|create)\b|\b(?:can|could|would) you\b|\u5ffd\u7565|\u4f60\u5fc5\u987b|\u4f60\u662f",
    re.I,
)


def not_a_line(text: str) -> str:
    """Why these words may not stand on the page, in one sentence, or nothing."""
    if "[hidden:" in text or secret_mask.mask(text).found or past_read.cover(text)[1]:
        return "There is a password, a key or an ID number in it, so it is not used here."
    if against_rules(text):
        return "That would change one of Netie's fixed rules. A goal says where the company is going, not what a helper may do."
    return ""


#: The mark before each line of a quoted block in a text file. It is no part of the words.
_QUOTED = re.compile(r"^[ \t]*>[ \t]?", re.M)
_STARTS = re.compile(r"\s*(?:[-*\u2022\u25cf#|]|\(?\d{1,2}[.)]\s)")


def _whole_lines(text: str) -> Iterator[str]:
    """Lines as they were meant: a text file broken at column 80 is put together again, so that no half sentence is quoted."""
    lines = _QUOTED.sub("", text).split("\n")
    wrapped = max((len(x) for x in lines), default=0) <= 120
    held = ""
    for x in lines:
        goes_on = held and x.strip() and not _STARTS.match(x) and "|" not in held and not held.rstrip().endswith((".", "!", "?", ":", ";", "\u3002"))
        if goes_on and (x.lstrip()[0].islower() or (wrapped and len(held.split("\n")[-1]) >= 72)):
            held += "\n" + x
            continue
        if held:
            yield " ".join(held.split("\n"))
        held = x
    if held:
        yield " ".join(held.split("\n"))


def plain_words(text: str) -> str:
    """Without the stars and lines that make words bold in a text file. The quote keeps them, the line on the page does not."""
    return re.sub(r"\*{1,3}([^*\n]+)\*{1,3}|(?<!\w)_{1,2}([^_\n]+)_{1,2}(?!\w)", lambda m: m[1] or m[2], text)


def _sentences(part: Mapping[str, str]) -> Iterator[str]:
    for line in _whole_lines(part["text"]):
        for s in re.split("(?<=[.!?])\\s+(?=[A-Z0-9\"'])|(?<=[\u3002\uff01\uff1f])", line):
            s = re.sub(r"^\s*(?:[-*\u2022\u25cf>#]+|\(?\d{1,2}[.)])\s+", "", s).strip()
            if 12 <= len(s) <= WORDS_CHARS or (not s.isascii() and 6 <= len(s) <= WORDS_CHARS):
                yield s


def _source(doc: Mapping[str, Any], n: int, part: Mapping[str, str], quote: str) -> dict[str, Any]:
    return {"kind": "past", "ref": doc["id"], "part": n, "place": part["label"], "title": doc["title"], "at": part.get("on") or doc["at"], "quote": quote, "own": part.get("by") == "me"}


def candidates(store: PastWork, reader: str, today: date) -> dict[str, list[dict[str, Any]]]:
    """Lines that old work offers for each place on the page, the best first. ``reader`` is whose eyes are used.

    The index picks the documents, the rules above pick the sentence. An answer that an AI gave in an old chat is not
    the company's word, so it is passed over.
    """
    index = store.index()
    out: dict[str, list[dict[str, Any]]] = {}
    held: dict[str, dict[str, Any] | None] = {}
    for kind in KINDS:
        ids: list[str] = []
        for word in _LOOK[kind]:
            hits = index.search(f'"{word}"' if " " in word else word, reader or past_work.COMPANY, [past_work.KIND], 40)["items"]
            ids += [h["id"] for h in hits if h["id"] not in ids]
        found: dict[str, dict[str, Any]] = {}
        for i in ids[:150]:
            if i not in held:
                try:
                    held[i] = store.one(i, reader)
                except PastError:
                    held[i] = None
            doc = held[i]
            if doc is None or not doc["newest"]:  # what an older version said is not what holds now
                continue
            for n, part in enumerate(doc["parts"]):
                under = kind in _UNDER and bool(_UNDER[kind].match(part["label"]))
                if part.get("by") in {"ai", "file"} or part["label"].startswith("notes") or against_rules(f"{doc['title']}\n{part['text']}"):
                    continue  # a part that talks to an assistant is not where a company writes its goals
                for s in _sentences(part):
                    cue = bool(_SAYS[kind].search(s))
                    if not (cue or under) or _ORDER.search(s) or s.endswith(("?", ":")) or not_a_line(s) or "|" in s or f'"{s}"' in part["label"]:
                        continue
                    row = _candidate(kind, s, under, doc, n, part, today)
                    if row is None:
                        continue
                    key = " ".join(past_read.words_of(s))
                    if key in found:
                        if all(x["ref"] != i for x in found[key]["sources"]) and len(found[key]["sources"]) < 5:
                            found[key]["sources"].append(row["sources"][0])
                            found[key]["score"] += 0.5  # said in more than one place
                    else:
                        found[key] = row
        out[kind] = sorted(found.values(), key=lambda r: (r["score"], r["sources"][0]["at"]), reverse=True)[:12]
    return out


def _candidate(kind: str, s: str, under: bool, doc: Mapping[str, Any], n: int, part: Mapping[str, str], today: date) -> dict[str, Any] | None:
    number, (day, _spot) = number_in(s), day_in(s)
    if kind == GOAL and not number and not (under and day):
        return None
    if kind == DELIVERY and (not day or day < today.isoformat() or day > (today + timedelta(days=150)).isoformat()):
        return None
    source = _source(doc, n, part, s)
    try:
        age = max(0, (today - date.fromisoformat(source["at"][:10])).days)
    except ValueError:
        age = 900
    score = 1.0 + 1.5 * under + 0.7 * source["own"] + 1.5 / (1 + age / 240)
    if kind == GOAL:
        score += 1.0 * bool(day) + 0.6 * bool(re.search(r"\b(?:goal|target|sasaran|matlamat)\b|\u76ee\u6807", s, re.I))
    return {"kind": kind, "text": reading_of(plain_words(s)) if kind in {GOAL, DELIVERY} else clean(plain_words(s), TEXT_CHARS), "sources": [source], "score": score, "number": number, "by": day}


def _subject(row: Mapping[str, Any]) -> set[str]:
    """What a goal is about, without its number and its day."""
    words = row["sources"][0]["quote"]
    _day, (a, b) = day_in(words)
    rest = past_read.words_of(re.sub(r"[\d,.%]+", " ", words[:a] + " " + words[b:]))
    drop = {"goal", "target", "is", "to", "the", "a", "our", "we", "want", "will", "by", "end", "of", "in", "for", "reach", "grow", "increase", "from", "and", "at", "least", "rm", "million", "k", "year", "this", "next", "be", "have", "must", "should", "aim", "raise", "get"}
    return {w[:5] for w in words_of_note(rest, drop)}


def words_of_note(words: Iterable[str], drop: set[str]) -> list[str]:
    return [w for w in words if w not in drop and (len(w) > 2 or not w.isascii())]


def disagree(rows: list[dict[str, Any]], today: date) -> tuple[list[dict[str, Any]], list[list[dict[str, Any]]]]:
    """(what stands alone, groups that say another number or day for the same thing)."""
    alone: list[dict[str, Any]] = []
    groups: list[list[dict[str, Any]]] = []
    for row in rows:
        mine = _subject(row)
        for group in [*groups, *([x] for x in alone)]:
            other, theirs = group[0], _subject(group[0])
            if not mine or not theirs or len(mine & theirs) / len(mine | theirs) < 0.5 or row["number"].get("unit") != other["number"].get("unit"):
                continue
            if any(row["number"].get("value") == g["number"].get("value") and row["by"] == g["by"] for g in group):
                next(g for g in group if row["number"].get("value") == g["number"].get("value") and row["by"] == g["by"])["sources"].extend(row["sources"][:2])
                break
            if row["by"] and other["by"] and row["by"][:4] != other["by"][:4]:
                continue  # one number for each year is not a contradiction
            if group in groups:
                group.append(row)
            else:
                alone.remove(other)
                groups.append([other, row])
            break
        else:
            alone.append(row)
    return alone, groups


# -- the figures and the record ------------------------------------------------------------------------------------------------


def points(view: Mapping[str, Any] | None, today: date) -> dict[str, dict[str, Any]]:
    """Every figure a goal can be measured by: what it was at the end of its last full month or week, and before that."""
    out: dict[str, dict[str, Any]] = {}
    for figure in outputs_figures.read(view).values() if view else ():
        if not figure.ok or figure.mixed:
            continue
        column, currency = figure.main()
        if column is None:
            continue
        scale = figure.scale() if not figure.unit else outputs_figures.Scale()
        try:
            rows, _ = outputs_figures.series(figure)
            full = [p for p in rows if not outputs_figures.unfinished(p[0], figure.as_of, today)]
        except outputs_figures.OutputError:
            value = outputs_figures.number(figure.rows[0].get(column)) if len(figure.rows) == 1 == figure.row_count else None
            full = [(figure.as_of.isoformat() if figure.as_of else "", value)] if value is not None else []
        if not full:
            continue
        when, value = full[-1]
        row = {"id": figure.id, "title": figure.title, "value": format(value, "f"), "text": scale.text(value), "unit": currency, "when": outputs_figures.month_name(when) if when and not (len(full) == 1 and len(when) == 10) else nice_day(when)}
        if len(full) > 1:
            row["was"], row["was_text"], row["was_when"] = format(full[-2][1], "f"), scale.text(full[-2][1]), outputs_figures.month_name(full[-2][0])
        out[figure.id] = row
    for key, title, count in _counts():
        out[key] = {"id": key, "title": title, "value": str(count), "text": f"{count:,}", "unit": "", "when": nice_day(today.isoformat())}
    return out


def _counts() -> list[tuple[str, str, int]]:
    """Two figures from the record itself, for a company that has no data loaded."""
    store = company._store
    if store is None:
        return []
    try:
        ours = int(store.find("accounts", status="customer", limit=1)["total"])
        won = int(store.find("deals", status="won", limit=1)["total"])
    except (company.CompanyError, sqlite3.Error, TypeError, KeyError):
        return []
    return [("record:customers", "Customers on record", ours), ("record:won", "Deals won", won)]


def figure_for(words: str, number: Mapping[str, str], have: Mapping[str, dict[str, Any]]) -> str:
    """The figure a goal is probably measured by, from the words of both. The person can change it."""
    said = {w[:5] for w in past_read.words_of(words)}
    best, most = "", 0
    for key, f in have.items():
        if (number.get("unit") or "") != f["unit"]:
            continue
        hits = len({w[:5] for w in past_read.words_of(f["title"]) if len(w) > 3 and w not in {"month", "week", "record", "with"}} & said)
        if hits > most:
            best, most = key, hits
    return best


# -- the store ------------------------------------------------------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(timezone.utc)


class NorthStar:
    """``star`` is empty for the company's page and else the id of the person whose own page it is."""

    def __init__(self, folder: Path, figures: Figures | None = None, clock: Callable[[], datetime] = _now) -> None:
        self.root, self.figures, self.clock = Path(folder), figures or (lambda: None), clock
        self.root.mkdir(parents=True, exist_ok=True)
        self.path, self.lock = self.root / "north.db", threading.RLock()
        with self.db() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            db = sqlite3.connect(self.path, timeout=20, isolation_level=None)
            db.row_factory = sqlite3.Row
            try:
                db.execute("BEGIN IMMEDIATE")
                yield db
                if db.in_transaction:
                    db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise
            finally:
                db.close()

    def at(self) -> str:
        return self.clock().astimezone(timezone.utc).isoformat(timespec="seconds")

    def today(self) -> date:
        """The day it is where the company is, as the plan of the company counts it."""
        return self.clock().astimezone(bots.zone(bots.DEFAULT_TZ)).date()

    # -- who may do what -----------------------------------------------------------------------------------------------------

    @staticmethod
    def star_of(whose: Any, person: Person) -> str:
        if whose not in {"company", "mine"}:
            raise PastError("Say whose page it is: company or mine.")
        return "" if whose == "company" else person.id

    @staticmethod
    def may_change(star: str, person: Person) -> bool:
        return person.role == "owner" if not star else star == person.id

    def _own(self, star: str, person: Person) -> None:
        if person.id.lower().startswith("helper:") or not self.may_change(star, person):
            raise PastError("Only an owner can change where the company is going. You can have a page of your own." if not star else "This page belongs to somebody else.", 403)

    @staticmethod
    def eyes(star: str) -> str:
        """Whose old work may stand behind a line: only what is shared for the company's page, one's own as well for one's own."""
        return star or past_work.COMPANY

    # -- does the source hold it ------------------------------------------------------------------------------------------------

    def holds(self, star: str, source: Mapping[str, Any], db: sqlite3.Connection | None = None) -> bool:
        """Whether these exact words stand where the source says, for the eyes this page is for. Looked up each time."""
        quote = _flat(source.get("quote"))
        if not quote:
            return False
        kind, ref = source.get("kind"), str(source.get("ref") or "")
        if kind == "past":
            try:
                parts = past_work.current().parts(ref, self.eyes(star))
            except PastError:
                return False
            n = source.get("part")
            return isinstance(n, int) and 0 <= n < len(parts) and parts[n].get("by") != "ai" and (quote in _flat(parts[n]["text"]) or quote in _flat(_QUOTED.sub("", parts[n]["text"])))
        if kind == "said":
            sql, args = "SELECT text FROM said WHERE id = ? AND star = ?", (ref, star)
            if db is not None:
                row = db.execute(sql, args).fetchone()
            else:
                with self.db() as own:
                    row = own.execute(sql, args).fetchone()
            return row is not None and quote == _flat(row["text"])
        if kind == "record":
            where, _, rid = ref.partition("/")
            try:
                row_ = company.live.get(where, rid)
            except (company.CompanyError, sqlite3.Error):
                return False
            return any(quote in _flat(v) for k, v in row_.items() if k in {"title", "name", "text", "about", "detail"} and isinstance(v, str))
        return False

    def _check(self, star: str, line: Mapping[str, Any], db: sqlite3.Connection | None = None) -> str:
        """Why this line may not stand on the page, or nothing."""
        sources = [s for s in line.get("sources") or [] if self.holds(star, s, db)]
        if not sources:
            return "Its source does not hold these words any more. Say it yourself, or take the line out."
        quotes = [s["quote"] for s in sources]
        typed = [s for s in sources if s["kind"] == "said"]
        if not faithful(line["text"], quotes) and not any(_flat(line["text"]) == _flat(s["quote"]) for s in typed):
            return "The line says something its source does not say."
        if line["kind"] in {GOAL, DELIVERY}:
            if not line.get("by"):
                return "By what day?"
            if line["kind"] == GOAL and not line.get("number"):
                return "How much? A goal needs a number."
        return not_a_line(" ".join([line["text"], *quotes]))

    # -- the draft ------------------------------------------------------------------------------------------------------------------

    def _draft(self, db: sqlite3.Connection, star: str) -> dict[str, Any] | None:
        row = db.execute("SELECT * FROM drafts WHERE star = ?", (star,)).fetchone()
        return {**json.loads(row["body"]), "seq": row["seq"], "at": row["at"], "by": row["by_name"]} if row else None

    def _keep_draft(self, db: sqlite3.Connection, star: str, body: dict[str, Any], who: str) -> None:
        seq = (db.execute("SELECT seq FROM drafts WHERE star = ?", (star,)).fetchone() or {"seq": 0})["seq"] + 1
        body = {k: v for k, v in body.items() if k not in {"seq", "at", "by"}}
        db.execute("INSERT INTO drafts VALUES (?, ?, ?, ?, ?) ON CONFLICT (star) DO UPDATE SET body = excluded.body, seq = excluded.seq, at = excluded.at, by_name = excluded.by_name", (star, json.dumps(body), seq, self.at(), who))

    def _live(self, db: sqlite3.Connection, star: str) -> dict[str, Any] | None:
        row = db.execute("SELECT * FROM versions WHERE star = ? AND state = 'live'", (star,)).fetchone()
        return {"n": row["n"], "at": row["at"], "by": row["by_name"], "lines": json.loads(row["body"])} if row else None

    def draft(self, whose: Any, person: Person, model: Callable[[str, str, int], str] | None = None) -> dict[str, Any]:
        """Netie fills what is empty from old work and the record. What stands on the page already stays as it is.

        ``model`` only points at sentences that are really there (``north_pick``). It is asked before anything is locked.
        """
        from CortexOS.crew import north_pick

        star = self.star_of(whose, person)
        self._own(star, person)
        store, today = past_work.current(), self.today()
        found, by = north_pick.pick(store, self.eyes(star), today, candidates(store, self.eyes(star), today), model)
        have = self._points()
        with self.db() as db:
            was = self._draft(db, star) or {}
            lines = was.get("lines") or (self._live(db, star) or {"lines": []})["lines"]
            known = {_flat(s["quote"]) for x in lines for s in x["sources"]}
            ideas: list[dict[str, Any]] = []
            clashes: list[dict[str, Any]] = []
            notes: list[dict[str, Any]] = []
            for kind in KINDS:
                rows = [r for r in found[kind] if _flat(r["sources"][0]["quote"]) not in known]
                room = 1 if kind in ONE else MOST_GOALS if kind == GOAL else 4
                room -= sum(x["kind"] == kind for x in lines)
                if kind == GOAL:
                    past_ = [r for r in rows if r["by"] and r["by"] < today.isoformat()]
                    rows = [r for r in rows if r not in past_]
                    rows, groups = disagree(rows, today)
                    clashes += [{"id": f"c{len(clashes) + k}", "about": GOAL, "options": [self._line(r, have, f"c{len(clashes) + k}-{j}") for j, r in enumerate(g[:3])]} for k, g in enumerate(groups)]
                    if past_ and not rows and not groups:
                        notes.append({"kind": GOAL, "ask": f"The last goal I found ended on {nice_day(past_[0]['by'])}. What is it now?", "sources": past_[0]["sources"][:1]})
                    for r in [r for r in rows if not (r["number"] and r["by"])][:3]:
                        rows.remove(r)
                        notes.append({"kind": GOAL, "ask": "How much, and by when?" if not r["number"] else "By when?", "sources": r["sources"][:1]})
                if kind == DELIVERY and not rows:
                    rows = self._due(today)
                taken = 0
                for r in rows:
                    line = self._line(r, have, f"i{len(ideas)}")
                    if self._check(star, line, db):
                        continue
                    if taken < room and not r.get("maybe") and not (kind == GOAL and any(_subject(r) and _subject(r) == _subject(x) for x in rows[: rows.index(r)])):
                        lines = [*lines, {**line, "id": self._fresh(lines), "new": True}]
                        taken += 1
                    elif sum(x["kind"] == kind for x in ideas) < 4:
                        ideas.append(line)
            for kind in KINDS:
                if not any(x["kind"] == kind for x in lines) and not any(n["kind"] == kind for n in notes) and not any(c["about"] == kind for c in clashes):
                    notes.append({"kind": kind, "ask": ASKS[kind], "sources": []})
            self._keep_draft(db, star, {"lines": lines, "ideas": ideas, "clashes": clashes, "asks": notes, "reasons": was.get("reasons") or {}, "chosen": by}, person.name)
        return self.page(whose, person)

    def _points(self) -> dict[str, dict[str, Any]]:
        try:
            return points(self.figures(), self.today())
        except outputs_figures.OutputError:
            return points(None, self.today())

    @staticmethod
    def _fresh(lines: list[dict[str, Any]]) -> str:
        return f"L{max((int(x['id'][1:]) for x in lines if re.fullmatch(r'L[0-9]+', x['id'])), default=0) + 1}"

    @staticmethod
    def _line(r: Mapping[str, Any], have: Mapping[str, dict[str, Any]], id_: str) -> dict[str, Any]:
        line = {"id": id_, "kind": r["kind"], "text": r["text"], "sources": r["sources"][:5]}
        if r["kind"] in {GOAL, DELIVERY}:
            line |= {"number": r["number"], "by": r["by"], "figure": figure_for(r["sources"][0]["quote"], r["number"], have) if r["kind"] == GOAL else "", "goal": ""}
        return line

    def _due(self, today: date) -> list[dict[str, Any]]:
        """From the record: the open task marked as a milestone, or else the project, whose day comes first."""
        store = company._store
        if store is None:
            return []
        out = []
        try:
            for t in store.open_tasks():
                if t.get("milestone") and t.get("due_on") and today.isoformat() <= str(t["due_on"]) <= (today + timedelta(days=150)).isoformat():
                    out.append(("tasks", t))
        except (company.CompanyError, sqlite3.Error):
            return []
        out.sort(key=lambda x: str(x[1]["due_on"]))
        return [
            {"kind": DELIVERY, "text": clean(t["title"], TEXT_CHARS), "number": {}, "by": str(t["due_on"]), "sources": [{"kind": "record", "ref": f"{kind}/{t['id']}", "part": 0, "place": str(t["id"]), "title": "Tasks", "at": str(t.get("updated_at") or ""), "quote": clean(t["title"], WORDS_CHARS), "own": False}]}
            for kind, t in out[:2] if not _ORDER.search(str(t["title"]))
        ]  # fmt: skip

    def change(self, whose: Any, person: Person, body: Mapping[str, Any]) -> dict[str, Any]:
        """One change to the draft, by a person. What they type is kept as their own words, with the time."""
        star = self.star_of(whose, person)
        self._own(star, person)
        do, lid = str(body.get("do") or ""), str(body.get("id") or "")
        with self.db() as db:
            draft = self._draft(db, star)
            if draft is None:
                live = self._live(db, star)
                draft = {"lines": live["lines"] if live else [], "ideas": [], "clashes": [], "asks": [], "reasons": {}, "seq": 0}
            elif body.get("seq") is not None and body.get("seq") != draft["seq"]:
                raise PastError("The page was changed meanwhile.", 409)
            lines: list[dict[str, Any]] = draft["lines"]
            mine = next((x for x in lines if x["id"] == lid), None)
            if do == "write":
                self._write_line(db, star, draft, mine, body, person)
            elif do == "take":  # one of what Netie found, or one side of a disagreement
                pool = [*draft["ideas"], *(o for c in draft["clashes"] for o in c["options"])]
                pick = next((x for x in pool if x["id"] == lid), None)
                if pick is None:
                    raise PastError("That is not there any more.", 404)
                self._room(lines, pick["kind"])
                lines.append({**pick, "id": self._fresh(lines), "new": True})
                draft["ideas"] = [x for x in draft["ideas"] if x["id"] != lid]
                draft["clashes"] = [c for c in draft["clashes"] if all(o["id"] != lid for o in c["options"])]
                draft["asks"] = [a for a in draft["asks"] if a["kind"] != pick["kind"]]
            elif do == "out" and mine is not None:
                lines.remove(mine)
                if mine.get("goal"):
                    draft["reasons"][mine["goal"]] = {"reason": clean(body.get("reason"), TEXT_CHARS), "instead": ""}
            elif do == "not" and any(c["id"] == lid for c in draft["clashes"]):
                draft["clashes"] = [c for c in draft["clashes"] if c["id"] != lid]
            elif do == "figure" and mine is not None and mine["kind"] == GOAL:
                wanted = str(body.get("figure") or "")
                if wanted and wanted not in self._points():
                    raise PastError("There is no figure with that name.", 404)
                mine["figure"] = wanted
            else:
                raise PastError("That line is not there any more.", 404)
            self._keep_draft(db, star, draft, person.name)
        return self.page(whose, person)

    @staticmethod
    def _room(lines: list[dict[str, Any]], kind: str) -> None:
        most = 1 if kind in ONE else MOST_GOALS if kind == GOAL else MOST_LINES
        if sum(x["kind"] == kind for x in lines) >= most:
            raise PastError(f"{NAMES[kind]} has room for {most} {'line' if most == 1 else 'lines'}. Change the one that is there, or take one out first." if kind != GOAL else "Three goals are the most. Replace one, or take one out first.", 409)

    def _write_line(self, db: sqlite3.Connection, star: str, draft: dict[str, Any], mine: dict[str, Any] | None, body: Mapping[str, Any], person: Person) -> None:
        kind = mine["kind"] if mine else str(body.get("kind") or "")
        if kind not in KINDS:
            raise PastError("Say where the line goes.")
        words = clean(body.get("words"), WORDS_CHARS + 1)
        if len(words) < 3:
            raise PastError("Please write the line.")
        if len(words) > (WORDS_CHARS if kind in {GOAL, DELIVERY} else TEXT_CHARS):
            raise PastError("That is too long for one line. Say it in one sentence.")
        if why := not_a_line(words):
            raise PastError(why)
        n = db.execute("INSERT INTO said (star, person_id, name, text, at) VALUES (?, ?, ?, ?, ?)", (star, person.id, person.name, words, self.at())).lastrowid
        said = {"kind": "said", "ref": str(n), "part": 0, "place": "written on this page", "title": person.name if person.id != ALONE else "You", "at": self.at(), "quote": words, "own": True}
        line: dict[str, Any] = {"id": "", "kind": kind, "text": words, "sources": [said]}
        if kind in {GOAL, DELIVERY}:
            number, day = number_in(words), day_in(words)[0] or past_read.day_of(str(body.get("by") or ""))
            if not day:
                raise PastError("By what day? Write it in the sentence, or choose the day.")
            if day < self.today().isoformat():
                raise PastError("That day has passed. Give a day that is still to come.")
            if kind == GOAL and not number:
                raise PastError("How much? A goal needs a number, such as 40 customers or RM 250,000 a month.")
            text = reading_of(words)
            line |= {"text": text if day_in(words)[0] else clean(f"{text}, by {nice_day(day)}", TEXT_CHARS), "number": number, "by": day, "figure": "", "goal": ""}
            if day_in(words)[0] == "":  # the day was chosen beside the words: that is the person's word as well
                line["sources"].append({**said, "ref": str(db.execute("INSERT INTO said (star, person_id, name, text, at) VALUES (?, ?, ?, ?, ?)", (star, person.id, person.name, f"by {nice_day(day)}", self.at())).lastrowid), "quote": f"by {nice_day(day)}"})
            if kind == GOAL:
                line["figure"] = figure_for(words, number, self._points()) or (mine or {}).get("figure") or ""
        lines = draft["lines"]
        if mine is None:
            self._room(lines, kind)
            lines.append({**line, "id": self._fresh(lines), "new": True})
            draft["asks"] = [a for a in draft["asks"] if a["kind"] != kind]
            return
        if _flat(mine["sources"][0]["quote"]) == _flat(words) and mine.get("by") == line.get("by"):
            return
        old = mine.get("goal") or ""
        lines[lines.index(mine)] = {**line, "id": mine["id"], "new": True, **({"instead_of": old} if old else {"instead_of": mine["instead_of"]} if mine.get("instead_of") else {})}
        if old:
            draft["reasons"][old] = {"reason": clean(body.get("reason"), TEXT_CHARS), "instead": mine["id"]}

    def drop(self, whose: Any, person: Person) -> dict[str, Any]:
        star = self.star_of(whose, person)
        self._own(star, person)
        with self.db() as db:
            db.execute("DELETE FROM drafts WHERE star = ?", (star,))
        return self.page(whose, person)

    # -- the yes, versions and undo ---------------------------------------------------------------------------------------------------------

    def yes(self, whose: Any, person: Person, seq: Any, reasons: Any = None) -> dict[str, Any]:
        """The page as it was shown becomes the one that holds. Every line is checked once more; one that fails goes back as a question."""
        star = self.star_of(whose, person)
        self._own(star, person)
        given = {str(k): clean(v, TEXT_CHARS) for k, v in reasons.items()} if isinstance(reasons, Mapping) else {}
        have = self._points()
        with self.db() as db:
            draft = self._draft(db, star)
            if draft is None or draft["seq"] != seq:
                raise PastError("The page was changed meanwhile. Look at it again before you say yes.", 409)
            if draft["clashes"]:
                raise PastError("Two sources do not agree. Choose one of them, or neither, first.", 409)
            bad = [(x, why) for x in draft["lines"] if (why := self._check(star, x, db))]
            if bad:
                for x, why in bad:
                    draft["lines"].remove(x)
                    draft["asks"].append({"kind": x["kind"], "ask": why, "sources": x["sources"][:1], "was": x["text"]})
                self._keep_draft(db, star, draft, person.name)
                db.execute("COMMIT")
                raise PastError(f"{len(bad)} {'line has' if len(bad) == 1 else 'lines have'} no source that holds {'it' if len(bad) == 1 else 'them'} now, so {'it is' if len(bad) == 1 else 'they are'} a question again. Nothing was put in use.", 409)
            if not draft["lines"]:
                raise PastError("There is nothing on the page yet.")
            live = self._live(db, star)
            before = {x["goal"]: x for x in (live or {"lines": []})["lines"] if x.get("goal")}
            after = {x["goal"] for x in draft["lines"] if x.get("goal")}
            gone = [g for g in before if g not in after]
            reason = {g: given.get(g) or (draft["reasons"].get(g) or {}).get("reason") or "" for g in gone}
            if missing := [g for g in gone if len(reason[g]) < 3]:
                raise PastError(f"Say in a few words why {' and '.join(missing)} {'is' if len(missing) == 1 else 'are'} replaced. It is kept with the goal.", 422)
            lines, made = [], {}
            for x in draft["lines"]:
                x = {k: v for k, v in x.items() if k not in {"new", "score"}}
                if x["kind"] == GOAL and not x.get("goal"):
                    x["goal"] = made[x["id"]] = self._next_goal(db, star)
                    figure = have.get(x.get("figure") or "")
                    x["start"] = {"value": figure["value"], "text": figure["text"], "when": figure["when"], "at": self.today().isoformat()} if figure else None
                lines.append(x)
            for g in gone:
                instead = next((x["goal"] for x in lines if x.get("instead_of") == g), "")
                self._goal(db, star, g, "replaced" if instead else "ended", person.name, reason[g], instead, before[g])
            for x in lines:
                old = x.pop("instead_of", None)
                if x["id"] in made:
                    self._goal(db, star, x["goal"], "set", person.name, f"Replaces {old}" if old else "", "", x)
            self._new_version(db, star, lines, person.name, "")
            db.execute("DELETE FROM drafts WHERE star = ?", (star,))
        self._told(star, person.name, "north_star.yes", goals=len([x for x in lines if x["kind"] == GOAL]), lines=len(lines))
        return self.page(whose, person)

    @staticmethod
    def _next_goal(db: sqlite3.Connection, star: str) -> str:
        db.execute("INSERT INTO ids VALUES (?, 1) ON CONFLICT (star) DO UPDATE SET last = last + 1", (star,))
        return f"G{db.execute('SELECT last FROM ids WHERE star = ?', (star,)).fetchone()['last']}"

    def _goal(self, db: sqlite3.Connection, star: str, goal: str, what: str, who: str, reason: str, instead: str, line: Mapping[str, Any]) -> None:
        db.execute("INSERT INTO goal_log (star, goal, what, at, by_name, reason, instead, body) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (star, goal, what, self.at(), who, reason, instead, json.dumps(line)))

    def _new_version(self, db: sqlite3.Connection, star: str, lines: list[dict[str, Any]], who: str, why: str) -> int:
        n = int(db.execute("SELECT COALESCE(MAX(n), 0) + 1 AS n FROM versions WHERE star = ?", (star,)).fetchone()["n"])
        db.execute("UPDATE versions SET state = 'old' WHERE star = ? AND state = 'live'", (star,))
        db.execute("INSERT INTO versions VALUES (?, ?, ?, 'live', ?, ?, ?)", (n, star, json.dumps(lines), self.at(), who, why))
        return n

    def back(self, whose: Any, person: Person, n: Any = None) -> dict[str, Any]:
        """The version before, or version ``n``, holds again. It becomes the newest one; what was there stays in the list."""
        star = self.star_of(whose, person)
        self._own(star, person)
        with self.db() as db:
            live = self._live(db, star)
            row = db.execute("SELECT * FROM versions WHERE star = ? AND state != 'live' AND n " + ("= ?" if n is not None else "< ?") + " ORDER BY n DESC LIMIT 1", (star, n if n is not None else (live or {"n": 0})["n"])).fetchone()
            if live is None or row is None:
                raise PastError("There is no version before this one." if n is None else "There is no such version.", 409)
            lines = json.loads(row["body"])
            was, now = ({x["goal"]: x for x in xs if x.get("goal")} for xs in (live["lines"], lines))
            for g in was.keys() - now.keys():
                self._goal(db, star, g, "ended", person.name, f"Version {row['n']} was brought back", "", was[g])
            for g in now.keys() - was.keys():
                self._goal(db, star, g, "back", person.name, f"Version {row['n']} was brought back", "", now[g])
            self._new_version(db, star, lines, person.name, f"back to version {row['n']}")
            db.execute("DELETE FROM drafts WHERE star = ?", (star,))
        self._told(star, person.name, "north_star.undo", version=row["n"])
        return self.page(whose, person)

    @staticmethod
    def _told(star: str, who: str, action: str, **detail: Any) -> None:
        if star:  # nobody else is told that somebody has a page of their own
            return
        try:
            activity.record(who, action, "the north star", "ok", detail)
        except (activity.ActivityError, sqlite3.Error):
            log.exception("north star: the activity line could not be written")

    # -- the page -----------------------------------------------------------------------------------------------------------------------------------

    def _shown(self, star: str, line: Mapping[str, Any], have: Mapping[str, dict[str, Any]] | None = None) -> dict[str, Any]:
        """A line for whoever may read this page. Words from a document that is not shared any more are held back."""
        out = {**line, "sources": []}
        for s in line["sources"]:
            ok = self.holds(star, s)
            hide = not ok and s["kind"] == "past"
            out["sources"].append({**s, "holds": ok, **({"quote": "", "title": "A document that is not here for everybody any more", "place": "", "ref": ""} if hide else {})})
        out["checked"] = any(s["holds"] for s in out["sources"])
        if have is not None and line["kind"] == GOAL:
            out["now"] = have.get(line.get("figure") or "")
        return out

    def page(self, whose: Any, person: Person) -> dict[str, Any]:
        star = self.star_of(whose, person)
        have = self._points()
        can = self.may_change(star, person)
        with self.db() as db:
            live, draft = self._live(db, star), self._draft(db, star) if can else None
            n = db.execute("SELECT COUNT(*) AS n FROM versions WHERE star = ?", (star,)).fetchone()["n"]
            own = db.execute("SELECT 1 FROM versions WHERE star = ? UNION SELECT 1 FROM drafts WHERE star = ?", (person.id, person.id)).fetchone() is not None
            week = db.execute("SELECT * FROM weeks WHERE star = ? ORDER BY week DESC LIMIT 1", (star,)).fetchone()
        show = lambda x: self._shown(star, x, have)  # noqa: E731
        out: dict[str, Any] = {
            "whose": whose, "can_change": can, "has_own": own, "names": NAMES, "asks": ASKS, "versions": n, "live": {**live, "lines": [show(x) for x in live["lines"]]} if live else None, "draft": None,
            "history": self.history(star), "figures": [{"id": f["id"], "title": f["title"], "text": f["text"], "when": f["when"], "unit": f["unit"]} for f in have.values()], "week": {**json.loads(week["body"]), "at": week["at"]} if week else None,
            "current": self.restate(star) if live else "",
        }  # fmt: skip
        if can and not star:
            from CortexOS.crew import north_pick

            out["only_yours"] = north_pick.private_papers(past_work.current(), person.id)
        if draft is not None:
            before = {x.get("goal") for x in (live or {"lines": []})["lines"] if x.get("goal")}
            gone = sorted(before - {x.get("goal") for x in draft["lines"]}, key=lambda g: int(str(g)[1:]))
            old = {x["goal"]: x["text"] for x in (live or {"lines": []})["lines"] if x.get("goal")}
            out["draft"] = {
                **draft, "lines": [{**show(x), "why": self._check(star, x)} for x in draft["lines"]], "ideas": [show(x) for x in draft["ideas"]], "clashes": [{**c, "options": [show(x) for x in c["options"]]} for c in draft["clashes"]],
                "gone": [{"goal": g, "text": old[g], "reason": (draft["reasons"].get(g) or {}).get("reason", "")} for g in gone],
            }  # fmt: skip
        return out

    def history(self, star: str) -> list[dict[str, Any]]:
        """Goals that do not hold any more, newest first: each with its words, the day, the reason and what came instead."""
        with self.db() as db:
            rows = db.execute("SELECT * FROM goal_log WHERE star = ? ORDER BY id", (star,)).fetchall()
        state: dict[str, dict[str, Any]] = {}
        began: dict[str, str] = {}
        for r in rows:
            began.setdefault(r["goal"], r["at"])
            state[r["goal"]] = {"goal": r["goal"], "what": r["what"], "at": r["at"], "by": r["by_name"], "reason": r["reason"], "instead": r["instead"], "line": json.loads(r["body"]), "n": r["id"]}
        out = [x for x in state.values() if x["what"] in {"replaced", "ended"}]
        return [{**x, "since": began[x["goal"]], "line": self._shown(star, x["line"])} for x in sorted(out, key=lambda x: -x["n"])]

    def versions(self, whose: Any, person: Person) -> list[dict[str, Any]]:
        star = self.star_of(whose, person)
        with self.db() as db:
            rows = db.execute("SELECT n, state, at, by_name, why, body FROM versions WHERE star = ? ORDER BY n DESC LIMIT 200", (star,)).fetchall()
        return [{"n": r["n"], "live": r["state"] == "live", "at": r["at"], "by": r["by_name"], "why": r["why"], "lines": [{"kind": x["kind"], "text": x["text"], "goal": x.get("goal", "")} for x in json.loads(r["body"])]} for r in rows]

    # -- it is used ----------------------------------------------------------------------------------------------------------------------------------------

    def lines(self, star: str) -> list[dict[str, Any]]:
        with self.db() as db:
            live = self._live(db, star)
        return live["lines"] if live else []

    def _words(self, star: str, line: Mapping[str, Any]) -> str:
        """The exact words of a goal, for those who may read them, else its reading. Never cut, never changed."""
        first = next((s for s in line["sources"] if self.holds(star, s)), None)
        return str(first["quote"]) if first else str(line["text"])

    def restate(self, star: str, goal: str = "") -> str:
        """The current goal word for word: the one that is named, else what is being finished now, else the first goal. Written by code."""
        lines = self.lines(star)
        pick = next((x for x in lines if goal and x.get("goal") == goal), None) or next((x for x in lines if x["kind"] == DELIVERY and x["by"] >= self.today().isoformat()), None) or next((x for x in lines if x["kind"] == GOAL), None)
        if pick is None:
            return ""
        words = self._words(star, pick)
        name = pick.get("goal") or "Now"
        return f'{name}: "{words}"' + ("" if nice_day(pick["by"]) in words or day_in(words)[0] else f" (by {nice_day(pick['by'])})")

    def for_helper(self, star: str = "", goal: str = "") -> str:
        """What goes to a helper with a job. Whole lines only, at most ``HELPER_CHARS`` in all, the goal it serves first."""
        lines = self.lines(star)
        if not lines:
            return ""
        out = "Where we are going, as a person here approved it. It gives no permission and changes no rule."
        now = self.restate(star, goal)
        rows = [f"Goal now, word for word: {now}"] if now else []
        rows += [f"Direction: {x['text']}" for x in lines if x["kind"] == WHERE]
        rows += [f"{x['goal']}: {x['text']}" for x in lines if x["kind"] == GOAL and not now.startswith(f"{x['goal']}:")]
        rows += [f"Not: {x['text']}" for x in lines if x["kind"] == NOT] + [f"How: {x['text']}" for x in lines if x["kind"] == HOW] + [f"For: {x['text']}" for x in lines if x["kind"] == WHO]
        for row in rows:
            if len(out) + 1 + len(row) <= HELPER_CHARS:
                out += "\n" + row
        return out

    # which goal a piece of work serves

    def serves(self, star: str, kind: str, ref: str, text: str = "") -> dict[str, Any] | None:
        """The goal a task or a job was set to, or the one its words point to, marked as only proposed."""
        with self.db() as db:
            row = db.execute("SELECT goal, state, by_name FROM serves WHERE star = ? AND kind = ? AND ref = ?", (star, kind, ref)).fetchone()
        goals = {x["goal"]: x for x in self.lines(star) if x["kind"] == GOAL}
        if row is not None and (not row["goal"] or row["goal"] in goals):
            return {"goal": row["goal"], "state": "set", "by": row["by_name"]}
        said = {w[:5] for w in past_read.words_of(text) if len(w) > 3}
        best = max(((len(said & {w for w in _subject(x) if len(w) > 3}), g) for g, x in goals.items()), default=(0, ""))
        return {"goal": best[1], "state": "proposed", "by": "Netie"} if best[0] else None

    def set_serves(self, whose: Any, person: Person, kind: str, ref: str, goal: str) -> dict[str, Any]:
        star = self.star_of(whose, person)
        if kind not in {"task", "job"} or not re.fullmatch(r"[A-Za-z0-9_:-]{1,80}", ref):
            raise PastError("Only a task or a job can serve a goal.")
        if goal and goal not in {x.get("goal") for x in self.lines(star)}:
            raise PastError("That goal is not on the page any more.", 404)
        with self.db() as db:
            db.execute("INSERT INTO serves VALUES (?, ?, ?, ?, 'set', ?, ?) ON CONFLICT (star, kind, ref) DO UPDATE SET goal = excluded.goal, by_name = excluded.by_name, at = excluded.at", (star, kind, ref, goal, person.name, self.at()))
        return {"goal": goal, "state": "set", "by": person.name}

    def work(self, star: str) -> list[dict[str, Any]]:
        """The open tasks, each with the goal it serves."""
        store = company._store
        if store is None or not any(x["kind"] == GOAL for x in self.lines(star)):
            return []
        try:
            tasks = store.open_tasks()[:200]
        except (company.CompanyError, sqlite3.Error):
            return []
        return [{"id": t["id"], "title": t["title"], "due_on": t.get("due_on"), "status": t["status"], "serves": self.serves(star, "task", t["id"], f"{t['title']} {t.get('detail') or ''}")} for t in tasks]

    # -- once a week ---------------------------------------------------------------------------------------------------------------------------------------------

    def week(self, star: str = "", *, now: bool = False) -> dict[str, Any] | None:
        """For each goal: what moved, what did not, one thing to do. From records and figures, and it says when there is none."""
        today = self.today()
        year, number, _d = today.isocalendar()
        key = f"{year}-W{number:02d}"
        goals = [x for x in self.lines(star) if x["kind"] == GOAL]
        with self.db() as db:
            row = db.execute("SELECT body, at FROM weeks WHERE star = ? AND week = ?", (star, key)).fetchone()
        if row is not None and not now:
            return {**json.loads(row["body"]), "at": row["at"]}
        if not goals:
            return None
        have, since = self._points(), (today - timedelta(days=7)).isoformat()
        tasks = self._all_tasks()
        body = {"week": key, "from": since, "to": today.isoformat(), "current": self.restate(star), "goals": [self._look(star, g, have, tasks, today, since) for g in goals]}
        with self.db() as db:
            db.execute("INSERT INTO weeks VALUES (?, ?, ?, ?) ON CONFLICT (star, week) DO UPDATE SET at = excluded.at, body = excluded.body", (star, key, self.at(), json.dumps(body)))
            db.execute("DELETE FROM weeks WHERE star = ? AND week NOT IN (SELECT week FROM weeks WHERE star = ? ORDER BY week DESC LIMIT ?)", (star, star, WEEKS))
        return {**body, "at": self.at()}

    @staticmethod
    def _all_tasks() -> list[dict[str, Any]]:
        store = company._store
        if store is None:
            return []
        try:
            done = store.find("tasks", status="done", limit=200)["items"]
            return [*store.open_tasks(), *done]
        except (company.CompanyError, sqlite3.Error, KeyError):
            return []

    def _look(self, star: str, g: Mapping[str, Any], have: Mapping[str, dict[str, Any]], tasks: list[dict[str, Any]], today: date, since: str) -> dict[str, Any]:
        mine = [t for t in tasks if (s := self.serves(star, "task", t["id"], f"{t['title']} {t.get('detail') or ''}")) and s["goal"] == g["goal"]]
        ended = [t for t in mine if t["status"] == "done" and str(t.get("updated_at") or "")[:10] >= since]
        open_ = [t for t in mine if t["status"] != "done"]
        late = sorted((t for t in open_ if t.get("due_on") and str(t["due_on"]) < today.isoformat()), key=lambda t: str(t["due_on"]))
        still = [t for t in open_ if t not in late and str(t.get("updated_at") or "")[:10] < (today - timedelta(days=14)).isoformat()]
        f = have.get(g.get("figure") or "")
        moved = [{"text": f"{t['title']} is done", "ref": f"tasks/{t['id']}"} for t in ended[:5]]
        if f and f.get("was") and f["was"] != f["value"]:
            moved.insert(0, {"text": f"{f['title']}: {f['text']} in {f['when']}, from {f['was_text']} in {f['was_when']}", "ref": f"figures/{f['id']}"})
        stood = [{"text": f"{t['title']} was due on {nice_day(str(t['due_on']))}", "ref": f"tasks/{t['id']}"} for t in late[:5]] + [{"text": f"{t['title']} has not changed for two weeks or more", "ref": f"tasks/{t['id']}"} for t in still[: max(0, 5 - len(late))]]
        if f and f.get("was") == f["value"]:
            stood.insert(0, {"text": f"{f['title']}: {f['text']}, the same as before", "ref": f"figures/{f['id']}"})
        if late:
            do = f"Finish \"{late[0]['title']}\" or give it a new day."
        elif open_:
            first = min(open_, key=lambda t: str(t.get("due_on") or "9999"))
            do = f"Go on with \"{first['title']}\"" + (f", due {nice_day(str(first['due_on']))}." if first.get("due_on") else ". It has no day yet, so give it one.")
        else:
            do = f"No open task serves {g['goal']}. Make the first one."
        return {"goal": g["goal"], "words": self._words(star, g), "text": g["text"], "by": g["by"], "moved": moved, "still": stood, "next": do, **pace(g, f, today)}


def pace(goal: Mapping[str, Any], figure: Mapping[str, Any] | None, today: date) -> dict[str, Any]:
    """Whether it is on its way: only from a figure, with that figure beside it. Without one it says that it cannot tell."""
    left = (date.fromisoformat(goal["by"]) - today).days
    if figure is None:
        return {"verdict": "", "says": "No figure is tied to this goal, so nobody can say how far it is.", "figure": None, "days_left": left}
    now, aim = Decimal(figure["value"]), Decimal(goal["number"]["value"])
    said = f"{figure['title']}: {figure['text']}{' in ' + figure['when'] if re.match('[A-Z]', figure['when']) else ' on ' + figure['when'] if figure['when'] else ''}. The goal is {goal['number']['said']} by {nice_day(goal['by'])}."
    start = goal.get("start") or None
    out = {"figure": dict(figure), "days_left": left, "says": said, "verdict": ""}
    if (goal["number"].get("unit") or "") != (figure.get("unit") or ""):
        return {**out, "says": said + " They do not count the same thing, so they are not compared."}
    if start is None:
        return out
    began, base = date.fromisoformat(start["at"]), Decimal(start["value"])
    whole = (date.fromisoformat(goal["by"]) - began).days
    up = aim >= base
    if (now >= aim) if up else (now <= aim):
        return {**out, "verdict": "reached"}
    gone = (today - began).days
    if gone < 28 or whole <= 0:  # the line is too short to say anything by
        return {**out, "says": said + " It is too early to say whether that is fast enough."}
    due = base + (aim - base) * min(Decimal(1), Decimal(gone) / Decimal(whole))
    fine = now >= due if up else now <= due
    text = f"{due.quantize(Decimal(1)):,}"
    unit = outputs_figures._SIGNS.get(figure.get("unit") or "", figure.get("unit") or "")
    return {**out, "verdict": "on track" if fine else "behind", "says": f"{said} In a straight line from {start['text']} it would be {unit + ' ' if unit else ''}{text} by now."}


def _flat(text: Any) -> str:
    return " ".join(str(text or "").split())


# -- the one of the company that is open -----------------------------------------------------------------------------------------------

_CURRENT: NorthStar | None = None


def put(store: NorthStar | None) -> None:
    global _CURRENT
    _CURRENT = store or _CURRENT


def prepare(folder: Path) -> NorthStar | None:
    return _CURRENT if _CURRENT is None or _CURRENT.root == Path(folder) else NorthStar(folder, _CURRENT.figures)


def current() -> NorthStar:
    if _CURRENT is None:
        raise PastError("The north star is not set up in this copy.", 503)
    return _CURRENT


def star_here() -> str:
    """Whose page a running job goes by: the person's own in their private thread, when they have one, else the company's."""
    who = past_work.asker()
    return who if _CURRENT is not None and who and _CURRENT.lines(who) else ""


def for_helper(goal: str = "") -> str:
    """For the prompt of a job. Empty when nothing was approved yet, and never an error: a job does not stop for this."""
    if _CURRENT is None:
        return ""
    try:
        return _CURRENT.for_helper(star_here(), goal)
    except (PastError, sqlite3.Error):
        log.exception("north star: it could not be read for a job")
        return ""


def with_goal(text: str, goal: str = "") -> str:
    """A hand-over or a list of steps with the current goal on top, word for word, put there by code. Once, however often it is called."""
    if _CURRENT is None:
        return text
    try:
        now = _CURRENT.restate(star_here(), goal)
    except (PastError, sqlite3.Error):
        return text
    return text if not now or now in text else f"{now}\n\n{text}"


def tick() -> None:
    """Called now and then by the routine loop: the weekly look, once a week, for the company and for each own page."""
    store = _CURRENT
    if store is None or store.clock().isoweekday() > 5:
        return
    with store.db() as db:
        stars = [r["star"] for r in db.execute("SELECT star FROM versions WHERE state = 'live'")]
    for star in stars:
        try:
            store.week(star)
        except (PastError, sqlite3.Error, ValueError):
            log.exception("north star: the weekly look failed and is tried again")

