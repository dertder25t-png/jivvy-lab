#!/usr/bin/env bash
# VM-side runner for Stage 2 GRPO on Colab (same session flow as Stage 1: upload -> background run -> poll -> download).
#
# Local (from coder/benchmarks/contract_drift_v1):
#   tar czf /tmp/cdv1.tgz --exclude=node_modules --exclude=adapters --exclude=__pycache__ --exclude='./results/*' \
#       . results/train_sft_v1.jsonl
#   colab upload /tmp/cdv1.tgz /content/cd/cdv1.tgz ; colab upload colab_stage2_run.sh /content/cd/run.sh
# VM:  bash /content/cd/run.sh <train_grpo_stage2.py args...>  > /content/cd/run.log 2>&1   (launched detached)
# Output: /content/cd/out.tar (metrics.jsonl, rollouts.jsonl, train_metrics.json, step_*/ adapters)
set -euo pipefail
NODE_V=v22.22.1   # same as the lab box
cd /content/cd
mkdir -p cdv1 && tar xzf cdv1.tgz -C cdv1
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader

if ! node -v 2>/dev/null | grep -q '^v22'; then
  curl -fsSL "https://nodejs.org/dist/${NODE_V}/node-${NODE_V}-linux-x64.tar.xz" | tar xJ -C /opt
  export PATH="/opt/node-${NODE_V}-linux-x64/bin:$PATH"
fi
echo "node $(node -v)"
(cd cdv1 && npm ci --no-audit --no-fund --loglevel=error)   # exact lockfile versions (tsc 5.x, vitest 2.1.9)

pip install -q "transformers==5.26.0" "trl==1.20.0" "peft==0.22.0" "bitsandbytes==0.50.2" \
  "datasets==5.2.0" "accelerate==1.16.0"   # lab-box versions (dry-run verified)

OUT=/content/cd/out
cd cdv1
echo "STAGE train $(date -u +%T)"
python train_grpo_stage2.py --allow-download --output-dir "$OUT" "$@"
echo "STAGE pack $(date -u +%T)"
tar cf /content/cd/out.tar -C "$OUT" --exclude='checkpoint-*' .
echo "DONE"
