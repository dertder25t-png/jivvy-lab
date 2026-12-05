from __future__ import annotations

import os
import tempfile
from pathlib import Path

# Isolate pytest runs from the live research_state/jivvy.db
_TEST_STATE_DIR = Path(tempfile.mkdtemp(prefix="jivvy_pytest_"))
os.environ["JIVVY_STATE_DIR"] = str(_TEST_STATE_DIR)
os.environ["JIVVY_DB_PATH"] = str(_TEST_STATE_DIR / "jivvy_test.db")
os.environ["JIVVY_HIDDEN_EVALS_DIR"] = str(_TEST_STATE_DIR / "hidden_evals")
