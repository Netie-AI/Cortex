"""The plan of a page made here: at most fourteen parts from a short list, and nothing that runs.

``tidy`` reads a plan from anywhere (a model, a ready-made one, the page in the app) and lets through only what holds: a part
of the list, a table and a column that are there, a sum that ``apps_formula`` can read, and a figure that the person said or
that stands in the data. What does not hold is named in plain words, so that a model can mend it once and a person knows what
was left out. ``freeze`` puts the data in. ``different`` says in words what is not the same in two pages.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from typing import Any

from CortexOS.crew import apps_data as data
from CortexOS.crew import apps_formula as sums
from CortexOS.crew import day as day_of
from CortexOS.crew import film_check, film_words, secret_mask, video
from CortexOS.crew.apps_data import DATE, FIGURES, MONEY, MONTH, NUM, TEXT, YES, Source, Sources
from CortexOS.crew.outputs_figures import clean, currency_code, day, number
from CortexOS.crew.tables_formula import Wrong

MOST_BLOCKS = 14
MOST_COLUMNS = 8
MOST_POINTS = 24
LOOKS = ("clear", "paper", "bold")
KINDS = ("text", "figures", "chart", "list", "calc", "gallery", "warehouse", "steps", "contact")
NAMES = {"text": "text", "figures": "key figures", "chart": "chart", "list": "list", "calc": "calculator", "gallery": "pictures", "warehouse": "picture of the warehouse", "steps": "steps", "contact": "contact lines"}
HOWS = ("sum", "count", "average", "most", "least", "last")
SHAPES = ("column", "bar", "line")
LINES = ("phone", "mail", "place", "hours", "note")
TESTS = ("is", "not", "less", "most", "more", "least", "empty", "filled", "within", "past")
_ID = re.compile(r"[a-z][a-z0-9]{0,11}")
#: Words that promise something. A page says them only when the person did.
_CLAIM = re.compile(
    r"\b(?:best|worst|leading|guarantee\w*|promis\w*|free|cheapest|lowest|fastest|safest|award\w*|trusted|proven|certified|official|licen[cs]ed|insured|halal|organic|number one|no\. ?1|since \d+|years of|always|never|world.class|premium|top.rated|satisfaction|refund\w*|warranty)\b",
    re.I,
)
_CAPITAL = re.compile(r"(?<![.!?:\u2022]\s)(?<!^)(?<![\"'(])\b[A-Z][a-z]{2,}\b")
_COMMON = set("monday tuesday wednesday thursday friday saturday sunday january february march april may june july august september october november december excel whatsapp english malay chinese ringgit".split())
_WEB = re.compile(r"https?:\S*|www\.\S*|(?<![\w@.-])[A-Za-z0-9-]{2,}(?:\.[a-z]{2,})+\b")


class Refused(ValueError):
    """One plain sentence about one part."""


@dataclass
class Given:
    """What a plan may use: the data, everything the person wrote, the names that are known, and the pictures they gave."""

    sources: Sources
    said: str = ""
    names: str = ""
    pictures: Mapping[str, str] = field(default_factory=dict)  # id -> what it is called
    by_model: bool = False

    def figures(self) -> set[Decimal]:
        return film_words.said_figures(self.said)


# -- words and figures --------------------------------------------------------------------------------------------------------------------


def words(value: Any, limit: int, given: Given, *, may_be: bool = True) -> str:
    """One text of the page, or why it cannot stand there."""
    if value is not None and not isinstance(value, str | int | float):
        raise Refused("one of its texts is not a text")
    text = clean(value, limit)
    if not text:
        if may_be:
            return ""
        raise Refused("it has no name")
    if found := secret_mask.mask(text).found:
        raise Refused(f"it shows something that looks like a {found[0]}")
    if given.by_model:
        if why := invented(text, given):
            raise Refused(why)
        text = text.replace("\u2014", ", ").replace(" ,", ",")
    return text


def invented(text: str, given: Given) -> str:
    """What a model wrote and nobody said. Empty when there is nothing of the kind."""
    known = given.figures() | video.figures(given.names)
    if odd := sorted(film_words.said_figures(text) - known):
        return f"it says {', '.join(f'{n:,}' for n in odd[:3])}, and that figure is neither in the request nor may it stand in a text: a figure from the data goes in key figures, a chart or a list"
    around = f"{given.said} {given.names}".casefold()
    for m in _CLAIM.finditer(text):
        if m[0].casefold() not in around:
            return f'it says "{m[0]}", and nobody said that'
    for m in _CAPITAL.finditer(text):
        if m[0].casefold() not in around and m[0].casefold() not in _COMMON:
            return f'it names "{m[0]}", and nobody mentioned that'
    if _WEB.search(text) and _WEB.search(text)[0].casefold() not in around:  # type: ignore[index]
        return "it has an address of a website that nobody gave"
    if what := film_check.must_not_show(text):
        if not all(w in around for w in re.findall(r"\S+@\S+", text.casefold())) or "email" not in what:
            return f"it shows {what}"
    return ""


#: Figures that say nothing about a company: nothing, one, the places after the point and the whole of a share.
_BARE = {Decimal(n) for n in (0, 1, 2, 3, 100)}


def figure(value: Any, given: Given, *, may_be: bool = True) -> str | None:
    """A figure in a plan. One of a model must have been said."""
    if value in (None, ""):
        if may_be:
            return None
        raise Refused("a figure is missing")
    got = number(value) if not isinstance(value, str) else number(value.strip())
    if got is None or abs(got) >= Decimal(10) ** 15:
        raise Refused(f"{clean(value, 40)!r} is not a figure")
    if given.by_model and abs(got) not in _BARE and abs(got) not in given.figures():
        raise Refused(f"{got:,} is a figure nobody gave")
    return data.digits(got)


# -- one part at a time ------------------------------------------------------------------------------------------------------------------------


def _items(value: Any, most: int) -> list[Mapping[str, Any]]:
    return [x for x in value if isinstance(x, Mapping)][:most] if isinstance(value, list) else []


def _source(raw: Mapping[str, Any], given: Given) -> Source:
    found = given.sources.get(raw.get("from"))
    if found is None:
        raise Refused("the table or figure it uses is not there")
    return found


def _column(name: Any, source: Source, *kinds: str) -> data.Column:
    i = source.column(name)
    if i < 0:
        raise Refused(f"{source.name} has no column {clean(name, 60)!r}. It has: {', '.join(c.name for c in source.columns)}")
    found = source.columns[i]
    if kinds and found.kind not in kinds:
        raise Refused(f"the column {found.name} of {source.name} is not {'a figure' if set(kinds) <= FIGURES else 'of the kind it needs'}")
    return found


def _where(value: Any, source: Source, given: Given) -> list[dict[str, Any]]:
    out = []
    for w in _items(value, 3):
        column, test = _column(w.get("column"), source), str(w.get("test") or "is")
        if test not in TESTS:
            raise Refused(f"{clean(test, 20)!r} is no way to choose rows")
        one: dict[str, Any] = {"column": column.name, "test": test}
        if test in {"empty", "filled", "past"}:
            if test == "past" and column.kind != DATE:
                raise Refused(f"{column.name} is no date")
        elif isinstance(w.get("other"), str) and w["other"]:
            other = _column(w["other"], source)
            if (other.kind in FIGURES) != (column.kind in FIGURES):
                raise Refused(f"{column.name} and {other.name} cannot be compared")
            one["other"] = other.name
        elif test == "within":
            if column.kind != DATE:
                raise Refused(f"{column.name} is no date")
            one["to"] = figure(w.get("to"), given, may_be=False)
        elif column.kind == YES:
            one["to"] = w.get("to") not in (False, None, "", "no", "No", "false")
        elif column.kind in FIGURES:
            one["to"] = figure(w.get("to"), given, may_be=False)
        else:
            if test not in {"is", "not"}:
                raise Refused(f"{column.name} holds words, so it can only be the same or not the same")
            one["to"] = clean(w.get("to"), 120)
            held = {str(v).casefold(): str(v) for v in source.values(source.column(column.name)) if v} | {o.casefold(): o for o in column.options}
            if one["to"].casefold() not in held:
                raise Refused(f"{column.name} never says {one['to']!r}")
            one["to"] = held[one["to"].casefold()]
        out.append(one)
    return out


def _text(raw: Mapping[str, Any], given: Given) -> dict[str, Any]:
    paras = raw.get("paras") if isinstance(raw.get("paras"), list) else re.split(r"\n\s*\n", str(raw.get("paras") or raw.get("text") or ""))
    out = {"paras": [t for p in paras[:8] if (t := words(p, 900, given))], "points": [t for p in (raw.get("points") if isinstance(raw.get("points"), list) else [])[:14] if (t := words(p, 240, given))]}
    if not out["paras"] and not out["points"]:
        raise Refused("it holds no words")
    return out


def _figures(raw: Mapping[str, Any], given: Given) -> dict[str, Any]:
    out = []
    for item in _items(raw.get("items"), 6):
        source, how = _source(item, given), str(item.get("how") or "sum")
        if how not in HOWS:
            raise Refused(f"{clean(how, 20)!r} is no way to work out a figure")
        one = {"label": words(item.get("label"), 60, given, may_be=False), "from": source.key, "how": how, "where": _where(item.get("where"), source, given)}
        if how != "count":
            column = _column(item.get("column"), source, *FIGURES)
            if how == "last" and source.first(MONTH, DATE) < 0:
                raise Refused(f"{source.name} has no months or days, so there is no last one")
            one["column"] = column.name
        out.append(one)
    if not out:
        raise Refused("it holds no figure")
    return {"items": out}


def _chart(raw: Mapping[str, Any], given: Given) -> dict[str, Any]:
    source = _source(raw, given)
    label = _column(raw.get("label"), source)
    if label.kind in FIGURES:
        raise Refused(f"{label.name} is a figure, so it cannot name the bars")
    how = str(raw.get("how") or "sum")
    if how not in {"sum", "count", "average"}:
        raise Refused(f"{clean(how, 20)!r} is no way to work out a chart")
    out = {"from": source.key, "label": label.name, "how": how, "where": _where(raw.get("where"), source, given)}
    if how != "count":
        out["value"] = _column(raw.get("value"), source, *FIGURES).name
    shape = str(raw.get("shape") or "")
    timed = label.kind in {MONTH, DATE}
    out["shape"] = "bar" if shape == "line" and not timed else shape if shape in SHAPES else "column" if timed else "bar"
    return out


def _list(raw: Mapping[str, Any], given: Given) -> dict[str, Any]:
    source = _source(raw, given)
    asked = raw.get("columns") if isinstance(raw.get("columns"), list) else []
    names = list(dict.fromkeys(_column(c, source).name for c in asked[:MOST_COLUMNS])) or [c.name for c in source.columns if c.kind != data.LONG][:6]
    out: dict[str, Any] = {"from": source.key, "columns": names, "search": raw.get("search") is not False, "where": _where(raw.get("where"), source, given), "filters": []}
    for f in (raw.get("filters") if isinstance(raw.get("filters"), list) else [])[:3]:
        column = _column(f, source)
        if column.kind in {data.CHOICE, TEXT, YES} and column.name not in out["filters"]:
            out["filters"].append(column.name)
    if isinstance(raw.get("sort"), Mapping) and raw["sort"].get("column"):
        out["sort"] = {"column": _column(raw["sort"]["column"], source).name, "down": raw["sort"].get("down") is True}
    if isinstance(raw.get("mark"), Mapping) and raw["mark"].get("column"):
        marked = _where([raw["mark"]], source, given)[0]
        out["mark"] = {**marked, "word": words(raw["mark"].get("word"), 24, given) or "Look here"}
    return out


def _key(taken: set[str]) -> str:
    n = len(taken) + 1
    while f"n{n}" in taken:
        n += 1
    taken.add(f"n{n}")
    return f"n{n}"


def _calc(raw: Mapping[str, Any], given: Given) -> dict[str, Any]:
    inputs: list[dict[str, Any]] = []
    names: dict[str, sums.Name] = {}
    taken: set[str] = set()
    lines = raw.get("lines") is True

    for item in _items(raw.get("inputs"), 10):
        label, kind = words(item.get("label"), 60, given, may_be=False).replace("[", "(").replace("]", ")"), str(item.get("kind") or "number")
        one: dict[str, Any] = {"label": label, "kind": kind, "each": lines and item.get("each") is not False}
        if note := words(item.get("note"), 120, given):
            one["note"] = note
        if kind == "number":
            one |= {k: v for k in ("start", "least", "most", "step") if (v := figure(item.get(k), given)) is not None}
            if one.get("step") and Decimal(one["step"]) <= 0:
                del one["step"]
            if unit := words(item.get("unit"), 16, given):
                one["unit"] = unit
            name = sums.Name("", NUM, one["each"], coin=currency_code(unit))
        elif kind == "choice":
            one["options"] = [{"label": words(o.get("label"), 60, given, may_be=False), "is": figure(o.get("is"), given, may_be=False)} for o in _items(item.get("options"), 24)]
            if len(one["options"]) < 2:
                raise Refused(f"{label} has fewer than two choices")
            name = sums.Name("", NUM, one["each"])
        elif kind == "yes":
            one["start"] = item.get("start") is True
            name = sums.Name("", "yes", one["each"])
        elif kind == "row":
            source = _source(item, given)
            shown = _column(item.get("show") or source.columns[max(0, source.first(TEXT))].name, source)
            fields = {c.name: "num" if c.kind in FIGURES else "yes" if c.kind == YES else "text" for c in source.columns if c.name != shown.name and c.kind != data.LONG}
            one |= {"from": source.key, "show": shown.name}
            name = sums.Name("", "row", one["each"], fields, {c.name: c.coin for c in source.columns if c.kind == MONEY and c.coin})
        else:
            raise Refused(f"{clean(kind, 20)!r} is no kind of field")
        if label.casefold() in {n.casefold() for n in names}:
            raise Refused(f"two of its fields are called {label!r}")
        one["key"] = _key(taken)
        names[label] = sums.Name(one["key"], name.kind, name.each, name.fields, name.coins, name.coin)
        inputs.append(one)
    results: list[dict[str, Any]] = []
    used: set[str] = set()
    known = given.figures() | _shares(given.said)
    for item in _items(raw.get("results"), 8):
        label, each = words(item.get("label"), 60, given, may_be=False).replace("[", "(").replace("]", ")"), lines and item.get("each") is True
        text = clean(item.get("sum"), sums.MAX_TEXT + 1)
        try:
            got = sums.read(text, names, each=each)
        except Wrong as exc:
            raise Refused(f"the sum for {label} cannot be used. {exc}") from exc
        if got.kind not in {"num", "text"}:
            raise Refused(f"the sum for {label} gives a yes or no and not a figure")
        if given.by_model and (odd := [n for n in _typed(got.tree) if n not in _BARE and n not in known]):
            raise Refused(f"the sum for {label} holds {odd[0]:,}, a figure nobody gave")
        if len(got.coins) > 1:
            raise Refused(f"the sum for {label} puts {' and '.join(sorted(got.coins))} together")
        coin = currency_code(item.get("coin"))
        if coin and got.coins and coin not in got.coins:
            raise Refused(f"the sum for {label} is in {next(iter(got.coins))} and not in {coin}")
        known_label = label.casefold() in {n.casefold() for n in names}  # "Kilometres" may be a field and a line of the answer. A sum that names it means the field
        one = {"key": _key(taken), "label": label, "sum": text, "tree": got.tree, "kind": got.kind, "each": each}
        if got.kind == "num":
            one["coin"] = coin or (next(iter(got.coins), "") if item.get("coin") is None and not item.get("unit") else "")
            one["places"] = min(4, max(0, int(item["places"]))) if isinstance(item.get("places"), int) else 2 if one["coin"] else 0 if got.tree[:2] in (["c", "roundup"], ["c", "rounddown"]) else 2
            if not one["coin"] and not isinstance(item.get("places"), int):
                one["trim"] = True
            if unit := words(item.get("unit"), 16, given):
                one["unit"] = unit
        if not known_label:
            names[label] = sums.Name(one["key"], got.kind, each, coin=one.get("coin", ""))
        used |= got.uses
        results.append(one)
    if not inputs or not results:
        raise Refused("it needs at least one field and one sum")
    if idle := [i["label"] for i in inputs if i["key"] not in used]:
        raise Refused(f"nothing is done with {idle[0]!r}")
    return {"inputs": inputs, "results": results, "lines": lines and any(i["each"] for i in inputs)}


def _shares(said: str) -> set[Decimal]:
    """``15%`` said is also 0.15, 1.15 and 0.85: the ways a sum puts it on or takes it off."""
    found = {Decimal(m) / 100 for m in re.findall(r"(\d+(?:\.\d+)?)\s*(?:%|per ?cent|percent|peratus)", said, re.I)}
    return {x for n in found for x in (n, 1 + n, 1 - n)}


def _typed(tree: Sequence[Any]) -> list[Decimal]:
    if not isinstance(tree, list | tuple) or not tree:
        return []
    if tree[0] == "n":
        return [Decimal(tree[1])]
    return [n for part in tree for n in (_typed(part) if isinstance(part, list | tuple) else [])]


def _gallery(raw: Mapping[str, Any], given: Given) -> dict[str, Any]:
    out = [{"file": str(p["file"]), "words": words(p.get("words"), 140, given)} for p in _items(raw.get("pictures"), 40) if str(p.get("file") or "") in given.pictures]
    if not out:
        raise Refused("there are no pictures for it yet. Add some and it comes")
    return {"pictures": out}


def _warehouse(raw: Mapping[str, Any], given: Given) -> dict[str, Any]:
    if not data.spots():
        raise Refused("there is no warehouse in this copy yet")
    return {}


def _steps(raw: Mapping[str, Any], given: Given) -> dict[str, Any]:
    out = [{"title": words(s.get("title"), 90, given, may_be=False), "text": words(s.get("text"), 400, given)} for s in _items(raw.get("items"), 14)]
    if len(out) < 2:
        raise Refused("one step alone is no list of steps")
    return {"items": out}


def _contact(raw: Mapping[str, Any], given: Given) -> dict[str, Any]:
    out = []
    around = re.sub(r"\s+", " ", f"{given.said} {given.names}").casefold()
    plain = {re.sub(r"\D", "", around)}
    for line in _items(raw.get("items"), 12):
        kind, value = str(line.get("kind") or "note"), clean(line.get("value"), 200)
        if kind not in LINES:
            raise Refused(f"{clean(kind, 20)!r} is no kind of contact line")
        if not value:
            continue
        if secret_mask.mask(value).found:
            raise Refused("one of its lines looks like a key or a password")
        if given.by_model:
            figures_ = re.sub(r"\D", "", value)
            words_ = {w for w in re.findall(r"[^\W\d_]{3,}", value.casefold()) if w not in _COMMON}
            if (figures_ and not any(figures_ in p for p in plain)) or any(w not in around for w in words_ if w not in {"closed", "open", "from", "until", "and", "daily", "phone", "email"}):
                raise Refused(f"nobody gave {value!r}")
        out.append({"kind": kind, "label": words(line.get("label"), 40, given), "value": value})
    if not out:
        raise Refused("it holds no line")
    return {"items": out}


_READ: dict[str, Callable[[Mapping[str, Any], Given], dict[str, Any]]] = {
    "text": _text, "figures": _figures, "chart": _chart, "list": _list, "calc": _calc, "gallery": _gallery, "warehouse": _warehouse, "steps": _steps, "contact": _contact,
}  # fmt: skip


def part(raw: Any, given: Given, taken: set[str]) -> dict[str, Any]:
    """One part of the page, or ``Refused``. Whatever shape it has, it never stops the rest."""
    try:
        return _part(raw, given, taken)
    except Refused:
        raise
    except (TypeError, ValueError, AttributeError, KeyError, ArithmeticError, RecursionError) as exc:
        raise Refused("it is not written in a way that can be read") from exc


def _part(raw: Any, given: Given, taken: set[str]) -> dict[str, Any]:
    if not isinstance(raw, Mapping) or raw.get("kind") not in _READ:
        kind = clean(raw.get("kind"), 20) if isinstance(raw, Mapping) else ""
        raise Refused(f"there is no part of the kind {kind!r}. There are: {', '.join(KINDS)}")
    kind = str(raw["kind"])
    wanted = str(raw.get("id") or "")
    if not _ID.fullmatch(wanted) or wanted in taken:
        n = 1
        while f"p{n}" in taken:
            n += 1
        wanted = f"p{n}"
    out = {"id": wanted, "kind": kind, "title": words(raw.get("title"), 90, given), "note": words(raw.get("note"), 280, given), **_READ[kind](raw, given)}
    taken.add(wanted)
    return out


def _own(raw: Any, given: Given) -> dict[str, Any]:
    """Small lists typed in with the request. Every figure and every name in them was said."""
    out: dict[str, Any] = {}
    for key, one in (raw.items() if isinstance(raw, Mapping) else []):
        if not _ID.fullmatch(str(key)) or not isinstance(one, Mapping) or len(out) >= 4:
            continue
        columns = [{"name": clean(c.get("name"), 60), "kind": c.get("kind") if c.get("kind") in data.KINDS else TEXT, "coin": currency_code(c.get("coin"))} for c in _items(one.get("columns"), MOST_COLUMNS) if clean(c.get("name"), 60)]
        rows = []
        for r in (one.get("rows") if isinstance(one.get("rows"), list) else [])[:200]:
            if not isinstance(r, list):
                continue
            cells: list[Any] = []
            for c, v in zip(columns, [*r, *([None] * len(columns))], strict=False):
                if v in (None, ""):
                    cells.append(None)
                elif c["kind"] in FIGURES:
                    cells.append(figure(v, given))
                elif c["kind"] == YES:
                    cells.append(v in (True, "yes", "Yes"))
                elif c["kind"] == DATE:
                    cells.append(d.isoformat() if (d := day(v)) else None)
                else:
                    text = clean(v, 200)
                    if given.by_model and not set(re.findall(r"[^\W_]{3,}", text.casefold())) <= set(re.findall(r"[^\W_]{3,}", given.said.casefold())):
                        raise Refused(f"the list {clean(one.get('name'), 40)!r} holds {text!r}, and nobody said that")
                    cells.append(secret_mask.kept(text))
            rows.append(cells)
        if columns and rows:
            out[str(key)] = {"name": clean(one.get("name"), 60) or "List", "columns": columns, "rows": rows, "made_up": one.get("made_up") is True and not given.by_model}
    return out


def label_of(block: Mapping[str, Any]) -> str:
    """How a person is told about a part."""
    name = NAMES.get(str(block.get("kind")), "part")
    title = clean(block.get("title"), 60)
    return f'the {name} "{title}"' if title else f"the {name}"


def tidy(raw: Any, given: Given) -> tuple[dict[str, Any], list[str]]:
    """(the plan as it holds, what was wrong in the rest)."""
    raw = raw if isinstance(raw, Mapping) else {}
    wrong: list[str] = []
    try:
        own = _own(raw.get("own"), given)
    except (Refused, TypeError, ValueError, AttributeError, ArithmeticError) as raised:
        own, exc = {}, raised if isinstance(raised, Refused) else Refused("the list typed in with it cannot be read")
        wrong.append(f"{str(exc)[:1].upper()}{str(exc)[1:]}.")
    given.sources = Sources(given.sources.view, own)
    out: dict[str, Any] = {"title": "", "lead": "", "look": raw.get("look") if raw.get("look") in LOOKS else "clear", "own": own, "parts": []}
    for name, most in (("title", 80), ("lead", 260)):
        try:
            out[name] = words(raw.get(name), most, given)
        except Refused as exc:
            wrong.append(f"The {'title' if name == 'title' else 'sentence under the title'}: {exc}.")
    taken: set[str] = set()
    blocks = raw.get("parts") if isinstance(raw.get("parts"), list) else []
    for one in blocks[:MOST_BLOCKS]:
        try:
            out["parts"].append(part(one, given, taken))
        except Refused as exc:
            wrong.append(f"{_first(label_of(one) if isinstance(one, Mapping) else 'one part')}: {exc}.")
    if len(blocks) > MOST_BLOCKS:
        wrong.append(f"A page has at most {MOST_BLOCKS} parts, so the last {len(blocks) - MOST_BLOCKS} are not on it.")
    return out, wrong


def _first(text: str) -> str:
    return text[:1].upper() + text[1:]


def uses(spec: Mapping[str, Any]) -> list[str]:
    """The keys of all tables and figures a page is made of."""
    out: list[str] = []
    for b in spec["parts"]:
        out += [b["from"]] if b.get("from") else []
        out += [i["from"] for i in [*(b.get("items") or []), *(b.get("inputs") or [])] if isinstance(i, Mapping) and i.get("from")]
    return list(dict.fromkeys(out))


# -- the data goes in ------------------------------------------------------------------------------------------------------------------------------------


def chosen(source: Source, where: Sequence[Mapping[str, Any]]) -> list[list[Any]]:
    """The rows that pass every test. An empty cell passes none, but the one that asks for it."""
    today = day_of.today()

    def passes(row: list[Any], w: Mapping[str, Any]) -> bool:
        i = source.column(w["column"])
        kind, value, test = source.columns[i].kind, row[i], w["test"]
        if test in {"empty", "filled"}:
            return (value in (None, "", False)) is (test == "empty")
        if kind == YES:
            return bool(value) is (w.get("to") is (test == "is"))
        if value in (None, ""):
            return False
        if test in {"past", "within"}:
            at = day(value)
            return bool(at) and (at < today if test == "past" else today <= at <= today + timedelta(days=int(Decimal(w["to"]))))
        to = row[source.column(w["other"])] if w.get("other") else w["to"]
        if to in (None, ""):
            return False
        a, b = (Decimal(value), Decimal(to)) if kind in FIGURES else (str(value).casefold(), str(to).casefold())
        return {"is": a == b, "not": a != b, "less": a < b, "most": a <= b, "more": a > b, "least": a >= b}[test]

    return [r for r in source.rows if all(passes(r, w) for w in where)]


def _worked(how: str, values: list[Decimal], count: int) -> Decimal | None:
    if how == "count":
        return Decimal(count)
    if not values:
        return None
    if how == "average":
        return (sum(values, Decimal(0)) / len(values)).quantize(Decimal("0.01"), rounding="ROUND_HALF_UP")
    return max(values) if how == "most" else min(values) if how == "least" else sum(values, Decimal(0))


def _put_figures(b: Mapping[str, Any], src: Sources) -> dict[str, Any]:
    out = []
    for item in b["items"]:
        source = _there(src, item["from"])
        rows = chosen(source, item["where"])
        one: dict[str, Any] = {"label": item["label"], "kind": NUM, "coin": "", "of": source.name}
        if item["how"] == "count":
            value: Decimal | None = Decimal(len(rows))
        else:
            i = source.column(item["column"])
            one |= {"kind": source.columns[i].kind, "coin": source.columns[i].coin}
            if item["how"] == "last":
                t = source.first(MONTH, DATE)
                timed = sorted((r for r in rows if r[t] and r[i] is not None), key=lambda r: str(r[t]))
                if len(timed) > 1 and source.columns[t].kind == MONTH and _open_month(timed[-1][t], source):
                    timed.pop()  # a month that is not over is no figure to hold against the others
                value = Decimal(timed[-1][i]) if timed else None
                if timed:
                    one["when"] = data.show(timed[-1][t], source.columns[t].kind)
                    trail = [r[i] for r in timed[-12:]]
                    one |= {"trail": trail} if len(trail) > 2 else {}
                    if source.columns[t].kind == MONTH and _open_month(timed[-1][t], source):
                        one["note"] = f"so far, to {data.show(source.day, DATE)}"
            else:
                value = _worked(item["how"], [Decimal(r[i]) for r in rows if r[i] is not None], len(rows))
        one["value"] = None if value is None else data.digits(value)
        one["places"] = data.places(one["kind"], [one["value"]])
        out.append(one)
    return {"items": out}


def _open_month(month: str, source: Source) -> bool:
    """Whether the data stops before that month is over."""
    seen = day(source.day)
    return bool(seen and f"{seen:%Y-%m}" == month and (seen + timedelta(days=1)).month == seen.month)


def _put_chart(b: Mapping[str, Any], src: Sources) -> dict[str, Any]:
    source = _there(src, b["from"])
    at, value = source.column(b["label"]), source.column(b["value"]) if b.get("value") else -1
    label = source.columns[at]
    groups: dict[str, list[Decimal]] = {}
    for r in chosen(source, b["where"]):
        if r[at] in (None, ""):
            continue
        name = r[at][:7] if label.kind == DATE else r[at]  # days are put together by month
        cell = groups.setdefault(data.show(name, MONTH if label.kind == DATE else label.kind) if label.kind == YES else str(name), [])
        if value < 0:
            cell.append(Decimal(1))
        elif r[value] is not None:
            cell.append(Decimal(r[value]))
    timed = label.kind in {MONTH, DATE}
    points = [(k, _worked(b["how"] if b["how"] != "count" else "sum", v, len(v))) for k, v in groups.items() if v]
    points = sorted(points, key=lambda p: p[0]) if timed else sorted(points, key=lambda p: (-(p[1] or 0), p[0]))
    left = 0
    if len(points) > MOST_POINTS:
        left = len(points) - MOST_POINTS
        points = points[-MOST_POINTS:] if timed else points[:MOST_POINTS]
    column = source.columns[value] if value >= 0 else data.Column("Count", NUM)
    values = [None if v is None else data.digits(v) for _, v in points]
    out: dict[str, Any] = {"shape": b["shape"], "kind_": column.kind, "coin": column.coin, "places": data.places(column.kind, values), "what": column.name, "points": [{"name": data.show(k, MONTH) if timed else k, "value": v, **({"short": _short_month(k)} if timed else {})} for (k, _), v in zip(points, values, strict=True)], "left": left}
    if timed and points and _open_month(points[-1][0], source):
        out["open"] = data.show(source.day, DATE)
    return out


def _short_month(month: str) -> str:
    return data.show(month, MONTH)[:3]


def _put_list(b: Mapping[str, Any], src: Sources) -> dict[str, Any]:
    source = _there(src, b["from"])
    rows = chosen(source, b["where"])
    if b.get("sort"):
        i = source.column(b["sort"]["column"])
        numeric = source.columns[i].kind in FIGURES
        full = [r for r in rows if r[i] not in (None, "")]
        full.sort(key=lambda r: Decimal(r[i]) if numeric else str(r[i]).casefold(), reverse=b["sort"]["down"])
        rows = full + [r for r in rows if r[i] in (None, "")]  # what is empty stays at the end
    at = [source.column(c) for c in b["columns"]]
    marks = {id(r) for r in chosen(source, [b["mark"]])} if b.get("mark") else set()
    columns = [{"name": source.columns[i].name, "kind": source.columns[i].kind, "coin": source.columns[i].coin, "places": data.places(source.columns[i].kind, [r[i] for r in rows])} for i in at]
    return {
        "columns": columns, "rows": [[r[i] for i in at] for r in rows[: data.MOST_ROWS]], "count": len(rows), "search": b["search"], "filters": [b["columns"].index(f) if f in b["columns"] else -1 for f in b["filters"]],
        "hidden": {f: [data.show(r[source.column(f)], source.columns[source.column(f)].kind) for r in rows[: data.MOST_ROWS]] for f in b["filters"] if f not in b["columns"]}, "filter_names": b["filters"],
        **({"marks": [n for n, r in enumerate(rows[: data.MOST_ROWS]) if id(r) in marks], "word": b["mark"]["word"]} if b.get("mark") else {}),
    }  # fmt: skip


def _put_calc(b: Mapping[str, Any], src: Sources) -> dict[str, Any]:
    inputs = []
    needed: dict[str, set[str]] = {}
    for r in b["results"]:
        _fields(r["tree"], needed)
    for i in b["inputs"]:
        one = dict(i)
        if i["kind"] == "row":
            source = _there(src, i["from"])
            show, use = source.column(i["show"]), sorted(needed.get(i["key"], set()))
            at = {c: source.column(c) for c in use}
            columns = {c: source.columns[at[c]] for c in use}
            one["rows"] = [[str(r[show]), *(r[at[c]] for c in use)] for r in source.rows if r[show] not in (None, "")][: data.MOST_ROWS]
            one["columns"] = [{"name": c, "kind": columns[c].kind, "coin": columns[c].coin, "places": data.places(columns[c].kind, source.values(at[c]))} for c in use]
        inputs.append(one)
    return {"inputs": inputs, "results": [dict(r) for r in b["results"]], "lines": b["lines"]}


def _fields(tree: Any, out: dict[str, set[str]]) -> None:
    if isinstance(tree, list) and tree:
        if tree[0] == "f":
            out.setdefault(tree[1], set()).add(tree[2])
            return
        for p in tree:
            _fields(p, out)


def _there(src: Sources, key: str) -> Source:
    found = src.get(key)
    if found is None:
        raise Refused("the table or figure it uses is not there any more")
    return found


def freeze(spec: Mapping[str, Any], src: Sources) -> tuple[dict[str, Any], list[str]]:
    """The page with today's data in it, and what could not be put in. It is this that is shown, checked and shipped."""
    src = Sources(src.view, spec.get("own") or {})
    put = {"figures": _put_figures, "chart": _put_chart, "list": _put_list, "calc": _put_calc}
    blocks, wrong, odd = [], [], 0
    for b in spec["parts"]:
        head = {k: b[k] for k in ("id", "kind", "title", "note")}
        try:
            got = put[b["kind"]](b, src) if b["kind"] in put else {"spots": data.spots()} if b["kind"] == "warehouse" else {k: v for k, v in b.items() if k not in head}
        except Refused as exc:
            wrong.append(f"{_first(label_of(b))}: {exc}.")
            continue
        sources = [s for k in dict.fromkeys([b.get("from"), *(i.get("from") for i in [*(b.get("items") or []), *(b.get("inputs") or [])] if isinstance(i, Mapping))]) if k and (s := src.get(k))]
        if b["kind"] == "warehouse":
            head |= {"day": day_of.today().isoformat(), "of": "The warehouse"}
        real = [s for s in sources if not s.key.startswith("own:")]
        if real:
            head["day"] = min(filter(None, (s.day for s in real)), default="")
            head["of"] = ", ".join(dict.fromkeys(s.name for s in real))
            odd += sum(s.odd for s in real)
        if any(s.made_up for s in sources) or (b["kind"] == "warehouse" and data.made_up_shelves()):
            head["made_up"] = True
        blocks.append({**head, **got})
    days = [b["day"] for b in blocks if b.get("day")]
    return {"title": spec["title"], "lead": spec["lead"], "look": spec["look"], "day": min(days, default=""), "parts": blocks, "made_up": any(b.get("made_up") for b in blocks), "odd": odd}, wrong


