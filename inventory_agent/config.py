"""Settings the agent uses. Changing these is a threshold change, so in a real
deployment it would go through the human approval gate."""

from datetime import date

# Date the sample data is built around. Use --as-of to override.
SAMPLE_AS_OF = date(2026, 12, 1)

# Sales velocity is the average of the most recent N weeks.
VELOCITY_WEEKS = 4

# When a PO is already overdue, assume it arrives this many days from today
# when estimating stockout impact.
OVERDUE_ASSUMED_EXTRA_DAYS = 14

# Financial impact (USD) that sets a recommendation's priority.
HIGH_PRIORITY_IMPACT = 2500
MEDIUM_PRIORITY_IMPACT = 1000

# ---- Desktop app -------------------------------------------------------------

# How often the background agent checks inventory on its own.
CHECK_INTERVAL_MINUTES = 60

# Local address of the dashboard (only reachable from this Mac).
APP_HOST = "127.0.0.1"
APP_PORT = 8765

# After a person approves or rejects a recommendation, the agent doesn't raise
# the same kind of risk for that SKU again for this many days. A person's
# decision stands; the agent doesn't keep asking.
DECISION_COOLDOWN_DAYS = 7

# After a vendor follow-up is sent, wait this many days before another.
FOLLOW_UP_COOLDOWN_DAYS = 3
