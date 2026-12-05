from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from ..config import LOCKED_SPECS_DIR, LOGS_DIR, RESOURCE_MODES, ROOT_DIR
from ..db import db_session, sync_shared_state, utc_now
from .cli_bridge import resolve_cli
from .hardware import get_amd_egpu_status


_ACTIVE_PROCS: dict[int, subprocess.Popen[str]] = {}
_PROC_LOCK = threading.Lock()
# Grace period between SIGTERM and SIGKILL when cancelling (tests shorten it).
CANCEL_KILL_DELAY_S = float(os.environ.get("JIVVY_CANCEL_KILL_DELAY_S", "10"))


def resolve_script_path(script_path: str) -> Path:
    p = Path(script_path)
    if not p.is_absolute():
        p = (ROOT_DIR / p).resolve()
    return p


def compute_spec_hash(script_path: str, args: list[str], spec: dict[str, Any], compute_budget_s: int) -> str:
    payload = json.dumps(
        {
            "script_path": script_path,
            "args": args,
            "spec": spec,
            "compute_budget_s": compute_budget_s,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def compute_file_hash(path: Path) -> str:
    if not path.exists() or not path.is_file():
        return ""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def get_current_git_commit() -> str:
    git_bin = resolve_cli("git")
    if not git_bin:
        return ""
    try:
        res = subprocess.run(
            [git_bin, "rev-parse", "--short", "HEAD"],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            timeout=5,
        )
        return res.stdout.strip() if res.returncode == 0 else ""
    except Exception:
        return ""


def approve_and_lock_experiment(exp_id: int, approved_by: str = "researcher") -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM experiments WHERE id = ?", (exp_id,)).fetchone()
        if not row:
            raise ValueError(f"Experiment {exp_id} not found")
        exp = dict(row)
        args = json.loads(exp["args_json"])
        spec = json.loads(exp["spec_json"])
        script_file = resolve_script_path(exp["script_path"])
        if not script_file.exists():
            raise FileNotFoundError(f"Experiment script not found: {script_file}")

        spec_hash = compute_spec_hash(exp["script_path"], args, spec, exp["compute_budget_s"])
        bench_hash = compute_file_hash(script_file)

        snapshot = {
            "id": exp_id,
            "title": exp["title"],
            "script_path": exp["script_path"],
            "args": args,
            "spec": spec,
            "compute_budget_s": exp["compute_budget_s"],
            "spec_hash": spec_hash,
            "benchmark_hash": bench_hash,
            "approved_by": approved_by,
            "locked_at": utc_now(),
        }
        (LOCKED_SPECS_DIR / f"exp_{exp_id}.json").write_text(json.dumps(snapshot, indent=2))

        conn.execute(
            """
            UPDATE experiments
            SET spec_hash = ?, benchmark_hash = ?, locked = 1, approved_by = ?, status = 'queued'
            WHERE id = ?
            """,
            (spec_hash, bench_hash, approved_by, exp_id),
        )
    sync_shared_state()
    return snapshot


def verify_experiment_integrity(exp: dict[str, Any]) -> None:
    if not exp["locked"]:
        raise RuntimeError("Research Integrity: experiment must be approved and locked before execution.")
    args = json.loads(exp["args_json"])
    spec = json.loads(exp["spec_json"])
    script_file = resolve_script_path(exp["script_path"])
    cur_spec_hash = compute_spec_hash(exp["script_path"], args, spec, exp["compute_budget_s"])
    cur_bench_hash = compute_file_hash(script_file)
    if cur_spec_hash != exp["spec_hash"]:
        raise RuntimeError("Research Integrity violation: experiment specification hash mismatch.")
    if cur_bench_hash != exp["benchmark_hash"]:
        raise RuntimeError("Research Integrity violation: benchmark script modified after lock.")


def _watch_process(exp_id: int, proc: subprocess.Popen[str], log_path: Path) -> None:
    returncode = proc.wait()
    with _PROC_LOCK:
        _ACTIVE_PROCS.pop(exp_id, None)

    metrics: dict[str, Any] = {}
    error_msg = ""
    try:
        lines = log_path.read_text(errors="replace").splitlines()
        for line in reversed(lines):
            if line.startswith("METRICS_JSON:"):
                raw = line.removeprefix("METRICS_JSON:").strip()
                metrics = json.loads(raw)
                break
        if returncode != 0 and lines:
            error_msg = "\n".join(lines[-8:])
    except Exception as exc:
        error_msg = f"Result parse error: {exc}"

    with db_session() as conn:
        row = conn.execute("SELECT status FROM experiments WHERE id = ?", (exp_id,)).fetchone()
        cur_status = row["status"] if row else "running"
        if cur_status == "cancelled":
            final_status = "cancelled"
        elif returncode == 0:
            final_status = "completed"
        else:
            final_status = "failed"
        conn.execute(
            """
            UPDATE experiments
            SET status = ?, pid = NULL, metrics_json = ?, error_message = ?, finished_at = ?
            WHERE id = ?
            """,
            (final_status, json.dumps(metrics), error_msg, utc_now(), exp_id),
        )
    sync_shared_state()


_NAVI22_DEVICE_IDS = frozenset(
    {"73da", "73db", "73dc", "73dd", "73de", "73df", "73e0", "73e1", "73e3", "73ef"}
)


def _build_experiment_env(egpu: dict[str, Any], use_egpu: bool) -> dict[str, str]:
    """Build subprocess environment, forcing Navi 22 (6700 XT) to gfx1030 (6800 XT) for ROCm."""
    env = os.environ.copy()
    if use_egpu and egpu.get("bound"):
        device_id = str(egpu.get("device_id") or "").lower().removeprefix("0x")
        if device_id in _NAVI22_DEVICE_IDS:
            env.setdefault("HSA_OVERRIDE_GFX_VERSION", "10.3.0")
    return env


def start_experiment(exp_id: int) -> dict[str, Any]:
    with db_session() as conn:
        mode_row = conn.execute(
            "SELECT value_json FROM lab_settings WHERE key='resource_mode'"
        ).fetchone()
        mode = json.loads(mode_row["value_json"]) if mode_row else "research"
        mode_cfg = RESOURCE_MODES.get(mode, RESOURCE_MODES["research"])

        running_cnt = conn.execute(
            "SELECT COUNT(*) as cnt FROM experiments WHERE status IN ('running', 'paused')"
        ).fetchone()["cnt"]
        if running_cnt >= mode_cfg["max_concurrent_experiments"]:
            raise RuntimeError(
                f"Cannot start experiment in '{mode}' mode (running={running_cnt}, max={mode_cfg['max_concurrent_experiments']})."
            )

        row = conn.execute("SELECT * FROM experiments WHERE id = ?", (exp_id,)).fetchone()
        if not row:
            raise ValueError(f"Experiment {exp_id} not found")
        exp = dict(row)

    verify_experiment_integrity(exp)

    script_file = resolve_script_path(exp["script_path"])
    args = json.loads(exp["args_json"])
    python_bin = str(ROOT_DIR / ".venv" / "bin" / "python")
    if not Path(python_bin).exists():
        python_bin = "python3"

    cmd: list[str] = [python_bin, str(script_file), *[str(a) for a in args]]
    use_egpu = bool(exp["use_egpu"] and mode_cfg["allow_egpu"])
    egpu: dict[str, Any] = {}
    if use_egpu:
        egpu = get_amd_egpu_status()
        egpu_run = resolve_cli("egpu-run")
        if egpu["bound"] and egpu_run:
            cmd = [egpu_run, *cmd]

    proc_env = _build_experiment_env(egpu, use_egpu)

    nice_level = int(mode_cfg.get("nice_level", 0))
    if nice_level > 0:
        cmd = ["nice", "-n", str(nice_level), *cmd]

    log_path = LOGS_DIR / f"exp_{exp_id}_{int(time.time())}.log"
    log_file = log_path.open("w", encoding="utf-8")
    git_commit = get_current_git_commit()

    proc = subprocess.Popen(
        cmd,
        cwd=str(ROOT_DIR),
        env=proc_env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    log_file.close()

    with _PROC_LOCK:
        _ACTIVE_PROCS[exp_id] = proc

    with db_session() as conn:
        conn.execute(
            """
            UPDATE experiments
            SET status = 'running', pid = ?, git_commit = ?, log_path = ?, started_at = ?, error_message = ''
            WHERE id = ?
            """,
            (proc.pid, git_commit, str(log_path), utc_now(), exp_id),
        )
    sync_shared_state()

    t = threading.Thread(target=_watch_process, args=(exp_id, proc, log_path), daemon=True)
    t.start()
    return {"id": exp_id, "status": "running", "pid": proc.pid, "log_path": str(log_path)}


def pause_experiment(exp_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT pid, status FROM experiments WHERE id = ?", (exp_id,)).fetchone()
        if not row or not row["pid"]:
            raise RuntimeError("Experiment is not running")
        pid = int(row["pid"])
        os.killpg(pid, signal.SIGSTOP)
        conn.execute("UPDATE experiments SET status = 'paused' WHERE id = ?", (exp_id,))
    sync_shared_state()
    return {"id": exp_id, "status": "paused", "pid": pid}


def resume_experiment(exp_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT pid, status FROM experiments WHERE id = ?", (exp_id,)).fetchone()
        if not row or not row["pid"]:
            raise RuntimeError("Experiment has no active process")
        pid = int(row["pid"])
        os.killpg(pid, signal.SIGCONT)
        conn.execute("UPDATE experiments SET status = 'running' WHERE id = ?", (exp_id,))
    sync_shared_state()
    return {"id": exp_id, "status": "running", "pid": pid}


def _kill_group_if_alive(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        pass  # the whole group already exited


def cancel_experiment(exp_id: int) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT pid FROM experiments WHERE id = ?", (exp_id,)).fetchone()
        pid = row["pid"] if row else None
        conn.execute(
            "UPDATE experiments SET status = 'cancelled', finished_at = ? WHERE id = ?",
            (utc_now(), exp_id),
        )
    if pid:
        try:
            os.killpg(int(pid), signal.SIGTERM)
            os.killpg(int(pid), signal.SIGCONT)  # a paused group must wake up to handle SIGTERM
        except ProcessLookupError:
            pass
        else:
            # Escalate in the background so the API call returns immediately.
            timer = threading.Timer(CANCEL_KILL_DELAY_S, _kill_group_if_alive, args=(int(pid),))
            timer.daemon = True
            timer.start()
    sync_shared_state()
    return {"id": exp_id, "status": "cancelled"}