# -- what is not the same ----------------------------------------------------------------------------------------------------------------------------------------


def _said(b: Mapping[str, Any], item: Mapping[str, Any]) -> str:
    return data.show(item.get("value"), item.get("kind", NUM), item.get("coin", ""), item.get("places", 0)) or "nothing"


def _some(n: int, one: str, many: str = "") -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def _rows(old: Sequence[Sequence[Any]], new: Sequence[Sequence[Any]], thing: str = "row") -> list[str]:
    """Rows are the same one when they begin alike."""
    a, b = ({str(r[0]): [*r] for r in x if r} for x in (old, new))
    more, gone = [k for k in b if k not in a], [k for k in a if k not in b]
    other = [k for k in b if k in a and a[k] != b[k]]
    out = []
    if more:
        out.append(f"{_some(len(more), f'new {thing}')} ({_names(more)})")
    if gone:
        out.append(f"{_some(len(gone), thing)} gone ({_names(gone)})")
    if other:
        out.append(f"{_some(len(other), f'{thing}')} changed ({_names(other)})")
    if not out and [list(r) for r in old] != [list(r) for r in new]:
        out.append("in another order")
    return out


def _names(names: Sequence[str]) -> str:
    return ", ".join(n[:40] for n in names[:3]) + (", ..." if len(names) > 3 else "")


