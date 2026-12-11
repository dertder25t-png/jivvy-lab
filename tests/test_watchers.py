from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.db import db_session, utc_now
from backend.app.main import app
from backend.app.services import watchdog

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import labctl  # noqa: E402


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def _exp(client, headers=None):
    r = client.post("/api/experiments", json={"title": "w"}, headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()


def _set(exp_id, **cols):
    sets = ", ".join(f"{k}=?" for k in cols)
    with db_session() as conn:
        conn.execute(f"UPDATE experiments SET {sets} WHERE id=?", (*cols.values(), exp_id))


def _notify_state(exp_id):
    with db_session() as conn:
        return conn.execute("SELECT notify_state FROM experiments WHERE id=?", (exp_id,)).fetchone()["notify_state"]


def _watcher(client, **kw):
    body = {"name": "w", "prompt": "p", "watch_type": "experiment", "interval_s": 10, **kw}
    r = client.post("/api/watchers", json=body, headers=kw.pop("headers", {}))
    assert r.status_code == 200, r.text
    return r.json()


def _force_due(wid):
    with db_session() as conn:
        conn.execute("UPDATE agent_watchers SET last_checked_at = '' WHERE id=?", (wid,))


def _add_msg(session_id, ts):
    with db_session() as conn:
        conn.execute(
            "INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at) "
            "VALUES (?, 'user', 'hi', '{}', 'none', ?)",
            (session_id, ts),
        )


def test_watcher_binding_headers_explicit_and_fallback(client):
    r = client.post(
        "/api/watchers",
        json={"name": "a", "prompt": "p"},
        headers={"X-Jivvy-Session": "chat-hdr", "X-Jivvy-Agent": "claude"},
    )
    assert (r.json()["session_id"], r.json()["agent"]) == ("chat-hdr", "claude")
    r = client.post(
        "/api/watchers",
        json={"name": "b", "prompt": "p", "session_id": "chat-explicit", "agent": "gemini"},
        headers={"X-Jivvy-Session": "chat-hdr", "X-Jivvy-Agent": "claude"},
    )
    assert (r.json()["session_id"], r.json()["agent"]) == ("chat-explicit", "gemini")
    _add_msg("default", "9999-12-31T00:00:02")
    _add_msg("chat-latest", "9999-12-31T00:00:01")
    r = client.post("/api/watchers", json={"name": "c", "prompt": "p"})
    assert (r.json()["session_id"], r.json()["agent"]) == ("chat-latest", "claude")


def test_experiment_origin_from_headers(client):
    e = _exp(client, {"X-Jivvy-Session": "chat-o", "X-Jivvy-Agent": "claude"})
    assert (e["origin_session_id"], e["origin_agent"], e["notify_state"]) == ("chat-o", "claude", "")


def test_done_fires_on_already_final_not_running(client):
    e = _exp(client)
    w = _watcher(client, target=str(e["id"]), oneshot=True, session_id="chat-d", agent="claude")
    _set(e["id"], status="queued")
    calls = []
    watchdog.evaluate_watchers(on_trigger=lambda wd, reason: calls.append((wd["id"], reason)))
    assert not [c for c in calls if c[0] == w["id"]]
    _set(e["id"], status="completed", metrics_json='{"acc": 0.9}', error_message="")
    _force_due(w["id"])
    watchdog.evaluate_watchers(on_trigger=lambda wd, reason: calls.append((wd["id"], reason)))
    mine = [c for c in calls if c[0] == w["id"]]
    assert len(mine) == 1 and "completed" in mine[0][1] and "acc" in mine[0][1]
    # already-final at first check
    e2 = _exp(client)
    _set(e2["id"], status="failed", error_message="boom")
    w2 = _watcher(client, target=str(e2["id"]), session_id="chat-d", agent="claude")
    calls.clear()
    watchdog.evaluate_watchers(on_trigger=lambda wd, reason: calls.append((wd["id"], reason)))
    mine = [c for c in calls if c[0] == w2["id"]]
    assert len(mine) == 1 and "boom" in mine[0][1]
    _force_due(w2["id"])
    watchdog.evaluate_watchers(on_trigger=lambda wd, reason: calls.append((wd["id"], reason)))
    assert len([c for c in calls if c[0] == w2["id"]]) == 1  # non-oneshot does not refire


def test_any_keeps_status_change_behaviour(client):
    e = _exp(client)
    w = _watcher(client, target=str(e["id"]), trigger_pattern="any", session_id="chat-a", agent="claude")
    calls = []
    cb = lambda wd, reason: calls.append((wd["id"], reason))
    watchdog.evaluate_watchers(on_trigger=cb)  # records baseline, no fire
    assert not [c for c in calls if c[0] == w["id"]]
    _set(e["id"], status="running")
    _force_due(w["id"])
    watchdog.evaluate_watchers(on_trigger=cb)
    assert [c for c in calls if c[0] == w["id"]]


def test_auto_notify_sends_once_retries_when_busy(client):
    e = _exp(client, {"X-Jivvy-Session": "chat-n", "X-Jivvy-Agent": "claude"})
    _set(e["id"], status="completed")
    state = {"ok": False}
    calls = []

    def cb(wd, reason):
        calls.append(wd)
        return state["ok"]

    watchdog.notify_finished_experiments(on_trigger=cb)
    assert _notify_state(e["id"]) == ""
    state["ok"] = True
    watchdog.notify_finished_experiments(on_trigger=cb)
    assert _notify_state(e["id"]) == "sent"
    n = len([c for c in calls if c["id"] == f"exp-auto-{e['id']}"])
    assert n == 2
    watchdog.notify_finished_experiments(on_trigger=cb)
    assert len([c for c in calls if c["id"] == f"exp-auto-{e['id']}"]) == 2
    last = [c for c in calls if c["id"] == f"exp-auto-{e['id']}"][-1]
    assert last["session_id"] == "chat-n" and last["agent"] == "claude" and last["permission_mode"] == "auto"


def test_auto_notify_skips_old_rows_and_watcher_covered(client):
    old = _exp(client)
    _set(old["id"], status="completed", origin_session_id="")
    cov = _exp(client, {"X-Jivvy-Session": "chat-c", "X-Jivvy-Agent": "claude"})
    _set(cov["id"], status="completed")
    _watcher(client, target=str(cov["id"]), session_id="chat-c", agent="claude")
    calls = []
    watchdog.notify_finished_experiments(on_trigger=lambda wd, r: calls.append(wd["id"]) or True)
    assert f"exp-auto-{old['id']}" not in calls and f"exp-auto-{cov['id']}" not in calls
    assert _notify_state(old["id"]) == "" and _notify_state(cov["id"]) == "watcher"


def test_periodic_watcher_does_not_fire_right_after_creation(client, monkeypatch):
    monkeypatch.setattr(watchdog, "get_telemetry_snapshot", lambda: {"temps": {}})
    w = _watcher(client, watch_type="periodic", interval_s=86400)
    _force_due(w["id"])
    calls = []
    watchdog.evaluate_watchers(on_trigger=lambda wd, r: calls.append(wd["id"]) or True)
    assert w["id"] not in calls


def test_periodic_watcher_fires_once_created_at_is_older_than_interval(client, monkeypatch):
    monkeypatch.setattr(watchdog, "get_telemetry_snapshot", lambda: {"temps": {}})
    w = _watcher(client, watch_type="periodic", interval_s=3600)
    old = (datetime.now(timezone.utc) - timedelta(seconds=7200)).isoformat()
    with db_session() as conn:
        conn.execute("UPDATE agent_watchers SET created_at=? WHERE id=?", (old, w["id"]))
    _force_due(w["id"])
    calls = []
    watchdog.evaluate_watchers(on_trigger=lambda wd, r: calls.append(wd["id"]) or True)
    assert w["id"] in calls


def test_watch_id_parser_accepts_w_prefix_and_plain_ints():
    assert labctl._watch_id("15") == 15
    assert labctl._watch_id("w15") == 15
    assert labctl._watch_id("W15") == 15
    with pytest.raises(argparse.ArgumentTypeError):
        labctl._watch_id("abc")

def test_auto_notify_not_suppressed_by_spent_oneshot_watcher(client):
    # A one-shot 'any' watcher that already fired on 'running' cannot deliver the result.
    e = _exp(client, {"X-Jivvy-Session": "chat-s", "X-Jivvy-Agent": "claude"})
    w = _watcher(client, target=str(e["id"]), session_id="chat-s", agent="claude", trigger_pattern="any", oneshot=True)
    with db_session() as conn:
        conn.execute(
            "UPDATE agent_watchers SET enabled = 0, last_state = ?, last_triggered_at = ? WHERE id = ?",
            (f"{e['id']}:running", utc_now(), w["id"]),
        )
    _set(e["id"], status="completed")
    calls = []
    watchdog.notify_finished_experiments(on_trigger=lambda wd, r: calls.append(wd["id"]) or True)
    assert f"exp-auto-{e['id']}" in calls
    assert _notify_state(e["id"]) == "sent"


def test_auto_notify_skipped_when_spent_watcher_delivered_final_state(client):
    e = _exp(client, {"X-Jivvy-Session": "chat-d", "X-Jivvy-Agent": "claude"})
    w = _watcher(client, target=str(e["id"]), session_id="chat-d", agent="claude", oneshot=True)
    with db_session() as conn:
        conn.execute(
            "UPDATE agent_watchers SET enabled = 0, last_state = ?, last_triggered_at = ? WHERE id = ?",
            (f"done:{e['id']}:completed", utc_now(), w["id"]),
        )
    _set(e["id"], status="completed")
    calls = []
    watchdog.notify_finished_experiments(on_trigger=lambda wd, r: calls.append(wd["id"]) or True)
    assert f"exp-auto-{e['id']}" not in calls
    assert _notify_state(e["id"]) == "watcher"
