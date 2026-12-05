"""Memory lockdown. Every heavy entry point calls ensure_capped() first.

If this process is not already inside streamcoder.slice, it re-runs itself there with
`systemd-run --scope` and a hard RAM cap (no swap). If that is impossible it refuses to run.
Node children (tsc, vitest) inherit the cap; src/eval._run also limits how many run at once.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

SLICE = "streamcoder.slice"
ROOT = Path(__file__).resolve().parents[1]


def in_slice() -> bool:
    try:
        return SLICE in Path("/proc/self/cgroup").read_text()
    except OSError:
        return False


def ensure_capped(mem_gb: int = 8) -> None:
    if in_slice():
        return
    if os.environ.get("STREAMCODER_CAPPED") == "1":
        sys.exit("guard: re-run under systemd-run did not land in streamcoder.slice; refusing to run uncapped")
    if not shutil.which("systemd-run"):
        sys.exit("guard: systemd-run not found; refusing to run uncapped")
    subprocess.run([str(ROOT / "setup" / "caps.sh")], check=True)
    os.environ["STREAMCODER_CAPPED"] = "1"
    high = max(1, mem_gb * 9 // 10)
    cmd = ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--slice={SLICE}",
           "-p", f"MemoryMax={mem_gb}G", "-p", f"MemoryHigh={high}G", "-p", "MemorySwapMax=0",
           "-p", "TasksMax=1024", "--", sys.executable, *sys.orig_argv[1:]]
    print(f"guard: running inside {SLICE} with a {mem_gb}G RAM cap", file=sys.stderr, flush=True)
    os.execvp(cmd[0], cmd)
