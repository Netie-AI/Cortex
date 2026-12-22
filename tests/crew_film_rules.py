"""Takes each rule of the films out, one at a time, and shows that a test then fails.

    python -m tests.crew_film_rules [--only WORD]

Works in a scratch copy, so nothing here is changed. A rule whose test still passes without it is printed as
NOT PROVEN, and the exit code is 1.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILM, CHECK = "tests/test_crew_film.py", "tests/test_crew_film_check.py"
#: rule, file under CortexOS/crew, what is there, what stands there instead, the test file, the words that choose its tests
RULES: list[tuple[str, str, str, str, str, str]] = [
    ("a figure must be on the slides", "film_words.py", "        if odd:\n", "        if False:\n", FILM, "not_on_the_slides"),
    ("a figure in words is a figure", "film_words.py", "sorted(set(written) | (found - known))", "sorted(set(written))", FILM, "not_on_the_slides"),
    ("doubled is a figure", "film_words.py", "if m.lower() not in whole.lower():", "if False:", FILM, "not_on_the_slides"),
    ("a number is not a share", "film_words.py", "        if loose:", "        if False:", FILM, "not_a_share"),
    ("a figure without slides needs its source", "film_words.py", "if missing := unsourced(text, sources):", "if missing := []:", FILM, "asks_where"),
    ("what is wrong stops the making", "film.py", 'and not any(x["wrong"] for x in lines) and not secret', "", FILM, "not_on_the_slides"),
    ("inside slides are not chosen", "film_words.py", 'if not u["inside"]] or', "] or", FILM, "not_chosen_by_themselves"),
    ("a secret is covered when it is kept", "film.py", 'words = {k: secret_mask.kept(clean(given.get(k), most))', "words = {k: clean(given.get(k), most)", FILM, "secret_never"),
    ("no voice, no pretending", "film.py", 'if not voice["ready"]:', "if False:", FILM, "without_a_voice"),
    ("the voice files are compared", "film_voice.py", "return _hash(str(path), about.st_size, about.st_mtime_ns) == want", "return True", FILM, "was_changed"),
    ("a download is compared", "film_voice.py", "if hashlib.sha256(data).hexdigest() != want:", "if False:", FILM, "another_hash"),
    ("no English voice for Chinese", "film.py", 'or any(film_draw._CJK.search(s["line"]) for s in body["scenes"])', "", FILM, "borrowed_voice"),
    ("the first bytes and the named reader", "film_clips.py", 'return ""\n\n\ndef inside', 'return "guess"\n\n\n_READ["guess"] = []\n\n\ndef inside', FILM, "names_another_file"),
    ("a pointer in a mov is not followed", "film_clips.py", '"-enable_drefs", "0", "-use_absolute_path", "0"', '"-enable_drefs", "1", "-use_absolute_path", "1"', FILM, "pictures_in_another_file"),
    ("the reader is named", "film_clips.py", '"-use_absolute_path", "0", "-f", "mov"]', '"-use_absolute_path", "0"]', FILM, "left_to_guess"),
    ("sound may not name another file", "video.py", 'CLOSED = ["-protocol_whitelist", "file", "-format_whitelist", KINDS]', "CLOSED: list[str] = []", FILM, "is_no_sound"),
    ("a link is not a clip", "film_clips.py", "if not plain or path.parent != root or path.resolve() != path:", "if not path.exists():", FILM, "not_followed"),
    ("a stop kills what it started", "video.py", "            os.killpg(worker.pid, signal.SIGKILL)", "            worker.kill()", FILM, "has_started_too"),
    ("a stop is asked for all the time", "video.py", "            if stop():\n                raise Stopped\n            if any(", "            if any(", FILM, "at_once"),
    ("only the check says done", "film.py", "        if film_check.passed(found):\n            file", "        if True:\n            file", FILM, "by_nothing_else"),
    ("a key in it is not shown", "film.py", "        if _shows_secret(run):\n", "        if False:\n", FILM, "not_even_shown"),
    ("mended once", "film.py", "and (mended := self.mend(found)):", "and (mended := []):", FILM, "mended_once"),
    ("a gone program is not known", "film.py", "self._set(film_id, state=UNKNOWN", "self._set(film_id, state=MAKING", FILM, "program_is_gone"),
    ("the second edit is refused", "film.py", 'if version is not None and version != row["version"]:', "if False:", FILM, "second_of_two"),
    ("a private film is only its owner's", "film.py", "WHERE id = ? AND private_to IN ('', ?)\", (film_id, viewer)).fetchone()\n        if found", "WHERE id = ? OR id = ?\", (film_id, viewer)).fetchone()\n        if found", FILM, "seen_heard_and_named"),
    ("a private film is in nobody else's list", "film.py", 'rows = db.execute("SELECT id FROM films WHERE private_to IN (\'\', ?)', 'rows = db.execute("SELECT id FROM films WHERE \'\' != ?||\'x\'', FILM, "seen_heard_and_named"),
    ("the file of a private film is private", "film.py", 'with outputs.private(row["private_to"]), trail.job(', "with trail.job(", FILM, "seen_heard_and_named"),
    ("a film of private slides is private", "film.py", "if deck_id and private_of(self.service, deck_id):", "if False:", FILM, "private_slides"),
    ("private sound stays out", "film.py", 'if body["sound"] and private_of(', "if False and private_of(", FILM, "private_sound"),
    ("a private film needs a yes for the mail", "film.py", 'if row["private_to"] and not seen_by_all:', "if False:", FILM, "only_after_a_yes"),
    ("a helper's private film is private", "film.py", "private=bool(outputs.PRIVATE_TO.get()))", "private=False)", FILM, "in_a_private_thread"),
    ("black", "film_check.py", "for a, b in re.findall(r\"black_start", "for a, b in [] and re.findall(r\"black_start", CHECK, "each_fault_is_found and black"),
    ("frozen", "film_check.py", "for x in re.findall(r\"freeze_start", "for x in [] and re.findall(r\"freeze_start", CHECK, "each_fault_is_found and frozen"),
    ("loudness", "film_check.py", "LOUD[0] <= loud <= LOUD[1], f", "True, f", CHECK, "each_fault_is_found and too"),
    ("silence", "film_check.py", 'saw["loud"] is None or saw["loud"] < -60', "False", CHECK, "each_fault_is_found and silent"),
    ("a lost line", "film_check.py", "if _level(path, a, b, stop) < -40", "if False", CHECK, "each_fault_is_found and lost"),
    ("the first picture", "film_check.py", "            first_empty = empty(picture)", "            first_empty = False", CHECK, "each_fault_is_found and first"),
    ("cut and covered words", "film_check.py", "likeness(seen.crop(box), mask.crop(box)) < SEEN", "False", CHECK, "each_fault_is_found and words"),
    ("words too short to read", "film_check.py", "> MOST_WORDS_A_SECOND), None)", "> 1e9), None)", CHECK, "too_short"),
    ("own clips are read", "film_check.py", "if what := must_not_show(read_words(", "if False and must_not_show(read_words(", CHECK, "own_clip_is_read"),
    ("not read is not good", "film_check.py", "elif own and not can_read:", "elif False:", CHECK, "was_not_read"),
    ("words of the film are looked through", "film_check.py", "if what := must_not_show(text):", "if False:", CHECK, "without_a_reader"),
    ("only dark and still can be waved through", "film_check.py", "for k in accepted if k in MAY_ACCEPT", "for k in accepted", CHECK, "say_yes_only"),
]  # fmt: skip


def proven(scratch: Path, rule: tuple[str, str, str, str, str, str]) -> str:
    name, file, there, instead, test, words = rule
    path = scratch / "CortexOS" / "crew" / file
    whole = path.read_text(encoding="utf-8")
    if whole.count(there) != 1:
        return f"the text is there {whole.count(there)} times"
    path.write_text(whole.replace(there, instead), encoding="utf-8")
    try:
        got = subprocess.run([sys.executable, "-m", "pytest", test, "-q", "-x", "--no-header", "-p", "no:cacheprovider", "-k", words], cwd=scratch, capture_output=True, text=True, timeout=600, check=False)  # noqa: S603
    finally:
        path.write_text(whole, encoding="utf-8")
    if got.returncode == 1 and " failed" in got.stdout:
        return ""
    return {0: "every test still passed", 5: "no test was chosen"}.get(got.returncode, f"the tests did not run (code {got.returncode})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    only = ap.parse_args().only
    chosen = [r for r in RULES if only.lower() in r[0].lower()]
    missing = 0
    with tempfile.TemporaryDirectory(prefix="film-rules-") as temp:
        scratch = Path(temp) / "cortex"
        shutil.copytree(ROOT, scratch, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__", "data", "bench", ".venv"))
        os.environ.setdefault("CREW_VIDEO_WORKERS", "1")
        for rule in chosen:
            why = proven(scratch, rule)
            missing += bool(why)
            print(f"{'NOT PROVEN' if why else 'ok':<11}{rule[0]}{': ' + why if why else ''}", flush=True)
    print(f"{len(chosen) - missing} of {len(chosen)} rules proven")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
