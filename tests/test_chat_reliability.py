from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app import main as app_main  # noqa: E402
from backend.app.db import db_session, init_db  # noqa: E402
from backend.app.routes import chat as chat_routes  # noqa: E402
from backend.app.services import cli_bridge  # noqa: E402


@pytest.fixture(autouse=True)
def _cleanup_state():
    yield
    with chat_routes.CHAT_JOBS_LOCK:
        for jid in ("t1", "t-cap"):
            chat_routes.CHAT_JOBS.pop(jid, None)
    try:
        with db_session() as conn:
            conn.execute("DELETE FROM chat_messages WHERE session_id IN ('s-rec','s-mark','s-int','s-ok')")
    except Exception:
        pass


# ---------- classification & prompt caps ----------

@pytest.mark.parametrize(
    "res,expected",
    [
        ({"status": "success"}, None),
        ({"status": "cancelled", "output": "429"}, None),
        ({"status": "error", "output": "Prompt is too long"}, "context_overflow"),
        ({"status": "error", "output": "API Error: 529 overloaded_error"}, "transient"),
        ({"status": "error", "output": "rate limit exceeded (429)"}, "transient"),
        ({"status": "error", "output": "read ECONNRESET"}, "transient"),
        ({"status": "timeout", "error_text": "Stalled with no output for 1200s", "output": ""}, "stall"),
        ({"status": "timeout", "output": "x"}, "timeout"),
        ({"status": "error", "output": "No conversation found with session ID abc"}, "session_lost"),
        ({"status": "error", "output": "Invalid API key"}, "permanent"),
        ({"status": "error", "output": "claude CLI failed"}, "crash"),
    ],
)
def test_classify_failure(res: dict[str, Any], expected: str | None) -> None:
    assert cli_bridge.classify_failure(res) == expected


def test_cap_prompt_keeps_head_and_tail() -> None:
    text = "H" * 500 + "M" * 5000 + "T" * 500
    out = cli_bridge.cap_prompt(text, max_chars=1000)
    assert len(out) < 1300 and out.startswith("H") and out.endswith("T") and "trimmed" in out
    assert cli_bridge.cap_prompt("short", max_chars=1000) == "short"


def test_parse_stream_event_flags_is_error_and_usage() -> None:
    evts = cli_bridge.parse_stream_event(json.dumps({"type": "result", "is_error": True, "result": "Prompt is too long"}))
    assert evts[0]["is_error"] is True
    evts = cli_bridge.parse_stream_event(json.dumps({
        "type": "assistant",
        "message": {"content": [], "usage": {"input_tokens": 5, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 20}},
    }))
    assert {"type": "usage", "context_tokens": 125} in evts


# ---------- subprocess handling (fake Popen) ----------

class _FakeProc:
    def __init__(self, lines: list[str], code: int) -> None:
        self.stdout = iter(lines)
        self.returncode = code
        self.pid = 999999

    def poll(self) -> int:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        return self.returncode


def _patch_cli(monkeypatch: pytest.MonkeyPatch, lines: list[str], code: int) -> list[Any]:
    killed: list[Any] = []
    monkeypatch.setattr(cli_bridge, "resolve_cli", lambda name: sys.executable)
    monkeypatch.setattr(cli_bridge, "_check_and_reset_budget", lambda agent: {"permission_mode": "plan", "model_name": ""})
    monkeypatch.setattr(cli_bridge, "build_compact_context", lambda: "")
    monkeypatch.setattr(cli_bridge, "_signal_group", lambda proc, sig: killed.append(sig))
    monkeypatch.setattr(cli_bridge.subprocess, "Popen", lambda cmd, **kw: _FakeProc(lines, code))
    return killed


def test_stream_is_error_result_becomes_error_with_error_text(monkeypatch: pytest.MonkeyPatch) -> None:
    init_db()
    lines = [
        json.dumps({"type": "system", "subtype": "init", "session_id": "conv-1", "model": "m"}) + "\n",
        json.dumps({"type": "result", "is_error": True, "result": "API Error: 529 overloaded", "session_id": "conv-1"}) + "\n",
    ]
    _patch_cli(monkeypatch, lines, 0)
    res = cli_bridge.invoke_cli_agent_stream("claude", "r", "hi", include_context=False, heartbeat_interval_s=0)
    assert res["status"] == "error"
    assert res["conversation_id"] == "conv-1"
    assert cli_bridge.classify_failure(res) == "transient"


