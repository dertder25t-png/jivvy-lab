from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .config import DB_PATH, DEFAULT_AGENT_CONFIGS, SHARED_STATE_PATH


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path or DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    conn.execute("PRAGMA temp_store = MEMORY;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def db_session(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS experiments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    hypothesis TEXT NOT NULL DEFAULT '',
    script_path TEXT NOT NULL,
    args_json TEXT NOT NULL DEFAULT '[]',
    spec_json TEXT NOT NULL DEFAULT '{}',
    spec_hash TEXT NOT NULL DEFAULT '',
    benchmark_hash TEXT NOT NULL DEFAULT '',
    locked INTEGER NOT NULL DEFAULT 0,
    approved_by TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft',
    priority INTEGER NOT NULL DEFAULT 5,
    use_egpu INTEGER NOT NULL DEFAULT 1,
    compute_budget_s INTEGER NOT NULL DEFAULT 300,
    git_commit TEXT NOT NULL DEFAULT '',
    pid INTEGER,
    metrics_json TEXT NOT NULL DEFAULT '{}',
    error_message TEXT NOT NULL DEFAULT '',
    negative_result_notes TEXT NOT NULL DEFAULT '',
    log_path TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS research_memory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    tags_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'active',
    evidence TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent TEXT NOT NULL,
    role TEXT NOT NULL,
    prompt_summary TEXT NOT NULL,
    status TEXT NOT NULL,
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    output_summary TEXT NOT NULL DEFAULT '',
    conversation_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_configs (
    agent TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 1,
    permission_mode TEXT NOT NULL DEFAULT 'plan',
    token_budget_daily INTEGER NOT NULL DEFAULT 250000,
    tokens_used_today INTEGER NOT NULL DEFAULT 0,
    budget_reset_date TEXT NOT NULL,
    model_name TEXT NOT NULL DEFAULT '',
    cli_path TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL DEFAULT 'default',
    sender TEXT NOT NULL,
    content TEXT NOT NULL,
    plan_json TEXT NOT NULL DEFAULT '{}',
    plan_status TEXT NOT NULL DEFAULT 'none',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS watchdog_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    severity TEXT NOT NULL,
    event_type TEXT NOT NULL,
    message TEXT NOT NULL,
    action_taken TEXT NOT NULL DEFAULT '',
    resolved INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_watchers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    watch_type TEXT NOT NULL DEFAULT 'periodic',
    target TEXT NOT NULL DEFAULT '',
    trigger_pattern TEXT NOT NULL DEFAULT '',
    agent TEXT NOT NULL DEFAULT 'agy',
    session_id TEXT NOT NULL DEFAULT 'default',
    prompt TEXT NOT NULL,
    interval_s INTEGER NOT NULL DEFAULT 60,
    oneshot INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_state TEXT NOT NULL DEFAULT '',
    last_checked_at TEXT NOT NULL DEFAULT '',
    last_triggered_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dev_annotations (
    commit_hash TEXT PRIMARY KEY,
    experiment_id INTEGER,
    reason TEXT NOT NULL DEFAULT '',
    perf_delta_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lab_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'approve',
    summary TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    command TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    decided_via TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    decided_at TEXT
);

CREATE TABLE IF NOT EXISTS brain_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    model_name TEXT NOT NULL,
    params_count INTEGER NOT NULL DEFAULT 0,
    epochs INTEGER NOT NULL DEFAULT 0,
    final_accuracy REAL NOT NULL DEFAULT 0.0,
    final_loss REAL NOT NULL DEFAULT 0.0,
    avg_entropy REAL NOT NULL DEFAULT 0.0,
    device TEXT NOT NULL DEFAULT 'cpu',
    checkpoint_path TEXT NOT NULL DEFAULT '',
    trace_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
"""


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, col_def: str) -> None:
    cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_def}")


def effective_limits(exp: dict[str, Any]) -> tuple[int, int | None]:
    """(max runtime s, stall timeout s). 0 = unlimited. stall None = use the global JIVVY_STALL_S."""
    mr = exp.get("max_runtime_s")
    runtime = int(exp.get("compute_budget_s") or 0) if mr is None else int(mr)
    st = exp.get("stall_timeout_s")
    return runtime, (None if st is None else int(st))


def decorate_experiment(row: Any) -> dict[str, Any]:
    d = dict(row)
    runtime, stall = effective_limits(d)
    if stall is None:
        try:
            stall = int(float(os.environ.get("JIVVY_STALL_S", "7200")))
        except ValueError:
            stall = 7200
    d["effective_max_runtime_s"] = runtime
    d["effective_stall_timeout_s"] = stall
    d["max_memory_gb"] = d.get("max_memory_gb")
    d["limits_note"] = d.get("limits_note") or ""
    elapsed = None
    if d.get("status") == "running" and d.get("started_at"):
        try:
            elapsed = int((datetime.now(timezone.utc) - datetime.fromisoformat(d["started_at"])).total_seconds())
        except Exception:
            pass
    d["elapsed_s"] = elapsed
    return d


MEMORY_TITLE_MAX = 200
MEMORY_SUMMARY_MAX = 1500
MEMORY_LIST_DEFAULT = 100
MEMORY_LIST_MAX = 200
# status values: 'active' (default), 'archived' (kept, hidden from context). Pin = tag "pinned".


def memory_max_active() -> int:
    try:
        return max(1, int(os.environ.get("JIVVY_MEMORY_MAX_ACTIVE", "300")))
    except ValueError:
        return 300


def clip_text(text: str | None, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def prune_memory(conn: sqlite3.Connection, cap: int | None = None) -> dict[str, int]:
    """Archive (never delete) the oldest non-pinned active entries beyond `cap`.

    Pinned = active entry whose tags_json contains "pinned"; it is never archived.
    """
    cap = cap or memory_max_active()
    total = conn.execute("SELECT COUNT(*) FROM research_memory WHERE status = 'active'").fetchone()[0]
    excess = max(0, total - cap)
    ids: list[int] = []
    if excess:
        rows = conn.execute(
            "SELECT id FROM research_memory WHERE status = 'active' AND tags_json NOT LIKE '%\"pinned\"%' "
            "ORDER BY updated_at ASC, id ASC LIMIT ?",
            (excess,),
        ).fetchall()
        ids = [r["id"] for r in rows]
    now = utc_now()
    for i in ids:
        conn.execute("UPDATE research_memory SET status = 'archived', updated_at = ? WHERE id = ?", (now, i))
    return {"archived": len(ids), "active_remaining": total - len(ids), "cap": cap}


def init_db(db_path: Path | None = None) -> None:
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_memory_cat_title ON research_memory (category, title)")
        _ensure_column(conn, "experiments", "max_runtime_s", "INTEGER")
        _ensure_column(conn, "experiments", "stall_timeout_s", "INTEGER")
        _ensure_column(conn, "experiments", "max_memory_gb", "REAL")
        _ensure_column(conn, "experiments", "limits_note", "TEXT DEFAULT ''")
        _ensure_column(conn, "experiments", "origin_session_id", "TEXT DEFAULT ''")
        _ensure_column(conn, "experiments", "origin_agent", "TEXT DEFAULT ''")
        _ensure_column(conn, "experiments", "notify_state", "TEXT DEFAULT ''")
        _ensure_column(conn, "agent_runs", "model", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "agent_runs", "cache_read_tokens", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "agent_runs", "cache_creation_tokens", "INTEGER NOT NULL DEFAULT 0")
        today = date.today().isoformat()
        for cfg in DEFAULT_AGENT_CONFIGS:
            conn.execute(
                """
                INSERT OR IGNORE INTO agent_configs
                (agent, enabled, permission_mode, token_budget_daily, tokens_used_today, budget_reset_date, model_name, cli_path)
                VALUES (?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    cfg["agent"],
                    cfg["enabled"],
                    cfg["permission_mode"],
                    cfg["token_budget_daily"],
                    today,
                    cfg["model_name"],
                    cfg["cli_path"],
                ),
            )
        conn.execute(
            "INSERT OR IGNORE INTO lab_settings (key, value_json) VALUES (?, ?)",
            ("resource_mode", json.dumps("research")),
        )
        conn.execute(
            "INSERT OR IGNORE INTO lab_settings (key, value_json) VALUES (?, ?)",
            ("cloudflare_tunnel", json.dumps({"hostname": "", "access_aud": "", "enabled": False})),
        )
    sync_shared_state(db_path)


def sync_shared_state(db_path: Path | None = None) -> dict[str, Any]:
    """Maintain a compact shared state JSON file so Gemini & Claude can resume without rereading the repo."""
    with db_session(db_path) as conn:
        mode_row = conn.execute(
            "SELECT value_json FROM lab_settings WHERE key='resource_mode'"
        ).fetchone()
        mode = json.loads(mode_row["value_json"]) if mode_row else "research"
        exp_counts = {
            row["status"]: row["cnt"]
            for row in conn.execute(
                "SELECT status, COUNT(*) as cnt FROM experiments GROUP BY status"
            ).fetchall()
        }
        recent_exps = [
            dict(r)
            for r in conn.execute(
                "SELECT id, title, status, spec_hash, metrics_json FROM experiments ORDER BY id DESC LIMIT 5"
            ).fetchall()
        ]
        next_steps = [
            dict(r)
            for r in conn.execute(
                "SELECT id, category, title, status FROM research_memory WHERE status='active' ORDER BY id DESC LIMIT 8"
            ).fetchall()
        ]
    state = {
        "updated_at": utc_now(),
        "resource_mode": mode,
        "experiment_counts": exp_counts,
        "recent_experiments": recent_exps,
        "active_memory": next_steps,
    }
    SHARED_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    SHARED_STATE_PATH.write_text(json.dumps(state, indent=2))
    return state


def resolve_chat_binding(session_id: str | None = None, agent: str | None = None) -> tuple[str, str]:
    """Resolve (session_id, agent): explicit value > most recently active chat session ('default' only as last resort); agent falls back to 'claude'."""
    sid = (session_id or "").strip()
    if not sid:
        with db_session() as conn:
            row = conn.execute(
                "SELECT session_id FROM chat_messages WHERE session_id != 'default' ORDER BY created_at DESC, id DESC LIMIT 1"
            ).fetchone()
        sid = row["session_id"] if row else "default"
    return sid, (agent or "").strip() or "claude"
