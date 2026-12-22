"""Work map: consent, privacy rules, and finding jobs in one invented worker's month.

The worker, Mei Tan, does not exist. Two jobs are planted (a Friday slide report
and a month-end stock merge); everything else is noise or private.
"""

from __future__ import annotations

import json
import random
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from CortexOS.crew import work_map as wm
from CortexOS.crew.server import create_app

SG = timezone(timedelta(hours=8))
START, END = date(2026, 11, 2), date(2026, 12, 1)
WORK = r"C:\Work"
PRIVATE = {
    "bank": ("chrome.exe", "Zebrabank savings - Google Chrome", "https://www.zebrabank.example/acc"),
    "health": ("chrome.exe", "Quokka clinic booking - Google Chrome", "https://quokkaclinic.example/x"),
    "vault": ("KeePassXC.exe", "wombatvault.kdbx - KeePassXC", ""),
    "chat": ("WhatsApp.exe", "Narwhal family group", ""),
    "secret tab": ("chrome.exe", "Axolotl gifts - Google Chrome (Incognito)", ""),
    "own word": ("EXCEL.EXE", "Pangolin wedding budget.xlsx - Excel", ""),
}
# What Mei ticked as work. Every other site is only counted.
SITES = [
    "sales.portal.example", "stock.supplier.example", "orders.example", "sales.example", "site.example",
    *(f"{s}.example" for s in ("news", "maps", "wiki", "forum", "weather")),
    *(f"s{n}.example" for n in range(50)),
]
TRACES = ("zebrabank", "quokka", "wombat", "narwhal", "axolotl", "pangolin", "okapi", "tapir")


class Clock:
    def __init__(self, when: datetime) -> None:
        self.when = when

    def __call__(self) -> datetime:
        return self.when


def at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=SG)


class Recorder:
    """Builds an export in ActivityWatch's own shape."""

    def __init__(self) -> None:
        self.window: list[dict[str, Any]] = []
        self.web: list[dict[str, Any]] = []
        self.afk: list[dict[str, Any]] = []
        self.now = at(START, 9)

    @staticmethod
    def _event(when: datetime, secs: float, data: dict[str, Any]) -> dict[str, Any]:
        stamp = when.astimezone(timezone.utc).isoformat()
        return {"timestamp": stamp, "duration": secs, "data": data}

    def use(self, minutes: float, app: str, title: str, url: str = "", incognito: Any = False) -> None:
        self.window.append(self._event(self.now, minutes * 60, {"app": app, "title": title}))
        if url:
            data = {"url": url, "title": title, "audible": False, "incognito": incognito}
            self.web.append(self._event(self.now, minutes * 60, data))
        self.now += timedelta(minutes=minutes)

    def away(self, minutes: float) -> None:
        self.afk.append(self._event(self.now, minutes * 60, {"status": "afk"}))
        self.now += timedelta(minutes=minutes)

    def export(self) -> dict[str, Any]:
        def bucket(name: str, kind: str, events: list[dict[str, Any]]) -> dict[str, Any]:
            return {
                "id": name, "type": kind, "client": name, "hostname": "PC", "events": events[::-1],
                "created": "2026-11-01T00:00:00+00:00",
            }

        return {
            "buckets": {
                "aw-watcher-window_PC": bucket("aw-watcher-window_PC", "currentwindow", self.window),
                "aw-watcher-afk_PC": bucket("aw-watcher-afk_PC", "afkstatus", self.afk),
                "aw-watcher-web-chrome": bucket("aw-watcher-web-chrome", "web.tab.current", self.web),
            }
        }


def workdays() -> list[date]:
    days = [START + timedelta(days=i) for i in range((END - START).days + 1)]
    return [d for d in days if d.weekday() < 5]


def noise(rec: Recorder, rng: random.Random, count: int) -> None:
    for _ in range(count):
        pick = rng.random()
        mins = rng.uniform(1, 9)
        if pick < 0.3:
            rec.use(mins, "OUTLOOK.EXE", f"Okapi subject {rng.random()} - Outlook")
        elif pick < 0.5:
            site = rng.choice(["news", "maps", "wiki", "forum", "weather"])
            rec.use(mins, "chrome.exe", f"{site} - Google Chrome", f"https://{site}.example/p?q=tapir")
        elif pick < 0.62:
            rec.use(mins, "notepad.exe", "notes.txt - Notepad")
        elif pick < 0.75:
            name = rng.choice(["Leave form", "Price check", "Team lunch", "Seating plan"])
            rec.use(mins, "EXCEL.EXE", f"{name}.xlsx - Excel")
        elif pick < 0.85:
            word = "".join(rng.choices("abcdefghij", k=7))
            rec.use(mins, "WINWORD.EXE", f"{word}.docx - Word")
        else:
            rec.use(mins, "explorer.exe", "Downloads")


