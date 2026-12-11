from __future__ import annotations

import asyncio
from collections import deque
import hashlib
import json
import logging
import os
import re
import shutil
import signal
import time
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import LOGS_DIR, RESOURCE_MODES, STATE_DIR
from ..db import db_session, effective_limits, utc_now
from .controller import (
    cancel_experiment,
    mark_experiment_ended,
    pause_experiment,
    pid_is_alive,
    start_experiment,
)
from .keep_awake import set_keep_awake
from .hardware import get_gpu_thermal_headroom, get_telemetry_snapshot, run_egpu_recover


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


CPU_TEMP_WINDOW_S = float(os.environ.get("JIVVY_CPU_TEMP_WINDOW_S", "45"))
CPU_TEMP_MIN_SPAN_S = float(os.environ.get("JIVVY_CPU_TEMP_MIN_SPAN_S", "25"))
_CPU_TEMP_HISTORY: deque[tuple[float, float]] = deque(maxlen=64)


def cpu_temp_sustained() -> float | None:
    """Coolest CPU reading over the recent window (None until the watchdog has enough samples)."""
    h = [x for x in _CPU_TEMP_HISTORY if time.time() - x[0] <= CPU_TEMP_WINDOW_S]
    if len(h) >= 2 and h[-1][0] - h[0][0] >= CPU_TEMP_MIN_SPAN_S:
        return min(t for _, t in h)
    return None


