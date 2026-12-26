"""One job from the company's figures to an email that waits to be sent.

    figures -> message (a person says yes) -> slides -> video -> email draft with both -> a person sends

Every message on offer is worked out by code from the figures, so it is true when it is shown. A person
may write their own words: they are taken only when each figure in them is one of ours and points the
same way. What goes to customers never holds a customer's name, a debt, a margin, stock or a supplier.

The state of each step lives in the trail. A step can be done again alone, and the steps after it that
used its result follow. Nothing here sends or posts.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from CortexOS.crew import day as company_day
from CortexOS.crew import outputs, outputs_deck, signin, trail, video
from CortexOS.crew.outputs_deck import (
    _bars,
    _capital,
    _columns,
    _Deck,
    _finished,
    _percent,
    _say,
    brand_style,
)
from CortexOS.crew.outputs_figures import (
    OutputError,
    clean,
    day_name,
    month_name,
    step,
)

log = logging.getLogger(__name__)

FIGURES, MESSAGE, SLIDES, VIDEO, EMAIL, SEND = "figures", "message", "slides", "video", "email", "send"
STEPS = [
    (FIGURES, "Read the figures", "DMS"),
    (MESSAGE, "Agree the message", "you"),
    (SLIDES, "Make the slides", "deck-engine"),
    (VIDEO, "Make the video", "video"),
    (EMAIL, "Write the email draft", "mail draft"),
    (SEND, "Send it", "you"),
]
ORDER = [s[0] for s in STEPS]
MOST_OPTIONS = 4
#: What one mail may carry before it grows by a third on the way. The Mail page has the same limit.
MAIL_FILES = 18 * 1024 * 1024

#: ``mail(to, subject, body, file ids, who)`` puts the draft on the Mail page and gives its link. The joiner may set it.
Mail = Callable[[str, str, str, list[str], str], str]
_mail: Mail | None = None
_running: set[str] = set()
_lock = threading.Lock()


def configure(mail: Mail | None) -> None:
    global _mail
    _mail = mail


def mail_limit() -> int:
    said = os.environ.get("CREW_MAIL_MB", "").strip()
    return int(float(said) * 1024 * 1024) if re.fullmatch(r"\d{1,3}(\.\d+)?", said) and float(said) > 0 else MAIL_FILES


# -- the message -------------------------------------------------------------------


def _change(new: Decimal, old: Decimal | None) -> str | None:
    if old is None or old <= 0 or new <= old:
        return None
    size = f"{100 * (new - old) / old:.1f}".removesuffix(".0")
    return None if size == "0" else size


def claims(view: Mapping[str, Any], *, today: date | None = None) -> list[dict[str, Any]]:
    """Messages these figures carry, the strongest first: ``{id, text, figure, shows, dated}``.

    Only good news from figures that are safe to show outside. No good news is an empty list, never a stretch.
    """
    deck = _Deck(view, today or company_day.today())
    out: list[dict[str, Any]] = []

    def add(key: str, text: str, proof: str, figure: Any, unit: str, kpi: dict[str, Any]) -> None:
        shows = f"{figure.title}{f' in {unit}' if unit else ''}"
        out.append({"id": key, "text": text, "proof": proof, "figure": figure.id, "shows": [shows], "dated": deck.dated(figure), "kpi": kpi})

    got = _finished(deck, "sales_by_month")
    if got is not None:
        figure, points, scale = got
        (last, value), held = points[-1], dict(points)
        year, before = held.get(step(last, -12)), held.get(step(last, -1))
        if size := _change(value, year):
            add("sales_year", f"Our sales in {month_name(last)} were {size}% higher than a year before",
                f"{scale.text(value)} in {month_name(last)}, up from {scale.text(year)} a year before", figure, scale.unit,
                {"label": f"Against {month_name(step(last, -12))}", "value": f"+{size}%"})  # fmt: skip
        if size := _change(value, before):
            add("sales_month", f"Our sales rose {size}% in {month_name(last)}",
                f"From {scale.text(before)} to {scale.text(value)} in one month", figure, scale.unit,
                {"label": f"Against {month_name(step(last, -1))}", "value": f"+{size}%"})  # fmt: skip
        whole = [held.get(step(last, -i)) for i in range(12)]
        if all(v is not None for v in whole) and value == max(v for v in whole if v is not None) and whole.count(value) == 1:
            add("sales_best", f"{month_name(last)} was our best month of the last 12",
                f"{scale.text(value)} in {month_name(last)}, the most in 12 months", figure, scale.unit,
                {"label": f"Sales, {month_name(last)}", **scale.tile(value)})  # fmt: skip
    work = _finished(deck, "work_by_week")
    if work is not None:
        figure, points, _ = work
        held, last = dict(points), points[-1][0]
        four = [held.get(step(last, -i)) for i in range(4)]
        if all(v is not None for v in four) and sum(v for v in four if v is not None) > 0:
            total = sum(v for v in four if v is not None)
            add("work_done", f"We finished {total:,.0f} pieces of work in the last 4 weeks", f"{total:,.0f} pieces of work, week by week", figure, "", {"label": "Last 4 weeks", "value": f"{total:,.0f}"})
    kinds = deck.take("sales_by_category")
    ranked = deck.ranked(kinds) if kinds else None
    if kinds and ranked and kinds.row_count <= len(ranked[0]) and len(ranked[0]) > 1 and ranked[0][-1][1] >= 0:
        rows, scale = ranked
        whole_sum = sum((r[1] for r in rows), Decimal(0))
        share = _percent(rows[0][1], whole_sum)
        if share and rows[0][1] > rows[1][1]:
            add("best_kind", f"What our customers buy most: {rows[0][0]}, {share}% of our sales in 12 months",
                f"{rows[0][0]}: {scale.text(rows[0][1])} in 12 months", kinds, scale.unit,
                {"label": f"{clean(rows[0][0], 30)}, of all sales", "value": f"{share}%"})  # fmt: skip
    return out[:MOST_OPTIONS]


_UP = {"rose", "rise", "rises", "grew", "grow", "growth", "higher", "more", "increase", "increased", "up", "climbed"}
_DOWN = {"fell", "fall", "drop", "dropped", "lower", "less", "decrease", "decreased", "down", "shrank", "declined"}
_MOST = re.compile(r"\b(best|largest|biggest|most|highest|top|leading|cheapest|lowest|only|first|number one|no\.? ?1|guarantee[ds]?|always|never)\b", re.I)


def check_words(text: str, offered: list[dict[str, Any]]) -> dict[str, Any]:
    """The claim that a person's own words rest on. Words our figures do not carry are refused, with why."""
    said = clean(re.sub(r"\*\*|==|\{\{|\}\}", " ", str(text or "")), 140)
    if len(said) < 8:
        raise OutputError("Write the message in one sentence.")
    if len(clean(text, 200)) > 140:
        raise OutputError("The message is too long. Use at most 140 characters.")
    numbers = video.figures(said)
    if not numbers:
        raise OutputError("The message needs a figure from your data, so that it can be shown and checked.")
    fits = [c for c in offered if numbers <= video.figures([c["text"], c["kpi"]])]
    if not fits:
        known = [str(c["kpi"]["value"]).lstrip("+") for c in offered]
        raise OutputError(f"There is a figure in it that your data does not show. You can use: {', '.join(dict.fromkeys(known))}.")
    words = set(re.findall(r"[a-z]+", said.lower()))
    for claim in fits:
        own = set(re.findall(r"[a-z]+", claim["text"].lower()))
        if words & _DOWN and not own & _DOWN:
            continue
        if words & _UP and not own & _UP:
            continue
        if any(m.lower() not in claim["text"].lower() for m in _MOST.findall(said)):
            continue
        return {**claim, "text": said, "own_words": True}
    raise OutputError("The figure is right, but the words say something your data does not show. Use words that say the same as the figure.")


