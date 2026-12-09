"""Compute budgets: Colab compute units per day, autonomous agent turns per day, job-age limits.

Settings live in lab_settings key 'budgets'. HARD_BOUNDS are enforced in code and NOT editable via any API.
Everything here is best-effort and must never raise into callers (check() fails open only on internal errors).
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..db import db_session, utc_now

_log = logging.getLogger("jivvy.budgets")

SETTING_KEY = "budgets"
META_KEY = "colab_sessions_meta"
DEFAULTS: dict[str, Any] = {
    "colab_cu_per_day": 15.0,
    "colab_max_session_h": 3.0,
    "colab_cycle_cu": None,
    "colab_cycle_reset_day": None,
    "auto_agent_turns_per_day": 30,
    "untracked_job_max_h": 6.0,
    "boost_pct": 50.0,
}
HARD_BOUNDS = {
    "colab_cu_per_day": 60.0,
    "colab_max_session_h": 12.0,
    "auto_agent_turns_per_day": 150,
    "untracked_job_max_h": 24.0,
}
KINDS = ("colab", "agent_turn")
BOOST_KIND_ALIAS = {"colab": "colab", "agent": "agent_turn", "agent_turn": "agent_turn"}
USAGE_EVERY_S = 600

SCHEMA = """
CREATE TABLE IF NOT EXISTS budget_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    amount REAL NOT NULL DEFAULT 0,
    purpose TEXT NOT NULL DEFAULT '',
    ref TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS budget_colab_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    balance REAL,
    rate_per_h REAL,
    active INTEGER,
    created_at TEXT NOT NULL
);
"""


def _conn_init(conn) -> None:
    conn.executescript(SCHEMA)


# ---------------------------------------------------------------- settings
def _read_json(key: str, default: Any) -> Any:
    try:
        with db_session() as conn:
            row = conn.execute("SELECT value_json FROM lab_settings WHERE key = ?", (key,)).fetchone()
        if row:
            return json.loads(row["value_json"])
    except Exception:
        pass
    return default


def _write_json(key: str, value: Any) -> None:
    with db_session() as conn:
        conn.execute("INSERT OR REPLACE INTO lab_settings (key, value_json) VALUES (?, ?)", (key, json.dumps(value)))


def get_settings() -> dict[str, Any]:
    s = dict(DEFAULTS)
    saved = _read_json(SETTING_KEY, {})
    if isinstance(saved, dict):
        s.update({k: saved[k] for k in DEFAULTS if k in saved})
    for k, hi in HARD_BOUNDS.items():  # re-clamp in case the DB was edited by hand
        try:
            s[k] = min(float(s[k]), float(hi)) if k != "auto_agent_turns_per_day" else min(int(s[k]), int(hi))
        except (TypeError, ValueError):
            s[k] = DEFAULTS[k]
    return s


def validate(new: dict[str, Any]) -> str | None:
    for k, hi in HARD_BOUNDS.items():
        v = new.get(k)
        if v is None or isinstance(v, bool) or not isinstance(v, (int, float)):
            return f"{k} must be a number"
        if not (0 < v <= hi):
            return f"{k} must be > 0 and <= {hi:g} (hard bound)"
    v = new.get("colab_cycle_cu")
    if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not (0 < v <= 5000)):
        return "colab_cycle_cu must be null or 0 < x <= 5000"
    v = new.get("colab_cycle_reset_day")
    if v is not None and (isinstance(v, bool) or not isinstance(v, int) or not (1 <= v <= 28)):
        return "colab_cycle_reset_day must be null or an integer 1-28"
    v = new.get("boost_pct")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not (0 <= v <= 100):
        return "boost_pct must be 0-100"
    return None


def save_settings(new: dict[str, Any]) -> None:
    _write_json(SETTING_KEY, {k: new[k] for k in DEFAULTS})


# ---------------------------------------------------------------- push helper
def _push(title: str, message: str, priority: str = "default", dedupe_key: str | None = None, dedupe_s: int = 300) -> None:
    try:
        from .notify import push  # type: ignore

        push(title, message[:200], priority=priority, dedupe_key=dedupe_key, dedupe_s=dedupe_s)
    except Exception:
        pass


# ---------------------------------------------------------------- time helpers
def _today_start_utc() -> str:
    local = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    return local.astimezone(timezone.utc).isoformat()


# ---------------------------------------------------------------- ledger
def record(kind: str, amount: float, purpose: str = "", ref: str = "") -> None:
    try:
        with db_session() as conn:
            _conn_init(conn)
            conn.execute(
                "INSERT INTO budget_ledger (kind, amount, purpose, ref, created_at) VALUES (?, ?, ?, ?, ?)",
                (kind, float(amount), purpose[:500], ref[:200], utc_now()),
            )
    except Exception:
        _log.exception("budget ledger write failed")


def recent_ledger(n: int = 30) -> list[dict[str, Any]]:
    try:
        with db_session() as conn:
            _conn_init(conn)
            return [dict(r) for r in conn.execute("SELECT * FROM budget_ledger ORDER BY id DESC LIMIT ?", (n,)).fetchall()]
    except Exception:
        return []


def _today_rows(kind: str, include_user: bool = False) -> list[dict[str, Any]]:
    with db_session() as conn:
        _conn_init(conn)
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM budget_ledger WHERE kind = ? AND created_at >= ? ORDER BY id", (kind, _today_start_utc())
        ).fetchall()]
    if kind == "agent_turn" and not include_user:
        rows = [r for r in rows if r.get("ref") != "user"]
    return rows


def today_boosts() -> list[dict[str, Any]]:
    out = []
    for r in _today_rows("boost"):
        m = re.match(r"\[(\w+)\]\s*(.*)", r["purpose"] or "", re.S)
        out.append({"kind": m.group(1) if m else "?", "evidence": m.group(2) if m else r["purpose"],
                    "ref": r["ref"], "pct": r["amount"], "at": r["created_at"]})
    return out


# ---------------------------------------------------------------- colab usage
def colab_bin() -> str | None:
    env = os.environ.get("JIVVY_COLAB_BIN")
    if env:
        return env if os.path.exists(env) else shutil.which(env)
    home = os.path.expanduser("~/.local/bin/colab")
    return home if os.path.exists(home) else shutil.which("colab")


_USAGE_RE = {
    "balance": re.compile(r"Current balance:\s*([\d.,]+)", re.I),
    "rate_per_h": re.compile(r"Usage rate:\s*([\d.,]+)\s*/\s*hr", re.I),
    "active": re.compile(r"Active assignments:\s*(\d+)", re.I),
}


def parse_usage(text: str) -> dict[str, Any] | None:
    out: dict[str, Any] = {}
    for k, rx in _USAGE_RE.items():
        m = rx.search(text or "")
        if m:
            out[k] = int(m.group(1)) if k == "active" else float(m.group(1).replace(",", ""))
    return out if "balance" in out else None


_last_usage_at = 0.0


def colab_usage(force: bool = False, max_age: float | None = None) -> dict[str, Any] | None:
    """Run `colab usage` (free) at most every max_age s (default 10 min) unless forced; store a snapshot."""
    global _last_usage_at
    now = time.time()
    if not force and now - _last_usage_at < (USAGE_EVERY_S if max_age is None else max_age):
        return last_snapshot()
    binp = colab_bin()
    if not binp:
        return last_snapshot()
    _last_usage_at = now
    try:
        r = subprocess.run([binp, "usage"], capture_output=True, text=True, timeout=30, errors="replace")
        snap = parse_usage((r.stdout or "") + "\n" + (r.stderr or ""))
    except Exception:
        return last_snapshot()
    if not snap:
        return last_snapshot()
    try:
        with db_session() as conn:
            _conn_init(conn)
            conn.execute(
                "INSERT INTO budget_colab_snapshots (balance, rate_per_h, active, created_at) VALUES (?, ?, ?, ?)",
                (snap.get("balance"), snap.get("rate_per_h", 0.0), snap.get("active", 0), utc_now()),
            )
            conn.execute("DELETE FROM budget_colab_snapshots WHERE id < (SELECT MAX(id) FROM budget_colab_snapshots) - 2000")
    except Exception:
        _log.exception("snapshot write failed")
    return last_snapshot()


def last_snapshot() -> dict[str, Any] | None:
    try:
        with db_session() as conn:
            _conn_init(conn)
            r = conn.execute("SELECT * FROM budget_colab_snapshots ORDER BY id DESC LIMIT 1").fetchone()
        return dict(r) if r else None
    except Exception:
        return None


def colab_spent_today() -> float:
    """Sum of balance decreases between consecutive snapshots today (increases = top-ups, ignored)."""
    try:
        with db_session() as conn:
            _conn_init(conn)
            prev = conn.execute(
                "SELECT balance FROM budget_colab_snapshots WHERE created_at < ? ORDER BY id DESC LIMIT 1", (_today_start_utc(),)
            ).fetchone()
            rows = conn.execute(
                "SELECT balance FROM budget_colab_snapshots WHERE created_at >= ? ORDER BY id", (_today_start_utc(),)
            ).fetchall()
        bals = [r["balance"] for r in rows if r["balance"] is not None]
        if prev and prev["balance"] is not None:
            bals.insert(0, prev["balance"])
        return round(sum(max(0.0, a - b) for a, b in zip(bals, bals[1:])), 3)
    except Exception:
        # Do NOT report 0 on error (that would look like "nothing spent"). Callers fall back to the ledger estimate.
        _log.exception("colab_spent_today failed")
        raise


SNAP_FRESH_S = 900


def snapshot_age_s(snap: dict[str, Any] | None) -> float | None:
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(snap["created_at"])).total_seconds()
    except Exception:
        return None


def colab_usage_parts() -> dict[str, Any]:
    """Real (CLI-measured) spend, ledger estimate, and the number the gate uses."""
    est = sum(float(r["amount"]) for r in _today_rows("colab"))  # if this fails too, check() fails closed
    try:
        real: float | None = colab_spent_today()
    except Exception:
        real = None
    snap = last_snapshot()
    age = snapshot_age_s(snap)
    idle_fresh = bool(snap and age is not None and age < SNAP_FRESH_S and int(snap.get("active") or 0) == 0)
    if idle_fresh and real is not None:
        used, source = real, "cli"
    else:
        used, source = max(real or 0.0, est), ("cli" if real is not None and snap and age is not None and age < SNAP_FRESH_S else "estimate")
    return {"used": round(used, 3), "real": real, "est": round(est, 3), "source": source}


def colab_used_today() -> float:
    """Gate number: real spend only when a fresh snapshot shows nothing running; else max(real, estimate)."""
    return colab_usage_parts()["used"]


# ---------------------------------------------------------------- caps
def _days_until_reset(day: int) -> int:
    today = datetime.now().date()
    y, m = today.year, today.month
    if today.day >= day:
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return max(1, (datetime(y, m, day).date() - today).days)


def _boost_pct_today(kind: str) -> float:
    total = 0.0
    for b in today_boosts():
        if BOOST_KIND_ALIAS.get(b["kind"]) == kind:
            total += float(b["pct"])
    return total


def base_cap(kind: str, s: dict[str, Any] | None = None) -> float:
    s = s or get_settings()
    return float(s["colab_cu_per_day"] if kind == "colab" else s["auto_agent_turns_per_day"])


def effective_daily_cap(kind: str) -> float:
    s = get_settings()
    base = base_cap(kind, s)
    cap = base
    if kind == "colab" and s.get("colab_cycle_cu") and s.get("colab_cycle_reset_day"):
        days = _days_until_reset(int(s["colab_cycle_reset_day"]))
        if days <= 3:  # use it or lose it
            snap = last_snapshot()
            remaining = float(snap["balance"]) if snap and snap.get("balance") is not None else float(s["colab_cycle_cu"])
            remaining = min(remaining, float(s["colab_cycle_cu"]))
            cap = max(base, remaining / days)
    cap += base * _boost_pct_today(kind) / 100.0
    hard = HARD_BOUNDS["colab_cu_per_day"] if kind == "colab" else HARD_BOUNDS["auto_agent_turns_per_day"]
    return round(min(cap, float(hard)), 2)


def used_today(kind: str) -> float:
    return colab_used_today() if kind == "colab" else float(len(_today_rows("agent_turn")))


def check(kind: str, amount: float = 1) -> dict[str, Any]:
    try:
        used, cap = used_today(kind), effective_daily_cap(kind)
        remaining = max(0.0, cap - used)
        ok = used + float(amount) <= cap + 1e-9
        reason = "" if ok else f"{kind} budget: {used:g} used + {amount:g} requested > {cap:g} cap today"
        return {"allowed": ok, "used": used, "cap": cap, "remaining": round(remaining, 3), "reason": reason}
    except Exception as exc:
        _log.exception("budget check failed")
        return {"allowed": False, "used": 0, "cap": 0, "remaining": 0,
                "reason": f"{kind} budget check failed ({type(exc).__name__}); refusing (fail closed)"}


# ---------------------------------------------------------------- boost
def _consume_boost_approval(approval_id: int | None) -> bool:
    """A second same-day boost needs proof: a 'budget_boost' approval the HUMAN approved
    (desktop dialog or PIN-protected app) in the last 15 min, usable once. A bare flag is not trusted."""
    if not approval_id:
        return False
    try:
        with db_session() as conn:
            row = conn.execute("SELECT kind, status, decided_via, decided_at FROM approvals WHERE id = ?", (int(approval_id),)).fetchone()
            if not row or row["kind"] != "budget_boost" or row["status"] != "approved" or row["decided_via"] not in ("desktop", "app"):
                return False
            when = datetime.fromisoformat(str(row["decided_at"]).replace("Z", "+00:00"))
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            if (datetime.now(timezone.utc) - when).total_seconds() > 900:
                return False
            if conn.execute("SELECT 1 FROM budget_ledger WHERE kind = 'boost' AND ref LIKE ?", (f"%approval#{int(approval_id)}%",)).fetchone():
                return False  # already used
        return True
    except Exception:
        return False

_EXP_RE = re.compile(r"\bexp(?:eriment)?\s*#?\s*\d+", re.I)
_METRIC_RE = re.compile(r"\b(loss|acc(?:uracy)?|perplexity|ppl|f1|bleu|rouge|auc|score|metric|val_\w+|eval_\w+)\b", re.I)


def boost(kind: str, evidence: str, ref: str, approval_id: int | None = None) -> dict[str, Any]:
    """Raise today's cap by boost_pct. Returns {ok, error?, needs_approval?, ...}."""
    k = BOOST_KIND_ALIAS.get(kind)
    if not k:
        return {"ok": False, "error": "kind must be colab or agent"}
    evidence, ref = (evidence or "").strip(), (ref or "").strip()
    if len(evidence) < 40:
        return {"ok": False, "error": "evidence must be at least 40 characters (metric trend / experiment id)"}
    if not (_EXP_RE.search(ref + " " + evidence) or _METRIC_RE.search(evidence)):
        return {"ok": False, "error": "evidence must reference an experiment id (exp#N) or a metric"}
    already = [b for b in today_boosts() if BOOST_KIND_ALIAS.get(b["kind"]) == k]
    approved = bool(already) and _consume_boost_approval(approval_id)
    if already and not approved:
        return {"ok": False, "needs_approval": True, "error": f"a {kind} boost was already used today; a second one needs approval (labctl approve)"}
    pct = float(get_settings()["boost_pct"])
    label = "colab" if k == "colab" else "agent"
    record("boost", pct, f"[{label}] {evidence}", f"{ref} approval#{approval_id}" if approved else ref)
    _push("Lab budget boosted", f"AI boosted its {label} budget today (+{pct:g}%). Reason in Watchdogs.", priority="high",
          dedupe_key=f"boost-{label}-{already and 2 or 1}", dedupe_s=3600)
    try:
        from .watchdog import record_watchdog_event

        record_watchdog_event("warn", "budget_boost", f"{label} budget +{pct:g}% today ({ref or 'no ref'}): {evidence[:200]}", "boosted")
    except Exception:
        pass
    return {"ok": True, "kind": label, "pct": pct, "cap": effective_daily_cap(k)}


