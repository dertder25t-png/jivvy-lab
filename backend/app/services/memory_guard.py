"""Active memory guard: a daemon thread that SIGKILLs the biggest lab process before the laptop thrashes.

Only /proc and /sys reads in the hot path (no psutil, no DB). Runs in a plain thread so it keeps
working when the asyncio event loop is slow.
"""
from __future__ import annotations

import logging
import os
import signal
import threading
import time
from datetime import datetime, timezone
from typing import Any

_log = logging.getLogger("jivvy.memguard")
_GB = 1024 ** 3
_MB = 1024 ** 2
POLL_S = 1.0
COOLDOWN_S = 10.0
MIN_VICTIM_RSS = 500 * _MB
PSI_POLLS = 3


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except Exception:
        return default


def _thresholds() -> dict[str, float]:
    th = {
        "warn_gb": _env_float("JIVVY_MEMGUARD_WARN_GB", 6),
        "kill_gb": _env_float("JIVVY_MEMGUARD_KILL_GB", 2.5),
        "psi_full_kill": _env_float("JIVVY_MEMGUARD_PSI_FULL_KILL", 40),
        "enabled": _env_float("JIVVY_MEMGUARD_ENABLED", 1),
    }
    try:  # saved (bounded, cached ~5 s) settings override the env defaults
        from .memory_limits import cached_settings

        s = cached_settings()
        if s:
            th.update(warn_gb=s["memguard_warn_gb"], kill_gb=s["memguard_kill_gb"], psi_full_kill=s["psi_full_kill"])
    except Exception:
        pass
    return th


def _iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read(path: str) -> str | None:
    try:
        with open(path, "r") as f:
            return f.read()
    except Exception:
        return None


def read_meminfo() -> dict[str, int]:
    out: dict[str, int] = {}
    for line in (_read("/proc/meminfo") or "").splitlines():
        k, _, v = line.partition(":")
        parts = v.split()
        if parts and k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree"):
            try:
                out[k] = int(parts[0]) * 1024
            except ValueError:
                pass
    return out


def read_psi() -> tuple[float | None, float | None]:
    some = full = None
    for line in (_read("/proc/pressure/memory") or "").splitlines():
        parts = line.split()
        if not parts:
            continue
        for p in parts[1:]:
            if p.startswith("avg10="):
                try:
                    val = float(p[6:])
                except ValueError:
                    continue
                if parts[0] == "some":
                    some = val
                elif parts[0] == "full":
                    full = val
    return some, full


def cgroup_dir() -> str | None:
    """Our own cgroup v2 directory, derived from /proc/self/cgroup."""
    for line in (_read("/proc/self/cgroup") or "").splitlines():
        if line.startswith("0::"):
            rel = line[3:].strip()
            if rel.endswith(" (deleted)"):
                rel = rel[:-10]
            d = "/sys/fs/cgroup" + rel
            return d if os.path.isdir(d) else None
    return None


def _cg_int(cg: str | None, name: str) -> int | None:
    if not cg:
        return None
    raw = _read(os.path.join(cg, name))
    if raw is None:
        return None
    raw = raw.strip()
    if raw == "max":
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _cg_oom_kills(cg: str | None) -> int | None:
    if not cg:
        return None
    for line in (_read(os.path.join(cg, "memory.events")) or "").splitlines():
        k, _, v = line.partition(" ")
        if k == "oom_kill":
            try:
                return int(v)
            except ValueError:
                return None
    return None


