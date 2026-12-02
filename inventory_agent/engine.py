"""The always-on agent behind the desktop app.

Unlike the one-shot command line run, this agent keeps state between checks in
state/state.json:
- purchase orders, including the ones it created or changed (stands in for NetSuite)
- recommendations waiting for a human decision
- escalations, reorder holds, vendor follow-ups and human decisions
- a history of every decision and its outcome

Each check runs steps 1-8 and queues new recommendations for approval. A
recommendation is never proposed twice while it is already waiting, escalated,
on hold, recently decided by a person, or (for vendor follow-ups) recently sent.

Each decision runs step 9, and an approval runs steps 10-14 for that action
straight away. Nothing executes without an explicit approval.
"""

from __future__ import annotations

import json
import shutil
import threading
from dataclasses import asdict, fields
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config, data_sources
from .approval import replan
from .decision_log import DecisionLog
from .execution import Executor
from .models import PurchaseOrder, Recommendation
from .risks import ACTION_LABELS, HOLD_REORDERS, RISK_LABELS, VENDOR_FOLLOW_UP, detect_risks
from .validation import validate_and_consolidate

REC_FIELDS = {f.name for f in fields(Recommendation)}


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


def _po_to_dict(po: PurchaseOrder) -> dict:
    d = asdict(po)
    d["order_date"] = po.order_date.isoformat()
    d["expected_date"] = po.expected_date.isoformat()
    return d


def _po_from_dict(d: dict) -> PurchaseOrder:
    return PurchaseOrder(**{
        **d,
        "order_date": date.fromisoformat(d["order_date"]),
        "expected_date": date.fromisoformat(d["expected_date"]),
    })


def _rec_from_dict(d: dict) -> Recommendation:
    return Recommendation(**{k: v for k, v in d.items() if k in REC_FIELDS})


def _finite(x: float) -> float | None:
    return None if x == float("inf") else round(x, 2)


