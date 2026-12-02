"""Tested-metrics guardrail: every calculation in the metrics engine has a test."""

import math
import unittest
from datetime import date

from inventory_agent import metrics
from inventory_agent.models import PurchaseOrder


def po(qty, status="open"):
    return PurchaseOrder("PO-1", "SKU", "V", qty, 1.0, date(2026, 1, 1), date(2026, 2, 1), status)


class MetricsTest(unittest.TestCase):
    def test_weekly_velocity_uses_most_recent_weeks(self):
        self.assertEqual(metrics.weekly_velocity([100, 100, 10, 20, 30, 40], 4), 25)

    def test_weekly_velocity_with_no_sales_history(self):
        self.assertEqual(metrics.weekly_velocity([], 4), 0)

    def test_daily_velocity(self):
        self.assertEqual(metrics.daily_velocity(70), 10)

    def test_sales_trend(self):
        self.assertAlmostEqual(metrics.sales_trend([10, 10, 10, 10, 12, 12, 12, 12], 4), 1.2)

    def test_sales_trend_without_prior_period(self):
        self.assertIsNone(metrics.sales_trend([5, 5], 4))

    def test_weeks_of_supply(self):
        self.assertEqual(metrics.weeks_of_supply(100, 25), 4)
        self.assertTrue(math.isinf(metrics.weeks_of_supply(100, 0)))

    def test_days_until_stockout(self):
        self.assertEqual(metrics.days_until_stockout(50, 5), 10)
        self.assertTrue(math.isinf(metrics.days_until_stockout(50, 0)))

    def test_sell_through(self):
        self.assertEqual(metrics.sell_through(25, 75), 0.25)
        self.assertEqual(metrics.sell_through(0, 0), 0)

    def test_incoming_units_ignores_cancelled_pos(self):
        self.assertEqual(metrics.incoming_units([po(100), po(50, "cancelled"), po(20)]), 120)

    def test_round_to_case_pack(self):
        self.assertEqual(metrics.round_up_to_case_pack(440, 12), 444)
        self.assertEqual(metrics.round_up_to_case_pack(0, 12), 0)
        self.assertEqual(metrics.round_down_to_case_pack(115, 10), 110)
        self.assertEqual(metrics.round_down_to_case_pack(-5, 10), 0)

    def test_reorder_quantity_refills_to_max(self):
        self.assertEqual(metrics.reorder_quantity(position=80, max_inventory=520, case_pack=12), 444)
        self.assertEqual(metrics.reorder_quantity(position=600, max_inventory=520, case_pack=12), 0)

    def test_excess_units(self):
        self.assertEqual(metrics.excess_units(260, 150), 110)
        self.assertEqual(metrics.excess_units(100, 150), 0)

    def test_lost_revenue_never_negative(self):
        self.assertEqual(metrics.lost_revenue(daily=2, days_uncovered=5, price=10), 100)
        self.assertEqual(metrics.lost_revenue(daily=2, days_uncovered=-3, price=10), 0)

    def test_capital_tied_up(self):
        self.assertEqual(metrics.capital_tied_up(110, 46), 5060)


if __name__ == "__main__":
    unittest.main()
