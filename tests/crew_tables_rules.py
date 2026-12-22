"""Takes each guard of tables and automations out, one at a time, and shows that its test fails without it.

    python -m tests.crew_tables_rules

Works on a copy in a temporary folder. Nothing here is changed.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
T, W = "tests/test_crew_tables.py", "tests/test_crew_when.py"
RULES = [
    ("somebody else changed the cell first", "tables_store.py", "if cid in was and _same(was[cid]) != _same(here):", "if False:", T, "two_people_in_one_cell"),
    ("the same change sent twice", "tables_store.py", "if group and (done := self._done_before(group)):", "if False:", T, "same_change_sent_twice"),
    ("undo leaves what others changed since", "tables_store.py", "if now.get(cid) == value:", "if True:", T, "undo_takes_back"),
    ("a circle of formulas", "tables_store.py", "if key in self._busy:", "if False:", T, "a_loop_says"),
    ("dividing by 0", "tables_formula.py", 'if op == "/" and y == 0:', 'if op == "/" and y == 0:\n        return Decimal(0)\n    if False:', T, "dividing_by_zero"),
    ("two currencies", "tables_formula.py", "coins = {v.currency for v in (a, b) if isinstance(v, Money)}\n    if len(coins) > 1:", "coins = {v.currency for v in (a, b) if isinstance(v, Money)}\n    if False:", T, "never_mix_currencies"),
    ("a file: what does not fit stays beside", "tables_files.py", 'extra.setdefault(c["name"], []).append((k, r[c["i"]]))', "pass", T, "every_word_of_a_file"),
    ("a file: lines with totals are named", "tables_files.py", "gather_clean._is_total(", "bool and (lambda *_: False)(", T, "looked_at_first"),
    ("a CSV cell that looks like a formula", "tables_files.py", 'return "\'" + text if RISKY.match(text) else text', "return text", T, "taken_for_a_formula"),
    ("an Excel cell that looks like a formula", "tables_files.py", 'cell.data_type = "s"  #', "#", T, "taken_for_a_formula"),
    ("who may only read", "tables_routes.py", 'if who.role == "viewer":', "if False:", T, "only_read"),
    ("a cell cannot close the block a helper gets", "tables_store.py", '.replace("<", "\\\\u003c").replace(">", "\\\\u003e")', "", T, "inside_the_block"),
    ("one row for each cause", "when.py", "ended_at TEXT, UNIQUE (when_id, cause)", "ended_at TEXT", W, "accepted_form_answer or booking_counts_once"),
    ("a task is looked for before it is made", "when.py", 'found = record._all("SELECT id FROM tasks WHERE source = ?", (source,))', "found = []", W, "cut_off_anywhere or killed_again"),
    ("a draft is looked for before it is made", "when.py", "            if there:\n", "            if False:\n", W, "only_a_draft_on_a_card"),
    ("its own changes set off nothing", "when.py", "                self._settle(db)\n", "", W, "changes_sets_off_nothing"),
    ("what a person did just before still counts", "when.py", "self.notice()  # what people did", "pass  # what people did", W, "just_before_an_automatic"),
    ("the stop at 50", "when.py", 'state = "waiting" if n < AN_HOUR else "held"', 'state = "waiting"', W, "stops_at_fifty"),
    ("only the five things", "when.py", "if kind not in DOS:", "if False:", W, "no_way_to_send"),
    ("words are filled in once", "when.py", '.join(_BLANK.sub(lambda m: said.get(m[1].casefold(), "")[:200], text).split())', '.join(_BLANK.sub("", _BLANK.sub(lambda m: said.get(m[1].casefold(), "")[:200], text)).split())', W, "never_an_order"),
]  # fmt: skip


def main() -> int:
    bad = 0
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "copy"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__", "data", "bench", "docs", "*.db"))
        for what, name, old, new, tests, which in RULES:
            path = copy / "CortexOS" / "crew" / name
            text = path.read_text(encoding="utf-8")
            if old not in text:
                print(f"NOT FOUND  {what}: the guard is written in another way now")
                bad += 1
                continue
            path.write_text(text.replace(old, new, 1), encoding="utf-8")
            got = subprocess.run([sys.executable, "-m", "pytest", tests, "-q", "-x", "-p", "no:cacheprovider", "-k", which], cwd=copy, capture_output=True, text=True, timeout=300)
            path.write_text(text, encoding="utf-8")
            failed = got.returncode == 1 and "failed" in got.stdout
            bad += not failed
            print(f"{'the test fails' if failed else 'STILL PASSES  '}  without: {what}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
