"""Step 9: the human approval gate.

Nothing executes unless a person explicitly approves it. A rejection records the
reason. If the person also gives a new quantity, the agent replans the action
and presents it again for a fresh decision (steps 9a-9b).

Decisions come from either:
- InteractiveDecider: asks at the terminal, or
- FileDecider: a JSON file, for demos and tests, e.g.
  {"REC-01": {"decision": "approve"},
   "REC-02": {"decision": "reject", "reason": "Budget freeze", "new_quantity": 200},
   "REC-02-R1": {"decision": "approve"}}
  Any recommendation missing from the file stays pending and is not executed.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from .decision_log import DecisionLog
from .models import Recommendation
from .risks import ACTION_LABELS, CANCEL_PO, CREATE_PO, REDUCE_PO, RISK_LABELS

Decider = Callable[[Recommendation], dict]


class FileDecider:
    def __init__(self, path: Path):
        self.decisions = json.loads(Path(path).read_text())

    def __call__(self, rec: Recommendation) -> dict:
        return self.decisions.get(rec.rec_id, {"decision": "skip"})


class InteractiveDecider:
    def __call__(self, rec: Recommendation) -> dict:
        print()
        print(f"── {rec.rec_id} · {rec.priority} priority · {rec.sku}")
        print(f"   {RISK_LABELS[rec.risk_type]} → {ACTION_LABELS[rec.action]}"
              + (f" {rec.po_number}" if rec.po_number else "")
              + (f", quantity {rec.quantity}" if rec.quantity is not None else ""))
        print(f"   Impact: ${rec.financial_impact:,.0f} {rec.impact_label}")
        print(f"   Why: {rec.rationale}")
        try:
            choice = input("   [a]pprove, [r]eject, or [s]kip for now? ").strip().lower()
            if choice.startswith("a"):
                return {"decision": "approve"}
            if choice.startswith("r"):
                reason = input("   Reason for rejecting: ").strip()
                decision = {"decision": "reject", "reason": reason}
                if rec.quantity is not None:
                    q = input("   New quantity for the agent to replan with (Enter to drop): ").strip()
                    if q:
                        decision["new_quantity"] = int(q)
                return decision
        except (EOFError, ValueError):
            pass
        return {"decision": "skip"}


def replan(rec: Recommendation, new_quantity: int, reason: str) -> Recommendation | None:
    """Rebuild a rejected recommendation around the quantity the person gave."""
    if new_quantity < 0 or (rec.action == CREATE_PO and new_quantity == 0):
        return None
    action = rec.action
    if rec.action in (REDUCE_PO, CANCEL_PO):
        action = CANCEL_PO if new_quantity == 0 else REDUCE_PO
    return replace(
        rec,
        rec_id=f"{rec.rec_id}-R1" if "-R" not in rec.rec_id else rec.rec_id + "1",
        action=action,
        quantity=new_quantity,
        rationale=(
            f"Replanned after human input (\"{reason}\"): quantity changed from "
            f"{rec.quantity} to {new_quantity}. Original reasoning: {rec.rationale}"
        ),
        status="proposed",
    )


def run_approvals(
    recs: list[Recommendation], decide: Decider, log: DecisionLog
) -> tuple[list[Recommendation], list[dict]]:
    approved: list[Recommendation] = []
    outcomes: list[dict] = []
    queue = list(recs)

    while queue:
        rec = queue.pop(0)
        d = decide(rec)
        kind = d.get("decision", "skip")

        if kind == "approve":
            rec.status = "approved"
            log.record("9 approval", "approved", rec.sku, rec_id=rec.rec_id)
            approved.append(rec)
        elif kind == "reject":
            reason = (d.get("reason") or "").strip() or "no reason given"
            rec.status = "rejected"
            log.record("9a approval", "rejected", rec.sku, rec_id=rec.rec_id, reason=reason)
            new_q = d.get("new_quantity")
            new_rec = (
                replan(rec, int(new_q), reason)
                if new_q is not None and rec.quantity is not None
                else None
            )
            if new_rec:
                log.record(
                    "9b replan",
                    "recommendation_replanned",
                    rec.sku,
                    rec_id=new_rec.rec_id,
                    replaces=rec.rec_id,
                    quantity=new_rec.quantity,
                )
                outcomes.append(_outcome(rec, "Rejected → replanned", f"{reason}; see {new_rec.rec_id}"))
                queue.insert(0, new_rec)
            else:
                outcomes.append(_outcome(rec, "Rejected", reason))
        else:
            rec.status = "pending"
            log.record("9 approval", "left_pending", rec.sku, rec_id=rec.rec_id)
            outcomes.append(_outcome(rec, "Pending", "No decision yet; not executed"))

    return approved, outcomes


def _outcome(rec: Recommendation, outcome: str, detail: str) -> dict:
    return {"rec_id": rec.rec_id, "sku": rec.sku, "outcome": outcome, "detail": detail}
