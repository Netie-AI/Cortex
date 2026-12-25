"""The service-company test: a made-up software company in, checked figures and answers out.

    python -m bench.service_company.make /tmp/service_company
    python -m bench.service_company.run --base http://127.0.0.1:PORT --dms http://127.0.0.1:PORT --dir /tmp/service_company

Uploads every file to a running Crew and loads them into a new DMS space. Checks that DMS picks
the service page by itself, has every figure on it worked out, and puts the questions. Every
expected value is in ``truth.json``. One line for each check; exits 1 when any is a miss.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path
from typing import Any

from bench.new_company.run import Checks, call, judge


def _same(want: Any, cell: Any) -> bool:
    text = str(cell if cell is not None else "").strip()
    if isinstance(want, int):
        return re.fullmatch(r"-?\d+(\.\d+)?", text) is not None and abs(Decimal(text) - want) < Decimal("0.01")
    if re.fullmatch(r"\d{4}-\d\d(-\d\d)?", want):
        return text.startswith(want)
    return text.lower() == want.lower()


def judge_tile(want: Mapping[str, Any], tile: Any) -> tuple[bool, str]:
    """(is it right, what was wrong). A figure that is not ready is always a miss."""
    if not isinstance(tile, Mapping) or tile.get("status") != "ok":
        return False, f"not ready: {tile.get('status') if isinstance(tile, Mapping) else 'no such figure'}"
    rows = [list(r.values()) for r in tile.get("rows") or [] if isinstance(r, Mapping)]
    if len(rows) != want["rows"]:
        return False, f"{len(rows)} rows, not {want['rows']}"
    for group in want["holds"]:
        if not any(all(any(_same(w, c) for c in row) for w in group) for row in rows):
            return False, f"no row with {', '.join(map(str, group))}"
    if want.get("first") and not any(_same(want["first"], c) for c in rows[0]):
        return False, f"first is not {want['first']}"
    wrong = [w for w in want["not"] if any(_same(w, c) for row in rows for c in row)]
    return not wrong, f"should not hold {', '.join(wrong)}" if wrong else "as expected"


def run(base: str, dms: str, folder: Path) -> int:
    truth = json.loads((folder / "truth.json").read_text(encoding="utf-8"))
    checks = Checks()
    print(f"{'':4}  {'check':<28} {'expected':<26} got")
    made = call("POST", f"{base}/crew/gather/start", json.dumps({"company": truth["company"]}).encode())
    setup, space = f"{base}/crew/gather/{made['setup_id']}", made["space_id"]
    for name in truth["files"]:
        query = urllib.parse.urlencode({"filename": name})
        call("POST", f"{setup}/file?{query}", (folder / name).read_bytes(), "application/octet-stream")
    receipt = call("POST", f"{setup}/load", b"{}")
    sent = {t["name"]: t for t in receipt["tables"]}
    for name, rows in truth["tables"].items():
        got = sent.get(name, {})
        note = f"{got.get('rows_sent', 0)} rows" + ("" if got.get("taken") else f", not taken: {got.get('reason', 'not sent')}")
        checks.add(f"loaded: {name}", bool(got.get("taken")) and got.get("rows_sent") == rows, f"{rows} rows", note)

    page = f"{dms}/v1/business/{space}"
    chosen = (call("GET", page).get("template") or {}).get("id", "none")
    checks.add("the page chosen", chosen == truth["template"], truth["template"], chosen)
    for tile_id in truth["tiles"]:
        try:
            call("POST", f"{page}/tiles/{tile_id}/fit", b"{}")
        except RuntimeError as exc:
            print(f"      {tile_id}: {exc}")
    tiles = {t["id"]: t for t in call("GET", page)["tiles"]}
    for tile_id, want in truth["tiles"].items():
        good, said = judge_tile(want, tiles.get(tile_id))
        checks.add(tile_id, good, f"{want['rows']} rows, as in truth", said)

    for q in truth["questions"]:
        body = json.dumps({"question": q["ask"], "space_id": space}).encode()
        try:
            good, said = judge(q["kind"], q["expect"], call("POST", f"{dms}/v1/chat/ask", body))
        except RuntimeError as exc:
            good, said = False, str(exc)
        checks.add(q["id"], good, q["expect"], said)
    print(f"\n{len(checks.rows) - checks.missed} of {len(checks.rows)} right. Space {space}, setup {made['setup_id']}.")
    return 1 if checks.missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--base", required=True, help="address of the running Crew")
    parser.add_argument("--dms", required=True, help="address of the running DMS API")
    parser.add_argument("--dir", required=True, type=Path, help="folder that make.py wrote")
    args = parser.parse_args()
    if not (args.dir / "truth.json").is_file():
        print("There is no truth.json in that folder. Run bench/service_company/make.py first.")
        return 2
    try:
        return run(args.base.rstrip("/"), args.dms.rstrip("/"), args.dir)
    except RuntimeError as exc:
        print(f"MISS  stopped: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
