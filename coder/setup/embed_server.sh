#!/usr/bin/env bash
# CPU-only embedding server for library search (config.yaml library.backend: embed), inside the memory fence.
# Runs beside the GPU coder server; uses port 8081. Model: nomic-embed-text-v1.5 (Q8_0, ~146 MB).
# Download: https://huggingface.co/nomic-ai/nomic-embed-text-v1.5-GGUF -> models/
# The model's max input is 2048 tokens; src/library.py trims long chunks before embedding.
# Stop: systemctl --user stop sc-embed
set -euo pipefail
cd "$(dirname "$0")/.."
setup/caps.sh
systemctl --user stop sc-embed 2>/dev/null || true
systemctl --user reset-failed sc-embed 2>/dev/null || true
systemd-run --user --quiet --collect --unit=sc-embed --slice=streamcoder.slice \
  -p MemoryMax="${MEM:-2G}" -p MemorySwapMax=0 -p TasksMax=64 -p RuntimeMaxSec=12h \
  --working-directory="$PWD" \
  ./llama.cpp/build/bin/llama-server -m models/nomic-embed-text-v1.5.Q8_0.gguf \
  --embeddings --pooling mean --device none -ngl 0 --port 8081 \
  -c 8192 -np 4 -b 2048 -ub 2048 -t 8
for i in $(seq 1 60); do
  curl -sf http://127.0.0.1:8081/health >/dev/null && { echo "sc-embed up"; exit 0; }
  sleep 1
done
echo "sc-embed not healthy after 60 s"; exit 1
