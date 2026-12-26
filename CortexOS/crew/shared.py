"""Who sees what a helper's tool leaves behind, and the question before private work goes to the company.

``SEEN_BY`` is the one table, and every tool a helper can be offered is in it (a test goes through them all):

- ``THREAD``: it only reads, or what it makes stays with the thread it was made in.
- ``COMPANY``: others in the company see it: a record, a task, a doc, a mail draft, a job, an offer on a card.

With sign-in on, a ``COMPANY`` tool called in somebody's private thread does nothing yet. It leaves a question for
that person which shows everything that would go out, and only their own press puts it there. What was shown is what
is done: the call is written down once and nothing can change it. A tool that is not in the table counts as
``COMPANY``, so a new one is asked about before anybody has thought about it. Two tools make things for the thread and
can also change what the company has: for those ``seen_by`` looks at what is changed.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from CortexOS.crew import bots, company, netie_loop, outputs, questions, signin, trail
from CortexOS.crew.netie_brain import COMPANY_ROOM, HERE
from CortexOS.crew.outputs_figures import OutputError

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

THREAD, COMPANY = "thread", "company"
SEEN_BY: dict[str, str] = {
    # reads
    **dict.fromkeys(
        "business_figures ask_business forecast find_records read_customer my_tasks plan_read gathered_data search_gathered_text read_services_again "
        "calendar_read calendar_free table_list table_read stock_find stock_read machines_look web_search web_read web_collect research skill_use skill_find skill_check make_film film_state past_find past_read doc_find doc_read mail_find mail_read where_is table_calc web_fetch recall".split(),
        THREAD,
    ),
    # the talk and the work inside one thread: its helpers, its own folder, its questions
    **dict.fromkeys(
        "spawn_agent send_to_agent ask_agent broadcast wait_for_replies stop_agent kill_agent rename_agent set_agent_mode finish ask_person ws_ls ws_glob ws_read ws_write ws_edit".split(),
        THREAD,
    ),
    # files and cards that carry their owner: made in a private thread, they are that person's alone
    **dict.fromkeys("make_deck make_workbook draft_email prepare_draft netie_remember netie_recall app_make app_state flow_make flow_state computer_see computer_do computer_run computer_files".split(), THREAD),
    # a plan made in a private thread is a private job, and so is all that comes of it
    **dict.fromkeys("plan_job job_state".split(), THREAD),
    # the company's
    **dict.fromkeys("save_record add_task plan_propose doc_new doc_suggest calendar_suggest table_suggest stock_suggest skill_suggest mail_draft start_campaign make_video propose_workflow remember forget".split(), COMPANY),
}

ASKED = "ASKED:"
YES, NO = "1", "2"
_FILE = re.compile(r"(?:/crew/outputs/files/)?\b([0-9a-f]{32})\b")
_ID = re.compile(r"[ADJTN]-\d+", re.I)
_DRAWN = re.compile(r"[0-9a-f]{12}")  # a page or a piece of work
_KIND = {"A": "accounts", "D": "deals", "J": "projects", "T": "tasks"}
_LABELS = {
    "to": "To", "body": "Words", "md": "Words", "text": "Words", "detail": "Details", "account_id": "Customer", "customer": "Customer", "project_id": "Project", "deal_id": "Deal", "due_on": "Due",
    "why": "Why", "adds": "New tasks", "id": "Number", "file_id": "From the file", "at": "Time", "blocked_by": "Waits for", "account": "Customer", "thread": "Answer to", "flow": "Work",
}  # fmt: skip

_crew: CrewApp | None = None


def configure(crew: CrewApp) -> None:
    global _crew
    _crew = crew


def seen_by(tool: str, args: Mapping[str, Any] | None = None) -> str:
    """With ``args``: a page or a piece of work that the company has already is the company's, also when a private thread changes it."""
    if args and args.get("id") and tool == "app_make":
        from CortexOS.crew import apps

        return COMPANY if apps.of_company(args["id"]) else THREAD
    if args and args.get("flow") and tool == "flow_make":
        from CortexOS.crew import flow_make

        return COMPANY if flow_make.of_company(args["flow"]) else THREAD
    return SEEN_BY.get(tool, COMPANY)


def owner_here() -> str:
    """Whose private thread this job works in. Empty in the company room, in a helper's own chat, and with sign-in off."""
    if not signin.enabled():
        return ""
    space = HERE.get()
    if space and _crew is not None and getattr(_crew, "store", None) is not None:
        room = bots.BotStore(_crew.store).room_of(space)
        return "" if room == COMPANY_ROOM else room
    return netie_loop.owner_here()


# -- what the person sees before the press -------------------------------------------------


def _title(kind: str, rid: str) -> str:
    try:
        row = company.live.get(kind, rid)
        return str(row.get("name") or row.get("title") or "")
    except (company.CompanyError, sqlite3.Error):
        return ""


