"""Make the files of a small software company that does not exist, with answers a person can check.

    python -m bench.service_company.make OUT_DIR

Every name is invented and the same call always writes the same bytes. The counts are the short
lists below, so each answer in ``truth.json`` can be worked out by hand from this page. Two forms
of the same GitHub data are written: ``raw/`` as GitHub's REST service answers, and
``github_*.json`` as the company app hands it to Set up. The second is written here from the lists,
not by the code that turns one into the other, so a test can compare them.
"""

from __future__ import annotations

import csv
import io
import json
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

COMPANY = "Quellmont Byte Works"
OWNER = "quellmont-byte"
NOTE = "Made-up company for a test. No person, business or number here is real."
READ_ON = date(2026, 12, 18)  # a Friday, so the last week is not finished

REPOS = ["quell-api", "quell-app", "quell-docs"]
OLD_REPO = "quell-attic"  # archived: its open issue is not open work
ANA, BRAM, CORI, BOT = "ana-velquist", "bramtoller", "cori-hesp", "patchwick[bot]"
#: Pull requests merged in each week, the first week starting Monday 14 September 2026.
FIRST_WEEK = date(2026, 9, 14)
FINISHED = [3, 4, 2, 5, 4, 6, 3, 5, 7, 4, 6, 5, 8, 2]  # 64
#: Who merged them, over and over: of every 8, Ana 4, Bram 2, Cori 1 and the bot 1.
TURNS = [ANA, BRAM, ANA, CORI, BOT, ANA, BRAM, ANA]
#: Open pull requests: title, days open, draft, reviews. Three wait more than 7 days and are no draft.
OPEN_PULLS = [
    ("Add export to calendar", 2, False, []),
    ("Tidy the sign-in page", 5, False, [(ANA, "COMMENTED")]),
    ("Try a new cache", 20, True, []),
    ("Speed up the search", 9, False, [(ANA, "CHANGES_REQUESTED")]),
    ("Fix the rounding of tax", 15, False, []),
    ("Move files to cold storage", 30, False, [(BRAM, "CHANGES_REQUESTED"), (BRAM, "APPROVED")]),
]
REVIEW_WORDS = ["no review yet", "commented", "no review yet", "changes requested", "no review yet", "approved"]
DROPPED_PULLS = 3  # closed and never merged: not finished work
CLOSED_ISSUES = 40
OPEN_ISSUE_DAYS = [1, 3, 6, 10, 14, 21, 28, 45, 61]  # 9 issues, 189 days in all, 21 on average
#: The checks on each main branch: how many passed, failed and were skipped.
CHECKS = {"quell-api": (3, 1, 0), "quell-app": (5, 0, 1), "quell-docs": (1, 0, 0)}

#: lead, stage, value, owner, next step, last contact
LEADS = [
    ("Fernhollow Clinics", "new", 12000, "Ana", "Send the demo link", "2026-12-15"),
    ("Tarn and Pebble", "new", 8000, "Ana", "", "2026-11-20"),
    ("Moss Yard Rentals", "new", 5000, "Bram", "Call on Monday", "2026-12-11"),
    ("Isobar Tutors", "new", 7000, "Bram", "Ask for a contact", "2026-12-01"),
    ("Cobble Lane Freight", "talking", 26000, "Ana", "Second meeting", "2026-12-14"),
    ("Umber Print House", "talking", 15000, "Cori", "", "2026-10-30"),
    ("Saltmarsh Foods", "talking", 19000, "Cori", "Send two references", "2026-12-09"),
    ("Dovetail Legal", "proposal", 48000, "Ana", "Answer the questions on price", "2026-12-16"),
    ("Wren Street Dental", "proposal", 22000, "Bram", "", "2026-12-02"),
    ("Pipit Travel", "won", 30000, "Ana", "", "2026-11-11"),
    ("Larkfield School", "won", 14000, "Cori", "", "2026-09-22"),
    ("Granite Gym", "lost", 9000, "Bram", "", "2026-10-05"),
]
#: 14 whole months, October 2025 to November 2026. Month k counts from 0.
MONTHS = [(2025, m) for m in range(10, 13)] + [(2026, m) for m in range(1, 12)]
SUPPLIERS = [("Hostbarrow", "Hosting", 900, 20), ("Lumenpay", "Salaries", 9500, 0), ("Quillbox", "Software", 340, 0), ("Deskory", "Rent", 1800, 0)]


