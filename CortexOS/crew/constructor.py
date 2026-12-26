"""The company's own map from DMS, and the two steps that rest on it.

DMS knows what a company's data means: things (what one row is), links between them, and figures. A person confirms each
of them there. This module asks for them, keeps apart what DMS calls confirmed and what it does not, and never fills a
gap: when DMS cannot say what is confirmed, nothing here is, and no work rests on it.

Three ways to ask, the best first (each is a plain reading, on this computer only):

1. ``GET /v1/ontology/confirmed`` - a small list of the confirmed things of one Space. DMS has no such route yet
   (docs/COMPANY_APP_8.md, "For the joiner"); it is used on the day it is there.
2. ``GET /v1/ontology/review`` - DMS's own page to confirm things. It gives each one with its state.
3. ``GET /v1/ontology`` - names without a state. Enough to say what DMS has seen, never enough to rest work on.

Rows and figures come through ``/v1/chat/ask``, as everywhere in Crew. DMS says with each answer which confirmed things it
rests on, and an answer that does not name the one that was asked for is not used.
"""

from __future__ import annotations

import logging
import re
import threading
import time
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

from CortexOS.crew import business_ask, companies, netie_work, outputs
from CortexOS.crew.netie_brain import BrainError
from CortexOS.crew.netie_work import Ctx, Step, add_step, rows_table
from CortexOS.crew.outputs_figures import OutputError, clean, currency_code, number

log = logging.getLogger(__name__)

#: What DMS says about one of them. Only ``CONFIRMED`` counts.
CONFIRMED, WAITING, UNKNOWN = "confirmed", "waiting", "unknown"
#: What the whole map is: DMS said which are confirmed; it has names but cannot say; it has nothing; it did not answer; no data is
#: connected; it is being asked for the first time.
TOLD, UNTOLD, NOTHING, DOWN, OFF, ASKING = "told", "untold", "nothing", "down", "off", "asking"

MOST = 1000
NAME = 80
LONGEST = 120  # a name that is longer cannot be asked for
PAGE_S, WORLD_S, DOWN_S = 15.0, 60.0, 20.0  # how old a map may be for the page, for a drawing, and how long a silence is believed
WAIT_S, SHORT_WAIT_S = 30, 8

_SAYS = {
    TOLD: "",
    UNTOLD: "DMS has found these in your data, but it cannot say here which of them somebody has confirmed. So none is marked, and work does not rest on them. You can still ask your data about them.",
    NOTHING: "DMS knows no things of your company yet. Somebody proposes and confirms them in DMS, under Ontology, Review.",
    DOWN: "DMS does not answer just now.",
    OFF: "No business data is connected yet, so there is no map of it.",
    ASKING: "DMS is being asked what your data means. This can take some seconds.",
}
_CANNOT_SEE = "DMS does not let Netie see which of these are confirmed: it shows that to a steward only. So none is marked, and work does not rest on them."
_OTHER_COMPANY = "DMS answered for another company, so nothing of it is shown."


def key(name: Any) -> str:
    """Two names that a person cannot tell apart are one."""
    return " ".join(unicodedata.normalize("NFKC", str(name or "")).casefold().split())


def cap(text: str) -> str:
    return text[:1].upper() + text[1:]


