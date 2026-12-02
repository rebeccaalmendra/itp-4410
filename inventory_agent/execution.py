"""Steps 10-14: execute approved actions.

For PO actions: check vendor terms, contact the vendor, and only change the PO
once the vendor confirms. A terms mismatch or a missing confirmation goes to a
human (vendor escalation guardrail).

Prototype note: vendor contact is simulated. Messages are written to
output/vendor_outbox/ instead of being emailed, and the vendor's answer comes
from the simulated_confirms column in vendor_terms.csv. Purchase orders are
written to output/purchase_orders.csv instead of NetSuite.
"""

from __future__ import annotations

import csv
from copy import copy
from datetime import date, timedelta
from pathlib import Path

from .data_sources import RawData
from .decision_log import DecisionLog
from .models import PurchaseOrder, Recommendation
from .risks import CANCEL_PO, CREATE_PO, HOLD_REORDERS, REDUCE_PO, VENDOR_FOLLOW_UP


class NotApprovedError(Exception):
    """Raised if anything tries to execute a recommendation a human did not approve."""


class Executor:
    def __init__(self, raw: RawData, out_dir: Path, as_of: date, log: DecisionLog):
        self.raw = raw
        self.as_of = as_of
        self.log = log
        self.out_dir = out_dir
        self.outbox = out_dir / "vendor_outbox"
        self.purchase_orders = {po.po_number: copy(po) for po in raw.purchase_orders}
        self.escalations: list[dict] = []
        self.holds: list[dict] = []
        # New POs are numbered from PO-2001 up, continuing after any already created.
        created = [
            int(n.split("-")[1]) for n in self.purchase_orders
            if n.split("-")[-1].isdigit() and int(n.split("-")[1]) >= 2001
        ]
        self._next_po = max(created, default=2000) + 1

    # ---- public -------------------------------------------------------------

    def execute(self, rec: Recommendation) -> dict:
        if rec.status != "approved":
            raise NotApprovedError(f"{rec.rec_id} has status '{rec.status}', not 'approved'")
        self.log.record("10 execute", "execution_started", rec.sku, rec_id=rec.rec_id, action=rec.action)

        if rec.action == CREATE_PO:
            return self._create_po(rec)
        if rec.action in (REDUCE_PO, CANCEL_PO):
            return self._modify_po(rec)
        if rec.action == VENDOR_FOLLOW_UP:
            path = self._send(rec, rec.draft_message or "")
            self.log.record("11 contact vendor", "follow_up_sent", rec.sku, rec_id=rec.rec_id, message=str(path))
            return self._done(rec, "Follow-up sent", f"Simulated message in {path.relative_to(self.out_dir)}; awaiting vendor reply")
        if rec.action == HOLD_REORDERS:
            self.holds.append({"sku": rec.sku, "since": self.as_of.isoformat(), "reason": "Excess inventory; markdown review", "approved_rec": rec.rec_id})
            self.log.record("14 update records", "reorder_hold_recorded", rec.sku, rec_id=rec.rec_id)
            return self._done(rec, "Hold recorded", "Reorders blocked; flagged for markdown review")
        raise ValueError(f"Unknown action {rec.action}")

    def finalize(self) -> None:
        """Step 14: write the updated PO and inventory records."""
        with (self.out_dir / "purchase_orders.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["po_number", "sku", "vendor", "qty", "unit_cost", "order_date", "expected_date", "status"])
            for po in self.purchase_orders.values():
                w.writerow([po.po_number, po.sku, po.vendor, po.qty, f"{po.unit_cost:.2f}",
                            po.order_date.isoformat(), po.expected_date.isoformat(), po.status])
        _write_dicts(self.out_dir / "escalations.csv", self.escalations, ["rec_id", "sku", "reason"])
        _write_dicts(self.out_dir / "reorder_holds.csv", self.holds, ["sku", "since", "reason", "approved_rec"])
        self.log.record("14 update records", "records_updated",
                        purchase_orders=len(self.purchase_orders), escalations=len(self.escalations))

    # ---- actions ------------------------------------------------------------

    def _create_po(self, rec: Recommendation) -> dict:
        terms = self.raw.vendor_terms.get(rec.sku)
        if terms is None:
            return self._escalate(rec, "No vendor terms on file")

        approved_cost = self.raw.netsuite_inventory[rec.sku]["unit_cost"]
        problems = []
        if rec.quantity < terms.moq:
            problems.append(f"quantity {rec.quantity} is below the vendor minimum of {terms.moq}")
        if abs(terms.unit_cost - approved_cost) > 0.005:
            problems.append(f"vendor unit cost ${terms.unit_cost:.2f} differs from approved ${approved_cost:.2f}")
        if problems:
            return self._escalate(rec, "Vendor terms mismatch: " + "; ".join(problems))
        self.log.record("10 execute", "vendor_terms_ok", rec.sku, rec_id=rec.rec_id)

        lead = self.raw.planning_params[rec.sku].lead_time_days
        message = (
            f"Subject: Purchase order request: {rec.sku}\n\n"
            f"Hello {terms.vendor} team,\n\n"
            f"Please confirm {rec.quantity} units of {rec.sku} at ${terms.unit_cost:.2f} each, "
            f"for delivery by {(self.as_of + timedelta(days=lead)).isoformat()}.\n\n"
            "Thank you,\nInventory Planning"
        )
        if not self._confirmed(rec, terms.vendor, message):
            return self._escalate(rec, f"{terms.vendor} did not confirm the order")

        po_number = f"PO-{self._next_po}"
        self._next_po += 1
        self.purchase_orders[po_number] = PurchaseOrder(
            po_number=po_number, sku=rec.sku, vendor=terms.vendor, qty=rec.quantity,
            unit_cost=terms.unit_cost, order_date=self.as_of,
            expected_date=self.as_of + timedelta(days=lead), status="open",
        )
        self.log.record("13 create PO", "po_created", rec.sku, rec_id=rec.rec_id, po_number=po_number, qty=rec.quantity)
        return self._done(rec, "PO created", f"{po_number}: {rec.quantity} units from {terms.vendor}")

    def _modify_po(self, rec: Recommendation) -> dict:
        po = self.purchase_orders.get(rec.po_number)
        if po is None or po.status != "open":
            return self._escalate(rec, f"{rec.po_number} is not an open PO")

        change = "cancel" if rec.action == CANCEL_PO else f"reduce from {po.qty} to {rec.quantity} units"
        message = (
            f"Subject: Change request for {po.po_number} ({po.sku})\n\n"
            f"Hello {po.vendor} team,\n\n"
            f"Please {change} on {po.po_number} and confirm the change.\n\n"
            "Thank you,\nInventory Planning"
        )
        if not self._confirmed(rec, po.vendor, message):
            return self._escalate(rec, f"{po.vendor} did not confirm the change")

        old_qty = po.qty
        if rec.action == CANCEL_PO:
            po.status = "cancelled"
        else:
            po.qty = rec.quantity
        self.log.record("13 modify PO", "po_modified", rec.sku, rec_id=rec.rec_id,
                        po_number=po.po_number, old_qty=old_qty, new_qty=po.qty, status=po.status)
        detail = f"{po.po_number} cancelled" if po.status == "cancelled" else f"{po.po_number}: {old_qty} → {po.qty} units"
        return self._done(rec, "PO modified", detail)

    # ---- helpers ------------------------------------------------------------

    def _confirmed(self, rec: Recommendation, vendor: str, message: str) -> bool:
        path = self._send(rec, message)
        terms = self.raw.vendor_terms.get(rec.sku)
        confirmed = bool(terms and terms.simulated_confirms)
        self.log.record("11 contact vendor", "vendor_contacted", rec.sku, rec_id=rec.rec_id, vendor=vendor, message=str(path))
        self.log.record("12 confirmation", "vendor_confirmed" if confirmed else "vendor_not_confirmed", rec.sku, rec_id=rec.rec_id)
        return confirmed

    def _send(self, rec: Recommendation, message: str) -> Path:
        self.outbox.mkdir(exist_ok=True)
        path = self.outbox / f"{rec.rec_id}-{rec.sku}.txt"
        path.write_text(message + "\n")
        return path

    def _escalate(self, rec: Recommendation, reason: str) -> dict:
        rec.status = "escalated"
        self.escalations.append({"rec_id": rec.rec_id, "sku": rec.sku, "reason": reason})
        self.log.record("12 escalate", "escalated_to_human", rec.sku, rec_id=rec.rec_id, reason=reason)
        return {"rec_id": rec.rec_id, "sku": rec.sku, "outcome": "Escalated to human", "detail": reason}

    def _done(self, rec: Recommendation, outcome: str, detail: str) -> dict:
        rec.status = "executed"
        return {"rec_id": rec.rec_id, "sku": rec.sku, "outcome": outcome, "detail": detail}


def _write_dicts(path: Path, rows: list[dict], fields: list[str]) -> None:
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
