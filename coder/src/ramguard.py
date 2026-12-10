"""Soft host-RAM stop for training jobs (pairs with setup/train_unit.sh).

The unit's MemoryMax is the hard wall, but a kernel OOM kill that lands inside an AMD GPU driver call can leave
the process stuck in state D holding VRAM and RAM (QLoRA run #44). This watcher polls the cgroup's own usage and
exits the process at `frac` of the cap, while it is most likely in Python, not inside the driver.

    from src.ramguard import start
    start()   # no-op unless SC_TRAIN_MEM_BYTES is set
"""
import os
import sys
import threading
import time
from pathlib import Path


def cgroup_anon() -> int | None:
    """The unit's anonymous memory. Not memory.current: that also counts reclaimable file cache from the
    mmapped safetensors shards, which would stop a healthy load."""
    try:
        rel = Path("/proc/self/cgroup").read_text().strip().split("::", 1)[1]
        for line in (Path("/sys/fs/cgroup") / rel.lstrip("/") / "memory.stat").read_text().splitlines():
            if line.startswith("anon "):
                return int(line.split()[1])
    except (OSError, IndexError, ValueError):
        pass
    return None


def anon_rss() -> int:
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("RssAnon:"):
            return int(line.split()[1]) * 1024
    return 0


def start(frac: float = 0.85, every: float = 0.5) -> threading.Thread | None:
    cap = int(os.environ.get("SC_TRAIN_MEM_BYTES") or 0)
    if not cap:
        return None
    limit = int(cap * frac)

    def watch():
        while True:
            used = cgroup_anon() or anon_rss()
            if used > limit:
                print(f"ramguard: host RAM {used / 2**30:.1f} GB > {limit / 2**30:.1f} GB "
                      f"({frac:.0%} of the unit cap); stopping before the kernel OOM killer does", file=sys.stderr, flush=True)
                os._exit(75)
            time.sleep(every)

    t = threading.Thread(target=watch, name="ramguard", daemon=True)
    t.start()
    return t
