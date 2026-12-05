from __future__ import annotations

import asyncio
import json
import re
import subprocess
import threading
import time
from typing import Any

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse

from ..config import HIDDEN_EVALS_DIR, RESOURCE_MODES
from ..db import db_session, sync_shared_state, utc_now
from ..schemas import CloudflareConfigReq, GitAnnotateReq, ResourceModeReq
from ..services.cli_bridge import discover_cli_tools
from ..services.controller import pause_experiment
from ..services.exporter import build_export_payload
from ..services.git_history import annotate_commit, get_commit_diff, get_git_history, rollback_commit
from ..services.hardware import get_active_run_logs, get_telemetry_snapshot, run_egpu_recover, run_egpu_unplug
from ..services.watchdog import run_watchdog_check

router = APIRouter()


@router.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "hidden_evals_dir": str(HIDDEN_EVALS_DIR),
        "cli_tools": discover_cli_tools(),
    }


@router.get("/api/system/restart-safety")
def restart_safety() -> dict[str, Any]:
    """Report whether the server can be restarted without interrupting active chats or experiments."""
    from .. import main as _main

    with _main.CHAT_JOBS_LOCK:
        active_chat_jobs = sum(1 for j in _main.CHAT_JOBS.values() if j.get("status") == "running")
    with db_session() as conn:
        running_experiments = conn.execute(
            "SELECT COUNT(*) AS cnt FROM experiments WHERE status = 'running'"
        ).fetchone()["cnt"]
    reasons: list[str] = []
    if active_chat_jobs:
        reasons.append(f"{active_chat_jobs} active chat job(s) running")
    if running_experiments:
        reasons.append(f"{running_experiments} experiment(s) running")
    return {
        "safe_to_restart": active_chat_jobs == 0 and running_experiments == 0,
        "active_chat_jobs": active_chat_jobs,
        "running_experiments": running_experiments,
        "reasons": reasons,
    }


def _collect_telemetry_payload() -> dict[str, Any]:
    snap = get_telemetry_snapshot()
    with db_session() as conn:
        mode_row = conn.execute("SELECT value_json FROM lab_settings WHERE key='resource_mode'").fetchone()
        mode = json.loads(mode_row["value_json"]) if mode_row else "research"
        running = [
            dict(r)
            for r in conn.execute(
                "SELECT id, title, status, started_at, metrics_json, log_path FROM experiments WHERE status IN ('running', 'paused') ORDER BY id DESC"
            ).fetchall()
        ]
        recent_completed = [
            dict(r)
            for r in conn.execute(
                "SELECT id, title, status, metrics_json, finished_at FROM experiments WHERE status='completed' ORDER BY id DESC LIMIT 10"
            ).fetchall()
        ]
        unresolved_alerts = [
            dict(r)
            for r in conn.execute(
                "SELECT id, severity, event_type, message, action_taken, created_at FROM watchdog_events WHERE resolved = 0 ORDER BY id DESC LIMIT 8"
            ).fetchall()
        ]
    snap["resource_mode"] = mode
    snap["active_experiments"] = running
    snap["recent_completed"] = recent_completed
    snap["unresolved_alerts"] = unresolved_alerts
    return snap


@router.get("/api/telemetry")
def telemetry() -> dict[str, Any]:
    return _collect_telemetry_payload()


@router.get("/api/telemetry/sse")
async def telemetry_sse(interval_ms: int = 350, once: bool = False) -> StreamingResponse:
    """Server-Sent Events stream for live hardware telemetry and active run logs, throttled to 250ms-500ms."""
    clamped_ms = max(250, min(500, int(interval_ms)))
    sleep_s = clamped_ms / 1000.0

    async def event_gen():
        from .. import main as _main

        while True:
            payload = _collect_telemetry_payload()
            active_exps = payload.get("active_experiments") or []
            active_logs = get_active_run_logs(active_exps)
            with _main.CHAT_JOBS_LOCK:
                active_chat_jobs = [
                    {
                        "job_id": j["job_id"],
                        "session_id": j["session_id"],
                        "agent": j["agent"],
                        "status": j["status"],
                        "last_action": j.get("last_action", ""),
                    }
                    for j in _main.CHAT_JOBS.values()
                    if j.get("status") == "running"
                ]
            batch = {
                **payload,
                "active_logs": active_logs,
                "active_chat_jobs": active_chat_jobs,
                "batch_interval_ms": clamped_ms,
            }
            yield f"event: telemetry\ndata: {json.dumps(batch)}\n\n"
            if once:
                break
            await asyncio.sleep(sleep_s)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.websocket("/ws/telemetry")
