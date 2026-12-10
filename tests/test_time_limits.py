from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend.app.db import db_session, utc_now
from backend.app.main import app
from backend.app.services import watchdog


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def _create(client, **kw):
    r = client.post("/api/experiments", json={"title": "tl", **kw})
    assert r.status_code == 200, r.text
    return r.json()


def _make_running(exp_id, elapsed_s):
    started = (datetime.now(timezone.utc) - timedelta(seconds=elapsed_s)).isoformat()
    with db_session() as conn:
        conn.execute("UPDATE experiments SET status='running', started_at=? WHERE id=?", (started, exp_id))


def _status(exp_id):
    with db_session() as conn:
        return conn.execute("SELECT status FROM experiments WHERE id=?", (exp_id,)).fetchone()["status"]


def _events(t):
    with db_session() as conn:
        return conn.execute("SELECT * FROM watchdog_events WHERE event_type=?", (t,)).fetchall()


def test_create_with_limits_and_effective(client):
    e = _create(client, max_runtime_s=7200, stall_timeout_s=0, limits_reason="3 tests at once")
    assert e["effective_max_runtime_s"] == 7200 and e["effective_stall_timeout_s"] == 0
    assert "3 tests at once" in e["limits_note"]
    d = _create(client)
    assert d["effective_max_runtime_s"] == 300 and d["max_runtime_s"] is None


def test_patch_while_running_and_event(client):
    e = _create(client)
    _make_running(e["id"], 10)
    r = client.patch(f"/api/experiments/{e['id']}/limits", json={"max_runtime_s": 3600, "reason": "slower under load"})
    assert r.status_code == 200
    j = r.json()
    assert j["effective_max_runtime_s"] == 3600 and "slower under load" in j["limits_note"]
    assert client.get(f"/api/experiments/{e['id']}").json()["effective_max_runtime_s"] == 3600
    assert any(x["severity"] == "info" for x in _events("limits_changed"))


def test_validation(client):
    e = _create(client)
    p = f"/api/experiments/{e['id']}/limits"
    assert client.patch(p, json={"max_runtime_s": 60, "reason": " "}).status_code == 422
    assert client.patch(p, json={"max_runtime_s": -1, "reason": "x"}).status_code == 422
    assert client.patch(p, json={"max_runtime_s": 7 * 86400 + 1, "reason": "x"}).status_code == 422
    assert client.patch(p, json={"reason": "x"}).status_code == 422
    assert client.patch("/api/experiments/999999/limits", json={"max_runtime_s": 5, "reason": "x"}).status_code == 404
    assert client.post("/api/experiments", json={"title": "t", "stall_timeout_s": -5}).status_code == 422
    with db_session() as conn:
        conn.execute("UPDATE experiments SET status='completed' WHERE id=?", (e["id"],))
    assert client.patch(p, json={"max_runtime_s": 60, "reason": "x"}).status_code == 409


def test_watchdog_runtime_override_and_zero(client, monkeypatch):
    monkeypatch.setattr(watchdog, "cancel_experiment", lambda i: _set(i, "cancelled"))
    monkeypatch.setattr(watchdog, "check_stuck_experiments", lambda *a, **k: [])

    def _set(i, st):
        with db_session() as conn:
            conn.execute("UPDATE experiments SET status=? WHERE id=?", (st, i))

    over = _create(client)  # budget 300, elapsed 400 -> cancelled
    _make_running(over["id"], 400)
    ext = _create(client, max_runtime_s=1000)  # override keeps it alive
    _make_running(ext["id"], 400)
    nocap = _create(client, max_runtime_s=0)
    _make_running(nocap["id"], 10**6)
    watchdog.run_watchdog_check()
    assert _status(over["id"]) == "cancelled"
    assert _status(ext["id"]) == "running"
    assert _status(nocap["id"]) == "running"


def test_limit_approaching_fires_once(client, monkeypatch):
    monkeypatch.setattr(watchdog, "cancel_experiment", lambda i: None)
    e = _create(client, max_runtime_s=1000)
    _make_running(e["id"], 950)
    watchdog.run_watchdog_check()
    watchdog.run_watchdog_check()
    ev = [x for x in _events("limit_approaching") if f"Exp #{e['id']} " in x["message"]]
    assert len(ev) == 1 and ev[0]["severity"] == "warn" and "labctl exp limits" in ev[0]["message"]


def test_stall_override(client, tmp_path, monkeypatch):
    import os
    log = tmp_path / "l.log"
    log.write_text("x")
    e = _create(client, stall_timeout_s=0)
    _make_running(e["id"], 5)
    with db_session() as conn:
        conn.execute("UPDATE experiments SET pid=?, log_path=? WHERE id=?", (os.getpid(), str(log), e["id"]))
    monkeypatch.setattr(watchdog, "pid_is_alive", lambda pid, sp="": True)
    out = watchdog.check_stuck_experiments(now_ts=os.stat(log).st_mtime + 10**6)
    assert not out and _status(e["id"]) == "running"
