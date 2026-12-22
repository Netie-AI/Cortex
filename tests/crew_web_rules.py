"""Take each rule out and see that its test fails: ``python -m tests.crew_web_rules``. A guard whose test cannot fail is no guard.

It works on a copy of the files, never on this folder.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CREW = "CortexOS/crew/"
F, R, C, T = "tests/test_crew_web_find.py", "tests/test_crew_web_research.py", "tests/test_crew_web_collect.py", "tests/test_crew_web_text.py"
#: (what is taken out, file, the text there, what stands in its place, the test that must fail)
RULES = [
    ("the address check of a result", "web_find.py", "    if _INSIDE.search(host) or", "    return True\n    if _INSIDE.search(host) or", f"{F}::test_addresses_inside_a_network_never_come_out_of_a_search"),
    ("the address check when a page is opened", "gather_page.py", "    if not public:", "    if False:", f"{F}::test_a_name_in_a_result_that_points_inside_is_refused_when_it_is_opened"),
    ("the address check on a later hop", "gather_page.py", "    ip = checked_address(host, port)", "    ip = _resolve(host, port)[0]", "tests/test_crew_gather.py::test_a_redirect_into_the_private_network_is_refused"),
    ("robots.txt", "gather_page.py", "            if not rules.open(at):", "            if False:", f"{C}::test_a_shop_becomes_a_table_and_a_blank_stays_blank"),
    ("stars in robots.txt", "gather_page.py", "return best[1] and self._std", "return self._std", f"{F}::test_robots_with_stars_and_ends"),
    ("the question before the record goes out", "web_find.py", "    if left and not (", "    if False and not (", f"{F}::test_what_is_the_companys_own_waits_for_a_person"),
    ("covering a key", "web_find.py", "    covered = secret_mask.mask(text)", "    covered = secret_mask.Masked(text, ())", f"{F}::test_a_key_never_goes_out_even_after_a_yes"),
    ("a yes is used up", "web_store.py", "SET state = 'used' WHERE", "SET state = 'yes' WHERE", f"{F}::test_a_yes_is_for_these_words_once"),
    ("made-up addresses", "web_find.py", "    if made_up:", "    if False:", f"{F}::test_an_address_a_helper_made_up_cannot_carry_the_record_away"),
    ("who may read the list", "web_store.py", '            if r["owner"] not in {"", viewer}:', "            if False:", f"{F}::test_a_private_search_is_seen_by_its_owner_only"),
    ("searching the list", "web_store.py", "owner IN ('', ?) AND (instr", "(1 OR ? = '') AND (instr", f"{F}::test_a_private_search_is_seen_by_its_owner_only"),
    ("the words are on the page", "web_check.py", "    if web_text.find(page, words) is None:", "    if False:", f"{R}::test_claims_that_do_not_stand_are_not_in_the_report"),
    ("the figures are in the words", "web_check.py", "    if gone := _missing(claim, words):", "    if gone := '':", f"{R}::test_the_check_of_a_note"),
    ("the writer is checked too", "web_research.py", 'for n in on))[0] == web_check.OK:', 'for n in on))[0] != "x":', f"{R}::test_the_writer_cannot_add_a_figure_a_source_or_a_link"),
    ("a copy is one source", "web_check.py", "        if plain in seen:", "        if False:", f"{R}::test_a_figure_two_sites_have_is_backed_and_a_copy_is_no_second_source"),
    ("orders do not reach the model", "web_find.py", "        if web_text.steers(line):", "        if False:", f"{R}::test_a_page_that_gives_orders_changes_nothing"),
    ("orders do not come out of a search", "web_find.py", 'words = "" if web_text.steers(f.words) else f.words', "words = f.words", f"{R}::test_orders_reach_no_helper_through_search_or_reading"),
    ("a stopped job takes nothing more", "web_store.py", 'if row is None or (only is not None and row["state"] not in only):', "if row is None:", f"{C}::test_a_job_that_was_stopped_takes_nothing_more"),
    ("stop cuts what runs", "web_collect.py", "        self.stop.set()\n        self.tour.cut()", "        pass", f"{C}::test_stop_is_at_once_also_in_the_middle_of_a_page_or_a_pause"),
    ("one host", "web_collect.py", "        if self.host and host != self.host:", "        if False:", f"{C}::test_it_never_leaves_its_host_and_never_touches_what_does_something"),
    ("pages that do something", "web_collect.py", "or _NOT_THERE.search(", "or re.compile('(?!)').search(", f"{C}::test_it_never_leaves_its_host_and_never_touches_what_does_something"),
    ("the pause", "web_read.py", "        if left > 0:", "        if False:", f"{C}::test_two_seconds_between_two_requests_whatever_they_are_for"),
    ("a blank stays blank", "web_collect.py", "web_text.find(text, value) and not", "True and not", f"{C}::test_the_model_fills_only_what_stands_on_the_page"),
    ("no contact details", "web_collect.py", "    return _CALL.sub(HIDDEN, _MAIL.sub(HIDDEN, value))", "    return value", f"{C}::test_a_contact_detail_inside_another_cell_is_taken_out"),
    ("hidden text", "web_text.py", "            if kid.tag in _GONE or self._hidden(kid) or", "            if kid.tag in _GONE or", f"{T}::test_what_a_person_cannot_see_is_not_read"),
    ("whole figures", "web_text.py", "        if not left and not right:", "        if True:", f"{T}::test_find_wants_the_exact_words_and_whole_figures"),
]  # fmt: skip


def main() -> int:
    wanted = sys.argv[1:]
    bad = 0
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "repo"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "node_modules", "data", "__pycache__", "*.db"), symlinks=True)
        for name, file, there, instead, tests in RULES:
            if wanted and not any(w in name for w in wanted):
                continue
            path = copy / CREW / file
            whole = path.read_text(encoding="utf-8")
            if whole.count(there) != 1:
                print(f"NOT FOUND  {name}: {file} has it {whole.count(there)} times")
                bad += 1
                continue
            path.write_text(whole.replace(there, instead), encoding="utf-8")
            done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *tests.split("|")], cwd=copy, env={**os.environ, "PYTHONPATH": str(copy)}, capture_output=True, text=True, timeout=400, check=False)  # noqa: S603
            path.write_text(whole, encoding="utf-8")
            failed = done.returncode == 1 and " failed" in done.stdout
            bad += not failed
            print(f"{'fails, as it must' if failed else 'STILL PASSES'}  {name}", flush=True)
    print("all rules have a test that can fail" if not bad else f"{bad} without")
    return bool(bad)


if __name__ == "__main__":
    raise SystemExit(main())
