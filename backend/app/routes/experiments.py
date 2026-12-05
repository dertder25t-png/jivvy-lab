from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from ..db import db_session, sync_shared_state, utc_now
from ..schemas import (
    BrainProbeReq,
    BrainSmokeTestReq,
    ExperimentApproveReq,
    ExperimentCreateReq,
    ExperimentNotesReq,
    MemoryCreateReq,
    MemoryUpdateReq,
)
from ..services.brain_live import get_live_brain_runs
from ..services.brain_smoke import probe_saved_brain, run_brain_smoke_test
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
    return [dict(r) for r in rows]


@router.post("/api/experiments")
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

@router.get("/api/memory")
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


@router.post("/api/memory")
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


@router.patch("/api/memory/{mem_id}")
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
