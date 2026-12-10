#!/usr/bin/env bash
# One-command overnight run for diff-repair Steps 1 + 2 (docs/research/DIFF_REPAIR_PLAN.md). Uses the GPU.
#   setup/overnight_mine.sh            # target 1500 tasks
#   TARGET=300 setup/overnight_mine.sh # shorter
# Order: Step 1 table from saved results (CPU) -> start gemma4-mtp -> grow the task pool -> mine pairs -> stop server.
# Everything is restartable: re-running continues where it stopped. Logs: logs/mine/.
set -euo pipefail
cd "$(dirname "$0")/.."
TARGET="${TARGET:-1500}"
mkdir -p logs/mine data/cache
ts=$(date +%Y%m%d-%H%M)
base=$(ls results/20261202-2054_gemma4.jsonl results/20261205-0012_gemma4.jsonl 2>/dev/null || true)
if [ -n "$base" ]; then
  python tools/repair_pairs.py $base --pairs-out data/cache/repair_pairs_eval.jsonl \
    --json-out data/cache/repair_pairs_summary.json | tee "logs/mine/$ts-step1.txt"
fi
KV_CACHE_QUANT=0 setup/arm_server.sh gemma4-mtp
trap 'systemctl --user stop sc-gen || true' EXIT
for i in $(seq 1 60); do curl -sf http://127.0.0.1:8080/health >/dev/null && break; sleep 5; done
python tools/expand_tasks.py --model gemma4 --target "$TARGET" 2>&1 | tee "logs/mine/$ts-expand.txt"
python tools/mine_pairs.py --model gemma4 2>&1 | tee "logs/mine/$ts-mine.txt"