def _named(slide: Mapping[str, Any]) -> str:
    """A slide as the question names it: its title and its chart, with the money the chart is in."""
    chart = next((b["title"] for b in slide.get("blocks") or [] if b["type"] == "chart"), "")
    found = re.fullmatch(r"(.*?)(?: \(([^()]+)\))?", chart)
    return slide["title"] + (f", with the chart '{found[1]}'" + (f" in {found[2]}" if found[2] else "") if found and found[1] else "")


def question(offered: list[dict[str, Any]], offer: str = "") -> dict[str, Any]:
    """What the person is asked. It says what the slides will show, because yes covers that too."""
    dated = offered[0]["dated"]
    return {
        "question": "Which message is right to send out?",
        "about": f"Worked out from your own figures, {dated}." + (f" Your offer is added as you wrote it: {offer}" if offer else ""),
        "options": [{"id": c["id"], "label": c["text"], "hint": "The slides and the video will show: " + "; ".join(c["shows"]) + "."} for c in offered],
        "other": "Or write your own, with one of these figures in it.",
    }


# -- the slides ----------------------------------------------------------------------


def campaign_deck(view: Mapping[str, Any], claim: Mapping[str, Any], brand: Mapping[str, Any], *, offer: str = "", today: date | None = None) -> dict[str, Any]:
    """A few slides for people outside the company: the message, the figure behind it, what sells, the offer."""
    today = today or company_day.today()
    deck = _Deck(view, today)
    style, _ = brand_style(brand)
    company = style.get("name", "")
    slides: list[dict[str, Any]] = []

    def months() -> dict[str, Any] | None:
        tile = "work_by_week" if claim["figure"] == "work_by_week" else "sales_by_month"
        got = _finished(deck, tile)
        if got is None or len(got[1]) < 2:
            return None
        figure, points, scale = got
        last, value = points[-1]
        unit = "Finished by week, week starting" if tile == "work_by_week" else figure.title
        kpis = [{"label": _capital(month_name(last)), **scale.tile(value), "icon": "chart-bar"}]
        if claim["figure"] == figure.id and claim["kpi"]["label"] != kpis[0]["label"]:
            kpis.insert(0, {**claim["kpi"], "icon": "trend-up"})
        shown = [p for p in points if p[0] in {step(last, -12), last}] if claim["id"] == "sales_year" else points
        chart = _columns(shown, scale, unit)
        return {
            "layout": "dashboard", "kicker": "The figure", "source": deck.source(figure),
            "blocks": [{"type": "kpis", "style": "card", "items": kpis}, chart],
        }  # fmt: skip

    def kinds() -> dict[str, Any] | None:
        figure = deck.take("sales_by_category")
        ranked = deck.ranked(figure) if figure else None
        if figure is None or not ranked or len(ranked[0]) < 2 or ranked[0][-1][1] < 0:
            return None
        rows, scale = ranked
        whole = sum((r[1] for r in rows), Decimal(0))
        share = _percent(rows[0][1], whole) if figure.row_count <= len(rows) else None
        kpis = [{"label": f"{clean(rows[0][0], 26)}, of all sales", "value": f"{share}%", "icon": "star"}] if share else []
        blocks: list[dict[str, Any]] = [{"type": "kpis", "style": "card", "items": kpis}] if kpis else []
        return {
            "layout": "dashboard" if kpis else "stack", "kicker": "What people buy", "source": deck.source(figure),
            "title": f"What sells the most: {rows[0][0]}", "blocks": [*blocks, _bars(rows[:6], scale, figure.title)],
        }  # fmt: skip

    first = kinds() if claim["figure"] == "sales_by_category" else months()
    if first is None:
        raise OutputError("The figure behind this message can no longer be drawn. Read the figures again.")
    first["title"] = claim["proof"]
    slides.append(first)
    more = months() if claim["figure"] == "sales_by_category" else kinds()
    if more is not None and claim["figure"] != "work_by_week":
        more.setdefault("title", "How each month went")
        slides.append(more)
    if offer:
        items = [{"title": offer, "text": f"An offer from {company}." if company else "Our offer to you."}]
        slides.append({"layout": "closing", "kicker": "For you", "title": "What we offer you", "items": items})
    dated = deck.dated(*[deck.figures[i] for i in deck.used])
    meta = [{"value": day_name(today), "label": "Made on"}, {"value": _capital(dated), "label": "Figures"}]
    if company:
        meta.insert(0, {"value": _say(company, 40), "label": "Company"})
    title = claim["text"]
    cover = {"layout": "cover", "kicker": _say(company, 40) or "News", "title": title, "subtitle": "In our own figures.", "meta": meta}
    return {
        "kind": "deck",
        "meta": {"title": title, "org": company, "date": day_name(today), "lang": "en"},
        "style": {"pack": outputs_deck.PACK, "seed": 3, **({"brand": style} if style else {})},
        "slides": [cover, *slides],
    }


