from __future__ import annotations

import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.config import HIDDEN_EVALS_DIR
from backend.app.main import app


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
