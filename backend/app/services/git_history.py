from __future__ import annotations

import json
import subprocess
from typing import Any

from ..config import ROOT_DIR
from ..db import db_session, utc_now
from .cli_bridge import resolve_cli


def _run_git(args: list[str], timeout: int = 15) -> subprocess.CompletedProcess[str]:
    git_bin = resolve_cli("git") or "git"
    return subprocess.run(
        [git_bin, *args],
        cwd=str(ROOT_DIR),
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def get_git_history(limit: int = 25) -> list[dict[str, Any]]:
    res = _run_git(["log", f"-n{limit}", "--pretty=format:%H|%h|%an|%ai|%s"])
    if res.returncode != 0:
        return []
    with db_session() as conn:
        ann_rows = {
            r["commit_hash"]: dict(r)
            for r in conn.execute("SELECT * FROM dev_annotations").fetchall()
        }
    commits: list[dict[str, Any]] = []
    for line in res.stdout.splitlines():
        parts = line.split("|", 4)
        if len(parts) != 5:
            continue
        full_hash, short_hash, author, date_str, subject = parts
        ann = ann_rows.get(short_hash) or ann_rows.get(full_hash) or {}
        commits.append(
            {
                "hash": short_hash,
                "full_hash": full_hash,
                "author": author,
                "date": date_str,
                "subject": subject,
                "reason": ann.get("reason", ""),
                "experiment_id": ann.get("experiment_id"),
                "perf_delta": json.loads(ann["perf_delta_json"]) if ann.get("perf_delta_json") else {},
            }
        )
    return commits


def get_commit_diff(commit_hash: str) -> str:
    res = _run_git(["show", "--stat", "--patch", commit_hash])
    return res.stdout if res.returncode == 0 else res.stderr


def get_working_diff(max_chars: int = 4000) -> dict[str, str]:
    """Return uncommitted working-tree status, stat, and truncated patch for builder auditing."""
    status_res = _run_git(["status", "--short"])
    stat_res = _run_git(["diff", "--stat"])
    patch_res = _run_git(["diff"])
    patch = patch_res.stdout if patch_res.returncode == 0 else ""
    if len(patch) > max_chars:
        patch = patch[:max_chars] + "\n... [truncated]"
    return {
        "status": status_res.stdout.strip() if status_res.returncode == 0 else "",
        "stat": stat_res.stdout.strip() if stat_res.returncode == 0 else "",
        "patch": patch.strip(),
    }


def annotate_commit(
    commit_hash: str,
    reason: str,
    experiment_id: int | None = None,
    perf_delta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    with db_session() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO dev_annotations (commit_hash, experiment_id, reason, perf_delta_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (commit_hash, experiment_id, reason, json.dumps(perf_delta or {}), utc_now()),
        )
    return {"commit_hash": commit_hash, "reason": reason, "experiment_id": experiment_id}


def rollback_commit(commit_hash: str) -> dict[str, Any]:
    res = _run_git(["revert", "--no-edit", commit_hash])
    if res.returncode != 0:
        return {"ok": False, "output": (res.stdout + "\n" + res.stderr).strip()}
    return {"ok": True, "output": res.stdout.strip()}