# -- running it ----------------------------------------------------------------------


def _store() -> trail.Trails:
    return trail.current()


def start(
    space_id: str, *, offer: str = "", account_id: str = "", shape: str = "16:9", sound_id: str = "", title: str = "", who: str = "person", room: str | None = None,
) -> str:  # fmt: skip
    """Begin a campaign and give its trail. The work goes on by itself."""
    if shape not in video.SHAPES:
        raise OutputError(f"Choose one shape: {', '.join(video.SHAPES)}.")
    service = outputs.current()
    if account_id and (service.account is None or service.account(account_id) is None):
        raise OutputError("There is no customer with that id.", status=404)
    if sound_id and service.file(sound_id)["kind"] not in outputs.SOUNDS:
        raise OutputError("That file is not a sound file.")
    body = {
        "space_id": space_id, "offer": _say(offer, 90), "account_id": account_id, "shape": shape, "sound_id": sound_id,
    }  # fmt: skip
    made = _store().open("campaign", clean(title, 90) or f"Campaign, {day_name(company_day.today(), short=True)}", who, STEPS, room=room, body=body)
    service._log(who, "campaign.start", made)
    _go(made, FIGURES)
    return made


def _go(trail_id: str, first: str) -> None:
    trails = _store()
    with _lock:
        if trail_id in _running:
            raise OutputError("This campaign is working already.", status=409)
        _running.add(trail_id)
    threading.Thread(target=_run, args=(trails, outputs.current(), trail_id, first), daemon=True, name="campaign").start()


def _run(trails: trail.Trails, service: outputs.Outputs, trail_id: str, first: str) -> None:
    try:
        view = trails.get(trail_id)
        if view is None:
            return
        job = trail.Job(trails, trail_id, view["who"])
        with trail.within(job):
            for key in ORDER[ORDER.index(first) :]:
                if trails.is_stopped(trail_id):
                    return
                if not _DO[key](job, service):
                    return
    except video.Stopped:
        return
    except OutputError:
        return  # the step has said it on the trail
    except Exception:  # noqa: BLE001 - the step is marked failed; the reason is for whoever runs the server
        log.exception("campaign: a step broke off")
    finally:
        with _lock:
            _running.discard(trail_id)
        trails._tell(trail_id)  # only now can a step be tried again, so the page looks once more


