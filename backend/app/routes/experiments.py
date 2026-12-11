from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import Response

from ..db import (
    MEMORY_LIST_DEFAULT,
    MEMORY_LIST_MAX,
    MEMORY_SUMMARY_MAX,
    MEMORY_TITLE_MAX,
    clip_text,
    db_session,
    decorate_experiment,
    prune_memory,
    resolve_chat_binding,
    sync_shared_state,
    utc_now,
)
from ..schemas import (
    BrainProbeReq,
    BrainSmokeTestReq,
    ExperimentApproveReq,
    ExperimentCreateReq,
    ExperimentLimitsReq,
    ExperimentNotesReq,
    MemoryCreateReq,
    MemoryUpdateReq,
)
from ..services.brain_live import get_live_brain_runs
from ..services.controller import (
    approve_and_lock_experiment,
    cancel_experiment,
    pause_experiment,
    resume_experiment,
    start_experiment,
)
from ..services.exporter import (
    build_brain_export_payload,
    build_export_payload,
    render_brain_csv,
    render_brain_markdown,
    render_brain_zip_bundle,
    render_experiments_csv,
    render_markdown_report,
    render_zip_bundle,
)

router = APIRouter()


@router.get("/api/experiments")
def list_experiments() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM experiments ORDER BY id DESC").fetchall()
    return [decorate_experiment(r) for r in rows]


MAX_LIMIT_S = 7 * 24 * 3600
FINAL_STATUSES = ("completed", "failed", "cancelled", "rejected")


def _check_max_memory(v: float | None) -> None:
    if v is None:
        return
    from ..services import memory_limits as ml

    hi = ml.memory_max_gb()
    if not (ml.EXP_MEMORY_MIN_GB <= v <= hi):
        raise HTTPException(status_code=422, detail=f"max_memory_gb must be between {ml.EXP_MEMORY_MIN_GB:g} and {hi:g} GB (the lab's memory_max_gb); got {v:g}")


def _check_limit(name: str, v: int | None) -> None:
    if v is not None and not (0 <= v <= MAX_LIMIT_S):
        raise HTTPException(status_code=422, detail=f"{name} must be 0..{MAX_LIMIT_S} seconds (0 = no limit, max 7 days)")


@router.get("/api/experiments/{exp_id}")
def get_experiment(exp_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM experiments WHERE id = ?", (exp_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="experiment not found")
    return decorate_experiment(row)


@router.patch("/api/experiments/{exp_id}/limits")
def patch_experiment_limits(exp_id: int, req: ExperimentLimitsReq) -> dict[str, Any]:
    from ..services.watchdog import record_watchdog_event

    reason = (req.reason or "").strip()
    if not reason:
        raise HTTPException(status_code=422, detail="reason is required")
    if req.max_runtime_s is None and req.stall_timeout_s is None and req.max_memory_gb is None:
        raise HTTPException(status_code=422, detail="give max_runtime_s, stall_timeout_s and/or max_memory_gb")
    _check_max_memory(req.max_memory_gb)
    _check_limit("max_runtime_s", req.max_runtime_s)
    _check_limit("stall_timeout_s", req.stall_timeout_s)
    with db_session() as conn:
        row = conn.execute("SELECT * FROM experiments WHERE id = ?", (exp_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="experiment not found")
        if row["status"] in FINAL_STATUSES:
            raise HTTPException(status_code=409, detail=f"experiment is {row['status']}; limits can no longer change")
        old = decorate_experiment(row)
        sets, vals, changes = [], [], []
        if req.max_runtime_s is not None:
            sets.append("max_runtime_s = ?")
            vals.append(req.max_runtime_s)
            changes.append(f"max_runtime {old['effective_max_runtime_s']}s -> {req.max_runtime_s}s")
        if req.stall_timeout_s is not None:
            sets.append("stall_timeout_s = ?")
            vals.append(req.stall_timeout_s)
            changes.append(f"stall_timeout {old['effective_stall_timeout_s']}s -> {req.stall_timeout_s}s")
        if req.max_memory_gb is not None:
            sets.append("max_memory_gb = ?")
            vals.append(req.max_memory_gb)
            changes.append(f"max_memory {old.get('max_memory_gb')} GB -> {req.max_memory_gb:g} GB")
        line = f"[{utc_now()}] {'; '.join(changes)}: {reason}"
        sets.append("limits_note = ?")
        vals.append(((row["limits_note"] or "") + "\n" + line).strip())
        conn.execute(f"UPDATE experiments SET {', '.join(sets)} WHERE id = ?", (*vals, exp_id))
        new = conn.execute("SELECT * FROM experiments WHERE id = ?", (exp_id,)).fetchone()
    record_watchdog_event("info", "limits_changed", f"Exp #{exp_id} limits changed: {'; '.join(changes)} ({reason[:160]})", "updated")
    return decorate_experiment(new)


@router.post("/api/experiments")
def create_experiment(
    req: ExperimentCreateReq,
    x_jivvy_session: str | None = Header(default=None),
    x_jivvy_agent: str | None = Header(default=None),
) -> dict[str, Any]:
    origin_session, origin_agent = resolve_chat_binding(x_jivvy_session, x_jivvy_agent)
    _check_limit("max_runtime_s", req.max_runtime_s)
    _check_limit("stall_timeout_s", req.stall_timeout_s)
    _check_max_memory(req.max_memory_gb)
    note = ""
    if req.limits_reason.strip() and (req.max_runtime_s is not None or req.stall_timeout_s is not None or req.max_memory_gb is not None):
        note = f"[{utc_now()}] initial limits: {req.limits_reason.strip()}"
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO experiments
            (title, hypothesis, script_path, args_json, spec_json, priority, use_egpu, compute_budget_s, max_runtime_s, stall_timeout_s, max_memory_gb, limits_note, created_at, origin_session_id, origin_agent)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                req.max_runtime_s,
                req.stall_timeout_s,
                req.max_memory_gb,
                note,
                utc_now(),
                origin_session,
                origin_agent,
            ),
        )
        exp_id = cur.lastrowid
        row = conn.execute("SELECT * FROM experiments WHERE id = ?", (exp_id,)).fetchone()
    sync_shared_state()
    return decorate_experiment(row)


