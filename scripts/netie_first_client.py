"""Turn a team's GitHub work, and a few CSV files, into the files Set up accepts. Standard library only.

    GITHUB_TOKEN=... python scripts/netie_first_client.py --owner NAME --out DIR
    python scripts/netie_first_client.py --owner NAME --downloaded RAW --out DIR --leads leads.csv --spending spending.csv

Reads only. The token is taken from an environment variable (``--token-env``, normally
GITHUB_TOKEN), never from the command line, and is not printed or written. Writes
``github_repositories.json``, ``github_issues.json``, ``github_pull_requests.json``,
``github_checks.json`` and a checked copy of each CSV into DIR. Drop them all into Set up.
Every author is marked ``person`` or ``bot`` in ``author_kind``. An automatic tool that works
through a person's own account cannot be told apart from that person.

DIR may not be inside a git checkout, so a company's data is never one command from a commit.

RAW holds replies that were already downloaded, for example with ``gh api --paginate``:
    repos.json  issues/REPO.json  pulls/REPO.json  reviews/REPO-NUMBER.json  checks/REPO.json
Only repos.json must be there. Whatever else is missing is said, not guessed. How old open work is
gets counted up to the day repos.json was saved; give ``--read-on`` when that is not the day.

CSV columns (* must be there). Dates like 2026-12-31, amounts like 1234.50, currency like MYR:
    leads.csv     lead* stage* owner value currency next_step created_on last_contact_on
                  stage is any word; "won" and "lost" mean the lead is closed
    spending.csv  paid_on* supplier* amount* currency* category
    payments.csv  received_on* customer* amount* currency*
When a file uses one currency, its amount column is written as ``amount_myr`` and so on, because
that is where the figures read their currency from. With several, the currency column stays.
"""

from __future__ import annotations

import argparse
import csv
import email.message
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request
from collections import Counter
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from CortexOS.crew import connections  # noqa: E402 - it uses the standard library only

CSV_FILES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {  # must be there, may be there
    "leads": (("lead", "stage"), ("owner", "value", "currency", "next_step", "created_on", "last_contact_on")),
    "spending": (("paid_on", "supplier", "amount", "currency"), ("category",)),
    "payments": (("received_on", "customer", "amount", "currency"), ()),
}


class Problem(Exception):
    """One plain sentence for the person."""


# -- replies already on disk ---------------------------------------------------


def documents(text: str) -> Any:
    """One reply from a file of one or more pages written one after the other."""
    pages, at, decoder = [], 0, json.JSONDecoder()
    while at < len(text):
        if text[at].isspace():
            at += 1
            continue
        page, at = decoder.raw_decode(text, at)
        pages += page if isinstance(page, list) and page and all(isinstance(p, list) for p in page) else [page]
    if all(isinstance(p, list) for p in pages):
        return [row for p in pages for row in p]
    if all(isinstance(p, dict) for p in pages):
        whole = dict(pages[0])
        for page in pages[1:]:
            for key, value in page.items():
                if isinstance(value, list) and isinstance(whole.get(key), list):
                    whole[key] = whole[key] + value
        return whole
    raise ValueError("lists and records are mixed")


def from_folder(folder: Path) -> connections.Opener:
    """Answers GitHub's addresses from files. A file that is not there is GitHub's 'not found'."""

    def named(path: str) -> str:
        parts = [unquote(p) for p in path.strip("/").split("/")]
        if any(p in {"", ".", ".."} or "/" in p or "\\" in p for p in parts[:3]):
            return ""
        if parts[0] in {"orgs", "users"} and parts[2:] == ["repos"]:
            return "repos.json"
        if parts[0] != "repos" or len(parts) < 4:
            return ""
        repo, what = parts[2], parts[3]
        if what in {"issues", "pulls"} and len(parts) == 4:
            return f"{what}/{repo}.json"
        if what == "pulls" and parts[5:] == ["reviews"] and parts[4].isdigit():
            return f"reviews/{repo}-{parts[4]}.json"
        return f"checks/{repo}.json" if what == "commits" and parts[5:] == ["check-runs"] else ""

    def opener(req: urllib.request.Request) -> tuple[dict[str, str], bytes]:
        path = urlsplit(req.full_url).path
        if re.fullmatch(r"/users/[^/]+", path):
            return {}, b'{"type": "Organization"}'
        name = named(path)
        if not name or not (folder / name).is_file():
            raise urllib.error.HTTPError(req.full_url, 404, "not downloaded", email.message.Message(), io.BytesIO())
        return {}, json.dumps(documents((folder / name).read_text(encoding="utf-8-sig"))).encode()

    return opener


# -- the CSV files -------------------------------------------------------------