def read_snapshot() -> dict[str, Any]:
    mi = read_meminfo()
    total = mi.get("MemTotal", 0)
    avail = mi.get("MemAvailable", 0)
    swt = mi.get("SwapTotal", 0)
    swf = mi.get("SwapFree", 0)
    some, full = read_psi()
    cg = cgroup_dir()

    def gb(v: int | None) -> float | None:
        return None if v is None else round(v / _GB, 2)

    return {
        "total_gb": round(total / _GB, 2),
        "available_gb": round(avail / _GB, 2),
        "used_pct": round(100.0 * (total - avail) / total, 1) if total else 0.0,
        "swap_total_gb": round(swt / _GB, 2),
        "swap_used_gb": round((swt - swf) / _GB, 2),
        "psi_some_avg10": some,
        "psi_full_avg10": full,
        "cgroup_current_gb": gb(_cg_int(cg, "memory.current")),
        "cgroup_high_gb": gb(_cg_int(cg, "memory.high")),
        "cgroup_max_gb": gb(_cg_int(cg, "memory.max")),
        "cgroup_oom_kills": _cg_oom_kills(cg),
    }


def _proc_rss(pid: int) -> int | None:
    for line in (_read(f"/proc/{pid}/status") or "").splitlines():
        if line.startswith("VmRSS:"):
            try:
                return int(line.split()[1]) * 1024
            except Exception:
                return None
    return None


def _proc_name(pid: int) -> str:
    return (_read(f"/proc/{pid}/comm") or "").strip()


def _proc_cmd(pid: int) -> str:
    raw = _read(f"/proc/{pid}/cmdline") or ""
    return raw.replace("\x00", " ").strip()[:160]


def list_cgroup_procs(cg: str | None = None) -> list[dict[str, Any]]:
    cg = cg or cgroup_dir()
    out: list[dict[str, Any]] = []
    for line in ((_read(os.path.join(cg, "cgroup.procs")) or "") if cg else "").splitlines():
        try:
            pid = int(line)
        except ValueError:
            continue
        rss = _proc_rss(pid)
        if rss is None:
            continue
        out.append({"pid": pid, "name": _proc_name(pid), "cmd": _proc_cmd(pid), "rss": rss})
    return out


def parent_chain(pid: int) -> set[int]:
    chain = {pid}
    cur = pid
    for _ in range(64):
        stat = _read(f"/proc/{cur}/stat")
        if not stat:
            break
        try:
            ppid = int(stat.rsplit(")", 1)[1].split()[1])
        except Exception:
            break
        if ppid <= 1 or ppid in chain:
            break
        chain.add(ppid)
        cur = ppid
    return chain


def select_victim(procs: list[dict[str, Any]], exclude: set[int], min_rss: int = MIN_VICTIM_RSS) -> dict[str, Any] | None:
    """Largest-RSS process not excluded and with RSS >= min_rss, else None."""
    cands = [p for p in procs if p["pid"] not in exclude and p["rss"] >= min_rss]
    return max(cands, key=lambda p: p["rss"]) if cands else None


def top_processes(n: int = 6) -> list[dict[str, Any]]:
    procs = sorted(list_cgroup_procs(), key=lambda p: p["rss"], reverse=True)[:n]
    return [{"pid": p["pid"], "name": p["name"], "cmd": p["cmd"][:160], "rss_gb": round(p["rss"] / _GB, 2)} for p in procs]


# ---- state ----
_STATE_LOCK = threading.Lock()
_STATE: dict[str, Any] = {
    "enabled": True,
    "running": False,
    "last_check": None,
    "thresholds": {},
    "status": "disabled",
    "detail": "not started",
    "kills": 0,
    "last_kill": None,
    "memory": {},
}
_THREAD: threading.Thread | None = None
_STOP = threading.Event()


def get_memory_guard_state() -> dict[str, Any]:
    with _STATE_LOCK:
        st = dict(_STATE)
        st["thresholds"] = dict(st["thresholds"])
        st["memory"] = dict(st["memory"])
        st["running"] = bool(_THREAD is not None and _THREAD.is_alive())
        return st


def is_running() -> bool:
    return bool(_THREAD is not None and _THREAD.is_alive())


def _set(**kw: Any) -> None:
    with _STATE_LOCK:
        _STATE.update(kw)


