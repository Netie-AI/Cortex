"""Takes each guard of the billing check out, one at a time, and shows that a test then fails.

    python -m tests.crew_billing_rules

It edits the source in place and puts it back. Do not run it while somebody else is working in the same folder.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECKS = "CortexOS/crew/billing.py"
READ = "CortexOS/crew/billing_read.py"
#: (what the guard is, file, the line as it is, the line broken, which tests must notice)
GUARDS = [
    ("overtime billed as normal is moved before the hours are compared", CHECKS, 'if "rates" in self.have else ZERO\n        moved', 'if False else ZERO\n        moved', "counts_each_ringgit_once"),
    ("hours that are not approved are never billable", CHECKS, 's["W" if a["approved"] else "U"] += a["hours"]', 's["W"] += a["hours"]', "not_approved"),
    ("an invoice line that stands twice is taken out first", CHECKS, "used = [x for x in lines if id(x) not in dropped]", "used = list(lines)", "line_twice"),
    ("two equal lines that were both worked are left alone", CHECKS, "n = min(len(same) - 1, int(spare // size)) if spare > 0 else 0\n            if n <= 0:\n                continue\n            spare -= n * size\n            dropped |= {id(x)", "n = len(same) - 1\n            if n <= 0:\n                continue\n            spare -= n * size\n            dropped |= {id(x)", "line_twice"),
    ("a subcontractor bill sent twice is not held twice", CHECKS, "kept = [b for b in bills if id(b) not in dropped]", "kept = bills", "each_ringgit_is_held_once"),
    ("the dearer rate is held only on hours that are not held already", CHECKS, "over += q((size - take) * (rate - b[\"agreed\"]))", "over += q(size * (rate - b[\"agreed\"]))", "each_ringgit_is_held_once"),
    ("a copied attendance row is counted once", CHECKS, "                continue\n            seen[same] = r", "            seen[same] = r", "copied_attendance"),
    ("part of a period without attendance is not compared", CHECKS, "        if partial:\n", "        if False:\n", "covers_two_months"),
    ("an unread row makes the finding please look", CHECKS, 'for_extra.append("Some attendance rows could not be read, and one of them may show these hours.")', "pass", "cannot_be_read"),
    ("nothing is worked out before the person has confirmed", CHECKS, '"confirmed": bool(settings.get("confirmed")) and ready and answered,', '"confirmed": ready and answered,', "never_joined_silently"),
    ("the wrong client is only said when the hours are equal", CHECKS, 'return f["role"], f["months"], tuple(sorted(f["hours"].items()))', 'return f["role"], f["months"]', "wrong_client"),
    ("a typed rate is marked as typed", CHECKS, "        if typed:\n            why.append", "        if False:\n            why.append", "typed_by_a_person"),
    ("a site with no attendance says so", CHECKS, "        if not work:\n            paid", "        if False:\n            paid", "in_no_attendance"),
    ("the same file is not added twice", CHECKS, "            if same:\n", "            if False:\n", "same_file_twice"),
    ("empty hours are not zero hours", READ, 'if r["hours"] is None and not r["ot_hours"]:', "if False:", "cannot_be_read"),
    ("a file with a password is named", READ, 'if data.startswith(b"\\xd0\\xcf\\x11\\xe0") and', "if False and", "password"),
]


def main() -> int:
    held = 0
    for what, file, was, broken, which in GUARDS:
        path = ROOT / file
        source = path.read_text(encoding="utf-8")
        if was not in source:
            print(f"NOT FOUND  {what}")
            continue
        path.write_text(source.replace(was, broken, 1), encoding="utf-8")
        try:
            got = subprocess.run([sys.executable, "-m", "pytest", "tests/test_crew_billing.py", "-q", "-x", "-p", "no:cacheprovider", "-k", which], cwd=ROOT, capture_output=True, text=True, timeout=600)  # noqa: S603
        finally:
            path.write_text(source, encoding="utf-8")
        ok = got.returncode == 1
        held += ok
        print(f"{'caught' if ok else 'MISSED'}     {what}")
    print(f"{held} of {len(GUARDS)} guards fail a test when broken")
    return 0 if held == len(GUARDS) else 1


if __name__ == "__main__":
    sys.exit(main())
