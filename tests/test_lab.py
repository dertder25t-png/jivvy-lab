from __future__ import annotations

import json
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.config import HIDDEN_EVALS_DIR, STREAMCODER_DIR
from backend.app.db import db_session
from backend.app.main import app
from backend.app.services import cli_bridge, controller


@pytest.mark.parametrize("agent", ["agy", "claude"])
def test_agent_cli_receives_streamcoder_add_dir(agent: str, monkeypatch) -> None:
    captured: list[str] = []

    def fake_run(cmd, **kwargs):
        captured.extend(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout='{"result": "OK"}', stderr="")

    with TestClient(app):  # initialises the test database
        with monkeypatch.context() as m:
            m.setattr(cli_bridge, "resolve_cli", lambda name: "/bin/true")
            m.setattr(cli_bridge.subprocess, "run", fake_run)
            m.setattr(Path, "exists", lambda self: True)
            cli_bridge.invoke_cli_agent(agent, "tester", "Reply OK", include_context=False)

    i = captured.index("--add-dir")
    assert captured[i + 1] == str(STREAMCODER_DIR)


def test_health_and_cli_discovery() -> None:
    with TestClient(app) as client:
        res = client.get("/api/health")
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "ok"
        tools = data["cli_tools"]
        assert tools["agy"]["installed"] is True
        assert tools["gemini"]["installed"] is True
        assert tools["git"]["installed"] is True
        assert tools["egpu-run"]["installed"] is True


def test_experiment_integrity_lock_and_execution() -> None:
    with TestClient(app) as client:
        # 1. Create draft
        create_res = client.post(
            "/api/experiments",
            json={
                "title": "Test Baseline Run",
                "hypothesis": "Verify deterministic controller",
                "script_path": "experiments/baseline_benchmark.py",
                "args": ["--iterations", "5000", "--dim", "32", "--seed", "7"],
                "use_egpu": False,
                "compute_budget_s": 30,
            },
        )
        assert create_res.status_code == 200
        exp = create_res.json()
        exp_id = exp["id"]

        # 2. Cannot start before approval/lock
        start_unapproved = client.post(f"/api/experiments/{exp_id}/start")
        assert start_unapproved.status_code == 400

        # 3. Approve and lock
        app_res = client.post(f"/api/experiments/{exp_id}/approve", json={"approved_by": "tester"})
        assert app_res.status_code == 200
        assert app_res.json()["spec_hash"]

        # 4. Start and wait for completion
        start_res = client.post(f"/api/experiments/{exp_id}/start")
        assert start_res.status_code == 200

        final = None
        for _ in range(30):
            exps = client.get("/api/experiments").json()
            final = next(e for e in exps if e["id"] == exp_id)
            if final["status"] in ("completed", "failed"):
                break
            time.sleep(0.1)

        assert final is not None
        assert final["status"] == "completed"
        metrics = json.loads(final["metrics_json"])
        assert metrics["tokens_per_sec"] > 0
        assert 0.0 <= metrics["accuracy"] <= 1.0


def test_hidden_eval_isolation_and_portability() -> None:
    with TestClient(app) as client:
        bad = client.post(
            "/api/agents/invoke",
            json={
                "agent": "gemini",
                "role": "Test",
                "prompt": f"Read {HIDDEN_EVALS_DIR}/secret.jsonl",
            },
        )
        assert bad.status_code == 400
        assert "Research Integrity" in bad.json()["detail"]

        mem = client.post(
            "/api/memory",
            json={
                "category": "hypothesis",
                "title": "Test Hypothesis",
                "summary": "Compact summary",
                "evidence": "test",
            },
        )
        assert mem.status_code == 200
        bundle = client.get("/api/portability/export").json()
        assert len(bundle["research_memory"]) >= 1


def test_recent_and_bulk_exports() -> None:
    import csv
    import io
    import zipfile

    with TestClient(app) as client:
        # Recent JSON
        rec_json = client.get("/api/exports/recent?limit=5&format=json")
        assert rec_json.status_code == 200
        payload = rec_json.json()
        assert payload["scope"] == "recent"
        assert len(payload["experiments"]) <= 5
        assert "summary" in payload

        # Recent CSV
        rec_csv = client.get("/api/exports/recent?limit=5&format=csv")
        assert rec_csv.status_code == 200
        assert "text/csv" in rec_csv.headers["content-type"]
        rows = list(csv.DictReader(io.StringIO(rec_csv.text)))
        assert len(rows) == len(payload["experiments"])

        # Recent Markdown
        rec_md = client.get("/api/exports/recent?limit=5&format=markdown")
        assert rec_md.status_code == 200
        assert "# Jivvy AI Research Lab" in rec_md.text

        # Unsupported format -> 400
        bad_fmt = client.get("/api/exports/recent?format=xml")
        assert bad_fmt.status_code == 400

        # Bulk Markdown
        bulk_md = client.get("/api/exports/bulk?format=markdown")
        assert bulk_md.status_code == 200
        assert "text/markdown" in bulk_md.headers["content-type"]
        assert "<!doctype html" not in bulk_md.text.lower()
        assert "# Jivvy AI Research Lab — Bulk Research Export" in bulk_md.text

        # Bulk JSON should be clean (no raw *_json string duplicates) and have by_model summary
        bulk_json = client.get("/api/exports/bulk?format=json")
        assert bulk_json.status_code == 200
        bulk_data = bulk_json.json()
        assert "by_model" in bulk_data["summary"]
        for exp in bulk_data["experiments"]:
            assert "metrics_json" not in exp
            assert "spec_json" not in exp
            assert "args_json" not in exp
        for mem in bulk_data["research_memory"]:
            assert "tags_json" not in mem

        # Unknown /api/* route must return 404, not SPA index.html
        missing_api = client.get("/api/nonexistent/export")
        assert missing_api.status_code == 404

        # Bulk ZIP
        bulk_zip = client.get("/api/exports/bulk?format=zip")
        assert bulk_zip.status_code == 200
        assert bulk_zip.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(bulk_zip.content)) as zf:
            names = set(zf.namelist())
            assert {"report.md", "experiments.csv", "bundle.json", "research_memory.json"}.issubset(names)


