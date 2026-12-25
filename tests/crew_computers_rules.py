"""Takes each rule of the helpers' computers out, one at a time, and shows that its test fails.

    python -m tests.crew_computers_rules [word]

It changes a copy of the files in a folder of its own, never the ones here."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOOR, BOX, CREW = "tests/test_crew_computer_door.py", "tests/test_crew_computer_box.py", "tests/test_crew_computers.py"
#: rule, file, what stands there, what takes its place, the test that must fail
RULES = [
    ("every answer of a name must be public", "computer_box/door.py", "if not all(is_public(ip)", "if not any(is_public(ip)", DOOR, "leads_inside"),
    ("the far end is looked at once more", "computer_box/door.py", "if not is_public(there) or", "if False and", DOOR, "far_end"),
    ("dial the number that was checked", "computer_box/door.py", "asyncio.open_connection(ip, port", "asyncio.open_connection(host, port", DOOR, "changes_its_answer"),
    ("no live connection at the door", "computer_box/door.py", 'if "h2" not in alpn(hello)', "if False", DOOR, "live_connection"),
    ("numbers written in other ways", "computer_box/door.py", "socket.inet_ntoa(socket.inet_aton(host.rstrip(\".\")))", '"8.8.8.8"', DOOR, "however_it_is_written"),
    ("what sends is held", "computer_box/browser.py", 'return self._hold(tab, p, method, url, kind, turned, "", now)', "return go()", BOX, "one_yes_sends"),
    ("the yes is for the letters that were shown", "computer_box/browser.py", "if yes and h.digest != digest:", "if False:", BOX, "one_yes_sends"),
    ("a renamed thing is not pressed", "computer_box/browser.py", 'if thing.kind != "part" and name and clean(name, look.NAME) != thing.name:', "if False:", BOX, "gone_or_renamed"),
    ("a covered thing is not pressed", "computer_box/browser.py", "if self._lands(tab, thing, x, y, dx, dy):", "if True:", BOX, "lies_over"),
    ("only a person fills a password", "computer_box/browser.py", "if thing.secret or (thing.sid, thing.bid) in tab.secrets:", "if False:", BOX, "cannot_fill"),
    ("a helper sees nothing meanwhile", "computer_box/browser.py", "if self.mode == PERSON:\n            raise Refusal(\"A person has", "if False:\n            raise Refusal(\"A person has", BOX, "helper_gets_nothing"),
    ("what was typed in secret is covered", "computer_box/browser.py", 'text = text.replace(word, "(hidden)")', "pass", BOX, "never_comes_out"),
    ("a read that says delete is held", "computer_box/browser.py", 'return f\'It opens an address that says "{word}".\'', 'return ""', BOX, "held_by_its_address"),
    ("typed words in an address are held", "computer_box/browser.py", "return f'The address takes along", "return '' and f'The address takes along", BOX, "carries_off"),
    ("one computer, one helper", "CortexOS/crew/computers.py", "if p.id not in taken and", "if", CREW, "never_share"),
    ("wiped for another chat", "CortexOS/crew/computers.py", 'self.wire(pick.id).json("POST", "/clean", {}, wait=90)', "pass", CREW, "finds_it_wiped"),
    ("the first press counts", "CortexOS/crew/computers.py", "        if not first:\n", "        if False:\n", CREW, "one_yes_goes_once"),
    ("forty steps", "CortexOS/crew/computers.py", 'if steps and job["used"] + steps > job["most"]:', "if False:", CREW, "forty_steps"),
    ("a private thread is its owner's", "CortexOS/crew/computers.py", '(not job["owner"] or job["owner"] == person.id)', "True", CREW, "private_thread"),
    ("only who took over sees", "CortexOS/crew/computers.py", 'if job["taken_by"] != person.id:\n                raise', "if False:\n                raise", CREW, "only_the_one"),
    ("known by its mark", "CortexOS/crew/computers.py", "!= p.mark:", '== "":', CREW, "known_by_its_mark"),
    ("the fields are erased after the answer", "CortexOS/crew/computers.py", 'left = {k: shows.get(k) for k in ("method", "host", "button", "page_host")}', "left = shows", CREW, "one_yes_goes_once"),
    ("a page cannot close its mark", "CortexOS/crew/computers_tools.py", 'text.replace("<", "(").replace(">", ")")', "text", CREW, "inside_its_marks"),
    ("no key goes out", "CortexOS/crew/computers_tools.py", "if secret_mask.mask(text).found:", "if False:", CREW, "keys_and_company"),
    ("a yes needs a person's hand", "CortexOS/crew/computers_routes.py", 'by = hand(request) if body["yes"] else hand_to_stop(request)', 'by = _me()', CREW, "another_website or moves_the_mouse"),
]  # fmt: skip


def main() -> int:
    word, bad = " ".join(sys.argv[1:]), 0
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "r"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "__pycache__", "node_modules", ".pytest_cache", "data", "*.db"))
        (copy / "data").mkdir(exist_ok=True)
        for rule, file, was, now, test, name in RULES:
            if word and word not in rule + file:
                continue
            path = copy / file
            text = path.read_text(encoding="utf-8")
            if was not in text:
                print(f"GONE  {rule}: its line is not in {file} any more")
                bad += 1
                continue
            path.write_text(text.replace(was, now), encoding="utf-8")
            code = subprocess.run([sys.executable, "-m", "pytest", test, "-q", "-x", "-p", "no:cacheprovider", "-k", name], cwd=copy, env={**os.environ, "PYTHONPATH": str(copy)}, capture_output=True, check=False).returncode
            path.write_text(text, encoding="utf-8")
            print(f"{'ok   ' if code == 1 else 'WRONG'} {rule}", flush=True)
            bad += code != 1
    print(f"{bad} rules are not held by a test" if bad else "Every rule has a test that fails without it.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