def run_watchdog_check() -> dict[str, Any]:
    """Deterministic hardware & experiment health check with zero cloud token usage."""
    _guard_stamp("thermal", "checked")
    snap = get_telemetry_snapshot()
    temps = snap["temps"]
    egpu = snap["egpu"]
    actions: list[str] = []

    cpu_now = max((temps.get("coretemp", 0.0), temps.get("k10temp", 0.0), temps.get("acpitz", 0.0)))
    # Laptop CPUs briefly touch ~100C on turbo bursts by design. Judge the *sustained* temperature:
    # the coolest reading over the last ~45 s, so a one-sample spike can't alert or pause experiments.
    now_t = time.time()
    _CPU_TEMP_HISTORY.append((now_t, cpu_now))
    while _CPU_TEMP_HISTORY and now_t - _CPU_TEMP_HISTORY[0][0] > CPU_TEMP_WINDOW_S:
        _CPU_TEMP_HISTORY.popleft()
    sustained = len(_CPU_TEMP_HISTORY) >= 2 and now_t - _CPU_TEMP_HISTORY[0][0] >= CPU_TEMP_MIN_SPAN_S
    cpu_temp = min(t for _, t in _CPU_TEMP_HISTORY) if sustained else min(cpu_now, 88.0)
    gpu_temp = temps.get("amdgpu", 0.0)
    # Judge each GPU sensor against its OWN rated limit (VRAM is rated ~108C, junction ~110C,
    # edge ~100C). Comparing the hottest sensor to one fixed number caused false alarms/pauses.
    gpu_warn_margin = float(os.environ.get("JIVVY_GPU_WARN_HEADROOM_C", "10"))
    gpu_crit_margin = float(os.environ.get("JIVVY_GPU_CRIT_HEADROOM_C", "4"))
    try:
        gpu_sensors = get_gpu_thermal_headroom()
    except Exception:
        gpu_sensors = []
    if gpu_sensors:
        worst = min(gpu_sensors, key=lambda g: float(g["headroom"]))
        gpu_desc = f"GPU {worst['sensor']}={worst['temp']}C of {worst['crit']}C limit"
        gpu_crit = float(worst["headroom"]) <= gpu_crit_margin
        gpu_warn = float(worst["headroom"]) <= gpu_warn_margin
    else:
        gpu_desc = f"GPU={gpu_temp}C"
        gpu_crit = gpu_temp >= 96.0
        gpu_warn = gpu_temp >= 90.0

    with db_session() as conn:
        running = [
            dict(r)
            for r in conn.execute(
                "SELECT id, title, use_egpu, compute_budget_s, max_runtime_s, started_at FROM experiments WHERE status = 'running'"
            ).fetchall()
        ]

    # 1. Thermal protection
    if cpu_temp >= 98.0 or gpu_crit:
        for exp in running:
            try:
                pause_experiment(exp["id"])
                actions.append(f"Paused exp #{exp['id']} due to critical temp")
            except Exception:
                pass
        record_watchdog_event(
            "critical",
            "overheat",
            f"Critical temperature detected (CPU={cpu_temp}C, {gpu_desc})",
            "; ".join(actions) or "alerted",
            dedupe_window_s=120,
        )
    elif cpu_temp >= 92.0 or gpu_warn:
        record_watchdog_event(
            "warn",
            "thermal_warn",
            f"Elevated temperature (CPU={cpu_temp}C, {gpu_desc})",
            "monitoring",
            dedupe_window_s=1800,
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
            cap = effective_limits(exp)[0]
            if cap > 0 and elapsed > cap:
                cancel_experiment(exp["id"])
                action = (
                    f"Cancelled exp #{exp['id']} after {int(elapsed)}s: max runtime {cap}s reached. "
                    f"To allow longer next time set it when creating, or extend while running: "
                    f"labctl exp limits {exp['id']} --max-runtime 6h --reason ..."
                )
                actions.append(action)
                record_watchdog_event("warn", "compute_budget_exceeded", action, "cancelled")
            elif cap > 0 and elapsed >= 0.9 * cap:
                tag = f"Exp #{exp['id']} has used"
                with db_session() as conn:
                    seen = conn.execute(
                        "SELECT 1 FROM watchdog_events WHERE event_type = 'limit_approaching' AND message LIKE ? LIMIT 1",
                        (f"{tag}%(runtime limit {cap}s)%",),
                    ).fetchone()
                if not seen:
                    record_watchdog_event(
                        "warn",
                        "limit_approaching",
                        f"{tag} {int(elapsed)}s of its max runtime (runtime limit {cap}s) and will be cancelled soon. "
                        f"Extend with: labctl exp limits {exp['id']} --max-runtime <longer, e.g. 6h> --reason ...",
                        "alerted",
                    )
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

    return {"checked_at": utc_now(), "actions": actions, "cpu_temp": cpu_now, "cpu_temp_sustained": cpu_temp, "gpu_temp": gpu_temp}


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


FINAL_EXPERIMENT_STATUSES = ("completed", "failed", "cancelled", "interrupted")


def _experiment_finish_summary(exp_id: int) -> tuple[str, str]:
    """Return (summary text, status) for a final experiment: status, metrics, error, last ~40 log lines (<= ~3000 chars)."""
    with db_session() as conn:
        row = conn.execute("SELECT * FROM experiments WHERE id = ?", (exp_id,)).fetchone()
    if not row:
        return "", ""
    status = row["status"]
    parts = [f"Experiment #{row['id']} ({row['title']}) finished with status: {status}."]
    metrics = (row["metrics_json"] or "").strip()
    if metrics and metrics != "{}":
        parts.append(f"Metrics: {metrics[:800]}")
    err = (row["error_message"] or "").strip()
    if err:
        parts.append(f"Error: {err[:600]}")
    log_path = (row["log_path"] or "").strip()
    if log_path:
        try:
            lp = Path(log_path)
            if lp.is_file():
                with lp.open("rb") as fh:
                    fh.seek(0, os.SEEK_END)
                    fh.seek(max(0, fh.tell() - 8000))
                    tail = fh.read().decode("utf-8", errors="replace")
                lines = tail.splitlines()[-40:]
                parts.append("Last log lines:\n```\n" + "\n".join(lines)[-1400:] + "\n```")
        except Exception:
            pass
    return "\n".join(parts)[:3000], status


def _experiment_done_reason(exp_id: int) -> tuple[str, str]:
    """('' , '') while the experiment is not final; otherwise (reason text, dedupe key)."""
    text, status = _experiment_finish_summary(exp_id)
    if status not in FINAL_EXPERIMENT_STATUSES:
        return "", ""
    return text, f"done:{exp_id}:{status}"


AUTO_NOTIFY_PROMPT = (
    "Your experiment finished. Review the result, record findings in memory, and continue the research plan."
)


def notify_finished_experiments(
    on_trigger: Callable[[dict[str, Any], str], Any] | None = None,
) -> list[int]:
    """Wake the originating chat session once for each finished experiment it created (unless a watcher already covers it)."""
    if on_trigger is None:
        return []
    marks = ",".join("?" for _ in FINAL_EXPERIMENT_STATUSES)
    with db_session() as conn:
        exps = [
            dict(r)
            for r in conn.execute(
                f"SELECT id, origin_session_id, origin_agent FROM experiments "
                f"WHERE status IN ({marks}) AND COALESCE(origin_session_id,'') != '' AND COALESCE(notify_state,'') = '' ORDER BY id ASC",
                FINAL_EXPERIMENT_STATUSES,
            ).fetchall()
        ]
    sent: list[int] = []
    for e in exps:
        eid, sid = int(e["id"]), e["origin_session_id"]
        agent = e["origin_agent"] or "claude"
        with db_session() as conn:
            wrows = conn.execute(
                "SELECT enabled, last_state, last_triggered_at FROM agent_watchers "
                "WHERE watch_type = 'experiment' AND target = ? AND session_id = ?",
                (str(eid), sid),
            ).fetchall()
        # Covered only by a watcher that will still fire, or one that already delivered a final state.
        # A disabled one-shot watcher that fired earlier (e.g. on 'running') cannot deliver the result.
        final_states = {f"{eid}:{st}" for st in FINAL_EXPERIMENT_STATUSES}
        covered = any(
            int(w["enabled"] or 0) == 1
            or (
                (w["last_triggered_at"] or "")
                and (
                    (w["last_state"] or "").startswith(f"done:{eid}:")
                    or bool(final_states & set((w["last_state"] or "").split(";")))
                )
            )
            for w in wrows
        )
        if covered:
            state = "watcher"
        else:
            text, _status = _experiment_finish_summary(eid)
            watcher = {
                "id": f"exp-auto-{eid}",
                "name": f"Experiment #{eid} finished",
                "session_id": sid,
                "agent": agent,
                "prompt": AUTO_NOTIFY_PROMPT,
                "permission_mode": "auto",
            }
            try:
                ok = on_trigger(watcher, text) is not False
            except Exception:
                _log.exception("auto-notify failed for experiment %s", eid)
                ok = False
            if not ok:
                continue  # session busy: retry next tick (callback queues it, deduped by id)
            state = "sent"
            sent.append(eid)
        with db_session() as conn:
            conn.execute("UPDATE experiments SET notify_state = ? WHERE id = ?", (state, eid))
    return sent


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
        elif wtype == "experiment" and target.isdigit() and pattern.lower() in ("", "done"):
            done_reason, done_key = _experiment_done_reason(int(target))
            if done_reason and last_state != done_key:
                reason = done_reason
                new_state = done_key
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
            # Baseline: last trigger, else the watcher's creation time (so a new
            # periodic watcher waits one full interval). Both missing -> fire.
            baseline = _parse_iso(w.get("last_triggered_at") or "") or _parse_iso(w.get("created_at") or "")
            if not baseline or (now - baseline).total_seconds() >= interval:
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


# ---------------------------------------------------------------------------
# Guardrails (each check is independently try/except-wrapped; none may raise)
# ---------------------------------------------------------------------------
_log = logging.getLogger("jivvy.watchdog")
_GB = 1024 ** 3
_MB = 1024 ** 2


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except Exception:
        return default


def _guard_cfg() -> dict[str, float]:
    return {
        "disk_warn_gb": _env_float("JIVVY_DISK_WARN_GB", 10),
        "disk_crit_gb": _env_float("JIVVY_DISK_CRIT_GB", 3),
        "ram_warn_pct": _env_float("JIVVY_RAM_WARN_PCT", 90),
        "ram_crit_pct": _env_float("JIVVY_RAM_CRIT_PCT", 96),
        "stall_s": _env_float("JIVVY_STALL_S", 7200),  # 2 h with no log growth => stuck (quiet training runs need room); 0 disables
        "log_max_mb": _env_float("JIVVY_LOG_MAX_MB", 200),
        "log_keep_mb": _env_float("JIVVY_LOG_KEEP_MB", 20),
        "db_check_interval_s": _env_float("JIVVY_DB_CHECK_INTERVAL_S", 600),
    }


def check_disk_space() -> list[str]:
    cfg = _guard_cfg()
    out: list[str] = []
    seen: set[int] = set()
    for label, path in (("workspace", STATE_DIR), ("logs", LOGS_DIR)):
        try:
            usage = shutil.disk_usage(str(path))
            dev = os.stat(str(path)).st_dev
            if dev in seen:
                continue
            seen.add(dev)
            free_gb = usage.free / _GB
            if free_gb < cfg["disk_crit_gb"]:
                record_watchdog_event("critical", "disk_critical", f"Disk critically low on {label} ({path}): {free_gb:.1f} GB free", "alerted", dedupe_window_s=600)
                out.append(f"disk critical {free_gb:.1f}GB")
            elif free_gb < cfg["disk_warn_gb"]:
                record_watchdog_event("warn", "disk_low", f"Disk low on {label} ({path}): {free_gb:.1f} GB free", "alerted", dedupe_window_s=1800)
                out.append(f"disk low {free_gb:.1f}GB")
        except Exception:
            _log.exception("disk check failed")
    return out


def check_memory_pressure() -> str:
    try:
        from .memory_guard import is_running as _memguard_running

        if _memguard_running():
            return ""  # the active memory guard thread already covers this
    except Exception:
        pass
    cfg = _guard_cfg()
    try:
        import psutil

        vm = psutil.virtual_memory()
        pct, avail_gb = float(vm.percent), vm.available / _GB
    except Exception:
        return ""
    try:
        if pct >= cfg["ram_crit_pct"]:
            record_watchdog_event("critical", "ram_critical", f"RAM critically high: {pct:.0f}% used, {avail_gb:.1f} GB available", "alerted", dedupe_window_s=300)
            return "ram critical"
        if pct >= cfg["ram_warn_pct"]:
            record_watchdog_event("warn", "ram_pressure", f"RAM pressure: {pct:.0f}% used, {avail_gb:.1f} GB available", "alerted", dedupe_window_s=600)
            return "ram warn"
    except Exception:
        _log.exception("ram check failed")
    return ""


def check_stuck_experiments(now_ts: float | None = None) -> list[str]:
    """Experiments 'running' with a dead PID, or with no log growth for JIVVY_STALL_S, are closed out."""
    cfg = _guard_cfg()
    now_ts = time.time() if now_ts is None else now_ts
    actions: list[str] = []
    with db_session() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT id, pid, script_path, log_path, started_at, stall_timeout_s FROM experiments WHERE status = 'running'"
            ).fetchall()
        ]
    for r in rows:
        try:
            exp_id, pid = int(r["id"]), r["pid"]
            if not pid_is_alive(pid, r["script_path"] or ""):
                st = mark_experiment_ended(exp_id, "process is no longer alive but experiment was still marked running", only_if_pid=pid)
                msg = f"Exp #{exp_id} pid {pid} dead while 'running'; marked {st}"
                record_watchdog_event("warn", "experiment_dead_pid", msg, st)
                actions.append(msg)
                continue
            per = effective_limits(r)[1]
            stall_s = cfg["stall_s"] if per is None else float(per)
            if stall_s <= 0:
                continue
            last = None
            try:
                last = os.stat(r["log_path"]).st_mtime if r["log_path"] else None
            except OSError:
                pass
            if last is None:
                started = _parse_iso(r["started_at"] or "")
                last = started.timestamp() if started else None
            if last is not None and now_ts - last > stall_s:
                try:
                    os.killpg(int(pid), signal.SIGKILL)
                except Exception:
                    pass
                st = mark_experiment_ended(exp_id, f"stuck: no log output for {int(now_ts - last)}s (stall limit {int(stall_s)}s; extend with: labctl exp limits {exp_id} --stall-timeout 6h, or 0 for none); killed by watchdog", only_if_pid=pid)
                msg = f"Exp #{exp_id} stalled (no log growth {int(now_ts - last)}s); killed, marked {st}"
                record_watchdog_event("critical", "experiment_stalled", msg, "killed")
                actions.append(msg)
        except Exception:
            _log.exception("stuck-experiment check failed for %s", r.get("id"))
    return actions


