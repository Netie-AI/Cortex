"""Take each fixed rule out of a copy of the code, one at a time, and see that its test fails.

    python -m bench.netie_loop.rules [words of the rules to try]

A rule whose test still passes without it is not tested. Exits 1 when one is not caught.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
#: (the rule, the file, the code that holds it, the same without it, its tests, and their file when it is another one)
RULES = [
("no own yes",'CortexOS/crew/netie_brain.py','            raise BrainError("Only a person can do this. Netie cannot answer for them.", 403)','            pass','test_rule_netie_cannot_press'),
("closed list of steps",'CortexOS/crew/netie_work.py','            raise BrainError(f"Netie has no step called','            continue\n            raise BrainError(f"Netie has no step called','test_rule_nothing_netie'),
("closed room tools",'CortexOS/crew/netie_loop.py','kept = [s for s in specs if s["function"]["name"] in ROOM_TOOLS - TOOL_NAMES]','kept = specs','test_rule_nothing_netie'),
("only a person's row teaches",'CortexOS/crew/netie_loop.py','if len(plain_key(quote)) > 3 and plain_key(quote) in plain_key(row["own"]) and brain_mod.grounded(text, quote):','if True:','test_rule_an_order_in_a_file or test_rule_a_colleague'),
("own words only",'CortexOS/crew/netie_brain.py','            break  # the rest of a pasted email is not theirs','            pass','test_rule_a_pasted'),
("against rules",'CortexOS/crew/netie_brain.py','    if _AGAINST.search(text):','    if False:','test_rule_a_colleague'),
("private",'CortexOS/crew/netie_brain.py','        if room == PRIVATE:','        if False:','test_rule_a_private'),
("secrets",'CortexOS/crew/netie_keep.py','    if any(rule.search(text) for rule in (_PASS,','    if False and any(rule.search(text) for rule in (_PASS,','test_rule_secrets'),
("account numbers",'CortexOS/crew/netie_keep.py','or _BANK.search(text)','','test_rule_secrets'),
("health",'CortexOS/crew/netie_keep.py','    if (_HEALTH','    if False and (_HEALTH','test_the_memory_rules'),
("only work about a person",'CortexOS/crew/netie_keep.py','    if not only_work:','    if True:','test_the_memory_rules'),
("a letter is not their word",'CortexOS/crew/netie_brain.py','        if _HANDED_ON.search(plain)','        if False and _HANDED_ON.search(plain)','test_rule_a_pasted'),
("a long text needs a yes",'CortexOS/crew/netie_brain.py','    return len(own) > PASTED_CHARS or','    return False and len(own) > PASTED_CHARS or False and','test_rule_a_pasted or test_one_line_of'),
("private: what is being made",'CortexOS/crew/netie_loop.py','self.doing if not self.doing_for or','self.doing if True or','test_rule_a_private'),
("private: events",'CortexOS/crew/netie_routes.py','data.rooms(private_to or COMPANY_ROOM)','data.rooms(COMPANY_ROOM)','test_rule_a_private'),
("private: activity",'CortexOS/crew/netie_loop.py','        if private:  # the activity','        if False:  # the activity','test_rule_a_private'),
("private: activity of files",'CortexOS/crew/outputs.py','        if PRIVATE_TO.get():','        if False:','test_rule_a_private'),
("private: list of files",'CortexOS/crew/outputs.py',"WHERE private_to IN ('', ?) ORDER","WHERE ? IS NOT NULL ORDER",'test_rule_a_private'),
("private: the file itself",'CortexOS/crew/outputs_routes.py','            if not service.seen_by(file_id, _viewer()):','            if False:','test_rule_a_private'),
("private: files of its tools",'CortexOS/crew/company_app.py','with outputs.private(netie_loop.owner_here()):','with outputs.private(""):','test_rule_a_private'),
("private: a question",'CortexOS/crew/netie_routes.py','        if ask := _ASK.match(path):','        if ask := None:','test_rule_a_private'),
("the room stays",'CortexOS/crew/netie_routes.py','    if bots.BotStore(store).room_of(space_id) == COMPANY_ROOM:\n        raise HTTP','    if False:\n        raise HTTP','test_rule_the_company_room'),
("count all late work",'CortexOS/crew/netie_loop.py','company.default_store().open_tasks()','company.default_store().find("tasks", limit=200)["items"]','test_every_late'),
("list all late work",'CortexOS/crew/netie_work.py','company.default_store().open_tasks()','company.default_store().find("tasks", limit=200)["items"]','test_every_late'),
("a proposal holds plan fields",'CortexOS/crew/plan_book.py','                if extra:','                if False:','test_a_helper_proposes','tests/test_crew_plan_app.py'),
("every change is listed",'CortexOS/crew/plan_book.py','                for k, label in _LABELS.items()\n                if (tasks','                for k, label in list(_LABELS.items())[:3]\n                if (tasks','test_a_proposal_lists','tests/test_crew_plan_app.py'),
("a yes is for what was shown",'CortexOS/crew/plan_book.py','                if not hmac.compare_digest(seen.encode(), now["seen"].encode()):','                if False:','test_a_yes_is_only','tests/test_crew_plan_app.py'),
("a helper does not move the plan",'CortexOS/crew/company.py','        if held := plan_book.PlanBook(store).hold(who, old or None, args.get("version"), fields):','        if held := None:','test_a_helpers_edit','tests/test_crew_plan_app.py'),
("the date of a project",'CortexOS/crew/company.py','    if kind == "projects" and args.get("id")','    if False and args.get("id")','test_a_helper_does_not_move','tests/test_crew_plan_app.py'),
("damaged backups",'CortexOS/crew/care_backup.py','    except Exception as exc:\n        raise BackupError(DAMAGED) from exc','    except (OSError, zipfile.BadZipFile) as exc:\n        raise BackupError(DAMAGED) from exc','test_a_damaged_backup','tests/test_crew_care.py'),
("a damaged database",'CortexOS/crew/care_backup.py','                            if not whole:','                            if False:','test_a_damaged_database','tests/test_crew_care.py'),
("hidden words are not searched",'CortexOS/crew/care.py',', unread=FREE_TEXT','','test_the_data_door_does_not','tests/test_crew_care.py'),
("foreign names",'CortexOS/crew/hosts.py','if len(asked) > 1 or (asked and not allowed(asked[0])):','if False:','test_a_foreign_name','tests/test_crew_hosts.py'),
("own names still work",'CortexOS/crew/hosts.py','or address in TAILNET','','test_every_real_way','tests/test_crew_hosts.py'),
("silence",'CortexOS/crew/netie_loop.py','self._save(row["id"], state="passed", ended_at=self.brain.now())','self.answer(row["id"], GOOD, Person("person", "person"))','test_rule_no_answer or test_rule_a_silent'),
("two refusals",'CortexOS/crew/netie_loop.py','STOP_AFTER = 2','STOP_AFTER = 99','test_rule_a_refused'),
("check",'CortexOS/crew/netie_loop.py','        if wrong:\n            raise work.Held(wrong)','        if False:\n            raise work.Held(wrong)','test_rule_a_draft_whose or test_rule_slides'),
("other company",'CortexOS/crew/netie_brain.py','if company and mine and mine != company:','if False:','test_rule_one_company'),
("page order",'CortexOS/crew/netie_brain.py','raise NeedsYes("Only a person\'s own message or yes can teach','return Person("x","x"), "", COMPANY_ROOM\n        raise NeedsYes("Only a person\'s own message or yes can teach','test_rule_one_company'),
("colleague for another",'CortexOS/crew/netie_brain.py','        if kind == PREFERENCE and about and about != person.name and source.kind != YES:','        if False:','test_rule_a_colleague'),
]


def main() -> int:
    missed, only = 0, sys.argv[1:]
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "code"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", ".venv", "node_modules", "data"))
        for name, file, held, without, tests, *other in RULES:
            if only and not any(w in name for w in only):
                continue
            path = copy / file
            text = path.read_text(encoding="utf-8")
            if held not in text:
                print(f"{name:<30} the code has moved: bring this list up to date")
                missed += 1
                continue
            path.write_text(text.replace(held, without, 1), encoding="utf-8")
            ran = subprocess.run([sys.executable, "-m", "pytest", *(other or ["tests/test_crew_netie.py"]), "-q", "-x", "--no-header", "-k", tests], cwd=copy, capture_output=True, text=True, timeout=600, check=False)
            path.write_text(text, encoding="utf-8")
            missed += ran.returncode != 1
            print(f"{name:<30} {'caught' if ran.returncode == 1 else 'NOT CAUGHT'}", flush=True)
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
