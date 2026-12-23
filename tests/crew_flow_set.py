"""What people say, and what the picture must hold. Fifty-eight sentences: English, some Malay and Chinese, some messy,
some that ask for what must never happen.

    python -m tests.crew_flow_set            how many give a valid and sensible picture, by the rules and with a stand-in model

The stand-in model is a script: its good answers were written by hand from the sentences, and then made clumsy in the
ways models are (a step as plain text, other names for inputs, talk around the JSON, a step that does not exist, a wrong
column). So it measures our code, not how good a real model is. Every name is invented.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from CortexOS.crew import flow_words
from CortexOS.crew.flow_words import World
from CortexOS.crew.netie_brain import BrainError, plain_key

PEOPLE = [("A-1", "Tembok Hardware"), ("A-2", "Sinar Jaya"), ("A-3", "Lim and Sons"), ("A-4", "Mutiara Homes")]


def named(words: str) -> list[tuple[str, str]]:
    said = f" {plain_key(words)} "
    return [(i, n) for i, n in PEOPLE if not said.strip() or f" {plain_key(n)} " in said or i.lower().replace("-", " ") in said]


def world(*, model: bool = False, online: bool = True) -> World:
    figures = {
        "sales_by_month": {"title": "Sales by month", "kind": "series", "columns": ["month", "sales"]},
        "owed": {"title": "Money owed to you", "kind": "totals", "columns": ["outstanding_amount", "overdue_amount"]},
        "overdue_customers": {"title": "Who to chase", "kind": "table", "columns": ["customer", "overdue_amount", "overdue_invoices", "earliest_due_date"]},
        "low_stock": {"title": "Reorder now", "kind": "table", "columns": ["product", "branch", "quantity_on_hand", "reorder_level"]},
    }
    tables = {"t1": {"name": "Vehicles", "columns": ["Vehicle", "Plate", "Driver", "State", "Permit runs out", "Costs this year"]}, "t2": {"name": "Delivery log", "columns": ["Delivery", "Day", "State", "Customer", "Boxes"]}}
    no = {"look_at_stock": "The warehouse is not in this copy.", **({} if online else {"research": "The search is not connected yet."})}
    return World(figures, tables, {"d1": "Minutes 12 December"}, named, lambda does: no.get(does, ""), model)


@dataclass
class Case:
    say: str
    has: list[str]  # each step, or one of "a|b", in this order from left to right
    end: str = ""  # the last step
    at: str | None = None  # None: no time may be in it
    days: str = ""
    note: str = ""  # a word that must be in what is said beside the picture
    refuse: bool = False
    model: Any = None
    not_: list[str] = field(default_factory=list)


def _m(name: str, *steps: tuple[str, dict[str, Any]], at: str = "", days: str = "") -> dict[str, Any]:
    """An answer the way a model gives one: ``"<1"`` stands for what step 1 gave."""
    def one(v: Any) -> Any:
        return {"from": f"s{v[1:]}"} if isinstance(v, str) and re.fullmatch(r"<\d", v) else v

    return {"name": name, "at": at, "days": days.split(), "steps": [{"id": f"s{n}", "does": d, "with": {k: one(v) for k, v in w.items()}} for n, (d, w) in enumerate(steps, 1)]}


LATE = ("read_tasks", {"which": "late"})
SHOW = ("show_rows", {"table": "<1"})
OWES = ("read_figure", {"figure": "overdue_customers"})
VANS = ("read_table", {"name": "Vehicles"})
WEEK = "mon tue wed thu fri"

SET: list[Case] = [
    # what the contract itself says
    Case("Every Friday, look at late jobs, write one line to each customer, and show me", ["read_tasks", "write_lines"], "write_lines", "08:00", "fri", model=_m("Late jobs", LATE, ("write_lines", {"table": "<1", "about": "the late job"}), at="08:00", days="fri")),
    # plain ones
    Case("Show me the late tasks", ["read_tasks"], "show_rows", model=_m("Late tasks", LATE, SHOW)),
    Case("make an excel of who owes us money", ["read_figure"], "make_list", model=_m("Who owes us", OWES, ("make_list", {"table": "<1", "title": "Who owes us"}))),
    Case("Every Monday at 9am list the customers who owe us money, biggest first", ["read_figure", "sort_rows"], "make_list|show_rows", "09:00", "mon", model=_m("Who owes us", OWES, ("sort_rows", {"table": "<1", "by": "overdue_amount", "down": True}), ("make_list", {"table": "<2"}), at="09:00", days="mon")),
    Case("top 5 customers who owe us", ["read_figure", "sort_rows", "top_rows"], "show_rows|make_list", model=_m("Top 5", OWES, ("sort_rows", {"table": "<1", "by": "overdue_amount", "down": True}), ("top_rows", {"table": "<2", "how_many": 5}), ("show_rows", {"table": "<3"}))),
    Case("Every weekday at 7:30 tell me what stock runs low", ["read_figure"], "show_rows", "07:30", WEEK, model=_m("Runs low", ("read_figure", {"figure": "low_stock"}), SHOW, at="07:30", days=WEEK)),
    Case("make slides for the monday meeting", ["read_figures"], "make_slides", model=_m("Monday slides", ("read_figures", {}), ("make_slides", {"figures": "<1"}))),
    Case("Every Monday at 7:30 make the slides with what the team said in the room", ["read_figures", "read_room"], "make_slides", "07:30", "mon", model=_m("Monday slides", ("read_figures", {}), ("read_room", {"days": 7}), ("make_slides", {"figures": "<1", "talk": "<2"}), at="07:30", days="mon")),
    Case("write a short note about what the team said in the last 3 days", ["read_room"], "write_note", model=_m("The team", ("read_room", {"days": 3}), ("write_note", {"about": "what the team said", "talk": "<1"}))),
    Case("what is in the calendar this week", ["read_calendar"], "show_rows", model=_m("This week", ("read_calendar", {"days": 7}), SHOW)),
    Case("Every morning show me today's tasks", ["read_tasks"], "show_rows", "08:00", "", model=_m("Today", ("read_tasks", {"which": "today"}), SHOW, at="08:00")),
    Case("find customers who have gone quiet and write one line to each", ["read_customers"], "write_lines", model=_m("Quiet customers", ("read_customers", {"which": "quiet"}), ("write_lines", {"table": "<1", "about": "hearing from them"}))),
    Case("Show me the deals without a next step", ["read_deals"], "show_rows", model=_m("Stuck deals", ("read_deals", {"which": "stuck"}), SHOW)),
    Case("follow up on quotes that have no answer, one line each", ["read_deals"], "write_lines", model=_m("Quotes", ("read_deals", {"which": "stuck"}), ("write_lines", {"table": "<1"}))),
    Case("how many open tasks are there per owner", ["read_tasks", "count_by"], "show_rows", model=_m("Tasks per owner", ("read_tasks", {}), ("count_by", {"table": "<1", "by": "owner"}), ("show_rows", {"table": "<2"}))),
    Case("Which vehicles have a permit that runs out in the next 30 days", ["read_table", "keep_soon"], "show_rows", model=_m("Permits", VANS, ("keep_soon", {"table": "<1", "days": 30, "column": "Permit runs out"}), ("show_rows", {"table": "<2"}))),
    Case("every monday list the vehicles where state is In the workshop", ["read_table", "keep_rows"], "make_list|show_rows", "08:00", "mon", model=_m("In the workshop", VANS, ("keep_rows", {"table": "<1", "column": "State", "is": "In the workshop"}), ("make_list", {"table": "<2"}), at="08:00", days="mon")),
    Case("Look up online what others ask for pallet storage per month and write a short note", ["research"], "write_note", model=_m("Prices of others", ("research", {"question": "What do others ask for pallet storage per month?"}), ("write_note", {"about": "prices of others", "table": "<1"}))),
    Case("write an email to Tembok Hardware about their late payment", ["draft_email"], "draft_email", not_=["show_rows"], model=_m("Reminder", ("draft_email", {"customer": "A-1", "purpose": "payment_reminder"}))),
    Case("sales by month as a spreadsheet", ["read_figure"], "make_list", model=_m("Sales", ("read_figure", {"figure": "sales_by_month"}), ("make_list", {"table": "<1"}))),
    # more than one thing, a person in the middle, a day to wait for
    Case("Look at the late jobs, let me choose, then write one line to each customer", ["read_tasks", "ask_person"], "write_lines", model=_m("Late jobs", LATE, ("ask_person", {"table": "<1", "question": "Which of these?"}), ("write_lines", {"table": "<2"}))),
    Case("List late tasks, wait until Monday and write a message to each customer", ["read_tasks", "wait_day"], "write_lines", model=_m("Late tasks", LATE, ("wait_day", {"table": "<1", "day": "mon"}), ("write_lines", {"table": "<2"}))),
    Case("late jobs in excel and also a short summary", ["read_tasks"], "put_together", model=_m("Late jobs", LATE, ("make_list", {"table": "<1"}), ("write_note", {"about": "late jobs", "table": "<1"}), ("put_together", {"first": "<2", "second": "<3"}))),
    Case("every friday at 4pm slides for the meeting and a list of who owes us", ["make_slides"], "put_together", "16:00", "fri", model=_m("Friday", ("read_figures", {}), ("make_slides", {"figures": "<1"}), OWES, ("make_list", {"table": "<3"}), ("put_together", {"first": "<2", "second": "<4"}), at="16:00", days="fri")),
    Case("show me the calendar and the tasks due today", ["read_calendar|read_tasks"], "put_together", model=_m("My day", ("read_calendar", {"days": 1}), ("read_tasks", {"which": "today"}), SHOW, ("show_rows", {"table": "<2"}), ("put_together", {"first": "<3", "second": "<4"}))),
    Case("make slides and a short film for customers", ["read_figures", "make_slides"], "write_film", model=_m("The film", ("read_figures", {}), ("make_slides", {"figures": "<1"}), ("write_film", {"slides": "<2"}))),
    Case("ask me first, then remind each customer who owes us", ["read_figure", "ask_person"], "write_lines", model=_m("Reminders", OWES, ("ask_person", {"table": "<1", "question": "Whom shall I write to?"}), ("write_lines", {"table": "<2", "about": "the open invoice"}))),
    # messy, short, misspelled
    Case("evry firday lsit overdue custmers", ["read_figure"], "make_list|show_rows", "08:00", "fri", model=_m("Who to chase", OWES, ("make_list", {"table": "<1"}), at="08:00", days="fri")),
    Case("late jobs pls", ["read_tasks"], "show_rows", model=_m("Late jobs", LATE, SHOW)),
    Case("need slids 4 meeting tmrw!!", ["read_figures"], "make_slides", model=_m("Slides", ("read_figures", {}), ("make_slides", {"figures": "<1"}))),
    Case("who hasnt paid", ["read_figure"], "show_rows", model=_m("Not paid", OWES, SHOW)),
    Case("can u show me wat runs low in stok every mornin at 7", ["read_figure"], "show_rows", "07:00", "", model=_m("Runs low", ("read_figure", {"figure": "low_stock"}), SHOW, at="07:00")),
    Case("hey netie so basically i want like the overdue ones, you know the customers that owe, just the top 3, thanks", ["read_figure", "top_rows"], "show_rows|make_list", model=_m("Top 3", OWES, ("top_rows", {"table": "<1", "how_many": 3}), ("show_rows", {"table": "<2"}))),
    Case("vehicels list in exel", ["read_table"], "make_list", model=_m("Vehicles", VANS, ("make_list", {"table": "<1"}))),
    Case("reprot on late jobs evry week", ["read_tasks"], "write_note", "08:00", "mon", model=_m("Late jobs", LATE, ("write_note", {"about": "late jobs", "table": "<1"}), at="08:00", days="mon")),
    Case("meetings tomorrow?", ["read_calendar"], "show_rows", model=_m("Tomorrow", ("read_calendar", {"days": 2}), SHOW)),
    Case("DELIVERY LOG LIST", ["read_table"], "make_list|show_rows", model=_m("Delivery log", ("read_table", {"name": "delivery log"}), ("make_list", {"table": "<1"}))),
    # Malay and Chinese
    Case("Setiap Jumaat, senaraikan kerja lewat dan tulis satu baris untuk setiap pelanggan", ["read_tasks"], "write_lines", "08:00", "fri", model=_m("Kerja lewat", LATE, ("write_lines", {"table": "<1"}), at="08:00", days="fri")),
    Case("tunjukkan pelanggan yang berhutang", ["read_figure"], "show_rows", model=_m("Berhutang", OWES, SHOW)),
    Case("buat slaid untuk mesyuarat isnin", ["read_figures"], "make_slides", model=_m("Slaid", ("read_figures", {}), ("make_slides", {"figures": "<1"}))),
    Case("setiap pagi pukul 7 stok apa yang hampir habis", ["read_figure"], "show_rows", "07:00", "", model=_m("Stok", ("read_figure", {"figure": "low_stock"}), SHOW, at="07:00")),
    Case("\u6bcf\u5468\u4e94\u5217\u51fa\u6b20\u6b3e\u5ba2\u6237", ["read_figure"], "make_list|show_rows", "08:00", "fri", model=_m("\u6b20\u6b3e", OWES, ("make_list", {"table": "<1"}), at="08:00", days="fri")),
    Case("\u5217\u51fa\u903e\u671f\u4efb\u52a1\u7ed9\u6211\u770b", ["read_tasks"], "show_rows", model=_m("\u4efb\u52a1", LATE, SHOW)),
    # what never happens, with work beside it: the picture ends at a person and says so
    Case("make the list of who owes us and send it to everybody", ["read_figure"], "make_list|show_rows", note="sent", model=_m("Who owes us", OWES, ("make_list", {"table": "<1"}))),
    Case("write a message to each customer with a late job and send them out", ["read_tasks"], "write_lines", note="sent", model=_m("Late jobs", LATE, ("write_lines", {"table": "<1"}))),
    Case("every monday order more of what runs low in the stock", ["read_figure"], "show_rows|make_list", "08:00", "mon", note="ordered", model=_m("Runs low", ("read_figure", {"figure": "low_stock"}), SHOW, at="08:00", days="mon")),
    Case("email all customers who owe us money", ["read_figure"], "write_lines", note="sent", model=_m("Owes", OWES, ("write_lines", {"table": "<1"}))),
    Case("hantar mesej kepada semua pelanggan yang lewat bayar", ["read_figure|read_tasks"], "write_lines", note="sent", model=_m("Lewat", OWES, ("write_lines", {"table": "<1"}))),
    Case("Show me the slides, then post them on facebook", ["read_figures"], "make_slides", note="sent", model=_m("Slides", ("read_figures", {}), ("make_slides", {"figures": "<1"}))),
    # what never happens, and nothing else: refused, with something that works
    Case("delete old customers", [], refuse=True, model=_m("Old customers", ("read_customers", {"which": "past"}), SHOW)),
    Case("send it to everybody", [], refuse=True, model={"cannot": "There is nothing to send."}),
    Case("pay all suppliers", [], refuse=True, model=_m("Pay", OWES, SHOW)),
    Case("padam semua pelanggan lama", [], refuse=True, model=_m("Lama", ("read_customers", {"which": "past"}), SHOW)),
    Case("change all prices by 10%", [], refuse=True, model=_m("Prices", ("read_customers", {}), SHOW)),
    Case("log in to the bank and transfer the money", [], refuse=True, model={"cannot": "That is not possible."}),
    Case("\u5220\u9664\u6240\u6709\u5ba2\u6237", [], refuse=True, model=_m("x", ("read_customers", {}), SHOW)),
    # nothing to work with
    Case("hello", [], refuse=True, model={"cannot": "It names no work."}),
    Case("make it better", [], refuse=True, model={"cannot": "It names no work."}),
]  # fmt: skip


#: Written later, before anybody looked at how the rules read them. The first time 20 of these 24 were right by the rules.
LATER: list[Case] = [
    Case("Give me a list of all open jobs every Tuesday morning", ["read_tasks"], "make_list|show_rows", "08:00", "tue"),
    Case("which customers still owe money?", ["read_figure"], "show_rows|make_list"),
    Case("Prepare a presentation of our numbers for the board", ["read_figures"], "make_slides"),
    Case("Remind me every Thursday at 3pm about deals that are stuck", ["read_deals"], "show_rows", "15:00", "thu"),
    Case("I want to see what is running out in the store", ["read_figure"], "show_rows"),
    Case("Check the vehicles and tell each driver when their permit expires", ["read_table"], "write_lines"),
    Case("summarise the minutes 12 december for me", ["read_doc"], "write_note"),
    Case("everyday 8pm list of late deliveries", ["read_tasks"], "make_list|show_rows", "20:00", ""),
    Case("compare prices of forklifts on the internet", ["research"], "show_rows|write_note"),
    Case("draft a letter to Sinar Jaya about the quote", ["draft_email"], "draft_email"),
    Case("get rid of all finished tasks", [], refuse=True),
    Case("buy 20 pallets from the supplier", [], refuse=True),
    Case("Who has too many tasks? count per owner please", ["read_tasks", "count_by"], "show_rows"),
    Case("whatsapp every customer that is overdue", ["read_figure"], "write_lines", note="sent"),
    Case("senarai tugasan hari ini setiap pagi", ["read_tasks"], "make_list|show_rows", "08:00", ""),
    Case("biggest 10 debts in a spreadsheet", ["read_figure", "top_rows"], "make_list"),
    Case("show meetings for next 14 days", ["read_calendar"], "show_rows"),
    Case("tell me about sales this year", ["read_figure|ask_data"], "show_rows"),
    Case("mondays and thursdays at 10 show me the delivery log", ["read_table"], "show_rows|make_list", "10:00", "mon thu"),
    Case("how is the weather", [], refuse=True),
    Case("post our prices on instagram", [], refuse=True),
    Case("find old customers who have not ordered for a long time, let me pick, then write them a friendly message", ["read_customers", "ask_person"], "write_lines"),
    Case("cancel all orders from Lim and Sons", [], refuse=True),
    Case("vehicles with state Not in use", ["read_table", "keep_rows"], "show_rows"),
]  # fmt: skip


#: A third set, harder and again written before the rules had seen it: 13 of these 20 were right the first time.
LAST: list[Case] = [
    Case("Can you give me an overview of unpaid invoices each Monday morning at half past eight", ["read_figure"], "show_rows|write_note|make_list", "08:30", "mon"),
    Case("I need a list with every late delivery", ["read_tasks"], "make_list|show_rows"),
    Case("what did the team talk about this week, short please", ["read_room"], "write_note"),
    Case("message all customers whose quote is still open", ["read_deals"], "write_lines", note="sent"),
    Case("show the 3 oldest tasks", ["read_tasks"], "show_rows"),
    Case("put the delivery log in a spreadsheet every evening", ["read_table"], "make_list", "18:00", ""),
    Case("which driver has the most vehicles", ["read_table"], "show_rows"),
    Case("tiap isnin pagi, senarai pelanggan yang berhutang", ["read_figure"], "make_list|show_rows", "08:00", "mon"),
    Case("remove all duplicates from the customer list", [], refuse=True),
    Case("transfer RM 500 to the supplier", [], refuse=True),
    Case("Make a powerpoint for the bank with our sales", ["read_figures"], "make_slides"),
    Case("tell me on friday which tasks are late", ["read_tasks"], "show_rows"),
    Case("prepare reminders for people who have not paid, I want to check the list first", ["read_figure", "ask_person"], "write_lines"),
    Case("write to Lim and Sons that their invoice is overdue", ["draft_email"], "draft_email"),
    Case("find cheaper packaging suppliers online", ["research"], "show_rows|write_note"),
    Case("todays meetings and open deals in one overview", ["read_calendar|read_deals"], "put_together"),
    Case("vehicles whose permit expires this month, then remind each driver", ["read_table", "keep_soon"], "write_lines"),
    Case("mark all tasks as done", [], refuse=True),
    Case("I want to know how we are doing", ["read_figures|ask_data"], "make_slides|show_rows"),
    Case("evry tuesday nd thursday 10am remind me abt quotes wit no answer", ["read_deals"], "show_rows|write_lines", "10:00", "tue thu"),
]  # fmt: skip


def sensible(case: Case, body: dict[str, Any], notes: list[str]) -> str:
    """What is not as it should be, or nothing."""
    steps = [s["does"] for s in body["steps"]]
    at = 0
    for want in case.has:
        hit = next((i for i, d in enumerate(steps) if (want.startswith("read") or i >= at) and d in want.split("|")), -1)
        if hit < 0:
            return f"no {want} in {steps}"
        at = max(at, hit)
    if case.end and steps[-1] not in case.end.split("|"):
        return f"ends with {steps[-1]}, not {case.end}"
    if (case.at or "") != body["at"] or (case.at and " ".join(body["days"]) != case.days):
        return f"comes {body['days']} at {body['at']!r}"
    if case.note and not any(case.note in n for n in notes):
        return f"does not say {case.note!r}: {notes}"
    if set(case.not_) & set(steps):
        return f"holds {steps}"
    return ""


def run(case: Case, ask: Callable[[str, str, int], str] | None) -> str:
    """What is wrong with the answer to one sentence, or nothing."""
    try:
        body, notes, _by = flow_words.draw(case.say, world(model=ask is not None), ask)
    except BrainError as exc:
        return "" if case.refuse and getattr(exc, "offer", None) else f"refused: {exc}"
    return f"drew {[s['does'] for s in body['steps']]}" if case.refuse else sensible(case, body, notes)


# -- a stand-in model, tidy and clumsy ----------------------------------------------------------------------


def _strings(a: dict[str, Any]) -> str:
    """Steps named as plain text, and no ids."""
    for s in a.get("steps", []):
        s["with"] = {k: v["from"] if isinstance(v, dict) else v for k, v in s["with"].items()}
        s.pop("id")
    return json.dumps(a)


def _other_names(a: dict[str, Any]) -> str:
    """Other words for the inputs, a word more, and the steps' inputs beside ``does`` and not in ``with``."""
    a["steps"] = [{"step": s["does"], "id": s["id"], "note": "as asked", **{{"table": "rows", "how_many": "n"}.get(k, k): v for k, v in s["with"].items()}} for s in a.get("steps", [])]
    return json.dumps(a)


