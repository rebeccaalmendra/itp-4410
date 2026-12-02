"""Behavior and guardrail tests against the sample data in data/sample/."""

import json
import tempfile
import unittest
from pathlib import Path

from inventory_agent import __main__ as cli
from inventory_agent import config, data_sources
from inventory_agent.approval import replan, run_approvals
from inventory_agent.decision_log import DecisionLog
from inventory_agent.execution import Executor, NotApprovedError
from inventory_agent.risks import (
    CANCEL_PO, CREATE_PO, HOLD_REORDERS, REDUCE_PO, VENDOR_FOLLOW_UP, detect_risks,
)
from inventory_agent.validation import validate_and_consolidate

DATA = Path(__file__).resolve().parent.parent / "data" / "sample"
AS_OF = config.SAMPLE_AS_OF


def run_pipeline():
    log = DecisionLog()
    raw = data_sources.load(DATA)
    validation = validate_and_consolidate(raw, log)
    recs, _ = detect_risks(validation.positions, raw.vendor_terms, AS_OF, log)
    return raw, validation, recs, log


class ValidationTest(unittest.TestCase):
    def setUp(self):
        self.raw, self.validation, self.recs, self.log = run_pipeline()

    def test_consistent_sku_uses_netsuite_available(self):
        self.assertEqual(self.validation.positions["TEE-BLK-M"].available, 80)

    def test_verifiable_discrepancy_is_resolved(self):
        self.assertEqual([r["sku"] for r in self.validation.resolved], ["PNT-BLK-30"])
        self.assertEqual(self.validation.positions["PNT-BLK-30"].available, 52)

    def test_unverifiable_discrepancy_goes_to_human_review(self):
        self.assertEqual([q["sku"] for q in self.validation.review_queue], ["SCF-GRY-OS"])

    def test_clean_data_only_blocked_sku_gets_no_recommendation(self):
        self.assertNotIn("SCF-GRY-OS", self.validation.positions)
        self.assertNotIn("SCF-GRY-OS", {r.sku for r in self.recs})

    def test_sku_missing_from_a_system_is_blocked(self):
        del self.raw.netsuite_inventory["TEE-WHT-M"]
        result = validate_and_consolidate(self.raw, DecisionLog())
        self.assertIn("TEE-WHT-M", {q["sku"] for q in result.review_queue})


class RiskDetectionTest(unittest.TestCase):
    def setUp(self):
        _, _, self.recs, _ = run_pipeline()
        self.by_sku = {}
        for r in self.recs:
            self.by_sku.setdefault(r.sku, []).append(r)

    def test_expected_action_for_each_sample_sku(self):
        actions = {sku: [r.action for r in recs] for sku, recs in self.by_sku.items()}
        self.assertEqual(actions, {
            "SWT-CRM-M": [CREATE_PO],
            "TEE-BLK-M": [CREATE_PO],
            "PNT-BLK-30": [CREATE_PO],
            "DRS-RED-S": [REDUCE_PO],
            "HAT-BEI-OS": [HOLD_REORDERS],
            "JKT-DEN-L": [VENDOR_FOLLOW_UP],
        })

    def test_healthy_sku_has_no_recommendation(self):
        self.assertNotIn("TEE-WHT-M", self.by_sku)

    def test_reorder_quantity_and_po_reduction(self):
        self.assertEqual(self.by_sku["TEE-BLK-M"][0].quantity, 444)
        dress = self.by_sku["DRS-RED-S"][0]
        self.assertEqual((dress.po_number, dress.quantity), ("PO-1043", 10))

    def test_sorted_by_financial_impact(self):
        impacts = [r.financial_impact for r in self.recs]
        self.assertEqual(impacts, sorted(impacts, reverse=True))
        self.assertEqual(self.recs[0].rec_id, "REC-01")


