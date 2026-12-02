"""Step 8: the prioritized exception dashboard, written as a Markdown report."""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path

from .models import Recommendation, SkuPosition
from .risks import ACTION_LABELS, RISK_LABELS, SkuMetrics
from .validation import ValidationResult


def _num(x: float, digits: int = 1) -> str:
    return "∞" if math.isinf(x) else f"{x:.{digits}f}"


def render(
    as_of: date,
    validation: ValidationResult,
    recs: list[Recommendation],
    sku_metrics: dict[str, SkuMetrics],
    results: list[dict] | None = None,
) -> str:
    lines = [
        f"# Inventory Exception Dashboard: {as_of.isoformat()}",
        "",
        f"- **SKUs validated:** {len(validation.positions)}",
        f"- **Blocked for human review:** {len(validation.review_queue)}",
        f"- **Discrepancies auto-resolved:** {len(validation.resolved)}",
        f"- **Recommendations needing approval:** {len(recs)}",
        f"- **Total financial impact:** ${sum(r.financial_impact for r in recs):,.0f}",
        "",
        "## Recommended actions (highest impact first)",
        "",
    ]
    if recs:
        lines += [
            "| ID | Priority | SKU | Risk | Action | Qty | Impact |",
            "|---|---|---|---|---|---|---|",
        ]
        for r in recs:
            qty = "" if r.quantity is None else str(r.quantity)
            lines.append(
                f"| {r.rec_id} | {r.priority} | {r.sku} | {RISK_LABELS[r.risk_type]} | "
                f"{ACTION_LABELS[r.action]}{' ' + r.po_number if r.po_number else ''} | "
                f"{qty} | ${r.financial_impact:,.0f} {r.impact_label} |"
            )
        lines.append("")
        for r in recs:
            lines += [f"### {r.rec_id} · {r.sku}", "", r.rationale, ""]
            if r.draft_message:
                lines += ["Draft vendor message:", "", "```", r.draft_message, "```", ""]
    else:
        lines += ["No inventory risks found.", ""]

    lines += ["## Data validation", ""]
    if validation.review_queue:
        lines += ["**Human review queue** (these SKUs are blocked until a person resolves them):", ""]
        lines += [f"- **{q['sku']}**: {q['reason']}" for q in validation.review_queue]
        lines.append("")
    if validation.resolved:
        lines += ["**Auto-resolved discrepancies:**", ""]
        lines += [f"- **{r['sku']}**: {r['resolution']}" for r in validation.resolved]
        lines.append("")
    if not validation.review_queue and not validation.resolved:
        lines += ["Shopify and NetSuite agree on every SKU.", ""]

    lines += [
        "## Inventory health (validated SKUs)",
        "",
        "| SKU | Available | On order | Position | Reorder pt | Max | Units/wk | Weeks of supply | Sell-through (4 wk) | Trend |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for sku, p in validation.positions.items():
        m = sku_metrics[sku]
        trend = "n/a" if m.trend is None else f"{m.trend:.0%}"
        lines.append(
            f"| {sku} | {p.available} | {m.incoming} | {m.position} | "
            f"{p.params.reorder_point} | {p.params.max_inventory} | {m.weekly:.0f} | "
            f"{_num(m.weeks_of_supply)} | {m.sell_through:.0%} | {trend} |"
        )
    lines.append("")

    if results is not None:
        lines += ["## Approval and execution results", ""]
        if results:
            lines += ["| ID | SKU | Outcome | Detail |", "|---|---|---|---|"]
            lines += [
                f"| {r['rec_id']} | {r['sku']} | {r['outcome']} | {r['detail']} |" for r in results
            ]
        else:
            lines.append("No actions were decided.")
        lines.append("")

    return "\n".join(lines)


def write(path: Path, content: str) -> None:
    path.write_text(content)
