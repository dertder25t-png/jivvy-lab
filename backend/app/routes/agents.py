from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException

from ..db import db_session, resolve_chat_binding, utc_now
from ..schemas import AgentConfigUpdateReq, AgentInvokeReq, WatcherCreateReq, WatcherUpdateReq
from ..services.cli_bridge import discover_cli_tools, get_agent_model_options, get_model_catalog, invoke_cli_agent

router = APIRouter()


@router.get("/api/agents")
def get_agents() -> dict[str, Any]:
    with db_session() as conn:
        configs = [dict(r) for r in conn.execute("SELECT * FROM agent_configs ORDER BY agent").fetchall()]
        runs = [dict(r) for r in conn.execute("SELECT * FROM agent_runs ORDER BY id DESC LIMIT 40").fetchall()]
    return {"configs": configs, "runs": runs, "cli_tools": discover_cli_tools()}


@router.get("/api/agents/models")
def get_agent_models(refresh: bool = False) -> dict[str, list[dict[str, str]]]:
    return get_agent_model_options(force_refresh=refresh)


@router.get("/api/agents/catalog")
def get_agent_catalog(refresh: bool = False) -> dict[str, Any]:
    return get_model_catalog(force_refresh=refresh)


@router.get("/api/agents/token-stats")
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


@router.patch("/api/agents/{agent}")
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


@router.post("/api/agents/invoke")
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


# ---------- Watchers ----------

@router.get("/api/watchers")
def list_watchers() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM agent_watchers ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]


@router.post("/api/watchers")
def create_watcher(
    req: WatcherCreateReq,
    x_jivvy_session: str | None = Header(default=None),
    x_jivvy_agent: str | None = Header(default=None),
) -> dict[str, Any]:
    session_id, agent = resolve_chat_binding(req.session_id or x_jivvy_session, req.agent or x_jivvy_agent)
    if req.watch_type not in ("log_file", "experiment", "periodic"):
        raise HTTPException(status_code=400, detail="watch_type must be log_file, experiment, or periodic")
    if agent not in ("agy", "claude", "gemini"):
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
                agent,
                session_id,
                req.prompt.strip(),
                max(10, int(req.interval_s)),
                1 if req.oneshot else 0,
                utc_now(),
            ),
        )
        row = conn.execute("SELECT * FROM agent_watchers WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


@router.patch("/api/watchers/{watcher_id}")
def update_watcher(watcher_id: int, req: WatcherUpdateReq) -> dict[str, Any]:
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


@router.delete("/api/watchers/{watcher_id}")
def delete_watcher(watcher_id: int) -> dict[str, Any]:
    with db_session() as conn:
        conn.execute("DELETE FROM agent_watchers WHERE id = ?", (watcher_id,))
    return {"deleted": watcher_id}


@router.post("/api/watchers/{watcher_id}/trigger")
def trigger_watcher_now(watcher_id: int) -> dict[str, Any]:
    from .. import main as _main

    with db_session() as conn:
        row = conn.execute("SELECT * FROM agent_watchers WHERE id = ?", (watcher_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Watcher not found")
        w = dict(row)
    reason = f"Manual trigger of watcher '{w['name']}'"
    if _main._on_watcher_triggered(w, reason):
        with db_session() as conn:
            conn.execute("UPDATE agent_watchers SET last_triggered_at = ? WHERE id = ?", (utc_now(), watcher_id))
        return {"triggered": watcher_id, "queued": False}
    with _main.PENDING_WATCHERS_LOCK:
        _main.PENDING_MANUAL_WATCHERS.append((w, reason))
    return {"triggered": watcher_id, "queued": True}
