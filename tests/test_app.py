"""Tests for the always-on agent (engine.py) and the dashboard server (app.py)."""

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from inventory_agent.app import AgentApp, make_handler
from inventory_agent.engine import InventoryAgent
from inventory_agent.execution import Executor

DATA = Path(__file__).resolve().parent.parent / "data" / "sample"


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.agent = InventoryAgent(DATA, Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def pending(self, sku):
        return next(e for e in self.agent.state["pending"] if e["sku"] == sku)

    def decide_all(self):
        while self.agent.state["pending"]:
            self.agent.decide(self.agent.state["pending"][0]["rec_id"], "approve")

    def test_first_check_queues_every_risk_with_unique_ids(self):
        new = self.agent.run_check()
        self.assertEqual(len(new), 6)
        self.assertEqual([e["rec_id"] for e in new][:2], ["REC-001", "REC-002"])

    def test_a_second_check_does_not_repeat_waiting_recommendations(self):
        self.agent.run_check()
        self.assertEqual(self.agent.run_check(), [])
        self.assertEqual(len(self.agent.state["pending"]), 6)

    def test_decisions_stick_across_later_checks(self):
        self.agent.run_check()
        self.decide_all()
        self.assertEqual(self.agent.run_check(), [])

    def test_state_survives_a_restart(self):
        self.agent.run_check()
        self.agent.decide(self.pending("TEE-BLK-M")["rec_id"], "approve")
        restarted = InventoryAgent(DATA, Path(self.tmp.name))
        self.assertEqual(len(restarted.state["pending"]), 5)
        self.assertIn("PO-2001", [p["po_number"] for p in restarted.state["purchase_orders"]])

    def test_approval_executes_and_refreshes_figures(self):
        self.agent.run_check()
        out = self.agent.decide(self.pending("TEE-BLK-M")["rec_id"], "approve")
        self.assertEqual(out["outcome"], "PO created")
        tee = next(h for h in self.agent.state["last_check"]["health"] if h["sku"] == "TEE-BLK-M")
        self.assertEqual((tee["on_order"], tee["status"]), (444, "Healthy"))

    def test_po_numbers_keep_counting_after_earlier_orders(self):
        self.agent.run_check()
        self.agent.decide(self.pending("TEE-BLK-M")["rec_id"], "approve")  # creates PO-2001
        executor = Executor(self.agent._raw(), Path(self.tmp.name), self.agent.as_of, self.agent.log)
        self.assertEqual(executor._next_po, 2002)

    def test_reject_requires_reason_and_only_approve_or_reject(self):
        self.agent.run_check()
        rec_id = self.agent.state["pending"][0]["rec_id"]
        with self.assertRaises(ValueError):
            self.agent.decide(rec_id, "reject", "  ")
        with self.assertRaises(ValueError):
            self.agent.decide(rec_id, "skip")
        self.assertEqual(len(self.agent.state["pending"]), 6)

    def test_replan_goes_back_for_approval_with_recalculated_impact(self):
        self.agent.run_check()
        dress = self.pending("DRS-RED-S")
        self.agent.decide(dress["rec_id"], "reject", "Keep half", new_quantity=60)
        first = self.agent.state["pending"][0]
        self.assertEqual((first["rec_id"], first["quantity"]), (dress["rec_id"] + "-R1", 60))
        self.assertEqual(first["financial_impact"], 60 * 46.0)

    def test_escalation_blocks_until_a_person_resolves_it(self):
        self.agent.run_check()
        sweater = self.pending("SWT-CRM-M")["rec_id"]
        self.assertEqual(self.agent.decide(sweater, "approve")["outcome"], "Escalated to human")
        self.assertNotIn("SWT-CRM-M", [e["sku"] for e in self.agent.run_check()])
        self.agent.resolve_escalation(sweater, "Price agreed with vendor")
        self.assertIn("SWT-CRM-M", [e["sku"] for e in self.agent.run_check()])

    def test_blocked_sku_never_gets_a_recommendation(self):
        self.agent.run_check()
        self.assertNotIn("SCF-GRY-OS", [e["sku"] for e in self.agent.state["pending"]])

    def test_reset_demo_starts_over(self):
        self.agent.run_check()
        self.decide_all()
        self.agent.reset_demo()
        self.assertEqual(len(self.agent.run_check()), 6)


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        agent = InventoryAgent(DATA, Path(self.tmp.name))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), None)
        port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{port}/"
        self.app = AgentApp(agent, 60, self.url, notify=False)
        self.server.RequestHandlerClass = make_handler(self.app, {"server": self.server})
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.app.page_last_seen = 10**12  # never try to open a browser in tests
        agent.run_check()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def post(self, path, body, header=True):
        headers = {"Content-Type": "application/json"}
        if header:
            headers["X-Inventory-Agent"] = "1"
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())

    def test_dashboard_and_state_are_served(self):
        with urllib.request.urlopen(self.url) as r:
            self.assertIn(b"Inventory Agent", r.read())
        with urllib.request.urlopen(self.url + "api/state") as r:
            self.assertEqual(len(json.loads(r.read())["pending"]), 6)

    def test_decide_over_http(self):
        rec_id = self.app.agent.state["pending"][0]["rec_id"]
        self.assertEqual(self.post("api/decide", {"rec_id": rec_id, "decision": "approve"})["rec_id"], rec_id)

    def test_requests_without_the_app_header_are_refused(self):
        rec_id = self.app.agent.state["pending"][0]["rec_id"]
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.post("api/decide", {"rec_id": rec_id, "decision": "approve"}, header=False)
        self.assertEqual(e.exception.code, 403)
        self.assertEqual(len(self.app.agent.state["pending"]), 6)

    def test_invalid_decision_is_a_clear_error(self):
        rec_id = self.app.agent.state["pending"][0]["rec_id"]
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.post("api/decide", {"rec_id": rec_id, "decision": "reject", "reason": ""})
        self.assertEqual(e.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
