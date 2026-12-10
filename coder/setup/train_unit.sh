#!/usr/bin/env bash
# Runs ONE training job (QLoRA) in its own memory-capped systemd unit inside streamcoder.slice.
# Why: QLoRA run #44 loaded gemma-4-12B with no cap, reached ~20 GB of host RAM, was OOM-killed by the
# kernel mid-GPU-call, got stuck in the AMD driver (state D) and took the Lab service down with it.
#
# Usage:  MEM=10G setup/train_unit.sh python ../experiments/qlora_smoke.py --model <dir> --steps 10
# Kill:   systemctl --user stop sc-train
#
# Refuses to start if: sc-gen (llama-server) is running (it holds ~7.9 GB VRAM), sc-train already exists,
# or MemAvailable is below the cap + 2 GB headroom. The job also gets SC_TRAIN_MEM_BYTES so it can stop
# itself cleanly (src/ramguard.py) BEFORE the kernel has to kill it inside a GPU call.
set -euo pipefail
MEM="${MEM:-10G}"
UNIT="${UNIT:-sc-train}"
MAX_SEC="${MAX_SEC:-3600}"
here="$(cd "$(dirname "$0")" && pwd)"
[ $# -gt 0 ] || { echo "usage: MEM=10G $0 <command...>"; exit 2; }

if systemctl --user is-active --quiet sc-gen; then
  echo "refusing: sc-gen (llama-server) is running; stop it first: systemctl --user stop sc-gen"; exit 1
fi
if systemctl --user status "$UNIT" >/dev/null 2>&1; then
  echo "refusing: $UNIT already exists (still running or failed): systemctl --user reset-failed $UNIT"; exit 1
fi
to_bytes() { numfmt --from=iec "$1"; }
cap=$(to_bytes "$MEM")
avail=$(( $(awk '/MemAvailable/ {print $2}' /proc/meminfo) * 1024 ))
if (( avail < cap + 2*1024**3 )); then
  echo "refusing: MemAvailable $(numfmt --to=iec $avail) < cap $MEM + 2G headroom (close big apps, e.g. hub-laya.service)"; exit 1
fi
"$here/caps.sh"
echo "starting $UNIT: MemoryMax=$MEM, no swap, runtime cap ${MAX_SEC}s"
exec systemd-run --user --unit="$UNIT" --slice=streamcoder.slice --collect --wait --pty --same-dir \
  -p MemoryMax="$MEM" -p MemoryHigh="$(( cap * 9 / 10 ))" -p MemorySwapMax=0 -p TasksMax=512 \
  -p RuntimeMaxSec="$MAX_SEC" -p OOMPolicy=kill \
  -E SC_TRAIN_MEM_BYTES="$cap" -E HSA_OVERRIDE_GFX_VERSION=10.3.0 -E HF_HUB_OFFLINE=1 \
  -- "$@"
