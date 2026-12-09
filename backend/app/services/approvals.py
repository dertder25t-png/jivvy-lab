from __future__ import annotations

from typing import Any

from .watchdog import record_watchdog_event


def log_approval_event(body: dict[str, Any]) -> dict[str, Any]:
    kind = str(body.get("kind") or "approve")[:40]
    summary = " ".join(str(body.get("summary") or "").split())[:300]
    outcome = str(body.get("outcome") or "requested")[:40]
    sev = "info" if outcome in ("approved", "requested") else "warn"
    ok = record_watchdog_event(sev, f"approval_{outcome}", f"[{kind}] {summary}", action_taken=outcome)
    return {"logged": bool(ok)}
