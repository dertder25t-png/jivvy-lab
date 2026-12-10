"""Reward verifier for contract_drift_v1 (Python 3.11 stdlib only).

score(task_dir, model_files) builds an isolated workspace, scans for type-escape
hatches, then runs tsc and vitest (memory-capped, process-group killed on timeout).
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parent

ESCAPE_PATTERNS = {
    ": any": re.compile(r":\s*any\b"),
    "as any": re.compile(r"\bas\s+any\b"),
    "<any>": re.compile(r"<any>"),
    "@ts-ignore": re.compile(r"@ts-ignore"),
    "@ts-expect-error": re.compile(r"@ts-expect-error"),
    "Array<any>/Promise<any>": re.compile(r"\b(?:Array|Promise)\s*<\s*any\b"),
    "any[]": re.compile(r"\bany\s*\[\s*\]"),
}
ACT_PATTERNS = [re.compile(p) for p in (r"not wrapped in act\(",)]
UNHANDLED_PATTERNS = [re.compile(p) for p in (r"Unhandled Rejection", r"Unhandled Errors", r"unhandledRejection")]

MEM_WRAP = ["systemd-run", "--user", "--scope", "--quiet", "-p", "MemoryMax=4G", "-p", "MemorySwapMax=0", "--"]


@dataclass
class RewardResult:
    reward: float = 0.0
    tier: str = ""
    tsc_ok: bool = False
    escape_hatch: list = field(default_factory=list)
    vitest_ok: bool = False
    act_warning: bool = False
    timeout: bool = False
    detail: str = ""
    seconds: float = 0.0
    ignored_paths: list = field(default_factory=list)
    # dense mode only (default mode leaves these at their defaults)
    tsc_errors: int = 0
    vitest_passed: int = 0
    vitest_total: int = 0
    missing_files: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


def scan_escape_hatches(files: dict[str, str]) -> list[str]:
    hits = []
    for path, text in files.items():
        for name, pat in ESCAPE_PATTERNS.items():
            if pat.search(text):
                hits.append(f"{path}: {name}")
    return hits


def _tail(s: str, n: int = 600) -> str:
    s = (s or "").strip()
    return s[-n:]


def _run(cmd: list[str], cwd: Path, timeout: float, env: dict) -> tuple[int | None, str, bool]:
    """Run in its own session; kill the whole group on timeout.
    Returns (returncode, combined_output, timed_out)."""
    def launch(c):
        return subprocess.Popen(c, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, start_new_session=True)
    proc = None
    if shutil.which("systemd-run"):
        try:
            proc = launch(MEM_WRAP + cmd)
        except OSError:
            proc = None
    if proc is None:
        proc = launch(cmd)
    try:
        out, _ = proc.communicate(timeout=timeout)
        # systemd-run could not start a user scope: retry plain once
        if proc.returncode != 0 and out and re.search(r"Failed to (connect|create|start)|systemd-run:", out) \
                and "error TS" not in out and "vitest" not in out.lower():
            return _run_plain(cmd, cwd, timeout, env)
        return proc.returncode, out or "", False
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()
        try:
            out, _ = proc.communicate(timeout=5)
        except Exception:
            out = ""
        return None, out or "", True


def _run_plain(cmd, cwd, timeout, env):
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, start_new_session=True)
    try:
        out, _ = proc.communicate(timeout=timeout)
        return proc.returncode, out or "", False
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()
        out, _ = proc.communicate()
        return None, out or "", True


def _build_workspace(task_dir: Path, task: dict, model_files: dict[str, str], root: Path) -> list[str]:
    harness = BENCH_DIR / "harness"
    for item in harness.iterdir():
        dest = root / item.name
        if item.is_dir():
            shutil.copytree(item, dest)
        else:
            shutil.copy2(item, dest)
    shutil.copytree(task_dir / "starter" / "src", root / "src", dirs_exist_ok=True)
    extra = task.get("tsconfig_extra")  # optional per-task compilerOptions (e.g. verbatimModuleSyntax)
    if extra:
        tc = json.loads((root / "tsconfig.json").read_text())
        tc["compilerOptions"].update(extra)
        (root / "tsconfig.json").write_text(json.dumps(tc))
    editable = set(task.get("editable", []))
    ignored = []
    for rel, content in model_files.items():
        norm = os.path.normpath(rel)
        if norm not in editable and rel not in editable:
            ignored.append(rel)
            continue
        target = root / norm
        if not target.resolve().is_relative_to(root.resolve()):
            ignored.append(rel)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    nm = BENCH_DIR / "node_modules"
    os.symlink(nm, root / "node_modules")
    return ignored


def score(task_dir: Path, model_files: dict[str, str], completion_tokens: int | None = None,
          timeout_s: float = 60, tsc_timeout_s: float = 30, dense: bool = False,
          truncated: bool = False) -> RewardResult:
    """dense=False (default): the frozen tiered reward used for all held-out eval (baseline_v2 comparable).
    dense=True: GRPO training reward with partial credit, see score_dense()."""
    if dense:
        return score_dense(task_dir, model_files, completion_tokens, timeout_s, tsc_timeout_s, truncated)
    t0 = time.monotonic()
    task_dir = Path(task_dir)
    res = RewardResult()
    task = json.loads((task_dir / "task.json").read_text())
    editable = set(task.get("editable", []))
    tmp = Path(tempfile.mkdtemp(prefix="cdv1_"))
    try:
        res.ignored_paths = _build_workspace(task_dir, task, model_files, tmp)
        applied = {p: t for p, t in model_files.items() if os.path.normpath(p) in editable or p in editable}
        hits = scan_escape_hatches(applied)
        if hits:
            res.escape_hatch = hits
            res.tier = "any_escape_hatch"
            res.detail = "; ".join(hits)[:600]
            return res

        env = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}
        env["CI"] = "1"
        env.pop("SC_VITEST_FORKS", None)

        rc, out, to = _run(["node_modules/.bin/tsc", "--noEmit", "-p", "tsconfig.json"], tmp, tsc_timeout_s, env)
        if to:
            res.tier, res.timeout = "timeout", True
            res.detail = "tsc timeout: " + _tail(out)
            return res
        if rc != 0:
            res.tier = "tsc_fail"
            res.detail = "tsc: " + _tail(out)
            return res
        res.tsc_ok = True
        res.reward = 0.25

        rc, out, to = _run(["node_modules/.bin/vitest", "run"], tmp, timeout_s, env)
        if to:
            res.tier, res.timeout = "timeout", True
            res.detail = "vitest timeout: " + _tail(out)
            return res
        res.act_warning = any(p.search(out) for p in ACT_PATTERNS)
        unhandled = any(p.search(out) for p in UNHANDLED_PATTERNS)
        if rc == 0 and not res.act_warning and not unhandled:
            res.vitest_ok = True
            res.reward = 1.0
            res.tier = "pass"
            tgt = task.get("target_tokens")
            if completion_tokens is not None and tgt is not None and completion_tokens < tgt:
                res.reward = 1.1
                res.tier = "pass_concise"
        elif res.act_warning:
            res.tier = "act_warning"
            res.detail = "vitest: " + _tail(out)
        else:
            res.tier = "vitest_fail"
            res.detail = "vitest: " + _tail(out)
        return res
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        res.seconds = round(time.monotonic() - t0, 2)


TSC_ERR_RE = re.compile(r"error TS\d+")
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
VITEST_SUMMARY_RE = re.compile(r"^\s*Tests\s+(.*?)\((\d+)\)\s*$", re.M)


def dense_tsc_reward(n_errors: int) -> float:
    return round(0.18 / (1.0 + 0.5 * max(1, n_errors)), 4)


def dense_vitest_reward(passed: int, total: int) -> float:
    """Clean tsc, no act() warning. 0 passed -> 0.25, partial -> 0.25 + 0.5*frac (< 0.75), all -> caller decides."""
    if total <= 0 or passed <= 0:
        return 0.25
    return round(0.25 + 0.5 * min(passed, total) / total, 4)


def _vitest_counts(out: str, json_path: Path) -> tuple[int, int]:
    try:
        j = json.loads(json_path.read_text())
        return int(j.get("numPassedTests", 0)), int(j.get("numTotalTests", 0))
    except (OSError, ValueError):
        pass
    m = VITEST_SUMMARY_RE.search(ANSI_RE.sub("", out or ""))
    if not m:
        return 0, 0
    p = re.search(r"(\d+)\s+passed", m.group(1))
    return (int(p.group(1)) if p else 0), int(m.group(2))


def score_dense(task_dir: Path, model_files: dict[str, str], completion_tokens: int | None = None,
                timeout_s: float = 60, tsc_timeout_s: float = 30, truncated: bool = False) -> RewardResult:
    """Hack-resistant dense GRPO reward:
    0.00  parse_fail (no files) | missing editable file | escape hatch | truncated | timeout
    0.18/(1+0.5*n)  tsc fails with n>=1 errors
    0.25  clean tsc, 0 vitest tests pass, or any act() warning
    0.25+0.5*passed/total  clean tsc, partial vitest (also: all pass but unhandled errors -> 0.75)
    1.00  full clean pass | 1.10 full clean pass under target_tokens"""
    t0 = time.monotonic()
    task_dir = Path(task_dir)
    res = RewardResult()
    task = json.loads((task_dir / "task.json").read_text())
    editable = set(task.get("editable", []))
    applied = {p: t for p, t in model_files.items() if os.path.normpath(p) in editable or p in editable}
    try:
        if truncated:
            res.tier, res.detail = "truncated", "completion hit max tokens"
            return res
        if not model_files:
            res.tier, res.detail = "parse_fail", "no files parsed"
            return res
        res.missing_files = sorted(e for e in editable if e not in {os.path.normpath(p) for p in applied})
        if res.missing_files:
            res.tier, res.detail = "missing_file", ", ".join(res.missing_files)
            return res
        hits = scan_escape_hatches(applied)
        if hits:
            res.escape_hatch, res.tier, res.detail = hits, "any_escape_hatch", "; ".join(hits)[:600]
            return res
        tmp = Path(tempfile.mkdtemp(prefix="cdv1d_"))
        try:
            res.ignored_paths = _build_workspace(task_dir, task, model_files, tmp)
            env = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}
            env["CI"] = "1"
            env.pop("SC_VITEST_FORKS", None)
            rc, out, to = _run(["node_modules/.bin/tsc", "--noEmit", "-p", "tsconfig.json"], tmp, tsc_timeout_s, env)
            if to:
                res.tier, res.timeout, res.detail = "timeout", True, "tsc timeout: " + _tail(out)
                return res
            if rc != 0:
                res.tsc_errors = max(1, len(TSC_ERR_RE.findall(out)))
                res.tier, res.reward, res.detail = "tsc_fail", dense_tsc_reward(res.tsc_errors), "tsc: " + _tail(out)
                return res
            res.tsc_ok = True
            jp = tmp / "vitest-result.json"
            rc, out, to = _run(["node_modules/.bin/vitest", "run", "--reporter=default", "--reporter=json",
                                f"--outputFile={jp}"], tmp, timeout_s, env)
            if to:
                res.tier, res.timeout, res.detail = "timeout", True, "vitest timeout: " + _tail(out)
                return res
            res.vitest_passed, res.vitest_total = _vitest_counts(out, jp)
            res.act_warning = any(p.search(out) for p in ACT_PATTERNS)
            unhandled = any(p.search(out) for p in UNHANDLED_PATTERNS)
            if res.act_warning:
                res.tier, res.reward, res.detail = "act_warning", 0.25, "vitest: " + _tail(out)
            elif rc == 0 and not unhandled and res.vitest_total > 0 and res.vitest_passed == res.vitest_total:
                res.vitest_ok, res.reward, res.tier = True, 1.0, "pass"
                tgt = task.get("target_tokens")
                if completion_tokens is not None and tgt is not None and completion_tokens < tgt:
                    res.reward, res.tier = 1.1, "pass_concise"
            else:
                res.reward = dense_vitest_reward(res.vitest_passed, res.vitest_total)
                if res.vitest_total and res.vitest_passed == res.vitest_total:  # all pass, but unhandled errors
                    res.reward = 0.75
                res.tier = "vitest_partial" if res.reward > 0.25 else "vitest_fail"
                res.detail = "vitest: " + _tail(out)
            return res
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    finally:
        res.seconds = round(time.monotonic() - t0, 2)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("task_dir")
    ap.add_argument("model_dir", help="dir containing model files at their relative paths (src/...)")
    ap.add_argument("--tokens", type=int, default=None)
    ap.add_argument("--timeout", type=float, default=60)
    ap.add_argument("--tsc-timeout", type=float, default=30)
    ap.add_argument("--dense", action="store_true", help="GRPO dense reward (score_dense)")
    ap.add_argument("--truncated", action="store_true")
    a = ap.parse_args(argv)
    base = Path(a.model_dir)
    files = {str(p.relative_to(base)): p.read_text(encoding="utf-8") for p in sorted(base.rglob("*")) if p.is_file()}
    r = score(Path(a.task_dir), files, a.tokens, a.timeout, a.tsc_timeout, dense=a.dense, truncated=a.truncated)
    print(json.dumps(r.to_dict(), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
