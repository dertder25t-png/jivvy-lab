#!/usr/bin/env python3
"""Thin Jivvy Lab wrapper around StreamCoder's src/eval.py.

Streams the eval output into the experiment log and ends with `METRICS_JSON: {...}`.
It does NOT start the model server; start it first (setup/arm_server.sh in StreamCoder).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT_DIR = os.environ.get(
    "JIVVY_CODER_DIR",
    os.environ.get("STREAMCODER_DIR", str(Path(__file__).resolve().parent.parent / "coder")),
)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--label", required=True)
    p.add_argument("--model", default="gemma4")
    p.add_argument("--model-file", default="gemma-4-12b-it-qat-q4_0.gguf")
    p.add_argument("--mode", choices=["plain", "cond-think768"], default="plain")
    p.add_argument("--slice", type=int, default=0, help="0 = full frozen dev set")
    p.add_argument("--backend", choices=["rocm", "vulkan"], default="rocm")
    p.add_argument("--streamcoder-dir", default=DEFAULT_DIR)
    a = p.parse_args()

    root = Path(a.streamcoder_dir)
    python = root / ".venv" / "bin" / "python"
    if not python.exists():
        print(f"error: {python} not found", flush=True)
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        summary = Path(tmp) / "summary.json"
        cmd = [str(python), "-u", "-m", "src.eval", "--model", a.model, "--model-file", a.model_file,
               "--label", a.label, "--require-backend", a.backend, "--summary-json", str(summary)]
        if a.mode != "plain":
            cmd += ["--mode", a.mode]
        if a.slice:
            cmd += ["--slice", str(a.slice), "--log-slice"]
        print("running: " + " ".join(cmd), flush=True)
        # stdout is inherited (live log) and the child stays in our process group, so Lab cancel reaches it.
        rc = subprocess.run(cmd, cwd=root).returncode
        if rc != 0:
            return rc if rc > 0 else 1
        if not summary.exists():
            print("error: eval finished without a summary", flush=True)
            return 3
        print("METRICS_JSON: " + summary.read_text(), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
