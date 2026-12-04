#!/usr/bin/env python3
"""Deterministic local AI benchmark for Jivvy AI Research Lab controller verification."""
from __future__ import annotations

import argparse
import json
import math
import time


def run_benchmark(iterations: int, dim: int, seed: int) -> dict[str, float | int]:
    t0 = time.perf_counter()
    acc = 0.0
    correct = 0
    total = max(1, iterations)

    # Deterministic compute kernel (no external dependencies)
    for i in range(total):
        x = ((i + seed) % 97) / 97.0
        val = math.sin(x * dim) * math.cos(x * 0.5)
        acc += val
        if abs(val) < 0.85:
            correct += 1

    elapsed = max(1e-6, time.perf_counter() - t0)
    tokens_equiv = total * dim
    tokens_per_sec = round(tokens_equiv / elapsed, 2)
    latency_ms = round((elapsed / total) * 1000.0, 4)
    accuracy = round(correct / total, 4)

    return {
        "tokens_per_sec": tokens_per_sec,
        "latency_ms": latency_ms,
        "accuracy": accuracy,
        "vram_mb": 0.0,
        "elapsed_s": round(elapsed, 4),
        "checksum": round(acc, 6),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=25000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    print(f"Starting baseline_benchmark: iterations={args.iterations}, dim={args.dim}, seed={args.seed}", flush=True)
    metrics = run_benchmark(args.iterations, args.dim, args.seed)
    print(f"METRICS_JSON: {json.dumps(metrics)}", flush=True)


if __name__ == "__main__":
    main()
