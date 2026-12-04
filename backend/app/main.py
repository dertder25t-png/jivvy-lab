from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import FRONTEND_DIST_DIR, HIDDEN_EVALS_DIR, RESOURCE_MODES
from .db import db_session, init_db, sync_shared_state, utc_now
from .services.cli_bridge import discover_cli_tools, invoke_cli_agent
from .services.controller import (
    approve_and_lock_experiment,
    cancel_experiment,
    pause_experiment,
    resume_experiment,
    start_experiment,
)
from .services.git_history import annotate_commit, get_commit_diff, get_git_history, rollback_commit
from .services.hardware import get_telemetry_snapshot, run_egpu_recover, run_egpu_unplug
from .services.watchdog import run_watchdog_check, watchdog_loop


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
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
    snap["resource_mode"] = mode
    snap["active_experiments"] = running
    snap["recent_completed"] = recent_completed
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

@app.get("/api/chat")
def list_chat(session_id: str = "default") -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM chat_messages WHERE session_id = ? ORDER BY id ASC LIMIT 100",
            (session_id,),
        ).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/chat/send")
def send_chat(req: ChatSendReq) -> dict[str, Any]:
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
            VALUES (?, 'user', ?, '{}', 'none', ?)
            """,
            (req.session_id, req.content, utc_now()),
        )

    role = "Strict Experiment Planner" if req.request_plan else "Lead Researcher"
    prompt = req.content
    if req.request_plan:
        prompt = (
            "Produce a concise, actionable implementation plan for the following research request. "
            "Include target files, exact changes, and verification steps.\n\nRequest: " + req.content
        )

    try:
        res = invoke_cli_agent("gemini", role, prompt, include_context=True)
        reply_text = res["output"]
        plan_status = "proposed" if req.request_plan and res["status"] == "success" else "none"
        plan_json = json.dumps({"plan_text": reply_text, "source_run_id": res["run_id"]}) if plan_status == "proposed" else "{}"
    except Exception as exc:
        reply_text = f"[Gemini CLI unavailable/blocked: {exc}]"
        plan_status = "none"
        plan_json = "{}"

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
            VALUES (?, 'gemini', ?, ?, ?, ?)
            """,
            (req.session_id, reply_text, plan_json, plan_status, utc_now()),
        )
        msg_row = conn.execute("SELECT * FROM chat_messages WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(msg_row)


@app.post("/api/chat/delegate/{msg_id}")
def delegate_plan_to_claude(msg_id: int) -> dict[str, Any]:
    """Approve Gemini's plan, delegate implementation to Claude, then request Gemini audit."""
    with db_session() as conn:
        row = conn.execute("SELECT * FROM chat_messages WHERE id = ?", (msg_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Message not found")
        msg = dict(row)
        conn.execute("UPDATE chat_messages SET plan_status = 'delegated' WHERE id = ?", (msg_id,))

    plan_prompt = f"Implement the following approved research plan faithfully and minimally:\n\n{msg['content']}"
    try:
        claude_res = invoke_cli_agent(
            "claude",
            "Implementation Engineer",
            plan_prompt,
            include_context=True,
            permission_mode="acceptEdits",
        )
        claude_out = claude_res["output"]
        final_status = "implemented" if claude_res["status"] == "success" else "proposed"
    except Exception as exc:
        claude_out = f"[Claude CLI unavailable/blocked: {exc}]"
        final_status = "proposed"

    with db_session() as conn:
        conn.execute("UPDATE chat_messages SET plan_status = ? WHERE id = ?", (final_status, msg_id))
        conn.execute(
            """
            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
            VALUES (?, 'claude', ?, '{}', 'none', ?)
            """,
            (msg["session_id"], claude_out, utc_now()),
        )

    # Trigger Gemini audit if Claude succeeded
    audit_out = ""
    if final_status == "implemented":
        diff = get_commit_diff("HEAD")[:3500]
        try:
            audit_res = invoke_cli_agent(
                "gemini",
                "Implementation Auditor",
                f"Audit this implementation summary and recent diff for research integrity and bugs:\n\nClaude output:\n{claude_out[:1200]}\n\nDiff:\n{diff}",
                include_context=False,
            )
            audit_out = audit_res["output"]
            with db_session() as conn:
                conn.execute("UPDATE chat_messages SET plan_status = 'audited' WHERE id = ?", (msg_id,))
                conn.execute(
                    """
                    INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
                    VALUES (?, 'gemini', ?, '{}', 'none', ?)
                    """,
                    (msg["session_id"], f"[AUDIT]\n{audit_out}", utc_now()),
                )
        except Exception:
            pass

    return {"msg_id": msg_id, "status": final_status, "claude_output": claude_out, "audit_output": audit_out}


# ---------- Agent Manager ----------

@app.get("/api/agents")
def get_agents() -> dict[str, Any]:
    with db_session() as conn:
        configs = [dict(r) for r in conn.execute("SELECT * FROM agent_configs ORDER BY agent").fetchall()]
        runs = [dict(r) for r in conn.execute("SELECT * FROM agent_runs ORDER BY id DESC LIMIT 40").fetchall()]
    return {"configs": configs, "runs": runs, "cli_tools": discover_cli_tools()}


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
        return invoke_cli_agent(req.agent, req.role, req.prompt, include_context=req.include_context)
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


# ---------- Portability & Mobile Access (Cloudflare Tunnel + Access) ----------

@app.get("/api/portability/export")
def export_research_bundle() -> dict[str, Any]:
    with db_session() as conn:
        return {
            "exported_at": utc_now(),
            "experiments": [dict(r) for r in conn.execute("SELECT * FROM experiments ORDER BY id").fetchall()],
            "research_memory": [dict(r) for r in conn.execute("SELECT * FROM research_memory ORDER BY id").fetchall()],
            "agent_configs": [dict(r) for r in conn.execute("SELECT * FROM agent_configs").fetchall()],
            "dev_annotations": [dict(r) for r in conn.execute("SELECT * FROM dev_annotations").fetchall()],
            "lab_settings": [dict(r) for r in conn.execute("SELECT * FROM lab_settings").fetchall()],
        }


@app.post("/api/portability/import")
def import_research_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    imported = {"research_memory": 0, "experiments": 0}
    with db_session() as conn:
        for m in bundle.get("research_memory", []):
            conn.execute(
                """
                INSERT INTO research_memory (category, title, summary, tags_json, status, evidence, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    m["category"],
                    m["title"],
                    m["summary"],
                    m.get("tags_json", "[]"),
                    m.get("status", "active"),
                    m.get("evidence", ""),
                    m.get("created_at", utc_now()),
                    utc_now(),
                ),
            )
            imported["research_memory"] += 1
        for e in bundle.get("experiments", []):
            conn.execute(
                """
                INSERT INTO experiments
                (title, hypothesis, script_path, args_json, spec_json, spec_hash, benchmark_hash, locked, approved_by, status, priority, use_egpu, compute_budget_s, metrics_json, negative_result_notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    e["title"],
                    e.get("hypothesis", ""),
                    e["script_path"],
                    e.get("args_json", "[]"),
                    e.get("spec_json", "{}"),
                    e.get("spec_hash", ""),
                    e.get("benchmark_hash", ""),
                    e.get("locked", 0),
                    e.get("approved_by", ""),
                    e.get("status", "draft"),
                    e.get("priority", 5),
                    e.get("use_egpu", 1),
                    e.get("compute_budget_s", 300),
                    e.get("metrics_json", "{}"),
                    e.get("negative_result_notes", ""),
                    e.get("created_at", utc_now()),
                ),
            )
            imported["experiments"] += 1
    sync_shared_state()
    return {"imported": imported}


@app.get("/api/portability/cloudflare")
def get_cloudflare_config() -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT value_json FROM lab_settings WHERE key='cloudflare_tunnel'").fetchone()
        cfg = json.loads(row["value_json"]) if row else {"hostname": "", "access_aud": "", "enabled": False}
    tools = discover_cli_tools()
    return {
        "config": cfg,
        "cloudflared_installed": tools["cloudflared"]["installed"],
        "tunnel_command": "cloudflared tunnel --url http://127.0.0.1:8420",
    }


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
        candidate = FRONTEND_DIST_DIR / full_path
        if full_path and candidate.exists() and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST_DIR / "index.html"))