class InventoryAgent:
    def __init__(self, data_dir: Path, state_dir: Path, as_of: date = config.SAMPLE_AS_OF):
        self.data_dir = Path(data_dir)
        self.state_dir = Path(state_dir)
        self.as_of = as_of
        self.lock = threading.RLock()
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.state_dir / "state.json"
        self.log = DecisionLog(self.state_dir / "decision_log.jsonl")
        self.state = self._load()

    # ---- state ----------------------------------------------------------------

    def _fresh_state(self) -> dict:
        raw = data_sources.load(self.data_dir)
        return {
            "purchase_orders": [_po_to_dict(po) for po in raw.purchase_orders],
            "pending": [],
            "history": [],
            "escalations": [],
            "holds": [],
            "follow_ups": [],
            "decisions": [],
            "last_check": None,
            "next_rec_number": 1,
        }

    def _load(self) -> dict:
        if self.state_path.exists():
            return json.loads(self.state_path.read_text())
        return self._fresh_state()

    def _save(self) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2, default=str))
        tmp.replace(self.state_path)

    def _raw(self):
        """Input data, with purchase orders taken from the agent's own records."""
        raw = data_sources.load(self.data_dir)
        raw.purchase_orders = [_po_from_dict(d) for d in self.state["purchase_orders"]]
        return raw

    # ---- steps 1-8: check ----------------------------------------------------

    def run_check(self, propose: bool = True) -> list[dict]:
        """Run one check and return the recommendations it newly queued.

        With propose=False it only refreshes the dashboard figures (used right
        after a decision, so the numbers reflect the change immediately)."""
        with self.lock:
            raw = self._raw()
            self.log.record("1 retrieve", "data_retrieved", skus=len(raw.shopify_products))
            validation = validate_and_consolidate(raw, self.log)
            recs, metrics = detect_risks(
                validation.positions, raw.vendor_terms, self.as_of, self.log, assign_ids=False
            )

            new = []
            for rec in recs if propose else []:
                why_not = self._suppressed_reason(rec)
                if why_not:
                    continue
                rec.rec_id = f"REC-{self.state['next_rec_number']:03d}"
                self.state["next_rec_number"] += 1
                rec.status = "awaiting_approval"
                entry = {**asdict(rec), "created_at": _now().isoformat()}
                self.state["pending"].append(entry)
                new.append(entry)
                self.log.record(
                    "7 classify", "recommendation_proposed", rec.sku, rec_id=rec.rec_id,
                    risk=rec.risk_type, action=rec.action, quantity=rec.quantity,
                    po_number=rec.po_number, financial_impact=rec.financial_impact,
                    priority=rec.priority,
                )

            previous = self.state.get("last_check") or {}
            self.state["last_check"] = {
                "checked_at": _now().isoformat() if propose else previous.get("checked_at", _now().isoformat()),
                "updated_at": _now().isoformat(),
                "as_of": self.as_of.isoformat(),
                "validated_skus": len(validation.positions),
                "risks_found": len(recs),
                "new_recommendations": len(new),
                "review_queue": validation.review_queue,
                "resolved": validation.resolved,
                "health": [
                    {
                        "sku": sku,
                        "name": p.name,
                        "available": p.available,
                        "on_order": metrics[sku].incoming,
                        "position": metrics[sku].position,
                        "reorder_point": p.params.reorder_point,
                        "max_inventory": p.params.max_inventory,
                        "weekly_velocity": round(metrics[sku].weekly, 1),
                        "weeks_of_supply": _finite(metrics[sku].weeks_of_supply),
                        "sell_through": round(metrics[sku].sell_through, 3),
                        "trend": None if metrics[sku].trend is None else round(metrics[sku].trend, 3),
                        "status": self._health_status(sku, recs),
                        "handling": self._handling(sku),
                    }
                    for sku, p in validation.positions.items()
                ],
            }
            if propose:
                self.log.record("8 dashboard", "check_complete", new_recommendations=len(new))
            self._save()
            return new

    def _health_status(self, sku: str, recs: list[Recommendation]) -> str:
        risks = {r.risk_type for r in recs if r.sku == sku}
        if not risks:
            return "Healthy"
        return ", ".join(RISK_LABELS[r] for r in sorted(risks))

    def _handling(self, sku: str) -> str:
        """What is already being done about this SKU, for the dashboard."""
        s = self.state
        if any(e["sku"] == sku for e in s["pending"]):
            return "Waiting for your decision"
        if any(e["sku"] == sku for e in s["escalations"]):
            return "Escalated to a person"
        if any(h["sku"] == sku for h in s["holds"]):
            return "Reorders on hold"
        if any(f["sku"] == sku for f in s["follow_ups"]):
            return "Vendor follow-up sent"
        if any(d["sku"] == sku for d in s["decisions"]):
            return "Handled by your decision"
        return ""

    def _suppressed_reason(self, rec: Recommendation) -> str | None:
        now = _now()
        same = lambda e: e["sku"] == rec.sku and e["action"] == rec.action  # noqa: E731
        if any(e["sku"] == rec.sku and e["risk_type"] == rec.risk_type for e in self.state["pending"]):
            return "already awaiting approval"
        if any(same(e) for e in self.state["escalations"]):
            return "escalated to a human"
        if rec.action == HOLD_REORDERS and any(h["sku"] == rec.sku for h in self.state["holds"]):
            return "reorder hold already in place"
        if rec.action == VENDOR_FOLLOW_UP and any(
            f["po_number"] == rec.po_number
            and now - datetime.fromisoformat(f["sent_at"]) < timedelta(days=config.FOLLOW_UP_COOLDOWN_DAYS)
            for f in self.state["follow_ups"]
        ):
            return "follow-up sent recently"
        if any(
            d["sku"] == rec.sku and d["risk_type"] == rec.risk_type
            and now - datetime.fromisoformat(d["decided_at"]) < timedelta(days=config.DECISION_COOLDOWN_DAYS)
            for d in self.state["decisions"]
        ):
            return "a person decided on this recently"
        return None

    # ---- step 9 onward: decide -----------------------------------------------

    def decide(self, rec_id: str, decision: str, reason: str = "", new_quantity: int | None = None) -> dict:
        """Approve or reject one waiting recommendation. Raises ValueError if invalid."""
        with self.lock:
            entry = next((e for e in self.state["pending"] if e["rec_id"] == rec_id), None)
            if entry is None:
                raise ValueError(f"{rec_id} is not waiting for a decision")
            if decision not in ("approve", "reject"):
                raise ValueError("Decision must be approve or reject")
            reason = (reason or "").strip()
            if decision == "reject" and not reason:
                raise ValueError("A reason is required to reject")
            if new_quantity is not None and (not isinstance(new_quantity, int) or new_quantity < 0):
                raise ValueError("New quantity must be a whole number")

            self.state["pending"].remove(entry)
            rec = _rec_from_dict(entry)
            if decision == "approve":
                outcome = self._approve(rec)
            else:
                outcome = self._reject(rec, reason, new_quantity)

            outcome.update({
                "decided_at": _now().isoformat(),
                "decision": decision,
                "reason": reason or None,
                "risk": RISK_LABELS[rec.risk_type],
                "action": ACTION_LABELS[rec.action],
                "quantity": rec.quantity,
                "financial_impact": rec.financial_impact,
            })
            message = self.state_dir / "vendor_outbox" / f"{rec.rec_id}-{rec.sku}.txt"
            if decision == "approve" and message.exists():
                outcome["message"] = message.read_text()
            self.state["history"].append(outcome)
            if outcome["outcome"] != "Rejected → replanned":  # the replanned version still needs a decision
                self.state["decisions"].append({
                    "sku": rec.sku, "risk_type": rec.risk_type, "action": rec.action,
                    "decision": decision, "decided_at": _now().isoformat(),
                })
            self._save()
            self.run_check(propose=False)
            return outcome

    def _approve(self, rec: Recommendation) -> dict:
        rec.status = "approved"
        self.log.record("9 approval", "approved", rec.sku, rec_id=rec.rec_id)
        executor = Executor(self._raw(), self.state_dir, self.as_of, self.log)
        result = executor.execute(rec)
        executor.finalize()
        self.state["purchase_orders"] = [_po_to_dict(po) for po in executor.purchase_orders.values()]
        for e in executor.escalations:
            self.state["escalations"].append({
                **e, "action": rec.action, "escalated_at": _now().isoformat(),
                "description": f"{ACTION_LABELS[rec.action]} for {rec.sku}",
            })
        for h in executor.holds:
            self.state["holds"].append(h)
        if rec.action == VENDOR_FOLLOW_UP and result["outcome"] == "Follow-up sent":
            self.state["follow_ups"].append({
                "sku": rec.sku, "po_number": rec.po_number, "sent_at": _now().isoformat(),
            })
        return result

    def _reject(self, rec: Recommendation, reason: str, new_quantity: int | None) -> dict:
        rec.status = "rejected"
        self.log.record("9a approval", "rejected", rec.sku, rec_id=rec.rec_id, reason=reason)
        replanned = (
            replan(rec, new_quantity, reason)
            if new_quantity is not None and rec.quantity is not None
            else None
        )
        if replanned:
            replanned.status = "awaiting_approval"
            po = next((d for d in self.state["purchase_orders"] if d["po_number"] == rec.po_number), None)
            if po and replanned.action in ("reduce_po", "cancel_po"):
                replanned.financial_impact = round((po["qty"] - replanned.quantity) * po["unit_cost"], 2)
            self.state["pending"].insert(0, {**asdict(replanned), "created_at": _now().isoformat()})
            self.log.record("9b replan", "recommendation_replanned", rec.sku,
                            rec_id=replanned.rec_id, replaces=rec.rec_id, quantity=replanned.quantity)
            return {"rec_id": rec.rec_id, "sku": rec.sku, "outcome": "Rejected → replanned",
                    "detail": f"Agent replanned as {replanned.rec_id} with quantity {replanned.quantity}"}
        return {"rec_id": rec.rec_id, "sku": rec.sku, "outcome": "Rejected", "detail": reason}

    # ---- human follow-through ------------------------------------------------

    def resolve_escalation(self, rec_id: str, note: str = "") -> None:
        with self.lock:
            esc = next((e for e in self.state["escalations"] if e["rec_id"] == rec_id), None)
            if esc is None:
                raise ValueError(f"No open escalation for {rec_id}")
            self.state["escalations"].remove(esc)
            self.state["decisions"] = [
                d for d in self.state["decisions"]
                if not (d["sku"] == esc["sku"] and d["action"] == esc["action"])
            ]
            self.log.record("12 escalate", "escalation_resolved", esc["sku"], rec_id=rec_id, note=note)
            self.state["history"].append({
                "rec_id": rec_id, "sku": esc["sku"], "outcome": "Escalation resolved",
                "detail": note or "Marked resolved by a person", "decided_at": _now().isoformat(),
                "decision": "resolve",
            })
            self._save()
            self.run_check(propose=False)

    def reset_demo(self) -> None:
        """Forget all decisions and start again from the sample data."""
        with self.lock:
            for item in self.state_dir.iterdir():
                if item.is_dir():
                    shutil.rmtree(item)
                elif item.suffix in (".json", ".jsonl", ".csv", ".tmp"):
                    item.unlink()
            self.log = DecisionLog(self.state_dir / "decision_log.jsonl")
            self.log.record("0 reset", "demo_reset")
            self.state = self._fresh_state()
            self._save()

    # ---- dashboard view ------------------------------------------------------

    def snapshot(self) -> dict:
        with self.lock:
            s = self.state
            return {
                "as_of": self.as_of.isoformat(),
                "last_check": s["last_check"],
                "pending": s["pending"],
                "escalations": s["escalations"],
                "holds": s["holds"],
                "history": list(reversed(s["history"]))[:100],
                "purchase_orders": s["purchase_orders"],
                "pending_impact": round(sum(e["financial_impact"] for e in s["pending"]), 2),
            }
