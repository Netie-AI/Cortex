"""How often the payment warnings are right, on invented mails in English, Malay and Chinese.

    python -m bench.mail_warn.score [dev|heldout]

A wrong warning is an ordinary mail that gets one. A miss is a fraud that gets none. Every sender is unknown to the
company here, which is the harder case. ``heldout`` was written before the rules ran on anything: do not tune on it.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from CortexOS.crew import mail_warn

CASES = json.loads((Path(__file__).parent / "cases.json").read_text(encoding="utf-8"))


def language(text: str) -> str:
    if re.search("[\u4e00-\u9fff]", text):
        return "Chinese"
    return "Malay" if len(re.findall(r"\b(?:salam|kami|saya|sila|akaun|untuk|dan|anda|telah|sudah|boleh|tolong|mohon|bayaran|beli|hantar)\b", text, re.I)) >= 2 else "English"


def score(part: str) -> dict[str, Any]:
    out: dict[str, Any] = {"wrong": [], "missed": [], "count": {}}
    for kind in ("normal", "fraud"):
        for m in CASES[part][kind]:
            row = {"from_name": m["name"], "from_addr": m["address"], "subject": m["subject"], "new": m["text"], "text": m["text"], "auth": "", "bulk": 0}
            got = mail_warn.look(row, mail_warn.Known())
            lang = language(m["text"])
            tally = out["count"].setdefault((kind, lang), [0, 0])
            tally[0] += 1
            tally[1] += bool(got)
            if kind == "normal" and got:
                out["wrong"].append((lang, m["subject"], got[0]["kind"]))
            if kind == "fraud" and not got:
                out["missed"].append((lang, m["subject"]))
    return out


def main() -> None:
    part = sys.argv[1] if len(sys.argv) > 1 else "heldout"
    got = score(part)
    for (kind, lang), (n, warned) in sorted(got["count"].items()):
        print(f"{part} {kind:7} {lang:8} {n:3} mails, {warned:3} warned")
    print("wrong warnings:", got["wrong"] or "none")
    print("missed:", got["missed"] or "none")


if __name__ == "__main__":
    main()
