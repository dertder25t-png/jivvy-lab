from __future__ import annotations

from typing import Any

from .watchdog import record_watchdog_event


def log_approval_event(body: dict[str, Any]) -> dict[str, Any]:
    kind = str(body.get("kind") or "approve")[:40]
    summary = " ".join(str(body.get("summary") or "").split())[:300]
    outcome = str(body.get("outcome") or "requested")[:40]
    sev = "info" if outcome in ("approved", "requested") else "warn"
    ok = record_watchdog_event(sev, f"approval_{outcome}", f"[{kind}] {summary}", action_taken=outcome)
    return {"logged": bool(ok)}


# ---------------- pending approvals (desktop + web app) ----------------
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone

from ..db import db_session, utc_now

PIN_KEY = "approval_pin"
LOCK_KEY = "approval_pin_lock"
MAX_FAILS = 5
FAIL_WINDOW_S = 600
LOCK_S = 600


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _setting_get(conn, key: str) -> Any:
    row = conn.execute("SELECT value_json FROM lab_settings WHERE key=?", (key,)).fetchone()
    if not row:
        return None
    try:
        return json.loads(row["value_json"])
    except ValueError:
        return None


def _setting_set(conn, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO lab_settings (key, value_json) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
        (key, json.dumps(value)),
    )


def _hash_pin(pin: str, salt: bytes) -> str:
    return hashlib.scrypt(pin.encode(), salt=salt, n=2**14, r=8, p=1).hex()


def set_pin(pin: str) -> None:
    """Store a new PIN (used by the laptop CLI only; no HTTP endpoint)."""
    salt = secrets.token_bytes(16)
    with db_session() as conn:
        _setting_set(conn, PIN_KEY, {"salt": salt.hex(), "hash": _hash_pin(pin, salt)})
        _setting_set(conn, LOCK_KEY, {"fails": [], "locked_until": None})


def _check_pin(conn, pin: str) -> bool:
    rec = _setting_get(conn, PIN_KEY)
    if not rec:
        return False
    try:
        calc = _hash_pin(pin, bytes.fromhex(rec["salt"]))
    except Exception:
        return False
    return hmac.compare_digest(calc, rec["hash"])


def verify_pin(pin: str) -> bool:
    with db_session() as conn:
        return _check_pin(conn, pin)


def pin_state() -> dict[str, Any]:
    with db_session() as conn:
        is_set = _setting_get(conn, PIN_KEY) is not None
        lock = _setting_get(conn, LOCK_KEY) or {}
    until = lock.get("locked_until")
    if until and datetime.fromisoformat(until) <= _now():
        until = None
    return {"pin_set": is_set, "locked_until": until}


def _row(r, now: datetime) -> dict[str, Any]:
    d = dict(r)
    left = 0
    if d["status"] == "pending":
        left = max(0, int((datetime.fromisoformat(d["expires_at"]) - now).total_seconds()))
    d["seconds_left"] = left
    return d


def _expire_stale(conn) -> list[dict[str, Any]]:
    now = utc_now()
    rows = conn.execute(
        "SELECT * FROM approvals WHERE status='pending' AND expires_at <= ?", (now,)
    ).fetchall()
    for r in rows:
        conn.execute(
            "UPDATE approvals SET status='expired', decided_via='timeout', decided_at=? WHERE id=? AND status='pending'",
            (now, r["id"]),
        )
    return [dict(r) for r in rows]


def _log(kind: str, summary: str, outcome: str, via: str) -> None:
    try:
        log_approval_event({"kind": kind, "summary": f"{summary} (via {via})", "outcome": outcome})
    except Exception:
        pass


def _expire_and_log() -> None:
    with db_session() as conn:
        expired = _expire_stale(conn)
    for r in expired:
        _log(r["kind"], r["summary"], "timeout", "timeout")
        try:
            from .notify import push

            push(title="Jivvy: approval expired", message="An approval request expired",
                 priority="low", dedupe_key=f"approval-exp-{r['id']}")
        except Exception:
            pass


def create_approval(kind: str, summary: str, detail: str, command: str, timeout_s: int) -> dict[str, Any]:
    _expire_and_log()
    now = _now()
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO approvals (kind, summary, detail, command, status, created_at, expires_at) "
            "VALUES (?,?,?,?, 'pending', ?, ?)",
            (kind[:40], summary[:300], detail[:4000], command[:2000], now.isoformat(),
             (now + timedelta(seconds=timeout_s)).isoformat()),
        )
        r = conn.execute("SELECT * FROM approvals WHERE id=?", (cur.lastrowid,)).fetchone()
    _log(r["kind"], r["summary"], "requested", "app")
    try:
        from .notify import push

        push(title="Jivvy: approval needed",
             message=f"{r['kind']}: approval waiting (expires in {max(1, round(timeout_s / 60))} min). Open the app to approve or deny.",
             priority="high", tags=["warning"], dedupe_key=f"approval-{r['id']}")
    except Exception:
        pass
    return _row(r, now)


def list_approvals(status: str = "pending", limit: int = 50) -> list[dict[str, Any]]:
    _expire_and_log()
    with db_session() as conn:
        if status == "all":
            rows = conn.execute("SELECT * FROM approvals ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM approvals WHERE status='pending' ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
    now = _now()
    return [_row(r, now) for r in rows]


def get_approval(aid: int) -> dict[str, Any] | None:
    _expire_and_log()
    with db_session() as conn:
        r = conn.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
    return _row(r, _now()) if r else None


class DecideError(Exception):
    def __init__(self, code: int, detail: str):
        self.code, self.detail = code, detail


def decide_approval(aid: int, decision: str, via: str, pin: str | None, is_local: bool) -> dict[str, Any]:
    if via == "desktop" and not is_local:
        raise DecideError(403, "Desktop decisions are only accepted from the laptop itself")
    _expire_and_log()
    now = _now()
    with db_session() as conn:
        r = conn.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
        if not r:
            raise DecideError(404, "Approval not found")
        if r["status"] != "pending":
            raise DecideError(409, f"Approval is already {r['status']}")
        if via == "app" and decision == "approve":
            lock = _setting_get(conn, LOCK_KEY) or {"fails": [], "locked_until": None}
            until = lock.get("locked_until")
            if until and datetime.fromisoformat(until) > now:
                raise DecideError(423, f"Too many wrong PINs. Locked until {until}")
            if _setting_get(conn, PIN_KEY) is None:
                raise DecideError(409, "No approval PIN set. On the laptop run: python3 backend/labctl.py approvals set-pin")
            if not _check_pin(conn, pin or ""):
                cutoff = now - timedelta(seconds=FAIL_WINDOW_S)
                fails = [f for f in lock.get("fails", []) if datetime.fromisoformat(f) > cutoff]
                fails.append(now.isoformat())
                locked = None
                if len(fails) >= MAX_FAILS:
                    locked = (now + timedelta(seconds=LOCK_S)).isoformat()
                    fails = []
                _setting_set(conn, LOCK_KEY, {"fails": fails, "locked_until": locked})
                conn.commit()
                if locked:
                    raise DecideError(423, f"Too many wrong PINs. Locked until {locked}")
                raise DecideError(403, "Wrong PIN")
            _setting_set(conn, LOCK_KEY, {"fails": [], "locked_until": None})
        status = "approved" if decision == "approve" else "denied"
        conn.execute(
            "UPDATE approvals SET status=?, decided_via=?, decided_at=? WHERE id=?",
            (status, via, now.isoformat(), aid),
        )
        r = conn.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
    _log(r["kind"], r["summary"], status, via)
    return _row(r, now)
