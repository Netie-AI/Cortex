"""HTTP routes for the calendar, and the page behind a booking link. Customer mode only.

``/crew/calendar`` is for people who work here. ``/book/<link>`` is for anybody who has the link: it has no script and no
session, it shows which times are free and never why another one is not, and it says the same "closed" to a link that was
switched off, one that was replaced and one that never was.
"""

from __future__ import annotations

import html
import logging
import re
import secrets
import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from CortexOS.crew import (
    bots,
    calendar_store,
    care_faults,
    company,
    docs_forms,
    outputs,
    plan_book,
    signin,
)
from CortexOS.crew.activity_routes import customer_gate, json_object
from CortexOS.crew.calendar_store import CalendarError, as_day, to_wall, zone
from CortexOS.crew.docs_text import DocError
from CortexOS.crew.netie_brain import Person
from CortexOS.crew.netie_routes import person

if TYPE_CHECKING:
    from CortexOS.crew.server import CrewApp

log = logging.getLogger(__name__)

OWNER = "owner"
MAX_MARKS = 1500
ICS = "text/calendar; charset=utf-8"
prepare, put = calendar_store.prepare, calendar_store.put


@contextmanager
def _plain_errors() -> Iterator[None]:
    try:
        yield
    except (CalendarError, DocError) as exc:
        raise HTTPException(exc.code, str(exc)) from exc
    except company.CompanyError as exc:
        raise HTTPException(exc.code, str(exc)) from exc


async def _bytes(request: Request, most: int, why: str) -> bytes:
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > most:
            raise HTTPException(413, why)
    return bytes(raw)


# -- dates that live elsewhere, shown and never copied


def marks(first: date, last: date) -> list[dict[str, Any]]:
    """Tasks with a due date, dates of the plan and days off. Each says where it lives."""
    lo, hi, out = first.isoformat(), last.isoformat(), []
    store = company.default_store()
    due: dict[str, str] = {}
    for t in store.open_tasks():
        if t["due_on"]:
            due[t["id"]] = t["due_on"]
            if lo <= t["due_on"] <= hi:
                out.append({"kind": "task", "id": t["id"], "day": t["due_on"], "title": t["title"], "go": f"tasks?q={t['id']}"})
    try:
        book = plan_book.PlanBook(store)
        for p in book.view()["tasks"]:
            if p["guessed"] or p["progress"] == 100 or not lo <= p["finish"] <= hi or due.get(p["id"]) == p["finish"]:
                continue
            what = "milestone" if p["milestone"] else "plan"
            out.append({"kind": what, "id": p["id"], "day": p["finish"], "title": p["name"], "go": "plan?" + urlencode({"project": p["project_id"] or "", "task": p["id"]})})
        out += [{"kind": "off", "id": h["on"], "day": h["on"], "title": h.get("name") or "Day off", "go": "plan"} for h in book.calendar_rows()["holidays"] if lo <= h["on"] <= hi]
    except (company.CompanyError, sqlite3.Error, ValueError, KeyError):  # the calendar is there also when the plan cannot be worked out
        log.exception("calendar: the plan's dates could not be read")
    return sorted(out, key=lambda m: (m["day"], m["kind"] != "off", m["kind"], m["title"]))[:MAX_MARKS]


def customers_and_more(q: str) -> list[dict[str, str]]:
    """What an event can be about: customers first, then open deals and tasks."""
    store, out = company.default_store(), []
    for kind, many in (("accounts", 8), ("deals", 5), ("tasks", 5)):
        for r in store.find(kind, q=q[:200], limit=many)["items"]:
            out.append({"about": f"{kind}/{r['id']}", "name": r.get("name") or r.get("title") or "", "kind": calendar_store.ABOUT[kind]})
    return out