def _kill(victim: dict[str, Any]) -> None:
    pid = victim["pid"]
    try:
        pgid = os.getpgid(pid)
    except Exception:
        pgid = None
    if pgid is not None and pgid != os.getpgid(0) and pgid > 1:
        os.killpg(pgid, signal.SIGKILL)
    else:
        os.kill(pid, signal.SIGKILL)


def _after_kill(victim: dict[str, Any], avail_gb: float, reason: str) -> None:
    """Slow work (DB) after the kill, never in the poll's tight path."""
    from .watchdog import record_watchdog_event

    msg = (f"Memory guard killed pid {victim['pid']} ({victim['name']}) using {victim['rss'] / _GB:.1f} GB "
           f"RSS; only {avail_gb:.1f} GB RAM was available ({reason}). cmd: {victim['cmd'][:160]}")
    try:
        record_watchdog_event("critical", "memguard_kill", msg, "killed")
    except Exception:
        _log.exception("memguard: recording kill event failed")
    try:
        from .notify import push

        push(title="Jivvy: memory guard killed a job",
             message=f"Killed a {victim['rss'] / _GB:.0f} GB process to protect the laptop.",
             priority="high", dedupe_key="memguard", dedupe_s=600)
    except Exception:
        pass
    try:
        from ..db import db_session
        from .controller import mark_experiment_ended

        with db_session() as conn:
            row = conn.execute(
                "SELECT id FROM experiments WHERE status = 'running' AND pid = ?", (victim["pid"],)
            ).fetchone()
        if row:
            mark_experiment_ended(
                int(row["id"]),
                f"killed by memory guard: RSS {victim['rss'] / _GB:.1f} GB with only {avail_gb:.1f} GB RAM available ({reason})",
                only_if_pid=victim["pid"],
                force_failed=True,
            )
    except Exception:
        _log.exception("memguard: marking experiment failed")


def _pgrp_rss(pgid: int) -> int:
    """Sum of RSS of every process whose process group is pgid."""
    total = 0
    try:
        pids = [int(n) for n in os.listdir("/proc") if n.isdigit()]
    except Exception:
        return 0
    for pid in pids:
        stat = _read(f"/proc/{pid}/stat")
        if not stat:
            continue
        try:
            if int(stat.rsplit(")", 1)[1].split()[2]) != pgid:
                continue
        except Exception:
            continue
        total += _proc_rss(pid) or 0
    return total


