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
K, P = "tests/test_crew_web_contact.py", "tests/test_crew_web_page.py"
#: (what is taken out, file, the text there, what stands in its place, the test that must fail)
RULES = [
    ("an amount made larger with a word", "web_check.py", "if more := _enlarged(claim, words):", "if more := '':", "tests/test_crew_web_research.py::test_prices_as_real_sites_write_them"),
    ("the plainest words behind a price", "web_check.py", "(?=\\s*(?:$|", "(?=\\s*(?:|$|", "tests/test_crew_web_research.py::test_our_own_code_makes_the_sum"),
    ("the sum is of the price in the claim", "web_check.py", "or _plain(m[\"cur\"], m[\"a\"]) not in mine or", "or", "tests/test_crew_web_research.py::test_our_own_code_makes_the_sum"),
    ("no sum of one end of a range", "web_check.py", " or _ONE_END.search(before)", "", "tests/test_crew_web_research.py::test_our_own_code_makes_the_sum"),
    ("no sum of a deposit or a discount", "web_check.py", " or _NOT_A_PRICE.search(before)", "", "tests/test_crew_web_research.py::test_our_own_code_makes_the_sum"),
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
    ("the pause", "web_read.py", "                if left <= 0:", "                if True:", f"{C}::test_two_seconds_between_two_requests_whatever_they_are_for"),
    ("a blank stays blank", "web_collect.py", "web_text.find(text, value) and not", "True and not", f"{C}::test_the_model_fills_only_what_stands_on_the_page"),
    ("no contact details", "web_collect.py", 'value = web_contact.cover(" ".join(str(value).replace("~~", "").split()), column)', 'value = " ".join(str(value).replace("~~", "").split())', f"{C}::test_a_contact_detail_inside_another_cell_is_taken_out"),
    ("hidden text", "web_text.py", "            if kid.tag in _GONE or self._hidden(kid) or", "            if kid.tag in _GONE or", f"{T}::test_what_a_person_cannot_see_is_not_read"),
    ("whole figures", "web_text.py", "        if not left and not right:", "        if True:", f"{T}::test_find_wants_the_exact_words_and_whole_figures"),
    ("the website of a search is looked at", "web_find.py", '[f"{said} {_spread(site)}", f"{_spread(site)} {said}"] if site else [said]', "[said]", f"{F}::test_nothing_of_the_companys_own_goes_out_as_the_name_of_a_website"),
    ("a yes is for all that leaves", "web_find.py", "    all_ = whole(words, site, days)", "    all_ = words", f"{F}::test_a_yes_shows_all_that_leaves_and_is_for_all_of_it"),
    ("only the name of a website", "web_find.py", "    if odd or not 2 <= len(labels)", "    if not labels and not 2 <= len(labels)", f"{F}::test_only_a_plain_public_name_is_a_website"),
    ("a key as a website", "web_find.py", "    return any(secret_mask.mask(t).found for t in (text,", "    return False and any(secret_mask.mask(t).found for t in (text,", f"{F}::test_only_a_plain_public_name_is_a_website"),
    ("names in disguise", "web_find.py", "for h in known.look(_spread(t)))]", "for h in ())]", f"{F}::test_a_name_in_disguise_is_still_a_name"),
    ("what cannot be seen is taken out", "web_find.py", 'query = " ".join(web_packed.unseen(web_store.text_of(query, "What to look for")).split())', 'query = " ".join(web_store.text_of(query, "What to look for").split())', f"{F}::test_a_name_in_disguise_is_still_a_name"),
    ("a packed text in an address", "web_find.py", "for t in web_packed.packed(_letters(plain_))]", "for t in ()]", f"{F}::test_a_packed_name_in_a_made_up_address_is_asked_about"),
    ("a key in a packed form", "web_find.py", "    if any(secret_mask.mask(t).found for t in inside):", "    if False:", f"{F}::test_a_key_in_a_packed_form_goes_nowhere"),
    ("a yes for an address is for once", "web_read.py", "store.meet([u for u in met if u != url], by.owner)", "store.meet(met, by.owner)", f"{F}::test_a_yes_for_an_address_is_for_once"),
    ("the older way to open a page", "harness.py", "    if no := _not_ours(url):", "    if no := '':", f"{F}::test_the_older_way_to_open_a_page_looks_first_too"),
    ("what a site names is not made up", "web_collect.py", "[(url, self.by.owner) for _, _, url, _ in rows if url != home]", "[]", f"{C}::test_a_helpers_table_is_not_asked_about_for_what_the_site_itself_names"),
    ("the pause a site asks for, for a reader", "web_read.py", "        pace.learn(host, max(rules))", "        pass", f"{F}::test_a_site_that_asks_for_a_longer_pause_gets_it_from_every_reader"),
    ("the pause a site asks for, for a table", "web_read.py", "        pace.learn(host, max(rules))", "        pass", f"{C}::test_a_site_that_asks_for_a_longer_pause_gets_it"),
    ("nobody waits longer than a minute", "web_read.py", "            if most is not None and left > most:", "            if False:", f"{F}::test_nobody_waits_longer_than_a_minute_in_a_chat"),
    ("a page is done when its rows are there", "web_collect.py", "        rows = self.rows_of(clean)  # the model", "        with self.writing() as db:\n            self._mark(db, url, 'done', '', page)\n        rows = self.rows_of(clean)  # the model", f"{C}::test_a_stop_while_the_model_reads_a_page_loses_no_row"),
    ("the mark and the rows are one change", "web_collect.py", '        self._mark(db, url, "done", "", page)\n', '        self._mark(db, url, "done", "", page)\n        db.commit()\n', f"{C}::test_a_kill_between_the_mark_and_the_rows_leaves_neither"),
    ("columns about people", "web_collect.py", "if web_contact.personal(c)), None):", "if False), None):", f"{K}::test_a_column_about_reaching_a_person_is_refused"),
    ("headings about people", "web_collect.py", '"" if web_contact.personal(h) else h.casefold().strip()', "h.casefold().strip()", f"{K}::test_a_heading_about_people_fills_no_other_column"),
    ("phones of here and abroad", "web_contact.py", "    if sizes == [4, 4] and whole[0]", "    if False and whole[0]", f"{K}::test_a_way_to_reach_a_person_is_taken_out"),
    ("a price is no phone", "web_contact.py", "figures or (coded and first) or _MONEY.search(left)", "False", f"{K}::test_a_price_a_size_a_date_or_a_code_stays"),
    ("a broken letter from a person", "web_store.py", "    if _HALF.search(value):", "    if False:", f"{F}::test_a_helper_that_sends_a_broken_letter_gets_a_sentence"),
    ("a broken letter from outside", "web_store.py", 'if _HALF.search(text) else got', "if False else got", f"{C}::test_a_page_with_a_broken_letter_is_only_one_page"),
    ("a list is no text", "web_store.py", "    if not isinstance(value, str):\n        raise WebError(f\"{name} has to be text.\")", "    value = str(value)", f"{P}::test_what_makes_no_sense_gets_a_sentence_and_is_not_kept"),
    ("a number out of reach", "web_store.py", " or not 0 <= value <= most:", ":", f"{P}::test_what_makes_no_sense_gets_a_sentence_and_is_not_kept"),
    ("only for me", "web_store.py", '    raise WebError(f"{name} has to be yes or no.")', "    return False", f"{P}::test_only_for_me_is_never_taken_for_everybody"),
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