def _figures(job: trail.Job, service: outputs.Outputs) -> bool:
    body = job.trails.body(job.id)
    with trail.step(FIGURES) as here:
        view = outputs.fetch_view(body["space_id"])
        offered = claims(view)
        if not offered:
            raise OutputError("Your figures show nothing that went up or stands out and is safe to show outside, so there is no true message to send.")
        for claim in offered:  # drawn up now, so the question names exactly what a yes will show
            drawn = campaign_deck(view, claim, {}, offer=body["offer"])["slides"][1:]
            claim["shows"] = [_named(s) for s in drawn if s["layout"] != "closing"]
        ready = sum(1 for t in view["tiles"] if t.get("status") == "ok")
        here.fact(f"{ready} figures read, {offered[0]['dated']}")
        job.trails.keep(job.id, view=view, offered=offered)
    return True


def _message(job: trail.Job, service: outputs.Outputs) -> bool:
    """Wait for a yes. A yes given before still holds when the figures say the same words again."""
    body = job.trails.body(job.id)
    said = body.get("claim")
    if said:
        again = next((c for c in body["offered"] if c["id"] == said["id"]), None)
        if again is not None and again["text"] == said.get("rests_on"):
            job.trails.move(job.id, MESSAGE, trail.DONE, note="Your yes from before still holds: the figure is the same.")
            return True
        job.trails.keep(job.id, claim=None)
    job.trails.move(job.id, MESSAGE, trail.NEEDS_YOU, note="Say yes to the message, and the slides start.")
    return False


def answer(trail_id: str, *, claim_id: str = "", words: str = "", who: str = "person") -> dict[str, Any]:
    """The person's yes to one message. Only a page a person uses may call this: no helper tool does."""
    trails = _store()
    view = _campaign(trails, trail_id)
    if next(s for s in view["steps"] if s["key"] == MESSAGE)["state"] != trail.NEEDS_YOU:
        raise OutputError("This campaign is not waiting for a message now.", status=409)
    offered = trails.body(trail_id)["offered"]
    if words:
        claim = check_words(words, offered)
    else:
        claim = next((c for c in offered if c["id"] == claim_id), None) or {}
        if not claim:
            raise OutputError("Choose one of the messages, or write your own.")
    base = next(c["text"] for c in offered if c["id"] == claim["id"])
    trails.keep(trail_id, claim={**claim, "rests_on": base, "by": who})
    if view["title"].startswith("Campaign, "):
        trails.rename(trail_id, f"Campaign: {claim['text']}")
    trails.stop(trail_id, False)
    with trail.within(trail.Job(trails, trail_id, view["who"])), trail.step(MESSAGE, who=who) as here:
        here.fact(claim["text"])
    outputs.current()._log(who, "campaign.message", trail_id)
    _go(trail_id, SLIDES)
    return trails.get(trail_id) or {}


def _slides(job: trail.Job, service: outputs.Outputs) -> bool:
    body = job.trails.body(job.id)
    if not body.get("claim"):
        raise OutputError("Agree the message first.", status=409)
    with trail.step(SLIDES) as here:
        spec = campaign_deck(body["view"], body["claim"], service.brand(), offer=body["offer"])
        file, _ = service.keep_deck(spec, job.who, body["space_id"], here)
        job.trails.keep(job.id, deck=file["id"], video=None, email=None)
    return True


def _video(job: trail.Job, service: outputs.Outputs) -> bool:
    body = job.trails.body(job.id)
    if not body.get("deck"):
        raise OutputError("Make the slides first.", status=409)
    made = service.video(body["deck"], body["shape"], sound_id=body["sound_id"], who=job.who, stop=lambda: job.trails.is_stopped(job.id))
    job.trails.keep(job.id, video=made["file"]["id"], email=None)
    return True


def _email(job: trail.Job, service: outputs.Outputs) -> bool:
    body = job.trails.body(job.id)
    if not body.get("deck") or not body.get("video"):
        raise OutputError("Make the slides and the video first.", status=409)
    with trail.step(EMAIL) as here:
        facts = dict((service.account(body["account_id"]) if service.account and body["account_id"] else None) or {})
        files, said = _fitting(service, job, body["deck"], body["video"])
        company = service.brand()["name"]
        subject, text = write(body["claim"], facts, files, offer=body["offer"], company=company)
        to = clean(facts.get("email"), 254)
        raw = outputs.build_mail(subject, text, to, [(f["name"], f["kind"], service.path(f["id"]).read_bytes()) for f in files])
        here.checking("Reading the draft back, with its files")
        wanted = [(f["name"], hashlib.sha256(service.path(f["id"]).read_bytes()).hexdigest()) for f in files]
        if outputs.attached(raw) != wanted:
            raise OutputError("The files in the draft are not the ones that were made, so it was not kept.", status=502)
        draft = service._keep("eml", f"Email draft {clean(facts.get('name'), 40) or 'campaign'}", raw, job.who, body["space_id"])
        for f in files:
            here.fact(f"Attached: {f['name']}, {outputs.size_words(f['size'])}")
        for note in said:
            here.fact(note)
        if not to:
            here.fact("There is no address on it yet. Add one before you send.")
        link = _to_mail_page(to, subject, text, [f["id"] for f in files], job.who, here, agreed(body["claim"], body["offer"]))
        job.trails.keep(job.id, email={"id": draft["id"], "files": [f["id"] for f in files], "subject": subject, "to": to, "link": link})
    return True