class GuardrailTest(unittest.TestCase):
    def setUp(self):
        self.raw, _, self.recs, self.log = run_pipeline()
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)
        self.executor = Executor(self.raw, self.out, AS_OF, self.log)

    def tearDown(self):
        self.tmp.cleanup()

    def rec(self, sku):
        return next(r for r in self.recs if r.sku == sku)

    def test_unapproved_recommendation_cannot_execute(self):
        with self.assertRaises(NotApprovedError):
            self.executor.execute(self.rec("TEE-BLK-M"))

    def test_nothing_runs_without_a_decision(self):
        approved, outcomes = run_approvals(self.recs, lambda r: {"decision": "skip"}, self.log)
        self.assertEqual(approved, [])
        self.assertTrue(all(o["outcome"] == "Pending" for o in outcomes))

    def test_approved_order_with_matching_terms_creates_po(self):
        rec = self.rec("TEE-BLK-M")
        rec.status = "approved"
        result = self.executor.execute(rec)
        self.assertEqual(result["outcome"], "PO created")
        self.assertIn("PO-2001", self.executor.purchase_orders)

    def test_vendor_cost_mismatch_escalates(self):
        rec = self.rec("SWT-CRM-M")
        rec.status = "approved"
        result = self.executor.execute(rec)
        self.assertEqual(result["outcome"], "Escalated to human")
        self.assertIn("unit cost", result["detail"])
        self.assertNotIn("PO-2001", self.executor.purchase_orders)

    def test_quantity_below_vendor_minimum_escalates(self):
        rec = self.rec("PNT-BLK-30")  # 72 units; raise the minimum above that
        self.raw.vendor_terms["PNT-BLK-30"].moq = 100
        rec.status = "approved"
        self.assertIn("minimum", self.executor.execute(rec)["detail"])

    def test_vendor_not_confirming_escalates(self):
        rec = self.rec("PNT-BLK-30")
        rec.status = "approved"
        result = self.executor.execute(rec)
        self.assertEqual(result["outcome"], "Escalated to human")
        self.assertIn("did not confirm", result["detail"])

    def test_rejection_with_new_quantity_replans_and_asks_again(self):
        rec = self.rec("TEE-BLK-M")
        decisions = {
            rec.rec_id: {"decision": "reject", "reason": "Budget cap", "new_quantity": 240},
            f"{rec.rec_id}-R1": {"decision": "approve"},
        }
        approved, _ = run_approvals([rec], lambda r: decisions.get(r.rec_id, {}), self.log)
        self.assertEqual([(r.rec_id, r.quantity) for r in approved], [(f"{rec.rec_id}-R1", 240)])
        self.assertEqual(self.log.events("rejected")[0]["reason"], "Budget cap")

    def test_replan_to_zero_cancels_po(self):
        self.assertEqual(replan(self.rec("DRS-RED-S"), 0, "Stop it").action, CANCEL_PO)

    def test_every_step_is_logged(self):
        events = {e["event"] for e in self.log.entries}
        self.assertTrue({"discrepancy_resolved", "sent_to_human_review", "recommendation_proposed"} <= events)


class EndToEndTest(unittest.TestCase):
    def test_full_cycle_with_decisions_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            decisions = Path(tmp) / "decisions.json"
            decisions.write_text(json.dumps({
                "REC-01": {"decision": "approve"},
                "REC-02": {"decision": "approve"},
                "REC-03": {"decision": "reject", "reason": "Split into two orders", "new_quantity": 240},
                "REC-03-R1": {"decision": "approve"},
                "REC-05": {"decision": "approve"},
            }))
            self.assertEqual(cli.main(["--data", str(DATA), "--out", str(out), "--decisions", str(decisions)]), 0)

            for name in ("dashboard.md", "decision_log.jsonl", "purchase_orders.csv",
                         "escalations.csv", "human_review_queue.csv"):
                self.assertTrue((out / name).exists(), name)
            pos = (out / "purchase_orders.csv").read_text()
            self.assertIn("PO-2001,TEE-BLK-M,Coastal Knits,240", pos)
            self.assertIn("PO-1043,DRS-RED-S,Atelier Line,10", pos)
            self.assertIn("SWT-CRM-M", (out / "escalations.csv").read_text())
            self.assertIn("Approval and execution results", (out / "dashboard.md").read_text())

    def test_refuses_to_wipe_a_folder_it_did_not_create(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "important.txt").write_text("keep me")
            with self.assertRaises(SystemExit):
                cli.main(["--data", str(DATA), "--out", tmp, "--report-only"])
            self.assertTrue((Path(tmp) / "important.txt").exists())


if __name__ == "__main__":
    unittest.main()