def build_calendar_router(crew: CrewApp, *, people: Callable[[], list[Mapping[str, Any]]] | None = None) -> APIRouter:
    """``people`` gives who is signed up, as ``{id, name}``. Without it they are read from the sign-in part."""
    data_dir = Path(crew.settings.data_dir)
    calendar_store.configure(data_dir)
    here = calendar_store.current
    look = docs_forms.look_of(crew.settings.ui_dir) if hasattr(crew.settings, "ui_dir") else ""
    kept: dict[str, signin.SigninStore] = {}

    def colleagues() -> list[dict[str, str]]:
        me = person()
        if people is not None:
            found = people()
        elif signin.enabled():
            found = (kept.get("store") or kept.setdefault("store", signin.SigninStore(data_dir))).people()
        else:
            found = [{"id": me.id, "name": me.name}]
        return [{"id": str(p["id"]), "name": str(p["name"])} for p in found]

    whole = APIRouter()
    router = APIRouter(prefix="/crew/calendar", dependencies=[Depends(customer_gate)])

    def me() -> Person:
        return person()

    def member() -> Person:
        who = person()
        if who.role == calendar_store.VIEWER:
            raise HTTPException(403, "You can read here but not change anything. Ask an owner if you need to.")
        return who

    def owner() -> Person:
        who = person()
        if who.role != OWNER:
            raise HTTPException(403, "Only an owner can do this.")
        return who

    # -- looking

    @router.get("")
    @router.get("/", include_in_schema=False)
    def calendar(first: str, last: str, tz: str = "", q: str = "", dates: bool = True, who: Person = Depends(me)) -> dict[str, Any]:
        """Everything from one day to another on one clock, with the dates of tasks and of the plan."""
        with _plain_errors():
            store = here()
            name = tz or store.home
            a, b = as_day(first, "'first'"), as_day(last, "'last'")
            got = store.between(a, b, name, who.id, q=q[:200])
            return {**got, "zone": name, "now": to_wall(store.now(), zone(name)).isoformat(timespec="seconds"), "marks": marks(a, b) if dates and not q else []}

    @router.get("/state")
    def state(_: Person = Depends(me)) -> dict[str, Any]:
        return here().state()

    @router.get("/days")
    def days(first: str, last: str, tz: str = "", _: Person = Depends(me)) -> dict[str, Any]:
        """``more``: there was so much that some repeating events are not counted."""
        with _plain_errors():
            count, more = here().count_days(as_day(first), as_day(last), tz or here().home)
            return {"days": count, "more": more}

    @router.get("/next")
    def next_one(after: str, tz: str = "", _: Person = Depends(me)) -> dict[str, str]:
        with _plain_errors():
            return {"day": here().next_after(as_day(after), tz or here().home)}

    @router.get("/start")
    def start(tz: str = "", who: Person = Depends(me)) -> dict[str, Any]:
        """What the page needs once. A clock it kept that is no zone any more is the company's again."""
        store = here()
        try:
            name = tz if tz and zone(tz) else store.home
        except CalendarError:
            name = store.home
        return {"settings": store.settings(), "zone": name, "now": to_wall(store.now(), zone(name)).isoformat(timespec="seconds"), "people": colleagues(), "me": {"id": who.id, "name": who.name}, "may_change": who.role != calendar_store.VIEWER, "owner": who.role == OWNER}

    @router.patch("/settings")
    def settings(body: dict[str, Any] = Depends(json_object), who: Person = Depends(owner)) -> dict[str, Any]:
        with _plain_errors():
            return here().set_settings(body, who)

    @router.get("/zones")
    def zones() -> list[str]:
        return ZONES

    @router.get("/about")
    def about(q: str = "") -> dict[str, Any]:
        with _plain_errors():
            return {"items": customers_and_more(q)}

    @router.get("/of")
    def of(about: str, who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return {"items": here().about(about, who.id)}

    # -- events

    @router.post("/events", status_code=201)
    def new(body: dict[str, Any] = Depends(json_object), who: Person = Depends(member)) -> dict[str, Any]:
        with _plain_errors():
            return here().new(body, who)

    @router.get("/events/{event_id}")
    def event(event_id: str, on: str = "", who: Person = Depends(me)) -> dict[str, Any]:
        with _plain_errors():
            return here().get(event_id, who.id, on)

    @router.patch("/events/{event_id}")
    def change(event_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(member)) -> dict[str, Any]:
        with _plain_errors():
            return here().edit(event_id, body, who)

    @router.post("/events/{event_id}/delete")
    def delete(event_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(member)) -> dict[str, Any]:
        with _plain_errors():
            return here().delete(event_id, body, who)

    @router.post("/undo")
    def undo(body: dict[str, Any] = Depends(json_object), who: Person = Depends(member)) -> dict[str, Any]:
        with _plain_errors():
            return here().undo(body.get("change"), who)

    # -- .ics

    def ics(name: str, data: bytes) -> Response:
        return Response(data, media_type=ICS, headers={"content-disposition": outputs.disposition(f"{name[:80]}.ics"), "x-content-type-options": "nosniff"})

    @router.get("/events/{event_id}/file.ics")
    def one_file(event_id: str, who: Person = Depends(me)) -> Response:
        with _plain_errors():
            return ics(*here().file_of(who.id, event_id))

    @router.get("/all.ics")
    def all_file(who: Person = Depends(me)) -> Response:
        return ics(*here().file_of(who.id))

    @router.post("/file")
    async def bring_in(request: Request, look: bool = True, private: bool = False) -> dict[str, Any]:
        from starlette.concurrency import run_in_threadpool

        who = member()
        raw = await _bytes(request, calendar_store.ICS_BYTES, "This file is bigger than 5 MB. Nothing was read. Save a shorter time from the other calendar.")
        with _plain_errors():
            return await run_in_threadpool(here().bring_in, raw, who, look=look, private=private)

    @router.post("/events/{event_id}/mail", status_code=201)
    def mail_draft(event_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(member)) -> dict[str, Any]:
        """A draft in Mail with the .ics on it. Nothing is sent: a person does that there."""
        from CortexOS.crew import mail

        with _plain_errors():
            store = here()
            got = store.get(event_id, who.id, str(body.get("on") or ""))
            if got["hidden"] or got["private"]:
                raise CalendarError("This event is private, and others here read the mail. Take 'private' off first.", 409)
            if got["asked"]:
                raise CalendarError("Say yes to this booking first. Then write to them.", 409)
            seen = store.pages_name(event_id) or got["title"]
            to = got["booking"]["email"] if got["booking"] else _address_of(got["about"])
            _, data = store.file_of(who.id, event_id, outside=seen)
            draft = _letter(got, seen)
        try:
            box = mail.current()
            made = box.new_draft({"to": [to] if to else [], "subject": seen, "body": draft}, who.name)
            made = box.attach(made["id"], made["version"], who.name, name=f"{seen[:80]}.ics", kind="text/calendar", data=data)
        except mail.MailError as exc:
            raise HTTPException(exc.code, str(exc)) from exc
        store.told(who.name, "calendar.mail", f"event {event_id}")
        return {"draft": made["id"], "go": f"mail/draft-{made['id']}"}

    # -- booking pages

    def host(body: Mapping[str, Any], who: Person) -> tuple[str, str] | None:
        """Whose time it is. An owner may choose anybody who works here, the others only themselves."""
        wanted = str(body.get("host") or "")
        if not wanted or wanted == who.id:
            return (who.id, who.name) if wanted else None
        found = next((p for p in colleagues() if p["id"] == wanted), None)
        if found is None or who.role != OWNER:
            raise CalendarError("Choose yourself, or ask an owner to make a page for somebody else.", 403)
        return found["id"], found["name"]

    @router.get("/pages")
    def pages(who: Person = Depends(me)) -> dict[str, Any]:
        reads = who.role == calendar_store.VIEWER
        return {"pages": [{**p, "link": "" if reads else p["link"], "on": bool(p["link"])} for p in here().pages()], "types": docs_forms.TYPES}

    @router.post("/pages", status_code=201)
    def new_page(body: dict[str, Any] = Depends(json_object), who: Person = Depends(member)) -> dict[str, Any]:
        with _plain_errors():
            return here().keep_page(body, who, host=host(body, who))

    @router.post("/pages/try")
    def try_page(body: dict[str, Any] = Depends(json_object), who: Person = Depends(member)) -> dict[str, Any]:
        with _plain_errors():
            return here().try_page(body, who, str(body.get("host") or ""))

    @router.patch("/pages/{page_id}")
    def change_page(page_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(member)) -> dict[str, Any]:
        with _plain_errors():
            if body.get("host") == here().page(page_id)["host"]:
                body = {k: v for k, v in body.items() if k != "host"}
            return here().keep_page(body, who, page_id, host(body, who))

    @router.delete("/pages/{page_id}")
    def drop_page(page_id: str, who: Person = Depends(member)) -> dict[str, Any]:
        with _plain_errors():
            here().drop_page(page_id, who)
        return {"ok": True}

    @router.post("/pages/{page_id}/back")
    def page_back(page_id: str, who: Person = Depends(member)) -> dict[str, Any]:
        with _plain_errors():
            here().drop_page(page_id, who, back=True)
        return {"ok": True}

    @router.post("/pages/{page_id}/link")
    def page_link(page_id: str, body: dict[str, Any] = Depends(json_object), who: Person = Depends(member)) -> dict[str, Any]:
        """Open to people outside: an owner's to switch on. Whose time it is may always close it."""
        with _plain_errors():
            page = here().page(page_id)
            if who.role != OWNER and (body.get("on") is True or page["host"] != who.id):
                raise CalendarError("Only an owner can open a page to people outside.", 403)
            return here().share(page_id, body.get("on"), who)

    @router.get("/bookings")
    def bookings(_: Person = Depends(me)) -> dict[str, Any]:
        return {"bookings": here().bookings()}

    @router.post("/bookings/{booking_id}")
    def decide(booking_id: int, body: dict[str, Any] = Depends(json_object), who: Person = Depends(member)) -> dict[str, Any]:
        with _plain_errors():
            return here().decide(booking_id, body, who)

    # -- what helpers suggest

    @router.get("/suggestions")
    def suggestions(who: Person = Depends(me)) -> dict[str, Any]:
        return {"suggestions": here().suggestions(who.id)}

    @router.post("/suggestions/{suggestion_id}")
    def answer(suggestion_id: int, body: dict[str, Any] = Depends(json_object), who: Person = Depends(member)) -> dict[str, Any]:
        """A person's yes or no. No tool reaches this."""
        with _plain_errors():
            return here().answer(suggestion_id, body.get("yes"), who)

    # -- the page behind a booking link: no session, no script

    def outside(request: Request) -> str:
        # not customer_gate: a link pressed in somebody's web mail comes from another site, and that is what it is for
        if not bots.customer_mode():
            raise HTTPException(404, "Not Found")
        return signin.place_of(request.scope)

    def shown(text: str, code: int = 200) -> HTMLResponse:
        return HTMLResponse(text, code, headers=docs_forms.PAGE_HEADERS)

    def closed() -> HTMLResponse:
        return shown(_sheet("This page is closed", '<div class="bk-note"><h1>This page is closed</h1><p class="intro">Ask the person who gave you the link for a new one.</p></div>', look), 404)

    @whole.get("/book/{link}", include_in_schema=False)
    def book_page(link: str, d: str = "", m: str = "", t: str = "", z: str = "", _place: str = Depends(outside)) -> HTMLResponse:
        page = here().by_link(link)
        return closed() if page is None else shown(_choose(here(), page, look, d=d, m=m, t=t, z=z))

    @whole.post("/book/{link}", include_in_schema=False)
    async def book(link: str, request: Request, place: str = Depends(outside)) -> Response:
        from starlette.concurrency import run_in_threadpool

        origin = request.headers.get("origin", "")
        if (origin and origin.split("://", 1)[-1] != request.headers.get("host", "")) or request.headers.get("sec-fetch-site", "") in {"cross-site", "same-site"}:
            raise HTTPException(403, "Another website asked for this, so it was refused.")
        try:
            raw = await _bytes(request, docs_forms.MAX_BODY, "")
        except HTTPException:
            return shown(_sheet("That is too much at once", '<div class="bk-note"><h1>That is too much at once</h1><p class="intro">Nothing was booked. Go back, make the answers shorter and send them again.</p></div>', look), 413)

        def take() -> Response:
            store = here()
            page = store.by_link(link)
            if page is None:
                return closed()
            try:
                given, once = docs_forms.read_post({"questions": calendar_store.visitor_questions(page)}, raw)
                more = parse_qs(raw.decode("utf-8", "replace"), max_num_fields=400)
            except (DocError, ValueError):
                return shown(_choose(store, page, look, top="That could not be read. Nothing was booked."), 422)
            t, z = (more.get("t") or [""])[0], (more.get("z") or [""])[0]
            at = int(t) if re.fullmatch(r"\d{1,11}", t) else 0
            try:
                key = store.book(link, {**given, "t": at}, once, place)
            except docs_forms.Wrong as exc:
                return shown(_choose(store, page, look, t=t, z=z, given=given, wrong=exc.by, once=once), 422)
            except CalendarError as exc:
                if exc.code == 404:
                    return closed()
                return shown(_choose(store, page, look, d=_day_text(at, page) if at else "", z=z, given=given, top=str(exc), once=once, again=exc.code == 409, t="" if exc.code == 409 else t), exc.code)
            except (OSError, sqlite3.Error) as exc:
                if not care_faults.disk_full(exc):
                    raise
                return shown(_choose(store, page, look, t=t, z=z, given=given, once=once, top="Your booking could not be kept, because the computer behind this page has no room left. Please contact us."), 507)
            return RedirectResponse(f"/book/{link}/done/{key}", 303, docs_forms.PAGE_HEADERS)

        return await run_in_threadpool(take)

    @whole.get("/book/{link}/done/{key}.ics", include_in_schema=False)
    def booked_file(link: str, key: str, _place: str = Depends(outside)) -> Response:
        data = here().after_file(link, key)
        return closed() if data is None else ics("Booking", data)

    @whole.get("/book/{link}/done/{key}", include_in_schema=False)
    def booked(link: str, key: str, _place: str = Depends(outside)) -> HTMLResponse:
        got = here().after(link, key)
        return closed() if got is None else shown(_after(link, got, look))

    whole.include_router(router)
    return whole


def _address_of(about: str) -> str:
    kind, _, rid = about.partition("/")
    if kind != "accounts":
        return ""
    try:
        told = company.default_store().story(rid)
    except company.CompanyError:
        return ""
    return str(told["account"].get("email") or next((p["email"] for p in told["people"] if p.get("email")), ""))


def _letter(event: Mapping[str, Any], title: str) -> str:
    """Only what is in the calendar, in the order a reader needs it."""
    start, end = str(event["start"]), str(event["end"])
    day = _nice_day(date.fromisoformat(start[:10]))
    if event["all_day"]:
        when = day if start == end else f"{day} to {_nice_day(date.fromisoformat(end))}"
    else:
        when = f"{day}, {start[11:16]} to {'' if start[:10] == end[:10] else _nice_day(date.fromisoformat(end[:10])) + ', '}{end[11:16]} ({_city(event['zone'])} time)"
    name = event["booking"]["name"] if event["booking"] else ""
    lines = [f"Hello {name}," if name else "Hello,", "", "This is the time we have for it:", "", title, when, *([event["place"]] if event["place"] else []), "", "The file with this mail puts it in your calendar. If the time does not suit you, please answer this mail."]
    return "\n".join(lines)


# -- how the page behind a link looks ---------------------------------------------------------------------

#: Zones a visitor can choose from. Any other can still be given in the address.
ZONES = [
    "Asia/Kuala_Lumpur", "Asia/Singapore", "Asia/Jakarta", "Asia/Bangkok", "Asia/Ho_Chi_Minh", "Asia/Manila", "Asia/Hong_Kong", "Asia/Shanghai", "Asia/Taipei", "Asia/Tokyo", "Asia/Seoul",
    "Asia/Yangon", "Asia/Dhaka", "Asia/Kolkata", "Asia/Colombo", "Asia/Karachi", "Asia/Dubai", "Asia/Riyadh", "Europe/Istanbul", "Africa/Johannesburg", "Africa/Lagos", "Europe/Berlin", "Europe/Paris",
    "Europe/London", "America/Sao_Paulo", "America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles", "Australia/Perth", "Australia/Brisbane", "Australia/Sydney", "Pacific/Auckland", "UTC",
]  # fmt: skip
_WEEK = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_LONG_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
_CSS = """
@view-transition { navigation: auto; } @media (prefers-reduced-motion: reduce) { @view-transition { navigation: none; } }
main { max-width: 960px; } .sheet { padding: 0; overflow: clip; } a { color: var(--main); }
.bk { display: grid; grid-template-columns: 286px minmax(0, 1fr); min-height: 468px; } .bk-about { padding: 32px 28px; background: var(--raise); } .bk-about h1 { font-size: 23px; } .bk-about .intro { margin: 14px 0 0; overflow-wrap: anywhere; }
.bk-facts { display: grid; gap: 10px; margin: 18px 0 0; padding: 0; list-style: none; } .bk-facts li { display: grid; grid-template-columns: 20px 1fr; gap: 10px; overflow-wrap: anywhere; } .bk-facts svg { width: 18px; height: 18px; margin-top: 2px; fill: none; stroke: var(--main); stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; } .bk-facts small { display: block; color: var(--mute); font-size: 13px; }
.bk-work { padding: 30px 32px 34px; min-width: 0; } .bk-pick { display: grid; grid-template-columns: minmax(0, 1fr) 176px; gap: 34px; }
.bk-month { display: flex; align-items: center; gap: 4px; margin: 0 0 12px; } .bk-month h2, .bk-times h2 { flex: 1; margin: 0; font-size: 16px; line-height: 40px; } .bk-month a, .bk-month span { display: grid; place-items: center; width: 40px; height: 40px; border-radius: 9px; color: var(--ink); } .bk-month a:hover { background: var(--raise); } .bk-month span { opacity: .28; } .bk-month svg { width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round; }
.bk-grid { width: 100%; border-collapse: separate; border-spacing: 4px; table-layout: fixed; margin: 0 -4px; } .bk-grid th { padding: 0 0 6px; color: var(--mute); font-size: 13px; font-weight: 500; text-align: center; } .bk-grid td { padding: 0; text-align: center; font-variant-numeric: tabular-nums; }
.bk-grid td > * { display: grid; place-items: center; min-height: 44px; border-radius: 10px; text-decoration: none; } .bk-grid span { color: var(--mute); opacity: .62; } .bk-grid a { background: var(--soft); color: var(--main); font-weight: 650; } .bk-grid a:hover { background: color-mix(in srgb, var(--soft) 82%, var(--main)); } .bk-grid a[aria-current] { background: var(--fill); color: var(--on-fill); } .bk-grid .is-today::after { content: ""; width: 4px; height: 4px; margin-top: -9px; border-radius: 50%; background: currentColor; }
.bk-times h3 { margin: 14px 0 6px; color: var(--mute); font: 500 13px/1.4 var(--sans); } .bk-times h2 + h3 { margin-top: 12px; } .bk-times > div { display: grid; grid-template-columns: repeat(auto-fill, minmax(78px, 1fr)); gap: 6px; }
.bk-t { display: grid; place-items: center; min-height: 44px; padding: 0 4px; border: 0; border-radius: 9px; background: var(--key); box-shadow: var(--edge), var(--shade-1); color: var(--ink); font-weight: 600; font-size: 14px; font-variant-numeric: tabular-nums; text-decoration: none; } .bk-t:hover { background: var(--fill); color: var(--on-fill); }
.bk-zone { margin: 18px 0 0; color: var(--mute); font-size: 13px; } .bk-zone summary { cursor: pointer; padding: 6px 0; } .bk-zone form { display: flex; gap: 8px; margin: 4px 0 0; } .bk-zone select { flex: 1; min-width: 0; min-height: 44px; } .bk-zone .btn { margin: 0; }
.bk-at { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 16px; padding: 14px 18px; border-radius: 12px; background: var(--soft); } .bk-at b { display: block; font: 600 17px/1.35 var(--show); } .bk-at a { display: inline-flex; align-items: center; min-height: 32px; font-weight: 600; }
.bk-form { max-width: 480px; } .bk .top { margin: 0 0 20px; } .bk-none { padding: 28px 0; color: var(--mute); } .bk-note { padding: 34px; } .bk .foot, .bk-note .foot, .bk-done .foot { margin: 16px 0 0; }
.bk-done { max-width: 520px; margin: 0 auto; padding: 44px 34px 46px; text-align: center; } .bk-done > svg { width: 54px; height: 54px; margin: 0 0 14px; fill: none; stroke: var(--main); stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; } .bk-done .bk-slip { margin: 24px 0; padding: 20px 22px; border-radius: 14px; background: var(--raise); text-align: left; overflow-wrap: anywhere; } .bk-slip b { display: block; font: 600 19px/1.35 var(--show); } .bk-slip p { margin: 4px 0 0; color: var(--mute); } .bk-done .btn { text-decoration: none; margin-top: 0; }
@media (max-width: 860px) { .bk { grid-template-columns: 1fr; } .bk-about { padding: 26px 24px 22px; } .bk-about .intro { margin-top: 8px; } .bk-facts { margin-top: 14px; gap: 6px; } .bk-work { padding: 22px 24px 34px; } }
@media (max-width: 600px) { .sheet { padding: 0; } .bk-about, .bk-work { padding-left: 18px; padding-right: 18px; } .bk-pick { grid-template-columns: 1fr; gap: 22px; } .bk-times { scroll-margin: 14px; } .bk-times > div { grid-template-columns: repeat(3, 1fr); } .bk-done { padding: 40px 20px; } }
"""
_ICON = {
    "clock": "M12 4.5a7.5 7.5 0 1 0 0 15 7.500 7.500 0 0 0 0-15M12 8v4.200l2.800 1.600", "place": "M12 20.500c4-4.500 6-7.700 6-10.300a6 6 0 0 0-12 0c0 2.600 2 5.800 6 10.300M12 8a2.200 2.200 0 1 0 0 4.400 2.200 2.200 0 0 0 0-4.400",
    "back": "M14.500 5.500L8 12l6.500 6.500", "on": "M9.500 5.500L16 12l-6.500 6.500", "yes": "M12 3.500a8.500 8.500 0 1 0 0 17 8.500 8.500 0 0 0 0-17M8 12.300l2.800 2.800 5.200-5.600", "wait": "M12 3.500a8.500 8.500 0 1 0 0 17 8.500 8.500 0 0 0 0-17M12 7.500v5l3 1.800", "no": "M12 3.500a8.500 8.500 0 1 0 0 17 8.500 8.500 0 0 0 0-17M8.500 12h7",
}  # fmt: skip


def _svg(name: str) -> str:
    return f'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="{_ICON[name]}"/></svg>'


def _sheet(title: str, inside: str, look: str) -> str:
    return (
        f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>'
        f'<style>{look}{docs_forms._CSS}{_CSS}</style></head><body><main><div class="sheet">{inside}</div></main></body></html>'
    )


def _city(name: str) -> str:
    return name.rsplit("/", 1)[-1].replace("_", " ")


def _nice_day(day: date) -> str:
    return f"{_LONG_DAYS[day.weekday()]} {day.day} {_MONTHS[day.month - 1]} {day.year}"


def _hour(wall: datetime) -> str:
    return f"{wall.hour % 12 or 12}:{wall.minute:02d} {'am' if wall.hour < 12 else 'pm'}"


def _away(at: int, name: str) -> str:
    """UTC+8, as it is on that day."""
    seconds = int((datetime.fromtimestamp(at, zone(name)).utcoffset() or timedelta()).total_seconds())
    minutes = abs(seconds) // 60
    return f"UTC{'-' if seconds < 0 else '+'}{minutes // 60}" + (f":{minutes % 60:02d}" if minutes % 60 else "")


def _long(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    return " ".join([*([f"{hours} hour{'s' if hours > 1 else ''}"] if hours else []), *([f"{rest} minutes"] if rest else [])])


def _day_text(at: int, page: Mapping[str, Any]) -> str:
    return to_wall(at, zone(page["zone"])).date().isoformat()


def _choose(
    store: calendar_store.Calendar, page: Mapping[str, Any], look: str, *, d: str = "", m: str = "", t: str = "", z: str = "",
    given: Mapping[str, Any] | None = None, wrong: Mapping[str, str] | None = None, top: str = "", once: str = "", again: bool = False,
) -> str:  # fmt: skip
    """The month, the times of one day, and the visitor's own details once a time is chosen. Every step is an address, so Back works."""
    e, link, given = html.escape, page["link"], given or {}
    try:
        name = z if z and zone(z) else page["zone"]
    except CalendarError:
        name = page["zone"]
    tz = zone(name)
    about = [f"<h1>{e(page['title'])}</h1>", f'<ul class="bk-facts"><li>{_svg("clock")}<span>{_long(page["minutes"])}</span></li>']
    if page["place"]:
        about.append(f"<li>{_svg('place')}<span>{e(page['place'])}</span></li>")
    about.append("</ul>" + (f'<p class="intro">{e(page["about"])}</p>' if page["about"] else ""))
    alert = f'<p class="top" role="alert">{e(top)}</p>' if top else ""

    def whole(work: str) -> str:
        return _sheet(page["title"], f'<div class="bk"><section class="bk-about">{"".join(about)}</section><section class="bk-work">{alert}{work}</section></div>', look)

    def to(**more: str) -> str:
        return e(f"/book/{link}?" + urlencode({k: v for k, v in {**({"z": name} if name != page["zone"] else {}), **more}.items() if v}))

    at = int(t) if re.fullmatch(r"\d{1,11}", t) else 0
    if at:
        day = to_wall(at, zone(page["zone"])).date()
        if at in store.free(page, day, day).get(day.isoformat(), []):
            return whole(_details(page, at, name, given, wrong or {}, once, to(d=to_wall(at, tz).date().isoformat())))
        if not alert:
            alert = '<p class="top" role="alert">That time is not free any more. Please choose another one.</p>'
        d = d or day.isoformat()
    return whole(_month(store, page, name, d, m, to, given if again else None, once))


def _month(
    store: calendar_store.Calendar, page: Mapping[str, Any], name: str, d: str, m: str, to: Callable[..., str], given: Mapping[str, Any] | None, once: str,
) -> str:  # fmt: skip
    e, tz = html.escape, zone(name)
    today = to_wall(store.now(), tz).date()
    last = min(calendar_store.LAST_DAY - timedelta(days=40), today + timedelta(days=page["ahead"] + 1))

    def days(month: date) -> dict[date, list[int]]:
        """The free times of one month by the day on the visitor's clock."""
        after = (month + timedelta(days=32)).replace(day=1)
        out: dict[date, list[int]] = {}
        for times in store.free(page, month - timedelta(days=1), after).values():
            for one in times:
                at = to_wall(one, tz).date()
                if month <= at < after:
                    out.setdefault(at, []).append(one)
        return out

    chosen = None
    try:
        chosen = as_day(d) if d else None
        month = as_day(m + "-01") if m else (chosen or today).replace(day=1)
    except CalendarError:
        chosen, month = None, today.replace(day=1)
    month = max(today.replace(day=1), min(last.replace(day=1), month))
    free = days(month)
    while not free and not m and not chosen and month < last.replace(day=1):  # begin where something is free
        month = (month + timedelta(days=32)).replace(day=1)
        free = days(month)
    if chosen is None or chosen not in free:
        chosen = min(free, default=None) if not chosen or chosen.replace(day=1) != month else chosen
    before, after = (month - timedelta(days=1)).replace(day=1), (month + timedelta(days=32)).replace(day=1)
    back = f'<a href="{to(m=f"{before:%Y-%m}")}" aria-label="{_MONTHS[before.month - 1]}">{_svg("back")}</a>' if before >= today.replace(day=1) else f"<span>{_svg('back')}</span>"
    on = f'<a href="{to(m=f"{after:%Y-%m}")}" aria-label="{_MONTHS[after.month - 1]}">{_svg("on")}</a>' if after <= last else f"<span>{_svg('on')}</span>"
    cells, day = [], month - timedelta(days=month.weekday())
    while day < after:
        row = []
        for _ in range(7):
            now = ' class="is-today"' if day == today else ""
            if day.month != month.month:
                row.append("<td></td>")
            elif day in free:
                row.append(f'<td><a href="{to(d=day.isoformat())}#times"{now}{" aria-current=true" if day == chosen else ""} aria-label="{_nice_day(day)}, free times">{day.day}</a></td>')
            else:
                row.append(f'<td><span{now} aria-label="{_nice_day(day)}, nothing free">{day.day}</span></td>')
            day += timedelta(days=1)
        cells.append(f"<tr>{''.join(row)}</tr>")
    grid = f'<table class="bk-grid"><thead><tr>{"".join(f"<th scope=col>{w}</th>" for w in _WEEK)}</tr></thead><tbody>{"".join(cells)}</tbody></table>'
    left = f'<div><div class="bk-month"><h2>{_MONTHS[month.month - 1]} {month.year}</h2>{back}{on}</div>{grid}</div>'
    zone_line = (
        f'<details class="bk-zone"><summary>Times are for {e(_city(name))} ({_away(store.now() if not free else min(map(min, free.values())), name)}). Somewhere else?</summary><form method="get"><select class="input" name="z" aria-label="Time zone">'
        + "".join(f'<option value="{e(n)}"{" selected" if n == name else ""}>{e(_city(n))}</option>' for n in dict.fromkeys([page["zone"], name, *ZONES]))
        + '</select><button class="btn">Show</button></form></details>'
    )
    if chosen is None or not free.get(chosen):
        what = "Nothing is free in this month." if chosen is None else "Nothing is free on this day."
        hint = " Look at the next one." if chosen is None and after <= last else " Choose another day." if chosen else " Please contact us."
        return f'<div class="bk-pick">{left}<section class="bk-times" id="times"><h2>{"" if chosen is None else f"{_WEEK[chosen.weekday()]} {chosen.day} {_MONTHS[chosen.month - 1][:3]}"}</h2><p class="bk-none">{what}{hint}</p></section></div>{zone_line}'
    parts: dict[str, list[str]] = {}
    labels = [_hour(to_wall(t, tz)) for t in free[chosen]]
    for t, label in zip(free[chosen], labels, strict=True):
        wall = to_wall(t, tz)
        if labels.count(label) > 1:  # the hour that comes twice when summer time ends
            label += f" {datetime.fromtimestamp(t, tz).tzname()}"
        part = "Morning" if wall.hour < 12 else "Afternoon" if wall.hour < 18 else "Evening"
        parts.setdefault(part, []).append(f'<button class="bk-t" name="t" value="{t}">{label}</button>' if given is not None else f'<a class="bk-t" href="{to(t=str(t))}">{label}</a>')
    times = "".join(f"<h3>{part}</h3><div>{''.join(one)}</div>" for part, one in parts.items())
    right = f'<h2>{_WEEK[chosen.weekday()]} {chosen.day} {_MONTHS[chosen.month - 1][:3]}</h2>{times}'
    if given is not None:  # the visitor has filled everything in: another time is one press, and nothing is typed again
        kept = "".join(f'<input type="hidden" name="{e(k)}" value="{e(str(v))}">' for k, values in given.items() for v in (values if isinstance(values, list) else [values]))
        zoned = f'<input type="hidden" name="z" value="{e(name)}">' if name != page["zone"] else ""
        right = f'<form method="post" action="/book/{page["link"]}" accept-charset="utf-8">{kept}{zoned}<input type="hidden" name="once" value="{e(secrets.token_urlsafe(16))}">{right}</form>'
        right = right.replace("<div>", '<div class="bk-row">').replace("<h3>", "<h3>")
    return f'<div class="bk-pick">{left}<section class="bk-times" id="times">{right}</section></div>{zone_line}'


def _details(page: Mapping[str, Any], at: int, name: str, given: Mapping[str, Any], wrong: Mapping[str, str], once: str, back: str) -> str:
    e, tz = html.escape, zone(name)
    start, end = to_wall(at, tz), to_wall(at + page["minutes"] * 60, tz)
    out = [f'<div class="bk-at"><span><b>{_nice_day(start.date())}</b>{_hour(start)} to {_hour(end)}, {e(_city(name))} time</span><a href="{back}">Change the time</a></div>']
    if wrong:
        out.append('<p class="top" role="alert" style="margin-top:16px">Nothing was booked yet. Please look at the answers marked below.</p>')
    out.append(f'<form class="bk-form" method="post" action="/book/{page["link"]}" accept-charset="utf-8" novalidate><input type="hidden" name="t" value="{at}"><input type="hidden" name="once" value="{e(once or secrets.token_urlsafe(16))}">')
    if name != page["zone"]:
        out.append(f'<input type="hidden" name="z" value="{e(name)}">')
    fills = {"name": "name", "email": "email", "phone": "tel"}
    for q in calendar_store.visitor_questions(page):
        out.append(_field(q, given.get(q["id"]), wrong.get(q["id"]), fills.get(q["id"], "")))
    say = "Book this time" if page["at_once"] else "Ask for this time"
    under = "" if page["at_once"] else " It is booked once we say yes."
    out.append(f'<button class="btn btn--main" type="submit">{say}</button><p class="foot">Give an email or a phone number, so that we can reach you.{under}</p></form>')
    return "".join(out)


def _field(q: Mapping[str, Any], value: Any, bad: str | None, fill: str) -> str:
    """One question, with the classes of the form pages."""
    e, name, kind = html.escape, q["id"], q["type"]
    text = value if isinstance(value, str) else ""
    more = (f' aria-invalid="true" aria-describedby="{name}-e"' if bad else "") + (" required" if q["required"] else "") + (f' autocomplete="{fill}"' if fill else "")
    label = e(q["label"]) + ("" if q["required"] or name in {"email", "phone"} else " <i>(if you like)</i>")
    small = f"<small>{e(q['help'])}</small>" if q["help"] else ""
    err = f'<p class="err" id="{name}-e">{e(bad)}</p>' if bad else ""
    css = f'q{" bad" if bad else ""}'
    if kind in {"choice", "many", "yes"}:
        options = [("yes", "Yes"), ("no", "No")] if kind == "yes" else [(o, o) for o in q["options"]]
        picked = value if isinstance(value, list) else [value]
        rows = "".join(f'<label class="pick"><input type="{"checkbox" if kind == "many" else "radio"}" name="{name}" value="{e(v)}"{" checked" if v in picked else ""}><span>{e(t)}</span></label>' for v, t in options)
        return f'<fieldset class="{css}"><legend>{label}</legend>{small}{rows}{err}</fieldset>'
    if kind == "text":
        box = f'<textarea class="input" id="{name}" name="{name}" maxlength="{docs_forms.MAX_TEXT}"{more}>\n{e(text)}</textarea>'
    else:
        sort = {"email": "email", "phone": "tel", "date": "date"}.get(kind, "text")
        box = f'<input class="input" type="{sort}" id="{name}" name="{name}" value="{e(text)}" maxlength="{docs_forms.MAX_LINE}"{" inputmode=decimal" if kind == "number" else ""}{more}>'
    return f'<div class="{css}"><label for="{name}">{label}</label>{small}{box}{err}</div>'


def _after(link: str, got: Mapping[str, Any], look: str) -> str:
    """After a booking: when, where and how it stands. It is read again each time, so a no or a new time shows here too."""
    e, tz = html.escape, zone(got["zone"])
    start, end = to_wall(got["start_at"], tz), to_wall(got["end_at"], tz)
    head, text, icon = {
        "asked": ("We have your request", "It is not booked yet. Somebody here looks at it and gets back to you.", "wait"),
        "booked": ("You are booked", "We look forward to seeing you.", "yes"),
        "off": ("This time is not booked", "It was not agreed, or it was called off. Please contact us, or choose another time.", "no"),
    }[got["state"]]
    slip = f'<div class="bk-slip"><b>{e(got["title"])}</b><p>{_nice_day(start.date())}<br>{_hour(start)} to {_hour(end)}, {e(_city(got["zone"]))} time ({_away(got["start_at"], got["zone"])})</p>' + (f"<p>{e(got['place'])}</p>" if got["place"] else "") + "</div>"
    change = f"To change it, contact us: {e(got['contact'])}" if got["contact"] else "To change it, contact us."
    press = (
        f'<a class="btn btn--main" href="/book/{link}">Choose another time</a>' if got["state"] == "off"
        else f'<a class="btn btn--main" href="/book/{link}/done/{got["key"]}.ics">Put it in my calendar</a><p class="foot">{change}<br>Keep the address of this page: it always shows how it stands.</p>'
    )  # fmt: skip
    return _sheet(head, f'<div class="bk-done">{_svg(icon)}<h1>{head}</h1><p class="intro">{text}</p>{slip}{press}</div>', look)
