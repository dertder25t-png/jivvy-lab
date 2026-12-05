from __future__ import annotations

import asyncio
import json
import re
import subprocess
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import FRONTEND_DIST_DIR, HIDDEN_EVALS_DIR, RESOURCE_MODES
from .db import db_session, init_db, sync_shared_state, utc_now
from .services.brain_live import get_live_brain_runs
from .services.brain_smoke import probe_saved_brain, run_brain_smoke_test
from .services.cli_bridge import (
    build_builder_context,
    compact_plan_for_builder,
    discover_cli_tools,
    get_agent_model_options,
    invoke_cli_agent,
    invoke_cli_agent_stream,
)
from .services.controller import (
    approve_and_lock_experiment,
    cancel_experiment,
    pause_experiment,
    resume_experiment,
    start_experiment,
)
from .services.exporter import (
    build_brain_export_payload,
    build_export_payload,
    render_brain_csv,
    render_brain_markdown,
    render_brain_zip_bundle,
    render_experiments_csv,
    render_markdown_report,
    render_zip_bundle,
)
from .services.git_history import annotate_commit, get_commit_diff, get_git_history, get_working_diff, rollback_commit
from .services.hardware import get_telemetry_snapshot, run_egpu_recover, run_egpu_unplug
from .services.watchdog import evaluate_watchers, run_watchdog_check, set_watcher_callback, watchdog_loop


