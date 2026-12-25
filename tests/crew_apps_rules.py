"""Takes each guard of the apps out, one at a time, and shows that its test fails without it.

    python -m tests.crew_apps_rules [words]

Works on a copy in a temporary folder. Nothing here is changed.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
T, L, U = "tests/test_crew_apps.py", "tests/test_crew_apps_locked.py", "tests/test_crew_apps_ui.py"
RULES = [
    ("a version is never changed", "apps.py", "BEGIN SELECT RAISE(ABORT, 'a shipped version never changes'); END", "BEGIN SELECT 1; END", T, "nobody_rewrites"),
    ("a version is never removed", "apps.py", "BEGIN SELECT RAISE(ABORT, 'a shipped version is never removed'); END", "BEGIN SELECT 1; END", T, "nobody_rewrites"),
    ("a file is read against its hash", "apps.py", "if hashlib.file_digest(f, \"sha256\").hexdigest() != sha:", "if False:", T, "nobody_rewrites"),
    ("shipping is one step", "apps.py", '            db.execute("BEGIN IMMEDIATE")', "            pass", T, "stop_in_the_middle or press_ship_at_once"),
    ("only what was looked at", "apps.py", 'if digest != body["hash"]:', "if False:", T, "only_what_was_looked_at"),
    ("a change to what the person saw", "apps.py", "if seen != now:\n                raise AppError(\"Somebody changed this page since", "if False:\n                raise AppError(\"Somebody changed this page since", T, "only_what_was_looked_at"),
    ("the check stops it", "apps.py", 'if not apps_check.passed(found["lines"], accept):', "if False:", T, "a_key_stops_it"),
    ("what may not be waved through", "apps_check.py", 'x["ok"] is not False or (x["may"] and x["key"] in accepted)', 'x["ok"] is not False or x["key"] in accepted', T, "a_key_stops_it"),
    ("made-up figures stay in", "apps_check.py", 'elif page.get("made_up"):', "elif False:", T, "made_up_figures_stay"),
    ("who may know of a page", "apps.py", 'return row["audience"] == COMPANY or row["owner"] == who.id', "return True", T, "private_page_does_not_exist"),
    ("the list", "apps.py", "(a.audience = 'company' OR a.owner = ?)", "(1 OR a.owner = ?)", T, "private_page_does_not_exist"),
    ("a private page and the activity list", "apps.py", 'if row["audience"] != COMPANY:\n            return', "if False:\n            return", T, "private_page_does_not_exist"),
    ("a viewer and a draft", "apps.py", 'or (row["live"] is None and who.role == "viewer")', "", T, "a_viewer_sees_only"),
    ("closing it to the company", "apps.py", 'if to == ME and not (row["owner"]', 'if False and not (row["owner"]', T, "a_viewer_sees_only"),
    ("a name is never given twice", "apps.py", 'if there is not None and there["app"] != app_id:', "if False:", T, "a_viewer_sees_only"),
    ("a private name tells nothing", "apps.py", 'if there is None and row["audience"] != COMPANY:', "if False:", T, "keeps_its_random_name"),
    ("a pass ends with the session", "apps.py", 'or (found["session"] and not alive(found["session"]))', "", T, "a_pass_ends"),
    ("a pass ends with the right", "apps.py", 'if row is None or row["gone_at"] or not self.opens(row, found["who"]):', "if row is None:", T, "a_pass_ends"),
    ("a pass is for one page", "apps.py", "WHERE l.name = ? AND a.id = ?\", (link, found[\"app\"])", "WHERE a.id = ?\", (found[\"app\"],)", T, "a_pass_ends"),
    ("on top it leads to the front door", "apps_routes.py", 'if request.headers.get("sec-fetch-dest") == "document":', "if False:", T, "a_pass_ends"),
    ("odd ways to write a path", "apps_routes.py", "if _ODD.search(raw.split(b\"?\")[0])", "if False", T, "never_a_path"),
    ("another website", "apps_routes.py", 'prefix="/crew/apps", dependencies=[Depends(customer_gate), Depends(loop)]', 'prefix="/crew/apps", dependencies=[Depends(loop)]', T, "another_website"),
    ("a strange name for this computer", "apps_routes.py", 'return host if _HOST.fullmatch(host) else "\'self\'"', "return host", T, "lock_on_it"),
    ("no guessing of kinds", "apps_routes.py", '"x-content-type-options": "nosniff", "referrer-policy"', '"referrer-policy"', T, "lock_on_it"),
    ("an origin of its own", "apps_look.py", 'SANDBOX = "sandbox allow-scripts allow-forms allow-modals"', 'SANDBOX = "sandbox allow-scripts allow-forms allow-modals allow-same-origin"', L, "hostile_page_gets_nothing"),
    ("no network", "apps_look.py", "default-src 'none'; connect-src 'none';", "default-src *; connect-src *;", L, "hostile_page_gets_nothing"),
    ("the frame holds it in", "apps_look.py", "img-src data:; frame-src {within};", "img-src data:; frame-src *;", L, "cannot_leave"),
    ("only its own script", "apps_look.py", "script-src {_own('script', script)}", "script-src 'unsafe-inline'", L, "only_its_own_script"),
    ("words cannot close the block", "apps_look.py", '.replace("<", "\\\\u003c")', "", L, "only_its_own_script"),
    ("a direct line, as it runs", "apps_check.py", 'lines = [*found["line"], *seen.get("line", [])]', 'lines = [*found["line"]]', L, "direct_line"),
    ("a direct line, in the words", "apps_files.py", "if m2 := _LINE.search(text):", "if m2 := None:", L, "direct_line"),
    ("names that climb out", "apps_files.py", 'if raw.startswith("/") or re.match(r"[A-Za-z]:", raw) or ".." in parts:', "if False:", T, "bad_archive"),
    ("a link in an archive", "apps_files.py", "if stat.S_ISLNK(info.external_attr >> 16):", "if False:", T, "bad_archive"),
    ("names Windows cannot keep", "apps_files.py", "if any(_DEVICE.fullmatch(p) or", "if False and any(_DEVICE.fullmatch(p) or", T, "bad_archive"),
    ("one name but for a capital", "apps_files.py", "elif seen.get(path.casefold(), path) != path:", "elif False:", T, "bad_archive"),
    ("a picture that is none", "apps_files.py", "elif kind in _BEGINS and not data.startswith(_BEGINS[kind]):", "elif False:", T, "bad_archive"),
    ("how large it is when opened", "apps_files.py", "if whole > MOST_WHOLE:\n                    raise", "if False:\n                    raise", T, "too_much"),
    ("a list that fills the memory", "apps_files.py", "if size > 4 * MB or count == 0xFFFF:", "if False:", T, "too_much"),
    ("a key in the files", "apps_files.py", "for pattern in (secret_mask._KEY_SHAPES, secret_mask._IN_ADDRESS):", "for pattern in ():", T, "named_with_its_place or a_key_stops_it"),
    ("a figure nobody gave, in words", "apps_spec.py", "if odd := sorted(film_words.said_figures(text) - known):", "if odd := []:", T, "held_to_what_is_there or touches_nothing_else"),
    ("a promise nobody made", "apps_spec.py", "    for m in _CLAIM.finditer(text):\n        if m[0].casefold() not in around:", "    for m in _CLAIM.finditer(text):\n        if False:", T, "held_to_what_is_there"),
    ("a name nobody said", "apps_spec.py", "if m[0].casefold() not in around and m[0].casefold() not in _COMMON:", "if False:", T, "held_to_what_is_there"),
    ("a number nobody gave, in contact lines", "apps_spec.py", "if (figures_ and not any(figures_ in p for p in plain))", "if (False)", T, "held_to_what_is_there"),
    ("a figure nobody gave, in a sum", "apps_spec.py", "if given.by_model and (odd := [n for n in _typed(got.tree)", "if False and (odd := [n for n in _typed(got.tree)", T, "held_to_what_is_there"),
    ("a website nobody gave", "apps_spec.py", "if _WEB.search(text) and", "if False and", T, "give_no_orders"),
    ("a wrong shape stops nothing", "apps_spec.py", "except (TypeError, ValueError, AttributeError, KeyError, ArithmeticError, RecursionError) as exc:", "except ZeroDivisionError as exc:", T, "useless_answer"),
    ("a change that does not hold", "apps_make.py", "        if not told:\n            return None", "        if False:\n            return None", T, "touches_nothing_else"),
    ("a table that is gone", "apps_make.py", "        if gone:\n", "        if False:\n", T, "table_that_is_gone"),
    ("a line's figure outside the lines", "apps_formula.py", "if found.each and not self.each and not self.inside:", "if False:", T, "only_what_is_on_the_page"),
    ("how deep a sum may go", "apps_formula.py", "if self.depth > MAX_DEPTH:", "if False:", T, "only_what_is_on_the_page"),
    ("the finished page is read back", "apps_check.py", "if odd := sorted(n for n in shown if not _known(n, known)):", "if odd := []:", U, "not_in_the_data_is_seen"),
    ("an address made while it runs", "apps_check.py", 'if what and what != "a person\'s email address":', "if False:", U, "look_finds"),
    ("a page that goes away by itself", "apps_check.py", 'elif seen.get("leaves"):', "elif False:", U, "look_finds"),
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
            got = subprocess.run([sys.executable, "-m", "pytest", tests, "-q", "-x", "-p", "no:cacheprovider", "-k", which], cwd=copy, capture_output=True, text=True, timeout=400)
            path.write_text(text, encoding="utf-8")
            failed = got.returncode == 1 and "failed" in got.stdout
            bad += not failed
            print(f"{'the test fails' if failed else 'STILL PASSES  '}  without: {what}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
