from __future__ import annotations

import asyncio
from collections import deque
import hashlib
import json
import re
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import RESOURCE_MODES
from ..db import db_session, utc_now
from .controller import cancel_experiment, pause_experiment, start_experiment
from .keep_awake import set_keep_awake
from .hardware import get_telemetry_snapshot, run_egpu_recover


def record_watchdog_event(
    severity: str,
    event_type: str,
    message: str,
    action_taken: str = "",
    dedupe_window_s: int = 0,
) -> bool:
    with db_session() as conn:
        if dedupe_window_s > 0:
            recent = conn.execute(
                """
                SELECT created_at FROM watchdog_events
                WHERE event_type = ? AND resolved = 0
                ORDER BY id DESC LIMIT 1
                """,
                (event_type,),
            ).fetchone()
            if recent:
                prev_dt = _parse_iso(recent["created_at"] or "")
                if prev_dt and (datetime.now(timezone.utc) - prev_dt).total_seconds() < dedupe_window_s:
                    return False
        conn.execute(
            """
            INSERT INTO watchdog_events (severity, event_type, message, action_taken, resolved, created_at)
            VALUES (?, ?, ?, ?, 0, ?)
            """,
            (severity, event_type, message, action_taken, utc_now()),
        )
    return True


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
            dedupe_window_s=120,
        )
    elif cpu_temp >= 92.0 or gpu_temp >= 90.0:
        record_watchdog_event(
            "warn",
            "thermal_warn",
            f"Elevated temperature (CPU={cpu_temp}C, GPU={gpu_temp}C)",
            "monitoring",
            dedupe_window_s=120,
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
            dedupe_window_s=120,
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

    # 4. Auto-start next queued experiment when idle and thermally safe
    if not running and cpu_temp < 88.0 and gpu_temp < 85.0:
        with db_session() as conn:
            mode_row = conn.execute(
                "SELECT value_json FROM lab_settings WHERE key='resource_mode'"
            ).fetchone()
            mode = json.loads(mode_row["value_json"]) if mode_row else "research"
            mode_cfg = RESOURCE_MODES.get(mode, RESOURCE_MODES["research"])
            if int(mode_cfg.get("max_concurrent_experiments", 0)) > 0:
                egpu_clause = "" if mode_cfg.get("allow_egpu", True) else "AND use_egpu = 0"
                next_exp = conn.execute(
                    f"""
                    SELECT id, title FROM experiments
                    WHERE status = 'queued' AND locked = 1 {egpu_clause}
                    ORDER BY priority DESC, id ASC LIMIT 1
                    """
                ).fetchone()
            else:
                next_exp = None
        if next_exp:
            try:
                start_experiment(int(next_exp["id"]))
                action = f"Auto-started queued experiment #{next_exp['id']} ({next_exp['title']})"
                actions.append(action)
                record_watchdog_event("info", "auto_started_experiment", action, "started")
            except Exception as exc:
                record_watchdog_event(
                    "warn",
                    "auto_start_failed",
                    f"Failed auto-starting queued exp #{next_exp['id']}: {exc}",
                    "skipped",
                    dedupe_window_s=120,
                )

    return {"checked_at": utc_now(), "actions": actions, "cpu_temp": cpu_temp, "gpu_temp": gpu_temp}


def _parse_iso(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts)
    except Exception:
        return None


_EVALUATE_LOCK = threading.Lock()


def evaluate_watchers(
    on_trigger: Callable[[dict[str, Any], str], Any] | None = None,
) -> list[dict[str, Any]]:
    """Evaluate enabled agent_watchers deterministically (0 tokens) and invoke callback when triggered."""
    with _EVALUATE_LOCK:
        return _evaluate_watchers_locked(on_trigger=on_trigger)


def _evaluate_watchers_locked(
    on_trigger: Callable[[dict[str, Any], str], Any] | None = None,
) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    triggered: list[dict[str, Any]] = []

    with db_session() as conn:
        watchers = [
            dict(r)
            for r in conn.execute("SELECT * FROM agent_watchers WHERE enabled = 1 ORDER BY id ASC").fetchall()
        ]

    for w in watchers:
        last_checked = _parse_iso(w.get("last_checked_at") or "")
        interval = max(10, int(w.get("interval_s") or 60))
        if last_checked and (now - last_checked).total_seconds() < interval:
            continue

        wtype = w.get("watch_type") or "periodic"
        target = (w.get("target") or "").strip()
        pattern = (w.get("trigger_pattern") or "").strip()
        last_state = w.get("last_state") or ""
        new_state = last_state
        reason = ""

        if wtype == "log_file" and target:
            p = Path(target)
            if p.exists() and p.is_file():
                try:
                    size = p.stat().st_size
                    prev_size = int(last_state) if last_state.isdigit() else 0
                    tail = p.read_text(errors="replace")[-4000:]
                    new_state = str(size)
                    if pattern:
                        if size != prev_size and re.search(pattern, tail, re.IGNORECASE | re.MULTILINE):
                            reason = f"Log `{target}` matched pattern `{pattern}` (size={size}B):\n```\n{tail[-1500:]}\n```"
                    elif size != prev_size:
                        reason = f"Log `{target}` updated ({prev_size}B -> {size}B):\n```\n{tail[-1500:]}\n```"
                except Exception as exc:
                    reason = f"Failed reading watched log `{target}`: {exc}"
        elif wtype == "experiment":
            with db_session() as conn:
                if target.isdigit():
                    rows = conn.execute(
                        "SELECT id, title, status FROM experiments WHERE id = ?", (int(target),)
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT id, title, status FROM experiments ORDER BY id DESC LIMIT 5"
                    ).fetchall()
            sig = ";".join(f"{r['id']}:{r['status']}" for r in rows)
            new_state = sig
            if last_state and sig != last_state:
                changed = [
                    f"#{r['id']} ({r['title']}) -> {r['status']}"
                    for r in rows
                    if f"{r['id']}:{r['status']}" not in last_state.split(";")
                ]
                if changed:
                    reason = "Experiment status changed: " + ", ".join(changed)
        else:
            # periodic check-in
            last_trig = _parse_iso(w.get("last_triggered_at") or "")
            if not last_trig or (now - last_trig).total_seconds() >= interval:
                snap = get_telemetry_snapshot()
                temps = snap.get("temps", {})
                with db_session() as conn:
                    running = conn.execute(
                        "SELECT id, title, status FROM experiments WHERE status = 'running'"
                    ).fetchall()
                    alerts = conn.execute(
                        "SELECT severity, event_type, message FROM watchdog_events WHERE resolved = 0 ORDER BY id DESC LIMIT 3"
                    ).fetchall()
                exp_str = ", ".join(f"#{r['id']} {r['title']}" for r in running) or "none"
                alert_str = "; ".join(f"[{a['severity']}] {a['message']}" for a in alerts) or "none"
                reason = (
                    f"Periodic check-in ({interval}s): Temps={temps}, "
                    f"Running experiments={exp_str}, Unresolved alerts={alert_str}"
                )

        if reason:
            dispatched = True
            if on_trigger:
                try:
                    dispatched = on_trigger(w, reason) is not False
                except Exception:
                    dispatched = False
            if dispatched:
                with db_session() as conn:
                    conn.execute(
                        "UPDATE agent_watchers SET last_state = ?, last_checked_at = ?, last_triggered_at = ?, enabled = CASE WHEN oneshot = 1 THEN 0 ELSE enabled END WHERE id = ?",
                        (new_state, now_iso, now_iso, w["id"]),
                    )
                record_watchdog_event("info", "watcher_triggered", f"Watcher '{w['name']}' triggered", reason[:240])
                triggered.append({"watcher": w, "reason": reason})
        else:
            with db_session() as conn:
                conn.execute(
                    "UPDATE agent_watchers SET last_state = ?, last_checked_at = ? WHERE id = ?",
                    (new_state, now_iso, w["id"]),
                )

    return triggered


_WATCHER_CALLBACK: Callable[[dict[str, Any], str], Any] | None = None

FORCED_PIVOT_MESSAGE = (
    "SYSTEM_FORCED_PIVOT: Loop or zero-progress stall detected. "
    "Stop repeating the same failing command or zero-diff turn. "
    "Inspect ONLY the specific failing assertion/error line, state your hypothesis in one sentence, "
    "and try a genuinely different approach."
)

_TASK_LOOP_LOCK = threading.Lock()
_TASK_LOOP_STATE: dict[str, dict[str, deque[Any]]] = {}


def _get_task_window(task_id: str) -> dict[str, deque[Any]]:
    state = _TASK_LOOP_STATE.get(task_id)
    if state is None:
        state = {
            "steps": deque(maxlen=3),
            "diffs": deque(maxlen=3),
        }
        _TASK_LOOP_STATE[task_id] = state
    return state


def record_task_step(
    task_id: str,
    command: str = "",
    tool_name: str = "",
    success: bool = True,
    diff_size: int | None = None,
) -> dict[str, Any]:
    """Track last 3 tool/command hashes and diff sizes per active task; trigger forced pivot on loop/stall."""
    raw_sig = f"{tool_name}:{command}".strip(":")
    cmd_hash = hashlib.sha256(raw_sig.encode("utf-8")).hexdigest()[:16] if raw_sig else ""

    reason = ""
    with _TASK_LOOP_LOCK:
        win = _get_task_window(task_id)
        if cmd_hash:
            win["steps"].append((cmd_hash, bool(success)))
        if diff_size is not None:
            win["diffs"].append(int(diff_size))

        steps = list(win["steps"])
        diffs = list(win["diffs"])

        if len(steps) >= 2 and not steps[-1][1] and not steps[-2][1] and steps[-1][0] == steps[-2][0]:
            reason = f"repeated failing command ({steps[-1][0]})"
        elif len(diffs) >= 2 and diffs[-1] == 0 and diffs[-2] == 0:
            reason = "zero file diff across 2 consecutive turns"

    if reason:
        try:
            record_watchdog_event(
                "warn",
                "agent_loop_detected",
                f"Task {task_id}: {reason}",
                "forced_pivot",
                dedupe_window_s=30,
            )
        except Exception:
            pass
        return {
            "interrupt": True,
            "reason": reason,
            "message": FORCED_PIVOT_MESSAGE,
            "recent_hashes": [h for h, _ in steps],
            "recent_diffs": diffs,
        }

    return {
        "interrupt": False,
        "reason": "",
        "message": "",
        "recent_hashes": [h for h, _ in steps],
        "recent_diffs": diffs,
    }


def get_task_steps(task_id: str) -> dict[str, Any]:
    with _TASK_LOOP_LOCK:
        win = _TASK_LOOP_STATE.get(task_id)
        if not win:
            return {"recent_hashes": [], "recent_diffs": []}
        return {
            "recent_hashes": [h for h, _ in win["steps"]],
            "recent_diffs": list(win["diffs"]),
        }


def clear_task_steps(task_id: str) -> None:
    with _TASK_LOOP_LOCK:
        _TASK_LOOP_STATE.pop(task_id, None)


def set_watcher_callback(cb: Callable[[dict[str, Any], str], Any] | None) -> None:
    global _WATCHER_CALLBACK
    _WATCHER_CALLBACK = cb


def _lab_is_busy() -> bool:
    from ..routes.chat import CHAT_JOBS, CHAT_JOBS_LOCK

    with CHAT_JOBS_LOCK:
        if any(j["status"] == "running" for j in CHAT_JOBS.values()):
            return True
    with db_session() as conn:
        return conn.execute("SELECT 1 FROM experiments WHERE status = 'running' LIMIT 1").fetchone() is not None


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
            set_keep_awake(_lab_is_busy())
            if RESOURCE_MODES.get(mode, {}).get("allow_cloud_agents", True):
                evaluate_watchers(on_trigger=_WATCHER_CALLBACK)
        except Exception:
            interval = 10.0
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except asyncio.TimeoutError:
            continue
    set_keep_awake(False)