def read_csv(kind: str, path: Path) -> tuple[list[str], list[list[str]]]:
    """(columns, rows), checked. A cell that is not what its column says stops the file."""
    need, may = CSV_FILES[kind]
    with path.open(encoding="utf-8-sig", newline="") as handle:
        got = [r for r in csv.reader(handle) if any(c.strip() for c in r)]
    head = [c.strip().lower().replace(" ", "_") for c in got[0]] if got else []
    missing, extra = [c for c in need if c not in head], [c for c in head if c not in need + may]
    if missing or extra or len(set(head)) != len(head):
        said = [f"needs {', '.join(missing)}" if missing else "", f"does not know {', '.join(extra) or 'a repeated column'}" if extra or not missing else ""]
        raise Problem(f"{path.name}: {kind}.csv " + " and ".join(s for s in said if s) + f". Its columns are {', '.join(need + may)}.")
    rows = []
    for n, raw in enumerate(got[1:], 2):
        if len(raw) != len(head):
            raise Problem(f"{path.name}: row {n} has {len(raw)} cells, not {len(head)}.")
        row = dict(zip(head, (c.strip() for c in raw), strict=True))
        for name in need:
            if not row[name]:
                raise Problem(f"{path.name}: row {n} has no {name}.")
        for name, value in row.items():
            if value and name.endswith("_on"):
                _check(path, n, name, value, lambda v: date.fromisoformat(v) if re.fullmatch(r"\d{4}-\d\d-\d\d", v) else 1 / 0)
            elif value and name in {"value", "amount"}:
                _check(path, n, name, value, lambda v: Decimal(v) if re.fullmatch(r"-?\d+(\.\d+)?", v) else 1 / 0)
            elif name == "currency":
                if value and not re.fullmatch(r"[A-Za-z]{3}", value):
                    raise Problem(f"{path.name}: row {n}, currency {value!r} is not three letters.")
                row[name] = value.upper()
        if row.get("value") and not row.get("currency"):
            raise Problem(f"{path.name}: row {n} has a value and no currency.")
        rows.append([row[c] for c in head])
    if "currency" in head:
        at = head.index("currency")
        used = {r[at] for r in rows if r[at]}
        amount = next((i for i, c in enumerate(head) if c in {"value", "amount"}), None)
        if len(used) == 1 and amount is not None:
            head[amount] += "_" + next(iter(used)).lower()
            head, rows = [c for i, c in enumerate(head) if i != at], [[c for i, c in enumerate(r) if i != at] for r in rows]
    return head, rows


def _check(path: Path, n: int, name: str, value: str, read: Any) -> None:
    try:
        read(value)
    except (ValueError, ArithmeticError, InvalidOperation):
        like = "2026-12-31" if name.endswith("_on") else "1234.50"
        raise Problem(f"{path.name}: row {n}, {name} {value!r} is not like {like}.") from None


# -- all of it -----------------------------------------------------------------


def outside_git(folder: Path) -> Path:
    folder = folder.resolve()
    for at in (folder, *folder.parents):
        if (at / ".git").exists():
            raise Problem(f"{folder} is inside the git checkout {at}. Choose a folder outside it, so no company data can be committed.")
    return folder


def main(argv: list[str] | None = None, opener: connections.Opener | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--owner", required=True, help="the organisation or user on GitHub")
    parser.add_argument("--out", required=True, type=Path, help="folder to write, outside any git checkout")
    parser.add_argument("--downloaded", type=Path, help="folder of replies already downloaded; no network is used")
    parser.add_argument("--read-on", type=date.fromisoformat, help="with --downloaded: the day the replies were downloaded")
    parser.add_argument("--token-env", default="GITHUB_TOKEN", help="name of the environment variable with the token")
    for kind in CSV_FILES:
        parser.add_argument(f"--{kind}", type=Path, help=f"{kind}.csv, see the columns above")
    args = parser.parse_args(argv)
    try:
        out = outside_git(args.out)
        tables = {kind: read_csv(kind, getattr(args, kind)) for kind in CSV_FILES if getattr(args, kind)}
        key = os.environ.get(args.token_env, "").strip()
        if args.downloaded:
            if not (args.downloaded / "repos.json").is_file():
                raise Problem(f"There is no repos.json in {args.downloaded}.")
            key, opener = "files-only", from_folder(args.downloaded)
        elif not key:
            raise Problem(f"Put a read-only GitHub token in the environment variable {args.token_env}, or give --downloaded.")
        got = connections.pull("github", {"owner": args.owner, "key": key}, opener or connections._open)
        if args.downloaded:
            saved = datetime.fromtimestamp((args.downloaded / "repos.json").stat().st_mtime, timezone.utc).date()
            for row in (r for rows in got["tables"].values() for r in rows if "read_on" in r):
                row["read_on"] = (args.read_on or saved).isoformat()
        out.mkdir(parents=True, exist_ok=True)
        for table, rows in got["tables"].items():
            if rows:
                (out / f"github_{table}.json").write_text(json.dumps(rows, indent=1) + "\n", encoding="ascii")
            print(f"github_{table}: {len(rows)} rows")
        for kind, (head, rows) in tables.items():
            with (out / f"{kind}.csv").open("w", encoding="utf-8", newline="") as handle:
                csv.writer(handle, lineterminator="\n").writerows([head, *rows])
            print(f"{kind}: {len(rows)} rows")
    except (Problem, connections.ConnectionProblem) as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"Stopped: a file could not be read or written ({type(exc).__name__}).", file=sys.stderr)
        return 1
    by = Counter(r["author_kind"] for r in got["tables"]["pull_requests"] if r["state"] == "merged")
    print("Merged pull requests by " + (", ".join(f"{k}: {n}" for k, n in sorted(by.items())) or "nobody yet"))
    for note in got["notes"]:
        print(f"Note: {note}")
    print(f"Files are in {out}. They are private: do not commit them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