def month(seed: int = 7) -> dict[str, Any]:
    rng = random.Random(seed)
    rec = Recorder()
    for day in workdays():
        rec.now = at(day, 9, rng.randrange(20))
        noise(rec, rng, 8)
        if day in {date(2026, 11, 26), date(2026, 11, 27), date(2026, 11, 30)}:
            rec.away(15)
            rec.now = max(rec.now, at(day, 11))
            noise(rec, rng, 1)
            for shop in ("North", "South"):
                rec.use(4, "chrome.exe", "Stock - Google Chrome", "https://stock.supplier.example/dl?t=tapir")
                rec.use(6, "EXCEL.EXE", f"stock raw {shop} {day:%Y%m%d}.csv - Excel")
            rec.use(25, "EXCEL.EXE", f"Stock merged {day:%b %Y}.xlsx - Excel")
        rec.away(60)
        rec.now = max(rec.now, at(day, 13, rng.randrange(20)))
        noise(rec, rng, 6)
        for app, title, url in PRIVATE.values():
            rec.use(2, app, title, url)
        rec.away(20)
        if day.weekday() == 4:
            rec.now = max(rec.now, at(day, 15, rng.randrange(15)))
            noise(rec, rng, 2)
            week = day.isocalendar()[1]
            rec.use(5, "chrome.exe", "Sales - Google Chrome", "https://sales.portal.example/export?u=tapir")
            rec.use(20, "EXCEL.EXE", f"sales week {week}.xlsx  -  Saved - Excel")
            rec.use(35, "POWERPNT.EXE", f"Weekly Report W{week} v2.pptx - PowerPoint")
            rec.use(3, "EXCEL.EXE", f"sales week {week}.xlsx - Excel")
            rec.use(10, "POWERPNT.EXE", f"Weekly Report W{week} v2.pptx - PowerPoint")
            rec.use(4, "OUTLOOK.EXE", "Okapi weekly report - Message")
            rec.away(12)
        noise(rec, rng, 5)
    return rec.export()


def listing() -> dict[str, Any]:
    files = []
    for path in (
        rf"{WORK}\Sales\Raw\sales week 45.xlsx", rf"{WORK}\Sales\Raw\sales week 46.xlsx",
        rf"{WORK}\Sales\Reports\Weekly Report W45 v2.pptx",
        rf"{WORK}\Stock\Raw\stock raw North 20261126.csv",
        rf"{WORK}\Stock\Stock merged Nov 2026.xlsx",
        rf"{WORK}\Admin\Pangolin list.xlsx", rf"{WORK}\Admin\okapi payslip.pdf",
        r"C:\Home\tapir.docx", rf"{WORK}\..\Home\tapir.docx",
    ):
        files.append({"path": path, "size": 1000, "modified": "2026-11-27T04:00:00Z", "ext": ".x"})
    return {"files": files}


def consent(**changes: Any) -> dict[str, Any]:
    body = {
        "name": "Mei Tan", "seen_by": "nobody", "purpose": "find work a helper can take over",
        "start": START.isoformat(), "end": END.isoformat(), "folders": [WORK],
        "excluded": ["pangolin"], "agreed": True, "work_sites": SITES,
    }
    return {**body, **changes}


@pytest.fixture()
def book(tmp_path: Path) -> SimpleNamespace:
    clock = Clock(at(START, 8))
    maker = wm.WorkMap(tmp_path / "work_map.db", now=clock)
    person = maker.add_person(consent())["id"]
    clock.when = at(END, 18)
    return SimpleNamespace(wm=maker, id=person, clock=clock, path=tmp_path / "work_map.db")


def put(book: SimpleNamespace, data: Any, kind: str = "activitywatch") -> dict[str, Any]:
    return book.wm.import_data(book.id, kind, json.dumps(data).encode())


def one(app: str, title: str, when: datetime | None = None, secs: float = 60) -> dict[str, Any]:
    rec = Recorder()
    rec.now = when or at(START, 10)
    rec.use(secs / 60, app, title)
    return rec.export()


def on_disk(path: Path) -> str:
    """Every byte SQLite keeps, side files included, in lower case."""
    return b"".join(p.read_bytes() for p in path.parent.glob(path.name + "*")).decode("latin-1").lower()


# -- consent ---------------------------------------------------------------


def test_nothing_is_accepted_without_a_consent_record(tmp_path: Path) -> None:
    book = wm.WorkMap(tmp_path / "w.db", now=Clock(at(START, 8)))
    with pytest.raises(wm.WorkMapError, match="no consent record"):
        book.import_data("nobody", "activitywatch", json.dumps(month()).encode())
    with pytest.raises(wm.WorkMapError, match="has to agree first"):
        book.add_person(consent(agreed=False))
    assert book.people() == []


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"name": " "}, "whose work"),
        ({"seen_by": ""}, "who else can see it"),
        ({"purpose": None}, "what it is for"),
        ({"end": "2026-12-03"}, "31 days"),
        ({"end": "2026-11-01"}, "before the start"),
        ({"start": "soon"}, "start and an end date"),
        ({"start": "2026-10-10", "end": "2026-10-20"}, "already passed"),
        ({"folders": ["C:\\"]}, "too wide"),
        ({"tz": "Moon/Base"}, "not a time zone"),
    ],
)
def test_a_consent_record_must_be_complete(tmp_path: Path, changes: dict[str, Any], says: str) -> None:
    book = wm.WorkMap(tmp_path / "w.db", now=Clock(at(START, 8)))
    with pytest.raises(wm.WorkMapError, match=says):
        book.add_person(consent(**changes))
    assert book.people() == []


