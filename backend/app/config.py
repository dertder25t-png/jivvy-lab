from __future__ import annotations

import os
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIST_DIR = ROOT_DIR / "frontend" / "dist"
STATE_DIR = Path(os.environ.get("JIVVY_STATE_DIR", str(ROOT_DIR / "research_state")))
DB_PATH = Path(os.environ.get("JIVVY_DB_PATH", str(STATE_DIR / "jivvy.db")))
LOGS_DIR = STATE_DIR / "logs"
LOCKED_SPECS_DIR = STATE_DIR / "locked_specs"
HIDDEN_EVALS_DIR = Path(os.environ.get("JIVVY_HIDDEN_EVALS_DIR", str(STATE_DIR / "hidden_evals")))
SHARED_STATE_PATH = STATE_DIR / "state.json"
CODER_DIR = Path(
    os.environ.get("JIVVY_CODER_DIR")
    or os.environ.get("JIVVY_STREAMCODER_DIR")
    or str(ROOT_DIR / "coder")
)
STREAMCODER_DIR = CODER_DIR
# Extra workspace directories passed to agent CLIs via --add-dir
AGENT_ADD_DIRS: list[Path] = [CODER_DIR]

for _d in (STATE_DIR, LOGS_DIR, LOCKED_SPECS_DIR, HIDDEN_EVALS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

RESOURCE_MODES: dict[str, dict[str, Any]] = {
    "research": {
        "label": "Research",
        "description": "Full local compute, eGPU preferred, active telemetry when UI connected.",
        "telemetry_interval_s": 2.0,
        "watchdog_interval_s": 5.0,
        "max_concurrent_experiments": 1,
        "allow_egpu": True,
        "allow_cloud_agents": True,
        "nice_level": 0,
    },
    "background": {
        "label": "Background",
        "description": "Low-priority queue execution with reduced polling.",
        "telemetry_interval_s": 5.0,
        "watchdog_interval_s": 10.0,
        "max_concurrent_experiments": 1,
        "allow_egpu": True,
        "allow_cloud_agents": False,
        "nice_level": 10,
    },
    "gaming": {
        "label": "Gaming",
        "description": "Pauses GPU experiments and frees eGPU immediately.",
        "telemetry_interval_s": 10.0,
        "watchdog_interval_s": 15.0,
        "max_concurrent_experiments": 0,
        "allow_egpu": False,
        "allow_cloud_agents": False,
        "nice_level": 19,
    },
    "battery": {
        "label": "Battery",
        "description": "Disables eGPU and pauses heavy runs to preserve laptop battery.",
        "telemetry_interval_s": 10.0,
        "watchdog_interval_s": 20.0,
        "max_concurrent_experiments": 0,
        "allow_egpu": False,
        "allow_cloud_agents": True,
        "nice_level": 15,
    },
    "overnight": {
        "label": "Overnight",
        "description": "Continuous queued runs with thermal watchdog and automatic recovery.",
        "telemetry_interval_s": 5.0,
        "watchdog_interval_s": 5.0,
        "max_concurrent_experiments": 1,
        "allow_egpu": True,
        "allow_cloud_agents": True,
        "nice_level": 5,
    },
}

DEFAULT_AGENT_CONFIGS: list[dict[str, Any]] = [
    {
        "agent": "gemini",
        "enabled": 1,
        "permission_mode": "plan",
        "token_budget_daily": 250000,
        "model_name": "gemini-2.5-pro",
        "cli_path": "/usr/local/bin/gemini",
    },
    {
        "agent": "claude",
        "enabled": 1,
        "permission_mode": "acceptEdits",
        "token_budget_daily": 250000,
        "model_name": "sonnet",
        "cli_path": "/home/caleb/.local/bin/claude",
    },
    {
        "agent": "agy",
        "enabled": 1,
        "permission_mode": "plan",
        "token_budget_daily": 250000,
        "model_name": "",
        "cli_path": "/home/caleb/.local/bin/agy",
    },
]

# Chat agent turn limits. Overnight benchmarks often run for over an hour, so a turn may stay open for 12 h.
# The silence limit must stay above the Claude CLI's 600 s maximum for one foreground command.
CHAT_TURN_TIMEOUT_S = int(os.environ.get("JIVVY_CHAT_TURN_TIMEOUT_S", str(12 * 3600)))
CHAT_STALL_TIMEOUT_S = int(os.environ.get("JIVVY_CHAT_STALL_TIMEOUT_S", "1200"))

# Chat reliability: auto-resume, context rotation, caps. All env-tunable.
def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


def _backoff_env(name: str, default: str) -> tuple[int, ...]:
    raw = os.environ.get(name, default)
    vals = tuple(max(0, int(x)) for x in raw.replace(" ", "").split(",") if x.strip().isdigit())
    return vals or (30, 120, 300)


# Max automatic retries (with --resume) after a stall/timeout, crash or transient API error. 0 disables.
CHAT_AUTO_RETRY_MAX = _int_env("JIVVY_CHAT_AUTO_RETRY_MAX", 3)
# Seconds to wait before retry 1, 2, 3 ... (the last value repeats).
CHAT_RETRY_BACKOFF_S = _backoff_env("JIVVY_CHAT_RETRY_BACKOFF_S", "30,120,300")
# Rotate to a fresh conversation (with a handoff summary) once one call's context passes this many tokens. 0 disables.
CHAT_CONTEXT_ROTATE_TOKENS = _int_env("JIVVY_CHAT_CONTEXT_ROTATE_TOKENS", 150000)
# Max automatic rotations inside a single turn (prompt-too-long recovery).
CHAT_MAX_ROTATIONS_PER_TURN = _int_env("JIVVY_CHAT_MAX_ROTATIONS_PER_TURN", 2)
# Hard cap on the prompt passed on the command line (Linux limits one argument to ~128 KB).
CHAT_PROMPT_MAX_CHARS = _int_env("JIVVY_CHAT_PROMPT_MAX_CHARS", 100000)
CHAT_SHARED_STATE_MAX_CHARS = _int_env("JIVVY_CHAT_SHARED_STATE_MAX_CHARS", 2500)
# In-memory chat job bounds.
CHAT_JOB_MAX_EVENTS = _int_env("JIVVY_CHAT_JOB_MAX_EVENTS", 20000)
CHAT_JOB_RETENTION_S = _int_env("JIVVY_CHAT_JOB_RETENTION_S", 6 * 3600)
# On startup, unanswered user messages newer than this many hours are marked interrupted.
CHAT_RECOVERY_WINDOW_H = _int_env("JIVVY_CHAT_RECOVERY_WINDOW_H", 24)