async def ws_telemetry(ws: WebSocket) -> None:
    await ws.accept()
    try:
        while True:
            data = _collect_telemetry_payload()
            await ws.send_json(data)
            mode = data.get("resource_mode", "research")
            interval = float(RESOURCE_MODES.get(mode, RESOURCE_MODES["research"])["telemetry_interval_s"])
            await asyncio.sleep(interval)
    except WebSocketDisconnect:
        return


# ---------- Resource Management & Hardware ----------

@router.get("/api/resource-mode")
def get_resource_mode() -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT value_json FROM lab_settings WHERE key='resource_mode'").fetchone()
        mode = json.loads(row["value_json"]) if row else "research"
    return {"mode": mode, "modes": RESOURCE_MODES}


@router.post("/api/resource-mode")
def set_resource_mode(req: ResourceModeReq) -> dict[str, Any]:
    if req.mode not in RESOURCE_MODES:
        raise HTTPException(status_code=400, detail=f"Invalid resource mode: {req.mode}")
    with db_session() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO lab_settings (key, value_json) VALUES ('resource_mode', ?)",
            (json.dumps(req.mode),),
        )
        if not RESOURCE_MODES[req.mode]["allow_egpu"]:
            running = conn.execute(
                "SELECT id FROM experiments WHERE status = 'running' AND use_egpu = 1"
            ).fetchall()
            for r in running:
                try:
                    pause_experiment(r["id"])
                except Exception:
                    pass
    sync_shared_state()
    return {"mode": req.mode, "config": RESOURCE_MODES[req.mode]}


@router.post("/api/hardware/egpu-recover")
def hardware_egpu_recover() -> dict[str, Any]:
    return run_egpu_recover()


@router.post("/api/hardware/egpu-unplug")
def hardware_egpu_unplug(force: bool = False) -> dict[str, Any]:
    return run_egpu_unplug(force=force)


# ---------- Development History (Git) ----------

@router.get("/api/git/history")
def api_git_history(limit: int = 25) -> list[dict[str, Any]]:
    return get_git_history(limit=limit)


@router.get("/api/git/diff/{commit_hash}")
def api_git_diff(commit_hash: str) -> dict[str, str]:
    return {"commit_hash": commit_hash, "diff": get_commit_diff(commit_hash)}


@router.post("/api/git/annotate")
def api_git_annotate(req: GitAnnotateReq) -> dict[str, Any]:
    return annotate_commit(req.commit_hash, req.reason, req.experiment_id, req.perf_delta)


@router.post("/api/git/rollback/{commit_hash}")
def api_git_rollback(commit_hash: str) -> dict[str, Any]:
    return rollback_commit(commit_hash)


# ---------- Watchdog ----------

@router.get("/api/watchdog")
def list_watchdog_events() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM watchdog_events ORDER BY id DESC LIMIT 50").fetchall()
    return [dict(r) for r in rows]


@router.post("/api/watchdog/check")
def trigger_watchdog_check() -> dict[str, Any]:
    return run_watchdog_check()


@router.post("/api/watchdog/resolve/{event_id}")
def resolve_watchdog_event(event_id: int) -> dict[str, Any]:
    with db_session() as conn:
        conn.execute("UPDATE watchdog_events SET resolved = 1 WHERE id = ?", (event_id,))
    return {"resolved": event_id}


# ---------- Portability & Mobile Access (Cloudflare Tunnel + Access) ----------

@router.get("/api/portability/export")
def export_research_bundle() -> dict[str, Any]:
    return build_export_payload(limit=None)


