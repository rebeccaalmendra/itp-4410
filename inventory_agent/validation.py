"""Steps 2-3: validate SKU data across Shopify and NetSuite, then consolidate.

Rules:
- Consistent: Shopify "available" == NetSuite on_hand - pending_fulfillment.
- Verifiable discrepancy (the agent resolves it): Shopify shows NetSuite's on_hand,
  meaning Shopify has not yet deducted orders waiting to ship. The agent uses
  NetSuite's available figure.
- Anything else, or a SKU missing from a system: unresolved. The SKU goes to the
  human review queue and is blocked from every later step (clean data only).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .data_sources import RawData
from .decision_log import DecisionLog
from .models import SkuPosition


@dataclass
class ValidationResult:
    positions: dict[str, SkuPosition] = field(default_factory=dict)
    resolved: list[dict] = field(default_factory=list)
    review_queue: list[dict] = field(default_factory=list)


def validate_and_consolidate(raw: RawData, log: DecisionLog) -> ValidationResult:
    result = ValidationResult()
    all_skus = sorted(set(raw.shopify_products) | set(raw.netsuite_inventory))

    for sku in all_skus:
        shop = raw.shopify_products.get(sku)
        ns = raw.netsuite_inventory.get(sku)
        params = raw.planning_params.get(sku)

        missing = [
            name
            for name, value in (("Shopify", shop), ("NetSuite", ns), ("Sage", params))
            if value is None
        ]
        if missing:
            _queue(result, log, sku, f"SKU missing from {', '.join(missing)}")
            continue

        ns_available = ns["on_hand"] - ns["pending_fulfillment"]
        shop_available = shop["available"]

        if shop_available == ns_available:
            available = ns_available
        elif shop_available == ns["on_hand"] and ns["pending_fulfillment"] > 0:
            available = ns_available
            item = {
                "sku": sku,
                "shopify_available": shop_available,
                "netsuite_available": ns_available,
                "resolution": (
                    f"Shopify had not deducted {ns['pending_fulfillment']} units "
                    "pending fulfillment; using NetSuite available"
                ),
            }
            result.resolved.append(item)
            log.record(
                "2a validate",
                "discrepancy_resolved",
                sku,
                **{k: v for k, v in item.items() if k != "sku"},
            )
        else:
            _queue(
                result,
                log,
                sku,
                f"Shopify shows {shop_available} available, NetSuite shows "
                f"{ns_available} (on hand {ns['on_hand']}, pending "
                f"{ns['pending_fulfillment']}); cause not verifiable",
            )
            continue

        result.positions[sku] = SkuPosition(
            sku=sku,
            name=shop["name"],
            price=shop["price"],
            unit_cost=ns["unit_cost"],
            available=available,
            weekly_sales=raw.shopify_sales.get(sku, []),
            params=params,
            open_pos=[
                po for po in raw.purchase_orders if po.sku == sku and po.status == "open"
            ],
        )

    log.record(
        "3 consolidate",
        "data_consolidated",
        validated_skus=len(result.positions),
        blocked_skus=len(result.review_queue),
    )
    return result


def _queue(result: ValidationResult, log: DecisionLog, sku: str, reason: str) -> None:
    result.review_queue.append({"sku": sku, "reason": reason})
    log.record("2c validate", "sent_to_human_review", sku, reason=reason)
