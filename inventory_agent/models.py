"""Data shapes shared across the agent."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class PurchaseOrder:
    po_number: str
    sku: str
    vendor: str
    qty: int
    unit_cost: float
    order_date: date
    expected_date: date
    status: str  # "open" or "cancelled"


@dataclass
class PlanningParams:
    """Planning inputs maintained in Sage Inventory Planning."""

    sku: str
    lead_time_days: int
    safety_stock: int
    reorder_point: int
    max_inventory: int
    case_pack: int


@dataclass
class VendorTerms:
    vendor: str
    sku: str
    unit_cost: float
    moq: int
    email: str
    # Prototype only: stands in for the vendor's reply to a confirmation request.
    simulated_confirms: bool


@dataclass
class SkuPosition:
    """One SKU's validated, consolidated data (step 3: consolidate on Sage)."""

    sku: str
    name: str
    price: float
    unit_cost: float
    available: int
    weekly_sales: list[int]
    params: PlanningParams
    open_pos: list[PurchaseOrder] = field(default_factory=list)


@dataclass
class Recommendation:
    rec_id: str
    sku: str
    risk_type: str
    action: str
    priority: str
    financial_impact: float
    impact_label: str
    rationale: str
    vendor: str | None = None
    quantity: int | None = None
    po_number: str | None = None
    draft_message: str | None = None
    status: str = "proposed"