@dataclass
class Onto:
    """The map of one company at one moment."""

    space: str = ""
    state: str = OFF
    say: str = _SAYS[OFF]
    at: str = ""
    old: bool = False  # DMS is silent, and this is what it said before
    things: dict[str, dict[str, Any]] = field(default_factory=dict)
    links: dict[str, dict[str, Any]] = field(default_factory=dict)
    figures: dict[str, dict[str, Any]] = field(default_factory=dict)
    left_out: int = 0
    later: bool = False  # nobody waited for DMS here: what it says now is still to be asked

    def of(self, kind: str) -> dict[str, dict[str, Any]]:
        return self.things if kind == "thing" else self.figures

    def usable(self, kind: str) -> dict[str, dict[str, Any]]:
        return {i: r for i, r in self.of(kind).items() if r["use"]}

    def find(self, kind: str, said: Any) -> str:
        """The id of the one that is meant: by its id, or by exactly its name. Nearly the same name is another name."""
        rows, want = self.of(kind), str(said or "").strip()
        if want in rows:
            return want
        for pool in (self.usable(kind), rows):
            hits = [i for i, r in pool.items() if want and key(r["name"]) == key(want)]
            if hits:
                return hits[0] if len(hits) == 1 else ""
        return ""

    def reach(self, thing: str) -> list[str]:
        """Every thing that each row of this one has exactly one of, along confirmed links, the nearest first."""
        out, look = [], [thing]
        while look:
            at = look.pop(0)
            for x in self.links.values():
                if x["use"] and x["from"] == at and x["to"] not in out and x["to"] != thing:
                    out.append(x["to"])
                    look.append(x["to"])
        return out

    def refuse(self, kind: str, said: Any) -> str:
        """Why work cannot rest on this one, or nothing. Always by its own name."""
        name, one = clean(said, NAME), "thing" if kind == "thing" else "figure"
        if self.state in {DOWN, OFF}:
            return f'"{name}" could not be looked up. {self.say}' if self.state == OFF else f'DMS did not answer, so "{name}" could not be looked up.'
        row = self.of(kind).get(self.find(kind, said))
        if row is None:
            twice = sum(key(r["name"]) == key(said) for r in self.of(kind).values()) > 1
            have = ", ".join(r["name"] for r in list(self.usable(kind).values())[:8])
            return f'There is more than one {one} called "{name}" on your company\'s map.' if twice else f'There is no {one} called "{name}" on your company\'s map.' + (f" It has: {have}." if have else " Nothing is confirmed there yet.")
        if row["use"]:
            return ""
        if row["state"] == WAITING:
            return f'Nobody has confirmed "{row["name"]}" in DMS yet, so work does not rest on it.'
        if row["state"] == UNKNOWN:
            return f'DMS cannot say here whether "{row["name"]}" is confirmed, so work does not rest on it.'
        return f'"{row["name"]}" cannot be used now. {row["why"]}'

    def must(self, kind: str, wanted: Any, called: Any = "") -> dict[str, Any]:
        """The one a step was drawn with, by its id only, so a new name follows and another thing never takes its place."""
        row, name = self.of(kind).get(str(wanted)), clean(called or "", NAME)
        name = name or (row or {}).get("name") or "It"
        if self.state not in {TOLD, UNTOLD, NOTHING} or self.old:
            raise BrainError(f'DMS did not answer, so "{name}" could not be looked at. Nothing was read.' if self.state == DOWN else self.say, 503)
        if row is None:
            raise BrainError(f'"{name}" is not on your company\'s map any more. Nothing was read in its place.')
        if why := self.refuse(kind, wanted):
            raise BrainError(why)
        return row


# -- reading what DMS sends ---------------------------------------------------------------------------


def _text(value: Any, most: int = 300) -> str:
    return clean(value, most) if isinstance(value, str) else ""


def _row(raw: Mapping[str, Any], state: str) -> dict[str, Any] | None:
    ident = raw.get("item_id") or raw.get("id")
    said = " ".join(str(raw.get("title") or raw.get("name") or "").split())
    if not isinstance(ident, str) or not ident.strip() or len(ident) > 200:
        return None
    name, why = clean(said, NAME), _text(raw.get("not_used") or raw.get("why"))
    if not name:
        name, why = "No name", why or "It has no name. Give it one in DMS."
    elif len(said) > LONGEST or not said.isprintable():
        why = why or "Its name cannot be asked for. Give it a shorter, plain one in DMS."
    elif raw.get("fits") is False or raw.get("usable") is False:
        why = why or "It does not fit the data now. DMS says why, under Ontology, Review."
    return {"id": ident, "name": name, "ask": said[:LONGEST], "state": state, "says": _text(raw.get("says") or raw.get("description")), "why": why, "use": state == CONFIRMED and not why}