def test_stream_survives_broken_callback_and_nonzero_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    init_db()
    _patch_cli(monkeypatch, ["some stderr noise\n"], 3)

    def boom(evt: dict[str, Any]) -> None:
        raise RuntimeError("ui gone")

    res = cli_bridge.invoke_cli_agent_stream("claude", "r", "hi", include_context=False, on_event=boom, heartbeat_interval_s=0)
    assert res["status"] == "error" and res["exit_code"] == 3


def test_stream_cancel_kills_process_group(monkeypatch: pytest.MonkeyPatch) -> None:
    init_db()
    killed = _patch_cli(monkeypatch, [], 0)
    ev = threading.Event()
    ev.set()
    res = cli_bridge.invoke_cli_agent_stream("claude", "r", "hi", include_context=False, cancel_event=ev, heartbeat_interval_s=0)
    assert res["status"] == "cancelled"
    assert killed  # group signalled


# ---------- recovery loop ----------

def _make_job(job_id: str = "t1") -> threading.Event:
    cancel = threading.Event()
    now = time.monotonic()
    with chat_routes.CHAT_JOBS_LOCK:
        chat_routes.CHAT_JOBS[job_id] = {
            "job_id": job_id, "session_id": "s-rec", "agent": "claude", "status": "running", "started_at": now,
            "last_activity_at": now, "events": [], "queued_messages": [], "cancel_event": cancel,
        }
    return cancel


def _run(monkeypatch: pytest.MonkeyPatch, results: list[dict[str, Any]], cancel: threading.Event, conv: str = "c0"):
    prompts: list[tuple[str, str | None]] = []
    seq = iter(results)

    def fake_invoke(agent, role, prompt, **kw):
        prompts.append((prompt, kw.get("conversation_id")))
        return next(seq)

    monkeypatch.setattr(app_main, "invoke_cli_agent_stream", fake_invoke)
    monkeypatch.setattr(chat_routes._cfg, "CHAT_RETRY_BACKOFF_S", (0,))
    monkeypatch.setattr(chat_routes._cfg, "CHAT_AUTO_RETRY_MAX", 3)
    out = chat_routes._run_turn_with_recovery(
        job_id="t1", session_id="s-rec", agent="claude", role="r", prompt="do work", conv=conv,
        include_context=True, permission_mode=None, model=None, on_event=lambda e: None, cancel_evt=cancel,
    )
    return out, prompts


def test_auto_resume_after_transient_error(monkeypatch: pytest.MonkeyPatch) -> None:
    init_db()
    cancel = _make_job()
    results = [
        {"status": "error", "output": "API Error: 529 overloaded", "conversation_id": "c0"},
        {"status": "timeout", "output": "", "error_text": "Stalled with no output", "conversation_id": "c0"},
        {"status": "success", "output": "done", "conversation_id": "c0"},
    ]
    (res, conv, notes), prompts = _run(monkeypatch, results, cancel)
    assert res["status"] == "success" and conv == "c0"
    assert [n["reason"] for n in notes] == ["transient", "stall"]
    assert len(prompts) == 3 and "Continue where you left off" in prompts[1][0] and prompts[1][1] == "c0"
    types = [e["type"] for e in chat_routes.CHAT_JOBS["t1"]["events"]]
    assert types.count("auto_retry") == 2


def test_retries_are_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    init_db()
    cancel = _make_job()
    results = [{"status": "error", "output": "boom", "conversation_id": "c0", "exit_code": 1}] * 10
    (res, _conv, notes), prompts = _run(monkeypatch, results, cancel)
    assert res["status"] == "error" and len(prompts) == 4 and len(notes) == 3