def agreed(claim: Mapping[str, Any], offer: str = "") -> list[Any]:
    """What the person said yes to, as the source of the figures in the mail: the message, the figure behind it, its date and the offer. Nothing else."""
    from CortexOS.crew.mail_draft import Source

    said = [claim["text"], claim.get("rests_on") or "", claim["proof"], f"{claim['kpi']['label']}: {claim['kpi']['value']}", claim["dated"], offer]
    return [Source("agreed", f"the message you agreed, {claim['dated']}", "\n".join(s for s in said if s), True, f"#/numbers?figure={claim['figure']}")]


def _to_mail_page(to: str, subject: str, text: str, files: list[str], who: str, here: trail.Step, sources: list[Any]) -> str:
    """Hand the draft to the Mail page when there is one. The mail file stays, so a refusal loses nothing."""
    hand = _mail or _mail_part(sources)
    if hand is None:
        return ""
    try:
        said = hand(to, subject, text, files, who)
    except Exception as exc:  # noqa: BLE001 - the draft exists as a file either way
        log.warning("campaign: the mail page did not take the draft: %s", type(exc).__name__)
        said = ""
    found = re.search(r"#/mail/[A-Za-z0-9_-]+", said or "")
    if not found:
        reason = clean((said or "").removeprefix("DENIED:"), 200)
        here.fact("The Mail page did not take this draft, so open the mail file instead." + (f" It said: {reason}" if reason else ""))
        return ""
    return found[0]


def _mail_part(sources: list[Any]) -> Mail | None:
    """The Mail page of this copy, or nothing where mail was never set up."""
    from CortexOS.crew import mail

    if mail._root is None:
        return None

    def hand(to: str, subject: str, body: str, files: list[str], who: str) -> str:
        try:
            return mail.draft_for_job(to, subject, body, files, who, sources)
        except mail.MailError as exc:
            return str(exc)

    return hand


def _fitting(service: outputs.Outputs, job: trail.Job, deck_id: str, video_id: str) -> tuple[list[dict[str, Any]], list[str]]:
    """The files one mail can carry, and what was done to make them fit. Nothing is left out in silence."""
    limit, deck, film = mail_limit(), service.file(deck_id), service.file(video_id)
    most = outputs.size_words(limit)
    if deck["size"] + film["size"] <= limit:
        return [deck, film], []
    if deck["size"] < limit:
        with tempfile.TemporaryDirectory(dir=service.root, prefix="video-") as temp:
            small = Path(temp) / "small.mp4"
            if video.smaller(service.path(video_id), small, limit - deck["size"]):
                kept = service._keep("mp4", f"{film['name'].rsplit('.', 1)[0]} for mail", small.read_bytes(), job.who, film["space_id"])
                still = service.root / f"{video_id}.jpg"
                if still.is_file():
                    service._put(service.root / f"{kept['id']}.jpg", still.read_bytes())
                return [deck, service.file(kept["id"])], [f"The video is {outputs.size_words(film['size'])}. A mail carries about {most}, so a smaller copy of {outputs.size_words(kept['size'])} is attached."]
        return [deck], [f"The video is NOT attached: it is {outputs.size_words(film['size'])} and a mail carries about {most}. Share it another way, or make a shorter one."]
    if film["size"] <= limit:
        return [film], [f"The slides are NOT attached: they are {outputs.size_words(deck['size'])} and a mail carries about {most}."]
    return [], [f"Nothing is attached: the slides and the video are each more than the {most} a mail carries."]


def write(claim: Mapping[str, Any], facts: Mapping[str, Any], files: list[dict[str, Any]], *, offer: str = "", company: str = "") -> tuple[str, str]:
    """(subject, body). It says only what the figures, the person and the attached files say."""
    kinds = [f["kind"] for f in files]
    name = clean(facts.get("contact") or facts.get("name"), 80)
    with_it = {(True, True): "A short video and the slides are attached.", (True, False): "The slides are attached.", (False, True): "A short video is attached."}.get(("pptx" in kinds, "mp4" in kinds), "")
    parts = [f"Dear {name}," if name else "Hello,", claim["text"].rstrip(".") + ".", f"This is from our own figures, {claim['dated']}." + (f" {with_it}" if with_it else "")]
    if offer:
        parts.append(offer.rstrip(".") + ".")
    parts += ["If you would like to know more, just reply to this email.", "Kind regards," + (f"\n{company}" if company else "")]
    return clean(claim["text"], 120), "\n\n".join(parts) + "\n"


def _send(job: trail.Job, service: outputs.Outputs) -> bool:
    job.trails.move(job.id, SEND, trail.NEEDS_YOU, note="The draft is ready. Read it and send it yourself: Netie never sends.")
    return False


