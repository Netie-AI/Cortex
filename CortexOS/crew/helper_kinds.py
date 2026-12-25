"""Ready-made helpers, and a first proposal from one sentence.

Each kind is a text file in ``kinds/``: a few ``key: value`` lines, an empty line, then the job. Its
routines are added switched off. A proposal is worked out by plain rules from the person's own sentence:
which kind fits its words, and a day and a time if it names them. Nothing is made until the person says yes.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import Any

from CortexOS.crew import bots

FOLDER = Path(__file__).with_name("kinds")
ORDER = ("chief-of-staff", "inbox", "sales", "accounts", "marketing", "operations", "buying")

# What a helper may use, in the person's words. A tool that is in no group cannot be switched here.
USES: dict[str, tuple[str, tuple[str, ...]]] = {
    "records": ("Customers, deals and tasks", ("find_records", "read_customer", "save_record", "add_task", "my_tasks")),
    "figures": ("Your company figures", ("business_figures", "ask_business")),
    "loaded": ("The files you loaded in Set up", ("gathered_data", "search_gathered_text", "read_services_again")),
    "papers": ("Make slides, workbooks and email drafts", ("make_deck", "make_workbook", "forecast", "draft_email")),
    "plan": ("The plan, as proposals", ("plan_read", "plan_propose")),
    "mail": ("Read mail and draft replies, never send", ("mail_find", "mail_read", "mail_draft")),
    "docs": ("Docs, as suggestions", ("doc_find", "doc_read", "doc_new", "doc_suggest")),
    "calendar": ("The calendar, as suggestions", ("calendar_read", "calendar_free", "calendar_suggest")),
    "tables": ("Your tables, as suggestions", ("table_list", "table_read", "table_suggest")),
    "own_computer": ("A computer of its own, sends only with your yes", ("computer_see", "computer_do", "computer_run", "computer_files")),
    "flows": ("Draw work as steps, run by you", ("flow_make", "flow_state")),
    "apps": ("Make pages and small tools, as drafts", ("app_make", "app_state")),
    "stock": ("The warehouse, as suggestions", ("stock_find", "stock_read", "stock_suggest")),
    "machines": ("How the machines stand, to read", ("machines_look",)),
    "past": ("Past work, read only", ("past_find", "past_read")),
    "campaign": ("Make a campaign and a video", ("start_campaign", "make_video", "make_film", "film_state", "where_is")),
    "web": ("Search and read the internet", ("web_search", "web_read", "web_collect", "research", "web_fetch")),
    "computer": ("My laptop, asks you each time", ("pointer_status", "pointer_observe", "pointer_act", "desktop_see", "desktop_do")),
    "team": ("Bring in more helpers for a big job", ("spawn_agent", "plan_job", "job_state")),
}
ALWAYS = "files"  # its own files; a helper without them could not hand anything over
#: Tools that are in no group and cannot be switched off: its own files, its team, its notes, and asking.
NO_SWITCH = frozenset(
    "ws_ls ws_glob ws_read ws_write ws_edit table_calc finish ask_person ask_agent broadcast send_to_agent wait_for_replies stop_agent kill_agent rename_agent set_agent_mode"
    " remember recall forget netie_remember netie_recall propose_workflow prepare_draft skill_use skill_find skill_check skill_suggest".split()
)

#: The groups as they were when only the names of tools were kept, with what each one held then. Of ``team`` nothing can be told: a helper of a helper has that one off as well.
_BEFORE: dict[str, tuple[str, ...]] = {
    **{k: USES[k][1] for k in ("records", "figures", "loaded", "papers", "plan", "mail", "computer")},
    "docs": ("docs_find", "docs_read", "docs_suggest"), "campaign": ("start_campaign", "make_video", "where_is"), "web": ("web_fetch",),
}  # fmt: skip
_ON, _OFF = "on:", "off:"


def _read(path: Path) -> dict[str, Any]:
    head, _, job = path.read_text(encoding="utf-8").partition("\n\n")
    kind: dict[str, Any] = {"id": path.stem, "name": "", "uses": [], "words": [], "starters": [], "routines": [], "job": " ".join(job.split())}
    for line in head.splitlines():
        key, _, value = (p.strip() for p in line.partition(":"))
        if key == "name":
            kind["name"] = value
        elif key in {"uses", "words"}:
            kind[key] = [v.strip() for v in value.split(",") if v.strip()]
        elif key == "starter":
            kind["starters"].append(value)
        elif key == "routine":
            name, at, days, instruction = (p.strip() for p in value.split("|", 3))
            kind["routines"].append({"name": name, "at": at, "days": days.split(), "instruction": instruction})
        else:
            raise ValueError(f"{path.name}: {key!r} is not a line we know")
    return kind


@lru_cache(maxsize=1)
def kinds() -> tuple[dict[str, Any], ...]:
    return tuple(_read(FOLDER / f"{name}.txt") for name in ORDER)


def find(kind_id: str) -> dict[str, Any] | None:
    return next((k for k in kinds() if k["id"] == kind_id), None)


# -- from a sentence -------------------------------------------------------------------

_DAY = {"mon": "mon", "tue": "tue", "wed": "wed", "thu": "thu", "fri": "fri", "sat": "sat", "sun": "sun",
        "isnin": "mon", "selasa": "tue", "rabu": "wed", "khamis": "thu", "jumaat": "fri", "sabtu": "sat", "ahad": "sun"}  # fmt: skip
_DAYS = re.compile(r"\b(mon|tue|wed|thu|fri|sat|sun)(?:s|day|days|sday|sdays|nesday|nesdays|rsday|rsdays|urday|urdays)?\b|\b(isnin|selasa|rabu|khamis|jumaat|sabtu|ahad)\b", re.I)
_TIME = re.compile(r"\b(?:at|by|pukul|jam)\s+(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|pagi|petang)?\b|\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)\b", re.I)
_OFTEN = re.compile(r"\b(every|each|daily|weekly|weekday|weekdays|setiap|tiap)\b", re.I)
_ASKS = re.compile(r"^(?:please\s+|can you\s+|could you\s+|i (?:need|want|would like)\s+|we (?:need|want)\s+|(?:a |some)?(?:helper|someone|somebody)\s+(?:who |that |to )?)+", re.I)


def _when(need: str) -> tuple[str, list[str]] | None:
    """A time and days, only when the sentence says it comes back."""
    days = [_DAY[(a or b).lower()] for a, b in _DAYS.findall(need)]
    if not _OFTEN.search(need):
        return None
    if re.search(r"\bweekdays?\b", need, re.I):
        days = ["mon", "tue", "wed", "thu", "fri"]
    clock = _TIME.search(need)
    at = "09:00"
    if clock:
        hour, minute, half = int(clock[1] or clock[4]), int(clock[2] or clock[5] or 0), (clock[3] or clock[6] or "").lower()
        if half in {"pm", "petang"} and hour < 12:
            hour += 12
        if half in {"am", "pagi"} and hour == 12:
            hour = 0
        if hour > 23 or minute > 59:
            return None
        at = f"{hour:02d}:{minute:02d}"
    elif re.search(r"\b(evening|petang|end of (?:the )?day)\b", need, re.I):
        at = "17:30"
    return at, [d for d in bots.DAYS if d in days]


def _fits(need: str) -> dict[str, Any] | None:
    low = need.lower()
    scores = [(sum(len(re.findall(rf"(?<!\w){re.escape(w)}(?!\w)", low)) for w in k["words"]), k) for k in kinds()]
    best = max(s for s, _ in scores)
    return next(k for s, k in scores if s == best) if best else None


def propose(need: Any, taken: Iterable[str] = ()) -> dict[str, Any]:
    """What a new helper could be. The person's sentence stays its job, word for word."""
    text = " ".join(bots._clean(need, "what you need help with", bots.JOB_CHARS).split())
    kind = _fits(text)
    core = _ASKS.sub("", text).strip(" .") or text
    name = kind["name"] if kind else " ".join(re.findall(r"\w[\w'-]*", core)[:3])[: bots.NAME_CHARS].capitalize()
    used, plain, n = {t.strip().lower() for t in taken}, name, 2
    while name.lower() in used:  # two with one name could not be told apart in a list
        name, n = f"{plain} {n}", n + 1
    routines = []
    when = _when(text)
    if when:
        title = re.sub(r"\s+", " ", _TIME.sub("", _DAYS.sub("", _OFTEN.sub("", core)))).strip(" ,.;")
        routines.append({"name": " ".join(title.split()[:5]).capitalize()[:60] or name, "at": when[0], "days": when[1], "instruction": text, "yours": True})
    if kind:
        routines += [{**r, "yours": False} for r in kind["routines"]]
    job = text if text.endswith((".", "!", "?")) else text + "."
    if kind:
        job = f"{job} {kind['job']}"
    return {
        "kind": kind["id"] if kind else "", "name": name, "job": job[: bots.JOB_CHARS], "routines": routines,
        "uses": list(kind["uses"]) if kind else ["records", "figures", "files", "loaded"],
        "why": f"Your sentence fits the ready-made helper {kind['name']}." if kind else "No ready-made helper fits, so this one starts from your own words.",
    }  # fmt: skip