def rotate_oversized_logs() -> list[str]:
    """Truncate non-active logs over JIVVY_LOG_MAX_MB down to their last JIVVY_LOG_KEEP_MB.

    Logs of running/paused experiments are never rewritten (the child writes through a non-append
    fd, so truncating would leave a sparse file); they only raise an alert.
    """
    cfg = _guard_cfg()
    max_b, keep_b = int(cfg["log_max_mb"] * _MB), int(cfg["log_keep_mb"] * _MB)
    out: list[str] = []
    with db_session() as conn:
        active = {r["log_path"] for r in conn.execute("SELECT log_path FROM experiments WHERE status IN ('running','paused')").fetchall()}
    try:
        files = [f for f in LOGS_DIR.iterdir() if f.is_file()]
    except Exception:
        return out
    for f in files:
        try:
            size = f.stat().st_size
            if size <= max_b:
                continue
            if str(f) in active:
                record_watchdog_event("warn", "log_oversized", f"Active log {f.name} is {size // _MB} MB", "alerted", dedupe_window_s=3600)
                continue
            with f.open("rb") as fh:
                fh.seek(max(0, size - keep_b))
                tail = fh.read()
            with f.open("wb") as fh:
                fh.write(b"[...truncated by lab watchdog...]\n" + tail)
            out.append(f"truncated {f.name} {size // _MB}MB -> {keep_b // _MB}MB")
        except Exception:
            _log.exception("log rotation failed for %s", f)
    if out:
        try:
            record_watchdog_event("info", "log_rotated", "; ".join(out)[:240], "truncated")
        except Exception:
            pass
    return out