def _thing(raw: Mapping[str, Any], state: str) -> dict[str, Any] | None:
    row = _row(raw, state)
    if row is None:
        return None
    facts = [_text(e) for e in raw["evidence"][:4]] if isinstance(raw.get("evidence"), list) else []
    count = raw.get("rows") if isinstance(raw.get("rows"), int) and not isinstance(raw.get("rows"), bool) else None
    if count is None and facts and (m := re.match(r"([\d,]+) rows?, each with its own ", facts[0])):
        count = int(m[1].replace(",", ""))
    fields = [clean(f.get("name"), NAME) for f in raw["fields"][:60] if isinstance(f, Mapping) and f.get("name")] if isinstance(raw.get("fields"), list) else []
    if raw.get("own"):  # kept in DMS by hand, with no table behind it: its question route does not read those
        row.update(use=False, why=row["why"] or "It is kept by hand in DMS, and work cannot read those yet.")
    return {**row, "facts": [f for f in facts if f], "example": _text(raw.get("example")), "warning": _text(raw.get("warning")), "rows": count, "fields": fields}


def _figure(raw: Mapping[str, Any], state: str) -> dict[str, Any] | None:
    row = _row(raw, state)
    if row is None:
        return None
    now = re.fullmatch(r"Right now this is (.+)\.", _text(raw.get("example")))
    return {**row, "on": _text(raw.get("counted_on"), 200), "formula": _text(raw.get("formula"), 400), "unit": _text(raw.get("unit"), 40), "latest": _text(raw.get("as_of"), 80), "now": _text(raw.get("now"), 60) or (now[1] if now else ""), "warning": _text(raw.get("warning")), "by": []}


def _link(raw: Mapping[str, Any], state: str) -> dict[str, Any] | None:
    ident = raw.get("item_id") or raw.get("id")
    if not isinstance(ident, str) or not ident.strip():
        return None
    why = _text(raw.get("not_used") or raw.get("why")) or ("It does not fit the data now." if raw.get("fits") is False or raw.get("usable") is False else "")
    a, b = _text(raw.get("from"), 200), _text(raw.get("to"), 200)
    return {"id": ident, "name": _text(raw.get("title") or raw.get("name"), NAME), "state": state, "says": _text(raw.get("says")), "from": a, "to": b, "from_name": a, "to_name": b, "on": _text(raw.get("on"), 200), "warning": _text(raw.get("warning")), "why": why, "use": state == CONFIRMED and not why}


def _same_space(got: Mapping[str, Any], space: str) -> bool:
    return str(got.get("space_id") or "").strip().casefold() == space.casefold()


def _put_together(onto: Onto) -> Onto:
    """Ends of links and of figures become ids, and what cannot be told apart cannot be used."""
    named: dict[str, list[str]] = {}
    for i, t in onto.things.items():
        if t["state"] == CONFIRMED:
            named.setdefault(key(t["ask"]), []).append(i)
    for ids in named.values():
        for i in ids if len(ids) > 1 else ():
            onto.things[i].update(use=False, why=f'{len(ids)} confirmed things are called "{onto.things[i]["name"]}". Give the others another name in DMS.')
    figures: dict[str, list[str]] = {}
    for i, f in onto.figures.items():
        if f["state"] == CONFIRMED:
            figures.setdefault(key(f["ask"]), []).append(i)
    for ids in figures.values():
        for i in ids if len(ids) > 1 else ():
            onto.figures[i].update(use=False, why=f'{len(ids)} confirmed figures are called "{onto.figures[i]["name"]}". Give the others another name in DMS.')

    def end(said: str, sure: bool) -> str:
        """The thing at one end. Of a confirmed link only a confirmed thing, else the only one with that name."""
        if said in onto.things:
            return said
        hits = named.get(key(said), []) or ([] if sure else [i for i, t in onto.things.items() if key(t["ask"]) == key(said)])
        return hits[0] if len(hits) == 1 else ""

    for x in onto.links.values():
        for side in ("from", "to"):
            x[side] = end(x[side], x["use"])
            x[f"{side}_name"] = onto.things[x[side]]["name"] if x[side] else x[f"{side}_name"]
        if x["use"] and not (x["from"] and x["to"]):
            x.update(use=False, why="Two things have the name of one of its ends, or none has.")
        elif x["use"] and not (onto.things[x["from"]]["use"] and onto.things[x["to"]]["use"]):
            x.update(use=False, why="One of its two ends cannot be used now.")
    for f in onto.figures.values():
        f["on_name"] = clean(f["on"], NAME)
        f["on"] = end(f["on"], f["use"])
        if f["on"]:
            f["on_name"] = onto.things[f["on"]]["name"]
        if f["use"] and not (f["on"] and onto.things[f["on"]]["use"]):
            f.update(use=False, why="What it is counted on cannot be used now.")
        if f["use"]:
            f["by"] = onto.reach(f["on"])
    return onto


