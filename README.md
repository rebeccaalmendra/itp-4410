# AI Inventory Planning Agent

**Course:** ITP 4410 · **Team:** Tamar Boimann & Rebecca Almendra

An AI agent that takes over the routine work of a Demand Planner / Inventory Analyst. It watches sales and inventory on its own, finds stockout and overstock risks, works out reorder quantities and writes the reports. The analyst only has to review the products that need attention.

---

## Main AI Opportunity

> Automatically monitor sales and inventory, identify stockout and overstock risks, calculate reorder recommendations, and generate reports so the analyst only needs to review products requiring attention.

| | Workflow |
|---|---|
| **Current** | Human searches for problems → Human analyzes → Human decides → Human acts |
| **AI-assisted** | AI detects problems → AI analyzes and recommends → **Human approves** → AI prepares or executes authorized actions |

The agent handles the repetitive **Read**, **Do**, and **Control** work. People keep the **Judge** calls that carry financial weight: approving purchases, changing thresholds and handling vendor exceptions.

---

## The Role Being Automated

Reference posting: [Demand Planner / Inventory Analyst (Fashion), JLUXLABEL](https://www.linkedin.com/jobs/view/demand-planner-inventory-analyst-fashion-at-jluxlabel-4487558760/)

Responsibilities the agent takes on:

- Use **Sage Demand Planning** (or similar software) as the main planning platform, working with data integrated from **Shopify** and **NetSuite**.
- Monitor SKU-level sales velocity, inventory levels, weeks of supply, sell-through, historical performance, seasonality and demand trends.
- Identify strong-selling products that need replenishment, and set reorder quantities and timing.
- Identify slow-moving and declining products, and prevent reorders that would create excess inventory.
- Create, enter, maintain and track purchase orders, so approved reorders reach vendors accurately and on time.
- Monitor production timing, lead times, expected delivery dates and PO status with vendors and internal teams.
- Review inventory risks: potential stockouts, excess inventory, aged inventory and imbalanced stock positions.
- Maintain forecasting assumptions, reorder parameters, lead times and other planning inputs in Sage.
- Align inventory decisions with Operations, Merchandising/Product, Finance, E-commerce and leadership.
- Report regularly on inventory health, replenishment opportunities, stock risks and underperforming SKUs.

---

## Inputs

| Source | Data |
|---|---|
| **Shopify** | SKU-level sales data, SKU inventory data, SKU velocity |
| **NetSuite** | Inventory availability, open purchase orders, fulfillment status (supplier lead times and delivery dates), financial performance data, customer buying frequency |
| **Inventory Planning by Sage** | Weeks of supply, safety stock levels, reorder points, maximum inventory limits, other planning parameters |

## Outputs

1. **Prioritized inventory exception dashboard / report** with recommended actions and financial impact
2. **Corrective actions** (reorder, reduce, delay, cancel, vendor follow-up)
3. **Purchase orders** (created or modified)
4. **Updated inventory and PO records**

---

## System Architecture

```mermaid
flowchart TB
    subgraph SRC["Data sources"]
        S1["Shopify<br/>Sales · velocity"]
        S2["NetSuite<br/>POs · lead times"]
        S3["Sage IP<br/>Planning params"]
    end

    subgraph VAL["Data validation layer"]
        R["Reconciliation<br/>Shopify ↔ NetSuite"]
        HQ["Human review queue<br/>Needs human judgment"]
        R -->|unresolved| HQ
    end

    subgraph CORE["Agent reasoning core"]
        D["Risk detection<br/>Exception found?"] --> C["Classification<br/>Type + priority"] --> REC["Recommend<br/>Corrective action"]
        M["Inventory metrics engine"]
    end

    G["Human approval gate<br/>Thresholds, PO changes, purchases"]

    subgraph EXE["Execution layer"]
        V["Vendor terms check<br/>Mismatch → human"] --> P["PO execution<br/>Create or modify POs"]
    end

    subgraph OUT["Outputs"]
        O1["Exception dashboard"]
        O2["Corrective actions"]
        O3["Purchase orders"]
        O4["Updated records"]
    end

    SRC --> VAL --> CORE --> G --> EXE --> OUT
```

| Layer | Owner | What it does |
|---|---|---|
| Data sources | Systems | Shopify, NetSuite and Sage feed SKU, PO and planning data |
| Data validation | Agent, with human fallback | Reconciles records across systems and sends unresolvable discrepancies to a human review queue |
| Reasoning core | Agent | Detects risk, classifies it, prioritizes it and recommends an action, using a metrics engine of predefined calculations |
| Approval gate | **Human** | Approves or rejects threshold changes, PO changes and purchases |
| Execution | Agent, with human escalation | Checks vendor terms, then creates or modifies POs |
| Outputs | Systems | Dashboard, actions, POs, updated records |

---

## Future-State Process

This section follows the future-state process map. Each step is tagged with its work type: **READ** (gather information), **DO** (carry out a task), **CONTROL** (check or validate) or **JUDGE** (make a decision). The owner is either 🤖 the AI agent or 👤 a human.

| # | Step | Type | Owner | Pain point addressed |
|---|---|---|---|---|
| 1 | **Retrieve** SKU-level sales, inventory and PO data from Shopify and NetSuite | READ | 🤖 Agent | Manual, repetitive extraction and switching between platforms |
| 2 | **Validate** SKU data across NetSuite and Shopify. *SKU / data inconsistency detected?* | CONTROL | 🤖 Agent | Inconsistencies need manual investigation |
| 2a | ↳ *If yes:* investigate and resolve verifiable data discrepancies in the system | DO | 🤖 Agent | |
| 2b | ↳ *Unresolved data discrepancies?* | JUDGE | 🤖 Agent | |
| 2c | ↳ *If yes:* manual verification | CONTROL / READ | 👤 Human | |
| 3 | **Consolidate** validated data in Sage | DO | 🤖 Agent | Repetitive consolidation work; integration delays affecting forecasts |
| 4 | **Review** inventory availability, sales velocity, seasonality and weeks of supply in Sage | READ | 🤖 Agent | Hard to track positions across many SKUs and systems |
| 5 | **Compare** current inventory against reorder points, safety stock and maximum inventory limits | JUDGE | 🤖 Agent | Thresholds go stale; SKUs move at different speeds |
| 6 | *Inventory risk found?* If no, go to step 13 | JUDGE | 🤖 Agent | |
| 7 | **Classify, identify and prioritize** the different inventory risks | JUDGE / DO | 🤖 Agent | Exceptions are hard to classify, and lower-priority ones get overlooked |
| 7a | ↳ *Stockout risk:* calculate reorder quantities from inventory targets, incoming stock and supplier POs | JUDGE / DO | 🤖 Agent | |
| 7b | ↳ *Excess inventory risk:* recommend reducing, delaying or cancelling orders | JUDGE / DO | 🤖 Agent | |
| 7c | ↳ *Vendor delay:* draft a vendor follow-up and estimate the stockout impact | JUDGE / DO | 🤖 Agent | |
| 8 | **Generate** a prioritized actions / recommendations dashboard with financial impact | DO | 🤖 Agent | Slow cross-functional review |
| 9 | *Human approves action?* | CONTROL | 👤 Human | Communication and approvals slow down resolution |
| 9a | ↳ *If no:* note the reason | DO | 👤 Human | |
| 9b | ↳ Human input, then the agent replans actions and returns to step 8 | CONTROL → JUDGE | 👤 Human → 🤖 Agent | |
| 10 | **Execute** the proposed action | DO | 🤖 Agent | |
| 11 | **Contact the vendor** and request confirmation of the proposed action | LOOKUP / DO | 🤖 Agent | Manual emails and follow-ups take time |
| 12 | *Confirmation received?* If no, escalate to a human | CONTROL | 🤖 Agent → 👤 Human | |
| 13 | **Create or modify** the purchase order | DO | 🤖 Agent | |
| 14 | **Update** inventory and PO records, then end the cycle | DO | 🤖 Agent | |

### Future-State Flow

```mermaid
flowchart LR
    A[Retrieve SKU sales,<br/>inventory, PO data] --> B[Validate SKU data<br/>across NetSuite & Shopify]
    B --> B0{SKU / data<br/>inconsistency?}
    B0 -- Yes --> B1[Resolve verifiable<br/>discrepancies] --> B2{Unresolved?}
    B2 -- Yes --> B3[👤 Human manual<br/>verification] --> C
    B2 -- No --> C
    B0 -- No --> C[Consolidate validated<br/>data on Sage]
    C --> D[Review availability, velocity,<br/>seasonality, weeks of supply]
    D --> E[Compare against reorder points,<br/>safety stock, max limits]
    E --> F{Inventory<br/>risk found?}
    F -- No --> Z[Update inventory<br/>& PO records]
    F -- Yes --> G[Classify, identify &<br/>prioritize risks]
    G --> G1[Stockout → calculate<br/>replenishment qty]
    G --> G2[Excess → reduce,<br/>delay, or cancel order]
    G --> G3[Vendor delay → draft follow-up,<br/>estimate stockout impact]
    G1 & G2 & G3 --> H[Prioritized actions dashboard<br/>with financial impact]
    H --> I{👤 Human<br/>approves?}
    I -- No --> I1[👤 Note reason &<br/>human input] --> I2[Agent replans<br/>actions] --> H
    I -- Yes --> J[Execute proposed action]
    J --> K[Contact vendor &<br/>request confirmation]
    K --> L{Confirmed?}
    L -- No --> L1[👤 Human escalation]
    L -- Yes --> M[Create / modify PO]
    M --> Z
```

---

## Agent Decision Points

1. **Data discrepancy check:** do Shopify and NetSuite disagree?
2. **Unresolvable discrepancy check:** do any discrepancies remain that need human judgment?
3. **Risk detection:** is there an inventory risk or exception?
4. **Risk classification:** what kind of risk is it (stockout, excess inventory, vendor delay), and does it need investigation?
5. **Corrective action:** which action fits this risk?
6. **Human approval:** proposed actions go ahead only if a human approves them.
7. **Vendor confirmation:** PO actions are executed according to what the vendor confirms.

---

## Guardrails

| Guardrail | Rule |
|---|---|
| **Clean data only** | The agent cannot act on data with an unresolved inventory discrepancy |
| **Tested metrics** | Inventory calculations use only predefined, testable metrics already set up in the system |
| **Human approval** | Threshold changes, PO modifications and purchasing decisions all need human approval. Nothing is auto-executed |
| **Vendor escalation** | Vendor terms that don't match what was approved go to a human |
| **Audit trail** | Inventory and PO records are audited and show every change |
| **Decision log** | The system records every data issue, recommendation, approval and action |

---

## Human-in-the-Loop Responsibilities

| Human role | When |
|---|---|
| Manual data verification | The agent can't resolve a data discrepancy |
| Approval of proposed actions | Every purchase, PO change and threshold change |
| Feedback on rejected actions | The reason is recorded so the agent can replan |
| Vendor escalation | The vendor doesn't confirm, or the terms don't match |
| Cross-functional alignment | Operations, Merchandising, Finance and leadership review |

---

## The Inventory Agent App

Double-click **Inventory Agent** in your Applications folder. The app opens a live dashboard in its own window, and the agent runs for as long as that window is open:

- It checks inventory as soon as it opens, then every hour (`CHECK_INTERVAL_MINUTES` in `inventory_agent/config.py`). **Check now** runs a check on demand.
- When it finds something that needs a decision, it brings its window to the front, shows a Mac notification, and opens an **approval popup**. The popup only offers Approve or Reject: it can't be closed or skipped. Rejecting needs a reason, and a new quantity makes the agent replan and ask again.
- An approved action runs straight away: vendor terms check, vendor contact, then the PO change. Problems go to **Escalated to a person** until someone clicks **Mark resolved**.
- The dashboard shows current conditions live: what's waiting for a decision, escalations, an activity feed with every decision and vendor message, inventory health, data-validation results and purchase orders.
- The agent remembers everything between checks and restarts (in `state/`), so it never asks twice about something a person already decided.
- **••• → Reset demo data** starts the demo over. Closing the window stops the agent.

To build or rebuild the app (for example after moving the project folder):

```bash
python3 -m pip install -r requirements.txt
```
```bash
python3 scripts/make_mac_app.py
```

## Running the Prototype from the Command Line

The same agent can also run once from the command line. This needs Python 3.10 or newer and nothing else.

From the project folder:

```bash
python3 -m inventory_agent
```

The agent validates the data, writes the exception dashboard to `output/dashboard.md`, then asks you to approve or reject each recommendation. There is no skip: every recommendation needs a decision. When you reject one, you must give a reason, and if you also give a new quantity, the agent replans and asks again. If the session ends before every recommendation has a decision, the agent stops and executes nothing.

Other ways to run it:

| Command | What it does |
|---|---|
| `python3 -m inventory_agent --report-only` | Stops after the dashboard: no approvals, nothing executed |
| `python3 -m inventory_agent --decisions data/sample/demo_decisions.json` | Runs a full demo cycle with pre-written approval decisions |
| `python3 -m unittest` | Runs the tests for the metrics and every guardrail |

### What the sample data shows

| SKU | Scenario | What the agent does |
|---|---|---|
| SWT-CRM-M | Fast seller, low stock | Recommends a PO. On approval, the vendor's price doesn't match, so it **escalates to a human** |
| TEE-BLK-M | Fast seller, low stock | Recommends a PO. On approval, the vendor confirms and the **PO is created** |
| DRS-RED-S | Slow seller with stock on order | Recommends **reducing the open PO** |
| HAT-BEI-OS | Overstocked, nothing on order | Recommends **holding reorders** and a markdown review |
| JKT-DEN-L | Vendor PO is a week overdue | **Drafts a vendor follow-up** and estimates the stockout impact |
| PNT-BLK-30 | Shopify and NetSuite disagree for a known reason | **Resolves the discrepancy itself**, then recommends a PO. The vendor doesn't confirm, so it escalates |
| SCF-GRY-OS | Shopify and NetSuite disagree for no clear reason | **Blocks the SKU** and sends it to the human review queue |
| TEE-WHT-M | Healthy | No action |

### Output files (in `output/`, replaced on every run)

| File | Contents |
|---|---|
| `dashboard.md` | Prioritized exceptions with financial impact, data validation results, inventory health and approval outcomes |
| `decision_log.jsonl` | Every data issue, recommendation, approval, rejection and action, with timestamps |
| `purchase_orders.csv` | PO records after this cycle's changes (stands in for NetSuite) |
| `escalations.csv` | Actions handed to a human, with the reason |
| `human_review_queue.csv` | SKUs blocked by unresolved data discrepancies |
| `reorder_holds.csv` | SKUs with reorders on hold |
| `vendor_outbox/` | Vendor messages the agent would send |

**Prototype limits:** data comes from CSV files instead of live Shopify, NetSuite and Sage connections. Vendor emails are written to files, never sent, and vendor replies are simulated by the `simulated_confirms` column in `data/sample/vendor_terms.csv`.

---

## Project Files

| File | Description |
|---|---|
| `inventory_agent/` | The prototype agent, with one module per architecture layer |
| `inventory_agent/app.py`, `engine.py`, `web/` | The Mac app: always-on agent, local dashboard server and dashboard page |
| `scripts/make_mac_app.py` | Builds the double-click Inventory Agent app |
| `data/sample/` | Made-up Shopify, NetSuite, Sage and vendor data, plus a demo decisions file |
| `tests/` | Tests for the metrics engine and the guardrails |
| [`docs/future-process-map.pdf`](docs/future-process-map.pdf) | Future-state map with agent and human actions, tagged Read / Control / Do / Judge |
| [`docs/architecture-diagram.pdf`](docs/architecture-diagram.pdf) | Architecture diagram: data sources, validation, reasoning core, approval gate, execution, outputs and guardrails |