_LAST_DB_CHECK = 0.0


def check_db_health(force: bool = False) -> str:
    """Verify WAL + busy_timeout are on, and run PRAGMA quick_check every JIVVY_DB_CHECK_INTERVAL_S."""
    global _LAST_DB_CHECK
    cfg = _guard_cfg()
    now = time.monotonic()
    if not force and _LAST_DB_CHECK and now - _LAST_DB_CHECK < cfg["db_check_interval_s"]:
        return ""
    _LAST_DB_CHECK = now
    try:
        with db_session() as conn:
            mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            busy = int(conn.execute("PRAGMA busy_timeout").fetchone()[0])
            res = str(conn.execute("PRAGMA quick_check").fetchone()[0])
        problems = []
        if mode != "wal":
            problems.append(f"journal_mode={mode}")
        if busy < 1000:
            problems.append(f"busy_timeout={busy}")
        if res.lower() != "ok":
            problems.append(f"quick_check={res[:120]}")
        if problems:
            record_watchdog_event("critical", "db_unhealthy", "SQLite problem: " + ", ".join(problems), "alerted", dedupe_window_s=600)
            return "; ".join(problems)
    except Exception as exc:
        try:
            record_watchdog_event("critical", "db_unhealthy", f"SQLite check failed: {exc}", "alerted", dedupe_window_s=600)
        except Exception:
            pass
        return f"error {exc}"
    return ""