_DO: dict[str, Callable[[trail.Job, outputs.Outputs], bool]] = {
    FIGURES: _figures, MESSAGE: _message, SLIDES: _slides, VIDEO: _video, EMAIL: _email, SEND: _send,
}  # fmt: skip


def _campaign(trails: trail.Trails, trail_id: str) -> dict[str, Any]:
    view = trails.get(trail_id)
    if view is None or view["kind"] != "campaign":
        raise OutputError("There is no campaign with that id.", status=404)
    return view


def again(trail_id: str, key: str, who: str = "person") -> dict[str, Any]:
    """Do one step again. What came before it stays; what was made from its old result is made anew."""
    trails = _store()
    view = trails.get(trail_id)
    if view is None:
        raise OutputError("There is no job with that id.", status=404)
    if view["kind"] == "video" and view["state"] not in trail.OPEN:
        body = trails.body(trail_id)
        if body.get("deck"):
            return _run_video(trails, trail_id, body, view["who"])
    if view["kind"] != "campaign":
        raise OutputError("This job cannot be tried again from here. Ask for it once more.", status=409)
    if key not in ORDER or key in {MESSAGE, SEND}:
        raise OutputError("Choose one step to do again: figures, slides, video or email.")
    if trail_id in _running:
        raise OutputError("This campaign is working. Stop it first.", status=409)
    before = {s["key"]: s["state"] for s in view["steps"][: ORDER.index(key)]}
    missing = next((k for k, state in before.items() if state != trail.DONE), None)
    if missing:
        raise OutputError(f"The step before it is not done: {dict((s[0], s[1]) for s in STEPS)[missing].lower()}.", status=409)
    trails.stop(trail_id, False)
    for later in ORDER[ORDER.index(key) + 1 :]:
        if later == MESSAGE:
            continue
        trails.move(trail_id, later, trail.WAITING, note="Waits for the step before it.", came="[]", started_at=None, ended_at=None, reached_at=None)
    outputs.current()._log(who, "campaign.again", trail_id, step=key)
    _go(trail_id, key)
    return trails.get(trail_id) or {}


def stop(trail_id: str, who: str = "person") -> dict[str, Any]:
    """End it. Finished steps and their files stay."""
    trails = _store()
    view = trails.get(trail_id)
    if view is None:
        raise OutputError("There is no job with that id.", status=404)
    if view["state"] not in trail.OPEN:
        raise OutputError("This job is over already.", status=409)
    if view["kind"] not in {"campaign", "video"}:
        raise OutputError("This job is almost done and cannot be stopped.", status=409)
    trails.stop(trail_id)
    outputs.current()._log(who, "campaign.stop", trail_id)
    return trails.get(trail_id) or {}


def sent(trail_id: str, note: str, who: str = "person") -> dict[str, Any]:
    """The mail is out. ``note`` says who knows it: the Mail page that read it back, or the person."""
    trails = _store()
    view = _campaign(trails, trail_id)
    if next(s for s in view["steps"] if s["key"] == SEND)["state"] != trail.NEEDS_YOU:
        raise OutputError("There is no draft waiting to be sent here.", status=409)
    with trail.within(trail.Job(trails, trail_id, view["who"])), trail.step(SEND, who=who) as here:
        here.fact(note)
    return trails.get(trail_id) or {}


def mail_sent(draft_id: Any) -> bool:
    """The Mail page calls this after it has read a mail back from Sent."""
    want = f"#/mail/draft-{draft_id}"
    trails = _store()
    for view in trails.find(kind="campaign", limit=200):
        if view["state"] == trail.NEEDS_YOU and (trails.body(view["id"]).get("email") or {}).get("link") == want:
            sent(view["id"], "Sent from the Mail page.")
            return True
    return False


# -- a video by itself ------------------------------------------------------------------


def start_video(deck_id: str = "", shape: str = "16:9", *, sound_id: str = "", who: str = "person", room: str | None = None) -> str:
    """Begin a video of a deck, the newest one when none is named. Gives its trail."""
    service = outputs.current()
    if shape not in video.SHAPES:
        raise OutputError(f"Choose one shape: {', '.join(video.SHAPES)}.")
    found = re.search(r"[0-9a-f]{32}", str(deck_id or ""))
    if deck_id and not found:
        raise OutputError("That is not the id of slides made here.", status=404)
    deck = service.file(found[0]) if found else next((f for f in service.files(400) if f["kind"] == "pptx"), None)
    if deck is None:
        raise OutputError("There are no slides yet. Make the slides first.", status=409)
    made = video.script(service.spec(deck["id"]), shape, company=service.brand()["name"])  # a deck it cannot film is refused now
    video.ffmpeg()
    trails = _store()
    body = {"deck": deck["id"], "shape": shape, "sound_id": sound_id, "seconds": made["seconds"]}
    trail_id = trails.open("video", f"Video of {deck['name'].rsplit('.', 1)[0]}", who, [(VIDEO, "Make the video", "video")], room=room, body=body)
    _run_video(trails, trail_id, body, who)
    return trail_id


