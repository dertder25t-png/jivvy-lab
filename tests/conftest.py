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

# The app's SecurityMiddleware treats non-loopback clients / unknown Hosts as remote (locked).
# Make test clients look like a local browser/labctl by default.
from starlette.testclient import TestClient as _TC

_orig_tc_init = _TC.__init__


def _local_tc_init(self, app, base_url="http://127.0.0.1:8420", *a, **kw):
    kw.setdefault("client", ("127.0.0.1", 50000))
    _orig_tc_init(self, app, base_url, *a, **kw)


_TC.__init__ = _local_tc_init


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


@pytest.fixture(autouse=True)
def _no_real_ai_cli():
    """Never launch real claude/gemini/agy sessions from tests: e.g. an experiment finishing wakes the
    chat agent, which used to start paid AI sessions that outlived the test run. Tests that need a CLI
    patch resolve_cli/invoke themselves. Uses its own MonkeyPatch so it doesn't reorder other tests' undo."""
    from backend.app.services import cli_bridge

    mp = pytest.MonkeyPatch()
    mp.setattr(cli_bridge, "resolve_cli", lambda name: "/nonexistent/jivvy-test-no-cli")
    yield
    mp.undo()