def check_experiment_memory() -> list[str]:
    """Kill the process group of any running experiment over its max_memory_gb. Returns action messages."""
    from ..db import db_session

    with db_session() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, pid, max_memory_gb FROM experiments WHERE status = 'running' AND pid IS NOT NULL AND max_memory_gb IS NOT NULL"
        ).fetchall()]
    acts: list[str] = []
    for r in rows:
        try:
            pid, limit = int(r["pid"]), float(r["max_memory_gb"])
            try:
                pgid = os.getpgid(pid)
            except ProcessLookupError:
                continue
            if pgid <= 1 or pgid == os.getpgid(0):
                continue
            rss = _pgrp_rss(pgid)
            if rss <= limit * _GB:
                continue
            try:
                os.killpg(pgid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            from .controller import mark_experiment_ended
            from .watchdog import record_watchdog_event

            msg = f"exceeded max_memory_gb ({rss / _GB:.1f} GB > {limit:g} GB)"
            mark_experiment_ended(int(r["id"]), msg, only_if_pid=pid, force_failed=True)
            record_watchdog_event("critical", "exp_memory_kill", f"Exp #{r['id']} killed: {msg}", "killed")
            acts.append(msg)
        except Exception:
            _log.exception("memguard: experiment memory check failed")
    return acts


def _run() -> None:
    last_exp_check = 0.0
    psi_hits = 0
    last_kill_ts = 0.0
    self_chain = parent_chain(os.getpid())
    last_warn_log = 0.0
    while not _STOP.is_set():
        try:
            th = _thresholds()
            if time.monotonic() - last_exp_check >= 2.0:
                last_exp_check = time.monotonic()
                try:
                    check_experiment_memory()
                except Exception:
                    _log.exception("memguard: exp memory check failed")
            snap = read_snapshot()
            avail_gb = snap["available_gb"]
            full = snap["psi_full_avg10"]
            psi_hits = psi_hits + 1 if (full is not None and full >= th["psi_full_kill"]) else 0
            kill_reason = ""
            if avail_gb < th["kill_gb"]:
                kill_reason = f"MemAvailable {avail_gb:.1f} GB < {th['kill_gb']:g} GB"
            elif psi_hits >= PSI_POLLS:
                kill_reason = f"memory stall (PSI full avg10 {full:.0f}% for {psi_hits} polls)"
            status, detail = "ok", f"{avail_gb:.1f} GB RAM available, PSI full {full if full is not None else 'n/a'}%"
            killed_now = None
            if kill_reason:
                status, detail = "critical", kill_reason
                if time.monotonic() - last_kill_ts >= COOLDOWN_S:
                    victim = select_victim(list_cgroup_procs(), self_chain | {os.getpid()})
                    if victim:
                        try:
                            _kill(victim)
                            last_kill_ts = time.monotonic()
                            psi_hits = 0
                            killed_now = victim
                            detail = f"killed pid {victim['pid']} ({victim['name']}): {kill_reason}"
                        except Exception:
                            _log.exception("memguard: kill failed")
                            detail = f"kill of pid {victim['pid']} failed: {kill_reason}"
                    else:
                        last_kill_ts = time.monotonic()
                        detail = f"{kill_reason}; no killable process in lab cgroup"
                        try:
                            from .watchdog import record_watchdog_event
                            record_watchdog_event("critical", "memguard_kill", detail, "alerted", dedupe_window_s=60)
                        except Exception:
                            _log.exception("memguard: alert failed")
            elif avail_gb < th["warn_gb"]:
                status, detail = "warn", f"low memory: {avail_gb:.1f} GB available (warn below {th['warn_gb']:g} GB)"
            upd: dict[str, Any] = {"status": status, "detail": detail, "last_check": _iso(), "memory": snap, "thresholds": th}
            if killed_now:
                with _STATE_LOCK:
                    kills = _STATE["kills"] + 1
                upd["kills"] = kills
                upd["last_kill"] = {"at": _iso(), "pid": killed_now["pid"], "name": killed_now["name"],
                                    "rss_gb": round(killed_now["rss"] / _GB, 2), "reason": kill_reason}
            _set(**upd)
            if killed_now:
                _after_kill(killed_now, avail_gb, kill_reason)
            elif status == "warn" and time.monotonic() - last_warn_log > 60:
                last_warn_log = time.monotonic()
                try:
                    from .watchdog import record_watchdog_event
                    record_watchdog_event("warn", "memguard_low", detail, "alerted", dedupe_window_s=600)
                except Exception:
                    _log.exception("memguard: warn record failed")
        except Exception as exc:
            _log.exception("memguard poll failed")
            try:
                _set(status="error", detail=f"guard error: {exc}", last_check=_iso())
            except Exception:
                pass
        _STOP.wait(POLL_S)
    _set(running=False)


def start_memory_guard() -> bool:
    global _THREAD
    th = _thresholds()
    _set(thresholds=th, enabled=bool(th["enabled"]))
    if not th["enabled"]:
        _set(status="disabled", detail="disabled via JIVVY_MEMGUARD_ENABLED=0")
        return False
    if is_running():
        return True
    _STOP.clear()
    _set(status="ok", detail="starting")
    _THREAD = threading.Thread(target=_run, name="memory-guard", daemon=True)
    _THREAD.start()
    return True


def stop_memory_guard() -> None:
    _STOP.set()
    t = _THREAD
    if t is not None and t.is_alive():
        t.join(timeout=3)
