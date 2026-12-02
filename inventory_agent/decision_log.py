"""Decision log guardrail: every data issue, recommendation, approval and action
is written to a JSON Lines file, one event per line."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path


class DecisionLog:
    def __init__(self, path: Path | None = None):
        self.path = path
        self.entries: list[dict] = []

    def record(self, step: str, event: str, sku: str | None = None, **details) -> None:
        entry = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "step": step,
            "event": event,
            "sku": sku,
            **details,
        }
        self.entries.append(entry)
        if self.path:
            with self.path.open("a") as f:
                f.write(json.dumps(entry, default=str) + "\n")

    def events(self, event: str) -> list[dict]:
        return [e for e in self.entries if e["event"] == event]