_KINDS = {"object": ("things", _thing), "thing": ("things", _thing), "link": ("links", _link), "measure": ("figures", _figure), "figure": ("figures", _figure)}
#: The words DMS uses for a state. One it adds later is not a yes.
_STATES = {"approved": CONFIRMED, "confirmed": CONFIRMED, "proposed": WAITING}


def _items(onto: Onto, rows: Iterable[tuple[str, Any, str]]) -> Onto:
    for kind, raw, state in rows:
        if kind not in _KINDS or not isinstance(raw, Mapping):
            continue
        where, make = _KINDS[kind]
        into: dict[str, dict[str, Any]] = getattr(onto, where)
        row = make(raw, state)
        if row is None or row["id"] in into:
            continue
        if len(into) >= MOST:
            onto.left_out += 1
            continue
        into[row["id"]] = row
    return onto


def _from_confirmed(got: Any, onto: Onto) -> Onto | None:
    """The small list. Everything in it is confirmed: that is what the route is for."""
    if not isinstance(got, Mapping) or not all(isinstance(got.get(k), list) for k in ("things", "links", "figures")):
        return None
    onto.state = TOLD
    return _items(onto, [(k, r, CONFIRMED) for k, name in (("thing", "things"), ("link", "links"), ("figure", "figures")) for r in got[name]])


def _from_review(got: Any, onto: Onto) -> Onto | None:
    if not isinstance(got, Mapping) or not isinstance(got.get("items"), list):
        return None
    onto.state = TOLD
    # What was refused is nowhere. A state that is not known here is shown apart, never as a yes.
    return _items(onto, [(str(r.get("kind")), r, _STATES.get(str(r.get("status")), UNKNOWN)) for r in got["items"] if isinstance(r, Mapping) and r.get("status") != "revoked"])


def _table_name(relation: str) -> str:
    """``bronze.main_order_lines`` as a person reads it: Order lines."""
    stem = re.sub(r"^(?:main|public)_(?=.)", "", relation.rsplit(".", 1)[-1])
    return cap(" ".join(stem.replace("_", " ").split())) or relation


def _from_names(got: Any, onto: Onto) -> Onto | None:
    """The old list: found and confirmed ones together, and nothing says which is which."""
    if not isinstance(got, Mapping) or not isinstance(got.get("object_types"), list):
        return None
    if got.get("ok") is not True:
        if got.get("reason") == "store_unreadable":
            raise OutputError("DMS could not read its own list.", status=502)
        onto.state = NOTHING
        return onto
    names = {str(r.get("id")): _table_name(str(r.get("id"))) for r in got["object_types"] if isinstance(r, Mapping) and r.get("id")}
    rows: list[tuple[str, Any, str]] = [("thing", {"id": str(r["id"]), "name": names[str(r["id"])], "says": r.get("description")}, UNKNOWN) for r in got["object_types"] if isinstance(r, Mapping) and r.get("id")]
    rows += [("link", {"id": str(r.get("id") or ""), "from": str(r.get("from_object") or ""), "to": str(r.get("to_object") or ""), "on": str(r.get("from_property") or "")}, UNKNOWN) for r in got.get("link_types") or [] if isinstance(r, Mapping)]
    rows += [("figure", {"id": str(r.get("id") or ""), "name": str(r.get("id") or "").replace("_", " ")}, UNKNOWN) for r in got.get("metrics") or [] if isinstance(r, Mapping)]
    onto.state = UNTOLD if rows else NOTHING
    return _items(onto, rows)


