from __future__ import annotations

import json
import subprocess
import sys

from fastapi.testclient import TestClient

from backend.app.db import db_session, utc_now
from backend.app.main import app
from backend.app.routes.chat import _build_chat_history_block
from backend.app.services import cli_bridge


def test_lab_shutdown_terminates_tracked_chat_cli():
    with TestClient(app):
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
        cli_bridge._track_cli_proc(proc)
    # leaving the context runs lifespan shutdown
    assert proc.poll() is not None
    assert proc not in cli_bridge._ACTIVE_CLI_PROCS


def test_compacted_summary_findings_survive_history_block():
    sid = "compact-findings-test"
    header = "STATE HEADER " + ("x" * 600)
    findings = ["- [user] chose Gemma 4 12B as teacher", "- [claude] QLoRA run needs a memory cap"]
    content = header + "\n\ndecisions_and_findings:\n" + "\n".join(findings)
    with TestClient(app):
        with db_session() as conn:
            conn.execute(
                "INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at) VALUES (?, 'system', ?, ?, 'none', ?)",
                (sid, content, json.dumps({"compacted": True, "decisions_and_findings": findings}), utc_now()),
            )
        block = _build_chat_history_block(sid)
    assert "chose Gemma 4 12B as teacher" in block
    assert "QLoRA run needs a memory cap" in block
