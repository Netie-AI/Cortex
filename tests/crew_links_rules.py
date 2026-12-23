"""Takes each guard of links out, one at a time, and shows that its test fails without it.

    python -m tests.crew_links_rules [a word of the name ...]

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
L, X, U = (f"tests/test_crew_links{x}.py" for x in ("", "_text", "_ui"))
RULES = [
    ("a private event", "links.py", "if not store.sees(r, me.id):", "if False:", L, "somebody_elses"),
    ("a private thread", "links.py", 'if room not in {"", COMPANY_ROOM, me.id} or not', "if not", L, "somebody_elses"),
    ("a question in a private thread", "links.py", 'if (chat := chats.get(q["space_id"])) and not chat.get("gone"):', 'if chat := chats.get(q["space_id"], {"go": ""}):', L, "somebody_elses"),
    ("a drawing nobody kept", "links.py", "if store._sees(r, me)]", "]", L, "somebody_elses"),
    ("a page that only its maker knows", "links.py", "if store.opens(r, me) and not", "if not", L, "somebody_elses"),
    ("a private film", "links.py", "FROM films WHERE private_to IN ('', ?) AND", "FROM films WHERE (1 OR private_to = ?) AND", L, "somebody_elses"),
    ("a file from a private thread", "links.py", "FROM files WHERE private_to IN ('', ?) AND", "FROM files WHERE (1 OR private_to = ?) AND", L, "somebody_elses"),
    ("a skill of one's own", "links.py", "FROM skills WHERE owner IN ('', ?) AND", "FROM skills WHERE (1 OR owner = ?) AND", L, "somebody_elses"),
    ("old documents of one person", "links.py", "FROM docs WHERE {book.SEEN} AND", "FROM docs WHERE (1 OR owner = ?) AND", L, "somebody_elses"),
    ("research in a private thread", "links.py", "FROM jobs WHERE owner IN ('', ?) AND", "FROM jobs WHERE (1 OR owner = ?) AND", L, "somebody_elses"),
    ("no letters for a viewer", "links.py", 'if kind in KINDS and signin.may(person.role, "GET", KINDS[kind].part):', "if kind in KINDS:", L, "viewer_reads"),
    ("a viewer is offered nothing that changes", "links_about.py", "if person.role != signin.VIEWER or a not in _WRITES", "", L, "viewer_reads"),
    ("a viewer may ask at all", "signin.py", "or (method, path) in ASKS:", ":", L, "somebody_elses or viewer_reads"),
    ("only what I may see decides if a name is one thing", "links.py", "mine = [t for t in things if not t[1] or f\"|{person_id}|\" in t[1]]", "mine = list(things)", L, "private_twin or not_found_offered"),
    ("names that were left out are not told", "links.py", "{r: f for r, f in faces.items() if r in keep}", "faces", L, "names_numbers or not_found_offered or common_word or long_name or outside or twin or two_of"),
    ("who may see a hit of what links here", "links.py", 'AND {may} ORDER BY i.at DESC LIMIT ?", (ref, who, LOOK_AT))', 'AND (1 OR {may}) ORDER BY i.at DESC LIMIT ?", (ref, who, LOOK_AT))', L, "private_message"),
    ("what links here of a hidden thing", "links.py", 'if not kind or face.get("hidden") or face.get("lost"):', "if not kind:", L, "carries_no_name"),
    ("an error says nothing", "links.py", 'out.update({f"{kind}/{i}": LOST for i in ids})', "raise", L, "breaks_says"),
    ("no name of a private thing on the disk", "docs_store.py", "secret_mask.kept(_sheltered(blocks))", "secret_mask.kept(blocks)", L, "carries_no_name"),
    ("each reader gets his own names", "docs_store.py", 'return {**doc, "blocks": _relabelled(doc["blocks"], links.labels(refs, person))} if refs else doc', "return doc", L, "carries_no_name or new_name"),
    ("two readers are no quarrel", "docs_store.py", "base, mine, kept = (_relabelled(x, same) for x in (base, mine, kept))", "pass", L, "two_people_save"),
    ("a private name is not offered as words", "links.py", "label = f\"a private {face['word'].lower()}\" if private else", 'label = face["name"] if private else', L, "offered_for_a_private"),
    ("two of one name", "links.py", "elif len(there) > 1 and not outside:", "elif False:", L, "two_of_one_name or private_twin"),
    ("one word has to be written as a name", "links.py", "mine = [t for t in mine if _exact(text, start, end, t[2])]", "pass", L, "common_word"),
    ("one word is enough only for some", "links.py", 'r["kind"] not in ONE_WORD or ', "", L, "common_word"),
    ("the longest name wins", "links.py", "xs.sort(key=lambda x: -len(x[0]))", "xs.sort(key=lambda x: len(x[0]))", L, "longest_name"),
    ("a number and its name are one", "links.py", 'a, b = _with_name(text, a, b, faces[there[0]]["name"])', "pass", L, "names_numbers or two_of_one"),
    ("gone is said", "links.py", 'if face.get("gone"):\n                out[ref] =', 'if False:\n                out[ref] =', L, "what_is_gone"),
    ("a mark from outside", "links_text.py", '"plain" if outside or not split(m[2])[0] else "mark"', '"mark"', X, "from_outside or marks_ids"),
    ("an id from outside", "links_text.py", "    if not outside:\n        for m in CODE", "    if True:\n        for m in CODE", X, "from_outside"),
    ("whose address it is", "links_text.py", 'ref = _of_address(said) if not host or host in homes else ""', "ref = _of_address(said)", X, "another_house"),
    ("a path that climbs", "links_text.py", 's in {"", ".", ".."} or', "", X, "no_ref"),
    ("a name stays in its brackets", "links_text.py", 'safe = re.sub(r"([\\\\\\[\\]*`~])", r"\\\\\\1", said)', "safe = said", X, "break_out"),
    ("a mark in a letter names nothing", "find_index.py", "*(() if kind in SILENT else links_text", "*(() if False else links_text", L, "mark_in_a_letter"),
    ("a letter that is not here any more", "links_find.py", 'index.check("mail",', '(lambda *_: None)("mail",', L, "taken_away"),
    ("an older index is read again", "find_index.py", 'DELETE FROM followed; PRAGMA', "PRAGMA", L, "earlier_build"),
    ("the key stays here", "links_about.py", 'return {"note": NO_READ if exc.code in {403, 404} else str(exc)}', 'return {"note": key}', L, "may_not_read_code"),
    ("code for who works here", "links_about.py", "if me.role != signin.VIEWER else", "if True else", L, "with_a_connection"),
    ("a line stays as high", "ui/co-links.css", ".ln, .dx-at.is-known { padding: 1px 5px 1px 4px;", ".ln, .dx-at.is-known { display: inline-block; padding: 4px 5px 4px 4px;", U, "as_high"),
    ("only what is vouched for looks like a chip", "ui/co-links.js", 'el.className = (quiet ? "ln-found" : "ln")', 'el.className = "ln"', U, "never_look"),
    ("one question for a page", "ui/co-links.js", "if (!timer) timer = setTimeout(ask, 8);", "ask();", U, "shows_names or 300"),
    ("a change is seen", "ui/company.js", "if (!QUIET.test(path)) Co.links?.stale();", ";", U, "three_facts"),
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
                print(f"NOT FOUND  {what}: the guard is written in another way now", flush=True)
                bad += 1
                continue
            path.write_text(text.replace(old, new, 1), encoding="utf-8")
            got = subprocess.run([sys.executable, "-m", "pytest", tests, "-q", "-x", "-p", "no:cacheprovider", "-k", which], cwd=copy, capture_output=True, text=True, timeout=400, env={**os.environ, "PYTHONPATH": str(copy)})
            path.write_text(text, encoding="utf-8")
            failed = got.returncode == 1 and "failed" in got.stdout
            bad += not failed
            print(f"{'the test fails' if failed else 'STILL PASSES  '}  without: {what}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
