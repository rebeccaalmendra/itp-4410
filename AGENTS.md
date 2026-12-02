# AGENTS.md

Guidance for AI coding agents (Claude Code, Codex, Copilot, etc.) working in this repository.

## Project overview

**AI Inventory Planning Agent**, a course project for ITP 4410 by Tamar Boimann and Rebecca Almendra.

The agent automates the routine work of a Demand Planner / Inventory Analyst. It pulls sales, inventory and purchase-order data from **Shopify**, **NetSuite** and **Sage Inventory Planning**, reconciles that data, detects stockout, excess-inventory and vendor-delay risks, recommends corrective actions with their financial impact, and, after a human approves them, creates or modifies purchase orders and updates records.

[README.md](README.md) is the source of truth for the design: the process map, architecture, decision points and guardrails. Read it before changing behavior, and keep it in sync with any design change.

## Design rules the code must enforce

These come from the README's Guardrails section and are hard requirements, not suggestions:

- **Clean data only:** never act on a SKU while it has an unresolved Shopify ↔ NetSuite discrepancy. Unresolved discrepancies go to the human review queue.
- **Tested metrics only:** inventory calculations (weeks of supply, reorder point, safety stock, reorder quantity, etc.) use predefined, unit-tested functions in the metrics engine. No ad-hoc math elsewhere, and no LLM-generated numbers.
- **Human approval gate:** threshold changes, PO creation or modification, and purchases never auto-execute. They wait for an explicit human approval. Every recommendation must be approved or rejected, with no skip or "decide later" option, and the app's popup can't be dismissed. A rejection requires a reason and can send the agent back to replan. If any decision is missing, the cycle stops before anything executes.
- **Vendor escalation:** if vendor terms don't match what was approved, or the vendor doesn't confirm, escalate to a human.
- **Audit trail and decision log:** record every data issue, recommendation, approval, rejection and action, including who made it and when.

When writing code that touches real systems, default to read-only or sandbox/test credentials. Never hard-code API keys.

## Working with the owner

- The owner is new to Git and GitHub. Before running any Git command that changes history or talks to GitHub (commit, push, pull, merge, branch switch), explain in plain language what it does and why, then ask before doing it.
- Avoid jargon. When a Git term is unavoidable, define it in one sentence.
- Never force-push, rewrite history, or delete branches.

## Repository layout

- `README.md`: project design (process, architecture, guardrails)
- `AGENTS.md`: this file
- `docs/future-process-map.pdf`: future-state process map (the source for the README's process table and flow)
- `docs/architecture-diagram.pdf`: architecture diagram with guardrails (the source for the README's architecture section)
- `inventory_agent/`: the prototype, one module per process step or architecture layer:
  - `data_sources.py`: step 1, retrieve (CSV now; Shopify/NetSuite/Sage APIs later)
  - `validation.py`: steps 2–3, reconcile Shopify ↔ NetSuite, human review queue, consolidate
  - `metrics.py`: inventory metrics engine (the only place inventory math may live)
  - `risks.py`: steps 4–7, compare to thresholds, classify, prioritize, recommend
  - `dashboard.py`: step 8, Markdown exception dashboard
  - `approval.py`: step 9, human approval gate, rejection reasons, replanning
  - `execution.py`: steps 10–14, vendor terms check, vendor contact, PO create/modify, record updates
  - `decision_log.py`: JSON Lines decision log
  - `config.py`: thresholds and settings
  - `__main__.py`: command-line entry point (one cycle, then exit)
  - `engine.py`: the always-on agent used by the app. It keeps state in `state/state.json` and never re-proposes something waiting, escalated, on hold or recently decided by a person
  - `app.py`: the Mac app. A pywebview window plus a local server on 127.0.0.1:8765 and a background check schedule. POST requests must carry the `X-Inventory-Agent: 1` header
  - `web/index.html`: the live dashboard and approval popup (plain HTML/JS, no build step)
- `data/sample/`: made-up input data. Every SKU is built to exercise a specific path (see the README table); keep those scenarios intact or update the tests and README with them.
- `tests/`: `test_metrics.py` (every metric), `test_agent.py` (validation, risk detection, guardrails, end to end) and `test_app.py` (always-on agent and dashboard server)
- `scripts/make_mac_app.py`: builds `~/Applications/Inventory Agent.app`, which runs `python3 -m inventory_agent.app` from this folder
- `output/` and `state/`: run results and app memory, ignored by Git

## Setup and commands

Python 3.10+. The agent itself uses only the standard library. The app window needs `pywebview` (`requirements.txt`). Don't add other dependencies without a clear reason.

- Open the app: double-click Inventory Agent, or `python3 -m inventory_agent.app`
- App without a window, for testing: `python3 -m inventory_agent.app --headless --port 8766 --state /tmp/ia-state`
- Rebuild the Mac app: `python3 scripts/make_mac_app.py`
- Run once interactively in the terminal: `python3 -m inventory_agent`
- Dashboard only: `python3 -m inventory_agent --report-only`
- Scripted demo: `python3 -m inventory_agent --decisions data/sample/demo_decisions.json`
- Test: `python3 -m unittest`

Run the tests before every commit. Any new metric gets a test in `tests/test_metrics.py`, and any new guardrail or action gets a test in `tests/test_agent.py`.

## Conventions

- Keep changes small and focused, with one logical change per commit.
- Write commit messages in the imperative mood ("Add reorder calculation", not "Added reorder calculation").
- Update this file when you add tooling, folders or conventions that a future agent would need to know.
- Do not commit secrets, API keys or real company data. Keep secrets in a `.env` file listed in `.gitignore`, and use made-up sample data for development.

## Course requirements

<!-- TODO: Paste any assignment rules, rubrics or deadlines agents should respect. -->