def _on_watcher_triggered(watcher: dict[str, Any], reason: str) -> bool:
    session_id = str(watcher.get("session_id") or "default")
    agent = str(watcher.get("agent") or "agy")
    with CHAT_JOBS_LOCK:
        already_running = any(j["status"] == "running" and j["session_id"] == session_id for j in CHAT_JOBS.values())
    if already_running:
        wid = watcher.get("id")
        with PENDING_WATCHERS_LOCK:
            already_queued = any(w.get("id") == wid for w, _ in PENDING_MANUAL_WATCHERS)
            if not already_queued:
                PENDING_MANUAL_WATCHERS.append((watcher, reason))
        return False
    trigger_prompt = f"[WATCHER: {watcher.get('name')}]\n{reason}\n\nINSTRUCTION:\n{watcher.get('prompt')}"
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
            VALUES (?, 'user', ?, ?, 'none', ?)
            """,
            (
                session_id,
                f"[Watcher · {watcher.get('name')}] {reason[:300]}",
                json.dumps({"watcher_id": watcher.get("id"), "watcher_name": watcher.get("name")}),
                utc_now(),
            ),
        )
    conv_id = _get_session_conversation_id(session_id, agent)
    _launch_chat_stream_job(
        session_id=session_id,
        target_agent=agent,
        builder_agent="claude" if agent != "claude" else "agy",
        role=f"Watcher ({watcher.get('name')})",
        prompt=trigger_prompt,
        model=None,
        builder_model=None,
        permission_mode=str(watcher.get("permission_mode") or "auto"),
        include_context=True,
        request_plan=False,
        workflow_preset="chat",
        conversation_id=conv_id,
    )
    return True


PENDING_MANUAL_WATCHERS: list[tuple[dict[str, Any], str]] = []
PENDING_WATCHERS_LOCK = threading.Lock()


def _drain_pending_watchers_for_session(session_id: str) -> None:
    """Retry any queued manual or deferred automatic watcher alerts once a chat job finishes."""
    while True:
        next_item: tuple[dict[str, Any], str] | None = None
        with PENDING_WATCHERS_LOCK:
            for idx, (w, _reason) in enumerate(PENDING_MANUAL_WATCHERS):
                if str(w.get("session_id") or "default") == session_id:
                    next_item = PENDING_MANUAL_WATCHERS.pop(idx)
                    break
        if next_item is None:
            break
        w, reason = next_item
        if not _on_watcher_triggered(w, reason):
            with PENDING_WATCHERS_LOCK:
                PENDING_MANUAL_WATCHERS.insert(0, (w, reason))
            return
        # One job was launched for this session; remaining watchers will drain when it finishes.
        return
    evaluate_watchers(on_trigger=_on_watcher_triggered)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    set_watcher_callback(_on_watcher_triggered)
    stop_event = asyncio.Event()
    task = asyncio.create_task(watchdog_loop(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        task.cancel()


app = FastAPI(
    title="Jivvy AI Research Lab",
    version="0.1.0",
    lifespan=lifespan,
    telemetry={"tracing": False, "logs": False, "metering": False},
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- Pydantic Models ----------

class ResourceModeReq(BaseModel):
    mode: str


class ExperimentCreateReq(BaseModel):
    title: str
    hypothesis: str = ""
    script_path: str = "experiments/baseline_benchmark.py"
    args: list[str] = Field(default_factory=list)
    spec: dict[str, Any] = Field(default_factory=dict)
    priority: int = 5
    use_egpu: bool = True
    compute_budget_s: int = 300


class ExperimentApproveReq(BaseModel):
    approved_by: str = "researcher"


class ExperimentNotesReq(BaseModel):
    negative_result_notes: str


class MemoryCreateReq(BaseModel):
    category: str  # paper|discovery|idea|failed_approach|hypothesis|next_step
    title: str
    summary: str
    tags: list[str] = Field(default_factory=list)
    status: str = "active"
    evidence: str = ""


class MemoryUpdateReq(BaseModel):
    status: str | None = None
    summary: str | None = None
    evidence: str | None = None


class ChatSendReq(BaseModel):
    content: str
    session_id: str = "default"
    request_plan: bool = False
    agent: str = "agy"
    builder_agent: str = "claude"
    permission_mode: str | None = None
    include_context: bool = True
    include_history: bool = True
    model: str | None = None
    builder_model: str | None = None
    workflow_preset: str | None = None
    attachments: list[dict[str, str]] | None = None
    conversation_id: str | None = None
    reset_conversation: bool = False


class ChatDelegateReq(BaseModel):
    builder_model: str | None = None
    planner_model: str | None = None
    audit_mode: str = "smart"  # smart | always | skip
    effort: str | None = None  # low | medium | high


class AgentConfigUpdateReq(BaseModel):
    enabled: bool | None = None
    permission_mode: str | None = None
    token_budget_daily: int | None = None
    model_name: str | None = None


class AgentInvokeReq(BaseModel):
    agent: str
    role: str
    prompt: str
    include_context: bool = True
    conversation_id: str | None = None
    model: str | None = None


class ChatSteerReq(BaseModel):
    message: str
    mode: str = "interrupt"  # interrupt | followup


class BrainSmokeTestReq(BaseModel):
    title: str = "TinyDecisionTransformer Smoke Test"
    epochs: int = 18
    d_model: int = 32
    seed: int = 42


class BrainProbeReq(BaseModel):
    tokens: list[str]


class GitAnnotateReq(BaseModel):
    commit_hash: str
    reason: str
    experiment_id: int | None = None
    perf_delta: dict[str, Any] = Field(default_factory=dict)


class CloudflareConfigReq(BaseModel):
    hostname: str = ""
    access_aud: str = ""
    enabled: bool = False


# ---------- Health & Telemetry ----------

@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "hidden_evals_dir": str(HIDDEN_EVALS_DIR),
        "cli_tools": discover_cli_tools(),
    }


@app.get("/api/system/restart-safety")
def restart_safety() -> dict[str, Any]:
    """Report whether the server can be restarted without interrupting active chats or experiments."""
    with CHAT_JOBS_LOCK:
        active_chat_jobs = sum(1 for j in CHAT_JOBS.values() if j.get("status") == "running")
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


@app.get("/api/telemetry")
def telemetry() -> dict[str, Any]:
    snap = get_telemetry_snapshot()
    with db_session() as conn:
        mode_row = conn.execute("SELECT value_json FROM lab_settings WHERE key='resource_mode'").fetchone()
        mode = json.loads(mode_row["value_json"]) if mode_row else "research"
        running = [
            dict(r)
            for r in conn.execute(
                "SELECT id, title, status, started_at, metrics_json FROM experiments WHERE status IN ('running', 'paused') ORDER BY id DESC"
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


@app.websocket("/ws/telemetry")
async def ws_telemetry(ws: WebSocket) -> None:
    await ws.accept()
    try:
        while True:
            data = telemetry()
            await ws.send_json(data)
            mode = data.get("resource_mode", "research")
            interval = float(RESOURCE_MODES.get(mode, RESOURCE_MODES["research"])["telemetry_interval_s"])
            await asyncio.sleep(interval)
    except WebSocketDisconnect:
        return


# ---------- Resource Management & Hardware ----------

@app.get("/api/resource-mode")
def get_resource_mode() -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT value_json FROM lab_settings WHERE key='resource_mode'").fetchone()
        mode = json.loads(row["value_json"]) if row else "research"
    return {"mode": mode, "modes": RESOURCE_MODES}


@app.post("/api/resource-mode")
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


@app.post("/api/hardware/egpu-recover")
def hardware_egpu_recover() -> dict[str, Any]:
    return run_egpu_recover()


@app.post("/api/hardware/egpu-unplug")
def hardware_egpu_unplug(force: bool = False) -> dict[str, Any]:
    return run_egpu_unplug(force=force)


# ---------- Experiments & Python Controller ----------

@app.get("/api/experiments")
def list_experiments() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM experiments ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]


@app.post("/api/experiments")
def create_experiment(req: ExperimentCreateReq) -> dict[str, Any]:
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO experiments
            (title, hypothesis, script_path, args_json, spec_json, priority, use_egpu, compute_budget_s, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                req.title,
                req.hypothesis,
                req.script_path,
                json.dumps(req.args),
                json.dumps(req.spec),
                req.priority,
                1 if req.use_egpu else 0,
                req.compute_budget_s,
                utc_now(),
            ),
        )
        exp_id = cur.lastrowid
        row = conn.execute("SELECT * FROM experiments WHERE id = ?", (exp_id,)).fetchone()
    sync_shared_state()
    return dict(row)


@app.post("/api/experiments/{exp_id}/approve")
def approve_experiment(exp_id: int, req: ExperimentApproveReq) -> dict[str, Any]:
    try:
        return approve_and_lock_experiment(exp_id, req.approved_by)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/experiments/{exp_id}/start")
def api_start_experiment(exp_id: int) -> dict[str, Any]:
    try:
        return start_experiment(exp_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/experiments/{exp_id}/pause")
def api_pause_experiment(exp_id: int) -> dict[str, Any]:
    try:
        return pause_experiment(exp_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/experiments/{exp_id}/resume")
def api_resume_experiment(exp_id: int) -> dict[str, Any]:
    try:
        return resume_experiment(exp_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/experiments/{exp_id}/cancel")
def api_cancel_experiment(exp_id: int) -> dict[str, Any]:
    return cancel_experiment(exp_id)


@app.post("/api/experiments/{exp_id}/notes")
def update_experiment_notes(exp_id: int, req: ExperimentNotesReq) -> dict[str, Any]:
    with db_session() as conn:
        conn.execute(
            "UPDATE experiments SET negative_result_notes = ? WHERE id = ?",
            (req.negative_result_notes, exp_id),
        )
    return {"id": exp_id, "saved": True}


@app.get("/api/experiments/{exp_id}/logs")
def get_experiment_logs(exp_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT log_path FROM experiments WHERE id = ?", (exp_id,)).fetchone()
    if not row or not row["log_path"]:
        return {"log": ""}
    p = Path(row["log_path"])
    return {"log": p.read_text(errors="replace")[-16000:] if p.exists() else ""}


# ---------- Research Memory ----------

@app.get("/api/memory")
def list_memory(category: str | None = None, q: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM research_memory WHERE 1=1"
    params: list[Any] = []
    if category:
        sql += " AND category = ?"
        params.append(category)
    if q:
        sql += " AND (title LIKE ? OR summary LIKE ? OR evidence LIKE ?)"
        like = f"%{q}%"
        params.extend([like, like, like])
    sql += " ORDER BY id DESC"
    with db_session() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/memory")
def create_memory(req: MemoryCreateReq) -> dict[str, Any]:
    now = utc_now()
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO research_memory (category, title, summary, tags_json, status, evidence, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (req.category, req.title, req.summary, json.dumps(req.tags), req.status, req.evidence, now, now),
        )
        row = conn.execute("SELECT * FROM research_memory WHERE id = ?", (cur.lastrowid,)).fetchone()
    sync_shared_state()
    return dict(row)


@app.patch("/api/memory/{mem_id}")
def update_memory(mem_id: int, req: MemoryUpdateReq) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM research_memory WHERE id = ?", (mem_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Memory item not found")
        conn.execute(
            """
            UPDATE research_memory
            SET status = COALESCE(?, status),
                summary = COALESCE(?, summary),
                evidence = COALESCE(?, evidence),
                updated_at = ?
            WHERE id = ?
            """,
            (req.status, req.summary, req.evidence, utc_now(), mem_id),
        )
        updated = conn.execute("SELECT * FROM research_memory WHERE id = ?", (mem_id,)).fetchone()
    sync_shared_state()
    return dict(updated)


@app.delete("/api/memory/{mem_id}")
def delete_memory(mem_id: int) -> dict[str, Any]:
    with db_session() as conn:
        conn.execute("DELETE FROM research_memory WHERE id = ?", (mem_id,))
    sync_shared_state()
    return {"deleted": mem_id}


# ---------- Research Chat & Gemini -> Claude Delegation ----------

@app.get("/api/chat/sessions")
def list_chat_sessions() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT
                s.session_id,
                COUNT(*) AS message_count,
                MAX(s.created_at) AS last_at,
                (
                    SELECT content FROM chat_messages u
                    WHERE u.session_id = s.session_id AND u.sender = 'user'
                    ORDER BY u.id ASC LIMIT 1
                ) AS first_user_message,
                (
                    SELECT sender FROM chat_messages l
                    WHERE l.session_id = s.session_id
                    ORDER BY l.id DESC LIMIT 1
                ) AS last_sender
            FROM chat_messages s
            GROUP BY s.session_id
            ORDER BY last_at DESC
            """
        ).fetchall()
    result: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        raw_preview = (item.pop("first_user_message", None) or "").strip().replace("\n", " ")
        item["preview"] = raw_preview[:80]
        result.append(item)
    return result


