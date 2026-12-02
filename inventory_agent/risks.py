"""Steps 4-7: review each validated SKU, compare it against its planning
thresholds, then classify, prioritize and recommend an action for each risk.

Risk types and their actions:
- Stockout (inventory position <= reorder point): create a PO to refill to max.
- Excess (inventory position over max inventory by at least one case pack):
  reduce or cancel an open PO, or, with no open PO, hold reorders and flag the
  SKU for markdown review.
- Vendor delay (open PO overdue, or promised later than the agreed lead time and
  arriving after the SKU runs out): draft a vendor follow-up and estimate the
  stockout impact.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from . import config, metrics
from .decision_log import DecisionLog
from .models import Recommendation, SkuPosition, VendorTerms

STOCKOUT = "stockout"
EXCESS = "excess_inventory"
VENDOR_DELAY = "vendor_delay"

CREATE_PO = "create_po"
REDUCE_PO = "reduce_po"
CANCEL_PO = "cancel_po"
HOLD_REORDERS = "hold_reorders"
VENDOR_FOLLOW_UP = "vendor_follow_up"

ACTION_LABELS = {
    CREATE_PO: "Create PO",
    REDUCE_PO: "Reduce PO",
    CANCEL_PO: "Cancel PO",
    HOLD_REORDERS: "Hold reorders + markdown review",
    VENDOR_FOLLOW_UP: "Vendor follow-up",
}
RISK_LABELS = {STOCKOUT: "Stockout", EXCESS: "Excess inventory", VENDOR_DELAY: "Vendor delay"}


@dataclass
class SkuMetrics:
    weekly: float
    daily: float
    trend: float | None
    weeks_of_supply: float
    days_until_stockout: float
    sell_through: float
    incoming: int
    position: int


def compute_metrics(p: SkuPosition) -> SkuMetrics:
    weekly = metrics.weekly_velocity(p.weekly_sales, config.VELOCITY_WEEKS)
    daily = metrics.daily_velocity(weekly)
    incoming = metrics.incoming_units(p.open_pos)
    recent_sold = sum(p.weekly_sales[-config.VELOCITY_WEEKS:])
    return SkuMetrics(
        weekly=weekly,
        daily=daily,
        trend=metrics.sales_trend(p.weekly_sales, config.VELOCITY_WEEKS),
        weeks_of_supply=metrics.weeks_of_supply(p.available, weekly),
        days_until_stockout=metrics.days_until_stockout(p.available, daily),
        sell_through=metrics.sell_through(recent_sold, p.available),
        incoming=incoming,
        position=metrics.inventory_position(p.available, incoming),
    )


def priority_for(impact: float) -> str:
    if impact >= config.HIGH_PRIORITY_IMPACT:
        return "High"
    if impact >= config.MEDIUM_PRIORITY_IMPACT:
        return "Medium"
    return "Low"


def assess_sku(
    p: SkuPosition, m: SkuMetrics, terms: VendorTerms | None, as_of: date
) -> list[Recommendation]:
    """Return unnumbered recommendations for one SKU (empty if healthy)."""
    recs: list[Recommendation] = []
    vendor = terms.vendor if terms else None

    # Vendor delay: an open PO that is overdue or lands after the SKU runs out.
    for po in p.open_pos:
        overdue = po.expected_date < as_of
        arrival = (
            as_of + timedelta(days=config.OVERDUE_ASSUMED_EXTRA_DAYS) if overdue else po.expected_date
        )
        days_to_arrival = (arrival - as_of).days
        # Late = overdue, or promised later than the agreed lead time in a way that
        # leaves the SKU out of stock. A PO arriving on its normal lead time is not a delay.
        promised_late = po.expected_date > po.order_date + timedelta(days=p.params.lead_time_days)
        if overdue or (promised_late and days_to_arrival > m.days_until_stockout):
            gap = days_to_arrival - m.days_until_stockout
            impact = metrics.lost_revenue(m.daily, gap, p.price)
            when = (
                f"was due {po.expected_date.isoformat()} and is "
                f"{(as_of - po.expected_date).days} days overdue"
                if overdue
                else f"is due {po.expected_date.isoformat()}"
            )
            recs.append(
                Recommendation(
                    rec_id="",
                    sku=p.sku,
                    risk_type=VENDOR_DELAY,
                    action=VENDOR_FOLLOW_UP,
                    priority=priority_for(impact),
                    financial_impact=round(impact, 2),
                    impact_label="revenue at risk from stockout",
                    rationale=(
                        f"{po.po_number} ({po.qty} units) {when}. Stock on hand covers "
                        f"about {m.days_until_stockout:.0f} days at {m.weekly:.0f} units/week, "
                        f"so a further delay leaves roughly {max(0, gap):.0f} days out of stock."
                    ),
                    vendor=po.vendor,
                    po_number=po.po_number,
                    draft_message=_follow_up_message(p, po, as_of),
                )
            )

    # Stockout: inventory position at or below the reorder point.
    if m.position <= p.params.reorder_point:
        qty = metrics.reorder_quantity(m.position, p.params.max_inventory, p.params.case_pack)
        uncovered = p.params.lead_time_days - m.days_until_stockout
        impact = metrics.lost_revenue(m.daily, uncovered, p.price)
        if uncovered > 0:
            timing = (
                f"stock runs out in about {m.days_until_stockout:.0f} days, but the lead "
                f"time is {p.params.lead_time_days} days"
            )
        else:
            timing = (
                f"stock lasts about {m.days_until_stockout:.0f} days, longer than the "
                f"{p.params.lead_time_days}-day lead time, so no sales are at risk yet; "
                f"ordering now keeps the safety stock of {p.params.safety_stock} intact"
            )
        recs.append(
            Recommendation(
                rec_id="",
                sku=p.sku,
                risk_type=STOCKOUT,
                action=CREATE_PO,
                priority=priority_for(impact),
                financial_impact=round(impact, 2),
                impact_label="revenue at risk from stockout",
                rationale=(
                    f"Inventory position {m.position} is at or below the reorder point "
                    f"{p.params.reorder_point}. At {m.weekly:.0f} units/week {timing}. "
                    f"Ordering {qty} units (case pack "
                    f"{p.params.case_pack}) brings the position back to the maximum of "
                    f"{p.params.max_inventory}."
                ),
                vendor=vendor,
                quantity=qty,
            )
        )

    # Excess: inventory position above the maximum.
    # Being over the maximum by less than one case pack is just rounding, not excess.
    excess = metrics.excess_units(m.position, p.params.max_inventory)
    if excess >= p.params.case_pack:
        trend = f"; sales trend {m.trend:.0%} of the prior 4 weeks" if m.trend is not None else ""
        latest_po = max(p.open_pos, key=lambda po: po.expected_date, default=None)
        cut = (
            min(latest_po.qty, metrics.round_down_to_case_pack(excess, p.params.case_pack))
            if latest_po
            else 0
        )
        if latest_po and cut > 0:
            new_qty = latest_po.qty - cut
            action = CANCEL_PO if new_qty == 0 else REDUCE_PO
            impact = metrics.capital_tied_up(cut, latest_po.unit_cost)
            what = (
                f"cancel {latest_po.po_number}"
                if action == CANCEL_PO
                else f"reduce {latest_po.po_number} from {latest_po.qty} to {new_qty} units"
            )
            recs.append(
                Recommendation(
                    rec_id="",
                    sku=p.sku,
                    risk_type=EXCESS,
                    action=action,
                    priority=priority_for(impact),
                    financial_impact=round(impact, 2),
                    impact_label="purchase spend avoided",
                    rationale=(
                        f"Inventory position {m.position} ({p.available} on hand + "
                        f"{m.incoming} on order) is {excess} units over the maximum of "
                        f"{p.params.max_inventory}{trend}. Recommend: {what}."
                    ),
                    vendor=latest_po.vendor,
                    quantity=new_qty,
                    po_number=latest_po.po_number,
                )
            )
        else:
            impact = metrics.capital_tied_up(excess, p.unit_cost)
            recs.append(
                Recommendation(
                    rec_id="",
                    sku=p.sku,
                    risk_type=EXCESS,
                    action=HOLD_REORDERS,
                    priority=priority_for(impact),
                    financial_impact=round(impact, 2),
                    impact_label="capital tied up in excess stock",
                    rationale=(
                        f"{p.available} on hand is {excess} units over the maximum of "
                        f"{p.params.max_inventory} ({m.weeks_of_supply:.0f} weeks of supply"
                        f"{trend}). No open PO to reduce: hold reorders and flag for "
                        "markdown review with Merchandising."
                    ),
                    vendor=vendor,
                )
            )

    return recs


def detect_risks(
    positions: dict[str, SkuPosition],
    vendor_terms: dict[str, VendorTerms],
    as_of: date,
    log: DecisionLog,
    assign_ids: bool = True,
) -> tuple[list[Recommendation], dict[str, SkuMetrics]]:
    """Find risks for every validated SKU, sorted by financial impact.

    With assign_ids=False the caller numbers and logs the recommendations
    (the app does this so numbers stay unique across checks)."""
    all_metrics: dict[str, SkuMetrics] = {}
    recs: list[Recommendation] = []
    for sku, p in positions.items():
        m = compute_metrics(p)
        all_metrics[sku] = m
        found = assess_sku(p, m, vendor_terms.get(sku), as_of)
        if not found:
            log.record("6 risk check", "no_risk", sku, position=m.position)
        recs.extend(found)

    # Step 7: prioritize by financial impact, largest first.
    recs.sort(key=lambda r: r.financial_impact, reverse=True)
    if not assign_ids:
        return recs, all_metrics
    for i, r in enumerate(recs, start=1):
        r.rec_id = f"REC-{i:02d}"
        log.record(
            "7 classify",
            "recommendation_proposed",
            r.sku,
            rec_id=r.rec_id,
            risk=r.risk_type,
            action=r.action,
            quantity=r.quantity,
            po_number=r.po_number,
            financial_impact=r.financial_impact,
            priority=r.priority,
        )
    return recs, all_metrics


def _follow_up_message(p: SkuPosition, po, as_of: date) -> str:
    return (
        f"Subject: Delivery status for {po.po_number} ({p.sku})\n\n"
        f"Hello {po.vendor} team,\n\n"
        f"Our records show {po.po_number} for {po.qty} units of {p.name} ({p.sku}) "
        f"with an expected delivery date of {po.expected_date.isoformat()}. "
        f"As of {as_of.isoformat()} we have not received it.\n\n"
        "Could you confirm the current status and a firm delivery date? If a partial "
        "shipment is possible sooner, please let us know.\n\n"
        "Thank you,\nInventory Planning"
    )