def _iso(day: date | None, hour: int = 3) -> str | None:
    return None if day is None else f"{day.isoformat()}T{hour:02d}:15:00Z"


def _user(login: str) -> dict[str, Any]:
    return {"login": login, "type": "Bot" if login.endswith("[bot]") else "User"}


def _pulls() -> list[dict[str, Any]]:
    """Every pull request, in the order it was opened inside its repository."""
    out: list[dict[str, Any]] = []
    for week, count in enumerate(FINISHED):
        for k in range(count):
            merged = FIRST_WEEK + timedelta(days=7 * week + k % 5)
            out.append({"title": f"Change {len(out) + 1}", "by": TURNS[len(out) % 8], "opened": merged - timedelta(days=1 + k % 3), "merged": merged, "closed": merged, "draft": False, "reviews": [], "review": ""})
    for k in range(DROPPED_PULLS):
        on = date(2026, 10, 6 + 7 * k)
        out.append({"title": f"Idea {k + 1} not taken", "by": CORI, "opened": on, "merged": None, "closed": on + timedelta(days=4), "draft": False, "reviews": [], "review": ""})
    for (title, days, draft, reviews), said in zip(OPEN_PULLS, REVIEW_WORDS, strict=True):
        out.append({"title": title, "by": CORI, "opened": READ_ON - timedelta(days=days), "merged": None, "closed": None, "draft": draft, "reviews": reviews, "review": said})
    for n, pull in enumerate(out):
        pull["repo"] = REPOS[n % 3]
    return out


def _issues() -> list[dict[str, Any]]:
    out = [{"title": f"Report {k + 1}", "by": [ANA, BRAM][k % 2], "opened": date(2026, 9, 1) + timedelta(days=k), "closed": date(2026, 9, 5) + timedelta(days=2 * k)} for k in range(CLOSED_ISSUES)]
    out += [{"title": f"Request {k + 1}", "by": CORI, "opened": READ_ON - timedelta(days=days), "closed": None} for k, days in enumerate(OPEN_ISSUE_DAYS)]
    for n, issue in enumerate(out):
        issue["repo"] = REPOS[n % 3]
    return [*out, {"title": "Left behind", "by": BRAM, "opened": date(2024, 2, 1), "closed": None, "repo": OLD_REPO}]


def _numbered() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """GitHub counts issues and pull requests of one repository together."""
    issues, pulls = _issues(), _pulls()
    for repo in [*REPOS, OLD_REPO]:
        for n, item in enumerate([i for i in [*issues, *pulls] if i["repo"] == repo], 1):
            item["number"] = n
    return issues, pulls