_GUARD_LAST: dict[str, dict[str, Any]] = {}


def _guard_stamp(name: str, result: Any) -> None:
    _GUARD_LAST[name] = {"at": utc_now(), "result": result}


def run_guardrail_checks() -> dict[str, Any]:
    """Run every guardrail independently; one failing never blocks the others."""
    results: dict[str, Any] = {}
    for name, fn in (
        ("disk", check_disk_space),
        ("memory", check_memory_pressure),
        ("stuck", check_stuck_experiments),
        ("logs", rotate_oversized_logs),
        ("db", check_db_health),
    ):
        try:
            results[name] = fn()
        except Exception as exc:
            _log.exception("guardrail %s failed", name)
            results[name] = f"error: {exc}"
        _guard_stamp(name, results[name])
    return results


def _lab_is_busy() -> bool:
    busy = False
    try:
        from ..routes.chat import CHAT_JOBS, CHAT_JOBS_LOCK

        with CHAT_JOBS_LOCK:
            busy = any(j.get("status") == "running" for j in CHAT_JOBS.values())
    except Exception:
        _log.exception("chat busy check failed")
    if busy:
        return True
    try:
        with db_session() as conn:
            return conn.execute(
                "SELECT 1 FROM experiments WHERE status IN ('running', 'paused') LIMIT 1"
            ).fetchone() is not None
    except Exception:
        _log.exception("experiment busy check failed")
        return False


