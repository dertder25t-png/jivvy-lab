from __future__ import annotations

import os
import tempfile
from pathlib import Path

# Isolate pytest runs from the live research_state/jivvy.db
_TEST_STATE_DIR = Path(tempfile.mkdtemp(prefix="jivvy_pytest_"))
os.environ["JIVVY_STATE_DIR"] = str(_TEST_STATE_DIR)
os.environ["JIVVY_DB_PATH"] = str(_TEST_STATE_DIR / "jivvy_test.db")
os.environ["JIVVY_HIDDEN_EVALS_DIR"] = str(_TEST_STATE_DIR / "hidden_evals")

import pytest


@pytest.fixture(autouse=True)
def _reset_shared_lab_state():
    """Each test starts with no open alerts, no running jobs/experiments and no queued wake-ups,
    so tests can't affect each other through the shared test database or in-memory registries."""
    yield
    try:
        from backend.app.db import db_session
        from backend.app.routes import chat as chat_mod

        with chat_mod.CHAT_JOBS_LOCK:
            chat_mod.CHAT_JOBS.clear()
        with chat_mod.PENDING_WATCHERS_LOCK:
            chat_mod.PENDING_MANUAL_WATCHERS.clear()
        with db_session() as conn:
            conn.execute("UPDATE watchdog_events SET resolved = 1 WHERE resolved = 0")
            conn.execute("UPDATE experiments SET status = 'cancelled' WHERE status IN ('running', 'queued', 'paused')")
    except Exception:
        pass