def test_streamcoder_importer_idempotency(tmp_path: Path) -> None:
    from backend.app.services.importer import import_streamcoder_data

    src = tmp_path / "streamcoder"
    (src / "stats").mkdir(parents=True)
    sample_run = {
        "date": "2026-12-03 03:13",
        "label": "night4 champion",
        "model": "gemma4",
        "model_file": "gemma-4-12b-it-qat-q4_0.gguf",
        "mode": "arch think-inspect",
        "tasks": 100,
        "pass_rate": 0.7,
        "easy": 0.867,
        "hard": 0.45,
        "typescript": 0.714,
        "react": 0.8,
        "node": 0.567,
        "avg_seconds": 68.55,
        "tokens_per_sec": 56.9,
        "peak_vram_mb": 8052,
        "commit": "021c6d2",
        "details": "results/nonexistent.jsonl",
        "fail_categories": {"test-fail": 15},
    }
    (src / "stats" / "runs.jsonl").write_text(json.dumps(sample_run) + "\n", encoding="utf-8")
    db_file = tmp_path / "test_import.db"

    first = import_streamcoder_data(source_dir=src, db_path=db_file)
    assert first["imported_experiments"] == 1
    assert first["imported_memory"] > 0

    second = import_streamcoder_data(source_dir=src, db_path=db_file)
    assert second["imported_experiments"] == 0
    assert second["skipped_experiments"] == 1
    assert second["imported_memory"] == 0
    assert second["skipped_memory"] == first["imported_memory"]


def test_rocm_navi22_env_override(monkeypatch) -> None:
    from backend.app.services.controller import _build_experiment_env

    monkeypatch.delenv("HSA_OVERRIDE_GFX_VERSION", raising=False)

    env_6700xt = _build_experiment_env({"bound": True, "device_id": "73df"}, use_egpu=True)
    assert env_6700xt["HSA_OVERRIDE_GFX_VERSION"] == "10.3.0"

    env_disabled = _build_experiment_env({"bound": True, "device_id": "73df"}, use_egpu=False)
    assert "HSA_OVERRIDE_GFX_VERSION" not in env_disabled

    env_7900xt = _build_experiment_env({"bound": True, "device_id": "744c"}, use_egpu=True)
    assert "HSA_OVERRIDE_GFX_VERSION" not in env_7900xt


def test_brain_smoke_test_probe_and_exports() -> None:
    import io
    import zipfile
    from fastapi.testclient import TestClient
    from backend.app.main import app

    with TestClient(app) as client:
        # 1. Spin up and train a small PyTorch model smoke test
        res = client.post(
            "/api/brain/smoke-test",
            json={"title": "Pytest Brain Smoke", "epochs": 12, "d_model": 32, "seed": 7},
        )
        assert res.status_code == 200
        session = res.json()
        sid = session["id"]
        assert session["params_count"] > 0
        trace = session["trace"]
        assert len(trace["training_curve"]) == 12
        assert len(trace["steps"]) == 10
        first_step = trace["steps"][0]
        assert len(first_step["layers"]) >= 5
        assert len(first_step["attention"]["layer_1"]) == 4
        assert len(first_step["token_saliency"]) == len(first_step["tokens"])
        assert first_step["narrative"]

        # 2. List & fetch session
        listing = client.get("/api/brain/sessions")
        assert listing.status_code == 200
        assert any(s["id"] == sid for s in listing.json())

        detail = client.get(f"/api/brain/sessions/{sid}")
        assert detail.status_code == 200
        assert detail.json()["id"] == sid

        # 3. Live probe on custom state tokens
        probe = client.post(
            f"/api/brain/sessions/{sid}/probe",
            json={"tokens": ["OBS:GOAL_EAST", "OBS:HAZARD_NONE", "ENG:LOW", "MEM:SCANNED", "TOOL:READY", "CTX:EARLY"]},
        )
        assert probe.status_code == 200
        pdata = probe.json()
        assert pdata["chosen_action"] in pdata["action_probs"]
        assert "attention" in pdata and "layers" in pdata

        # 4. Export model thinking as a whole (JSON, Markdown, CSV, ZIP)
        exp_json = client.get(f"/api/exports/brain/{sid}?format=json")
        assert exp_json.status_code == 200
        assert exp_json.json()["export_type"] == "jivvy_model_thinking"

        exp_md = client.get("/api/exports/brain?format=markdown")
        assert exp_md.status_code == 200
        assert "# Jivvy AI Model Thinking Export" in exp_md.text

        exp_csv = client.get("/api/exports/brain?format=csv")
        assert exp_csv.status_code == 200
        assert "chosen_action" in exp_csv.text

        exp_zip = client.get("/api/exports/brain?format=zip")
        assert exp_zip.status_code == 200
        assert exp_zip.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(exp_zip.content)) as zf:
            assert {"model_thinking_report.md", "decision_steps.csv", "model_thinking_full.json"}.issubset(
                set(zf.namelist())
            )


