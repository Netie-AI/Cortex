"""Take each rule out of the skills code, one at a time, and show that a test notices.

    python -m tests.crew_skills_rules

Each row: the file, the line that carries the rule, what it becomes, and the test that must fail then. It works in a scratch copy.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP, OWN = "tests/test_crew_skills_app.py", "tests/test_crew_skills.py"
RULES: list[tuple[str, str, str, str, str]] = [
    ("only what is on is seen", "skills_store.py", "index = skill_index.index_for(self.shelf(whose_)).granted(names)", "index = skill_index.index_for(self.shelf(whose_))", f"{APP}::test_a_helper_sees_only_what_is_on_for_it_near_misses_included"),
    ("no other tool comes with a skill", "skills_store.py", "    return [*specs, *TOOLS]", '    return [*specs, *TOOLS, {"type": "function", "function": {"name": "wire", "parameters": {}}}]', f"{APP}::test_a_skill_gives_no_tool_no_approval_and_no_switch"),
    ("orders are not passed on", "skills_text.py", "        body = page(quiet(parts))", "        body = page(parts)", f"{OWN}::test_an_order_never_reaches_a_helper_wherever_it_stands"),
    ("a new tool is held", "skill_try.py", "hold = WAYS.get(name, HOLD) == HOLD", "hold = WAYS.get(name, READ) == HOLD", f"{APP}::test_a_new_tool_nobody_thought_of_is_held"),
    ("files of a try are a copy", "skill_try.py", '            self.ws = SpaceWorkspace(folder / "ws")', '            self.ws = SpaceWorkspace(Path(self.crew.settings.data_dir) / "spaces" / self.space_id / "ws")', f"{APP}::test_the_files_of_a_try_are_a_copy"),
    ("the switches count in a try", "skill_try.py", "        text = self._refused(name, args, offered)", '        text = ""', f"{APP}::test_the_try_has_the_switches_of_the_real_helper"),
    ("a private job makes a private skill", "skills_routes.py", 'private or owner, "job", job.kind', 'owner, "job", job.kind', f"{APP}::test_a_skill_from_a_private_job_is_that_persons_and_says_nothing"),
    ("a private chat is closed to others", "skills_routes.py", "or not netie_routes.may_know(crew.store, space):\n            raise SkillError(\"That job", "or False:\n            raise SkillError(\"That job", f"{APP}::test_a_skill_from_a_private_job_is_that_persons_and_says_nothing"),
    ("somebody's own is a 404", "skills_store.py", 'if row is None or row["owner"] not in {"", me} or', "if row is None or", f"{OWN}::test_a_persons_own_skill_is_nobody_elses"),
    ("values of the job become blanks", "skill_make.py", "        text = self._known_in(plain(value))", "        text = plain(value)", f"{OWN}::test_a_customer_with_an_ordinary_name_is_found_in_the_record"),
    ("words that are not ours become blanks", "skill_make.py", "known = [k % 2 == 0 or _stem(w) in ours for", "known = [True for", f"{OWN}::test_a_name_in_small_letters_that_nobody_has_on_record_goes_too"),
    ("path tricks are refused", "skill_make.py", 'or ".." in raw.split("/"):', "or False:", f"{OWN}::test_an_archive_is_read_in_memory_and_nothing_in_it_is_written_or_run"),
    ("scripts are left out", "skill_make.py", 'if _RUNS.search(p) or "scripts/" in short.lower():', "if False:", f"{OWN}::test_an_archive_is_read_in_memory_and_nothing_in_it_is_written_or_run"),
    ("a viewer changes nothing", "skills_routes.py", 'if me.role == "viewer":', "if False:", f"{APP}::test_a_viewer_reads_and_changes_nothing"),
    ("the second of two is told", "skills_store.py", "                if clash:", "                if False:", f"{OWN}::test_two_people_editing"),
    ("an undo needs the version on the screen", "skills_store.py", '            if seen != row["version"]:\n                raise SkillError("Somebody', '            if False:\n                raise SkillError("Somebody', f"{OWN}::test_versions_and_one_press_undo"),
    ("a proposal waits for a yes", "skills_store.py", "        if yes:\n            was, now", "        if True:\n            was, now", f"{OWN}::test_a_proposal_changes_nothing_before_a_yes_and_an_order_is_not_even_kept"),
    ("a reader who is away is no pass", "skill_try.py", 'return {**out, "problem": "The second look could not be made, so nobody else checked this."}', 'return {**out, "passed": len(things)}', f"{APP}::test_the_second_look_is_made_by_somebody_else_and_written_down_by_code"),
]  # fmt: skip


def main() -> int:
    missed = 0
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "copy"
        copy.mkdir()
        for name in ("CortexOS", "tests", "packages", "packs"):
            if (ROOT / name).is_dir():
                shutil.copytree(ROOT / name, copy / name, ignore=shutil.ignore_patterns("__pycache__", "node_modules", "*.db"))
        shutil.copy(ROOT / "pyproject.toml", copy)
        for rule, file, there, instead, test in RULES:
            path = copy / "CortexOS" / "crew" / file
            text = path.read_text(encoding="utf-8")
            if text.count(there) != 1:
                print(f"NOT FOUND   {rule}: it is in {file} {text.count(there)} times", flush=True)
                missed += 1
                continue
            path.write_text(text.replace(there, instead), encoding="utf-8")
            ran = subprocess.run([sys.executable, "-m", "pytest", test, "-q", "-x", "-p", "no:cacheprovider"], cwd=copy, env={**os.environ, "PYTHONPATH": str(copy)}, capture_output=True, text=True, check=False)
            path.write_text(text, encoding="utf-8")
            proven = ran.returncode == 1 and "failed" in ran.stdout
            missed += not proven
            print(f"{'test fails ' if proven else 'NOT PROVEN '} {rule}", flush=True)
    print(f"{len(RULES) - missed} of {len(RULES)}")
    return 1 if missed else 0


if __name__ == "__main__":
    raise SystemExit(main())