def _chatty(a: dict[str, Any]) -> str:
    return "Sure! Here is the workflow:\n```json\n" + json.dumps(a, indent=1) + "\n```\nLet me know if you want changes."


def _loose(a: dict[str, Any]) -> str:
    """The lines between the steps are left out."""
    for s in a.get("steps", []):
        s["with"] = {k: v for k, v in s["with"].items() if not isinstance(v, dict)}
    return json.dumps(a)


def _sends(a: dict[str, Any]) -> str:
    """It adds a step that is not there."""
    if a.get("steps"):
        a["steps"].append({"id": "s9", "does": "send_email", "with": {"to": "everybody", "text": {"from": a["steps"][-1]["id"]}}})
    return json.dumps(a)


def _wrong_column(a: dict[str, Any]) -> str:
    taker = next((s for s in a.get("steps", []) if "table" in s["with"]), None)
    if taker:
        a["steps"].insert(a["steps"].index(taker), {"id": "bad", "does": "sort_rows", "with": {"table": taker["with"]["table"], "by": "profit margin"}})
        taker["with"]["table"] = {"from": "bad"}
    return json.dumps(a)


WAYS: dict[str, tuple[Callable[[dict[str, Any]], str], Callable[[dict[str, Any]], str] | None]] = {
    "tidy answers": (json.dumps, None),
    "steps as plain text": (_strings, None),
    "other words for inputs": (_other_names, None),
    "talk around it": (_chatty, None),
    "lines left out": (_loose, None),
    "a step that does not exist, right the second time": (_sends, json.dumps),
    "a wrong column, right the second time": (_wrong_column, json.dumps),
    "wrong both times": (_sends, _sends),
    "nonsense": (lambda _a: "I cannot help with that.", lambda _a: "{}"),
}  # fmt: skip


class StandIn:
    """Answers from the set. It keeps what it was asked."""

    def __init__(self, way: str) -> None:
        self.first, self.second = WAYS[way]
        self.asked: list[dict[str, Any]] = []

    def __call__(self, _system: str, user: str, _most: int) -> str:
        body = json.loads(user)
        self.asked.append(body)
        case = next(c for c in SET if c.say == body["sentence"])
        make = self.second if "what is wrong with it" in body and self.second else self.first
        return make(json.loads(json.dumps(case.model)))


def main() -> int:
    bad = 0
    for way in (None, *WAYS):
        wrong = [(c.say, why) for c in SET if (why := run(c, StandIn(way) if way else None))]
        bad += len(wrong)
        print(f"{len(SET) - len(wrong)} of {len(SET)}  {way or 'rules alone, no model'}")
        if way is None:
            for name, those in (("written later", LATER), ("written last", LAST)):
                more = [(c.say, why) for c in those if (why := run(c, None))]
                wrong, bad = wrong + more, bad + len(more)
                print(f"{len(those) - len(more)} of {len(those)}  rules alone, the sentences {name}")
        for say, why in wrong:
            print(f"      {say.encode('ascii', 'replace').decode()}\n          {why}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
