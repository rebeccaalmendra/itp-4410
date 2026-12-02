"""Step 1: retrieve SKU-level sales, inventory and PO data.

The prototype reads CSV exports in data/sample/. A real deployment would call the
Shopify, NetSuite and Sage APIs here instead and return the same shapes.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .models import PlanningParams, PurchaseOrder, VendorTerms


@dataclass
class RawData:
    shopify_products: dict[str, dict]      # sku -> name, price, available
    shopify_sales: dict[str, list[int]]    # sku -> weekly units, oldest first
    netsuite_inventory: dict[str, dict]    # sku -> on_hand, pending_fulfillment, unit_cost
    purchase_orders: list[PurchaseOrder]
    planning_params: dict[str, PlanningParams]
    vendor_terms: dict[str, VendorTerms]   # sku -> terms


def _rows(path: Path) -> list[dict]:
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def load(data_dir: Path) -> RawData:
    products = {
        r["sku"]: {
            "name": r["product_name"],
            "price": float(r["price"]),
            "available": int(r["available"]),
        }
        for r in _rows(data_dir / "shopify_inventory.csv")
    }

    weekly: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for r in _rows(data_dir / "shopify_sales.csv"):
        weekly[r["sku"]].append((r["week_start"], int(r["units_sold"])))
    sales = {sku: [u for _, u in sorted(rows)] for sku, rows in weekly.items()}

    netsuite = {
        r["sku"]: {
            "on_hand": int(r["on_hand"]),
            "pending_fulfillment": int(r["pending_fulfillment"]),
            "unit_cost": float(r["unit_cost"]),
        }
        for r in _rows(data_dir / "netsuite_inventory.csv")
    }

    pos = [
        PurchaseOrder(
            po_number=r["po_number"],
            sku=r["sku"],
            vendor=r["vendor"],
            qty=int(r["qty"]),
            unit_cost=float(r["unit_cost"]),
            order_date=date.fromisoformat(r["order_date"]),
            expected_date=date.fromisoformat(r["expected_date"]),
            status=r["status"],
        )
        for r in _rows(data_dir / "netsuite_open_pos.csv")
    ]

    params = {
        r["sku"]: PlanningParams(
            sku=r["sku"],
            lead_time_days=int(r["lead_time_days"]),
            safety_stock=int(r["safety_stock"]),
            reorder_point=int(r["reorder_point"]),
            max_inventory=int(r["max_inventory"]),
            case_pack=int(r["case_pack"]),
        )
        for r in _rows(data_dir / "sage_planning_params.csv")
    }

    terms = {
        r["sku"]: VendorTerms(
            vendor=r["vendor"],
            sku=r["sku"],
            unit_cost=float(r["unit_cost"]),
            moq=int(r["moq"]),
            email=r["email"],
            simulated_confirms=r["simulated_confirms"].strip().lower() == "yes",
        )
        for r in _rows(data_dir / "vendor_terms.csv")
    }

    return RawData(products, sales, netsuite, pos, params, terms)
