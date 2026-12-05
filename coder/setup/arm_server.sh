#!/usr/bin/env bash
# Single-slot (-np 1) server for one 2026-12-02 shootout arm, inside the memory fence (via gen_server.sh).
#   setup/arm_server.sh <arm> [extra llama-server flags]
#   NP=4 CTX=32768 setup/arm_server.sh gemma4-mtp      pinned domain brains (one slot per domain, 8k each)
set -euo pipefail
cd "$(dirname "$0")/.."
ARM="$1"; shift
KV="-ctk f16 -ctv f16"   # 2026-12-02 night 4: explicit (also the build default)
dr() { echo "--spec-draft-model models/$1 --spec-draft-device ${DEVICE:-Vulkan1} --spec-draft-ngl 99"; }
case "$ARM" in
  14b)             F=qwen2.5-coder-14b-instruct-q4_k_m.gguf; S="" ;;
  14b-draft)       F=qwen2.5-coder-14b-instruct-q4_k_m.gguf; S="--spec-type draft-simple $(dr qwen2.5-coder-0.5b-instruct-q8_0.gguf) --spec-draft-n-max 6 --spec-draft-p-min 0.4" ;;
  gemma4)          F=gemma-4-12b-it-qat-q4_0.gguf; S="" ;;
  gemma4-mtp)      F=gemma-4-12b-it-qat-q4_0.gguf; S="--spec-type draft-mtp $(dr mtp-gemma-4-12b-it-qat-q4_0.gguf)" ;;
  gemma4-mtp-ng)   F=gemma-4-12b-it-qat-q4_0.gguf; S="--spec-type draft-mtp,ngram-map-k4v $(dr mtp-gemma-4-12b-it-qat-q4_0.gguf) $KV" ;;
  gemma4-dflash)   F=gemma-4-12b-it-qat-q4_0.gguf; S="--spec-type draft-dflash $(dr gemma-4-12b-it-dflash-q4_k_m.gguf) $KV" ;;
  gemma4-dflash-ng) F=gemma-4-12b-it-qat-q4_0.gguf; S="--spec-type draft-dflash,ngram-map-k4v $(dr gemma-4-12b-it-dflash-q4_k_m.gguf) $KV" ;;
  mellum-instruct) F=mellum2.1-12b-a2.5b-instruct-q4_k_m.gguf; S="$KV" ;;
  ornith)          F=ornith-1.5-9b-q4_k_m.gguf; S="$KV" ;;
  *) echo "unknown arm $ARM"; exit 1 ;;
esac
CTX="${CTX:-8192}" EXTRA="-np ${NP:-1} --jinja $S $*" setup/gen_server.sh "$F"