def _get(path: str, space: str, wait: int) -> tuple[int, Any]:
    code, data, _ = outputs._call("CREW_DMS_URL", f"/v1/ontology{path}?space_id={quote(space, safe='')}", "DMS", timeout=wait)
    return code, outputs._json(data)


def read(space: str, wait: int = WAIT_S) -> Onto:
    """The map as DMS has it now. Raises ``OutputError`` when DMS does not answer."""

    def new() -> Onto:
        return Onto(space, at=datetime.now(timezone.utc).isoformat(timespec="seconds"))

    hidden = False
    for path, take in (("/confirmed", _from_confirmed), ("/review", _from_review), ("", _from_names)):
        code, got = _get(path, space, wait)
        if code in {401, 403}:
            hidden = True
            continue
        if code >= 500:
            raise OutputError(f"DMS could not say what it knows (code {code}).", status=502)
        if code != 200:
            continue
        onto = take(got, new())
        if onto is None:
            continue  # an answer that is not in the shape of this route: the next one may be
        if not _same_space(got, space):
            log.warning("DMS answered for another Space than the one that was asked")
            raise OutputError(_OTHER_COMPANY, status=502)
        onto = _put_together(onto)
        if onto.state == TOLD and not (onto.things or onto.figures):
            onto.state = NOTHING
        onto.say = _CANNOT_SEE if onto.state == UNTOLD and hidden else _SAYS[onto.state]
        return onto
    out = new()
    out.state, out.say = NOTHING, _SAYS[NOTHING]
    return out


