"""Run one planning cycle: python3 -m inventory_agent --help"""

from __future__ import annotations

import argparse
import csv
import shutil
import sys
from datetime import date
from pathlib import Path

from . import config, dashboard, data_sources
from .approval import ApprovalIncomplete, FileDecider, InteractiveDecider, run_approvals
from .decision_log import DecisionLog
from .execution import Executor
from .risks import detect_risks
from .validation import validate_and_consolidate

MARKER = ".inventory-agent-output"


def prepare_output(out: Path) -> None:
    """Clear the previous run, but never delete a folder the agent didn't create."""
    if out.exists():
        if not (out / MARKER).exists() and any(out.iterdir()):
            sys.exit(f"Refusing to overwrite {out}: it wasn't created by the agent. Pass a different --out.")
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / MARKER).write_text("Created by inventory_agent; replaced on every run.\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m inventory_agent", description=__doc__)
    parser.add_argument("--data", default="data/sample", help="folder with the input CSVs (default: data/sample)")
    parser.add_argument("--out", default="output", help="folder for results (default: output)")
    parser.add_argument("--as-of", type=date.fromisoformat, default=config.SAMPLE_AS_OF,
                        help=f"planning date, YYYY-MM-DD (default: {config.SAMPLE_AS_OF})")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--report-only", action="store_true",
                      help="stop after the dashboard; ask for no approvals and execute nothing")
    mode.add_argument("--decisions", type=Path,
                      help="JSON file of approval decisions instead of asking at the terminal")
    args = parser.parse_args(argv)

    out = Path(args.out)
    prepare_output(out)
    log = DecisionLog(out / "decision_log.jsonl")

    # Step 1: retrieve
    raw = data_sources.load(Path(args.data))
    log.record("1 retrieve", "data_retrieved", skus=len(raw.shopify_products), purchase_orders=len(raw.purchase_orders))

    # Steps 2-3: validate and consolidate
    validation = validate_and_consolidate(raw, log)
    with (out / "human_review_queue.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["sku", "reason"])
        w.writeheader()
        w.writerows(validation.review_queue)

    # Steps 4-7: review, compare, classify, prioritize
    recs, sku_metrics = detect_risks(validation.positions, raw.vendor_terms, args.as_of, log)

    # Step 8: dashboard
    report_path = out / "dashboard.md"
    dashboard.write(report_path, dashboard.render(args.as_of, validation, recs, sku_metrics))
    print(f"Planning date {args.as_of}: {len(validation.positions)} SKUs validated, "
          f"{len(validation.review_queue)} blocked for human review, {len(recs)} recommendations.")
    print(f"Dashboard: {report_path}")

    if args.report_only or not recs:
        log.record("8 dashboard", "cycle_stopped_before_approval")
        return 0

    # Step 9: human approval gate
    decide = FileDecider(args.decisions) if args.decisions else InteractiveDecider()
    try:
        approved, outcomes = run_approvals(recs, decide, log)
    except ApprovalIncomplete as e:
        log.record("9 approval", "approval_incomplete", reason=str(e))
        print(f"\nStopped: {e}. Every recommendation must be approved or rejected.")
        print("Nothing was executed. Run the agent again to make the decisions.")
        return 1

    # Steps 10-14: execute approved actions, update records
    executor = Executor(raw, out, args.as_of, log)
    outcomes += [executor.execute(rec) for rec in approved]
    executor.finalize()
    outcomes.sort(key=lambda o: o["rec_id"])

    dashboard.write(report_path, dashboard.render(args.as_of, validation, recs, sku_metrics, outcomes))
    log.record("14 update records", "cycle_complete")

    print("\nResults:")
    for o in outcomes:
        print(f"  {o['rec_id']:<10} {o['sku']:<11} {o['outcome']}: {o['detail']}")
    print(f"\nUpdated dashboard, POs, escalations and decision log are in {out}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
