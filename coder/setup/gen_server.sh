#!/usr/bin/env bash
# Coder model server on the eGPU (Vulkan1), port 8080, inside the memory fence.
#   setup/gen_server.sh [gguf file in models/]      default: qwen2.5-coder-7b-instruct-q4_k_m.gguf
#   MEM=6G setup/gen_server.sh ...                  override the host-RAM cap (default 4G)
#   CRAM=0 setup/gen_server.sh ...                  prompt-cache RAM cap in MB (default 512; 0 = fallback if host RAM spikes)
#   CTX=32768 EXTRA="--jinja -np 4" setup/gen_server.sh granite-4.2-8b-Q4_K_M.gguf   (Granite modes)
# -lm dio (no mmap, direct IO): weights are copied to VRAM and not kept mapped in host RAM (the 2026-11-27 crash had
# llama-server at ~8.7 GB host RSS). Stop: systemctl --user stop sc-gen   Logs: journalctl --user -u sc-gen
# -cram 512: prompt cache in host RAM capped at 512 MB. This build defaults to 8 GB; that grew llama-server to 6.3 GB and
# got it killed at its cap on 2026-12-01 (and is the likely cause of the 2026-11-27 crash).
set -euo pipefail
cd "$(dirname "$0")/.."
setup/caps.sh
FILE="${1:-qwen2.5-coder-7b-instruct-q4_k_m.gguf}"
MEM="${MEM:-4G}"
[ -f "models/$FILE" ] || { echo "no models/$FILE"; exit 1; }
systemctl --user stop sc-gen 2>/dev/null || true
systemctl --user reset-failed sc-gen 2>/dev/null || true
# ROCm build: LLAMA_SERVER=<path to HIP llama-server> DEVICE=ROCm0 HSA_OVERRIDE_GFX_VERSION=10.3.0 (default stays Vulkan).
# A systemd --user unit does not inherit the caller's environment, so the HSA override is passed explicitly.
HSA=()
[ -n "${HSA_OVERRIDE_GFX_VERSION:-}" ] && HSA=(--setenv=HSA_OVERRIDE_GFX_VERSION="$HSA_OVERRIDE_GFX_VERSION")
SERVER="${LLAMA_SERVER:-./llama.cpp/build/bin/llama-server}"
# Load the shared libraries next to the binary: a build made before the project moved still has the old path baked in.
LIBS="$(cd "$(dirname "$SERVER")" && pwd)"
# ROCm: context checkpoints (GPU -> host copies during prompt processing) cut prompt speed ~5x on the RX 6700 XT
# (67 -> 300-440 t/s, measured 2026-12-04). Turn them off for ROCm only. Override with ROCM_CTXCP=<n>.
ROCM=()
[[ "${DEVICE:-Vulkan1}" == ROCm* ]] && ROCM=(-ctxcp "${ROCM_CTXCP:-0}")
# KV-cache quantization (default enabled to reduce VRAM footprint; set KV_CACHE_QUANT=0 to disable).
KV_CACHE_ARGS=()
if [ "${KV_CACHE_QUANT:-1}" != "0" ]; then
  KV_CACHE_ARGS=(-ctk "${KV_CACHE_TYPE_K:-q8_0}" -ctv "${KV_CACHE_TYPE_V:-q8_0}")
fi
systemd-run --user --quiet --collect --unit=sc-gen --slice=streamcoder.slice \
  -p MemoryMax="$MEM" -p MemorySwapMax=0 -p TasksMax=256 -p RuntimeMaxSec=12h \
  --working-directory="$PWD" "${HSA[@]}" --setenv=LD_LIBRARY_PATH="$LIBS" \
  "$SERVER" -m "models/$FILE" -lm dio \
  -cram "${CRAM:-512}" --device "${DEVICE:-Vulkan1}" -ngl 99 -c "${CTX:-8192}" -fa on --port 8080 "${ROCM[@]}" "${KV_CACHE_ARGS[@]}" ${EXTRA:-}
for i in $(seq 1 180); do
  if curl -sf http://127.0.0.1:8080/health >/dev/null; then echo "sc-gen up ($FILE, cap $MEM)"; exit 0; fi
  systemctl --user is-active --quiet sc-gen || { echo "sc-gen died:"; journalctl --user -u sc-gen -n 15 --no-pager; exit 1; }
  sleep 1
done
echo "sc-gen not healthy after 180 s; stopping it"; systemctl --user stop sc-gen; exit 1
