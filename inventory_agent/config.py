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
