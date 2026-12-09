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

from ..config import LOCKED_SPECS_DIR, LOGS_DIR, RESOURCE_MODES, ROOT_DIR, SHARED_STATE_PATH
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


def _load_active_locked_spec(task_id: int | str | None = None) -> dict[str, Any]:
    """Load the locked spec for task_id or the most recently updated exp_*.json."""
    if task_id is not None:
        candidate = LOCKED_SPECS_DIR / f"exp_{task_id}.json"
        if candidate.exists():
            try:
                return json.loads(candidate.read_text(encoding="utf-8"))
            except Exception:
                pass
    if not LOCKED_SPECS_DIR.exists():
        return {}
    specs = sorted(LOCKED_SPECS_DIR.glob("exp_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for p in specs[:3]:
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
    return {}


def build_state_header(
    task_id: int | str | None = None,
    recent_actions: list[str] | None = None,
    next_milestone: str = "",
    max_tokens: int = 300,
) -> str:
    """Build a deterministic <300-token State Header from state.json and active locked_specs."""
    state: dict[str, Any] = {}
    if SHARED_STATE_PATH.exists():
        try:
            state = json.loads(SHARED_STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            state = {}

    recent_exps = state.get("recent_experiments") or []
    active_exp = next((e for e in recent_exps if e.get("status") in ("running", "queued")), None)
    eff_task_id = task_id if task_id is not None else (active_exp.get("id") if active_exp else None)
    locked = _load_active_locked_spec(eff_task_id)

    tid_str = str(eff_task_id if eff_task_id is not None else locked.get("id") or "none")
    title = str(locked.get("title") or (active_exp.get("title") if active_exp else "") or "idle")[:70]

    constraints: list[str] = []
    if locked:
        if locked.get("spec_hash"):
            constraints.append(f"spec={str(locked['spec_hash'])[:10]}")
        if locked.get("script_path"):
            constraints.append(f"script={locked['script_path']}")
        if locked.get("compute_budget_s"):
            constraints.append(f"budget={locked['compute_budget_s']}s")
        if locked.get("args"):
            constraints.append("args=" + " ".join(str(a) for a in locked["args"][:6]))
    constraints_str = "; ".join(constraints) or f"mode={state.get('resource_mode', 'research')}"

    if recent_actions:
        actions = [str(a).strip()[:80] for a in recent_actions[-3:] if str(a).strip()]
    else:
        actions = [
            f"exp#{e.get('id')}[{e.get('status')}] {str(e.get('title') or '')[:45]}"
            for e in recent_exps[:3]
        ]
    actions_str = " | ".join(actions) or "none"

    milestone = next_milestone.strip()
    if not milestone:
        if active_exp:
            milestone = f"finish exp#{active_exp.get('id')} ({active_exp.get('status')})"
        else:
            milestone = "propose or run next verified experiment"

    header = (
        "STATE_HEADER:\n"
        f"- task_id: {tid_str} ({title})\n"
        f"- locked_constraints: {constraints_str}\n"
        f"- last_3_actions: {actions_str}\n"
        f"- next_milestone: {milestone[:120]}"
    )
    max_chars = max(120, max_tokens * 4 - 4)
    if len(header) > max_chars:
        header = header[: max_chars - 3] + "..."
    return header


def _summarize_turns_to_bullets(messages: list[dict[str, Any]], max_bullets: int = 5) -> list[str]:
    """Deterministically condense older chat turns into at most 5 decisions_and_findings bullets."""
    bullets: list[str] = []
    seen: set[str] = set()
    for msg in reversed(messages):
        content = " ".join((msg.get("content") or "").split())
        if not content:
            continue
        sender = str(msg.get("sender") or "agent")
        snippet = content[:140]
        if snippet in seen:
            continue
        seen.add(snippet)
        bullets.append(f"- [{sender}] {snippet}")
        if len(bullets) >= max_bullets:
            break
    bullets.reverse()
    return bullets or ["- No prior decisions recorded."]


def estimate_session_tokens(session_id: str) -> int:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT content FROM chat_messages WHERE session_id = ?",
            (session_id,),
        ).fetchall()
    return sum(max(1, len(r["content"] or "") // 4) for r in rows if (r["content"] or "").strip())


def check_and_compact_session(
    session_id: str,
    token_limit: int = 16000,
    task_id: int | str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """If estimated session tokens exceed 50% of limit (or force=True), compact older turns and reset thread."""
    with db_session() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT id, sender, content, plan_json, plan_status, created_at FROM chat_messages WHERE session_id = ? ORDER BY id ASC",
                (session_id,),
            ).fetchall()
        ]

    used_tokens = sum(max(1, len(r["content"] or "") // 4) for r in rows if (r["content"] or "").strip())
    pct_used = round((used_tokens / max(1, token_limit)) * 100.0, 1)
    header = build_state_header(task_id=task_id)

    if not force and used_tokens <= (token_limit * 0.5):
        return {
            "compacted": False,
            "estimated_tokens": used_tokens,
            "token_limit": token_limit,
            "pct_used": pct_used,
            "state_header": header,
            "reset_thread": False,
        }

    older = rows[:-2] if len(rows) > 2 else rows
    kept = rows[-2:] if len(rows) > 2 else []
    bullets = _summarize_turns_to_bullets(older, max_bullets=5)
    summary_block = (
        f"{header}\n\n"
        "decisions_and_findings:\n" + "\n".join(bullets)
    )

    with db_session() as conn:
        if older:
            older_ids = [int(r["id"]) for r in older]
            placeholders = ",".join("?" for _ in older_ids)
            conn.execute(f"DELETE FROM chat_messages WHERE id IN ({placeholders})", older_ids)
        # Clear CLI conversation_id on kept messages so the active thread resets with the compacted summary
        for r in kept:
            try:
                meta = json.loads(r.get("plan_json") or "{}")
            except Exception:
                meta = {}
            if isinstance(meta, dict) and meta.get("conversation_id"):
                meta.pop("conversation_id", None)
                conn.execute("UPDATE chat_messages SET plan_json = ? WHERE id = ?", (json.dumps(meta), r["id"]))

        conn.execute(
            """
            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
            VALUES (?, 'system', ?, ?, 'none', ?)
            """,
            (
                session_id,
                summary_block,
                json.dumps({"compacted": True, "decisions_and_findings": bullets}),
                utc_now(),
            ),
        )

    new_tokens = estimate_session_tokens(session_id)
    return {
        "compacted": True,
        "estimated_tokens": new_tokens,
        "previous_tokens": used_tokens,
        "token_limit": token_limit,
        "pct_used": round((new_tokens / max(1, token_limit)) * 100.0, 1),
        "decisions_and_findings": bullets,
        "state_header": header,
        "reset_thread": True,
    }


# ---------------------------------------------------------------------------
# Crash / restart recovery guardrails
# ---------------------------------------------------------------------------
def pid_is_alive(pid: int | None, script_hint: str = "") -> bool:
    """True if `pid` is a live (non-zombie) process; if `script_hint` given, its cmdline should mention it."""
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return False
    try:
        import psutil

        p = psutil.Process(int(pid))
        if p.status() == psutil.STATUS_ZOMBIE:
            return False
        if script_hint:
            cmd = " ".join(p.cmdline())
            if cmd and Path(script_hint).name not in cmd:
                return False  # pid was recycled by an unrelated process
    except Exception:
        pass
    return True


def _outcome_from_log(log_path: str) -> tuple[str, dict[str, Any], str]:
    """Best-effort final state of an experiment whose exit code we never saw."""
    try:
        lines = Path(log_path).read_text(errors="replace").splitlines() if log_path else []
    except Exception:
        lines = []
    for line in reversed(lines):
        if line.startswith("METRICS_JSON:"):
            try:
                return "completed", json.loads(line.removeprefix("METRICS_JSON:").strip()), ""
            except Exception:
                break
    return "failed", {}, "\n".join(lines[-8:])


def mark_experiment_ended(exp_id: int, reason: str, only_if_pid: int | None = None, force_failed: bool = False) -> str:
    """Mark a 'running'/'paused' experiment finished (completed if its log has METRICS_JSON, else failed)."""
    with db_session() as conn:
        row = conn.execute(
            "SELECT status, pid, log_path FROM experiments WHERE id = ?", (exp_id,)
        ).fetchone()
        if not row or row["status"] not in ("running", "paused"):
            return row["status"] if row else "missing"
        if only_if_pid is not None and row["pid"] != only_if_pid:
            return row["status"]
        status, metrics, tail = _outcome_from_log(row["log_path"] or "")
        if force_failed:  # e.g. killed by the memory guard: partial METRICS_JSON is not success
            status = "failed"
        note = "" if status == "completed" else f"[lab guardrail] {reason}\n{tail}".strip()
        conn.execute(
            "UPDATE experiments SET status = ?, pid = NULL, metrics_json = ?, error_message = ?, finished_at = ? WHERE id = ?",
            (status, json.dumps(metrics), note, utc_now(), exp_id),
        )
    try:
        sync_shared_state()
    except Exception:
        pass
    return status


def _adopt_process(exp_id: int, pid: int) -> None:
    """Poll a surviving experiment process (not our child any more) until it exits, then finalise it."""
    while pid_is_alive(pid):
        time.sleep(5)
    try:
        mark_experiment_ended(exp_id, "process ended while the Lab was restarted; exit code unknown", only_if_pid=pid)
    except Exception:
        pass


def recover_running_experiments() -> dict[str, list[int]]:
    """Startup: experiments left 'running'/'paused' by a previous Lab process.

    Alive (KillMode=process lets them survive a restart) -> re-adopted with a poller thread.
    Dead -> finalised as completed (METRICS_JSON present) or failed with an 'interrupted' note.
    """
    result: dict[str, list[int]] = {"adopted": [], "ended": []}
    with db_session() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT id, pid, script_path FROM experiments WHERE status IN ('running', 'paused')"
            ).fetchall()
        ]
    for r in rows:
        exp_id = int(r["id"])
        with _PROC_LOCK:
            if exp_id in _ACTIVE_PROCS:
                continue  # launched by this process, already watched
        try:
            if pid_is_alive(r["pid"], r["script_path"] or ""):
                threading.Thread(target=_adopt_process, args=(exp_id, int(r["pid"])), daemon=True).start()
                result["adopted"].append(exp_id)
            else:
                mark_experiment_ended(exp_id, "interrupted: Lab restarted/crashed while this experiment was running")
                result["ended"].append(exp_id)
        except Exception:
            continue
    return result
