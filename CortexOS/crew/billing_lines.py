"""Which building and which service a line of a bill is about. Fixed word lists, no model, and nothing is guessed in silence.

A bill often names its building and its service only inside the description. Here they are read from the words, against the names
in the price list and the attendance. When a line fits none of them, or more than one, it is handed back as "could not place", and
the checks then do not say that a service was not billed.

A *line* is one service at one building: "Cempaka Indah, Cleaner". Each line has its own way of being charged.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal
from typing import Any

Row = dict[str, Any]

# -- words ---------------------------------------------------------------------------

_STEMS = (
    ("guard", r"guards?|security|sekuriti|pengawal|keselamatan|kawalan"),
    (
        "clean",
        r"clean|cleaners?|cleaning|janitors?|janitorial|housekeep|housekeepers?|housekeeping|pembersih|pembersihan|cuci",
    ),
    ("day", r"day|siang|pagi"),
    ("night", r"night|malam"),
)
_STEM = {re.compile(p): s for s, p in _STEMS}
#: words that tell two names of one service apart from nothing
_PLAIN = {
    "service",
    "services",
    "staff",
    "officer",
    "officers",
    "personnel",
    "perkhidmatan",
    "khidmat",
    "of",
    "the",
    "and",
    "for",
    "per",
    "provision",
    "general",
    "syif",
    "shift",
}
SERVICES = {"guard", "clean"}
#: words for a kind of building: "Pangsapuri Cempaka Indah" and "Cempaka Indah" may be one place, "Menara X" and "Pangsapuri X" are not
KIND_OF_BUILDING = set(
    "pangsapuri apartment apartments apartmen residensi residence residences residency condominium condo kondominium kondo menara wisma tower towers building bangunan plaza villa vila villas flat flats".split()
)
_GOODS = re.compile(
    r"(?i)\b(chemicals?|consumables?|supplies|materials?|equipment|machines?|machinery|rental|sewa|toilet rolls?|bahan|kimia|peralatan|uniforms?|transport|mobili[sz]ation|admin(?:istration)? fee|management fee|deposit|signage|one[- ]?off)\b"
)


def words(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", str(text or "").lower()).split()


def stems(text: str) -> list[str]:
    out = []
    for w in words(text):
        hit = next((s for p, s in _STEM.items() if p.fullmatch(w)), None)
        out.append(
            hit or (w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w)
        )
    return out


def role_core(name: str) -> frozenset[str]:
    return frozenset(s for s, w in zip(stems(name), words(name), strict=True) if w not in _PLAIN)


def site_core(name: str) -> tuple[str, ...]:
    return tuple(w for w in words(name) if w not in KIND_OF_BUILDING)


def same_place(a: str, b: str) -> bool:
    """One of the two only has the kind of building in front (or behind): "Cempaka Indah" and "Pangsapuri Cempaka Indah"."""
    x, y = words(a), words(b)
    return (
        x != y
        and bool(site_core(a))
        and site_core(a) == site_core(b)
        and (list(site_core(a)) in (x, y))
    )


def same_role(a: str, b: str) -> bool:
    return words(a) != words(b) and bool(role_core(a)) and role_core(a) == role_core(b)


def alike(a: str, b: str) -> bool:
    """Two names that share a word of their own, or one is the initials of the other. Enough to ask, never enough to join."""
    x, y = site_core(a), site_core(b)
    if {w for w in x if len(w) > 3} & {w for w in y if len(w) > 3}:
        return True
    first = lambda ws: "".join(w[0] for w in ws)  # noqa: E731
    return (
        len(x) == 1
        and first(words(b)).endswith(x[0])
        and len(x[0]) > 1
        or len(y) == 1
        and first(words(a)).endswith(y[0])
        and len(y[0]) > 1
    )


# -- a building and a service in the words of a line ---------------------------------------

_MONTH = "jan feb mar apr may jun jul aug sep sept oct nov dec january february march april june july august september october november december januari februari mac mei julai ogos oktober disember dis okt".split()
_AFTER = {
    *_MONTH,
    *KIND_OF_BUILDING,
    "for",
    "from",
    "to",
    "on",
    "at",
    "in",
    "and",
    "extra",
    "additional",
    "relief",
    "monthly",
    "month",
    "bulan",
    "bulanan",
    "bagi",
    "untuk",
    "x",
    "no",
    "invoice",
    "period",
    "fixed",
    "less",
    "absent",
    "ot",
    "overtime",
    "supervisor",
    "service",
    "services",
    "shift",
    "syif",
    "perkhidmatan",
    "khidmat",
    "staff",
    "personnel",
    "sst",
}


def _at(core: list[str] | tuple[str, ...], text: list[str]) -> list[int]:
    n = len(core)
    return [i for i in range(len(text) - n + 1) if text[i : i + n] == list(core)]


def find_site(desc: str, sites: Iterable[str], key: Any) -> tuple[str, str]:
    """(building, why not). The whole name first; then the name without its kind of building, when only one building has it."""
    text = words(desc)
    held = [(s, words(key(s))) for s in sites if key(s)]

    def ended(i: int) -> bool:
        return i >= len(text) or text[i] in _AFTER or text[i].isdigit() or stems(text[i])[0] in {"guard", "clean", "day", "night"}

    whole = [(s, k) for s, k in held if any(len(k) > 1 or ended(i + 1) for i in _at(k, text))]
    if whole:
        whole = [
            (s, k) for s, k in whole if not any(len(o) > len(k) and _at(k, o) for _, o in whole)
        ]
        if len(whole) == 1:
            return whole[0][0], ""
        return "", f"It names more than one building: {', '.join(sorted(s for s, _ in whole))}."
    loose = []
    for s, k in held:
        core = site_core(" ".join(k))
        if not core or max(map(len, core)) < 4:
            continue
        for i in _at(core, text):
            kinds = {
                w
                for w in (
                    text[i - 1] if i else "",
                    text[i + len(core)] if i + len(core) < len(text) else "",
                )
                if w in KIND_OF_BUILDING
            }
            if kinds <= set(k) and ended(i + len(core)):
                loose.append(s)
                break
    if len(loose) == 1:
        return loose[0], ""
    if loose:
        return "", f"It may be for {' or '.join(sorted(loose))}."
    return "", ""


def find_role(desc: str, roles: Iterable[str], site: str = "") -> tuple[str, str]:
    """(service, why not) out of the services known at that building."""
    roles = list(dict.fromkeys(roles))
    if same := [r for r in roles if words(r) and words(r) == words(desc)]:  # the very words of the price list
        return same[0], ""
    text, place = stems(desc), stems(site)
    for w in place:  # "Taman Pengawal" is a place
        if w in text:
            text.remove(w)
    said = set(text)
    # "Warehouse guard" at the Warehouse: the word that is taken from the line as the place is taken from the service too
    core = {r: role_core(r) - set(place) or role_core(r) for r in roles}
    fits = [(r, core[r]) for r in roles if core[r] and core[r] <= said]
    fits = [(r, c) for r, c in fits if not any(c < o for _, o in fits)]
    if len(fits) == 1:
        return fits[0][0], ""
    if len(fits) > 1:
        return "", f"It names more than one service: {', '.join(r for r, _ in fits)}."
    if len(roles) == 1 and not (said & SERVICES and role_core(roles[0]) & SERVICES):
        return roles[0], ""
    return "", f"It does not say which service it is for. Known here: {', '.join(roles)}." if len(
        roles
    ) > 1 else f"The other papers have only {roles[0]} at this building." if roles else ""


_GRADE = re.compile(
    r"(?i)\b(supervisors?|penyelia|relief|reliever|ganti|gantian|leaders?|ketua|heads?|chief|senior|kanan|armed|bersenjata|k9|escort|driver|o\.?t|overtime|lebih masa)\b"
)


def role_first(text: str, roles: Iterable[str]) -> str:
    """"Day Guard, extra for open day 19 Nov" in the column of the service begins with a service that is known: that one is meant.
    "Guard, supervisor" is another."""
    first, _, rest = re.sub(r"\s+(?:for|at|on|in|bagi|untuk|di)\s+|\s[-\u2013]\s|[,;:(\n]", "\0", text, count=1).partition("\0")
    if not rest or _GRADE.search(rest):
        return ""
    return next((r for r in roles if words(r) == words(first)), "")


#: words of a place where somebody stands. "Gardener" is none of them: it is other work
_POST = frozenset(
    "main side back front rear north south east west gate gates guardhouse guard house post pos pondok pagar pintu utama belakang depan entrance entry exit lobby reception counter car park carpark parking loading bay dock block blok tower menara level floor aras tingkat hall area zone zon sector a b c d e f g roving patrol rondaan".split()
)


def service_of(row: Row, agreed: Iterable[str], theirs: dict[str, list[str]], key: Any) -> str | None:
    """The service of somebody in the attendance whose row names a post, such as "Main gate", or nothing. The firm they work for tells
    it, and the shift. None: leave the row as it is. Empty: it is a post, and it cannot be told whose work it is."""
    role, known = row.get("role", "").strip(), list(agreed)
    if not known or role in known or {w for w in words(role) if not w.isdigit()} - _POST:
        return None
    mine = theirs.get(key(row.get("employer", "")), []) if row.get("employer", "").strip() else [] if role else known
    if not mine:
        return None
    turn = shift_said(row.get("shift", ""))
    fits = mine if len(mine) == 1 else [r for r in mine if turn and shift_said(r) == turn]
    return fits[0] if len(fits) == 1 else ""


def shift_said(text: str) -> str:
    """D, N, or nothing when neither or both are named."""
    said = set(stems(text)) & {"day", "night"}
    return {"day": "D", "night": "N"}[said.pop()] if len(said) == 1 else ""


# -- how a price is charged, in the words of the price list ------------------------------------


def way(text: str, role: str = "") -> tuple[str, bool]:
    """(basis, certain) from "Charged per": hour, shift, month, cleaner per month. ("", False) when it says nothing."""
    t = " ".join(words(text))
    if not t:
        return "", False
    who = re.search(
        r"\b(seorang|orang|head|guard|cleaner|pax|person|worker|staff|pekerja|pengawal|pembersih|post)\b",
        t,
    )
    if re.search(r"\b(lump|fixed|contract|kontrak|site|building|bangunan|tapak|lot)\b", t):
        return "fixed", True
    if re.search(r"\b(sebulan|bulan|bulanan|month|monthly|mth)\b", t):
        return "head", bool(who)
    if re.search(r"\b(sejam|jam|hour|hours|hourly|hr|hrs)\b", t) and not re.search(
        r"\b(shift|syif|day|sehari|hari)\b", t
    ):
        return "hour", True
    if re.search(r"\b(shift|shifts|syif|sesyif|day|days|daily|sehari|hari|duty)\b", t):
        return "shift", True
    return "", False


# -- every row in its place ------------------------------------------------------------------


class Placed:
    """The rows with their building and service filled in, the lines that could not be placed, and the services of each building."""

    def __init__(self, data: dict[str, list[Row]], key: Any) -> None:
        self.data = dict(data)
        self.unplaced: list[Row] = []
        agreed: dict[str, list[str]] = defaultdict(list)
        seen: dict[str, list[str]] = defaultdict(list)
        for r in data.get("rates", ()):
            if r.get("role", "").strip() and r["role"] not in agreed[r["site"]]:
                agreed[r["site"]].append(r["role"])
        by_firm: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
        for r in data.get("rates", ()):
            if r.get("client") and r.get("role", "").strip() and r["role"] not in by_firm[r["site"]][key(r["client"])]:
                by_firm[r["site"]][key(r["client"])].append(r["role"])
        self.data["attendance"] = [
            {**r, "role": its, "post": r.get("role", "")} if (its := service_of(r, agreed.get(r["site"], ()), by_firm.get(r["site"], {}), key)) is not None else r
            for r in data.get("attendance", ())
        ]
        for r in self.data["attendance"]:
            if r.get("role", "").strip() and r["role"] not in seen[r["site"]]:
                seen[r["site"]].append(r["role"])
        self.priced = {r["site"] for r in data.get("rates", ())}
        sites = sorted(self.priced | {r["site"] for r in data.get("attendance", ())})
        theirs: dict[str, set[str]] = defaultdict(set)
        for r in data.get("rates", ()):
            if r.get("client"):
                theirs[key(r["client"])].add(r["site"])
        found: dict[str, tuple[str, str]] = {}
        for kind in ("invoices", "subs", "penalties"):
            out = []
            for r in data.get(kind, ()):
                if not r.get("site", "").strip():
                    said = r.get("desc", "")
                    site, why = found.get(said) or found.setdefault(
                        said, find_site(said, sites, key)
                    )
                    for more in (r.get("section", ""), r.get("above_site", "")):
                        if more and not site and not why:  # a title over some lines, or the building named above the table
                            site, why = found.get(more) or found.setdefault(
                                more, find_site(more, sites, key)
                            )
                    if r.get("above_site") and not site and not why:
                        site = " ".join(r["above_site"].split())
                    its = theirs.get(key(r.get("client", "")), set())
                    if (
                        not site
                        and not why
                        and len(its) == 1
                        and not set(words(said)) & KIND_OF_BUILDING
                    ):
                        site = next(iter(its))
                    if not site:
                        self.no_place(
                            r, kind, "", why or "It does not say which building it is for."
                        )
                        continue
                    file, sheet, n, columns, cells = r["src"]
                    r = {
                        **r,
                        "site": site,
                        "src": (file, sheet, n, [*columns, "Site"], [*cells[: len(columns)], site]),
                    }
                out.append(r)
            self.data[kind] = out
        for kind in ("invoices", "subs"):
            out = []
            for r in self.data[kind]:
                known = agreed.get(r["site"]) or seen.get(r["site"]) or []
                if r.get("one_column") and not known:
                    r = {**r, "role": " ".join(r["desc"].split())}
                if r.get("worded") and r["role"] not in known:
                    r = {**r, "role": role_first(r["role"], known) or r["role"]}
                if r.get("role", "").strip() or not known:
                    out.append(r)
                    continue
                if _GOODS.search(r.get("desc", "")):
                    self.no_place(
                        r,
                        kind,
                        r["site"],
                        "It is for goods or a fee, and there is no price for that to compare with.",
                        other=True,
                    )
                    continue
                role, why = find_role(r.get("desc", ""), known, r["site"])
                if (
                    not role
                    and len(known) == 1
                    and r["amount"] is not None
                    and r.get("desc", "").strip()
                ):
                    self.no_place(r, kind, r["site"], why)
                    continue
                out.append({**r, "role": role, "loose": why if not role else ""})
            self.data[kind] = out
        self.roles: dict[str, list[str]] = {}
        billed: dict[str, list[str]] = defaultdict(list)
        for r in self.data["invoices"]:
            if r.get("role", "").strip() and r["role"] not in billed[r["site"]]:
                billed[r["site"]].append(r["role"])
        for s in {*sites, *(r["site"] for k in ("invoices", "subs") for r in self.data[k])}:
            self.roles[s] = (
                agreed.get(s) or list(dict.fromkeys([*seen.get(s, ()), *billed.get(s, ())])) or [""]
            )
        self.agreed, self.seen, self.billed = agreed, seen, billed
        # a price list without services, and a bill that does not say which: the building is compared as a whole
        for s in {r["site"] for r in self.data["invoices"] if r.get("loose")}:
            if s in self.priced and not agreed.get(s):
                self.roles[s] = [""]
                for kind in ("attendance", "invoices", "subs"):
                    self.data[kind] = [
                        {**r, "role": "", "loose": ""} if r.get("site") == s else r
                        for r in self.data[kind]
                    ]

    def no_place(self, r: Row, kind: str, site: str, why: str, *, other: bool = False) -> None:
        """``other``: it is known to be no service, so it cannot be the missing bill of one."""
        self.unplaced.append({"r": r, "kind": kind, "site": site, "why": why, "other": other})

    def key_of(self, site: str, role: str, key: Any) -> str:
        return key(site) if len(self.roles.get(site, ())) <= 1 else f"{key(site)}|{key(role)}"


def far_off(rate: Decimal, agreed: list[Decimal], times: int) -> bool:
    """A price nowhere near the agreed one belongs to something else, not to this service."""
    return bool(agreed) and (rate * times < min(agreed) or rate > max(agreed) * times)