class _Maps:
    """The last map of each company, one reading at a time for each, and a silence that is not asked again at once."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.turn: dict[str, threading.Lock] = {}
        self.kept: dict[str, tuple[float, Onto]] = {}
        self.silent: dict[str, tuple[float, str]] = {}
        #: The columns a reading had, so that the next card can offer them.
        self.columns: dict[tuple[str, ...], list[str]] = {}

    def forget(self) -> None:
        with self.lock:
            self.kept.clear()
            self.silent.clear()
            self.columns.clear()

    def learned(self, space: str, ident: str, other: Any, columns: Iterable[str]) -> None:
        with self.lock:
            self.columns.pop((space, ident, str(other or "")), None)
            self.columns[space, ident, str(other or "")] = list(columns)
            while len(self.columns) > 500:
                del self.columns[next(iter(self.columns))]

    def glance(self, space: str) -> Onto:
        """What was read before, however long ago, and never a wait: DMS can need ten seconds and more for its first answer."""
        if not space or not business_ask.configured():
            return Onto()
        at, onto = self.kept.get(space, (0.0, None))
        if onto is None:
            return Onto(space, ASKING, _SAYS[ASKING], later=True)
        return onto if time.monotonic() - at < PAGE_S else replace(onto, later=True)

    def get(self, space: str, age: float, wait: int) -> Onto:
        if not space or not business_ask.configured():
            return Onto()
        with self.lock:
            turn = self.turn.setdefault(space, threading.Lock())
        with turn:
            now = time.monotonic()
            at, onto = self.kept.get(space, (0.0, None))
            if onto is not None and age and now - at < age:
                return onto
            since, why = self.silent.get(space, (0.0, ""))
            if not (why and now - since < min(DOWN_S, age)):
                try:
                    fresh = read(space, wait)
                except OutputError as exc:
                    why = str(exc) if str(exc) == _OTHER_COMPANY else _SAYS[DOWN]
                    log.info("no map from DMS: %s", exc)
                    self.silent[space] = (time.monotonic(), why)
                else:
                    self.silent.pop(space, None)
                    self.kept[space] = (time.monotonic(), fresh)
                    while len(self.kept) > 4:
                        del self.kept[next(iter(self.kept))]
                    return fresh
            if onto is None or why == _OTHER_COMPANY:
                return Onto(space, DOWN, why)
            return replace(onto, state=DOWN, say=why, old=True)


maps = _Maps()


def page(again: bool = False) -> Onto:
    """``again``: a person asked to look now. Many at one moment are one question."""
    return maps.get(companies.current(), 0.3 if again else PAGE_S, WAIT_S)


def glance() -> Onto:
    """For the first sight of the page. ``later`` says that ``page`` is still to be asked."""
    return maps.glance(companies.current())


def peek() -> Onto:
    """For a drawing: a map of at most a minute old, and a short wait."""
    return maps.get(companies.current(), WORLD_S, SHORT_WAIT_S)


def fresh(space: str) -> Onto:
    """For a step that runs: read now. Between a drawing and its run a thing can be renamed or taken away."""
    return maps.get(space, 0.0, WAIT_S)


# -- the steps ------------------------------------------------------------------------------------------


def _asked(question: str, space: str, what: str) -> dict[str, Any]:
    """One question to DMS, or its reason in its own words."""
    got = business_ask.reply(question, space)
    if isinstance(got, str):
        raise BrainError(cap(got.removeprefix("DENIED: ")) + ".")
    if got.get("abstained") or str(got.get("badge") or "").strip().lower() in business_ask.REFUSED:
        if got.get("abstain_reason") == "empty_result":
            return {**got, "rows": [], "ontology_used": None}
        raise BrainError(f"DMS could not give {what}. It says: {clean(got.get('text'), 260)}")
    return got


def _names(rows: Any) -> list[str]:
    return [key(r.get("title")) for r in rows if isinstance(r, Mapping)] if isinstance(rows, list) else []


def _rests_on(got: Mapping[str, Any], *, things: Iterable[Mapping[str, Any]] = (), first: Mapping[str, Any] | None = None, figure: Mapping[str, Any] | None = None) -> None:
    """DMS names what its answer rests on. Anything but what was asked for is somebody else's rows."""
    used = got.get("ontology_used")
    wanted = (figure or first or {}).get("name", "")
    if not isinstance(used, Mapping):
        raise BrainError(f'DMS answered, but did not say that the answer rests on the confirmed "{wanted}". So it was not used.')
    objects, measures = _names(used.get("objects")), _names(used.get("measures"))
    right = measures == ([key(figure["ask"])] if figure else []) and (first is None or objects[:1] == [key(first["ask"])]) and all(key(t["ask"]) in objects for t in things)
    if not right:
        said = ", ".join(clean(o.get("title"), 40) for o in [*(used.get("measures") or []), *(used.get("objects") or [])] if isinstance(o, Mapping))
        raise BrainError(f'DMS answered about {said or "something else"} and not about "{wanted}". So it was not used.')


def _table(got: Mapping[str, Any], title: str, currency: str = "") -> dict[str, Any]:
    rows = [{str(k): v for k, v in r.items()} for r in got.get("rows") or [] if isinstance(r, Mapping)]
    held = got.get("result")
    total = held.get("row_count") if isinstance(held, Mapping) and isinstance(held.get("row_count"), int) else None
    day = re.match(r"\d{4}-\d\d-\d\d", str(got.get("as_of") or ""))
    return rows_table(clean(title, NAME), rows, as_of=day[0] if day else "", currency=currency, total=max(total or 0, len(rows)))


def _renamed(ctx: Ctx, row: Mapping[str, Any], called: Any) -> None:
    if called and key(called) != key(row["name"]):
        ctx.notes.append(f'"{clean(called, NAME)}" is called "{row["name"]}" in DMS now. It is the same one.')


def _only(w: Mapping[str, Any]) -> str:
    return clean(w.get("only"), 160).strip(" .?!,;")


