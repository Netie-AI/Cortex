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
T, W, A = "tests/test_crew_tables.py", "tests/test_crew_when.py", "tests/test_crew_tables_whole.py"
RULES = [
    ("somebody else changed the cell first", "tables_store.py", "if not sure and _same(was.get(cid)) != _same(here):", "if False:", T, "two_people_in_one_cell"),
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
    ("a change that does not say what it saw", "tables_store.py", "if not sure and _same(was.get(cid)) != _same(here):", "if cid in was and _same(was[cid]) != _same(here):", A, "does_not_say_what_it_saw"),
    ("a mail: the history", "when.py", 'closed = body["when"]["kind"] == "mail" and not mail', "closed = False", A, "nothing_of_a_mail"),
    ("a mail: who is told", "when.py", "if mail and not self._opens_mail(name):", "if False:", A, "only_told_to_people"),
    ("a mail: who is told, when it comes", "when.py", 'if _of_mail(about) and not self._opens_mail(do["person"]):', "if False:", A, "only_told_to_people"),
    ("a mail: notes from before", "when.py", "AND (? OR go NOT LIKE 'mail/%')", "AND (? OR 1)", A, "only_told_to_people"),
    ("a mail: the words of a task", "when.py", 'if kind == "task" and when["kind"] == "mail" and', "if False and", A, "only_told_to_people"),
    ("a mail: the customer of a task", "when.py", '"" if mail else about.get("customer")', 'about.get("customer")', A, "nothing_of_a_mail"),
    ("a mail: the look back", "when.py", '.get("kind") == "mail" and not mail:', '.get("kind") == "mail" and False:', A, "nothing_of_a_mail"),
    ("a mail: the draft", "when.py", 'if _of_mail(about) else "")', 'if False else "")', A, "nothing_of_a_mail"),
    ("the rights of who turned it on, when noticing", "when.py", "if why := self._may_not(row):\n                    self._give_up", "if False:\n                    self._give_up", A, "ends_with_the_rights"),
    ("the rights of who turned it on, before doing", "when.py", "if why := self._may_not(row):\n            with", "if False:\n            with", A, "waited_is_held"),
    ("by id, not by name", "when.py", 'p["id"] == row["on_id"] if row["on_id"] else ', "", A, "ends_with_the_rights"),
    ("a long formula as it is kept", "tables_formula.py", "    return parse_kept(text, names)\n\n\ndef parse_kept(text: str, names: Names) -> tuple[Node, str]:\n", "    return parse_kept(text, names)\n\n\ndef parse_kept(text: str, names: Names) -> tuple[Node, str]:\n    if len(text) > MAX_TEXT:\n        raise Wrong('too long')\n", A, "long_formula"),
    ("a formula that cannot be read", "tables_store.py", "except (Wrong, RecursionError, ArithmeticError) as exc:", "except ZeroDivisionError as exc:", A, "cannot_be_read"),
    ("counting in short turns", "tables_store.py", "if todo and time.perf_counter() > until:", "if False:", A, "does_not_hold_up"),
    ("only what changed is counted", "tables_store.py", "        self._spread(start)\n        return changed", "        self._tear(changed)\n        return changed", A, "only_the_rows"),
    ("a sum follows a changed cell", "tables_store.py", "            self._over.get((table_id, link, far), {}).pop(rid, None)", "            pass", A, "fresh_count"),
    ("names in linked columns are read again", "tables_store.py", "self._ready.pop((source, named), None)", "pass", A, "two_links_away"),
    ("the limit for one table", "tables_store.py", "if total + work > MOST_WORK:", "if False:", A, "too_much_for_one"),
    ("the limit, before it is kept", "tables_store.py", "raise TableError(TOO_MUCH_YET)", "pass", A, "too_much_for_one"),
    ("a refused change keeps what was counted", "tables_store.py", "if self.seq != mark[0]:", "if True:", A, "does_not_count_all_again"),
    ("passwords in names", "tables_store.py", "return covered(text, label)[:limit]", "return text", A, "passwords_are_covered"),
    ("passwords in a new choice", "tables_store.py", 'name = covered(tidy(text, 80, "A choice"), column["name"])[:80]', 'name = tidy(text, 80, "A choice")', A, "passwords_are_covered"),
    ("passwords in a note", "tables_store.py", '"note": secret_mask.kept(', '"note": str(', A, "passwords_are_covered"),
    ("passwords in a reason", "tables_store.py", "why = secret_mask.kept(", "why = str(", A, "passwords_are_covered"),
    ("passwords in an automation", "when.py", "text = masked(tidy(", "text = str(tidy(", A, "passwords_are_covered"),
    ("passwords in a rule", "tables_store.py", 'secret_mask.kept(value, column["name"]) if kind == "text" else value', "value", A, "passwords_are_covered"),
    ("passwords in a file", "tables_files.py", 'return covered(tidy(text, 80, "A choice").replace("[", "(").replace("]", ")"), str(column.get("name") or ""))[:80]', 'return tidy(text, 80, "A choice")', A, "passwords_are_covered"),
    ("the day of the company", "tables_store.py", "clock or (lambda: day.today())", "clock or date.today", A, "day_of_the_company"),
    ("the day of the company, in a file", "tables_files.py", "read_day(text, day_of.today(), day_first=column", "read_day(text, date.today(), day_first=column", A, "day_of_the_company"),
    ("a count follows its link cell", "tables_formula.py", '{(tree[1], ""), ("", tree[1])} if ":" not in tree[1]', '{(tree[1], "")} if ":" not in tree[1]', A, "count_of_links"),
    ("a word in a column of numbers", "tables_store.py", "except DecimalException:\n                number", "except ZeroDivisionError:\n                number", A, "another_kind or kind_was_changed"),
    ("not a number, though it reads as one", "tables_store.py", "if not number.is_finite():", "if False:", A, "another_kind"),
    ("a value of another shape", "tables_store.py", 'if c not in columns or _fits(columns[c]["type"], raw)', "if True", A, "another_kind"),
    ("a plain column is no column of links", "tables_store.py", "if not sheets.is_link(column_id):", "if False:", A, "plain_column"),
    ("a box without its tick", "tables_formula.py", 'value not in (None, "", []) and value is not False', 'value not in (None, "", [])', A, "ticks_of or plain_column"),
    ("rows are read again for another kind", "tables_store.py", "self._rows.pop(t, None)\n            changed", "pass\n            changed", A, "there_again"),
    ("a column that is no link any more", "tables_store.py", "return raw if isinstance(raw, list) else []", "return raw or []", A, "no_link_any_more"),
    ("passwords in a formula", "tables_store.py", "if any(masked(t) != t for t in formula.texts(tree)):", "if False:", A, "quotes_of_a_formula"),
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