def test_import_is_refused_before_after_and_while_paused(book: SimpleNamespace) -> None:
    data = one("EXCEL.EXE", "a plan.xlsx - Excel")
    book.clock.when = at(END + timedelta(days=1), 0)
    with pytest.raises(wm.WorkMapError, match="ended on 2026-12-01. Nothing was stored"):
        put(book, data)
    book.clock.when = at(START - timedelta(days=1), 12)
    with pytest.raises(wm.WorkMapError, match="starts on 2026-11-02"):
        put(book, data)
    book.clock.when = at(END, 12)
    book.wm.update_person(book.id, {"paused": True})
    with pytest.raises(wm.WorkMapError, match="paused, so nothing was stored"):
        put(book, data)
    assert book.wm.rows(book.id)["total"] == 0


def test_time_spent_paused_stays_out_after_resuming(book: SimpleNamespace) -> None:
    book.clock.when = at(START, 9)
    book.wm.update_person(book.id, {"paused": True})
    book.clock.when = at(START, 12)
    book.wm.update_person(book.id, {"paused": False})
    book.clock.when = at(END, 12)
    assert put(book, one("EXCEL.EXE", "during pause.xlsx - Excel"))["dropped_by_rule"] == {"while paused": 1}
    assert put(book, one("EXCEL.EXE", "after pause.xlsx - Excel", at(START, 13)))["kept"] == 1


def test_only_the_agreed_dates_are_kept(book: SimpleNamespace) -> None:
    for when in (at(START, 0) - timedelta(minutes=5), at(END + timedelta(days=1), 0)):
        out = put(book, one("EXCEL.EXE", "plan.xlsx - Excel", when))
        assert out == {"kept": 0, "already_here": 0, "dropped_by_rule": {"outside the agreed dates": 1}}


# -- privacy ---------------------------------------------------------------


def assert_no_trace(book: SimpleNamespace) -> None:
    """Looks at the file on disk, not at an answer that could be filtered."""
    text = on_disk(book.path)
    assert "stock merged" in text  # the look itself works
    consented = text.replace('["pangolin"]', "")
    assert [w for w in TRACES if w in consented] == []


def test_private_items_leave_no_trace(book: SimpleNamespace) -> None:
    out = put(book, month())
    files = put(book, listing(), "files")
    assert_no_trace(book)
    days = len(workdays())
    dropped = out["dropped_by_rule"]
    # Two watchers saw the bank and the clinic; one saw the own-list file.
    # A browser window that touches one of those is dropped with it, so there may be a few more.
    assert 4 * days <= dropped["banking or health"] <= 5 * days
    assert dropped["on your do-not-record list"] == days
    assert dropped["passwords"] == dropped["personal chat"] == dropped["private window"] == days
    assert files["kept"] == 5
    assert files["dropped_by_rule"] == {
        "banking or health": 1, "on your do-not-record list": 1, "outside the agreed folders": 2,
    }
    rows = book.wm.rows(book.id, limit=1000)["rows"]
    assert {r["app"] for r in rows if r["kind"] == "window"} == {
        "Outlook", "Chrome", "notepad", "Excel", "Word", "PowerPoint", "File Explorer",
    }
    assert all("/" not in r["host"] and "?" not in r["host"] for r in rows if "host" in r)