# -- what it may use --------------------------------------------------------------------------


def groups(offered: set[str], denied: set[str]) -> list[dict[str, Any]]:
    """The groups this copy really has, and whether this helper may use each one."""
    out, off = [], refused(denied)
    for key, (label, tools) in USES.items():
        here = [t for t in tools if t in offered]
        if here:
            out.append({"id": key, "label": label, "on": not set(here) <= off})
    return out


def denies(uses: list[str]) -> list[str]:
    """Every tool of every group that is not in ``uses``, also of parts that come later."""
    unknown = set(uses) - set(USES) - {ALWAYS}
    if unknown:
        raise bots.BotError("That is not something a helper can be given.")
    off = [key for key in USES if key not in uses]
    return [*((_OFF if key in off else _ON) + key for key in USES), *sorted(t for key in off for t in USES[key][1])]


def whole(denied: Iterable[str]) -> frozenset[str]:
    """All that is off for a helper, from what was kept when somebody pressed a switch. A group that was off stays off, whatever came into it since.

    A group that is newer than the switches is off too, when anything was off: nobody has said yes to it. A helper whose switches nobody touched has everything, as before.
    """
    kept = frozenset(denied)
    on, off = ({k[len(sign) :] for k in kept if k.startswith(sign)} for sign in (_ON, _OFF))
    if off:
        off |= set(USES) - on
    elif not on:
        off = {k for k, tools in _BEFORE.items() if set(tools) <= kept}
        if off:
            off |= set(USES) - set(_BEFORE) - ({"team"} if "spawn_agent" not in kept else set())
    return kept | {t for k in off & set(USES) for t in USES[k][1]}


def refused(denied: Iterable[str]) -> frozenset[str]:
    """``whole``, and what cannot be without it: who may not bring in helpers plans no job for them either. That holds also when
    nothing else was ever switched off, and there ``whole`` cannot tell the switch from a helper of a helper."""
    off = whole(denied)
    return off | frozenset(USES["team"][1]) if "spawn_agent" in off else off
