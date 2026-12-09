"""Agent-adjustable memory/swap limits with hard safety bounds enforced in code.

Settings live in lab_settings key 'memory_limits'. The bounds below are NOT editable through any API.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from typing import Any

from ..db import db_session
from . import memory_guard as mg

HELPER = "/usr/local/sbin/jivvy-swapctl"
SETTING_KEY = "memory_limits"
FIELDS = ("memory_high_gb", "memory_max_gb", "memory_swap_max_gb", "memguard_warn_gb", "memguard_kill_gb", "psi_full_kill")
UNIT = "jivvy-lab.service"

# ---- hard bounds (single place). T = MemTotal in GB. ----
MAX_RESERVE_GB = 6.0       # memory_max <= T - 6
MEMORY_MAX_MIN_GB = 4.0
MEMORY_HIGH_MIN_GB = 2.0
SWAP_MAX_RANGE_GB = (0.0, 16.0)
KILL_RANGE_GB = (1.5, 8.0)
WARN_ABOVE_KILL_GB = 1.0   # warn >= kill + 1
WARN_MAX_GB = 16.0
PSI_RANGE = (10.0, 80.0)
EXP_MEMORY_MIN_GB = 0.5


def total_gb() -> float:
    return mg.read_meminfo().get("MemTotal", 0) / mg._GB


def defaults() -> dict[str, float]:
    return {
        "memory_high_gb": 16.0, "memory_max_gb": 18.0, "memory_swap_max_gb": 0.25,
        "memguard_warn_gb": mg._env_float("JIVVY_MEMGUARD_WARN_GB", 6),
        "memguard_kill_gb": mg._env_float("JIVVY_MEMGUARD_KILL_GB", 2.5),
        "psi_full_kill": mg._env_float("JIVVY_MEMGUARD_PSI_FULL_KILL", 40),
    }


def load_saved() -> dict[str, float] | None:
    try:
        with db_session() as conn:
            row = conn.execute("SELECT value_json FROM lab_settings WHERE key = ?", (SETTING_KEY,)).fetchone()
        if row:
            d = json.loads(row["value_json"])
            if isinstance(d, dict):
                return {k: float(d[k]) for k in FIELDS if k in d}
    except Exception:
        pass
    return None


def get_settings() -> dict[str, float]:
    out = defaults()
    out.update(load_saved() or {})
    return out


def compute_bounds(s: dict[str, float], total: float | None = None) -> dict[str, dict[str, float]]:
    t = total_gb() if total is None else total
    mx_hi = round(max(MEMORY_MAX_MIN_GB, t - MAX_RESERVE_GB), 2)
    mx = s["memory_max_gb"]
    kill = s["memguard_kill_gb"]
    return {
        "memory_max_gb": {"min": MEMORY_MAX_MIN_GB, "max": mx_hi},
        "memory_high_gb": {"min": MEMORY_HIGH_MIN_GB, "max": mx},
        "memory_swap_max_gb": {"min": SWAP_MAX_RANGE_GB[0], "max": SWAP_MAX_RANGE_GB[1]},
        "memguard_kill_gb": {"min": KILL_RANGE_GB[0], "max": KILL_RANGE_GB[1]},
        "memguard_warn_gb": {"min": round(kill + WARN_ABOVE_KILL_GB, 2), "max": WARN_MAX_GB},
        "psi_full_kill": {"min": PSI_RANGE[0], "max": PSI_RANGE[1]},
    }


_MSG = {
    "memory_max_gb": "memory_max_gb (hard cap of the lab) must be between {min:g} and {max:g} GB (the laptop keeps {res:g} GB for itself)",
    "memory_high_gb": "memory_high_gb (soft cap) must be between {min:g} GB and memory_max_gb ({max:g} GB)",
    "memory_swap_max_gb": "memory_swap_max_gb must be between {min:g} and {max:g} GB",
    "memguard_kill_gb": "memguard_kill_gb must be between {min:g} and {max:g} GB (the memory guard cannot be disabled)",
    "memguard_warn_gb": "memguard_warn_gb must be between memguard_kill_gb + 1 ({min:g} GB) and {max:g} GB",
    "psi_full_kill": "psi_full_kill must be between {min:g} and {max:g} (percent)",
}


def validate(new: dict[str, float]) -> str | None:
    """Return a plain-language error naming the violated bound, or None."""
    b = compute_bounds(new)
    for f in FIELDS:
        v = new[f]
        if not (b[f]["min"] <= v <= b[f]["max"]):
            return _MSG[f].format(res=MAX_RESERVE_GB, **b[f]) + f"; got {v:g}"
    return None


def memory_max_gb() -> float:
    return get_settings()["memory_max_gb"]


# ---- applying ----
def _systemctl_args(s: dict[str, float]) -> list[str]:
    return ["systemctl", "--user", "set-property", UNIT,
            f"MemoryHigh={round(s['memory_high_gb'] * 1024)}M",
            f"MemoryMax={round(s['memory_max_gb'] * 1024)}M",
            f"MemorySwapMax={round(s['memory_swap_max_gb'] * 1024)}M"]


def run_systemctl(args: list[str]) -> tuple[int, str]:
    r = subprocess.run(args, capture_output=True, text=True, timeout=30)
    return r.returncode, (r.stderr or r.stdout or "").strip()


def apply_cgroup(s: dict[str, float]) -> None:
    """Persistently apply the cgroup fields. Raises RuntimeError with stderr on failure."""
    rc, err = run_systemctl(_systemctl_args(s))
    if rc != 0:
        raise RuntimeError(err or f"systemctl exited {rc}")


def reapply_saved_on_startup() -> None:
    s = load_saved()
    if not s:
        return
    full = {**defaults(), **s}
    if validate(full):
        return
    apply_cgroup(full)


# ---- reading state ----
def applied() -> dict[str, float | None]:
    cg = mg.cgroup_dir()

    def gb(name: str) -> float | None:
        v = mg._cg_int(cg, name)
        return None if v is None else round(v / mg._GB, 3)
    return {"cgroup_high_gb": gb("memory.high"), "cgroup_max_gb": gb("memory.max"), "cgroup_swap_max_gb": gb("memory.swap.max")}


def helper_installed() -> bool:
    if not os.path.exists(HELPER):
        return False
    try:
        return subprocess.run(["sudo", "-n", "-l", HELPER], capture_output=True, timeout=10).returncode == 0
    except Exception:
        return False


def swap_info(installed: bool | None = None) -> dict[str, Any]:
    devices = []
    for line in (mg._read("/proc/swaps") or "").splitlines()[1:]:
        p = line.split()
        if len(p) >= 4:
            try:
                devices.append({"name": p[0], "type": p[1], "size_gb": round(int(p[2]) * 1024 / mg._GB, 2),
                                "used_gb": round(int(p[3]) * 1024 / mg._GB, 2)})
            except ValueError:
                pass
    return {"total_gb": round(sum(d["size_gb"] for d in devices), 2), "used_gb": round(sum(d["used_gb"] for d in devices), 2),
            "devices": devices, "helper_installed": helper_installed() if installed is None else installed}


def history(n: int = 20) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM watchdog_events WHERE event_type IN ('memory_limits_changed','swap_changed','memguard_kill','exp_memory_kill') "
            "ORDER BY id DESC LIMIT ?", (n,)).fetchall()
    return [dict(r) for r in rows]


def full_state() -> dict[str, Any]:
    s = get_settings()
    return {"settings": s, "bounds": compute_bounds(s), "applied": applied(), "swap": swap_info(), "history": history()}


def safe_full_state() -> dict[str, Any]:
    try:
        return full_state()
    except Exception as exc:
        return {"error": f"limits unavailable: {exc}"}


# ---- cached thresholds for the guard ----
_CACHE_LOCK = threading.Lock()
_CACHE: dict[str, Any] = {"at": 0.0, "s": None}


def cached_settings(ttl: float = 5.0) -> dict[str, float] | None:
    """Saved settings for the guard thread (None = nothing saved / unreadable -> env defaults)."""
    now = time.monotonic()
    with _CACHE_LOCK:
        if now - _CACHE["at"] < ttl:
            return _CACHE["s"]
    s = load_saved()
    full = None
    if s:
        merged = {**defaults(), **s}
        full = merged if validate(merged) is None else None
    with _CACHE_LOCK:
        _CACHE.update(at=now, s=full)
    return full


def invalidate_cache() -> None:
    with _CACHE_LOCK:
        _CACHE["at"] = 0.0