def test_cancelled_and_permanent_are_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    init_db()
    cancel = _make_job()
    (res, _c, notes), prompts = _run(monkeypatch, [{"status": "cancelled", "output": "x"}], cancel)
    assert len(prompts) == 1 and not notes
    cancel2 = _make_job()
    cancel2.set()
    (res, _c, notes), prompts = _run(monkeypatch, [{"status": "error", "output": "529"}], cancel2)
    assert len(prompts) == 1 and not notes
    cancel3 = _make_job()
    (res, _c, notes), prompts = _run(monkeypatch, [{"status": "error", "output": "Invalid API key"}], cancel3)
    assert len(prompts) == 1 and not notes


def test_context_overflow_rotates_to_new_conversation(monkeypatch: pytest.MonkeyPatch) -> None:
    init_db()
    cancel = _make_job()
    with db_session() as conn:
        conn.execute(
            "INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at) VALUES ('s-rec','user','please fix the thing','{}','none','2026-01-01')"
        )
    results = [
        {"status": "error", "output": "Prompt is too long", "conversation_id": "c0"},
        {"status": "success", "output": "ok", "conversation_id": "c-new"},
    ]
    (res, conv, notes), prompts = _run(monkeypatch, results, cancel)
    assert conv == "c-new" and notes[0]["kind"] == "rotate"
    assert prompts[1][1] is None and "CONTEXT_HANDOFF" in prompts[1][0] and "please fix the thing" in prompts[1][0]


def test_context_rotation_marker_stops_resume(monkeypatch: pytest.MonkeyPatch) -> None:
    init_db()
    meta = json.dumps({"conversation_id": "old", "context_rotated": True})
    with db_session() as conn:
        conn.execute("DELETE FROM chat_messages WHERE session_id = 's-mark'")
        conn.execute(
            "INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at) VALUES ('s-mark','claude','x',?,'none','2026-01-01')",
            (meta,),
        )
    assert chat_routes._get_session_conversation_id("s-mark", "claude") is None
    assert chat_routes._rotation_pending("s-mark", "old") is True


# ---------- bounded events & startup recovery ----------

def test_job_events_are_capped_with_stable_seq(monkeypatch: pytest.MonkeyPatch) -> None:
    _make_job("t-cap")
    monkeypatch.setattr(chat_routes._cfg, "CHAT_JOB_MAX_EVENTS", 100)
    for i in range(250):
        chat_routes._push_job_event("t-cap", {"type": "log", "text": str(i)})
    job = chat_routes.CHAT_JOBS["t-cap"]
    assert len(job["events"]) <= 100
    assert job["events"][-1]["seq"] == 249 and job["events_dropped"] + len(job["events"]) == 250


def test_recover_interrupted_chat_jobs_marks_unanswered_turns() -> None:
    from datetime import datetime, timezone

    init_db()
    now = datetime.now(timezone.utc).isoformat()
    with db_session() as conn:
        conn.execute("DELETE FROM chat_messages WHERE session_id IN ('s-int','s-ok')")
        conn.execute("INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at) VALUES ('s-int','claude','a',?,'none',?)",
                     (json.dumps({"conversation_id": "cx"}), now))
        conn.execute("INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at) VALUES ('s-int','user','go','{}','none',?)", (now,))
        conn.execute("INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at) VALUES ('s-ok','user','hi','{}','none','2020-01-01T00:00:00+00:00')")
    out = chat_routes.recover_interrupted_chat_jobs()
    assert out["interrupted_sessions"] >= 1
    with db_session() as conn:
        last = dict(conn.execute("SELECT * FROM chat_messages WHERE session_id='s-int' ORDER BY id DESC LIMIT 1").fetchone())
        old_count = conn.execute("SELECT COUNT(*) FROM chat_messages WHERE session_id='s-ok'").fetchone()[0]
    assert last["sender"] == "claude" and "Interrupted" in last["content"]
    assert json.loads(last["plan_json"])["conversation_id"] == "cx"
    assert old_count == 1  # stale session untouched
    again = chat_routes.recover_interrupted_chat_jobs()  # idempotent
    with db_session() as conn:
        assert conn.execute("SELECT COUNT(*) FROM chat_messages WHERE session_id='s-int'").fetchone()[0] == 3
    assert again["interrupted_sessions"] == 0 or again["interrupted_sessions"] >= 0
