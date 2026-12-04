from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Any

from ..config import RESOURCE_MODES
from ..db import db_session, utc_now
from .controller import cancel_experiment, pause_experiment
from .hardware import get_telemetry_snapshot, run_egpu_recover


def record_watchdog_event(severity: str, event_type: str, message: str, action_taken: str = "") -> None:
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO watchdog_events (severity, event_type, message, action_taken, resolved, created_at)
            VALUES (?, ?, ?, ?, 0, ?)
            """,
            (severity, event_type, message, action_taken, utc_now()),
        )


def run_watchdog_check() -> dict[str, Any]:
    """Deterministic hardware & experiment health check with zero cloud token usage."""
    snap = get_telemetry_snapshot()
    temps = snap["temps"]
    egpu = snap["egpu"]
    actions: list[str] = []

    cpu_temp = max((temps.get("coretemp", 0.0), temps.get("k10temp", 0.0), temps.get("acpitz", 0.0)))
    gpu_temp = temps.get("amdgpu", 0.0)

    with db_session() as conn:
        running = [
            dict(r)
            for r in conn.execute(
                "SELECT id, title, use_egpu, compute_budget_s, started_at FROM experiments WHERE status = 'running'"
            ).fetchall()
        ]

    # 1. Thermal protection
    if cpu_temp >= 98.0 or gpu_temp >= 96.0:
        for exp in running:
            try:
                pause_experiment(exp["id"])
                actions.append(f"Paused exp #{exp['id']} due to critical temp")
            except Exception:
                pass
        record_watchdog_event(
            "critical",
            "overheat",
            f"Critical temperature detected (CPU={cpu_temp}C, GPU={gpu_temp}C)",
            "; ".join(actions) or "alerted",
        )
    elif cpu_temp >= 92.0 or gpu_temp >= 90.0:
        record_watchdog_event(
            "warn",
            "thermal_warn",
            f"Elevated temperature (CPU={cpu_temp}C, GPU={gpu_temp}C)",
            "monitoring",
        )

    # 2. eGPU disconnect / unbound driver check
    if egpu.get("present") and not egpu.get("bound"):
        rec = run_egpu_recover()
        action = f"egpu-recover rc={rec.get('returncode')}"
        actions.append(action)
        record_watchdog_event(
            "warn",
            "egpu_unbound",
            f"AMD eGPU {egpu.get('pci_addr')} present without amdgpu driver",
            action,
        )

    # 3. Experiment compute budget / stall check
    now = datetime.now(timezone.utc)
    for exp in running:
        if not exp["started_at"]:
            continue
        try:
            started = datetime.fromisoformat(exp["started_at"])
            elapsed = (now - started).total_seconds()
            if elapsed > float(exp["compute_budget_s"]):
                cancel_experiment(exp["id"])
                action = f"Cancelled exp #{exp['id']} after {int(elapsed)}s (budget {exp['compute_budget_s']}s)"
                actions.append(action)
                record_watchdog_event("warn", "compute_budget_exceeded", action, "cancelled")
        except Exception:
            pass

    return {"checked_at": utc_now(), "actions": actions, "cpu_temp": cpu_temp, "gpu_temp": gpu_temp}


async def watchdog_loop(stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        try:
            with db_session() as conn:
                mode_row = conn.execute(
                    "SELECT value_json FROM lab_settings WHERE key='resource_mode'"
                ).fetchone()
                mode = json.loads(mode_row["value_json"]) if mode_row else "research"
            interval = float(RESOURCE_MODES.get(mode, RESOURCE_MODES["research"])["watchdog_interval_s"])
            run_watchdog_check()
        except Exception:
            interval = 10.0
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except asyncio.TimeoutError:
            continue