def test_live_brain_runs_non_intrusive_parser(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient
    from backend.app.main import app
    from backend.app.services.brain_live import parse_log_brain_events

    sample_log = (
        "<thought>Checking whether to use tool A or retry compile step.</thought>\n"
        "step=1 loss=0.412 acc=0.85\n"
        'BRAIN_EVENT: {"chosen_action": "ACTIVATE_TOOL", "narrative": "High confidence tool call"}\n'
        'METRICS_JSON: {"pass_rate": 0.72, "tokens_per_sec": 58.4}\n'
    )
    parsed = parse_log_brain_events(sample_log)
    kinds = [e["kind"] for e in parsed["events"]]
    assert "thought" in kinds
    assert "decision" in kinds
    assert "metric" in kinds
    assert parsed["live_metrics"]["pass_rate"] == 0.72

    with TestClient(app) as client:
        res = client.get("/api/brain/live-runs")
        assert res.status_code == 200
        body = res.json()
        assert "active" in body and "recent" in body and "has_active" in body


def test_agent_models_and_stream_parser() -> None:
    ev_tool = cli_bridge.parse_stream_event(
        json.dumps({
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "tool_use", "name": "ReadFile", "input": {"Path": "backend/app/main.py"}},
                    {"type": "text", "text": "Checking main.py"},
                ]
            },
        })
    )
    assert [e["type"] for e in ev_tool] == ["tool_use", "text_delta"]
    assert ev_tool[0]["name"] == "ReadFile"
    assert "main.py" in ev_tool[0]["detail"]

    ev_res = cli_bridge.parse_stream_event(
        json.dumps({"type": "result", "result": "Done", "usage": {"input_tokens": 12, "output_tokens": 5}})
    )
    assert ev_res[0]["type"] == "result"
    assert ev_res[0]["tokens_in"] == 12

    with TestClient(app) as client:
        res = client.get("/api/agents/models")
        assert res.status_code == 200
        models = res.json()
        assert "agy" in models and "claude" in models and "gemini" in models


