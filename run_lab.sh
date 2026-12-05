#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
RELOAD_ARGS=()
if [[ "${JIVVY_RELOAD:-0}" == "1" ]]; then
    RELOAD_ARGS=(--reload --reload-dir backend)
fi
exec .venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8420 "${RELOAD_ARGS[@]}"
