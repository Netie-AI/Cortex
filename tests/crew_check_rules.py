"""Takes each guard of the page that checks out, one at a time, and shows that its test fails without it.

    python -m tests.crew_check_rules [a word of the name ...]

Works on a copy in a temporary folder. Nothing here is changed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
C, L, U, J, V = (f"tests/test_crew_check{x}.py" for x in ("", "_looks", "_ui", "_jobs", "_jobs_ui"))
RULES = [
    ("a yes counts only for what was shown", "check.py", 'if look["seal"] != parts[2]:', "if False:", C, "cell_that_changed"),
    ("the seal holds the result", "check.py", 'look["say"], look["result"], yes', 'look["say"], yes', C, "change_nothing_about"),
    ("a press reaches only its own route", "check.py", 'return "" if path in paths(look, parts[0]) else', 'return "" if True else', L, "only_reaches"),
    ("what is over takes no answer", "check.py", 'if look["state"] != WAITING:\n        return look["over"]', 'if look["state"] != WAITING:\n        return ""', C, "answered_first"),
    ("a reader has nothing to press", "check.py", 'if at.me.role == "viewer":', "if False:", U, "a_reader_sees"),
    ("a part that a role may not open", "check.py", "if not check_proof.may_read(at.me, kind.reads):", "if False:", L, "only_read"),
    ("nobody but a person on this page", "check_routes.py", "            hand(request)  # this", "            pass  # this", C, "helpers_hands"),
    ("nothing stands before the routes", "server.py", "Depends(check_routes.stands_before(crew))", "", C, "cell_that_changed"),
    ("only an owner may", "check_routes.py", "if look[\"state\"] == check.WAITING and not check.may(at, look):", "if False:", L, "only_an_owner_may"),
    ("written down after it was done", "check_routes.py", 'if look["state"] == check.WAITING and answer != "changed" and not _partly(body, look):', "if False:", C, "written_down"),
    ("what I said is mine", "check_proof.py", '"SELECT * FROM said WHERE person = ? AND at >= ? ORDER BY id DESC LIMIT ?", (person, at, limit)', '"SELECT * FROM said WHERE at >= ? ORDER BY id DESC LIMIT ?", (at, limit)', C, "written_down"),
    ("a job in a private thread", "check_proof.py", "not may_know(store, space_id) or", "", C, "from_a_private_thread"),
    ("two jobs are none", "check_proof.py", "seq = fits[-1] if len(starts) == 1 else 0", "seq = fits[-1] if fits else 0", C, "two_jobs"),
    ("the query is DMS's own or it is missing", "check_proof.py", 'query[:SQL_CHARS] if isinstance(query, str) else ""', 'query[:SQL_CHARS] if isinstance(query, str) else "SELECT 1"', C, "did_not_say"),
    ("DMS says something else now", "check_proof.py", "if any(r not in full for r in was):", "if False:", C, "something_else_now"),
    ("a draft that was changed", "netie_loop.py", 'if seen is not None and seen != card["changed"]:', "if False:", C, "draft_that_was_changed"),
    ("a run that asks again", "flow_make.py", 'if seen is not None and seen != row["tick"]:', "if False:", L, "something_else_now"),
    ("a doc somebody wrote in since", "check_kinds.py", 'if store.version(first)[0] != came["version"]:', "if False:", C, "wrote_in_since"),
    ("only some of them stand alone", "check_kinds.py", "OUTSIDE = ", 'OUTSIDE = "" and ', L, "goes_with_others"),
    ("a part that cannot be read is named", "check_kinds.py", "            lost.append(", "            str(", C, "cannot_be_read"),
    ("all are counted", "check_kinds.py", "MOST = 60", "MOST = 10**6", C, "listed_in_part"),
    ("a second quick press", "ui/co-check.js", "performance.now() - (e.at_ || 1e12) > 350", "true", U, "in_the_moment"),
    ("Y twice for what goes out", "ui/co-check.js", "if (l.twice && armed !== c.id)", "if (false)", U, "twice"),
    ("the page asks by itself", "ui/co-check.js", "&& !s.same &&", "&& false &&", U, "while_it_is_open"),
    ("only those that may go together", "check_routes.py", 'why = look["alone"] or look["stop"]', 'why = look["stop"]', U, "several_at_once"),
    ("what Netie has ready is waited for", "ui/co-check.js", "n < 24 &&", "n < 0 &&", U, "however_slowly"),
    ("a job that was made again", "check_job.py", '"files": found, "at": max(', '"files": [f["name"] for f in found], "at": "" and max(', J, "made_again"),
    ("a job of somebody else", "check_job.py", "engine.one(rid, at.me), at.me)", "engine.db.job(rid), at.me)", J, "private_job"),
    ("a job and a reader", "check_job.py", 'if at.me.role == "viewer":', "if False:", J, "viewer_reads"),
    ("a job and its question", "ui/co-today.js", '(j.state === "needs_you" && !j.asks?.length)', 'j.state === "needs_you"', V, "between_a_question and laptop"),
    ("a job whose yes waits", "ui/co-today.js", "[...all.flatMap(yeses), ", "[", V, "waits_for_is_on_home"),
    ("a job that did not finish", "ui/co-today.js", "!Co.jobs?.kit?.seen.has(j)", "true", V, "until_somebody_looked"),
    ("a job after its plan", "ui/co-today.js", 'id: "j" + j.id + ":" + now_(j)', 'id: "j" + j.id', V, "same_round"),
    ("a job that is a campaign", "ui/co-today.js", "!x.also || !own.has(x.open)", "true", U, "campaign"),
    ("the files of a job and the arrows", "ui/co-check.js", " || e.defaultPrevented)", ")", V, "keys_stay"),
    ("a job under the strip of a phone", "ui/co-menu.css", ':not([data-page="calendar"], :has(.ck-top)) .bar.glass {', ':not([data-page="calendar"]) .bar.glass {', V, "between_a_question and phone"),
    ("a wide line on a phone", "ui/co-check.css", "grid-template-columns: minmax(0, 1fr); grid-template-rows", "grid-template-rows", U, "one_thumb"),
]  # fmt: skip


def main() -> int:
    """All of them, or with words behind the command only those with one of the words in their name."""
    bad = 0
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "copy"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__", "data", "bench", "docs", "*.db"))
        for what, name, old, new, tests, which in RULES:
            if sys.argv[1:] and not any(w in what for w in sys.argv[1:]):
                continue
            path = copy / "CortexOS" / "crew" / name
            text = path.read_text(encoding="utf-8")
            if old not in text:
                print(f"NOT FOUND  {what}: the guard is written in another way now", flush=True)
                bad += 1
                continue
            path.write_text(text.replace(old, new, 1), encoding="utf-8")
            got = subprocess.run([sys.executable, "-m", "pytest", tests, "-q", "-x", "-p", "no:cacheprovider", "-k", which], cwd=copy, capture_output=True, text=True, timeout=400, env={**os.environ, "PYTHONPATH": str(copy)})
            path.write_text(text, encoding="utf-8")
            failed = got.returncode == 1 and "failed" in got.stdout
            bad += not failed
            print(f"{'the test fails' if failed else 'STILL PASSES  '}  without: {what}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