def different(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[str]:
    """What a person would notice between two pages, one short line for each thing. Both are frozen pages."""
    out = []
    if old["title"] != new["title"]:
        out.append(f'The title is now "{new["title"]}". It was "{old["title"]}"')
    if old["lead"] != new["lead"]:
        out.append("The sentence under the title is another one" if new["lead"] and old["lead"] else "A sentence under the title" if new["lead"] else "No sentence under the title any more")
    if old["look"] != new["look"]:
        out.append(f"The look is now {new['look']}")
    if (old.get("brand") or {}) != (new.get("brand") or {}):
        out.append("The company's name, colours or logo")
    was, now = ({b["id"]: b for b in p["parts"]} for p in (old, new))
    for key, b in now.items():
        if key not in was:
            out.append(f"New: {label_of(b)}")
    out += [f"Taken out: {label_of(b)}" for key, b in was.items() if key not in now]
    for key, b in now.items():
        a = was.get(key)
        if a is None or {k: v for k, v in a.items() if k != "day"} == {k: v for k, v in b.items() if k != "day"}:
            continue
        name = _first(label_of(b))
        if a["kind"] != b["kind"]:
            out.append(f"{_first(label_of(a))} is now {'a ' if b['kind'] not in {'figures', 'gallery', 'steps', 'contact'} else ''}{NAMES[b['kind']]}")
            continue
        lines = []
        if a["title"] != b["title"]:
            lines.append(f'called "{b["title"]}" now' if b["title"] else "no heading any more")
            name = _first(label_of(a))
        if a["note"] != b["note"]:
            lines.append("another line under the heading")
        lines += _inside(a, b)
        out.append(f"{name}: {'; '.join(lines) or 'changed'}")
    kept_a, kept_b = [k for k in was if k in now], [k for k in now if k in was]
    if kept_a != kept_b:
        out.append("The parts stand in another order")
    return out


def _inside(a: Mapping[str, Any], b: Mapping[str, Any]) -> list[str]:
    kind = b["kind"]
    if kind == "figures":
        was, now = ({i["label"]: i for i in x["items"]} for x in (a, b))
        out = [f"{k} is {_said(b, i)}, was {_said(a, was[k])}" for k, i in now.items() if k in was and _said(b, i) != _said(a, was[k])]
        return out + [f"{k} is new" for k in now if k not in was] + [f"{k} is gone" for k in was if k not in now]
    if kind == "chart":
        out = [] if a["shape"] == b["shape"] else [{"column": "standing bars", "bar": "lying bars", "line": "a line"}[b["shape"]] + " now"]
        return out + _rows([[p["name"], p["value"]] for p in a["points"]], [[p["name"], p["value"]] for p in b["points"]], "bar" if b["shape"] != "line" else "point")
    if kind == "list":
        was, now = ([c["name"] for c in x["columns"]] for x in (a, b))
        out = [f"with {_names([c for c in now if c not in was])}"] if set(now) - set(was) else []
        out += [f"without {_names([c for c in was if c not in now])}"] if set(was) - set(now) else []
        out = out or (["its columns stand in another order"] if was != now else [])
        both = [c for c in now if c in was]
        pick = lambda x, names: [[r[names.index(c)] for c in both] for r in x["rows"]]  # noqa: E731
        return out + (_rows(pick(a, was), pick(b, now)) if both else []) + (["it can be searched and filtered in another way"] if (a["search"], a["filter_names"]) != (b["search"], b["filter_names"]) else [])
    if kind == "calc":
        out = []
        for what, name in (("inputs", "field"), ("results", "sum")):
            was, now = ({i["label"]: {k: v for k, v in i.items() if k not in {"key", "tree", "rows"}} for i in x[what]} for x in (a, b))
            out += [f"the {name} {k} is new" for k in now if k not in was] + [f"the {name} {k} is gone" for k in was if k not in now] + [f"the {name} {k} is another one" for k in now if k in was and now[k] != was[k]]
        for i in b["inputs"]:
            old = next((x for x in a["inputs"] if x["label"] == i["label"] and x.get("rows")), None)
            if old and i.get("rows"):
                out += _rows(old["rows"], i["rows"], "price" if len(i.get("columns") or []) == 1 else "row")
        return out
    if kind in {"steps", "contact"}:
        first = "title" if kind == "steps" else "value"
        return _rows([[i[first], i] for i in a["items"]], [[i[first], i] for i in b["items"]], "step" if kind == "steps" else "line")
    if kind == "gallery":
        return ["other pictures or words"] if len(a["pictures"]) == len(b["pictures"]) else [f"{_some(len(b['pictures']), 'picture')}, was {len(a['pictures'])}"]
    if kind == "warehouse":
        return ["what lies on the shelves changed"]
    return ["other words"]


def figures_on(page: Mapping[str, Any]) -> set[Decimal]:
    """Every figure that may stand on a page: the data that was put in, and what the person said in its words."""
    out: set[Decimal] = set()

    def take(value: Any) -> None:
        if isinstance(value, Mapping):
            for v in value.values():
                take(v)
        elif isinstance(value, list | tuple):
            for v in value:
                take(v)
        elif isinstance(value, str):
            out.update(video.figures(value))
        elif isinstance(value, int | float) and not isinstance(value, bool):
            out.add(abs(Decimal(str(value))))

    take(page)
    return out
