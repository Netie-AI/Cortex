"""Takes each guard of the warehouse out, one at a time, and shows that its test fails without it.

    python -m tests.crew_stock_rules [words of the name]

Works on a copy in a temporary folder. Nothing here is changed.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
S, A = "tests/test_crew_stock.py", "tests/test_crew_stock_ask.py"
RULES = [
    ("a quantity is the sum of its moves", "stock.py", "UPDATE held SET qty = qty + NEW.qty WHERE place = NEW.dst", "UPDATE held SET qty = qty + NEW.qty + 1 WHERE place = NEW.dst", S, "random_moves"),
    ("never below nothing, in the file", "stock.py", "qty INTEGER NOT NULL CHECK (qty >= 0), PRIMARY KEY", "qty INTEGER NOT NULL, PRIMARY KEY", S, "file_itself_refuses"),
    ("never below nothing, in words", "stock.py", "if now < qty:", "if False:", S, "all_or_none or last_box"),
    ("a move is never changed", "stock.py", "CREATE TRIGGER IF NOT EXISTS moves_stay BEFORE UPDATE ON moves BEGIN SELECT RAISE(ABORT, 'a move is never changed'); END;", "", S, "file_itself_refuses"),
    ("a move is never taken out", "stock.py", "CREATE TRIGGER IF NOT EXISTS moves_keep BEFORE DELETE ON moves BEGIN SELECT RAISE(ABORT, 'a move is never taken out'); END;", "", S, "file_itself_refuses"),
    ("added up again on a start", "stock.py", "        self.settle()\n\n    def close", "\n    def close", S, "kept_wrongly"),
    ("one writer at a time", "stock.py", 'self._db.execute("BEGIN IMMEDIATE")', 'self._db.execute("BEGIN")', S, "last_box"),
    ("a count says what it saw", "stock.py", 'if milli(m["seen"], "What the page said", zero=True) != now:', "if False:", S, "second_of_two"),
    ("the same press twice", "stock.py", 'if row["hash"] != said:', 'if True:\n            return key, said, None\n        if row["hash"] != said:', S, "same_press_twice"),
    ("another change with the same key", "stock.py", 'if row["hash"] != said:', "if False:", S, "same_press_twice"),
    ("a move is put right once", "stock.py", 'if done := self.one("SELECT * FROM moves WHERE fixes = ?", (row["seq"],)):', "if done := None:", S, "put_right_by_another"),
    ("what was put right is no pick", "stock.py", "FROM moves m WHERE kind = 'picked' AND day >= ? AND NOT EXISTS (SELECT 1 FROM moves f WHERE f.fixes = m.seq) GROUP BY item, day", "FROM moves m WHERE kind = 'picked' AND day >= ? GROUP BY item, day", S, "put_right_does_not_count"),
    ("days with nothing there", "stock.py", "if d >= first[i] and (began > 0 or took.get(d)):", "if d >= first[i]:", S, "days_without_stock"),
    ("not enough to say", "stock.py", "elif weeks < LEAST_WEEKS:", "elif False:", S, "not_enough_to_say"),
    ("picked in one week only", "stock.py", "elif busy < 2:", "elif False:", S, "not_enough_to_say"),
    ("a lot past its date is for nobody", "stock.py", 'if item in waiting and not (lots[lot]["best"] and lots[lot]["best"] < today.isoformat()):', "if item in waiting:", S, "goes_by_the_date"),
    ("no more than is waited for", "stock.py", "if kind == PICKED and qty > left:", "if False:", S, "goes_by_the_date"),
    ("a yes is checked again", "stock.py", "got = self._do(row[\"kind\"], json.loads(row[\"body\"]), who, f\"suggestion-{suggestion_id}\") if yes else {}", "got = {}", S, "only_suggest"),
    ("a suggestion is tried first", "stock.py", "        self._try(kind, body, who)\n", "", S, "only_suggest"),
    ("a try leaves nothing", "stock.py", "                raise Enough\n", "                pass\n", S, "only_suggest"),
    ("the block a helper reads", "stock.py", '.replace("<", "\\\\u003c").replace(">", "\\\\u003e")', "", S, "close_the_block"),
    ("the made-up one only when there is none", "stock.py", 'if store.one("SELECT 1 FROM moves LIMIT 1") or store.one("SELECT 1 FROM places LIMIT 1"):', "if False:", S, "one_press"),
    ("the day of the company", "stock.py", "clock or (lambda: day.today())", "clock or date.today", S, "right_on_any_day or page_gets_all"),
    ("rows that cannot be read", "stock_files.py", 'if read["wrong"] and body.get("leave_out") is not True:', "if False:", S, "looked_at_first"),
    ("moved since the look", "stock_files.py", 'if not body.get("instead") and body.get("moment") !=', 'if False and body.get("moment") !=', S, "between_the_look"),
    ("the made-up one goes only when said", "stock_files.py", 'if body.get("instead") is not True:', "if False:", S, "only_when_said"),
    ("a cell that looks like a formula", "stock_files.py", "tables_files.safe(c) if isinstance(c, str) else", "c if isinstance(c, str) else", S, "out_as_csv"),
    ("who may only read", "stock_routes.py", 'if who.role == "viewer":', "if False:", S, "only_read"),
    ("another website", "stock_routes.py", "dependencies=[Depends(customer_gate)]", "dependencies=[]", S, "another_website"),
    ("what was not understood is named", "stock_ask.py", "            out.unused.append(w)\n", "            pass\n", A, "not_understood"),
    ("a not is no answer", "stock_ask.py", "        out.unused.append(said_not[0].strip())\n", "        pass\n", A, "not_understood"),
    ("a figure a model made up", "stock_ask.py", "if made_up := _figures(say) - known:", "if made_up := set():", A, "made_up_is_thrown"),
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
                print(f"NOT FOUND  {what}: the guard is written in another way now")
                bad += 1
                continue
            path.write_text(text.replace(old, new, 1), encoding="utf-8")
            got = subprocess.run([sys.executable, "-m", "pytest", tests, "-q", "-x", "-p", "no:cacheprovider", "-k", which], cwd=copy, capture_output=True, text=True, timeout=300)
            path.write_text(text, encoding="utf-8")
            failed = got.returncode == 1 and "failed" in got.stdout
            bad += not failed
            print(f"{'the test fails' if failed else 'STILL PASSES  '}  without: {what}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
