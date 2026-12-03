"""CLI: run or resume one insight run.

  python -m CortexOS.insight_agents run --space SPACE --question "..." [--mode single|review]
  python -m CortexOS.insight_agents resume --run-id RUN_ID [--dms-url URL]
  python -m CortexOS.insight_agents export --run-id RUN_ID --company NAME --out FILE

Environment:
  INSIGHT_DMS_URL / INSIGHT_DMS_KEY   the DMS measurement origin (DMS_AI_FLOOR=1)
  INSIGHT_PIN_LEAD / _ANALYST / _VERIFIER / _WRITER   free models only; the
      verifier must be served by a different model than the analyst
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from CortexOS.insight_agents.asker import DmsAsker
from CortexOS.insight_agents.export import scorer_report
from CortexOS.insight_agents.models import FreeRouteModels
from CortexOS.insight_agents.run import InsightRun
from CortexOS.insight_agents.store import RunStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m CortexOS.insight_agents")
    sub = parser.add_subparsers(dest="cmd", required=True)
    run_p = sub.add_parser("run", help="start a run")
    run_p.add_argument("--space", required=True)
    run_p.add_argument("--question", required=True)
    run_p.add_argument("--run-id")
    run_p.add_argument("--mode", choices=("single", "review"), help="force the mode")
    res_p = sub.add_parser("resume", help="resume a stopped run")
    res_p.add_argument("--run-id", required=True)
    for p in (run_p, res_p):
        p.add_argument("--dms-url")
        p.add_argument("--db", type=Path)
        p.add_argument("--out", type=Path, help="write the full run record here")
        p.add_argument("--parallel", type=int, default=4)
    exp_p = sub.add_parser("export", help="write a finished run in the A2 scorer shape")
    exp_p.add_argument("--run-id", required=True)
    exp_p.add_argument("--company", required=True)
    exp_p.add_argument("--dms-sha", default="")
    exp_p.add_argument("--claim-id", default="", help="one-claim report (single-figure id)")
    exp_p.add_argument("--db", type=Path)
    exp_p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.cmd == "export":
        row = RunStore(args.db).get(args.run_id)
        if row is None or row["status"] != "done" or not row["record"]:
            sys.stderr.write(f"run {args.run_id} is not finished\n")
            return 2
        report = scorer_report(
            row["record"], company=args.company, dms_sha=args.dms_sha, claim_id=args.claim_id
        )
        args.out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        return 0

    runner = InsightRun(
        DmsAsker(args.dms_url), FreeRouteModels(), db_path=args.db, max_parallel=args.parallel
    )
    from CortexOS.integrations.freeroute import FreeRouteStrictError

    try:
        if args.cmd == "run":
            record = runner.run(args.question, args.space, run_id=args.run_id, mode=args.mode)
        else:
            record = runner.resume(args.run_id)
    except FreeRouteStrictError as exc:
        # A pinned model is parked for longer than a short wait (a daily quota).
        # Finished steps are journaled; resume replays them and retries the rest.
        wait = "unknown" if exc.retry_after_s is None else f"{exc.retry_after_s} s"
        sys.stderr.write(
            f"stopped: OpenVault cannot serve pin {exc.model_requested} now "
            f"({exc.error_type}, retry after {wait}). Resume with: resume --run-id "
            f"{getattr(runner, 'run_id', '') or args.run_id}\n"
        )
        return 3

    if args.out:
        args.out.write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
    summary = {
        "run_id": record["run_id"],
        "mode": record["mode"],
        "spawned_units": record["spawned_units"],
        "model_calls": record["model_calls"],
        "steps_replayed": len(record["steps_replayed"]),
        "report": record["report"],
        "gaps": record["gaps"],
    }
    json.dump(summary, sys.stdout, indent=2, default=str)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
