"""Words about the company's own map: which things and figures a sentence names, and what a card may be set to.

A name is matched whole, in one or in many (order, orders), and never by nearness: a word that is almost the name of a
thing is another word. What is named and not confirmed is refused by its name.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from CortexOS.crew import constructor
from CortexOS.crew.constructor import NAME, STEPS, TOLD, Onto, cap
from CortexOS.crew.netie_brain import BrainError, plain_key
from CortexOS.crew.outputs_figures import clean

#: Words that lead to a name and are no part of what is wanted of it.
_LEAD = frozenset(
    "a an and all also any are as at by check count do does each every find first for from get give go have here how i in is it its let list look make many me much my new now of on one only open or our out per please prepare put read see show some sum tell that the their them then there these they this those to total up us was we what when where which who with work write"
    " monday tuesday wednesday thursday friday saturday sunday mondays tuesdays wednesdays thursdays fridays weekday weekdays day week month morning top biggest largest highest best most lowest smallest last next am pm netie".split()
)
_DO = r"(?:show|write|make|let|list|tell|ask|put|then|send|also|give|wait|draw|keep|sort|choose)"
_WHICH = re.compile(
    rf"\s*,?\s*((?:that|which|who|whose|where|from|in|over|under|without|with|due|since|before|after|between|not|are|is)\b(?! (?:excel|short|slides|a (?:note|list)|one line|me\b|us\b))[^,.;:?]*?)(?=\s*(?:$|[,.;:?]| and {_DO}\b| then\b| every\b| each\b| largest first| biggest first))"
)
_SPLIT = re.compile(r"\s*(?:,\s*)?(?:split |shown |counted )?(?:by|per|for each|for every|of each|for all|in each|each|every)\s+(?:the |our |my |single )?")


def _forms(word: str) -> str:
    """One word as a person may write it, in one or in many."""
    if not word.isascii():
        return re.escape(word)
    base = word[:-3] + "y" if word.endswith("ies") and len(word) > 4 else word[:-2] if re.search(r"(?:s|x|ch|sh)es$", word) else word[:-1] if word.endswith("s") and not word.endswith("ss") and len(word) > 3 else word
    forms = {word, base, base + "s", base + "es", *([base[:-1] + "ies"] if base.endswith("y") else [])}
    return "(?:" + "|".join(sorted(map(re.escape, forms), key=len, reverse=True)) + ")"


def _pattern(name: str) -> re.Pattern[str] | None:
    parts = plain_key(name).split()
    if not parts or all(p in _LEAD for p in parts) or (len("".join(parts)) < 3 and "".join(parts).isascii()):
        return None  # a name like "all" says nothing in a sentence; it can still be pressed
    whole = r"[\s_-]+".join(map(_forms, parts))
    return re.compile((r"\b" if parts[0].isascii() else "") + whole + (r"\b" if parts[-1].isascii() else ""))


def names(onto: Onto) -> list[str]:
    return [r["name"] for rows in (onto.things, onto.figures) for r in rows.values()][:800]


def _hits(t: str, onto: Onto, strict: bool, several: bool = False) -> list[dict[str, Any]]:
    """What is named, from left to right. The longest name wins, then what is confirmed."""
    found = []
    for kind in ("figure", "thing"):
        for i, row in onto.of(kind).items():
            if (row["use"] or strict) and (not several or len(plain_key(row["name"]).split()) > 1) and (p := _pattern(row["name"])):
                found += [{"at": m.start(), "end": m.end(), "kind": kind, "id": i, "row": row} for m in p.finditer(t)]
    asks_how_many = bool(re.search(r"\b(?:how (?:many|much)|total|number of)\b", t))

    def worth(x: Mapping[str, Any]) -> tuple[int, bool, bool]:
        split = bool(re.match(r"\s*(?:,\s*)?(?:by|per|for (?:each|every))\b", t[x["end"] :]))
        return (x["end"] - x["at"], bool(x["row"]["use"]), (x["kind"] == "figure") == (asks_how_many or split))

    out: list[dict[str, Any]] = []
    for x in sorted(found, key=worth, reverse=True):
        if all(x["end"] <= y["at"] or x["at"] >= y["end"] for y in out):
            out.append(x)
    return sorted(out, key=lambda x: int(x["at"]))


def _before(t: str, at: int, floor: int) -> tuple[str, int]:
    """Up to three words right before a name that say which ones: late, open, unpaid."""
    kept: list[str] = []
    for m in reversed(list(re.finditer(r"[^\s]+", t[floor:at]))):
        if len(kept) == 3 or not m[0].isalpha() or m[0] in _LEAD:
            break
        kept.insert(0, m[0])
        at = floor + m.start()
    return " ".join(kept), at


_EACH = re.compile(r"\bhow many\s+(?P<what>.{2,80}?)\s+(?:does|do|did|has|have|had|is there for|are there for|are there per|for|per|from)?\s*\b(?:each|every)\s+(?P<whose>.{2,80}?)(?P<end>\s+(?:have|has|had|got|supply|supplies|sell|sells|hold|holds|own|owns)\b|(?=[,.?!]|$))")


def _counted(t: str, onto: Onto) -> tuple[list[tuple[str, dict[str, Any]]], str] | None:
    """"How many products does each supplier have" is one confirmed count, split by the other thing. None: it is not that."""
    m = _EACH.search(t)
    if m is None:
        return None
    what, whose = ([x for x in _hits(m[g], onto, True) if x["kind"] == "thing" and x["row"]["use"] and not m[g][: x["at"]].strip(" the") and not m[g][x["end"] :].strip()] for g in ("what", "whose"))
    if len(what) != 1 or len(whose) != 1 or what[0]["id"] == whose[0]["id"]:
        return None
    # The count of the thing itself, by its formula and by its name: "invoiced customer count" is another one.
    name = _forms(plain_key(what[0]["row"]["name"]).split()[-1])
    full = " ".join([*plain_key(what[0]["row"]["name"]).split()[:-1], name])
    counts = [
        (i, f) for i, f in onto.figures.items()
        if f["use"] and f["on"] == what[0]["id"] and re.fullmatch(r"count\((?:distinct\s+)?[\w.*]+\)", str(f["formula"]).strip().lower())
        and re.fullmatch(rf"(?:total )?(?:{full} (?:count|total)|(?:number|count) of (?:the )?{full})", plain_key(f["name"]))
    ]  # fmt: skip
    if len(counts) != 1 or whose[0]["id"] not in counts[0][1]["by"]:
        return None
    i, f = counts[0]
    does = _does("figure")
    return [(does, {STEPS[does][1]: i, STEPS[does][2]: whose[0]["id"], "called": f["name"], "down": True})], " ".join((t[: m.start()] + " " + t[m.end() :]).split())


def named_in(t: str, onto: Onto, strict: bool = False, several: bool = False) -> tuple[list[tuple[str, dict[str, Any]]], str]:
    """(the reading steps a sentence means, what is left of the sentence). ``strict``: what is not confirmed is refused by name.
    ``several``: only names of two words and more, which nobody says by chance."""
    if not (onto.things or onto.figures):
        return [], t
    if (strict or several) and (one := _counted(t, onto)):
        return one
    hits = _hits(t, onto, strict, several)
    for x in hits:
        if not x["row"]["use"]:
            raise BrainError(onto.refuse(x["kind"], x["id"]))
    out: list[tuple[str, dict[str, Any]]] = []
    gone: list[tuple[int, int]] = []
    used: set[int] = set()
    floor = 0
    for n, x in enumerate(hits):
        if n in used:
            continue
        used.add(n)
        after = hits[n + 1] if n + 1 < len(hits) else None
        between = t[x["end"] : after["at"]] if after else ""
        end, down = x["end"], bool(re.search(r"\b(?:biggest|largest|highest|best|top|most)\b", t))
        if x["kind"] == "thing" and after and after["kind"] == "figure" and re.fullmatch(r"\s*by\s+(?:the )?", between):
            x, second, end, down = after, x, after["end"], True  # the largest customers by sales
            used.add(n + 1)
        elif after and after["kind"] == "thing" and (_SPLIT.fullmatch(between) if x["kind"] == "figure" else re.fullmatch(r",?\s*(?:with|and|beside)\s+(?:its|their|the)\s+", between)):
            second, end = after, after["end"]
            used.add(n + 1)
        else:
            second = None
        reach = x["row"]["by"] if x["kind"] == "figure" else onto.reach(x["id"])
        if second and second["id"] not in reach:
            raise BrainError(f'No confirmed link leads from "{x["row"].get("on_name") or x["row"]["name"]}" to "{second["row"]["name"]}", so they cannot be put together.')
        start = min(x["at"], second["at"] if second else x["at"])
        which, start = _before(t, start, floor)
        m = _WHICH.match(t, end)
        # Another name in the words after it means that they are about that one.
        if m and not any(end <= y["at"] < m.end(1) for k, y in enumerate(hits) if k not in used):
            which, end = " ".join(filter(None, [which, m[1]])), m.end(1)
        with_: dict[str, Any] = {STEPS[_does(x["kind"])][1]: x["id"], "called": x["row"]["name"]}
        if second:
            with_[STEPS[_does(x["kind"])][2]] = second["id"]
            if x["kind"] == "figure" and down:
                with_["down"] = True
        if which:
            with_["only"] = clean(which, 160)
        out.append((_does(x["kind"]), with_))
        gone.append((start, end))
        floor = end
    left = t
    for a, b in reversed(gone):
        left = left[:a] + " " + left[b:]
    return out[:3], " ".join(left.split())


def _does(kind: str) -> str:
    return "read_measure" if kind == "figure" else "read_thing"


def title(step: Mapping[str, Any], onto: Onto) -> str:
    row, second, called = constructor.subject(step, onto)
    name = row["name"] if row else called
    return clean(cap(name) + (f" {'for each' if step['does'] == 'read_measure' else 'with its'} {second['name']}" if second else ""), NAME)


def not_said(body: Mapping[str, Any], t: str, onto: Onto) -> list[str]:
    """What a model took that nobody named: said, so that a wrong guess is seen at once."""
    out = []
    for s in body["steps"]:
        if s["does"] in STEPS and (row := constructor.subject(s, onto)[0]) and (p := _pattern(row["name"])) and not p.search(t):
            out.append(f'You did not name "{row["name"]}". Netie took your words to mean it.')
    return out[:2]


def offers(onto: Onto) -> list[str]:
    """Sentences that work on this map."""
    out = []
    for f in onto.usable("figure").values():
        out.append(f"Show me {f['name']}" + (f" for each {onto.things[f['by'][-1]]['name']}, largest first" if f["by"] else ""))
    first = next(iter(sorted(onto.usable("thing").values(), key=lambda r: -(r["rows"] or 0))), None)
    return [*out[:2], *([f"Every Monday at 8:00, list every {first['name']}"] if first else [])]


def not_there(t: str, onto: Onto) -> tuple[str, list[str]]:
    """(why nothing was drawn, sentences that would work)"""
    m = re.search(r"\b(?:show|list|read|count|find|get|look at|see|work out|how many|how much|which|total)\b(?: me| out| up)?((?: [^\s,.;:?]+){1,6})", t)
    words: list[str] = []
    for w in (m[1].split() if m else []):
        if w in _LEAD:
            if words:
                break
            continue
        words.append(w)
    if onto.state != TOLD:
        return onto.say, []
    have = [r["name"] for r in onto.usable("thing").values()][:8]
    noun = " ".join(words[:3])
    said = f'There is no "{noun}" on your company\'s map.' if noun else "Netie did not understand what to look at."
    return said + (f" It has: {', '.join(have)}." if have else " Nothing is confirmed there yet."), offers(onto)


def for_a_model(sentence: str, onto: Onto) -> dict[str, Any]:
    """The part of the map that a sentence may mean, by id, the ones it names first."""
    said = plain_key(sentence)

    def pick(kind: str) -> list[tuple[str, dict[str, Any]]]:
        rows = list(onto.usable(kind).items())
        return sorted(rows, key=lambda r: 0 if (p := _pattern(r[1]["name"])) and p.search(said) else 1)[:60]

    things, figures = pick("thing"), pick("figure")
    out: dict[str, Any] = {}
    if things:
        out["things confirmed in its data"] = [{"id": i, "name": r["name"], "says": clean(r["says"], 100), "linked to": onto.reach(i)[:12]} for i, r in things]
    if figures:
        out["figures confirmed in its data"] = [{"id": i, "name": r["name"], "says": clean(r["says"], 100), "can be split by": r["by"][:12]} for i, r in figures]
    return out


# -- a card that stands on the map ------------------------------------------------------------------------


def mark(step: Mapping[str, Any]) -> str:
    _, slot, second = STEPS[step["does"]]
    return f"{step['does']}:{step['with'].get(slot)}:{step['with'].get(second) or ''}"


def marks(body: Mapping[str, Any]) -> frozenset[str]:
    return frozenset(mark(s) for s in body["steps"] if s["does"] in STEPS)


def settle(step: dict[str, Any], onto: Onto, had: Iterable[str] = ()) -> list[str]:
    """The names of a new card become ids, or the reason why not. A card that stood here before is judged when it runs, so
    that a thing taken away in DMS does not stop a person from changing the rest."""
    kind, slot, second = STEPS[step["does"]]
    w = step["with"]
    if not w.get(slot):
        return []
    row = onto.of(kind).get(str(w[slot]))
    if mark(step) in had:
        if row:
            w["called"] = row["name"]
        return []
    if why := onto.refuse(kind, w[slot]):
        return [why]
    w[slot] = onto.find(kind, w[slot])
    row = onto.of(kind)[w[slot]]
    w["called"] = row["name"]
    if w.get(second):
        if why := onto.refuse("thing", w[second]):
            return [why]
        w[second] = onto.find("thing", w[second])
        if w[second] not in (row["by"] if kind == "figure" else onto.reach(w[slot])):
            return [f'no confirmed link leads from "{row.get("on_name") or row["name"]}" to "{onto.things[w[second]]["name"]}".']
    return []


def chosen(step: dict[str, Any], given: Mapping[str, Any], onto: Onto) -> None:
    """Another thing was chosen on a card: what only went with the old one goes."""
    kind, slot, second = STEPS[step["does"]]
    if slot in given:
        step["with"].pop("called", None)
        row = onto.of(kind).get(str(step["with"].get(slot)))
        if step["with"].get(second) not in ((row or {}).get("by") or [] if kind == "figure" else onto.reach(str(step["with"].get(slot)))):
            step["with"].pop(second, None)


def columns(step: Mapping[str, Any], onto: Onto) -> list[str] | None:
    """The columns its rows had the last time, or those DMS names, or None where nobody knows yet."""
    _, slot, second = STEPS[step["does"]]
    ident, other = str(step["with"].get(slot)), str(step["with"].get(second) or "")
    seen = constructor.maps.columns.get((onto.space, ident, other))
    return list(seen) if seen else None if other else list((onto.things.get(ident) or {}).get("fields") or []) or None


_LABELS = {"thing": "Which thing", "beside": "Together with its", "measure": "Which figure", "by": "For each", "only": "Only those (say which)", "down": "Largest first"}


def field(does: str, name: str, given: Mapping[str, Any], onto: Onto) -> dict[str, Any]:
    kind, slot, second = STEPS[does]
    out: dict[str, Any] = {"label": _LABELS[name]}
    if name == slot:
        rows = {i: r["name"] for i, r in sorted(onto.usable(kind).items(), key=lambda r: r[1]["name"].casefold())}
        now = str(given.get(slot) or "")
        if now and now not in rows:
            rows = {now: f"{constructor.subject({'does': does, 'with': given}, onto)[2]} (cannot be used now)", **rows}
    elif name == second:
        ident = str(given.get(slot) or "")
        reach = (onto.figures.get(ident) or {}).get("by") or [] if kind == "figure" else onto.reach(ident)
        rows = {"": "Nothing, one number" if kind == "figure" else "Nothing else", **{i: onto.things[i]["name"] for i in reach}}
        now = str(given.get(second) or "")
        if now and now not in rows:
            rows[now] = f"{onto.things[now]['name'] if now in onto.things else 'Something that is gone'} (cannot be used now)"
    else:
        return out
    return {**out, "kind": "choice", "options": [{"value": i, "text": cap(t)} for i, t in rows.items()]}