def _named(key: str, value: str) -> tuple[str, str]:
    """An id as a person knows it, and the way to look at it."""
    text = value.strip()
    if key == "thread" and text:
        from CortexOS.crew import mail

        try:
            row = mail.current()._thread(text)
            return f"{row['subject']} ({row['who']})", f"#/mail/{row['id']}?in=all"
        except (mail.MailError, sqlite3.Error):
            return text, ""
    if key in {"id", "flow"} and _DRAWN.fullmatch(text.rsplit("/", 1)[-1]):
        from CortexOS.crew import apps, flow_make

        text = text.rsplit("/", 1)[-1]
        name = flow_make.name_of(text) if key == "flow" else apps.name_of(text)
        return (name, f"#/{'flows' if key == 'flow' else 'apps'}/{text}") if name else (value, "")
    if key == "doc" and text:
        from CortexOS.crew import docs_store
        from CortexOS.crew.docs_text import DocError

        try:
            return docs_store.current().get(text)["title"] or docs_store.UNTITLED, f"#/docs/{text}"
        except (DocError, sqlite3.Error):
            return text, ""
    if found := _FILE.fullmatch(text):
        try:
            row = outputs.live.file(found[1])
            return str(row["name"]), str(row["url"])
        except OutputError:
            return text, ""
    if _ID.fullmatch(text) and text[0].upper() in _KIND:
        name = _title(_KIND[text[0].upper()], text.upper())
        return (f"{name} ({text.upper()})" if name else text), ""
    return value, ""


def _plain(key: str, value: Any) -> str:
    """One value as text, with nothing left out."""
    if isinstance(value, Mapping):
        return "; ".join(f"{_label(k)}: {_plain(k, v)}" for k, v in value.items())
    if isinstance(value, list | tuple):
        return "\n".join(_plain(key, v) for v in value) if any(isinstance(v, Mapping) for v in value) else ", ".join(_plain(key, v) for v in value)
    if isinstance(value, bool):
        return "yes" if value else "no"
    return company.SINGULAR.get(str(value), str(value)) if key == "kind" else _named(key, str(value))[0]


def _label(key: str) -> str:
    return _LABELS.get(str(key)) or str(key).replace("_", " ").strip().capitalize()


def shows(args: Mapping[str, Any]) -> list[dict[str, str]]:
    """Every word that would go out, one line for each thing the helper gave."""
    out = []
    for key, value in args.items():
        if value in (None, "", [], {}):
            continue
        if isinstance(value, Mapping):
            out += [{"label": _label(k), "text": _plain(k, v), "url": ""} for k, v in value.items() if v not in (None, "")]
        elif key == "files" and isinstance(value, list):
            out += [{"label": "File", "text": _named(key, str(v))[0], "url": _named(key, str(v))[1]} for v in value]
        else:
            out.append({"label": _label(key), "text": _plain(key, value), "url": _named(key, value)[1] if isinstance(value, str) else ""})
    return out


def what(tool: str, args: Mapping[str, Any]) -> str:
    """What it is, in a few words of ours. A name from the record may stand in it, never a sentence of the helper."""
    if tool == "save_record":
        kind = str(args.get("kind") or "")
        one = company.SINGULAR.get(kind, "record")
        if not args.get("id"):
            return f"a new {one}"
        name = _title(kind, str(args["id"])) if kind in company.KINDS else ""
        return f"a change to the {one} {name or args['id']}"[:120]
    if tool == "make_video":
        return "a video of slides"
    return {
        "add_task": "a new task", "plan_propose": "a proposal for the plan", "doc_new": "a new doc", "doc_suggest": "a suggestion in a doc", "calendar_suggest": "a suggestion for the calendar", "table_suggest": "suggested changes to a table", "stock_suggest": "a suggestion for the warehouse", "app_make": "a change to a page of the company", "flow_make": "a change to work that the company keeps", "skill_suggest": "a suggested change to a skill", "mail_draft": "a mail draft",
        "start_campaign": "a campaign, with its slides, video and mail draft", "propose_workflow": "work that Netie offers to take over",
    }.get(tool, "what " + tool.replace("_", " ") + " makes")  # fmt: skip


# -- asking, and doing it after the press ------------------------------------------------------


def hold(tool: str, args: Mapping[str, Any], who: str) -> str:
    """Do nothing yet: ask the person whose thread this is, and show them all of it."""
    space = HERE.get()
    if not space or _crew is None or getattr(_crew, "store", None) is None:
        return "DENIED: everybody in the company would see this, and this is a private thread. Give the person the text here."
    given = {k: v for k, v in args.items() if v is not None}
    owner = owner_here()
    if tool == "mail_draft":  # what would be refused anyway is not worth a person's press
        from CortexOS.crew import mail

        with outputs.given_by(owner):
            if problem := mail.draft_problem(given, who):
                return f"DENIED: {problem}"
    title = str((_crew.store.get_space(space) or {}).get("title") or "")
    by = "Netie" if who in {"", title} else who
    thing = what(tool, given)
    try:
        row = questions.store_for(_crew.settings.data_dir).share(space, by, thing, shows(given), {"tool": tool, "args": given, "who": by}, after_seq=_crew.store.max_seq(space))
    except questions.QuestionError as exc:
        return f"DENIED: {exc}."
    _ring(space, row["id"])
    return (
        f"{ASKED} everybody in the company would see {thing}, and this is a private thread, so nothing was put there yet. The person sees all of it and decides with one press. "
        "Do not say that it is done. Finish what does not depend on it, then one short line. What they pressed comes as their next message."
    )


def _ring(space: str, question_id: str) -> None:
    aio = netie_loop.event_loop()
    if aio is not None and _crew is not None:
        aio.call_soon_threadsafe(_crew.bus.emit, space, "question", {"id": question_id})


def act(held: Mapping[str, Any], space: str, owner: str, run: Callable[[str, dict[str, Any], str], str]) -> str:
    """The person pressed yes on exactly this. It is the company's from here on, so nothing of it is marked as private."""
    here = HERE.set(space)
    try:
        with outputs.given_by(owner), outputs.private(""), trail.in_room(space):
            # The question showed every word that goes out. The name of the helper was not among them, so it stays here.
            return run(str(held["tool"]), dict(held["args"]), "Netie")
    finally:
        HERE.reset(here)