def _run_video(trails: trail.Trails, trail_id: str, body: dict[str, Any], who: str) -> dict[str, Any]:
    service = outputs.current()
    with _lock:
        if trail_id in _running:
            raise OutputError("This video is being made already.", status=409)
        _running.add(trail_id)
    trails.stop(trail_id, False)

    def work() -> None:
        try:
            with trail.within(trail.Job(trails, trail_id, who)):
                service.video(body["deck"], body["shape"], sound_id=body["sound_id"], who=who)
        except (OutputError, video.Stopped):
            pass
        except Exception:  # noqa: BLE001 - the trail says it failed
            log.exception("video: it broke off")
        finally:
            with _lock:
                _running.discard(trail_id)
            trails._tell(trail_id)

    threading.Thread(target=work, daemon=True, name="video").start()
    return trails.get(trail_id) or {}


# -- what the page and the helpers read -----------------------------------------------------


def _lost(view: dict[str, Any]) -> dict[str, Any]:
    """A job that nobody runs any more, between two steps: the program stopped there."""
    old = time.time() - datetime.fromisoformat(view["changed_at"]).timestamp() > trail.GONE_S
    if view["kind"] not in {"campaign", "video"} or view["state"] != trail.WAITING or view["id"] in _running or not old:
        return view
    key = next(s["key"] for s in view["steps"] if s["state"] == trail.WAITING)
    _store().move(view["id"], key, trail.UNKNOWN, note=trail.LOST)
    return _store().get(view["id"]) or view


def shown(view: dict[str, Any]) -> dict[str, Any]:
    """A trail with its files, its question and what the person may press."""
    view = _lost(view)
    service, body = outputs.current(), _store().body(view["id"])
    for one in view["steps"]:
        came = []
        for item in one["came"]:
            if item["kind"] == "file":
                try:
                    came.append({"kind": "file", "file": service.file(item["id"])})
                except OutputError:
                    came.append({"kind": "fact", "text": "The file is not here any more."})
            else:
                came.append(item)
        one["came"] = came
        one["engine_name"] = trail.ENGINES.get(one["engine"], one["engine"])
    state = {s["key"]: s["state"] for s in view["steps"]}
    view["can_stop"] = view["kind"] in {"campaign", "video"} and view["state"] in trail.OPEN
    view["again"] = []
    if view["id"] not in _running and view["kind"] == "campaign":
        keys = [s["key"] for s in view["steps"]]
        view["again"] = [k for i, k in enumerate(keys) if k not in {MESSAGE, SEND} and all(state[b] == trail.DONE for b in keys[:i]) and state[k] != trail.WAITING or (k == _next(view) and k not in {MESSAGE, SEND})]
    elif view["id"] not in _running and view["kind"] == "video" and view["state"] not in {trail.DONE, *trail.OPEN}:
        view["again"] = [VIDEO]
    view["ask"] = question(body["offered"], body.get("offer") or "") if state.get(MESSAGE) == trail.NEEDS_YOU and body.get("offered") else None
    mail = body.get("email")
    view["draft"] = {k: mail[k] for k in ("id", "subject", "to", "link")} if isinstance(mail, dict) and state.get(EMAIL) == trail.DONE else None
    return view


def _next(view: Mapping[str, Any]) -> str:
    """The first step that is not done in a job that has come to rest."""
    return next((s["key"] for s in view["steps"] if s["state"] != trail.DONE), "") if view["state"] in {trail.STOPPED, trail.FAILED, trail.UNKNOWN} else ""


_SAY = {
    trail.WAITING: "not started", trail.WORKING: "working now", trail.CHECKING: "being checked now", trail.DONE: "done", trail.FAILED: "FAILED",
    trail.NEEDS_YOU: "waiting for the person", trail.STOPPED: "stopped", trail.UNKNOWN: "NOT KNOWN",
}  # fmt: skip


def _name(who: str) -> str:
    return "the person" if who in {"person", "you"} else who.removeprefix("helper:")


def _clock(at: str | None) -> str:
    return f"{at[11:16]} UTC" if at else ""


def say(view: dict[str, Any]) -> str:
    """The trail in words, from the record alone."""
    lines = [f"{view['title']} ({view['kind']}, id {view['id']}): {_SAY[view['state']]}, last change {_clock(view['changed_at'])}."]
    if view["now"]:
        lines.append(f"Who has it now: {_name(view['now']['who'])}, at the step '{view['now']['title']}'.")
    else:
        lines.append("Nobody is working on it now.")
    for one in view["steps"]:
        line = f"- {one['title']}: {_SAY[one['state']]}"
        if one["state"] == trail.DONE:
            line += f" at {_clock(one['ended_at'])} by {_name(one['who'])}" + (f", in {one['seconds']:.0f} s" if one["seconds"] and one["engine"] != "you" else "")
        elif one["progress"]:
            line += f", {100 * one['progress']['done'] // one['progress']['whole']}% of the pictures drawn, for {one['seconds']:.0f} s so far"
        if one["engine"] in {"DMS", "deck-engine"} and one["state"] != trail.WAITING:
            line += f". {trail.ENGINES[one['engine']][:1].upper()}{trail.ENGINES[one['engine']][1:]} has {'answered at ' + _clock(one['reached_at']) if one['reached_at'] else 'NOT answered yet'}"
        if one["note"] and one["state"] != trail.DONE:
            line += f". {one['note']}"
        lines.append(line)
        lines += [f"    {c['file']['name']} ({c['file']['url']})" if c["kind"] == "file" else f"    {c['text']}" for c in one["came"]]
    return "\n".join(lines)


