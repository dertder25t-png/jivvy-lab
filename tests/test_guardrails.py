from __future__ import annotations

import asyncio
import os
import time
from collections import namedtuple

import pytest
from fastapi.testclient import TestClient

from backend.app.db import db_session, utc_now
from backend.app.main import app
from backend.app.services import controller, keep_awake, watchdog

Usage = namedtuple("Usage", "total used free")


def _insert_running(pid, log_path="", started_at=None) -> int:
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO experiments (title, script_path, status, pid, log_path, created_at, started_at)"
            " VALUES ('guard', 'experiments/guard_dummy.py', 'running', ?, ?, ?, ?)",
            (pid, str(log_path), utc_now(), started_at or utc_now()),
        )
        return int(cur.lastrowid)


def _status(exp_id):
    with db_session() as conn:
        return dict(conn.execute("SELECT * FROM experiments WHERE id=?", (exp_id,)).fetchone())


def _events(event_type):
    with db_session() as conn:
        return conn.execute("SELECT * FROM watchdog_events WHERE event_type=?", (event_type,)).fetchall()


@pytest.fixture(autouse=True)
def _db():
    with TestClient(app):
        yield


def test_disk_critical_and_warn(monkeypatch):
    monkeypatch.setattr(watchdog.shutil, "disk_usage", lambda p: Usage(100, 98, int(2 * 1024**3)))
    out = watchdog.check_disk_space()
    assert any("critical" in o for o in out)
    assert _events("disk_critical")
    monkeypatch.setattr(watchdog.shutil, "disk_usage", lambda p: Usage(100, 90, int(6 * 1024**3)))
    with db_session() as conn:
        conn.execute("DELETE FROM watchdog_events WHERE event_type='disk_low'")
    assert any("low" in o for o in watchdog.check_disk_space())
    assert _events("disk_low")


def test_disk_check_never_raises(monkeypatch):
    def boom(p):
        raise OSError("nope")

    monkeypatch.setattr(watchdog.shutil, "disk_usage", boom)
    assert watchdog.check_disk_space() == []


def test_memory_pressure(monkeypatch):
    import psutil

    vm = namedtuple("vm", "percent available")
    monkeypatch.setattr(psutil, "virtual_memory", lambda: vm(97.0, 5 * 1024**3))
    from backend.app.services import memory_guard  # the active guard alerts instead when it runs
    monkeypatch.setattr(memory_guard, "is_running", lambda: False)
    assert watchdog.check_memory_pressure() == "ram critical"
    assert _events("ram_critical")


def test_dead_pid_experiment_marked_failed():
    exp = _insert_running(pid=2_999_999)
    actions = watchdog.check_stuck_experiments()
    assert any(f"#{exp}" in a for a in actions)
    row = _status(exp)
    assert row["status"] == "failed" and row["pid"] is None
    assert "guardrail" in row["error_message"]
    assert _events("experiment_dead_pid")


def test_dead_pid_with_metrics_marked_completed(tmp_path):
    log = tmp_path / "e.log"
    log.write_text('hi\nMETRICS_JSON: {"score": 1}\n')
    exp = _insert_running(pid=2_999_998, log_path=log)
    watchdog.check_stuck_experiments()
    assert _status(exp)["status"] == "completed"


def test_stalled_experiment_killed(tmp_path, monkeypatch):
    log = tmp_path / "s.log"
    log.write_text("x")
    old = time.time() - 7200
    os.utime(log, (old, old))
    exp = _insert_running(pid=os.getpid(), log_path=log)
    monkeypatch.setattr(controller, "pid_is_alive", lambda *a, **k: True)
    monkeypatch.setattr(watchdog, "pid_is_alive", lambda *a, **k: True)
    killed = []
    monkeypatch.setattr(watchdog.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    monkeypatch.setenv("JIVVY_STALL_S", "600")
    watchdog.check_stuck_experiments()
    assert killed and _status(exp)["status"] == "failed"
    assert "stuck" in _status(exp)["error_message"]
    assert _events("experiment_stalled")


def test_fresh_log_not_stalled(tmp_path, monkeypatch):
    log = tmp_path / "f.log"
    log.write_text("x")
    exp = _insert_running(pid=os.getpid(), log_path=log)
    monkeypatch.setattr(watchdog, "pid_is_alive", lambda *a, **k: True)
    monkeypatch.setenv("JIVVY_STALL_S", "600")
    watchdog.check_stuck_experiments()
    assert _status(exp)["status"] == "running"
    with db_session() as conn:
        conn.execute("UPDATE experiments SET status='cancelled' WHERE id=?", (exp,))


def test_log_rotation_truncates_inactive_only(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "LOGS_DIR", tmp_path)
    monkeypatch.setenv("JIVVY_LOG_MAX_MB", "1")
    monkeypatch.setenv("JIVVY_LOG_KEEP_MB", "0.1")
    big = tmp_path / "old.log"
    big.write_bytes(b"a" * 2 * 1024 * 1024)
    active = tmp_path / "active.log"
    active.write_bytes(b"b" * 2 * 1024 * 1024)
    exp = _insert_running(pid=2_999_997, log_path=active)
    watchdog.rotate_oversized_logs()
    assert big.stat().st_size < 200_000
    assert active.stat().st_size == 2 * 1024 * 1024
    with db_session() as conn:
        conn.execute("UPDATE experiments SET status='cancelled' WHERE id=?", (exp,))


def test_db_health_ok_and_flags_problem(monkeypatch):
    assert watchdog.check_db_health(force=True) == ""
    monkeypatch.setattr(watchdog, "db_session", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("locked")))
    assert "locked" in watchdog.check_db_health(force=True)