def thing_question(name: str, beside: str = "", only: str = "") -> str:
    return f"List every {name} and show its details" + (f" beside its {beside}" if beside else "") + (f", only {only}" if only else "") + "."


def figure_question(name: str, by: str = "", only: str = "") -> str:
    return name + (f" for each {by}" if by else "") + (f", only {only}" if only else "") + "?"


def _read_thing(ctx: Ctx, w: dict[str, Any]) -> dict[str, Any]:
    space = companies.current()
    onto = fresh(space)
    row = onto.must("thing", w["thing"], w.get("called"))
    _renamed(ctx, row, w.get("called"))
    beside = onto.must("thing", w["beside"]) if w.get("beside") else None
    if beside is not None and beside["id"] not in onto.reach(row["id"]):
        raise BrainError(f'No confirmed link leads from "{row["name"]}" to "{beside["name"]}", so they were not put together.')
    got = _asked(thing_question(row["ask"], beside["ask"] if beside else "", _only(w)), space, f'"{row["name"]}"')
    if got["rows"] or got.get("ontology_used") is not None:
        _rests_on(got, first=row, things=[beside] if beside else [])
    out = _table(got, row["name"] + (f" with its {beside['name']}" if beside else ""))
    if out["columns"]:
        maps.learned(space, row["id"], w.get("beside"), out["columns"])
    return out


def _read_measure(ctx: Ctx, w: dict[str, Any]) -> dict[str, Any]:
    space = companies.current()
    onto = fresh(space)
    row = onto.must("figure", w["measure"], w.get("called"))
    _renamed(ctx, row, w.get("called"))
    by = onto.must("thing", w["by"]) if w.get("by") else None
    if by is not None and by["id"] not in row["by"]:
        raise BrainError(f'No confirmed link leads from "{row["on_name"]}" to "{by["name"]}", so "{row["name"]}" was not split by it.')
    got = _asked(figure_question(row["ask"], by["ask"] if by else "", _only(w)), space, f'"{row["name"]}"')
    if got["rows"] or got.get("ontology_used") is not None:
        _rests_on(got, figure=row, things=[by] if by else [])
    out = _table(got, cap(row["name"]) + (f" for each {by['name']}" if by else ""), currency_code(row["unit"]))
    if row["warning"]:
        ctx.notes.append(row["warning"])
    if by is not None and w.get("down") and out["rows"]:
        numbers = [c for c in out["columns"] if all(number(r.get(c)) is not None for r in out["rows"] if r.get(c) not in (None, ""))]
        if numbers:  # DMS writes the figure last, after what it is split by
            out = netie_work._sort(out, numbers[-1], True)
    if out["columns"]:
        maps.learned(space, row["id"], w.get("by"), out["columns"])
    return out


# What a card and a list say about such a step. The names are those of now; the name it was drawn with stays when DMS is silent.

STEPS = {"read_thing": ("thing", "thing", "beside"), "read_measure": ("figure", "measure", "by")}  # which list, which input, which second thing


def subject(step: Mapping[str, Any], onto: Onto) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str]:
    """(the one it reads, the second thing, the name it was drawn with)"""
    kind, slot, second = STEPS[step["does"]]
    w = step["with"]
    row = onto.of(kind).get(str(w.get(slot)))
    return row, onto.things.get(str(w.get(second) or "")), clean(w.get("called") or (row or {}).get("name") or w.get(slot), NAME)


def face(step: Mapping[str, Any], onto: Onto) -> tuple[str, str]:
    """(the title of the card, its second line)"""
    row, second, called = subject(step, onto)
    name, only = (row["name"] if row else called) or ("a thing" if step["does"] == "read_thing" else "Work out a figure"), _only(step["with"])
    if step["does"] == "read_thing":
        line = f"With its {second['name']}" if second else f"Only {only}" if only else f"{row['rows']:,} in DMS" if row and row.get("rows") is not None else "From DMS"
        return f"Read {name}", line
    line = f"For each {second['name']}" if second else f"Only {only}" if only else f"{row['now']} now" if row and row.get("now") else "One number"
    return cap(name), line


