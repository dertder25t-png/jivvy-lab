"""Block laptop sleep while the Lab has work running (experiments or chat agent turns)."""
from __future__ import annotations

import os
import shutil
import signal
import subprocess

_proc: subprocess.Popen[bytes] | None = None


def is_active() -> bool:
    return _proc is not None and _proc.poll() is None


def set_keep_awake(busy: bool) -> None:
    """Hold a systemd sleep inhibitor while busy; release it when idle. No-op without systemd-inhibit."""
    global _proc
    if busy and not is_active():
        tool = shutil.which("systemd-inhibit")
        if not tool:
            return
        _proc = subprocess.Popen(
            [tool, "--what=sleep:idle:handle-lid-switch", "--who=jivvy-lab",
             "--why=Lab experiment or agent turn running", "--mode=block", "tail", "-f", "/dev/null"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    elif not busy and _proc is not None:
        if _proc.poll() is None:
            try:
                os.killpg(_proc.pid, signal.SIGTERM)  # the inhibitor and its tail child
            except ProcessLookupError:
                pass
        _proc.wait(timeout=5)
        _proc = None
