"""Takes each guard of flows and of the map out, one at a time, and shows that its test fails without it.

    python -m tests.crew_flow_rules [a word of the name ...]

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
W, F, T, D, U = (f"tests/test_crew_flow{x}.py" for x in ("_words", "", "_things", "_draw", "_ui"))
RULES = [
    ("a step that sends cannot be added", "netie_work.py", "or _NEVER.search(name)", "", W, "another_part"),
    ("a draft brings its check", "netie_work.py", 'or (step.gives == "draft") != (step.check is not None)', "", W, "another_part"),
    ("a step that is not on the list", "flow_words.py", 'unknown = [s for s in steps if s["does"] not in ACTIONS]', "unknown = []", W, "cannot_bring_in or strange_answers"),
    ("only delete was asked", "flow_words.py", 'if never and never[0][0] != "send" and not _sources(left, world)', "if False and not _sources(left, world)", W, "never_put_to_a_model"),
    ("only send was asked, and no model", "flow_words.py", "len(left.split()) < 4:\n        raise", "False:\n        raise", W, "never_put_to_a_model"),
    ("the exact fault goes back", "flow_words.py", '**({"your last answer": last, "what is wrong with it": wrong[:8]} if wrong else {})', "", W, "told_once"),
    ("a column that is not there", "flow_words.py", 'wrong.append(f\'{named}: there is no column', 'str(f\'{named}: there is no column', W, "told_once"),
    ("types decide", "flow_words.py", "elif kinds[came] != kind:", "elif False:", W, "types_decide"),
    ("what does not fit is not offered", "flow_words.py", "if world.can(does) or not _fits(make({**given, **fake}), world):", "if False:", W, "nine_steps or only_what_fits"),
    ("nine steps", "flow_words.py", "if len(steps) > MOST_STEPS:", "if False:", W, "nine_steps"),
    ("what nobody brought in", "flow_words.py", "raise NotDrawn(why, nearest(sentence))\n    kinds", "pass\n    kinds", W, "nobody_brought_in"),
    ("no time that nobody asked for", "flow_words.py", 'made = {**made, "at": "", "days": []}', "pass", W, "time_that_was_said"),
    ("a try keeps no list", "netie_work.py", 'file = NO_FILE if ctx.trying else service._keep("xlsx"', 'file = service._keep("xlsx"', F, "try_changes_nothing"),
    ("a try keeps no slides", "netie_work.py", "    if not ctx.trying:\n        data, _checks", "    if True:\n        data, _checks", F, "try_changes_nothing"),
    ("a try writes no mail file", "netie_work.py", "    if ctx.trying:\n        service = outputs.current()\n        facts", "    if False:\n        service = outputs.current()\n        facts", F, "try_changes_nothing"),
    ("the draft is checked by reading again", "flow_make.py", "raise netie_work.Held(wrong)", "pass", F, "does_not_hold"),
    ("a line that says too much", "flow_steps.py", "if line and not _wrong_line(line, r):", "if line:", F, "says_too_much"),
    ("a person has to answer", "flow_make.py", "if does in flow_steps.PAUSES and not trying:", "if False:", F, "waits_for_a_person or no_ends_it"),
    ("only rows that are shown", "flow_make.py", "0 <= i < len(table[\"rows\"])", "True", F, "waits_for_a_person"),
    ("a second answer", "flow_make.py", 'if row["state"] != ASKS:', "if False:", F, "waits_for_a_person"),
    ("read again after a wait", "flow_make.py", 'steps[s["id"]] = {"state": "waiting"}\n', "pass\n", F, "reads_again or waits_for_a_day"),
    ("chosen rows stay after a wait", "flow_make.py", 'if any(s["does"] == "ask_person" for s in before):', "if False:", F, "person_chose"),
    ("somebody changed it first", "flow_make.py", '            row = self._flow(db, flow_id, me)\n            if row["tick"] != tick:\n                raise BrainError("Somebody changed this first.", 409)\n            n =', "            row = self._flow(db, flow_id, me)\n            n =", F, "model_thinks"),
    ("one run at a time", "flow_make.py", "going = db.execute(\"SELECT id FROM runs WHERE flow_id = ? AND state = ? ORDER BY rowid DESC LIMIT 1\", (flow_id, GOING)).fetchone()", "going = None", F, "second_press"),
    ("a drawing is its maker's", "flow_make.py", 'return bool(row["kept"]) or row["owner"] in {"", me.id}', "return True", F, "only_its_maker"),
    ("a private file", "flow_make.py", "with outputs.private(owner):", "with outputs.private(''):", F, "keeps_its_file_private"),
    ("a cut run is not alive", "flow_make.py", 'db.execute("UPDATE runs SET state = ?, steps = ?, tick = tick + 1 WHERE id = ?", (STOPPED, json.dumps(steps), r["id"]))', "pass", F, "restart"),
    ("no inner words", "flow_make.py", 'why="This step broke. What went wrong is written down for whoever looks after Netie."', "why=repr(sys.exc_info())", F, "inner_words"),
    ("the clock changes only with a press", "flow_make.py", "        return self._write(flow_id, tick, me, make)\n\n    def go_to", "        out = self._write(flow_id, tick, me, make)\n        return self.keep(flow_id, out['tick'], me) if out['kept'] else out\n\n    def go_to", F, "routine_of_netie"),
    ("a key in a sentence", "flow_make.py", "said = secret_mask.kept(clean(sentence, flow_words.MAX_WORDS))", "said = str(clean(sentence, flow_words.MAX_WORDS))", F, "key_in_a_sentence"),
    ("who may only read", "flow_routes.py", 'if who.role == "viewer":', "if False:", F, "only_read"),
    ("data cannot close the block", "flow_make.py", '.replace("<", "\\\\u003c").replace(">", "\\\\u003e")', "", F, "close_the_block"),
    ("somebody else's private hour", "flow_things.py", 'seen = "gone_at IS NULL AND (private = 0 OR owner = ?)"', 'seen = "gone_at IS NULL AND (1 OR owner = ?)"', T, "private_hour"),
    ("ties of what was taken out", "flow_things.py", "WHERE x.deleted_at IS NULL\")", 'WHERE 1")', T, "counted_at_once"),
    ("a lane past a layer", "flow_draw.py", "        for k in range(layer[a] + 1, layer[b]):\n            lane", "        for k in range(0):\n            lane", D, "three_thousand"),
    ("the fewest crossings", "flow_draw.py", "    if (sure := _surely(rows, hops)) is not None:\n        return sure\n", "", D, "avoided"),
    ("the same picture", "flow_draw.py", "    names = sorted(names, key=lambda n: key[n])\n    links = sorted(links, key=lambda e: (key[e[0]], key[e[1]]))\n    layer = layers", "    layer = layers", D, "same_work"),
    ("where the lines run on a phone", "flow_draw.py", "x = left - 6 - lane[a, b] * RAIL - RAIL / 2", "x = left + 40", D, "three_thousand"),
    ("the words on the page are read again", "ui/co-flows.js", 'if (e.status === 409) { await load(F.id); paint(); }', '', U, "changed_it_first"),
    ("the reader sees no buttons", "ui/co-flows.js", "const can = () => F?.can_change !== false", "const can = () => true", U, "only_read"),
]  # fmt: skip


def main(rules: list[tuple[str, str, str, str, str, str]] = RULES) -> int:
    """All of them, or with words behind the command only those with one of the words in their name."""
    bad = 0
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "copy"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__", "data", "bench", "docs", "*.db"))
        for what, name, old, new, tests, which in rules:
            if sys.argv[1:] and not any(w in what for w in sys.argv[1:]):
                continue
            path = copy / "CortexOS" / "crew" / name
            text = path.read_text(encoding="utf-8")
            if old not in text:
                print(f"NOT FOUND  {what}: the guard is written in another way now", flush=True)
                bad += 1
                continue
            path.write_text(text.replace(old, new, 1).replace("\nimport json\n", "\nimport json\nimport sys\n", 1) if "sys.exc_info" in new else text.replace(old, new, 1), encoding="utf-8")
            got = subprocess.run([sys.executable, "-m", "pytest", tests, "-q", "-x", "-p", "no:cacheprovider", "-k", which], cwd=copy, capture_output=True, text=True, timeout=400, env={**os.environ, "PYTHONPATH": str(copy)})
            path.write_text(text, encoding="utf-8")
            failed = got.returncode == 1 and "failed" in got.stdout
            bad += not failed
            print(f"{'the test fails' if failed else 'STILL PASSES  '}  without: {what}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