def test_guardrails_isolated(monkeypatch):
    monkeypatch.setattr(watchdog, "check_disk_space", lambda: 1 / 0)
    res = watchdog.run_guardrail_checks()
    assert str(res["disk"]).startswith("error")
    assert "stuck" in res and "db" in res


def test_watchdog_loop_survives_exceptions(monkeypatch):
    calls = {"n": 0}

    def boom():
        calls["n"] += 1
        raise RuntimeError("boom")

    monkeypatch.setattr(watchdog, "run_watchdog_check", boom)
    monkeypatch.setattr(watchdog, "run_guardrail_checks", boom)
    monkeypatch.setitem(watchdog.RESOURCE_MODES["research"], "watchdog_interval_s", 0.01)

    async def run():
        stop = asyncio.Event()
        task = asyncio.create_task(watchdog.watchdog_loop(stop))
        await asyncio.sleep(1.5)
        assert not task.done()
        stop.set()
        await asyncio.wait_for(task, 5)

    asyncio.run(run())
    assert calls["n"] >= 2


def test_recover_running_experiments_dead_and_alive(monkeypatch):
    dead = _insert_running(pid=2_999_996)
    alive = _insert_running(pid=os.getpid())
    monkeypatch.setattr(controller, "pid_is_alive", lambda pid, hint="": pid == os.getpid())
    started = []
    monkeypatch.setattr(controller.threading, "Thread", lambda **kw: type("T", (), {"start": lambda s: started.append(kw["args"])})())
    res = controller.recover_running_experiments()
    assert dead in res["ended"] and alive in res["adopted"]
    assert _status(dead)["status"] == "failed"
    assert "interrupted" in _status(dead)["error_message"]
    assert _status(alive)["status"] == "running"
    with db_session() as conn:
        conn.execute("UPDATE experiments SET status='cancelled' WHERE id=?", (alive,))


def test_startup_steps_independent(monkeypatch):
    import backend.app.main as m

    def boom():
        raise RuntimeError("x")

    monkeypatch.setattr(m, "recover_running_experiments", boom)
    monkeypatch.setattr(m, "cleanup_stale_inhibitors", boom)
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200


def test_chat_recovery_hook_optional(monkeypatch):
    import backend.app.main as m
    from backend.app.routes import chat

    monkeypatch.delattr(chat, "recover_interrupted_chat_jobs", raising=False)
    m._recover_chat_jobs()  # must not raise when absent
    called = []
    monkeypatch.setattr(chat, "recover_interrupted_chat_jobs", lambda: called.append(1), raising=False)
    m._recover_chat_jobs()
    assert called


class _FakeProc:
    pid = 424242

    def __init__(self):
        self.alive = True

    def poll(self):
        return None if self.alive else 0

    def wait(self, timeout=None):
        self.alive = False
        return 0


def test_keep_awake_acquire_release_no_leak(monkeypatch):
    spawned = []
    monkeypatch.setattr(keep_awake.shutil, "which", lambda n: "/usr/bin/systemd-inhibit")
    monkeypatch.setattr(keep_awake.subprocess, "Popen", lambda *a, **k: spawned.append(_FakeProc()) or spawned[-1])
    kills = []
    monkeypatch.setattr(keep_awake.os, "killpg", lambda pid, sig: kills.append(sig))
    keep_awake.set_keep_awake(True)
    keep_awake.set_keep_awake(True)  # idempotent
    assert len(spawned) == 1 and keep_awake.is_active()
    keep_awake.set_keep_awake(False)
    assert not keep_awake.is_active() and kills
    keep_awake.set_keep_awake(False)  # idempotent


def test_keep_awake_never_raises(monkeypatch):
    monkeypatch.setattr(keep_awake.shutil, "which", lambda n: "/x")

    def boom(*a, **k):
        raise OSError("no spawn")

    monkeypatch.setattr(keep_awake.subprocess, "Popen", boom)
    keep_awake.set_keep_awake(True)
    assert not keep_awake.is_active()


def _fake_snap(gpu_max):
    return {"temps": {"amdgpu": gpu_max}, "egpu": {"present": False, "bound": True}}


def test_gpu_vram_judged_by_own_limit(monkeypatch):
    # 92C VRAM is fine (rated 108C): no alert, even though the old flat 90C rule fired.
    monkeypatch.setattr(watchdog, "get_telemetry_snapshot", lambda: _fake_snap(92.0))
    monkeypatch.setattr(watchdog, "get_gpu_thermal_headroom",
                        lambda: [{"sensor": "mem", "temp": 92.0, "crit": 108.0, "headroom": 16.0}])
    watchdog.run_watchdog_check()
    assert not _events("thermal_warn") and not _events("overheat")


def test_gpu_near_limit_warns_once(monkeypatch):
    monkeypatch.setattr(watchdog, "get_telemetry_snapshot", lambda: _fake_snap(100.0))
    monkeypatch.setattr(watchdog, "get_gpu_thermal_headroom",
                        lambda: [{"sensor": "mem", "temp": 100.0, "crit": 108.0, "headroom": 8.0}])
    watchdog.run_watchdog_check()
    watchdog.run_watchdog_check()
    assert len(_events("thermal_warn")) == 1
    assert not _events("overheat")