def _raw(issues: list[dict[str, Any]], pulls: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {"repos.json": []}
    for repo in [*REPOS, OLD_REPO]:
        out["repos.json"].append({"name": repo, "owner": {"login": OWNER}, "default_branch": "main", "private": True, "archived": repo == OLD_REPO, "language": "Python", "created_at": "2024-01-08T02:00:00Z", "pushed_at": _iso(READ_ON)})
        mine = [i for i in issues if i["repo"] == repo]
        theirs = [p for p in pulls if p["repo"] == repo]
        listed = [{"number": i["number"], "title": i["title"], "body": "SECRET TEXT", "state": "closed" if i["closed"] else "open", "state_reason": "completed" if i["closed"] else None, "created_at": _iso(i["opened"]), "closed_at": _iso(i["closed"]), "user": _user(i["by"]), "assignees": [], "labels": [{"name": "bug"}]} for i in mine]
        listed += [{"number": p["number"], "title": p["title"], "state": "open" if p["closed"] is None else "closed", "user": _user(p["by"]), "pull_request": {}} for p in theirs]
        out[f"issues/{repo}.json"] = listed
        out[f"pulls/{repo}.json"] = [{"number": p["number"], "title": p["title"], "body": "SECRET TEXT", "state": "closed" if p["closed"] else "open", "draft": p["draft"], "created_at": _iso(p["opened"]), "merged_at": _iso(p["merged"]), "closed_at": _iso(p["closed"]), "user": _user(p["by"])} for p in theirs]
        for p in theirs:
            if p["closed"] is None:
                out[f"reviews/{repo}-{p['number']}.json"] = [{"user": _user(who), "state": said, "submitted_at": _iso(READ_ON, k)} for k, (who, said) in enumerate(p["reviews"])]
        if repo in CHECKS:
            passed, failed, skipped = CHECKS[repo]
            ends = ["success"] * passed + ["failure"] * failed + ["skipped"] * skipped
            out[f"checks/{repo}.json"] = {"total_count": len(ends), "check_runs": [{"name": f"job {n}", "head_sha": "c0ffee1234567890", "status": "completed", "conclusion": end} for n, end in enumerate(ends)]}
    return out


def _export(issues: list[dict[str, Any]], pulls: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    read_on = READ_ON.isoformat()

    def kind(who: str) -> str:
        return "bot" if who == BOT else "person"

    def state(item: dict[str, Any]) -> str:
        return "merged" if item.get("merged") else "closed" if item["closed"] else "archived" if item["repo"] == OLD_REPO else "open"

    order = [*REPOS[:2], OLD_REPO, REPOS[2]]  # by name
    issues, pulls = (sorted(x, key=lambda i: (order.index(i["repo"]), i["number"])) for x in (issues, pulls))
    return {
        "repositories": [{"repository": r, "default_branch": "main", "private": True, "archived": r == OLD_REPO, "language": "Python", "created_at": "2024-01-08T02:00:00Z", "last_push_at": _iso(READ_ON)} for r in order],
        "issues": [{"repository": i["repo"], "number": i["number"], "title": i["title"], "state": state(i), "closed_as": "completed" if i["closed"] else None, "created_at": _iso(i["opened"]), "closed_at": _iso(i["closed"]), "author": i["by"], "author_kind": kind(i["by"]), "assignees": "", "labels": "bug", "read_on": read_on} for i in issues],
        "pull_requests": [{"repository": p["repo"], "number": p["number"], "title": p["title"], "state": state(p), "draft": p["draft"], "review_state": p["review"], "created_at": _iso(p["opened"]), "merged_at": _iso(p["merged"]), "closed_at": _iso(p["closed"]), "author": p["by"], "author_kind": kind(p["by"]), "read_on": read_on} for p in pulls],
        "checks": [{"repository": r, "branch": "main", "commit": "c0ffee1234", "state": "failing" if CHECKS[r][1] else "passing", "checks": sum(CHECKS[r]), "passed": CHECKS[r][0], "failed": CHECKS[r][1], "skipped": CHECKS[r][2], "running": 0, "read_on": read_on} for r in REPOS],
    }


def _csv(head: list[str], rows: list[tuple[Any, ...]]) -> bytes:
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows([head, *rows])
    return out.getvalue().encode("ascii")


def _truth(tables: dict[str, int]) -> dict[str, Any]:
    stuck = [title for title, days, draft, _ in OPEN_PULLS if days > 7 and not draft]
    waiting = [lead for lead, stage, _v, _o, step, _c in LEADS if stage not in {"won", "lost"} and not step]
    stages = {s: sum(x[1] == s for x in LEADS) for s in ("new", "talking", "proposal")}
    k = len(MONTHS) - 1
    money_in = 12000 + 500 * k + 8000
    spent = sum(base + step * k for _s, _c, base, step in SUPPLIERS)
    last_full = (FIRST_WEEK + timedelta(days=7 * 12)).isoformat()
    age = sum(OPEN_ISSUE_DAYS) // len(OPEN_ISSUE_DAYS)
    every_in = sum(20000 + 500 * n for n in range(len(MONTHS)))
    return {
        "company": COMPANY, "note": NOTE, "template": "service", "tables": tables,
        # Each group of cells must stand together in one row; nothing in "not" may be in any row.
        "tiles": {
            "work_by_week": {"rows": len(FINISHED), "holds": [[last_full, FINISHED[12]], [FIRST_WEEK.isoformat(), FINISHED[0]]], "not": []},
            "open_work": {"rows": 1, "holds": [[len(OPEN_ISSUE_DAYS), age, max(OPEN_ISSUE_DAYS)]], "not": []},
            "stuck_reviews": {"rows": len(stuck), "holds": [[s] for s in stuck], "not": ["Try a new cache", "Tidy the sign-in page"]},
            "checks_now": {"rows": len(CHECKS), "holds": [["quell-api", "failing"], ["quell-app", "passing"], ["quell-docs", "passing"]], "not": []},
            "work_by_person": {"rows": 4, "holds": [[ANA]], "first": ANA, "not": []},
            "leads_by_stage": {"rows": 3, "holds": [[s, n] for s, n in stages.items()], "not": ["won", "lost"]},
            "leads_no_next_step": {"rows": len(waiting), "holds": [[w] for w in waiting], "not": ["Pipit Travel", "Granite Gym"]},
            "money_in_by_month": {"rows": len(MONTHS), "holds": [["2026-11", money_in]], "not": []},
            "spending_by_month": {"rows": len(MONTHS), "holds": [["2026-11", spent]], "not": []},
            "spending_by_supplier": {"rows": 4, "holds": [["Lumenpay"]], "first": "Lumenpay", "not": []},
        },
        "questions": [
            {"id": "merged_all", "ask": "How many pull requests were merged in total?", "kind": "number", "expect": str(sum(FINISHED))},
            {"id": "merged_by_bots", "ask": "How many merged pull requests were written by a bot?", "kind": "number", "expect": str(sum(FINISHED) // 8)},
            {"id": "open_issues", "ask": "How many issues are in the state open?", "kind": "number", "expect": str(len(OPEN_ISSUE_DAYS))},
            {"id": "failing", "ask": "Which repository has failing checks?", "kind": "name", "expect": "quell-api"},
            {"id": "money_in", "ask": "How much money was received in payments in November 2026?", "kind": "number", "expect": str(money_in)},
            {"id": "money_in_all", "ask": "What is the total amount of all payments received?", "kind": "number", "expect": str(every_in)},
            {"id": "spent", "ask": "What was the total spending in November 2026?", "kind": "number", "expect": str(spent)},
            {"id": "best_lead", "ask": "Which lead in the stage proposal has the highest value?", "kind": "name", "expect": "Dovetail Legal"},
        ],
    }


def make(folder: Path) -> dict[str, Any]:
    """Write every file and ``truth.json`` into ``folder``. Returns the truth."""
    folder.mkdir(parents=True, exist_ok=True)
    issues, pulls = _numbered()
    for name, body in _raw(issues, pulls).items():
        path = folder / "raw" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(body, indent=1) + "\n", encoding="ascii")
    files = {f"github_{t}.json": (json.dumps(rows, indent=1) + "\n").encode("ascii") for t, rows in _export(issues, pulls).items()}
    files["leads.csv"] = _csv(
        ["lead", "stage", "value_myr", "owner", "next_step", "last_contact_on"], list(LEADS)
    )
    paid, spent = [], []
    for k, (year, month) in enumerate(MONTHS):
        paid += [(date(year, month, 5), "Pipit Travel", 12000 + 500 * k), (date(year, month, 20), "Larkfield School", 8000)]
        spent += [(date(year, month, 3 + 7 * n), supplier, category, base + step * k) for n, (supplier, category, base, step) in enumerate(SUPPLIERS)]
    files["payments.csv"] = _csv(["received_on", "customer", "amount_myr"], paid)
    files["spending.csv"] = _csv(["paid_on", "supplier", "category", "amount_myr"], spent)
    for name, data in files.items():
        (folder / name).write_bytes(data)
    truth = _truth(
        {
            "github_repositories": 4, "github_issues": len(issues), "github_pull_requests": len(pulls), "github_checks": len(CHECKS),
            "leads": len(LEADS), "payments": len(paid), "spending": len(spent),
        }
    )
    truth["files"] = sorted(files)
    (folder / "truth.json").write_text(json.dumps(truth, indent=1) + "\n", encoding="ascii")
    return truth


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -m bench.service_company.make OUT_DIR")
    made = make(Path(sys.argv[1]))
    print(f"{made['company']} (made up): {len(made['files'])} files, raw/ and truth.json in {sys.argv[1]}")