def test_the_no_trace_check_fails_when_the_word_rule_is_off(
    book: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(wm, "_word_rule", lambda *_: "")
    book.wm.update_person(book.id, {"work_sites": [*SITES, "zebrabank.example"]})
    put(book, month())
    with pytest.raises(AssertionError, match="zebrabank"):
        assert_no_trace(book)


@pytest.mark.parametrize(
    ("app", "title"),
    [
        ("OUTLOOK.EXE", "okapi contract.docx - Message"),
        ("ms-teams.exe", "okapi | plan.xlsx | Microsoft Teams"),
        ("slack", "okapi - plan.xlsx"),
        ("firefox.exe", "okapi plan.xlsx - Mozilla Firefox"),
        ("notepad++.exe", r"C:\Home\okapi.txt - Notepad++"),
        ("saplogon.exe", "okapi overview"),
    ],
)
def test_app_and_minutes_only(book: SimpleNamespace, app: str, title: str) -> None:
    assert put(book, one(app, title))["kept"] == 1
    (row,) = book.wm.rows(book.id)["rows"]
    assert set(row) == {"kind", "seconds", "app", "size", "when"} and row["seconds"] == 60
    assert "okapi" not in on_disk(book.path)


@pytest.mark.parametrize(
    ("app", "title", "why"),
    [
        ("1Password.exe", "All items", "passwords"),
        ("EXCEL.EXE", "server PASSWORDS.xlsx - Excel", "passwords"),
        ("EXCEL.EXE", "Pass\u200bwords.xlsx - Excel", "passwords"),
        ("EXCEL.EXE", "\uff30\uff21\uff2e\uff27\uff2f\uff2c\uff29\uff2e.xlsx - Excel", "on your do-not-record list"),
        ("EXCEL.EXE", "DBS_statement.xlsx - Excel", "banking or health"),
        ("WINWORD.EXE", "\u75c5\u5386.docx - Word", "banking or health"),
        ("msedge.exe", "New tab - [InPrivate] - Microsoft Edge", "private window"),
        ("Telegram.exe", "Ann", "personal chat"),
        ("chrome.exe", "WhatsApp Web - Google Chrome", "personal chat"),
        ("LockApp.exe", "Lock screen", "screen locked"),
    ],
)
def test_default_rules(book: SimpleNamespace, app: str, title: str, why: str) -> None:
    out = put(book, one(app, title))
    assert out == {"kept": 0, "already_here": 0, "dropped_by_rule": {why: 1}}


def test_private_tabs_hide_the_browser_window_too(book: SimpleNamespace) -> None:
    rec = Recorder()
    rec.use(5, "chrome.exe", "Gifts - Google Chrome", "https://okapi.example", incognito=True)
    rec.use(5, "chrome.exe", "Mail - Google Chrome", "https://user:tapir@site.example:8/p#x")
    out = put(book, rec.export())
    assert out["dropped_by_rule"] == {"private window": 3}  # they touch, so both windows go
    assert [r["host"] for r in book.wm.rows(book.id)["rows"]] == ["site.example"]
    assert "tapir" not in on_disk(book.path)


def test_a_short_own_word_does_not_hide_other_words(book: SimpleNamespace) -> None:
    book.wm.update_person(book.id, {"excluded": ["hr"]})
    assert put(book, one("chrome.exe", "x"))["kept"] == 1
    assert put(book, one("EXCEL.EXE", "HR_plan.xlsx - Excel"))["kept"] == 0


def test_a_new_word_also_removes_what_was_stored(book: SimpleNamespace) -> None:
    put(book, one("EXCEL.EXE", "Okapi plan.xlsx - Excel"))
    assert "okapi" in on_disk(book.path)
    book.wm.update_person(book.id, {"excluded": ["plan.xlsx"]})
    assert "okapi" not in on_disk(book.path)


def assert_deleted(book: SimpleNamespace) -> None:
    text = on_disk(book.path)
    assert [w for w in ("stock merged", "mei tan", "supplier.example") if w in text] == []


def test_delete_really_deletes(book: SimpleNamespace) -> None:
    put(book, month())
    put(book, listing(), "files")
    assert "mei tan" in on_disk(book.path) and "stock merged" in on_disk(book.path)
    total = book.wm.rows(book.id)["total"]
    assert book.wm.delete_person(book.id) == {"deleted": True, "rows": total}
    assert_deleted(book)
    with pytest.raises(wm.WorkMapError, match="no consent record"):
        book.wm.rows(book.id)


def test_the_delete_check_fails_on_a_plain_sqlite_delete(book: SimpleNamespace) -> None:
    import sqlite3

    put(book, month())
    db = sqlite3.connect(book.path)
    db.execute("PRAGMA secure_delete=OFF")
    db.execute("DELETE FROM rows")
    db.execute("DELETE FROM people")
    db.commit()
    db.close()
    with pytest.raises(AssertionError):
        assert_deleted(book)


def test_deleting_during_an_import_leaves_nothing(
    book: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = wm._clean_activity

    def slow(*args: Any) -> Any:
        rows = real(*args)
        book.wm.delete_person(book.id)
        return rows

    monkeypatch.setattr(wm, "_clean_activity", slow)
    with pytest.raises(wm.WorkMapError, match="no consent record"):
        put(book, month())
    assert_deleted(book)


def test_others_see_nothing_until_it_is_shared(book: SimpleNamespace) -> None:
    put(book, month())
    assert book.wm.people()[0]["share"] is False
    assert book.wm.people("other") == []
    for look in (book.wm.rows, book.wm.map, book.wm.jobs):
        with pytest.raises(wm.WorkMapError, match="not shared"):
            look(book.id, viewer="other")
    book.wm.update_person(book.id, {"share": True})
    assert len(book.wm.jobs(book.id, viewer="other")["jobs"]) == 2
    with pytest.raises(wm.WorkMapError, match="only for the person themselves"):
        book.wm.rows(book.id, viewer="other")
    book.wm.update_person(book.id, {"share": False})
    with pytest.raises(wm.WorkMapError, match="not shared"):
        book.wm.map(book.id, viewer="other")


def test_no_scores_and_no_idle_time_anywhere(book: SimpleNamespace) -> None:
    put(book, month())

    def keys(value: Any) -> set[str]:
        if isinstance(value, dict):
            return set(value) | {k for v in value.values() for k in keys(v)}
        return {k for v in value for k in keys(v)} if isinstance(value, list) else set()

    jobs = book.wm.jobs(book.id)
    shown = [jobs, book.wm.map(book.id), book.wm.people(), book.wm.rows(book.id, limit=1000)]
    shown.append(book.wm.hand_over(book.id, jobs["jobs"][0]["id"]))
    bad = re.compile(r"score|rank|productiv|idle|afk|away|focus|versus|percentile", re.I)
    assert [k for k in keys(shown) if bad.search(k)] == []
    assert "afk" not in on_disk(book.path)


# -- only what is known to be work ------------------------------------------


def visit(url: str, title: str = "Welcome") -> dict[str, Any]:
    rec = Recorder()
    rec.now = at(START, 10)
    rec.use(5, "chrome.exe", f"{title} - Google Chrome", url)
    return rec.export()


@pytest.mark.parametrize(
    "url",
    [
        "https://www.bigpayme.example/", "https://dating.example/", "https://myfaith.example/pray",
        "https://github.com.evil.example/", "https://notgithub.com/", "https://mail.yahoo.com/",
    ],
)
def test_a_site_nobody_listed_is_counted_without_its_name(book: SimpleNamespace, url: str) -> None:
    out = put(book, visit(url, "Okapi"))
    assert out["kept"] == 0 and out["dropped_by_rule"] == {"Other website": 2}  # the tab and its window
    host = url.split("/")[2]
    assert out["to_tick"] == {"apps": [], "sites": [{"name": host, "minutes": 5.0}]}
    text = on_disk(book.path)
    assert host not in text and "okapi" not in text


@pytest.mark.parametrize("app", ["Tinder.exe", "Grindr", "vlc.exe", "mynotepaddiary.exe", "\u79d8\u5bc6 notepad.exe"])
def test_an_app_nobody_listed_is_counted_without_its_name(book: SimpleNamespace, app: str) -> None:
    out = put(book, one(app, "okapi.docx"))
    assert out["kept"] == 0 and out["dropped_by_rule"] == {"Other app": 1}
    assert len(out["to_tick"]["apps"]) == 1
    assert "okapi" not in on_disk(book.path) and book.wm.rows(book.id)["total"] == 0


def test_a_known_work_site_needs_no_tick(book: SimpleNamespace) -> None:
    assert put(book, visit("https://acme.sharepoint.com/sites/x"))["kept"] == 2
    assert {r.get("host") for r in book.wm.rows(book.id)["rows"]} == {None, "acme.sharepoint.com"}


def test_a_tick_keeps_it_and_taking_it_away_removes_it(book: SimpleNamespace) -> None:
    ticks = {"work_apps": ["TillMaster"], "work_sites": [*SITES, "https://www.Till.example/login?x=1"]}
    saved = book.wm.update_person(book.id, ticks)
    assert saved["work_apps"] == ["TillMaster"] and saved["work_sites"][-1] == "till.example"
    assert put(book, one("tillmaster.exe", "day.xlsx"))["kept"] == 1
    assert put(book, visit("https://app.till.example/a"))["kept"] == 2
    assert "app.till.example" in on_disk(book.path) and "tillmaster" in on_disk(book.path)
    book.wm.update_person(book.id, {"work_apps": [], "work_sites": []})
    text = on_disk(book.path)
    assert "app.till.example" not in text and "tillmaster" not in text


@pytest.mark.parametrize(
    "ticks",
    [
        {"work_apps": ["WhatsApp"]}, {"work_apps": ["1Password.exe"]}, {"work_apps": ["ApplicationFrameHost.exe"]},
        {"work_sites": ["web.whatsapp.com"]}, {"work_sites": ["cimbclicks.com.my"]},
        {"work_sites": ["com"]}, {"work_sites": ["com.my"]}, {"work_sites": ["*.example.com"]},
    ],
)
def test_the_block_list_cannot_be_ticked_away(book: SimpleNamespace, ticks: dict[str, Any]) -> None:
    with pytest.raises(wm.WorkMapError):
        book.wm.update_person(book.id, ticks)
    with pytest.raises(wm.WorkMapError):
        book.wm.add_person(consent(**ticks))


def test_a_ticked_app_still_obeys_the_block_list(book: SimpleNamespace) -> None:
    book.wm.update_person(book.id, {"work_apps": ["TillMaster"]})
    for title in ("WhatsApp", "salary.xlsx", "Pangolin.xlsx"):
        assert put(book, one("TillMaster.exe", title))["kept"] == 0


def test_a_map_from_before_the_lists_still_opens(tmp_path: Path) -> None:
    import sqlite3

    path, clock = tmp_path / "old.db", Clock(at(START, 8))
    old = wm.WorkMap(path, now=clock)
    person = old.add_person(consent())["id"]
    with sqlite3.connect(path) as db:
        db.execute("ALTER TABLE people DROP COLUMN work_apps")
        db.execute("ALTER TABLE people DROP COLUMN work_sites")
    (seen,) = wm.WorkMap(path, now=clock).people()
    assert (seen["id"], seen["work_apps"], seen["work_sites"]) == (person, [], [])


# -- what it finds ---------------------------------------------------------


def test_the_planted_jobs_are_found(book: SimpleNamespace) -> None:
    put(book, month())
    put(book, listing(), "files")
    found = book.wm.jobs(book.id)
    weekly, monthly = found["jobs"]
    assert weekly["title"] == "Weekly report (PowerPoint)"
    assert weekly["steps"] == [
        "Open sales.portal.example in the browser",
        "Work on sales week *.xlsx in Excel",
        "Work on weekly report *.pptx in PowerPoint",
        "Use Outlook (mail or chat)",
    ]
    assert (weekly["cadence"], weekly["days"], weekly["times_seen"]) == ("weekly", ["fri"], 4)
    assert weekly["confidence"] == "seen 4 times"
    assert 72 <= weekly["minutes_each"] <= 90  # 77 planted
    assert weekly["inputs"] == ["sales.portal.example", rf"sales week *.xlsx in {WORK}\Sales\Raw"]
    assert weekly["outputs"] == [rf"weekly report *.pptx in {WORK}\Sales\Reports"]
    assert any("sales.portal.example" in b for b in weekly["blocked_by"])

    assert monthly["title"] == "Stock merged (Excel)"
    assert monthly["steps"][:3] == [
        "Open stock.supplier.example in the browser",
        "Work on stock raw north *.csv in Excel",
        "Work on stock raw south *.csv in Excel",
    ]
    assert (monthly["cadence"], monthly["times_seen"]) == ("month end", 3)
    assert 45 <= monthly["minutes_each"] <= 55  # 45 planted
    assert "1 month end seen" in monthly["cadence_why"]
    assert weekly["total_minutes"] > monthly["total_minutes"]


def test_noise_is_not_a_job(tmp_path: Path) -> None:
    """Noise alone, twelve different months of it: no job at all."""
    for seed in range(12):
        rng, rec = random.Random(seed), Recorder()
        for day in workdays():
            rec.now = at(day, 9)
            for _ in range(3):
                noise(rec, rng, 8)
                rec.away(30)
        clock = Clock(at(START, 8))
        book = wm.WorkMap(tmp_path / f"{seed}.db", now=clock)
        person = book.add_person(consent())["id"]
        clock.when = at(END, 18)
        book.import_data(person, "activitywatch", json.dumps(rec.export()).encode())
        out = book.jobs(person)
        assert [j["title"] for j in out["jobs"]] == [], seed
        assert "none is proposed" in out["note"]


def test_a_daily_job_and_thin_evidence(book: SimpleNamespace) -> None:
    rec = Recorder()
    for i, day in enumerate(workdays()[:9]):
        rec.now = at(day, 9)
        rec.use(5, "chrome.exe", "x", "https://orders.example/today")
        rec.use(10, "EXCEL.EXE", f"order list {day}.xlsx - Excel")
        if i < 2:
            rec.use(10, "WINWORD.EXE", "rare memo.docx - Word")
        rec.away(30)
        rec.use(20, "explorer.exe", "x")
    put(book, rec.export())
    out = book.wm.jobs(book.id)
    assert [(j["cadence"], j["minutes_each"], j["usual_time"]) for j in out["jobs"]] == [
        ("daily", 15.0, "09:00")
    ]
    assert out["too_thin"] == [{"file": "rare memo.docx", "days_seen": 2}]
    assert "too thin to trust" in out["note"] and "just 2 days" in out["note"]


def test_empty_map_says_so(book: SimpleNamespace) -> None:
    assert "Nothing to show yet" in book.wm.map(book.id)["note"]
    assert "Only 0 days" in book.wm.jobs(book.id)["note"]


def test_the_map_links_person_project_file_app_step(book: SimpleNamespace) -> None:
    put(book, month())
    put(book, listing(), "files")
    out = book.wm.map(book.id)
    report = next(f for f in out["files"] if f["name"] == "Weekly Report W45 v2.pptx")
    assert (report["project"], report["project_from"]) == ("Sales", "folder")
    assert report["places"] == [rf"{WORK}\Sales\Reports"]
    edges = {(e["from"], e["to"]): e for e in out["edges"]}
    assert (out["person"]["id"], "project:Sales") in edges
    assert ("project:Sales", report["id"]) in edges
    edge = edges[(report["id"], "app:PowerPoint")]
    assert edge["days_seen"] == 1 and edge["minutes"] == 45.0
    assert edge["examples"] == ["Weekly Report W45 v2.pptx"]
    assert ("app:PowerPoint", "step:PowerPoint|Work on a pptx file in PowerPoint") in edges
    ids = {n["id"] for k in ("projects", "files", "apps", "steps") for n in out[k]}
    ids.add(out["person"]["id"])
    assert all(a in ids and b in ids for a, b in edges)


def test_time_away_splits_sittings_and_is_not_counted(book: SimpleNamespace) -> None:
    data = one("EXCEL.EXE", "plan.xlsx - Excel", at(START, 9), 3 * 3600)
    rec = Recorder()
    rec.now = at(START, 10)
    rec.away(60)
    data["buckets"]["aw-watcher-afk_PC"] = rec.export()["buckets"]["aw-watcher-afk_PC"]
    put(book, data)
    assert [r["seconds"] for r in book.wm.rows(book.id)["rows"]] == [3600, 3600]


@pytest.mark.parametrize(
    ("app", "title", "name", "pattern"),
    [
        ("PowerPoint", "Weekly Report W45 v2.pptx  -  Saved - PowerPoint", "Weekly Report W45 v2.pptx", None),
        ("Excel", "Stock Nov 2026 - Excel", "Stock Nov 2026.xlsx", "stock *.xlsx"),
        ("Excel", "stock_2026-11-30 (1).xlsx [Read-Only] - Excel", "stock_2026-11-30 (1).xlsx", "stock *.xlsx"),
        ("Code", "\u25cf merge.py - tools - Visual Studio Code", "merge.py", "merge.py"),
        ("Excel", "Excel", "", None),
        ("SAP", "Stock overview", "", None),
    ],
)
def test_titles_become_file_names(app: str, title: str, name: str, pattern: str | None) -> None:
    assert wm.file_in_title(app, title) == name
    if pattern:
        assert wm.file_pattern(name) == (pattern, True)
    assert wm.file_pattern("Book1.xlsx") == ("*.xlsx", False)


# -- import ----------------------------------------------------------------


def test_bad_rows_are_counted_not_fatal(book: SimpleNamespace) -> None:
    data = one("EXCEL.EXE", "plan.xlsx - Excel")
    good = data["buckets"]["aw-watcher-window_PC"]["events"]
    good += [
        None, 7, {}, {"timestamp": "x", "duration": 1, "data": {}},
        {"timestamp": "2026-11-03T01:00:00Z", "duration": -4, "data": {"app": "a"}},
        {"timestamp": "2026-11-03T01:00:00Z", "duration": float("nan"), "data": {"app": "a"}},
        {"timestamp": "2026-11-03T01:00:00Z", "duration": 4, "data": {"title": "no app"}},
        {"timestamp": "2026-11-03T01:00:00Z", "duration": 4, "data": []},
    ]
    data["buckets"]["aw-watcher-input_PC"] = {"type": "os.hid.input", "events": [{"data": {"presses": 9}}]}
    data["buckets"]["odd"] = None
    out = put(book, data)
    assert out["kept"] == 1
    assert out["dropped_by_rule"] == {"could not be read": 8, "not a kind we use": 1}
    for body in (b"", b"not json", b"[1]", b'{"buckets": 3}', b"[" * 200_000):
        with pytest.raises(wm.WorkMapError, match="Nothing was stored|ActivityWatch export"):
            book.wm.import_data(book.id, "activitywatch", body)


def test_the_same_export_twice_adds_nothing(book: SimpleNamespace) -> None:
    first = put(book, month())
    again = put(book, month())
    assert again["kept"] == 0 and again["already_here"] == first["kept"]
    put(book, listing(), "files")
    assert put(book, listing(), "files")["already_here"] == 5


def test_powershell_listing_shapes(book: SimpleNamespace) -> None:
    item = {"path": rf"{WORK}\A\one.xlsx", "size": 1, "modified": "2026-11-05T00:00:00Z", "ext": ".xlsx"}
    for encoding in ("utf-8-sig", "utf-16"):
        book.wm.import_data(book.id, "files", json.dumps({"files": item}).encode(encoding))
    assert book.wm.rows(book.id)["total"] == 1


def test_the_file_script_never_opens_a_file() -> None:
    text = (Path(__file__).parents[2] / "scripts" / "work_map_files.ps1").read_text(encoding="ascii")
    banned = r"Get-Content|ReadAll|OpenRead|StreamReader|Invoke-|Start-|Get-FileHash|Net\.|\biex\b|http"
    assert re.search(banned, text, re.I) is None


def test_scale(book: SimpleNamespace) -> None:
    rng, rec = random.Random(3), Recorder()
    base = month()["buckets"]
    apps = [("EXCEL.EXE", "Excel"), ("WINWORD.EXE", "Word"), ("OUTLOOK.EXE", "Outlook")]
    days = workdays()
    each = 200_000 // len(days)
    for day in days:
        rec.now = at(day, 0, 1)
        for n in range(each):
            app, tail = rng.choice(apps)
            rec.use(0.1, app, f"item {'abcdefghij'[n % 10] * 4} {rng.randrange(400)}.xlsx - {tail}")
            if n % 2:
                rec.web.append(rec._event(rec.now, 5, {
                    "url": f"https://s{rng.randrange(50)}.example/{n}", "title": "t", "incognito": False,
                }))
    big = rec.export()["buckets"]
    for name, bucket in base.items():
        big[name]["events"] += bucket["events"]
    count = sum(len(b["events"]) for b in big.values())
    body = json.dumps({"buckets": big}).encode()
    assert count >= 300_000 and len(body) < wm.MAX_IMPORT
    # Processor time: wall time on a shared test machine measures its neighbours.
    begin, wall = time.process_time(), time.perf_counter()
    out = book.wm.import_data(book.id, "activitywatch", body)
    book.wm.map(book.id)
    book.wm.jobs(book.id)
    took, wall = time.process_time() - begin, time.perf_counter() - wall
    print(f"scale: {count} events, {out['kept']} rows, {took:.1f} s processor, {wall:.1f} s wall")
    assert took < 20


# -- HTTP and hand-over ----------------------------------------------------


@pytest.fixture()
def http(settings, crew_env) -> TestClient:
    with TestClient(create_app(settings)) as client:
        yield client


def test_over_http(http: TestClient) -> None:
    today = datetime.now(SG).date()
    begin, base = today - timedelta(days=29), "/crew/work-map/people"
    assert http.post(base, json=consent(agreed=False)).status_code == 422
    made = http.post(base, json=consent(start=begin.isoformat(), end=today.isoformat()))
    assert made.status_code == 200, made.text
    one_person = f"{base}/{made.json()['id']}"
    rec = Recorder()
    for i in range(4):
        rec.now = at(begin + timedelta(days=1 + 7 * i), 10)
        rec.use(5, "chrome.exe", "x", "https://sales.example/")
        rec.use(20, "POWERPNT.EXE", f"Team update {i}.pptx - PowerPoint")
        rec.away(30)
        for _ in range(3):
            rec.use(10, "notepad.exe", "x")
            rec.away(30)
    url = f"{one_person}/import"
    assert http.post(f"{base}/nope/import?kind=files", content=b"{}").status_code == 404
    assert http.post(f"{url}?kind=video", content=b"{}").status_code == 422
    assert http.post(f"{url}?kind=files", content=b" " * (wm.MAX_IMPORT + 1)).status_code == 413
    sent = http.post(f"{url}?kind=activitywatch", content=json.dumps(rec.export()))
    assert sent.status_code == 200 and sent.json()["kept"] == 24
    assert http.get(f"{one_person}/rows?limit=2&offset=1").json()["total"] == 24
    assert set(http.get(f"{one_person}/map").json()) >= {"projects", "files", "apps", "edges"}

    (job,) = http.get(f"{one_person}/jobs").json()["jobs"]
    agents = [http.get("/crew/spaces").json(), http.get("/crew/routines").json()]
    draft = http.post(f"{one_person}/jobs/{job['id']}/hand-over").json()
    assert [http.get("/crew/spaces").json(), http.get("/crew/routines").json()] == agents
    assert set(draft) == {"name", "job", "routine"}
    assert set(draft["routine"]) == {"name", "instruction", "at", "days"}
    assert draft["name"] == "Team update helper"
    assert draft["routine"]["at"] == "10:00" and draft["routine"]["days"] == job["days"]
    assert "without a yes" in draft["routine"]["instruction"]
    assert http.post(f"{one_person}/jobs/nope/hand-over").status_code == 404

    for path in ("rows", "map", "jobs"):
        assert http.get(f"{one_person}/{path}?viewer=other").status_code == 403
    assert http.get(f"{base}?viewer=other").json() == []
    assert http.patch(f"{one_person}?viewer=other", json={"share": True}).status_code == 403
    assert http.delete(f"{one_person}?viewer=other").status_code == 403
    assert http.patch(one_person, json={"paused": True}).json()["paused"] is True
    assert http.post(f"{url}?kind=activitywatch", content=b"{}").status_code == 409
    assert http.delete(one_person).json() == {"deleted": True, "rows": 24}
    assert http.get(base).json() == []


def test_month_end_hand_over_says_when_not_to_run(book: SimpleNamespace) -> None:
    put(book, month())
    monthly = next(j for j in book.wm.jobs(book.id)["jobs"] if j["cadence"] == "month end")
    routine = book.wm.hand_over(book.id, monthly["id"])["routine"]
    assert routine["days"] == ["mon", "tue", "wed", "thu", "fri"]
    assert "last 3 working days of the month" in routine["instruction"]
