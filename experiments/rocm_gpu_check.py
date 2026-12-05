#!/usr/bin/env python3
"""PyTorch ROCm GPU benchmark for Jivvy AI Research Lab (verifies 6700 XT -> gfx1030 override)."""
from __future__ import annotations

import argparse
import json
import os
import time

import torch


def run_gpu_benchmark(iterations: int, size: int) -> dict[str, float | int | str]:
    if not torch.cuda.is_available():
        raise RuntimeError(
            "ROCm/CUDA device not available. Ensure HSA_OVERRIDE_GFX_VERSION=10.3.0 is set for RX 6700 XT."
        )

    props = torch.cuda.get_device_properties(0)
    device = torch.device("cuda:0")
    torch.cuda.reset_peak_memory_stats(device)

    a = torch.randn((size, size), device=device, dtype=torch.float16)
    b = torch.randn((size, size), device=device, dtype=torch.float16)

    # Warmup
    _ = a @ b
    torch.cuda.synchronize(device)

    t0 = time.perf_counter()
    acc = 0.0
    for _ in range(max(1, iterations)):
        c = a @ b
        acc += float(c[0, 0].item())
    torch.cuda.synchronize(device)
    elapsed = max(1e-6, time.perf_counter() - t0)

    vram_mb = round(torch.cuda.max_memory_allocated(device) / (1024 * 1024), 2)
    ops_equiv = iterations * size
    return {
        "device_name": props.name,
        "gcn_arch": getattr(props, "gcnArchName", "unknown"),
        "hsa_override": os.environ.get("HSA_OVERRIDE_GFX_VERSION", ""),
        "tokens_per_sec": round(ops_equiv / elapsed, 2),
        "latency_ms": round((elapsed / max(1, iterations)) * 1000.0, 4),
        "vram_mb": vram_mb,
        "elapsed_s": round(elapsed, 4),
        "checksum": round(acc, 4),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=50)
    parser.add_argument("--size", type=int, default=2048)
    args = parser.parse_args()

    print(
        f"Starting rocm_gpu_check: iterations={args.iterations}, size={args.size}, "
        f"HSA_OVERRIDE_GFX_VERSION={os.environ.get('HSA_OVERRIDE_GFX_VERSION', '<unset>')}",
        flush=True,
    )
    metrics = run_gpu_benchmark(args.iterations, args.size)
    print(f"METRICS_JSON: {json.dumps(metrics)}", flush=True)


if __name__ == "__main__":
    main()