def answers(view: dict[str, Any]) -> str:
    """The three questions people ask, each with yes or no."""
    steps = {s["key"]: s for s in view["steps"]}
    out = []
    if s := steps.get(SLIDES):
        out.append(f"Has it reached deck-engine: {'yes' if s['reached_at'] else 'no'}. Slides finished: {'yes' if s['state'] == trail.DONE else 'no'}.")
    if s := steps.get(VIDEO):
        out.append(f"Video finished: {'yes' if s['state'] == trail.DONE else 'no'}.")
    if (s := steps.get(EMAIL)) and view["kind"] == "campaign":
        held = _attached_kinds(view["id"]) if s["state"] == trail.DONE else set()
        out.append(f"Attached to the email draft: slides {'yes' if 'pptx' in held else 'no'}, video {'yes' if 'mp4' in held else 'no'}.")
        out.append(f"Sent: {'yes' if steps[SEND]['state'] == trail.DONE else 'no'}.")
    return "\n".join(out)


def _attached_kinds(trail_id: str) -> set[str]:
    """Read from the draft file itself, not from what we meant to put in it."""
    service, mail = outputs.current(), _store().body(trail_id).get("email") or {}
    try:
        return {name.rsplit(".", 1)[-1] for name, _ in outputs.attached(service.path(mail["id"]).read_bytes())}
    except (KeyError, OutputError, OSError):
        return set()


def where(about: str = "", room: str = "") -> str:
    trails, asked = _store(), clean(about, 200)
    found = re.search(r"[0-9a-f]{32}", asked)
    rows = [v for v in [trails.get(found[0])] if v] if found else trails.find(limit=60)
    if asked and not found:
        words = {w for w in re.findall(r"\w{3,}", asked.lower()) if w not in {"the", "where", "has", "job", "now", "you", "who"}}
        scored = [(len(words & set(re.findall(r"\w{3,}", f"{v['title']} {v['kind']}".lower()))), v) for v in rows]
        rows = [v for n, v in sorted(scored, key=lambda p: -p[0]) if n] or rows
    if not found and not asked:
        rows.sort(key=lambda v: (v["state"] not in trail.OPEN, v["room"] != room if room else False))
    if not rows:
        return "The record holds no job yet. Nothing was started."
    first = shown(rows[0])
    text = say(first)
    told = answers(first)
    others = [f"- {v['title']}: {_SAY[v['state']]}" for v in rows[1:6]]
    return "From the record of what really ran:\n" + (told + "\n" if told else "") + text + ("\nOther jobs:\n" + "\n".join(others) if others else "")


def run_tool(name: str, args: Mapping[str, Any], who: str) -> str:
    """The three helper tools. None of them can say yes for the person, send or post."""
    try:
        if name == "where_is":
            return where(str(args.get("about") or ""), trail._room.get())
        if outputs.PRIVATE_TO.get() and signin.enabled():
            return "DENIED: a job is seen by the whole company, and this is a private thread. Ask for it in the company room, called Everyone in Chat."
        shape = str(args.get("shape") or "16:9")
        if name == "make_video":
            if args.get("file_id") and not outputs.current().seen_by((re.search(r"[0-9a-f]{32}", str(args["file_id"])) or [""])[0], outputs.giver()):
                return "DENIED: There is no file with that id."
            made = start_video(str(args.get("file_id") or ""), shape, who=who)
            seconds = _store().body(made)["seconds"]
            return f"Started, not finished: a video of about {seconds:.0f} seconds. The strip at the top of the chat shows it, so one short sentence to the person is enough. Ask where_is (about {made}, an id that means nothing to the person) for how far it is, and do not say it is done before that says so."
        space = os.environ.get("CREW_DMS_SPACE", "").strip()
        if not space:
            return "DENIED: no business data is connected yet"
        made = start(space, offer=str(args.get("offer") or ""), account_id=str(args.get("account_id") or ""), shape=shape, who=who)
        return (
            f"Started, not finished (for where_is: {made}, an id that means nothing to the person). It reads the figures now, then the strip at the top of the chat asks the person to choose the message. "
            "Only the person can say yes. The slides, the video and the email draft follow by themselves. Nothing is sent. The strip shows all of this, so answer with one short sentence: what to press there."
        )
    except OutputError as exc:
        return f"DENIED: {exc}" + "".join(f"\n- {r}" for r in exc.reasons)