@app.get("/api/chat")
def list_chat(session_id: str = "default") -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT * FROM (
                SELECT * FROM chat_messages WHERE session_id = ? ORDER BY id DESC LIMIT 200
            ) ORDER BY id ASC
            """,
            (session_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def _get_session_conversation_id(session_id: str, agent: str) -> str | None:
    """Return the latest CLI conversation_id for (session_id, agent) so follow-ups resume seamlessly."""
    with db_session() as conn:
        rows = conn.execute(
            "SELECT plan_json FROM chat_messages WHERE session_id = ? AND sender = ? ORDER BY id DESC LIMIT 10",
            (session_id, agent),
        ).fetchall()
    for r in rows:
        try:
            meta = json.loads(r["plan_json"] or "{}")
            cid = str(meta.get("conversation_id") or "").strip()
            if cid:
                return cid
        except Exception:
            continue
    return None


@app.delete("/api/chat")
def clear_chat(session_id: str = "default") -> dict[str, Any]:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM chat_messages WHERE session_id = ?", (session_id,))
    return {"cleared": cur.rowcount, "session_id": session_id}


CHAT_JOBS: dict[str, dict[str, Any]] = {}
CHAT_JOBS_LOCK = threading.Lock()


def _build_chat_history_block(session_id: str, limit: int = 8) -> str:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT sender, content FROM chat_messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, limit),
        ).fetchall()
    if not rows:
        return ""
    lines: list[str] = []
    total = 0
    for r in reversed(rows):
        snippet = (r["content"] or "").strip().replace("\n", " ")[:450]
        entry = f"- [{r['sender']}]: {snippet}"
        if total + len(entry) > 3500:
            break
        lines.append(entry)
        total += len(entry)
    return "RECENT_CHAT_HISTORY:\n" + "\n".join(lines) if lines else ""


WORKFLOW_PRESET_CONFIG: dict[str, tuple[str, str]] = {
    "chat": ("Lead Researcher", ""),
    "research": (
        "Lead Researcher",
        "Investigate the research question thoroughly using available lab state and codebase evidence. Summarize findings clearly with tables or citations where helpful.\n\n",
    ),
    "build": (
        "Implementation Engineer",
        "Produce a concise, actionable implementation plan for the following request. Include target files, exact changes, and verification steps.\n\n",
    ),
    "experiment": (
        "Experiment Designer",
        "Design a rigorous, reproducible experiment plan with hypothesis, parameters, metrics, and resource/VRAM considerations.\n\n",
    ),
    "debate": (
        "Multi-Agent Critic",
        "Analyze the proposal critically: present strongest arguments for, strongest counter-arguments/risks, and a concrete recommendation for handoff.\n\n",
    ),
    "autonomous": (
        "Autonomous Research Coordinator",
        "Break down the objective into sequential milestones, identify what can run safely now vs what requires human approval, and propose the execution plan.\n\n",
    ),
    "audit": (
        "Implementation & Integrity Auditor",
        "Audit the target code, recent changes, or experiment results for correctness, research integrity, regressions, and edge cases.\n\n",
    ),
}


def _prepare_chat_prompt(req: ChatSendReq, history_block: str) -> tuple[str, str, str, str]:
    preset = (req.workflow_preset or "").lower().strip()
    if preset in WORKFLOW_PRESET_CONFIG:
        role, prefix = WORKFLOW_PRESET_CONFIG[preset]
    else:
        role = "Strict Experiment Planner" if req.request_plan else "Lead Researcher"
        prefix = (
            "Produce a concise, actionable implementation plan for the following research request. "
            "Include target files, exact changes, and verification steps.\n\n"
            if req.request_plan
            else ""
        )

    prompt = req.content
    if req.attachments:
        att_blocks: list[str] = []
        for att in req.attachments[:5]:
            name = str(att.get("name") or "attachment")[:120]
            body = str(att.get("content") or "")[:6000]
            if body:
                att_blocks.append(f"[Attachment: {name}]\n```\n{body}\n```")
        if att_blocks:
            prompt = f"{prompt}\n\n" + "\n\n".join(att_blocks)

    if history_block:
        prompt = f"{history_block}\n\nUSER MESSAGE:\n{prompt}"
    if prefix:
        prompt = f"{prefix}{prompt}"

    target_agent = req.agent if req.agent in ("agy", "claude", "gemini") else "agy"
    builder_agent = (
        req.builder_agent
        if req.builder_agent in ("agy", "claude", "gemini")
        else ("claude" if target_agent != "claude" else "agy")
    )
    return role, prompt, target_agent, builder_agent


def _summarize_job_action(evt: dict[str, Any]) -> str | None:
    etype = evt.get("type")
    if etype == "phase" and evt.get("text"):
        return str(evt["text"])[:120]
    if etype == "tool_use":
        name = str(evt.get("name") or "tool")
        detail = str(evt.get("detail") or "")
        return f"Tool: {name}" + (f" ({detail[:60]})" if detail else "")
    if etype == "tool_result":
        return f"Result: {evt.get('name') or 'tool'}"
    if etype == "thinking":
        return "Thinking..."
    if etype == "text_delta":
        return "Writing response..."
    if etype == "error" and evt.get("text"):
        return f"Error: {str(evt['text'])[:80]}"
    return None


def _push_job_event(job_id: str, evt: dict[str, Any]) -> None:
    now = time.monotonic()
    with CHAT_JOBS_LOCK:
        job = CHAT_JOBS.get(job_id)
        if not job:
            return
        if evt.get("type") != "heartbeat":
            job["last_activity_at"] = now
        if evt.get("conversation_id") and not job.get("conversation_id"):
            job["conversation_id"] = str(evt["conversation_id"])
        summary = _summarize_job_action(evt)
        if summary:
            job["last_action"] = summary
        job["events"].append({"seq": len(job["events"]), "ts": round(now - job["started_at"], 2), **evt})


@app.post("/api/chat/send")
def send_chat(req: ChatSendReq) -> dict[str, Any]:
    history_block = _build_chat_history_block(req.session_id) if req.include_history else ""
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
            VALUES (?, 'user', ?, '{}', 'none', ?)
            """,
            (req.session_id, req.content, utc_now()),
        )

    role, prompt, target_agent, builder_agent = _prepare_chat_prompt(req, history_block)
    conv_id = None if req.reset_conversation else (
        req.conversation_id or (_get_session_conversation_id(req.session_id, target_agent) if req.include_history else None)
    )
    meta: dict[str, Any] = {
        "builder_agent": builder_agent,
        "planner_agent": target_agent,
        "model": req.model or "",
        "builder_model": req.builder_model or "",
    }
    try:
        res = invoke_cli_agent(
            target_agent,
            role,
            prompt,
            include_context=req.include_context,
            permission_mode=req.permission_mode,
            model_override=req.model,
            conversation_id=conv_id,
        )
        reply_text = res["output"]
        plan_status = "proposed" if req.request_plan and res["status"] == "success" else "none"
        meta.update({
            "source_run_id": res["run_id"],
            "model": res.get("model", ""),
            "duration_ms": res.get("duration_ms", 0),
            "tokens_in": res.get("tokens_in", 0),
            "tokens_out": res.get("tokens_out", 0),
            "conversation_id": res.get("conversation_id") or conv_id or "",
        })
        if plan_status == "proposed":
            meta["plan_text"] = reply_text
    except Exception as exc:
        reply_text = f"[{target_agent.upper()} CLI unavailable/blocked: {exc}]"
        plan_status = "none"

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (req.session_id, target_agent, reply_text, json.dumps(meta), plan_status, utc_now()),
        )
        msg_row = conn.execute("SELECT * FROM chat_messages WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(msg_row)


def _launch_chat_stream_job(
    *,
    session_id: str,
    target_agent: str,
    builder_agent: str,
    role: str,
    prompt: str,
    model: str | None,
    builder_model: str | None,
    permission_mode: str | None,
    include_context: bool,
    request_plan: bool,
    workflow_preset: str,
    conversation_id: str | None = None,
) -> str:
    job_id = uuid.uuid4().hex[:12]
    cancel_evt = threading.Event()
    now = time.monotonic()
    with CHAT_JOBS_LOCK:
        CHAT_JOBS[job_id] = {
            "job_id": job_id,
            "session_id": session_id,
            "agent": target_agent,
            "builder_agent": builder_agent,
            "model": model or "",
            "builder_model": builder_model or "",
            "permission_mode": permission_mode or "",
            "workflow_preset": workflow_preset or "chat",
            "request_plan": bool(request_plan),
            "role": role,
            "status": "running",
            "started_at": now,
            "last_activity_at": now,
            "last_action": f"Starting {target_agent.upper()}...",
            "conversation_id": conversation_id or "",
            "queued_messages": [],
            "events": [],
            "cancel_event": cancel_evt,
            "message": None,
            "error": None,
        }

    def worker() -> None:
        current_prompt = prompt
        current_conv = conversation_id or ""
        current_role = role
        is_first = True

        while True:
            _push_job_event(job_id, {
                "type": "phase",
                "agent": target_agent,
                "model": model or "default",
                "text": (
                    f"Starting {target_agent.upper()} ({current_role})..."
                    if is_first
                    else f"Follow-up to {target_agent.upper()}..."
                ),
            })
            meta: dict[str, Any] = {
                "builder_agent": builder_agent,
                "planner_agent": target_agent,
                "model": model or "",
                "builder_model": builder_model or "",
                "role": current_role,
                "workflow_preset": workflow_preset,
            }
            res_status = "error"
            try:
                res = invoke_cli_agent_stream(
                    target_agent,
                    current_role,
                    current_prompt,
                    include_context=include_context,
                    permission_mode=permission_mode,
                    model_override=model,
                    on_event=lambda e: _push_job_event(job_id, e),
                    cancel_event=cancel_evt,
                    conversation_id=current_conv or None,
                )
                if (
                    current_conv
                    and res["status"] == "error"
                    and not cancel_evt.is_set()
                    and any(k in (res.get("output") or "").lower() for k in ("conversation", "session", "not found", "invalid"))
                ):
                    _push_job_event(job_id, {"type": "log", "text": "Previous CLI session expired; starting fresh context..."})
                    current_conv = ""
                    res = invoke_cli_agent_stream(
                        target_agent,
                        current_role,
                        current_prompt,
                        include_context=True,
                        permission_mode=permission_mode,
                        model_override=model,
                        on_event=lambda e: _push_job_event(job_id, e),
                        cancel_event=cancel_evt,
                        conversation_id=None,
                    )
                res_status = res["status"]
                if res.get("conversation_id"):
                    current_conv = str(res["conversation_id"])
                reply_text = res["output"]
                plan_status = "proposed" if request_plan and res_status == "success" else "none"
                meta.update({
                    "source_run_id": res["run_id"],
                    "model": res.get("model", ""),
                    "duration_ms": res.get("duration_ms", 0),
                    "tokens_in": res.get("tokens_in", 0),
                    "tokens_out": res.get("tokens_out", 0),
                    "trace": res.get("trace", []),
                    "run_status": res_status,
                    "conversation_id": current_conv,
                })
                if plan_status == "proposed":
                    meta["plan_text"] = reply_text
            except Exception as exc:
                reply_text = f"[{target_agent.upper()} CLI unavailable/blocked: {exc}]"
                plan_status = "none"
                _push_job_event(job_id, {"type": "error", "text": str(exc)})

            with db_session() as conn:
                cur2 = conn.execute(
                    """
                    INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (session_id, target_agent, reply_text, json.dumps(meta), plan_status, utc_now()),
                )
                msg_row = dict(conn.execute("SELECT * FROM chat_messages WHERE id = ?", (cur2.lastrowid,)).fetchone())

            next_msg: str | None = None
            if not cancel_evt.is_set():
                with CHAT_JOBS_LOCK:
                    j = CHAT_JOBS.get(job_id)
                    if j and j["queued_messages"]:
                        next_msg = str(j["queued_messages"].pop(0))
                        j["conversation_id"] = current_conv
            if next_msg:
                with db_session() as conn:
                    conn.execute(
                        """
                        INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
                        VALUES (?, 'user', ?, ?, 'none', ?)
                        """,
                        (session_id, next_msg, json.dumps({"direct_agent": target_agent}), utc_now()),
                    )
                current_prompt = (
                    next_msg
                    if current_conv
                    else f"Previous response:\n{reply_text[:1500]}\n\nDirect follow-up from user:\n{next_msg}"
                )
                is_first = False
                continue

            final_job_status = "cancelled" if res_status == "cancelled" or cancel_evt.is_set() else "done"
            with CHAT_JOBS_LOCK:
                if job_id in CHAT_JOBS:
                    CHAT_JOBS[job_id]["status"] = final_job_status
                    CHAT_JOBS[job_id]["message"] = msg_row
                    CHAT_JOBS[job_id]["conversation_id"] = current_conv
            _push_job_event(job_id, {"type": "done", "status": final_job_status, "message": msg_row})
            if final_job_status != "cancelled":
                _drain_pending_watchers_for_session(session_id)
            break

    threading.Thread(target=worker, daemon=True).start()
    return job_id


@app.post("/api/chat/send-async")
def send_chat_async(req: ChatSendReq) -> dict[str, Any]:
    history_block = _build_chat_history_block(req.session_id) if req.include_history else ""
    user_meta = {
        "workflow_preset": req.workflow_preset or "",
        "attachments": [
            {"name": str(a.get("name") or "file")[:120], "size": len(str(a.get("content") or ""))}
            for a in (req.attachments or [])[:5]
        ],
    }
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
            VALUES (?, 'user', ?, ?, 'none', ?)
            """,
            (req.session_id, req.content, json.dumps(user_meta), utc_now()),
        )
        user_msg = dict(conn.execute("SELECT * FROM chat_messages WHERE id = ?", (cur.lastrowid,)).fetchone())

    role, prompt, target_agent, builder_agent = _prepare_chat_prompt(req, history_block)
    conv_id = None if req.reset_conversation else (
        req.conversation_id or (_get_session_conversation_id(req.session_id, target_agent) if req.include_history else None)
    )
    job_id = _launch_chat_stream_job(
        session_id=req.session_id,
        target_agent=target_agent,
        builder_agent=builder_agent,
        role=role,
        prompt=prompt,
        model=req.model,
        builder_model=req.builder_model,
        permission_mode=req.permission_mode,
        include_context=req.include_context,
        request_plan=req.request_plan,
        workflow_preset=req.workflow_preset or "",
        conversation_id=conv_id,
    )
    return {"job_id": job_id, "user_message": user_msg}


@app.post("/api/chat/delegate-async/{msg_id}")
def delegate_plan_async(msg_id: int, req: ChatDelegateReq | None = None) -> dict[str, Any]:
    """Approve proposed plan and stream builder + auditor execution asynchronously."""
    with db_session() as conn:
        row = conn.execute("SELECT * FROM chat_messages WHERE id = ?", (msg_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Message not found")
        msg = dict(row)
        conn.execute("UPDATE chat_messages SET plan_status = 'delegated' WHERE id = ?", (msg_id,))

    try:
        pmeta = json.loads(msg.get("plan_json") or "{}")
    except Exception:
        pmeta = {}
    planner_agent = pmeta.get("planner_agent") or msg.get("sender") or "agy"
    builder_agent = pmeta.get("builder_agent") or ("agy" if planner_agent == "claude" else "claude")
    builder_model = (req.builder_model if req and req.builder_model is not None else pmeta.get("builder_model")) or None
    planner_model = (req.planner_model if req and req.planner_model is not None else pmeta.get("model")) or None
    audit_mode = (req.audit_mode if req else "smart") or "smart"
    effort = req.effort if req else None

    FAST_AUDITOR_MODELS: dict[str, str] = {
        "claude": "haiku",
        "agy": "gemini-4-hydrogen-low",
        "gemini": "gemini-2.5-flash",
    }

    job_id = uuid.uuid4().hex[:12]
    cancel_evt = threading.Event()
    now = time.monotonic()
    with CHAT_JOBS_LOCK:
        CHAT_JOBS[job_id] = {
            "job_id": job_id,
            "session_id": msg["session_id"],
            "agent": builder_agent,
            "builder_agent": builder_agent,
            "model": builder_model or "",
            "builder_model": builder_model or "",
            "permission_mode": "acceptEdits",
            "role": "Implementation Engineer",
            "status": "running",
            "started_at": now,
            "last_activity_at": now,
            "last_action": f"Building plan with {builder_agent.upper()}...",
            "conversation_id": "",
            "queued_messages": [],
            "events": [],
            "cancel_event": cancel_evt,
            "message": None,
            "error": None,
        }

    def worker() -> None:
        compact_plan = compact_plan_for_builder(msg["content"])
        builder_ctx = build_builder_context(msg["content"])
        plan_prompt = f"{builder_ctx}\n\nAPPROVED_PLAN:\n{compact_plan}\n\nImplement the approved plan faithfully and minimally."
        _push_job_event(job_id, {
            "type": "phase",
            "agent": builder_agent,
            "model": builder_model or "default",
            "text": f"Phase 1/2: {builder_agent.upper()} building plan...",
        })
        build_meta: dict[str, Any] = {"role": "Implementation Engineer"}
        try:
            build_res = invoke_cli_agent_stream(
                builder_agent,
                "Implementation Engineer",
                plan_prompt,
                include_context=False,
                permission_mode="acceptEdits",
                model_override=builder_model,
                on_event=lambda e: _push_job_event(job_id, e),
                cancel_event=cancel_evt,
                effort=effort,
            )
            build_out = build_res["output"]
            final_status = "implemented" if build_res["status"] == "success" else "proposed"
            build_meta.update({
                "model": build_res.get("model", ""),
                "duration_ms": build_res.get("duration_ms", 0),
                "tokens_in": build_res.get("tokens_in", 0),
                "tokens_out": build_res.get("tokens_out", 0),
                "cache_read_tokens": build_res.get("cache_read_tokens", 0),
                "cache_creation_tokens": build_res.get("cache_creation_tokens", 0),
                "trace": build_res.get("trace", []),
            })
        except Exception as exc:
            build_out = f"[{builder_agent.upper()} CLI unavailable/blocked: {exc}]"
            final_status = "proposed"
            _push_job_event(job_id, {"type": "error", "text": str(exc)})

        with db_session() as conn:
            conn.execute("UPDATE chat_messages SET plan_status = ? WHERE id = ?", (final_status, msg_id))
            conn.execute(
                """
                INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
                VALUES (?, ?, ?, ?, 'none', ?)
                """,
                (msg["session_id"], builder_agent, build_out, json.dumps(build_meta), utc_now()),
            )

        if final_status == "implemented" and not cancel_evt.is_set():
            work_diff = get_working_diff(max_chars=3500)
            has_changes = bool(work_diff["patch"] or work_diff["status"])
            if audit_mode == "skip" or (audit_mode == "smart" and not has_changes):
                reason = "skipped by policy" if audit_mode == "skip" else "no uncommitted working-tree diff"
                _push_job_event(job_id, {
                    "type": "phase",
                    "agent": planner_agent,
                    "text": f"Phase 2/2: Deterministic check ({reason}) — 0 audit tokens.",
                })
                with db_session() as conn:
                    conn.execute("UPDATE chat_messages SET plan_status = 'audited' WHERE id = ?", (msg_id,))
            else:
                eff_audit_model = (
                    FAST_AUDITOR_MODELS.get(planner_agent, planner_model)
                    if audit_mode == "smart"
                    else planner_model
                )
                _push_job_event(job_id, {
                    "type": "phase",
                    "agent": planner_agent,
                    "model": eff_audit_model or "default",
                    "text": f"Phase 2/2: {planner_agent.upper()} auditing working diff...",
                })
                diff_text = work_diff["patch"] or work_diff["stat"] or get_commit_diff("HEAD")[:3500]
                try:
                    audit_res = invoke_cli_agent_stream(
                        planner_agent,
                        "Implementation Auditor",
                        f"Audit this implementation summary and working diff for bugs or regressions (be concise):\n\nBuilder ({builder_agent}) summary:\n{build_out[:900]}\n\nStatus:\n{work_diff['status']}\n\nDiff:\n{diff_text}",
                        include_context=False,
                        model_override=eff_audit_model,
                        on_event=lambda e: _push_job_event(job_id, e),
                        cancel_event=cancel_evt,
                        effort="low",
                    )
                    audit_out = audit_res["output"]
                    audit_meta = {
                        "role": "Implementation Auditor",
                        "model": audit_res.get("model", ""),
                        "duration_ms": audit_res.get("duration_ms", 0),
                        "tokens_in": audit_res.get("tokens_in", 0),
                        "tokens_out": audit_res.get("tokens_out", 0),
                        "cache_read_tokens": audit_res.get("cache_read_tokens", 0),
                        "trace": audit_res.get("trace", []),
                    }
                    with db_session() as conn:
                        conn.execute("UPDATE chat_messages SET plan_status = 'audited' WHERE id = ?", (msg_id,))
                        conn.execute(
                            """
                            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
                            VALUES (?, ?, ?, ?, 'none', ?)
                            """,
                            (msg["session_id"], planner_agent, f"[AUDIT]\n{audit_out}", json.dumps(audit_meta), utc_now()),
                        )
                except Exception as exc:
                    _push_job_event(job_id, {"type": "error", "text": f"Audit error: {exc}"})

        final_job_status = "cancelled" if cancel_evt.is_set() else "done"
        with CHAT_JOBS_LOCK:
            if job_id in CHAT_JOBS:
                CHAT_JOBS[job_id]["status"] = final_job_status
        _push_job_event(job_id, {"type": "done", "status": final_job_status})
        if final_job_status != "cancelled":
            _drain_pending_watchers_for_session(msg["session_id"])

    threading.Thread(target=worker, daemon=True).start()
    return {"job_id": job_id, "msg_id": msg_id}


@app.get("/api/chat/stream/{job_id}")
async def stream_chat_job(job_id: str) -> StreamingResponse:
    with CHAT_JOBS_LOCK:
        if job_id not in CHAT_JOBS:
            raise HTTPException(status_code=404, detail="Chat job not found")

    async def event_gen():
        idx = 0
        last_ping = time.monotonic()
        while True:
            with CHAT_JOBS_LOCK:
                job = CHAT_JOBS.get(job_id)
                if not job:
                    break
                events = job["events"][idx:]
                status = job["status"]
            for evt in events:
                idx += 1
                yield f"data: {json.dumps(evt)}\n\n"
                last_ping = time.monotonic()
            if status != "running" and not events:
                break
            if time.monotonic() - last_ping > 5.0:
                yield "event: ping\ndata: {}\n\n"
                last_ping = time.monotonic()
            await asyncio.sleep(0.15)

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@app.get("/api/chat/jobs/active")
def list_active_chat_jobs(session_id: str | None = None) -> list[dict[str, Any]]:
    now = time.monotonic()
    with CHAT_JOBS_LOCK:
        out: list[dict[str, Any]] = []
        for j in CHAT_JOBS.values():
            if j["status"] != "running" or (session_id is not None and j["session_id"] != session_id):
                continue
            last_act = float(j.get("last_activity_at") or j["started_at"])
            idle_s = round(max(0.0, now - last_act), 1)
            out.append({
                "job_id": j["job_id"],
                "session_id": j["session_id"],
                "agent": j["agent"],
                "model": j["model"],
                "role": j["role"],
                "status": j["status"],
                "elapsed_s": round(now - j["started_at"], 1),
                "idle_s": idle_s,
                "stalled": idle_s >= 45.0,
                "last_action": j.get("last_action") or "Running...",
                "event_count": len(j.get("events") or []),
                "conversation_id": j.get("conversation_id") or "",
                "queued_count": len(j.get("queued_messages") or []),
            })
        return out


@app.post("/api/chat/jobs/{job_id}/message")
def steer_chat_job(job_id: str, req: ChatSteerReq) -> dict[str, Any]:
    """Send a direct message to a running/recent agent job (interrupt & redirect, or queue follow-up)."""
    msg_text = req.message.strip()
    if not msg_text:
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    with CHAT_JOBS_LOCK:
        job = CHAT_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Chat job not found")
        is_running = job["status"] == "running"
        if is_running and req.mode == "followup":
            job.setdefault("queued_messages", []).append(msg_text)
            qlen = len(job["queued_messages"])
            agent_name = str(job["agent"])
        else:
            if is_running:
                job["cancel_event"].set()
            session_id = str(job["session_id"])
            agent_name = str(job["agent"])
            builder_agent = str(job.get("builder_agent") or "claude")
            model = str(job.get("model") or "") or None
            builder_model = str(job.get("builder_model") or "") or None
            perm = str(job.get("permission_mode") or "") or None
            wf_preset = str(job.get("workflow_preset") or "chat")
            req_plan = bool(job.get("request_plan", False))
            role = str(job.get("role") or "Direct Chat")
            conv_id = str(job.get("conversation_id") or "") or None
            recent_txt = "".join(
                str(e.get("text") or "")
                for e in job.get("events", [])
                if e.get("type") == "text_delta"
            )[-1000:]

    if is_running and req.mode != "followup":
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            with CHAT_JOBS_LOCK:
                j = CHAT_JOBS.get(job_id)
                if not j or j.get("status") != "running":
                    break
            time.sleep(0.05)

    if is_running and req.mode == "followup":
        _push_job_event(job_id, {
            "type": "phase",
            "agent": agent_name,
            "text": f"Queued direct follow-up ({qlen}): {msg_text[:80]}",
        })
        return {"job_id": job_id, "queued": True, "new_job_id": None}

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
            VALUES (?, 'user', ?, ?, 'none', ?)
            """,
            (session_id, msg_text, json.dumps({"direct_agent": agent_name, "steered_from_job": job_id}), utc_now()),
        )
        user_msg = dict(conn.execute("SELECT * FROM chat_messages WHERE id = ?", (cur.lastrowid,)).fetchone())

    steer_prompt = (
        msg_text
        if conv_id
        else (
            f"The user interrupted your previous run to send a direct message.\n"
            + (f"Partial output so far:\n{recent_txt}\n\n" if recent_txt else "")
            + f"Direct message from user:\n{msg_text}"
        )
    )
    new_job_id = _launch_chat_stream_job(
        session_id=session_id,
        target_agent=agent_name,
        builder_agent=builder_agent,
        role=role,
        prompt=steer_prompt,
        model=model,
        builder_model=builder_model,
        permission_mode=perm,
        include_context=True,
        request_plan=req_plan,
        workflow_preset=wf_preset,
        conversation_id=conv_id,
    )
    return {"job_id": job_id, "queued": False, "new_job_id": new_job_id, "user_message": user_msg}


@app.post("/api/chat/cancel/{job_id}")
def cancel_chat_job(job_id: str) -> dict[str, Any]:
    with CHAT_JOBS_LOCK:
        job = CHAT_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Chat job not found")
        job["cancel_event"].set()
    return {"job_id": job_id, "cancelling": True}


@app.post("/api/chat/delegate/{msg_id}")
def delegate_plan_to_claude(msg_id: int) -> dict[str, Any]:
    """Approve proposed plan, delegate implementation to the configured builder agent, then audit."""
    with db_session() as conn:
        row = conn.execute("SELECT * FROM chat_messages WHERE id = ?", (msg_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Message not found")
        msg = dict(row)
        conn.execute("UPDATE chat_messages SET plan_status = 'delegated' WHERE id = ?", (msg_id,))

    try:
        pmeta = json.loads(msg.get("plan_json") or "{}")
    except Exception:
        pmeta = {}
    planner_agent = pmeta.get("planner_agent") or msg.get("sender") or "agy"
    builder_agent = pmeta.get("builder_agent") or ("agy" if planner_agent == "claude" else "claude")

    plan_prompt = f"Implement the following approved research plan faithfully and minimally:\n\n{msg['content']}"
    try:
        build_res = invoke_cli_agent(
            builder_agent,
            "Implementation Engineer",
            plan_prompt,
            include_context=True,
            permission_mode="acceptEdits",
        )
        build_out = build_res["output"]
        final_status = "implemented" if build_res["status"] == "success" else "proposed"
    except Exception as exc:
        build_out = f"[{builder_agent.upper()} CLI unavailable/blocked: {exc}]"
        final_status = "proposed"

    with db_session() as conn:
        conn.execute("UPDATE chat_messages SET plan_status = ? WHERE id = ?", (final_status, msg_id))
        conn.execute(
            """
            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
            VALUES (?, ?, ?, '{}', 'none', ?)
            """,
            (msg["session_id"], builder_agent, build_out, utc_now()),
        )

    # Trigger planner/auditor review if build succeeded
    audit_out = ""
    if final_status == "implemented":
        diff = get_commit_diff("HEAD")[:3500]
        try:
            audit_res = invoke_cli_agent(
                planner_agent,
                "Implementation Auditor",
                f"Audit this implementation summary and recent diff for research integrity and bugs:\n\nBuilder ({builder_agent}) output:\n{build_out[:1200]}\n\nDiff:\n{diff}",
                include_context=False,
            )
            audit_out = audit_res["output"]
            with db_session() as conn:
                conn.execute("UPDATE chat_messages SET plan_status = 'audited' WHERE id = ?", (msg_id,))
                conn.execute(
                    """
                    INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
                    VALUES (?, ?, ?, '{}', 'none', ?)
                    """,
                    (msg["session_id"], planner_agent, f"[AUDIT]\n{audit_out}", utc_now()),
                )
        except Exception:
            pass

    return {
        "msg_id": msg_id,
        "status": final_status,
        "builder_agent": builder_agent,
        "claude_output": build_out,
        "audit_output": audit_out,
    }


# ---------- Agent Manager ----------

@app.get("/api/agents")
def get_agents() -> dict[str, Any]:
    with db_session() as conn:
        configs = [dict(r) for r in conn.execute("SELECT * FROM agent_configs ORDER BY agent").fetchall()]
        runs = [dict(r) for r in conn.execute("SELECT * FROM agent_runs ORDER BY id DESC LIMIT 40").fetchall()]
    return {"configs": configs, "runs": runs, "cli_tools": discover_cli_tools()}


@app.get("/api/agents/models")
def get_agent_models(refresh: bool = False) -> dict[str, list[dict[str, str]]]:
    return get_agent_model_options(force_refresh=refresh)


@app.get("/api/agents/token-stats")
def get_agent_token_stats() -> dict[str, Any]:
    """Aggregate token usage, cache hits, and average tokens per run by agent and role."""
    with db_session() as conn:
        by_agent = [
            dict(r)
            for r in conn.execute(
                """
                SELECT agent,
                       COUNT(*) AS runs,
                       SUM(tokens_in) AS tokens_in,
                       SUM(tokens_out) AS tokens_out,
                       SUM(cache_read_tokens) AS cache_read_tokens,
                       SUM(cache_creation_tokens) AS cache_creation_tokens,
                       ROUND(AVG(tokens_in + tokens_out), 0) AS avg_tokens
                FROM agent_runs
                GROUP BY agent
                ORDER BY (SUM(tokens_in) + SUM(tokens_out)) DESC
                """
            ).fetchall()
        ]
        by_role = [
            dict(r)
            for r in conn.execute(
                """
                SELECT role,
                       COUNT(*) AS runs,
                       SUM(tokens_in) AS tokens_in,
                       SUM(tokens_out) AS tokens_out,
                       SUM(cache_read_tokens) AS cache_read_tokens,
                       ROUND(AVG(tokens_in + tokens_out), 0) AS avg_tokens
                FROM agent_runs
                GROUP BY role
                ORDER BY (SUM(tokens_in) + SUM(tokens_out)) DESC
                """
            ).fetchall()
        ]
    return {"by_agent": by_agent, "by_role": by_role}


@app.patch("/api/agents/{agent}")
def update_agent_config(agent: str, req: AgentConfigUpdateReq) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM agent_configs WHERE agent = ?", (agent,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Agent not found")
        conn.execute(
            """
            UPDATE agent_configs
            SET enabled = COALESCE(?, enabled),
                permission_mode = COALESCE(?, permission_mode),
                token_budget_daily = COALESCE(?, token_budget_daily),
                model_name = COALESCE(?, model_name)
            WHERE agent = ?
            """,
            (
                (1 if req.enabled else 0) if req.enabled is not None else None,
                req.permission_mode,
                req.token_budget_daily,
                req.model_name,
                agent,
            ),
        )
        updated = conn.execute("SELECT * FROM agent_configs WHERE agent = ?", (agent,)).fetchone()
    return dict(updated)


@app.post("/api/agents/invoke")
def api_invoke_agent(req: AgentInvokeReq) -> dict[str, Any]:
    try:
        return invoke_cli_agent(
            req.agent,
            req.role,
            req.prompt,
            include_context=req.include_context,
            model_override=req.model,
            conversation_id=req.conversation_id,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---------- Development History (Git) ----------

@app.get("/api/git/history")
def api_git_history(limit: int = 25) -> list[dict[str, Any]]:
    return get_git_history(limit=limit)


@app.get("/api/git/diff/{commit_hash}")
def api_git_diff(commit_hash: str) -> dict[str, str]:
    return {"commit_hash": commit_hash, "diff": get_commit_diff(commit_hash)}


@app.post("/api/git/annotate")
def api_git_annotate(req: GitAnnotateReq) -> dict[str, Any]:
    return annotate_commit(req.commit_hash, req.reason, req.experiment_id, req.perf_delta)


@app.post("/api/git/rollback/{commit_hash}")
def api_git_rollback(commit_hash: str) -> dict[str, Any]:
    return rollback_commit(commit_hash)


# ---------- Watchdog ----------

@app.get("/api/watchdog")
def list_watchdog_events() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM watchdog_events ORDER BY id DESC LIMIT 50").fetchall()
    return [dict(r) for r in rows]


@app.post("/api/watchdog/check")
def trigger_watchdog_check() -> dict[str, Any]:
    return run_watchdog_check()


@app.post("/api/watchdog/resolve/{event_id}")
def resolve_watchdog_event(event_id: int) -> dict[str, Any]:
    with db_session() as conn:
        conn.execute("UPDATE watchdog_events SET resolved = 1 WHERE id = ?", (event_id,))
    return {"resolved": event_id}


class WatcherCreateReq(BaseModel):
    name: str
    watch_type: str = "periodic"  # log_file | experiment | periodic
    target: str = ""
    trigger_pattern: str = ""
    agent: str = "agy"
    session_id: str = "default"
    prompt: str
    interval_s: int = 60
    oneshot: bool = False


class WatcherPatchReq(BaseModel):
    enabled: bool | None = None
    interval_s: int | None = None


@app.get("/api/watchers")
def list_watchers() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM agent_watchers ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]


@app.post("/api/watchers")
def create_watcher(req: WatcherCreateReq) -> dict[str, Any]:
    if req.watch_type not in ("log_file", "experiment", "periodic"):
        raise HTTPException(status_code=400, detail="watch_type must be log_file, experiment, or periodic")
    if req.agent not in ("agy", "claude", "gemini"):
        raise HTTPException(status_code=400, detail="Invalid agent")
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO agent_watchers
            (name, watch_type, target, trigger_pattern, agent, session_id, prompt, interval_s, oneshot, enabled, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                req.name.strip() or "Watcher",
                req.watch_type,
                req.target.strip(),
                req.trigger_pattern.strip(),
                req.agent,
                req.session_id.strip() or "default",
                req.prompt.strip(),
                max(10, int(req.interval_s)),
                1 if req.oneshot else 0,
                utc_now(),
            ),
        )
        row = conn.execute("SELECT * FROM agent_watchers WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


@app.patch("/api/watchers/{watcher_id}")
def update_watcher(watcher_id: int, req: WatcherPatchReq) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM agent_watchers WHERE id = ?", (watcher_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Watcher not found")
        conn.execute(
            """
            UPDATE agent_watchers
            SET enabled = COALESCE(?, enabled),
                interval_s = COALESCE(?, interval_s)
            WHERE id = ?
            """,
            (
                (1 if req.enabled else 0) if req.enabled is not None else None,
                max(10, req.interval_s) if req.interval_s is not None else None,
                watcher_id,
            ),
        )
        updated = conn.execute("SELECT * FROM agent_watchers WHERE id = ?", (watcher_id,)).fetchone()
    return dict(updated)


@app.delete("/api/watchers/{watcher_id}")
def delete_watcher(watcher_id: int) -> dict[str, Any]:
    with db_session() as conn:
        conn.execute("DELETE FROM agent_watchers WHERE id = ?", (watcher_id,))
    return {"deleted": watcher_id}


@app.post("/api/watchers/{watcher_id}/trigger")
def trigger_watcher_now(watcher_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM agent_watchers WHERE id = ?", (watcher_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Watcher not found")
        w = dict(row)
    reason = f"Manual trigger of watcher '{w['name']}'"
    if _on_watcher_triggered(w, reason):
        with db_session() as conn:
            conn.execute("UPDATE agent_watchers SET last_triggered_at = ? WHERE id = ?", (utc_now(), watcher_id))
        return {"triggered": watcher_id, "queued": False}
    with PENDING_WATCHERS_LOCK:
        PENDING_MANUAL_WATCHERS.append((w, reason))
    return {"triggered": watcher_id, "queued": True}


# ---------- Portability & Mobile Access (Cloudflare Tunnel + Access) ----------

def _export_response(
    payload: dict[str, Any],
    fmt: str,
    prefix: str,
    include_logs: bool = False,
    download: bool = True,
) -> Response:
    fmt_norm = fmt.lower().strip()
    date_tag = utc_now()[:10]
    if fmt_norm == "json":
        content = json.dumps(payload, indent=2)
        media = "application/json"
        ext = "json"
    elif fmt_norm == "csv":
        content = render_experiments_csv(payload.get("experiments", []))
        media = "text/csv; charset=utf-8"
        ext = "csv"
    elif fmt_norm in ("md", "markdown"):
        title = (
            f"Jivvy AI Research Lab — Recent {len(payload.get('experiments', []))} Tests"
            if payload.get("scope") == "recent"
            else "Jivvy AI Research Lab — Bulk Research Export"
        )
        content = render_markdown_report(payload, title=title)
        media = "text/markdown; charset=utf-8"
        ext = "md"
    elif fmt_norm == "zip":
        content = render_zip_bundle(payload, include_logs=include_logs)
        media = "application/zip"
        ext = "zip"
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported export format: {fmt}")

    headers = {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{prefix}-{date_tag}.{ext}"'
    return Response(content=content, media_type=media, headers=headers)


@app.get("/api/exports/recent")
def export_recent_testing(
    limit: int = 10,
    format: str = "json",
    status: str | None = None,
    source: str | None = None,
    download: bool = True,
) -> Response:
    """Export recent testing info and experiments in JSON, CSV, Markdown, or ZIP."""
    clamped_limit = max(1, min(limit, 100))
    payload = build_export_payload(limit=clamped_limit, status=status or None, source=source or None)
    return _export_response(payload, format, f"jivvy-recent-{clamped_limit}", download=download)


@app.get("/api/exports/bulk")
def export_bulk_testing(
    format: str = "zip",
    status: str | None = None,
    source: str | None = None,
    include_logs: bool = False,
    download: bool = True,
) -> Response:
    """Bulk export all testing info, experiments, and research memory to share with others."""
    payload = build_export_payload(limit=None, status=status or None, source=source or None)
    return _export_response(payload, format, "jivvy-bulk-export", include_logs=include_logs, download=download)


# ---------- Agent Brain Smoke Test & Thinking Export ----------

def _brain_export_response(payload: dict[str, Any], fmt: str, prefix: str, download: bool = True) -> Response:
    fmt_norm = fmt.lower().strip()
    date_tag = utc_now()[:10]
    if fmt_norm in ("md", "markdown"):
        content: bytes | str = render_brain_markdown(payload)
        media = "text/markdown; charset=utf-8"
        ext = "md"
    elif fmt_norm == "csv":
        content = render_brain_csv(payload)
        media = "text/csv; charset=utf-8"
        ext = "csv"
    elif fmt_norm == "zip":
        content = render_brain_zip_bundle(payload)
        media = "application/zip"
        ext = "zip"
    elif fmt_norm == "json":
        content = json.dumps(payload, indent=2)
        media = "application/json; charset=utf-8"
        ext = "json"
    else:
        raise HTTPException(400, f"Unsupported export format '{fmt}'. Use json, csv, markdown, or zip.")

    headers = {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{prefix}-{date_tag}.{ext}"'
    return Response(content=content, media_type=media, headers=headers)


@app.get("/api/brain/live-runs")
def live_brain_runs(limit: int = 5) -> dict[str, Any]:
    """Read-only live view of active/recent tests and parsed model decision-making."""
    return get_live_brain_runs(limit=max(1, min(limit, 20)))


@app.get("/api/brain/sessions")
def list_brain_sessions() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT id, title, model_name, params_count, epochs, final_accuracy, final_loss, avg_entropy, device, created_at
            FROM brain_sessions
            ORDER BY id DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


@app.get("/api/brain/sessions/{session_id}")
def get_brain_session(session_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM brain_sessions WHERE id = ?", (session_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Brain session not found")
    d = dict(row)
    d["trace"] = json.loads(d.pop("trace_json", "{}") or "{}")
    return d


@app.post("/api/brain/smoke-test")
def create_brain_smoke_test(req: BrainSmokeTestReq) -> dict[str, Any]:
    result = run_brain_smoke_test(
        title=req.title.strip() or "TinyDecisionTransformer Smoke Test",
        epochs=req.epochs,
        d_model=req.d_model,
        seed=req.seed,
    )
    now = utc_now()
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO brain_sessions
            (title, model_name, params_count, epochs, final_accuracy, final_loss, avg_entropy, device, checkpoint_path, trace_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                result["title"],
                result["model_name"],
                result["params_count"],
                result["epochs"],
                result["final_accuracy"],
                result["final_loss"],
                result["avg_entropy"],
                result["device"],
                result["checkpoint_path"],
                json.dumps(result["trace"]),
                now,
            ),
        )
        sid = cur.lastrowid
    return {
        "id": sid,
        "title": result["title"],
        "model_name": result["model_name"],
        "params_count": result["params_count"],
        "epochs": result["epochs"],
        "final_accuracy": result["final_accuracy"],
        "final_loss": result["final_loss"],
        "avg_entropy": result["avg_entropy"],
        "device": result["device"],
        "created_at": now,
        "trace": result["trace"],
    }


@app.post("/api/brain/sessions/{session_id}/probe")
def probe_brain_session(session_id: int, req: BrainProbeReq) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT checkpoint_path FROM brain_sessions WHERE id = ?", (session_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Brain session not found")
    ckpt = row["checkpoint_path"]
    if not ckpt or not Path(ckpt).exists():
        raise HTTPException(400, "Checkpoint not available for this session; run a new smoke test.")
    return probe_saved_brain(ckpt, req.tokens)


@app.delete("/api/brain/sessions/{session_id}")
def delete_brain_session(session_id: int) -> dict[str, Any]:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM brain_sessions WHERE id = ?", (session_id,))
    if cur.rowcount == 0:
        raise HTTPException(404, "Brain session not found")
    return {"deleted": True, "id": session_id}


@app.get("/api/exports/brain")
def export_all_brain_thinking(format: str = "zip", download: bool = True) -> Response:
    """Export all AI model thinking sessions as a whole (JSON, Markdown, CSV, or ZIP)."""
    payload = build_brain_export_payload(session_id=None)
    return _brain_export_response(payload, format, "jivvy-model-thinking-all", download=download)


@app.get("/api/exports/brain/{session_id}")
def export_single_brain_thinking(session_id: int, format: str = "zip", download: bool = True) -> Response:
    """Export a single AI model thinking session as a whole."""
    payload = build_brain_export_payload(session_id=session_id)
    if not payload["sessions"]:
        raise HTTPException(404, "Brain session not found")
    return _brain_export_response(payload, format, f"jivvy-model-thinking-{session_id}", download=download)


@app.get("/api/portability/export")
def export_research_bundle() -> dict[str, Any]:
    return build_export_payload(limit=None)


@app.post("/api/portability/import")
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


@app.get("/api/portability/cloudflare")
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


@app.post("/api/portability/cloudflare/quick-tunnel/start")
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


@app.post("/api/portability/cloudflare/quick-tunnel/stop")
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


@app.post("/api/portability/cloudflare")
def save_cloudflare_config(req: CloudflareConfigReq) -> dict[str, Any]:
    cfg = req.model_dump()
    with db_session() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO lab_settings (key, value_json) VALUES ('cloudflare_tunnel', ?)",
            (json.dumps(cfg),),
        )
    return {"saved": True, "config": cfg}


# ---------- Static Frontend (PWA) ----------

if FRONTEND_DIST_DIR.exists():
    assets_dir = FRONTEND_DIST_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str) -> FileResponse:
        if full_path == "api" or full_path.startswith("api/") or full_path == "ws" or full_path.startswith("ws/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        candidate = FRONTEND_DIST_DIR / full_path
        if full_path and candidate.exists() and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST_DIR / "index.html"))