@router.post("/api/experiments/{exp_id}/approve")
def approve_experiment(exp_id: int, req: ExperimentApproveReq) -> dict[str, Any]:
    try:
        return approve_and_lock_experiment(exp_id, req.approved_by)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/experiments/{exp_id}/start")
def api_start_experiment(exp_id: int) -> dict[str, Any]:
    try:
        return start_experiment(exp_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/experiments/{exp_id}/pause")
def api_pause_experiment(exp_id: int) -> dict[str, Any]:
    try:
        return pause_experiment(exp_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/experiments/{exp_id}/resume")
def api_resume_experiment(exp_id: int) -> dict[str, Any]:
    try:
        return resume_experiment(exp_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/experiments/{exp_id}/cancel")
def api_cancel_experiment(exp_id: int) -> dict[str, Any]:
    return cancel_experiment(exp_id)


@router.post("/api/experiments/{exp_id}/notes")
def update_experiment_notes(exp_id: int, req: ExperimentNotesReq) -> dict[str, Any]:
    with db_session() as conn:
        conn.execute(
            "UPDATE experiments SET negative_result_notes = ? WHERE id = ?",
            (req.negative_result_notes, exp_id),
        )
    return {"id": exp_id, "saved": True}


@router.get("/api/experiments/{exp_id}/logs")
def get_experiment_logs(exp_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT log_path FROM experiments WHERE id = ?", (exp_id,)).fetchone()
    if not row or not row["log_path"]:
        return {"log": ""}
    p = Path(row["log_path"])
    return {"log": p.read_text(errors="replace")[-16000:] if p.exists() else ""}


# ---------- Research Memory ----------

class MemoryPatchReq(MemoryUpdateReq):
    title: str | None = None
    category: str | None = None
    tags: list[str] | None = None


@router.get("/api/memory")
def list_memory(
    category: str | None = None,
    q: str | None = None,
    status: str | None = None,
    limit: int = MEMORY_LIST_DEFAULT,
) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), MEMORY_LIST_MAX))
    sql = "SELECT * FROM research_memory WHERE 1=1"
    params: list[Any] = []
    if category:
        sql += " AND category = ?"
        params.append(category)
    if status:
        sql += " AND status = ?"
        params.append(status)
    if q:
        sql += " AND (title LIKE ? OR summary LIKE ? OR evidence LIKE ? OR tags_json LIKE ?)"
        like = f"%{q}%"
        params.extend([like, like, like, like])
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    with db_session() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


@router.post("/api/memory")
def create_memory(req: MemoryCreateReq) -> dict[str, Any]:
    now = utc_now()
    title = clip_text(req.title, MEMORY_TITLE_MAX)
    summary = clip_text(req.summary, MEMORY_SUMMARY_MAX)
    with db_session() as conn:
        existing = conn.execute(
            "SELECT id FROM research_memory WHERE category = ? AND lower(title) = lower(?) ORDER BY id DESC LIMIT 1",
            (req.category, title),
        ).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE research_memory
                SET summary = ?, tags_json = ?, status = ?, evidence = ?, updated_at = ?
                WHERE id = ?
                """,
                (summary, json.dumps(req.tags), req.status, req.evidence, now, existing["id"]),
            )
            mem_id = existing["id"]
        else:
            cur = conn.execute(
                """
                INSERT INTO research_memory (category, title, summary, tags_json, status, evidence, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (req.category, title, summary, json.dumps(req.tags), req.status, req.evidence, now, now),
            )
            mem_id = cur.lastrowid
        row = conn.execute("SELECT * FROM research_memory WHERE id = ?", (mem_id,)).fetchone()
    sync_shared_state()
    out = dict(row)
    out["deduped"] = bool(existing)
    return out


@router.post("/api/memory/prune")
def prune_memory_endpoint(max_active: int | None = None) -> dict[str, Any]:
    with db_session() as conn:
        result = prune_memory(conn, max_active)
    sync_shared_state()
    return result


@router.patch("/api/memory/{mem_id}")
def update_memory(mem_id: int, req: MemoryPatchReq) -> dict[str, Any]:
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
                title = COALESCE(?, title),
                category = COALESCE(?, category),
                tags_json = COALESCE(?, tags_json),
                updated_at = ?
            WHERE id = ?
            """,
            (
                req.status,
                clip_text(req.summary, MEMORY_SUMMARY_MAX) if req.summary is not None else None,
                req.evidence,
                clip_text(req.title, MEMORY_TITLE_MAX) if req.title is not None else None,
                req.category,
                json.dumps(req.tags) if req.tags is not None else None,
                utc_now(),
                mem_id,
            ),
        )
        updated = conn.execute("SELECT * FROM research_memory WHERE id = ?", (mem_id,)).fetchone()
    sync_shared_state()
    return dict(updated)


@router.delete("/api/memory/{mem_id}")
def delete_memory(mem_id: int) -> dict[str, Any]:
    with db_session() as conn:
        conn.execute("DELETE FROM research_memory WHERE id = ?", (mem_id,))
    sync_shared_state()
    return {"deleted": mem_id}


# ---------- Exports ----------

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


@router.get("/api/exports/recent")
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


@router.get("/api/exports/bulk")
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


@router.get("/api/brain/live-runs")
def live_brain_runs(limit: int = 5) -> dict[str, Any]:
    """Read-only live view of active/recent tests and parsed model decision-making."""
    return get_live_brain_runs(limit=max(1, min(limit, 20)))


@router.get("/api/brain/sessions")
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


@router.get("/api/brain/sessions/{session_id}")
def get_brain_session(session_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM brain_sessions WHERE id = ?", (session_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Brain session not found")
    d = dict(row)
    d["trace"] = json.loads(d.pop("trace_json", "{}") or "{}")
    return d


@router.post("/api/brain/smoke-test")
def create_brain_smoke_test(req: BrainSmokeTestReq) -> dict[str, Any]:
    from ..services.brain_smoke import run_brain_smoke_test  # lazy: torch is ~500 MB, load only when used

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


@router.post("/api/brain/sessions/{session_id}/probe")
def probe_brain_session(session_id: int, req: BrainProbeReq) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT checkpoint_path FROM brain_sessions WHERE id = ?", (session_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Brain session not found")
    ckpt = row["checkpoint_path"]
    if not ckpt or not Path(ckpt).exists():
        raise HTTPException(400, "Checkpoint not available for this session; run a new smoke test.")
    from ..services.brain_smoke import probe_saved_brain  # lazy: avoids loading torch at startup

    return probe_saved_brain(ckpt, req.tokens)


@router.delete("/api/brain/sessions/{session_id}")
def delete_brain_session(session_id: int) -> dict[str, Any]:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM brain_sessions WHERE id = ?", (session_id,))
    if cur.rowcount == 0:
        raise HTTPException(404, "Brain session not found")
    return {"deleted": True, "id": session_id}


@router.get("/api/exports/brain")
def export_all_brain_thinking(format: str = "zip", download: bool = True) -> Response:
    """Export all AI model thinking sessions as a whole (JSON, Markdown, CSV, or ZIP)."""
    payload = build_brain_export_payload(session_id=None)
    return _brain_export_response(payload, format, "jivvy-model-thinking-all", download=download)


@router.get("/api/exports/brain/{session_id}")
def export_single_brain_thinking(session_id: int, format: str = "zip", download: bool = True) -> Response:
    """Export a single AI model thinking session as a whole."""
    payload = build_brain_export_payload(session_id=session_id)
    if not payload["sessions"]:
        raise HTTPException(404, "Brain session not found")
    return _brain_export_response(payload, format, f"jivvy-model-thinking-{session_id}", download=download)