@router.post("/api/portability/import")
def import_research_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    imported = {"research_memory": 0, "experiments": 0}
    with db_session() as conn:
        for m in bundle.get("research_memory", []):
            tags_raw = m.get("tags_json")
            if tags_raw is None:
                tags_raw = json.dumps(m.get("tags", []))
            conn.execute(
                """
                INSERT INTO research_memory (category, title, summary, tags_json, status, evidence, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    m["category"],
                    m["title"],
                    m["summary"],
                    tags_raw,
                    m.get("status", "active"),
                    m.get("evidence", ""),
                    m.get("created_at", utc_now()),
                    utc_now(),
                ),
            )
            imported["research_memory"] += 1
        for e in bundle.get("experiments", []):
            args_raw = e.get("args_json")
            if args_raw is None:
                args_raw = json.dumps(e.get("args", []))
            spec_raw = e.get("spec_json")
            if spec_raw is None:
                spec_raw = json.dumps(e.get("spec", {}))
            metrics_raw = e.get("metrics_json")
            if metrics_raw is None:
                metrics_raw = json.dumps(e.get("metrics", {}))
            conn.execute(
                """
                INSERT INTO experiments
                (title, hypothesis, script_path, args_json, spec_json, spec_hash, benchmark_hash, locked, approved_by, status, priority, use_egpu, compute_budget_s, metrics_json, negative_result_notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    e["title"],
                    e.get("hypothesis", ""),
                    e.get("script_path", ""),
                    args_raw,
                    spec_raw,
                    e.get("spec_hash", ""),
                    e.get("benchmark_hash", ""),
                    e.get("locked", 0),
                    e.get("approved_by", ""),
                    e.get("status", "draft"),
                    e.get("priority", 5),
                    e.get("use_egpu", 1),
                    e.get("compute_budget_s", 300),
                    metrics_raw,
                    e.get("negative_result_notes", e.get("notes", "")),
                    e.get("created_at", utc_now()),
                ),
            )
            imported["experiments"] += 1
    sync_shared_state()
    return {"imported": imported}


_TUNNEL_LOCK = threading.Lock()
_TUNNEL_PROC: subprocess.Popen[str] | None = None
_TUNNEL_URL = ""
_TRYCF_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
_CF_INSTALL_CMD = (
    "curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb "
    "-o /tmp/cloudflared.deb && sudo dpkg -i /tmp/cloudflared.deb"
)


def _tunnel_running() -> bool:
    return _TUNNEL_PROC is not None and _TUNNEL_PROC.poll() is None


def _read_tunnel_output(proc: subprocess.Popen[str]) -> None:
    global _TUNNEL_URL
    if not proc.stdout:
        return
    for line in proc.stdout:
        m = _TRYCF_RE.search(line)
        if m:
            _TUNNEL_URL = m.group(0)


@router.get("/api/portability/cloudflare")
def get_cloudflare_config() -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT value_json FROM lab_settings WHERE key='cloudflare_tunnel'").fetchone()
        cfg = json.loads(row["value_json"]) if row else {"hostname": "", "access_aud": "", "enabled": False}
    tools = discover_cli_tools()
    running = _tunnel_running()
    return {
        "config": cfg,
        "cloudflared_installed": tools["cloudflared"]["installed"],
        "tunnel_command": "cloudflared tunnel --url http://127.0.0.1:8420",
        "install_command": _CF_INSTALL_CMD,
        "quick_tunnel_running": running,
        "quick_tunnel_url": _TUNNEL_URL if running else "",
    }


@router.post("/api/portability/cloudflare/quick-tunnel/start")
def start_quick_tunnel() -> dict[str, Any]:
    global _TUNNEL_PROC, _TUNNEL_URL
    tools = discover_cli_tools()
    cf = tools.get("cloudflared", {})
    if not cf.get("installed"):
        raise HTTPException(
            status_code=400,
            detail="cloudflared is not installed. Run the install command shown in System & PWA first.",
        )
    with _TUNNEL_LOCK:
        if _tunnel_running():
            return {"running": True, "url": _TUNNEL_URL}
        _TUNNEL_URL = ""
        _TUNNEL_PROC = subprocess.Popen(
            [cf["path"], "tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:8420"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        threading.Thread(target=_read_tunnel_output, args=(_TUNNEL_PROC,), daemon=True).start()

    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        if _TUNNEL_URL or not _tunnel_running():
            break
        time.sleep(0.25)
    return {"running": _tunnel_running(), "url": _TUNNEL_URL}


@router.post("/api/portability/cloudflare/quick-tunnel/stop")
def stop_quick_tunnel() -> dict[str, Any]:
    global _TUNNEL_PROC, _TUNNEL_URL
    with _TUNNEL_LOCK:
        if _TUNNEL_PROC is not None and _TUNNEL_PROC.poll() is None:
            _TUNNEL_PROC.terminate()
            try:
                _TUNNEL_PROC.wait(timeout=3)
            except subprocess.TimeoutExpired:
                _TUNNEL_PROC.kill()
        _TUNNEL_PROC = None
        _TUNNEL_URL = ""
    return {"running": False, "url": ""}


@router.post("/api/portability/cloudflare")
def save_cloudflare_config(req: CloudflareConfigReq) -> dict[str, Any]:
    cfg = req.model_dump()
    with db_session() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO lab_settings (key, value_json) VALUES ('cloudflare_tunnel', ?)",
            (json.dumps(cfg),),
        )
    return {"saved": True, "config": cfg}
