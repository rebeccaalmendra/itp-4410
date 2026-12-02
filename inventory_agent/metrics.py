"""Inventory metrics engine.

Tested-metrics guardrail: every inventory number the agent uses comes from a
function in this file, and each one is covered by tests/test_metrics.py.
"""

from __future__ import annotations

import math
from collections.abc import Iterable

from .models import PurchaseOrder


def weekly_velocity(weekly_sales: list[int], weeks: int) -> float:
    """Average units sold per week over the most recent `weeks` weeks."""
    recent = weekly_sales[-weeks:]
    return sum(recent) / len(recent) if recent else 0.0


def daily_velocity(weekly: float) -> float:
    return weekly / 7


def sales_trend(weekly_sales: list[int], weeks: int) -> float | None:
    """Recent period sales divided by the period before it (1.2 = up 20%).
    None when there is no earlier period to compare against."""
    recent = weekly_sales[-weeks:]
    prior = weekly_sales[-2 * weeks:-weeks]
    if not prior or sum(prior) == 0:
        return None
    return sum(recent) / sum(prior)


def weeks_of_supply(available: int, weekly: float) -> float:
    return math.inf if weekly == 0 else available / weekly


def days_until_stockout(available: int, daily: float) -> float:
    return math.inf if daily == 0 else available / daily


def sell_through(units_sold: int, available: int) -> float:
    """Share of the units on offer that sold: sold / (sold + still available)."""
    total = units_sold + available
    return units_sold / total if total else 0.0


def incoming_units(pos: Iterable[PurchaseOrder]) -> int:
    return sum(po.qty for po in pos if po.status == "open")


def inventory_position(available: int, incoming: int) -> int:
    return available + incoming


def round_up_to_case_pack(qty: float, case_pack: int) -> int:
    if qty <= 0:
        return 0
    return math.ceil(qty / case_pack) * case_pack


def round_down_to_case_pack(qty: float, case_pack: int) -> int:
    if qty <= 0:
        return 0
    return math.floor(qty / case_pack) * case_pack


def reorder_quantity(position: int, max_inventory: int, case_pack: int) -> int:
    """Units to order to bring the inventory position back up to the maximum,
    rounded up to a whole case."""
    return round_up_to_case_pack(max_inventory - position, case_pack)


def excess_units(position: int, max_inventory: int) -> int:
    return max(0, position - max_inventory)


def lost_revenue(daily: float, days_uncovered: float, price: float) -> float:
    """Revenue at risk while a SKU is out of stock."""
    return max(0.0, days_uncovered) * daily * price


def capital_tied_up(units: int, unit_cost: float) -> float:
    return units * unit_cost