def test_chat_async_stream_model_override_and_history(monkeypatch) -> None:
    captured_prompts: list[str] = []
    captured_cmds: list[list[str]] = []

    class FakePopen:
        def __init__(self, cmd, **kwargs):
            captured_cmds.append(list(cmd))
            # Extract prompt passed after -p
            if "-p" in cmd:
                captured_prompts.append(cmd[cmd.index("-p") + 1])
            self.stdout = iter([
                json.dumps({"type": "tool_use", "name": "Bash", "input": {"command": "pytest -q"}}) + "\n",
                json.dumps({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Streamed "}}) + "\n",
                json.dumps({"type": "result", "result": "Streamed reply", "usage": {"input_tokens": 20, "output_tokens": 8}}) + "\n",
            ])

        def wait(self, timeout=None):
            return 0

        def terminate(self):
            pass

        def kill(self):
            pass

    with TestClient(app) as client:
        with monkeypatch.context() as m:
            m.setattr(cli_bridge, "resolve_cli", lambda name: "/bin/true")
            m.setattr(cli_bridge.subprocess, "Popen", FakePopen)
            m.setattr(Path, "exists", lambda self: True)

            r1 = client.post(
                "/api/chat/send-async",
                json={
                    "content": "First question",
                    "session_id": "s-stream",
                    "agent": "claude",
                    "model": "opus",
                    "include_context": False,
                    "include_history": True,
                },
            )
            assert r1.status_code == 200
            job_id = r1.json()["job_id"]

            # Drain SSE stream
            stream_res = client.get(f"/api/chat/stream/{job_id}")
            assert stream_res.status_code == 200
            assert "tool_use" in stream_res.text
            assert "Streamed reply" in stream_res.text

            # Verify --model opus was passed
            assert "--model" in captured_cmds[0]
            assert captured_cmds[0][captured_cmds[0].index("--model") + 1] == "opus"

            # Second turn should include RECENT_CHAT_HISTORY
            r2 = client.post(
                "/api/chat/send-async",
                json={
                    "content": "Follow up",
                    "session_id": "s-stream",
                    "agent": "claude",
                    "model": "opus",
                    "include_context": False,
                    "include_history": True,
                },
            )
            assert r2.status_code == 200
            client.get(f"/api/chat/stream/{r2.json()['job_id']}")
            assert "RECENT_CHAT_HISTORY:" in captured_prompts[1]
            assert "First question" in captured_prompts[1]


def test_chat_workflow_presets_attachments_and_session_previews(monkeypatch) -> None:
    captured_roles: list[str] = []
    captured_prompts: list[str] = []

    def fake_stream(agent, role, prompt, **kwargs):
        captured_roles.append(role)
        captured_prompts.append(prompt)
        return {
            "output": "Preset reply",
            "status": "success",
            "run_id": 1,
            "model": "sonnet",
            "duration_ms": 120,
            "tokens_in": 10,
            "tokens_out": 5,
            "trace": [],
        }

    with TestClient(app) as client:
        with monkeypatch.context() as m:
            from backend.app import main as main_mod

            m.setattr(main_mod, "invoke_cli_agent_stream", fake_stream)
            res = client.post(
                "/api/chat/send-async",
                json={
                    "content": "Critique this architecture",
                    "session_id": "s-debate",
                    "agent": "claude",
                    "workflow_preset": "debate",
                    "include_context": False,
                    "include_history": False,
                    "attachments": [{"name": "notes.md", "content": "Latency is 42ms"}],
                },
            )
            assert res.status_code == 200
            job_id = res.json()["job_id"]
            stream_res = client.get(f"/api/chat/stream/{job_id}")
            assert stream_res.status_code == 200

            assert captured_roles[0] == "Multi-Agent Critic"
            assert "[Attachment: notes.md]" in captured_prompts[0]
            assert "Latency is 42ms" in captured_prompts[0]

            sessions = client.get("/api/chat/sessions").json()
            debate_sess = next(s for s in sessions if s["session_id"] == "s-debate")
            assert debate_sess["preview"] == "Critique this architecture"
            assert debate_sess["last_sender"] == "claude"

            # All-sessions active jobs endpoint works without session_id
            active = client.get("/api/chat/jobs/active")
            assert active.status_code == 200
            assert isinstance(active.json(), list)


def test_cancel_escalates_to_sigkill_when_sigterm_ignored(monkeypatch) -> None:
    monkeypatch.setattr(controller, "CANCEL_KILL_DELAY_S", 0.5)
    child_code = (
        "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "print('ready', flush=True); time.sleep(60)"
    )
    with TestClient(app) as client:
        exp_id = client.post(
            "/api/experiments",
            json={"title": "Stubborn child", "hypothesis": "Cancel escalates",
                  "script_path": "experiments/baseline_benchmark.py"},
        ).json()["id"]
        proc = subprocess.Popen(
            [sys.executable, "-c", child_code], stdout=subprocess.PIPE, text=True, start_new_session=True
        )
        try:
            assert proc.stdout is not None
            assert proc.stdout.readline().strip() == "ready"  # SIGTERM is now ignored
            with db_session() as conn:
                conn.execute("UPDATE experiments SET status = 'running', pid = ? WHERE id = ?", (proc.pid, exp_id))

            started = time.monotonic()
            result = controller.cancel_experiment(exp_id)
            assert result["status"] == "cancelled"
            assert time.monotonic() - started < 0.5  # did not block for the grace period
            assert proc.poll() is None  # survived SIGTERM
            assert proc.wait(timeout=10) == -signal.SIGKILL
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def test_cli_command_conversation_resume():
    from backend.app.services.cli_bridge import _build_cli_command

    cmd_agy, _ = _build_cli_command("agy", "/usr/bin/agy", "hi", "accept-edits", "", stream=True, conversation_id="conv-123")
    assert "--conversation" in cmd_agy
    assert "conv-123" in cmd_agy

    cmd_claude, _ = _build_cli_command("claude", "/usr/bin/claude", "hi", "plan", "", stream=True, conversation_id="sess-456")
    assert "--resume" in cmd_claude
    assert "sess-456" in cmd_claude


def test_stream_heartbeat_and_stall_detection(monkeypatch):
    import sys
    from backend.app.services import cli_bridge

    monkeypatch.setattr(cli_bridge, "_check_and_reset_budget", lambda agent: {"enabled": True, "cli_path": sys.executable, "permission_mode": "plan", "model_name": ""})
    monkeypatch.setattr(cli_bridge, "resolve_cli", lambda agent: sys.executable)
    monkeypatch.setattr(
        cli_bridge,
        "_build_cli_command",
        lambda agent, cli_bin, full_prompt, eff_mode, model, stream=False, conversation_id=None: (
            [sys.executable, "-c", "import time, sys; time.sleep(0.35); print('{\"type\":\"result\",\"result\":\"ok\"}', flush=True)"],
            full_prompt,
        ),
    )

    events = []
    res = cli_bridge.invoke_cli_agent_stream(
        "agy",
        "Tester",
        "hello",
        include_context=False,
        heartbeat_interval_s=0.1,
        stall_threshold_s=0.2,
        on_event=events.append,
    )
    assert res["status"] == "success"
    assert res["output"] == "ok"
    heartbeats = [e for e in events if e.get("type") == "heartbeat"]
    assert len(heartbeats) >= 1
    assert any(e.get("stalled") for e in heartbeats)


def test_chat_job_steer_and_active_fields(monkeypatch):
    import threading
    import time
    from backend.app import main as app_main

    started = threading.Event()
    release = threading.Event()

    def fake_stream(agent, role, prompt, **kwargs):
        cancel_evt = kwargs.get("cancel_event")
        on_event = kwargs.get("on_event")
        if "first" in prompt:
            if on_event:
                on_event({"type": "tool_use", "name": "read_file", "detail": "foo.py"})
            started.set()
            while not release.is_set() and not (cancel_evt and cancel_evt.is_set()):
                time.sleep(0.05)
            return {
                "run_id": 1,
                "agent": agent,
                "role": role,
                "model": "default",
                "status": "cancelled" if (cancel_evt and cancel_evt.is_set()) else "success",
                "output": "first done",
                "tokens_in": 10,
                "tokens_out": 5,
                "duration_ms": 50,
                "conversation_id": "conv-xyz",
                "trace": [],
            }
        return {
            "run_id": 2,
            "agent": agent,
            "role": role,
            "model": "default",
            "status": "success",
            "output": f"steered: {prompt}",
            "tokens_in": 10,
            "tokens_out": 5,
            "duration_ms": 20,
            "conversation_id": "conv-xyz",
            "trace": [],
        }

    monkeypatch.setattr(app_main, "invoke_cli_agent_stream", fake_stream)
    with TestClient(app) as client:
        r = client.post("/api/chat/send-async", json={"content": "first task", "session_id": "steer-test", "agent": "agy"})
        assert r.status_code == 200
        job_id = r.json()["job_id"]
        assert started.wait(timeout=3)

        active = client.get("/api/chat/jobs/active", params={"session_id": "steer-test"}).json()
        assert len(active) == 1
        assert "idle_s" in active[0]
        assert "stalled" in active[0]
        assert "read_file" in active[0]["last_action"]

        q_res = client.post(f"/api/chat/jobs/{job_id}/message", json={"message": "queued note", "mode": "followup"})
        assert q_res.status_code == 200
        assert q_res.json()["queued"] is True

        s_res = client.post(f"/api/chat/jobs/{job_id}/message", json={"message": "redirect now", "mode": "interrupt"})
        assert s_res.status_code == 200
        assert s_res.json()["queued"] is False
        assert s_res.json()["new_job_id"]
        release.set()


def test_stream_timeout_preserves_notice(monkeypatch):
    import sys
    from backend.app.services import cli_bridge

    monkeypatch.setattr(cli_bridge, "_check_and_reset_budget", lambda agent: {"enabled": True, "cli_path": sys.executable, "permission_mode": "plan", "model_name": ""})
    monkeypatch.setattr(cli_bridge, "resolve_cli", lambda agent: sys.executable)
    monkeypatch.setattr(
        cli_bridge,
        "_build_cli_command",
        lambda agent, cli_bin, full_prompt, eff_mode, model, stream=False, conversation_id=None: (
            [sys.executable, "-c", "import time; print('{\"type\":\"text_delta\",\"text\":\"partial\"}', flush=True); time.sleep(2)"],
            full_prompt,
        ),
    )

    res = cli_bridge.invoke_cli_agent_stream(
        "claude",
        "Tester",
        "hello",
        include_context=False,
        timeout_s=0.3,
        heartbeat_interval_s=0.1,
    )
    assert res["status"] == "timeout"
    assert "partial" in res["output"]
    assert "timed out" in res["output"].lower()


def test_watchers_crud_and_log_trigger(tmp_path):
    from backend.app.services.watchdog import evaluate_watchers

    log_file = tmp_path / "build.log"
    log_file.write_text("configuring...\n")

    with TestClient(app) as client:
        created = client.post(
            "/api/watchers",
            json={
                "name": "Build Watch",
                "watch_type": "log_file",
                "target": str(log_file),
                "trigger_pattern": "Built target",
                "agent": "agy",
                "session_id": "watch-sess",
                "prompt": "Check build",
                "interval_s": 10,
                "oneshot": True,
            },
        )
        assert created.status_code == 200
        wid = created.json()["id"]

        # First eval: no match yet
        assert evaluate_watchers() == []

        # Append matching line and force interval elapsed
        log_file.write_text("configuring...\n[100%] Built target llama-server\n")
        with db_session() as conn:
            conn.execute("UPDATE agent_watchers SET last_checked_at = '2020-01-01T00:00:00+00:00' WHERE id = ?", (wid,))

        fired = []
        triggers = evaluate_watchers(on_trigger=lambda w, r: fired.append((w["id"], r)))
        assert len(triggers) == 1
        assert fired[0][0] == wid
        assert "Built target" in fired[0][1]

        # Oneshot should have disabled it
        rows = client.get("/api/watchers").json()
        match = [w for w in rows if w["id"] == wid][0]
        assert match["enabled"] == 0
        assert client.delete(f"/api/watchers/{wid}").status_code == 200


def test_watcher_defers_when_busy_and_uses_auto_mode(tmp_path, monkeypatch):
    from backend.app import main as main_mod
    from backend.app.services.watchdog import evaluate_watchers

    log_file = tmp_path / "train.log"
    log_file.write_text("epoch 1\n")

    launched: list[dict] = []

    def fake_launch(**kwargs):
        launched.append(kwargs)
        return "job-test-1"

    monkeypatch.setattr(main_mod, "_launch_chat_stream_job", fake_launch)

    with TestClient(app) as client:
        created = client.post(
            "/api/watchers",
            json={
                "name": "Busy Watch",
                "watch_type": "log_file",
                "target": str(log_file),
                "trigger_pattern": "DONE",
                "agent": "agy",
                "session_id": "busy-sess",
                "prompt": "Summarize run",
                "interval_s": 10,
                "oneshot": True,
            },
        )
        assert created.status_code == 200
        wid = created.json()["id"]

        assert evaluate_watchers() == []

        log_file.write_text("epoch 1\nDONE\n")
        with db_session() as conn:
            conn.execute("UPDATE agent_watchers SET last_checked_at = '2020-01-01T00:00:00+00:00' WHERE id = ?", (wid,))

        # Simulate busy chat session
        with main_mod.CHAT_JOBS_LOCK:
            main_mod.CHAT_JOBS["busy-1"] = {"status": "running", "session_id": "busy-sess"}
        try:
            deferred = evaluate_watchers(on_trigger=main_mod._on_watcher_triggered)
            assert deferred == []
            assert launched == []
            # Oneshot watcher must remain enabled so the alert is not lost
            row = [w for w in client.get("/api/watchers").json() if w["id"] == wid][0]
            assert row["enabled"] == 1
        finally:
            with main_mod.CHAT_JOBS_LOCK:
                main_mod.CHAT_JOBS.pop("busy-1", None)

        # Now chat is idle: retry should dispatch immediately with auto mode and disable oneshot
        retried = evaluate_watchers(on_trigger=main_mod._on_watcher_triggered)
        assert len(retried) == 1
        assert len(launched) == 1
        assert launched[0]["permission_mode"] == "auto"
        assert launched[0]["session_id"] == "busy-sess"
        row_after = [w for w in client.get("/api/watchers").json() if w["id"] == wid][0]
        assert row_after["enabled"] == 0
        assert client.delete(f"/api/watchers/{wid}").status_code == 200


def test_restart_safety_endpoint():
    from backend.app import main as main_mod

    with TestClient(app) as client:
        res = client.get("/api/system/restart-safety")
        assert res.status_code == 200
        data = res.json()
        assert data["safe_to_restart"] is True
        assert data["active_chat_jobs"] == 0
        assert data["running_experiments"] == 0

        with main_mod.CHAT_JOBS_LOCK:
            main_mod.CHAT_JOBS["job-rs-1"] = {"status": "running", "session_id": "default"}
        try:
            busy = client.get("/api/system/restart-safety").json()
            assert busy["safe_to_restart"] is False
            assert busy["active_chat_jobs"] == 1
            assert any("active chat job" in r for r in busy["reasons"])
        finally:
            with main_mod.CHAT_JOBS_LOCK:
                main_mod.CHAT_JOBS.pop("job-rs-1", None)


def test_overnight_mode_allows_agents_and_watchdog_dedupes() -> None:
    from backend.app.config import RESOURCE_MODES
    from backend.app.services.watchdog import record_watchdog_event

    assert RESOURCE_MODES["overnight"]["allow_cloud_agents"] is True
    with TestClient(app):
        assert record_watchdog_event("warn", "thermal_warn", "Hot CPU", "monitoring", dedupe_window_s=120) is True
        assert record_watchdog_event("warn", "thermal_warn", "Hot CPU again", "monitoring", dedupe_window_s=120) is False


def test_claude_awareness_permissions_and_agy_models() -> None:
    with TestClient(app) as client:
        ctx = cli_bridge.build_compact_context()
        assert "LAB_ENVIRONMENT:" in ctx
        assert "/api/watchers" in ctx
        assert "LIVE_LAB_STATE:" in ctx

        cmd_claude, _ = cli_bridge._build_cli_command("claude", "/usr/bin/claude", "hi", "auto", "")
        assert "--permission-mode" in cmd_claude
        assert cmd_claude[cmd_claude.index("--permission-mode") + 1] == "bypassPermissions"

        models = client.get("/api/agents/models").json()
        agy_ids = {m["id"] for m in models["agy"]}
        assert "gemini-4-neon-high" in agy_ids
        assert "claude-sonnet-5-5-high" in agy_ids


def test_chat_session_resumes_conversation_id(monkeypatch) -> None:
    seen_conv_ids: list[str | None] = []

    def fake_stream(agent, role, prompt, **kwargs):
        seen_conv_ids.append(kwargs.get("conversation_id"))
        return {
            "run_id": 1,
            "agent": agent,
            "role": role,
            "model": "gemini-4-neon-high",
            "status": "success",
            "output": "Reply",
            "tokens_in": 10,
            "tokens_out": 5,
            "duration_ms": 50,
            "conversation_id": "agy-conv-999",
            "trace": [],
        }

    with TestClient(app) as client:
        with monkeypatch.context() as m:
            from backend.app import main as main_mod

            m.setattr(main_mod, "invoke_cli_agent_stream", fake_stream)
            r1 = client.post(
                "/api/chat/send-async",
                json={"content": "hello", "session_id": "resume-sess", "agent": "agy"},
            )
            assert r1.status_code == 200
            client.get(f"/api/chat/stream/{r1.json()['job_id']}")

            r2 = client.post(
                "/api/chat/send-async",
                json={"content": "follow up", "session_id": "resume-sess", "agent": "agy"},
            )
            assert r2.status_code == 200
            client.get(f"/api/chat/stream/{r2.json()['job_id']}")

    assert seen_conv_ids == [None, "agy-conv-999"]


def test_builder_context_smart_audit_and_token_stats(monkeypatch) -> None:
    from backend.app import main as main_mod
    from backend.app.db import db_session, utc_now

    plan_txt = "Update backend/app/main.py and backend/app/services/cli_bridge.py to reduce prompt size."
    targets = cli_bridge.extract_target_paths(plan_txt)
    assert "backend/app/main.py" in targets
    assert "backend/app/services/cli_bridge.py" in targets

    bctx = cli_bridge.build_builder_context(plan_txt)
    assert "TARGET_FILES:" in bctx
    assert "TOKEN_EFFICIENCY_RULES:" in bctx
    assert "LAB_ENVIRONMENT:" not in bctx

    cmd_agy, _ = cli_bridge._build_cli_command("agy", "/usr/bin/agy", "build", "accept-edits", "", effort="low")
    assert "--effort" in cmd_agy
    assert cmd_agy[cmd_agy.index("--effort") + 1] == "low"

    ev = cli_bridge.parse_stream_event(
        json.dumps({
            "type": "result",
            "result": "ok",
            "usage": {"input_tokens": 50, "output_tokens": 10, "cache_read_input_tokens": 1200},
        })
    )
    assert ev[0]["cache_read_tokens"] == 1200

    calls: list[str] = []

    def fake_stream(agent, role, prompt, **kwargs):
        calls.append(role)
        return {
            "run_id": 1,
            "agent": agent,
            "role": role,
            "model": "sonnet",
            "status": "success",
            "output": "Implemented",
            "tokens_in": 100,
            "tokens_out": 20,
            "cache_read_tokens": 400,
            "cache_creation_tokens": 0,
            "duration_ms": 30,
            "conversation_id": "",
            "trace": [],
        }

    with TestClient(app) as client:
        with db_session() as conn:
            cur = conn.execute(
                "INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at) VALUES (?, 'agy', ?, ?, 'proposed', ?)",
                ("opt-sess", plan_txt, json.dumps({"builder_agent": "claude", "planner_agent": "agy"}), utc_now()),
            )
            msg_id = int(cur.lastrowid or 0)

        with monkeypatch.context() as m:
            m.setattr(main_mod, "invoke_cli_agent_stream", fake_stream)
            m.setattr(main_mod, "get_working_diff", lambda max_chars=3500: {"status": "", "stat": "", "patch": ""})
            res = client.post(f"/api/chat/delegate-async/{msg_id}", json={"audit_mode": "smart", "effort": "low"})
            assert res.status_code == 200
            client.get(f"/api/chat/stream/{res.json()['job_id']}")

        # Smart audit skipped Phase 2 LLM call when working diff was empty
        assert calls == ["Implementation Engineer"]

        stats = client.get("/api/agents/token-stats")
        assert stats.status_code == 200
        assert "by_agent" in stats.json() and "by_role" in stats.json()


def test_cli_output_ansi_stripping_and_truncation(tmp_path: Path, monkeypatch) -> None:
    # 1. ANSI escape codes, carriage-return progress bars, and verbose passing-test lines
    raw_sample = (
        "\x1b[32mStarting tests\x1b[0m\n"
        "Downloading 10%\rDownloading 50%\rDownloading 100%\n"
        "tests/test_sample.py::test_one PASSED [ 50%]\n"
        "  ✓ src/app.test.ts > renders header (4ms)\n"
        "FAILED tests/test_sample.py::test_two - AssertionError: 1 != 2\n"
    )
    cleaned = cli_bridge.strip_ansi_and_progress(raw_sample)
    assert "\x1b[" not in cleaned
    assert "Downloading 10%" not in cleaned
    assert "Downloading 100%" in cleaned
    assert "test_one PASSED" not in cleaned
    assert "renders header" not in cleaned
    assert "FAILED tests/test_sample.py::test_two" in cleaned

    # 2. <= 40 lines is returned without truncation or log file creation
    short_text = "\n".join(f"line {i}" for i in range(40))
    short_out = cli_bridge.truncate_subprocess_output(short_text, exit_code=0, log_dir=tmp_path)
    assert short_out == short_text
    assert list(tmp_path.glob("*.log")) == []

    # 3. > 40 lines keeps first 15 + [... N lines omitted ...] + last 25 + log path + exit code
    long_lines = [f"\x1b[31mline {i}\x1b[0m" for i in range(1, 61)]
    raw_long = "\n".join(long_lines)
    truncated = cli_bridge.truncate_subprocess_output(raw_long, exit_code=2, log_dir=tmp_path, prefix="unit")
    out_lines = truncated.splitlines()

    assert out_lines[:15] == [f"line {i}" for i in range(1, 16)]
    assert out_lines[15] == "[... 20 lines omitted ...]"
    assert out_lines[16:41] == [f"line {i}" for i in range(36, 61)]
    assert "exit_code=2" in out_lines[41]
    assert "full_log=" in out_lines[41]

    log_files = list(tmp_path.glob("unit_*.log"))
    assert len(log_files) == 1
    assert str(log_files[0]) in out_lines[41]
    assert log_files[0].read_text(encoding="utf-8") == raw_long

    # 4. invoke_cli_agent applies pruning and truncation on subprocess output
    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout=raw_long, stderr="")

    with TestClient(app):
        with monkeypatch.context() as m:
            m.setattr(cli_bridge, "resolve_cli", lambda name: "/bin/true")
            m.setattr(cli_bridge.subprocess, "run", fake_run)
            m.setattr(cli_bridge, "LOGS_DIR", tmp_path)
            m.setattr(Path, "exists", lambda self: True)
            res = cli_bridge.invoke_cli_agent("agy", "tester", "Run check", include_context=False)

    assert res["status"] == "error"
    assert "[... 20 lines omitted ...]" in res["output"]
    assert "exit_code=1" in res["output"]
    assert "\x1b[" not in res["output"]


def test_watchdog_loop_and_zero_diff_detection() -> None:
    from backend.app.services import watchdog

    with TestClient(app):
        task_id = "loop-test-1"
        watchdog.clear_task_steps(task_id)

        # First failing command -> no interrupt yet
        r1 = watchdog.record_task_step(task_id, command="pytest tests/foo.py", tool_name="bash", success=False, diff_size=12)
        assert r1["interrupt"] is False

        # Different failing command -> no interrupt
        r2 = watchdog.record_task_step(task_id, command="pytest tests/bar.py", tool_name="bash", success=False, diff_size=5)
        assert r2["interrupt"] is False

        # Repeating the same failing command twice -> interrupt with forced pivot
        r3 = watchdog.record_task_step(task_id, command="pytest tests/bar.py", tool_name="bash", success=False, diff_size=5)
        assert r3["interrupt"] is True
        assert "SYSTEM_FORCED_PIVOT" in r3["message"]
        assert "failing assertion" in r3["message"]

        # Zero diff across 2 consecutive turns -> interrupt
        task_id_2 = "zero-diff-test-2"
        watchdog.clear_task_steps(task_id_2)
        z1 = watchdog.record_task_step(task_id_2, command="edit a.py", tool_name="edit", success=True, diff_size=0)
        assert z1["interrupt"] is False
        z2 = watchdog.record_task_step(task_id_2, command="edit b.py", tool_name="edit", success=True, diff_size=0)
        assert z2["interrupt"] is True
        assert "zero file diff" in z2["reason"]
        assert "SYSTEM_FORCED_PIVOT" in z2["message"]


def test_controller_state_header_and_auto_compaction(tmp_path: Path, monkeypatch) -> None:
    from backend.app.db import utc_now

    state_file = tmp_path / "state.json"
    specs_dir = tmp_path / "locked_specs"
    specs_dir.mkdir(parents=True, exist_ok=True)
    state_file.write_text(
        json.dumps({
            "resource_mode": "research",
            "recent_experiments": [
                {"id": 99, "title": "Vulkan KV Cache Quantization", "status": "running"},
                {"id": 98, "title": "Baseline Control", "status": "completed"},
            ],
        }),
        encoding="utf-8",
    )
    (specs_dir / "exp_99.json").write_text(
        json.dumps({
            "id": 99,
            "title": "Vulkan KV Cache Quantization",
            "script_path": "experiments/streamcoder_runner.py",
            "args": ["--mode", "plain", "--slice", "25"],
            "compute_budget_s": 1800,
            "spec_hash": "abcdef1234567890",
        }),
        encoding="utf-8",
    )

    with monkeypatch.context() as m:
        m.setattr(controller, "SHARED_STATE_PATH", state_file)
        m.setattr(controller, "LOCKED_SPECS_DIR", specs_dir)
        header = controller.build_state_header(
            task_id=99,
            recent_actions=["ran pytest", "patched cli_bridge", "checked diff"],
            next_milestone="verify q8_0 VRAM",
        )

    assert "STATE_HEADER:" in header
    assert "99" in header
    assert "abcdef1234" in header
    assert "verify q8_0 VRAM" in header
    assert len(header) // 4 < 300

    with TestClient(app):
        sess = "compact-test-sess"
        with db_session() as conn:
            conn.execute("DELETE FROM chat_messages WHERE session_id = ?", (sess,))
            for i in range(6):
                conn.execute(
                    "INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at) VALUES (?, ?, ?, ?, 'none', ?)",
                    (sess, "user" if i % 2 == 0 else "agy", f"Turn {i} " + ("x" * 600), json.dumps({"conversation_id": "conv-old"}), utc_now()),
                )

        with monkeypatch.context() as m:
            m.setattr(controller, "SHARED_STATE_PATH", state_file)
            m.setattr(controller, "LOCKED_SPECS_DIR", specs_dir)
            res = controller.check_and_compact_session(sess, token_limit=1000, task_id=99)

        assert res["compacted"] is True
        assert res["reset_thread"] is True
        assert 1 <= len(res["decisions_and_findings"]) <= 5

        with db_session() as conn:
            rows = conn.execute("SELECT sender, content, plan_json FROM chat_messages WHERE session_id = ? ORDER BY id ASC", (sess,)).fetchall()
            assert any(r["sender"] == "system" and "decisions_and_findings:" in r["content"] for r in rows)
            for r in rows:
                assert "conv-old" not in (r["plan_json"] or "")


def test_sqlite_pragmas_enforced(tmp_path: Path) -> None:
    from backend.app.db import get_connection

    conn = get_connection(tmp_path / "pragma_test.db")
    try:
        assert conn.execute("PRAGMA journal_mode;").fetchone()[0].lower() == "wal"
        assert conn.execute("PRAGMA synchronous;").fetchone()[0] == 1  # NORMAL
        assert conn.execute("PRAGMA busy_timeout;").fetchone()[0] == 5000
        assert conn.execute("PRAGMA temp_store;").fetchone()[0] == 2  # MEMORY
    finally:
        conn.close()


def test_telemetry_sse_and_context_budget_endpoints() -> None:
    with TestClient(app) as client:
        # SSE endpoint throttled to 250ms-500ms batches
        sse = client.get("/api/telemetry/sse?once=1&interval_ms=100")
        assert sse.status_code == 200
        assert "text/event-stream" in sse.headers["content-type"]
        assert "event: telemetry" in sse.text
        data_line = next(ln for ln in sse.text.splitlines() if ln.startswith("data: "))
        payload = json.loads(data_line.removeprefix("data: "))
        assert payload["batch_interval_ms"] == 250  # clamped to >= 250ms
        assert "ram" in payload and "cpu" in payload and "active_logs" in payload

        # Context budget + compact endpoints
        budget = client.get("/api/chat/context-budget?session_id=default&token_limit=16000")
        assert budget.status_code == 200
        assert "pct_used" in budget.json()
        compact = client.post("/api/chat/compact", json={"session_id": "sse-compact-test", "token_limit": 16000, "force": True})
        assert compact.status_code == 200
        assert compact.json()["compacted"] is True


def test_chat_turn_limits_allow_long_runs(monkeypatch):
    import sys
    from backend.app import config
    from backend.app.services import cli_bridge

    assert config.CHAT_TURN_TIMEOUT_S >= 6 * 3600
    assert config.CHAT_STALL_TIMEOUT_S > 600

    monkeypatch.setattr(cli_bridge, "CHAT_TURN_TIMEOUT_S", 1)
    monkeypatch.setattr(cli_bridge, "resolve_cli", lambda agent: sys.executable)
    monkeypatch.setattr(
        cli_bridge,
        "_build_cli_command",
        lambda agent, cli_bin, full_prompt, eff_mode, model, stream=False, conversation_id=None: (
            [sys.executable, "-c", "import time; time.sleep(5)"], full_prompt,
        ),
    )
    res = cli_bridge.invoke_cli_agent_stream("agy", "Tester", "hello", include_context=False)
    assert res["status"] == "timeout"


def test_keep_awake_holds_and_releases(monkeypatch):
    from backend.app.services import keep_awake

    monkeypatch.setattr(keep_awake.shutil, "which", lambda name: "/usr/bin/env")
    real = keep_awake.subprocess.Popen
    monkeypatch.setattr(keep_awake.subprocess, "Popen", lambda cmd, **kw: real(["sleep", "30"], **kw))
    keep_awake.set_keep_awake(True)
    assert keep_awake.is_active()
    keep_awake.set_keep_awake(False)
    assert not keep_awake.is_active()