def fault(step: Mapping[str, Any], onto: Onto) -> str:
    """Why this very card cannot run now, or nothing."""
    row, second, called = subject(step, onto)
    kind, _, slot = STEPS[step["does"]]
    if onto.state == DOWN:
        return "DMS does not answer just now."
    if row is None:
        return f'"{called}" is not on your company\'s map any more.' if onto.state != OFF else onto.say
    if step["with"].get(slot) and (second is None or not second["use"]):
        return "What it is put together with is not on your company's map any more." if second is None else onto.refuse("thing", second["id"])
    return onto.refuse(kind, row["id"])


def _words(does: str) -> Any:
    def say(w: Mapping[str, Any]) -> str:
        onto = peek()
        row, second, called = subject({"does": does, "with": w}, onto)
        name, only = row["name"] if row else called, _only(w)
        tail = f", only {only}" if only else ""
        if does == "read_thing":
            return f'Read every "{name}"' + (f' with its "{second["name"]}"' if second else "") + tail
        return f'Work out "{name}"' + (f' for each "{second["name"]}"' if second else "") + tail

    return say


def missing(kind: str) -> str:
    """Why no such card can be drawn now, or nothing."""
    onto = peek()
    if onto.state in {DOWN, OFF}:
        return onto.say
    return "" if onto.usable(kind) else f"No {'thing' if kind == 'thing' else 'figure'} of your company is confirmed in DMS yet."


def register() -> None:
    add_step("read_thing", Step("Read a thing of your company", {"thing": "text", "beside?": "text", "only?": "text", "called?": "text"}, "table", _read_thing, _words("read_thing"), missing=lambda: missing("thing"), picture="thing", once=True))
    add_step("read_measure", Step("Work out a figure of your company", {"measure": "text", "by?": "text", "down?": "yes or no", "only?": "text", "called?": "text"}, "table", _read_measure, _words("read_measure"), missing=lambda: missing("figure"), picture="count", once=True))


register()


# -- work that begins with a press ------------------------------------------------------------------------


def step_for(given: Mapping[str, Any], onto: Onto) -> dict[str, Any]:
    """The reading step for a thing or a figure that was pressed, or why not, by its name."""
    kind = "figure" if given.get("figure") else "thing"
    if why := onto.refuse(kind, given.get(kind)):
        raise BrainError(why)
    row = onto.of(kind)[onto.find(kind, given.get(kind))]
    second = str(given.get("by" if kind == "figure" else "beside") or "")
    with_: dict[str, Any] = {"measure" if kind == "figure" else "thing": row["id"], "called": row["name"]}
    if second:
        if why := onto.refuse("thing", second):
            raise BrainError(why)
        other = onto.find("thing", second)
        if other not in (row["by"] if kind == "figure" else onto.reach(row["id"])):
            raise BrainError(f'No confirmed link leads from "{row.get("on_name") or row["name"]}" to "{onto.things[other]["name"]}".')
        with_["by" if kind == "figure" else "beside"] = other
        if kind == "figure" and given.get("down"):
            with_["down"] = True
    return {"does": "read_measure" if kind == "figure" else "read_thing", "with": with_}


def body_for(given: Mapping[str, Any], onto: Onto) -> dict[str, Any]:
    """The smallest piece of work that shows it: read it, show it. With a time when one was given."""
    step = step_for(given, onto)
    row, second, _ = subject(step, onto)
    assert row is not None
    name = cap(row["name"]) + (f" {'for each' if step['does'] == 'read_measure' else 'with its'} {second['name']}" if second else "")
    at = str(given.get("at") or "")
    days = [d for d in given.get("days") or [] if isinstance(d, str)] if isinstance(given.get("days"), list) else []
    return {"name": clean(name, NAME), "at": at, "days": days if at else [], "steps": [{"id": "s1", **step}, {"id": "s2", "does": "show_rows", "with": {"table": {"from": "s1"}}}]}