# ---------------------------------------------------------------- near-reset nudges
def maybe_push_unused_budget() -> None:
    """Gentle nudge once a day near cycle reset when Colab budget would otherwise go unused."""
    try:
        s = get_settings()
        if s.get("colab_cycle_cu") and s.get("colab_cycle_reset_day") and _days_until_reset(int(s["colab_cycle_reset_day"])) <= 3:
            snap = last_snapshot()
            if snap and snap.get("balance") and float(snap["balance"]) > 0.3 * float(s["colab_cycle_cu"]):
                _push("Colab budget resets soon", "Unused compute units will expire; daily limit raised so the AI can use them.",
                      dedupe_key="colab-reset-nudge", dedupe_s=86400)
    except Exception:
        pass


# ---------------------------------------------------------------- state for API/guards
def colab_meta() -> dict[str, Any]:
    d = _read_json(META_KEY, {})
    return d if isinstance(d, dict) else {}


def set_colab_meta(meta: dict[str, Any]) -> None:
    _write_json(META_KEY, meta)


def summary() -> dict[str, Any]:
    snap = last_snapshot()
    parts = colab_usage_parts()
    real = parts["real"]
    return {
        "colab_cu_spent_real": real if (real is not None and snap) else None,
        "colab_cu_pending_est": parts["est"],
        "colab_usage_source": parts["source"] if snap else "estimate",
        "colab_cu_used": used_today("colab"), "colab_cu_cap": effective_daily_cap("colab"),
        "agent_turns_used": int(used_today("agent_turn")), "agent_turns_cap": effective_daily_cap("agent_turn"),
        "boosts": today_boosts(),
        "colab": {
            "balance": snap.get("balance") if snap else None, "rate_per_h": snap.get("rate_per_h") if snap else None,
            "active": snap.get("active") if snap else None, "last_snapshot_at": snap.get("created_at") if snap else None,
        },
    }