# ---------------------------------------------------------------------------
# Compute budgets: Colab session enforcement + untracked local jobs
# ---------------------------------------------------------------------------
_UNTRACKED_WARNED: set[int] = set()
_UNTRACKED_TERMED: dict[int, float] = {}
_CPU_PREV: dict[int, tuple[float, float]] = {}  # pid -> (cpu_seconds, monotonic)
_COLAB_UNMANAGED_SEEN: dict[str, float] = {}
_CLK = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100


def _budget_push(title: str, msg: str, priority: str = "default", key: str | None = None) -> None:
    try:
        from .notify import push  # type: ignore

        push(title, msg[:160], priority=priority, dedupe_key=key, dedupe_s=3600)
    except Exception:
        pass


def select_untracked_jobs(
    procs: list[dict[str, Any]],
    limit_s: float,
    exclude_pids: set[int],
    exp_pgids: set[int],
    warn_frac: float = 0.8,
    cpu_min: float = 5.0,
    rss_min: int = 500 * _MB,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Pure selection. procs: pid, pgid, age_s, cmd, rss, cpu_pct. Returns (to_kill, to_warn)."""
    kill: list[dict[str, Any]] = []
    warn: list[dict[str, Any]] = []
    for p in procs:
        if p["pid"] in exclude_pids or p.get("pgid") in exp_pgids:
            continue
        if "claude" in (p.get("cmd") or "").lower():
            continue
        if not (p.get("cpu_pct", 0.0) > cpu_min or p.get("rss", 0) > rss_min):
            continue
        if p["age_s"] > limit_s:
            kill.append(p)
        elif p["age_s"] > limit_s * warn_frac:
            warn.append(p)
    return kill, warn


def _read_proc_stat(pid: int) -> tuple[int, float, float] | None:
    """Returns (pgid, cpu_seconds, start_seconds_since_boot)."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text()
        f = raw.rsplit(")", 1)[1].split()
        return int(f[2]), (int(f[11]) + int(f[12])) / _CLK, int(f[19]) / _CLK
    except Exception:
        return None


def _collect_untracked_candidates() -> list[dict[str, Any]]:
    from . import memory_guard as mg

    try:
        uptime = float(Path("/proc/uptime").read_text().split()[0])
    except Exception:
        return []
    now = time.monotonic()
    out = []
    seen = set()
    for p in mg.list_cgroup_procs():
        st = _read_proc_stat(p["pid"])
        if not st:
            continue
        pgid, cpu_s, start_s = st
        seen.add(p["pid"])
        prev = _CPU_PREV.get(p["pid"])
        cpu_pct = 0.0
        if prev and now > prev[1]:
            cpu_pct = max(0.0, (cpu_s - prev[0]) / (now - prev[1]) * 100.0)
        _CPU_PREV[p["pid"]] = (cpu_s, now)
        out.append({**p, "pgid": pgid, "age_s": uptime - start_s, "cpu_pct": cpu_pct})
    for k in [k for k in _CPU_PREV if k not in seen]:
        _CPU_PREV.pop(k, None)
    return out


def check_untracked_jobs() -> list[str]:
    from . import budgets as bg
    from . import memory_guard as mg

    acts: list[str] = []
    now = time.monotonic()
    for pid, t in list(_UNTRACKED_TERMED.items()):  # escalate to SIGKILL after 30 s
        if now - t >= 30:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except Exception:
                _log.exception("untracked SIGKILL failed")
            _UNTRACKED_TERMED.pop(pid, None)
    limit_s = float(bg.get_settings()["untracked_job_max_h"]) * 3600
    exclude = set(mg.parent_chain(os.getpid()))
    # Direct children of the Lab server are its own helpers (agent CLIs like claude/agy, keep-awake):
    # never auto-killed. The jobs THOSE agents start are grandchildren and still count as untracked.
    try:
        for c in Path(f"/proc/{os.getpid()}/task/{os.getpid()}/children").read_text().split():
            exclude.add(int(c))
    except Exception:
        pass
    exp_pgids: set[int] = set()
    with db_session() as conn:
        for r in conn.execute("SELECT pid FROM experiments WHERE status IN ('running','paused') AND pid IS NOT NULL").fetchall():
            try:
                exp_pgids.add(os.getpgid(int(r["pid"])))
                exclude.add(int(r["pid"]))
            except Exception:
                pass
    kill, warn = select_untracked_jobs(_collect_untracked_candidates(), limit_s, exclude, exp_pgids)
    for p in warn:
        if p["pid"] in _UNTRACKED_WARNED:
            continue
        _UNTRACKED_WARNED.add(p["pid"])
        record_watchdog_event("warn", "untracked_job_old",
                              f"Untracked job pid {p['pid']} ({p['name']}) is {p['age_s']/3600:.1f} h old; limit {limit_s/3600:g} h. Use the experiment queue.",
                              "warned")
    for p in kill:
        if p["pid"] in _UNTRACKED_TERMED:
            continue
        try:
            os.kill(p["pid"], signal.SIGTERM)
        except ProcessLookupError:
            continue
        _UNTRACKED_TERMED[p["pid"]] = now
        msg = f"Untracked job pid {p['pid']} ({p['name']}) ran {p['age_s']/3600:.1f} h > {limit_s/3600:g} h limit"
        record_watchdog_event("critical", "untracked_job_killed", msg, "SIGTERM")
        _budget_push("Lab stopped a long job", "A background job outside the experiment queue ran too long and was stopped.", "high", "untracked-kill")
        acts.append(msg)
    return acts


def _colab_run(binp: str, args: list[str]) -> bool:
    import subprocess

    try:
        subprocess.run([binp] + args, timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def _colab_session_names() -> list[str]:
    try:
        f = Path.home() / ".config/colab-cli/sessions.json"
        data = json.loads(f.read_text() or "{}")
        if isinstance(data, dict) and isinstance(data.get("sessions"), (list, dict)):
            data = data["sessions"]
        if isinstance(data, dict):
            return [str(k) for k in data]
        return [str(i.get("name") or i.get("session")) for i in data if isinstance(i, dict) and (i.get("name") or i.get("session"))]
    except Exception:
        return []


def check_colab_budget() -> list[str]:
    from . import budgets as bg

    acts: list[str] = []
    binp = bg.colab_bin()
    if not binp:
        return acts
    meta = bg.colab_meta()
    prev = bg.last_snapshot()
    busy = bool(meta) or bool(prev and int(prev.get("active") or 0) > 0)
    snap = bg.colab_usage(max_age=120 if busy else bg.USAGE_EVERY_S)  # 2 min while busy, else 10 min
    now = time.time()
    changed = False
    for name, m in list(meta.items()):
        if now > float(m.get("deadline", now + 1)):
            _colab_run(binp, ["stop", "-s", name])
            meta.pop(name, None)
            changed = True
            msg = f"Colab session '{name}' passed its {m.get('max_h', '?')} h limit and was stopped"
            record_watchdog_event("critical", "colab_auto_stopped", msg, "colab stop")
            _budget_push("Colab session stopped", "A Colab runtime hit its time limit and was stopped.", "high", f"colab-stop-{name}")
            acts.append(msg)
    if changed:
        bg.set_colab_meta(meta)
    if snap and int(snap.get("active") or 0) > 0:
        names = [n for n in _colab_session_names() if n not in meta]
        unmanaged_n = len(names) if names else max(0, int(snap["active"]) - len(meta))
        limit_s = float(bg.get_settings()["colab_max_session_h"]) * 3600
        if unmanaged_n > 0:
            keys = names or ["*"]
            for k in keys:
                first = _COLAB_UNMANAGED_SEEN.setdefault(k, now)
                if now - first > limit_s:
                    _colab_run(binp, ["stop", "-s", k] if k != "*" else ["stop", "--all"])
                    _COLAB_UNMANAGED_SEEN.pop(k, None)
                    record_watchdog_event("warn", "colab_unmanaged_stopped",
                                          f"Colab session started outside labctl ran > {limit_s/3600:g} h and was stopped", "colab stop")
                    _budget_push("Colab session stopped", "A Colab runtime started outside the lab ran too long and was stopped.", "high", "colab-unmanaged")
                    acts.append("unmanaged colab stopped")
        else:
            _COLAB_UNMANAGED_SEEN.clear()
    else:
        _COLAB_UNMANAGED_SEEN.clear()
    bg.maybe_push_unused_budget()
    return acts


def run_budget_checks() -> None:
    for fn in (check_colab_budget, check_untracked_jobs):
        try:
            fn()
        except Exception:
            _log.exception("budget check %s failed", getattr(fn, "__name__", "?"))



async def watchdog_loop(stop_event: asyncio.Event) -> None:
    """Never dies: every step is isolated; failures are logged and the loop keeps going."""
    while not stop_event.is_set():
        interval = 10.0
        try:
            with db_session() as conn:
                mode_row = conn.execute(
                    "SELECT value_json FROM lab_settings WHERE key='resource_mode'"
                ).fetchone()
                mode = json.loads(mode_row["value_json"]) if mode_row else "research"
            interval = float(RESOURCE_MODES.get(mode, RESOURCE_MODES["research"])["watchdog_interval_s"])
        except Exception:
            mode = "research"
            _log.exception("watchdog: reading mode failed")
        for step in (
            run_watchdog_check,
            run_guardrail_checks,
            lambda: set_keep_awake(_lab_is_busy()),
            run_budget_checks,
            lambda: evaluate_watchers(on_trigger=_WATCHER_CALLBACK)
            if RESOURCE_MODES.get(mode, {}).get("allow_cloud_agents", True)
            else None,
            lambda: notify_finished_experiments(on_trigger=_WATCHER_CALLBACK)
            if RESOURCE_MODES.get(mode, {}).get("allow_cloud_agents", True)
            else _log.info("auto-notify skipped: resource mode %s disallows cloud agents", mode),
        ):
            try:
                await asyncio.to_thread(step)
            except asyncio.CancelledError:
                raise
            except BaseException:
                _log.exception("watchdog step failed")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=max(1.0, interval))
        except asyncio.TimeoutError:
            continue
    try:
        set_keep_awake(False)
    except Exception:
        pass
