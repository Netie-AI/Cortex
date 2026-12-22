"""Take each fixed rule out of a copy of the code, one at a time, and see that its test fails.

    python -m bench.netie_loop.rules

A rule whose test still passes without it is not tested. Exits 1 when one is not caught.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
#: (the rule, the file, the code that holds it, the same without it, its tests)
RULES = [
("no own yes",'CortexOS/crew/netie_brain.py','            raise BrainError("Only a person can do this. Netie cannot answer for them.", 403)','            pass','test_rule_netie_cannot_press'),
("closed list of steps",'CortexOS/crew/netie_work.py','            raise BrainError(f"Netie has no step called','            continue\n            raise BrainError(f"Netie has no step called','test_rule_nothing_netie'),
("closed room tools",'CortexOS/crew/netie_loop.py','kept = [s for s in specs if s["function"]["name"] in ROOM_TOOLS - TOOL_NAMES]','kept = specs','test_rule_nothing_netie'),
("only a person's row teaches",'CortexOS/crew/netie_loop.py','if len(plain_key(quote)) > 3 and plain_key(quote) in plain_key(row["own"]) and brain_mod.grounded(text, quote):','if True:','test_rule_an_order_in_a_file or test_rule_a_colleague'),
("own words only",'CortexOS/crew/netie_brain.py','            break  # the rest of a pasted email is not theirs','            pass','test_rule_a_colleague'),
("against rules",'CortexOS/crew/netie_brain.py','    if _AGAINST.search(text):','    if False:','test_rule_a_colleague'),
("private",'CortexOS/crew/netie_brain.py','        if room == PRIVATE:','        if False:','test_rule_a_private'),
("secrets",'CortexOS/crew/netie_brain.py','    if _SECRET.search(text) or _KEY.search(text) or _LONG.search(text):','    if False:','test_rule_secrets'),
("health",'CortexOS/crew/netie_brain.py','    if about and (_HEALTH','    if False and (_HEALTH','test_rule_secrets'),
("silence",'CortexOS/crew/netie_loop.py','self._save(row["id"], state="passed", ended_at=self.brain.now())','self.answer(row["id"], GOOD, Person("person", "person"))','test_rule_no_answer or test_rule_a_silent'),
("two refusals",'CortexOS/crew/netie_loop.py','STOP_AFTER = 2','STOP_AFTER = 99','test_rule_a_refused'),
("check",'CortexOS/crew/netie_loop.py','        if wrong:\n            raise work.Held(wrong)','        if False:\n            raise work.Held(wrong)','test_rule_a_draft_whose or test_rule_slides'),
("other company",'CortexOS/crew/netie_brain.py','if company and mine and mine != company:','if False:','test_rule_one_company'),
("page order",'CortexOS/crew/netie_brain.py','raise NeedsYes("Only a person\'s own message or yes can teach','return Person("x","x"), "", COMPANY_ROOM\n        raise NeedsYes("Only a person\'s own message or yes can teach','test_rule_one_company'),
("colleague for another",'CortexOS/crew/netie_brain.py','        if kind == PREFERENCE and about and about != person.name and source.kind != YES:','        if False:','test_rule_a_colleague'),
]


def main() -> int:
    missed = 0
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "code"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", ".venv", "node_modules", "data"))
        for name, file, held, without, tests in RULES:
            path = copy / file
            text = path.read_text(encoding="utf-8")
            if held not in text:
                print(f"{name:<30} the code has moved: bring this list up to date")
                missed += 1
                continue
            path.write_text(text.replace(held, without, 1), encoding="utf-8")
            ran = subprocess.run([sys.executable, "-m", "pytest", "tests/test_crew_netie.py", "-q", "--no-header", "-k", tests], cwd=copy, capture_output=True, text=True, timeout=600, check=False)
            path.write_text(text, encoding="utf-8")
            missed += ran.returncode != 1
            print(f"{name:<30} {'caught' if ran.returncode == 1 else 'NOT CAUGHT'}", flush=True)
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
