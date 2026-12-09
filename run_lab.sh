#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
RELOAD_ARGS=()
if [[ "${JIVVY_RELOAD:-0}" == "1" ]]; then
    RELOAD_ARGS=(--reload --reload-dir backend)
fi
# Same guardrail tunables as deploy/jivvy-lab.service; keep the two consistent.
# Supervise: restart uvicorn if it exits unexpectedly (Ctrl-C / SIGTERM still stop everything).
if [[ "${JIVVY_SUPERVISE:-0}" == "1" ]]; then
    trap 'exit 0' INT TERM
    while true; do
        .venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8420 "${RELOAD_ARGS[@]}" || true
        echo "[run_lab] uvicorn exited; restarting in 5s" >&2
        sleep 5
    done
fi
exec .venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8420 "${RELOAD_ARGS[@]}"
