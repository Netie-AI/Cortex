"""Run the Crew dev tasks against a live server and score what the user gets.

    python -m bench.crew_tasks.run --base http://127.0.0.1:8020
        [--only id,id] [--repeat N] [--json out.json] [--timeout 240] [--seed 7]

Exit code: 0 every run passed, 1 some did not, 2 could not start.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx

from bench.crew_tasks.client import CrewClient, RunError, TaskReport, Timing
from bench.crew_tasks.core import OUTCOMES, PASS, Task
from bench.crew_tasks.tasks import DEFAULT_SEED, build_tasks

DEV_NOTE = "Dev set. n=20 supports no accuracy claim, and tasks used to tune may not be used to score."


def pick(tasks: list[Task], only: str) -> list[Task]:
    wanted = [w.strip() for w in only.split(",") if w.strip()]
    unknown = sorted(set(wanted) - {t.id for t in tasks})
    if unknown:
        raise ValueError(f"unknown task: {', '.join(unknown)}. Known: {', '.join(t.id for t in tasks)}")
    return [t for t in tasks if not wanted or t.id in wanted]


def totals(reports: list[TaskReport]) -> dict[str, Any]:
    count = Counter(r.outcome for r in reports)
    return {
        "runs": len(reports),
        **{name: count.get(name, 0) for name in OUTCOMES},
        "seconds": round(sum(r.seconds for r in reports), 1),
        "model_calls": sum(r.model_calls for r in reports),
        "prompt_tokens": sum(r.prompt_tokens for r in reports),
        "completion_tokens": sum(r.completion_tokens for r in reports),
    }


def ascii_line(text: str, limit: int = 240) -> str:
    flat = " ".join(text.split()).encode("ascii", "backslashreplace").decode("ascii")
    return flat if len(flat) <= limit else flat[: limit - 3] + "..."


async def run_all(
    base: str,
    tasks: list[Task],
    *,
    repeat: int = 1,
    timeout_s: float = 240.0,
    timing: Timing | None = None,
) -> tuple[list[TaskReport], dict[str, Any]]:
    """Run every task in order, one at a time. Returns the reports and the server facts."""
    client = CrewClient(base, timing)
    reports: list[TaskReport] = []
    try:
        health = await client.health()
        await client.check_bots_api()
        server = {k: health.get(k) for k in ("provider", "computer_control")}
        print(ascii_line(f"server {base} model {json.dumps(server['provider'])} "
                         f"computer control {server['computer_control']}"))  # fmt: skip
        for _ in range(repeat):
            for task in tasks:
                r = await client.run_task(task, timeout_s)
                reports.append(r)
                print(
                    f"{r.outcome:8} {r.id:22} {r.seconds:6.1f}s {r.model_calls:3} calls "
                    f"{r.prompt_tokens + r.completion_tokens:7} tokens  {ascii_line(r.reason)}",
                    flush=True,
                )
    finally:
        await client.close()
        if client.left_behind:
            print(f"could not delete these bots: {sorted(client.left_behind)}", file=sys.stderr)
    return reports, server


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Score Cortex Crew on 20 dev tasks.", epilog=DEV_NOTE)
    ap.add_argument("--base", required=True, help="Crew server, for example http://127.0.0.1:8020")
    ap.add_argument("--only", default="", help="comma separated task ids")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--json", dest="json_path", default="", help="write the full report here")
    ap.add_argument("--timeout", type=float, default=240.0, help="seconds per task")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED, help="fixture seed")
    args = ap.parse_args(argv)
    if args.repeat < 1 or args.timeout <= 0:
        ap.error("--repeat and --timeout must be positive")
    try:
        tasks = pick(build_tasks(args.seed), args.only)
    except ValueError as exc:
        ap.error(str(exc))
    try:
        reports, server = asyncio.run(
            run_all(args.base, tasks, repeat=args.repeat, timeout_s=args.timeout)
        )
    except (httpx.HTTPError, RunError) as exc:
        print(f"cannot use {args.base}: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    summary = totals(reports)
    print(" ".join(f"{k}={v}" for k, v in summary.items()))
    print(DEV_NOTE)
    if args.json_path:
        body = {
            "note": DEV_NOTE,
            "base": args.base,
            "seed": args.seed,
            "timeout_s": args.timeout,
            "server": server,
            "totals": summary,
            "tasks": [asdict(r) for r in reports],
        }
        Path(args.json_path).write_text(json.dumps(body, indent=2) + "\n", encoding="ascii")
    return 0 if all(r.outcome == PASS for r in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
