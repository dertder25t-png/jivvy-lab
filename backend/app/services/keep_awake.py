"""Block laptop sleep while the Lab has work running (experiments or chat agent turns).

Guardrails: thread-safe, never raises, always reaps the inhibitor (SIGTERM then SIGKILL to its
process group), released on interpreter exit, and stray inhibitors left by a crashed previous
Lab process are cleaned up at startup (cleanup_stale_inhibitors).
"""
from __future__ import annotations

import atexit
import logging
import os
import shutil
import signal
import subprocess
import threading

_log = logging.getLogger("jivvy.keep_awake")
_proc: subprocess.Popen[bytes] | None = None
_LOCK = threading.Lock()
_WHO = "jivvy-lab"


def is_active() -> bool:
    return _proc is not None and _proc.poll() is None


def _release_locked() -> None:
    global _proc
    proc, _proc = _proc, None
    if proc is None:
        return
    if proc.poll() is None:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(proc.pid, sig)  # the inhibitor and its tail child
            except (ProcessLookupError, PermissionError):
                break
            try:
                proc.wait(timeout=3)
                break
            except subprocess.TimeoutExpired:
                continue
    try:
        proc.wait(timeout=1)  # reap so no zombie is left
    except Exception:
        pass


def set_keep_awake(busy: bool) -> None:
    """Hold a systemd sleep inhibitor while busy; release it when idle. No-op without systemd-inhibit."""
    global _proc
    try:
        with _LOCK:
            if busy:
                if is_active():
                    return
                _release_locked()  # reap a dead one
                tool = shutil.which("systemd-inhibit")
                if not tool:
                    return
                _proc = subprocess.Popen(
                    [tool, "--what=sleep:idle:handle-lid-switch", f"--who={_WHO}",
                     "--why=Lab experiment or agent turn running", "--mode=block", "tail", "-f", "/dev/null"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            else:
                _release_locked()
    except Exception:
        _log.exception("keep_awake failed (ignored)")


def cleanup_stale_inhibitors() -> int:
    """Kill leftover `systemd-inhibit --who=jivvy-lab` processes from a previous crashed Lab."""
    killed = 0
    try:
        import psutil

        mine = _proc.pid if _proc is not None else None
        for p in psutil.process_iter(["pid", "cmdline"]):
            try:
                cmd = p.info.get("cmdline") or []
                if p.info["pid"] != mine and f"--who={_WHO}" in cmd and "tail" in cmd:
                    p.kill()
                    killed += 1
            except Exception:
                continue
    except Exception:
        _log.exception("stale inhibitor cleanup failed (ignored)")
    return killed


def _release_at_exit() -> None:
    try:
        with _LOCK:
            _release_locked()
    except Exception:
        pass


atexit.register(_release_at_exit)
