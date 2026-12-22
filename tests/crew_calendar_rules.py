"""Takes each rule of the calendar out and shows that its test fails without it.

    python -m tests.crew_calendar_rules [name ...]

A copy of the code is changed, never the code itself. Each line says what was taken out and what failed. The last
line counts them; it ends with 1 when a rule can go and no test sees it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

#: What stands in for the same rule somewhere else has to go with it.
WITH = {"private in the search": ('not row["gone_at"] and self.sees(row, person)', 'not row["gone_at"]')}
ROOT = Path(__file__).resolve().parents[1]
STORE, ROUTES = "CortexOS/crew/calendar_store.py", "CortexOS/crew/calendar_routes.py"
#: name -> (file, what stands there, what stands there without the rule, the test that must fail)
RULES: dict[str, tuple[str, str, str, str]] = {
    "the lock round a booking": (STORE, 'db.execute("BEGIN IMMEDIATE")', 'db.execute("BEGIN DEFERRED")', "test_two_servers_on_one_file"),
    "the look again before a booking": (STORE, "if start not in self._free(db, page, day, day).get(day.isoformat(), []):", "if start < 0:", "test_two_visitors_at_one_moment"),
    "one booking for one page sent twice": (STORE, 'return str(again["key"])  # the same page sent twice', "pass", "test_a_booking_waits"),
    "the hour of the zone": (STORE, "at = to_utc(datetime.combine(day, wall.time()), tz)\n        if at < hi", "at = start + (day - wall.date()).days * DAY_S\n        if at < hi", "test_nine_stays_nine"),
    "the end of a repeat": (STORE, 'min(hi, date.fromisoformat(rep["last"]) if rep.get("last") else LAST_DAY)', "hi", "test_every_rule_gives"),
    "the same file twice": (STORE, 'elif old["ics_sum"].split(" ")[0] == event["ics_sum"] or not self.sees(old, me.id):', "elif False:", "test_a_file_is_looked_at_first"),
    "work done here is kept": (STORE, 'elif old["ics_sum"].split(" ")[-1] != str(old["root"]):', "elif False:", "test_what_changed_in_the_other"),
    "the most events in a file": (STORE, "if len(found) + 1 > ICS_EVENTS:", "if False:", "test_a_hostile_file"),
    "the most times in an answer": (STORE, "in found[:MAX_SHOWN]]", "in found]", "test_a_hostile_file"),
    "a zone we do not know is told": (STORE, 'self.notes[f"A time zone in the file is not one we know', 'self.notes[f"', "test_a_zone_or_a_rule"),
    "a line of its own in a file": (STORE, '.replace("\\n", "\\\\n")\n\n\ndef _stamp', "\n\n\ndef _stamp", "test_a_title_cannot_write"),
    "private is Busy": (STORE, 'return not row["private"] or (bool(me) and row["owner"] == me)', "return True", "test_a_private_event_is_busy"),
    # held twice: when it is put in the index, and once more when it is about to be shown
    "private in the search": (STORE, '"who_may_see": [r["owner"]] if r["private"] else None', '"who_may_see": None', "test_a_private_event_is_busy"),
    "the words of a private event in a filter": (STORE, "seen = self.face(row, me)\n                text", 'seen = {**row, "hidden": False}\n                text', "test_a_private_event_is_busy"),
    "a private event is its owner's to change": (STORE, "if not self.sees(row, me.id):\n            raise CalendarError(f\"This is private.", "if False:\n            raise CalendarError(f\"This is private.", "test_a_private_event_is_busy"),
    "somebody else's change": (STORE, 'if version != row["version"]:', "if False:", "test_a_stale_change"),
    "undo of somebody else": (STORE, 'if row is None or row["who_id"] != me.id:', "if row is None:", "test_a_stale_change"),
    "undo over a later change": (STORE, 'if now["root"] != item["root"]:', "if False:", "test_a_stale_change"),
    "a no taken back when the time is gone": (STORE, "self._still_free(db, new)", "pass", "test_a_booking_waits"),
    "the limit of an hour": (STORE, '["n"] >= LINK_HOUR:', '["n"] >= 10**9:', "test_limits_for_a_link"),
    "the limit of an address": (STORE, "if len(mine) >= PLACE_TRIES or", "if", "test_limits_for_a_link"),
    "the limit of those who wait": (STORE, 'if page["asked"] >= LINK_WAITING:', "if False:", "test_limits_for_a_link"),
    "whose time it is": (STORE, "if host not in ids and not own:", "if False:", "test_only_the_time_of_the_person"),
    "a password in an answer": (STORE, "out = docs_forms.check_answers(asked, given)", 'out = {q["id"]: given.get(q["id"]) or "" for q in asked}', "test_what_a_visitor_writes"),
    "a closed link": (STORE, "\"SELECT * FROM pages WHERE link = ? AND gone_at IS NULL\", (link,)).fetchone()\n            return", "\"SELECT * FROM pages ORDER BY rowid DESC LIMIT 1\").fetchone()\n            return", "test_the_page_is_off_until"),
    "who may only look": (ROUTES, "if who.role == calendar_store.VIEWER:\n            raise", "if False:\n            raise", "test_somebody_who_may_only_look"),
    "another website": (ROUTES, 'if (origin and origin.split("://", 1)[-1] != request.headers.get("host", "")) or', "if", "test_what_a_visitor_writes"),
    "markup in an answer": (ROUTES, "e, name, kind = html.escape, q", "e, name, kind = (lambda t: t), q", "test_what_a_visitor_writes"),
    "an owner opens a page": (ROUTES, 'if who.role != OWNER and (body.get("on") is True or page["host"] != who.id):', "if False:", "test_an_owner_opens_a_page"),
    "names in a private event": (STORE, 'who = json.loads(row["who"]) if store.sees(row, "") else []', 'who = json.loads(row["who"])', "test_who_is_in_a_private_event"),
    "a password in a name": (STORE, 'secret_mask.kept(_line(given.get("name"), 120, "A name"))', '_line(given.get("name"), 120, "A name")', "test_a_password_is_covered"),
    "a password on a booking page": (STORE, 'secret_mask.kept(_line(given.get("contact"), 200, "How to reach you"))', '_line(given.get("contact"), 200, "How to reach you")', "test_a_password_is_covered"),
    "a password in a reason": (STORE, 'secret_mask.kept(_line(given.get("why"), 300, "The reason"))', '_line(given.get("why"), 300, "The reason")', "test_a_password_is_covered"),
    "the most that is counted": (STORE, "                if not left:\n                    break\n", "", "test_a_year_of_a_thousand"),
    "times by adding": (STORE, "return int((seen.pop() or timedelta()).total_seconds()) if len(seen) == 1 else None", "return None", "test_a_year_of_a_thousand"),
    "adding only where the clock stands still": (STORE, "if len(seen) == 1 else None", "", "test_a_year_of_a_thousand"),
    "not told is kept": (STORE, "?, ?, 0)\",", "?, ?, 1)\",", "test_a_booking_is_told_again"),
    "told only when it came back": (STORE, "            self._deaf.add(mark)\n            return False", "            self._deaf.add(mark)\n            return True", "test_an_automation_hears"),
    "our notes in a file for a customer": (STORE, 'if row["note"] and not busy and (not outside or row.get("said_outside")):', 'if row["note"] and not busy:', "test_a_mail_is_only_written"),
}  # fmt: skip


def main() -> int:
    wanted = set(sys.argv[1:]) or set(RULES)
    missed = []
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "copy"
        copy.mkdir()
        shutil.copytree(ROOT / "CortexOS", copy / "CortexOS", ignore=shutil.ignore_patterns("__pycache__", "data"))
        (copy / "tests").mkdir()
        for name in ("conftest.py", "crew_calendar_dev.py", "test_crew_calendar.py"):
            shutil.copy(ROOT / "tests" / name, copy / "tests" / name)
        for name in ("pyproject.toml",):
            shutil.copy(ROOT / name, copy / name)
        for name, (file, there, without, test) in RULES.items():
            if name not in wanted:
                continue
            path = copy / file
            whole = path.read_text(encoding="utf-8")
            if whole.count(there) < 1:
                print(f"NOT FOUND  {name}: the code has changed, change this list too", flush=True)
                missed.append(name)
                continue
            also = WITH.get(name, ("", ""))
            assert also[0] in whole
            path.write_text(whole.replace(there, without).replace(*(also if also[0] else (there, without))), encoding="utf-8")
            done = subprocess.run(
                [sys.executable, "-m", "pytest", "tests/test_crew_calendar.py", "-q", "-x", "-k", test, "-p", "no:cacheprovider"],
                cwd=copy, env={**os.environ, "PYTHONPATH": str(copy), "PYTHONDONTWRITEBYTECODE": "1"}, capture_output=True, text=True, timeout=300, check=False,
            )  # fmt: skip
            path.write_text(whole, encoding="utf-8")
            seen = done.returncode == 1 and " failed" in done.stdout
            why = next((line for line in done.stdout.splitlines() if line.startswith("E  ")), "").strip()[:110]
            print(f"{'fails' if seen else 'NOT SEEN'}  {name}: {test}  {why}", flush=True)
            if not seen:
                missed.append(name)
    print(f"{len(wanted) - len(missed)} of {len(wanted)} rules are held by a test", flush=True)
    return 1 if missed else 0


if __name__ == "__main__":
    raise SystemExit(main())
