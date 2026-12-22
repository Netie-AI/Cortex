"""The new-company test: scattered files in, checked answers out. Standard library only.

    python -m bench.new_company.make /tmp/new_company
    python bench/new_company/run.py --base http://127.0.0.1:PORT --dms http://127.0.0.1:PORT --dir /tmp/new_company

Uploads every file to a running Crew, loads the tables into a new DMS space, then
puts ten questions to DMS. Every expected value is in ``truth.json``. Prints one
line for each check and exits 1 when any is a miss.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

FEW_ROWS = 5  # a figure in a long list of rows is not an answer


def call(method: str, url: str, data: bytes | None = None, kind: str = "application/json", timeout: float = 400) -> Any:
    """The JSON that came back. An error answer raises ``RuntimeError`` with its text."""
    request = urllib.request.Request(url, data=data, method=method, headers={"content-type": kind})  # noqa: S310
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=timeout) as reply:
            return json.loads(reply.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"code {exc.code}: {exc.read(300).decode('utf-8', 'replace')}") from exc
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"no answer ({type(exc).__name__})") from exc


def numbers(text: str) -> list[Decimal]:
    out = []
    for raw in re.findall(r"(?<![\w.,-])-?\d[\d,]*(?:\.\d+)?(?![\w-])", text.replace("RM", " ").replace("MYR", " ")):
        try:
            out.append(Decimal(raw.replace(",", "")))
        except InvalidOperation:
            continue
    return out


def judge(kind: str, expect: str, got: Any) -> tuple[bool, str]:
    """(is it right, what was said). An abstention or a sample-data answer is always a miss."""
    if not isinstance(got, dict):
        return False, "no answer"
    text = str(got.get("text") or "").strip()
    said = " ".join(text.split())[:90]
    if got.get("demo_fallback_used"):
        return False, f"sample data: {said}"
    if got.get("abstained"):
        return False, f"would not answer: {said}"
    raw = got.get("rows")
    rows = [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []
    if len(rows) > FEW_ROWS:
        rows = []
    if kind == "name":
        first = " ".join(str(v) for v in rows[0].values()) if rows else ""
        return expect.lower() in text.lower() or expect.lower() in first.lower(), said
    found = numbers(text) + [n for r in rows for v in r.values() if not isinstance(v, bool) for n in numbers(str(v))]
    want = Decimal(expect)
    return any(abs(n - want) < Decimal("0.01") for n in found), said


class Checks:
    def __init__(self) -> None:
        self.rows: list[tuple[str, bool, str, str]] = []

    def add(self, name: str, good: bool, expect: str, got: str) -> None:
        self.rows.append((name, good, expect, got))
        print(f"{'pass' if good else 'MISS'}  {name:<28} {expect:<26} {got}", flush=True)

    @property
    def missed(self) -> int:
        return sum(not r[1] for r in self.rows)


def run(base: str, dms: str, folder: Path) -> int:
    truth = json.loads((folder / "truth.json").read_text(encoding="utf-8"))
    checks = Checks()
    print(f"{'':4}  {'check':<28} {'expected':<26} got")
    made = call("POST", f"{base}/crew/gather/start", json.dumps({"company": truth["company"]}).encode())
    setup = f"{base}/crew/gather/{made['setup_id']}"
    for name in truth["files"]:
        query = urllib.parse.urlencode({"filename": name})
        call("POST", f"{setup}/file?{query}", (folder / name).read_bytes(), "application/octet-stream")

    status = call("GET", setup)
    unread = sorted(s["name"] for s in status["sources"] if s["state"] == "not_read")
    checks.add("files not read", unread == truth["unreadable"], ", ".join(truth["unreadable"]), ", ".join(unread))
    uneven = [s["name"] for s in status["sources"] if s["rows_in"] != s["rows_kept"] + s["rows_skipped"]]
    checks.add("every row accounted for", not uneven, "all files", ", ".join(uneven) or "all files")
    tables = {t["name"]: t for s in status["sources"] for t in s["tables"]}
    for name, want in truth["tables"].items():
        if want["skipped"]:
            left = {k: v for k, v in want["skipped"].items() if v}
            got = tables.get(name, {}).get("skip_counts", {})
            checks.add(f"rows left out: {name}", got == left, str(sum(left.values())), str(sum(got.values())))
    pair = {(p["a"], p["b"]) for p in status["same_name"]} | {(p["b"], p["a"]) for p in status["same_name"]}
    two = truth["planted"]["one_name_two_ways"]
    checks.add("one name spelt two ways", tuple(two) in pair, "asked about", "asked about" if tuple(two) in pair else "not seen")

    receipt = call("POST", f"{setup}/load", b"{}")
    sent = {t["name"]: t for t in receipt["tables"]}
    for name, want in truth["tables"].items():
        got = sent.get(name, {})
        note = f"{got.get('rows_sent', 0)} rows" + ("" if got.get("taken") else f", not taken: {got.get('reason', 'not sent')}")
        checks.add(f"loaded: {name}", bool(got.get("taken")) and got.get("rows_sent") == want["rows"], f"{want['rows']} rows", note)
    checks.add("the load is complete", bool(receipt["ok"]), "yes", "yes" if receipt["ok"] else "no")

    for q in truth["questions"]:
        body = json.dumps({"question": q["ask"], "space_id": made["space_id"]}).encode()
        try:
            good, said = judge(q["kind"], q["expect"], call("POST", f"{dms}/v1/chat/ask", body))
        except RuntimeError as exc:
            good, said = False, str(exc)
        checks.add(q["id"], good, q["expect"], said)
    print(f"\n{len(checks.rows) - checks.missed} of {len(checks.rows)} right. Space {made['space_id']}, setup {made['setup_id']}.")
    return 1 if checks.missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--base", required=True, help="address of the running Crew")
    parser.add_argument("--dms", required=True, help="address of the running DMS API")
    parser.add_argument("--dir", required=True, type=Path, help="folder that make.py wrote")
    args = parser.parse_args()
    if not (args.dir / "truth.json").is_file():
        print("There is no truth.json in that folder. Run bench/new_company/make.py first.")
        return 2
    try:
        return run(args.base.rstrip("/"), args.dms.rstrip("/"), args.dir)
    except RuntimeError as exc:
        print(f"MISS  stopped: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
