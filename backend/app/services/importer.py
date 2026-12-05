from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from ..config import STREAMCODER_DIR
from ..db import db_session, init_db, sync_shared_state, utc_now

DEFAULT_STREAMCODER_DIR = STREAMCODER_DIR


def _parse_iso_timestamp(date_str: str) -> str:
    """Convert 'YYYY-MM-DD HH:MM' to ISO-8601 UTC-like string."""
    s = (date_str or "").strip()
    if len(s) == 16 and " " in s:
        return s.replace(" ", "T") + ":00+00:00"
    return s or utc_now()


def _build_run_notes(run: dict[str, Any]) -> str:
    parts: list[str] = []
    fails = run.get("fail_categories") or {}
    if fails:
        fail_str = ", ".join(f"{k}: {v}" for k, v in sorted(fails.items()))
        parts.append(f"Failures: {fail_str}")
    if "setup" in run and run["setup"]:
        parts.append(f"Setup: {run['setup']}")
    tdd = run.get("tdd")
    if isinstance(tdd, dict):
        parts.append(
            f"TDD oracle={tdd.get('oracle_rate')}, picker_acc={tdd.get('picker_accuracy')}, "
            f"repair_called={tdd.get('repair_called')}, repair_kept={tdd.get('repair_kept')}"
        )
    arch = run.get("arch")
    if isinstance(arch, dict):
        parts.append(
            f"Arch base_pass={arch.get('base_pass')}, rescued={arch.get('rescued')}, "
            f"broken={arch.get('broken')}, verdicts={arch.get('verdicts')}"
        )
    return " | ".join(parts)


STREAMCODER_MEMORY_ENTRIES: list[dict[str, Any]] = [
    {
        "category": "discovery",
        "title": "StreamCoder Model Baselines (7B, 14B, Granite 8B, Gemma 4 12B)",
        "summary": (
            "100-task frozen eval baselines (plain prompt): Qwen2.5-Coder-7B Q4_K_M 20% @ 8.4s/task (38.2 tok/s, 4.7GB VRAM); "
            "Qwen2.5-Coder-14B Q4_K_M 41-43% @ 15.2-15.9s/task (9.3-10.0GB VRAM); "
            "Granite-4.2-8B 23% @ 58.6s/task (10.5GB VRAM); "
            "Gemma-4-12B-IT QAT q4_0 + MTP drafter 63% @ 14.3s/task (60.4 tok/s, 7.9GB VRAM)."
        ),
        "tags": ["streamcoder", "baseline", "qwen", "gemma4", "granite"],
        "status": "active",
        "evidence": "stats/STAT_SHEET.md & stats/runs.jsonl (#6, #7, #23, #24, #30)",
    },
    {
        "category": "discovery",
        "title": "Night 4 Champion: Gemma 4 Thinking (768) + Run-and-Inspect Probe reaches 70%",
        "summary": (
            "Gemma 4 12B with thinking budget 768 + run-and-inspect probe (--arch think-inspect) reached 70% pass rate "
            "(TS 25/35, React 28/35, Node 17/30; +11 fixed / -4 broken vs 63% Night 3 champion) at 68.5s/task, 8.05GB VRAM. "
            "Thinking draft alone already hits 68/100 in 31.6s; probe+inspect rescues 2 and breaks 0."
        ),
        "tags": ["streamcoder", "gemma4", "thinking", "run-and-inspect", "champion"],
        "status": "active",
        "evidence": "stats/runs.jsonl #32 (commit 021c6d2), docs/ROADMAP.md Night 4 Phase 3",
    },
    {
        "category": "discovery",
        "title": "Blind TDD Best-of-4 + Repair Boosts 7B from 20% to 33%",
        "summary": (
            "Generating 4-5 blind vitest self-tests before code, filtering by tsc, ranking 4 candidates by self-test pass count, "
            "and applying 1 repair pass raised Qwen 7B from 20% to 33% (+13 pts, 30.5s/task) on the earlier harness and 31% on the updated harness."
        ),
        "tags": ["streamcoder", "tdd", "best-of-k", "qwen7b"],
        "status": "active",
        "evidence": "stats/runs.jsonl #20, #21, #27 (commits c8a13bb, b8c8aea, ce5b58e)",
    },
    {
        "category": "discovery",
        "title": "Harness Speedup: Native TS 7.0.2 tsc + Vitest 8s/3s Caps (-5.0s/task)",
        "summary": (
            "Switching to native TypeScript 7.0.2 tsc (1.1s -> 0.2s/task, identical errors on 45x8 candidates) and "
            "capping vitest self-tests at 8s file / 3s test timeout (9.8s -> 5.7s/task; hung candidates 70s -> ~35s) "
            "cut harness overhead by 5.0s/task without losing pass rate."
        ),
        "tags": ["streamcoder", "harness", "tsc", "vitest", "latency"],
        "status": "active",
        "evidence": "NIGHT2_REPORT.md Step 1, OVERNIGHT_REPORT.md Step 3 (commit cbee661)",
    },
    {
        "category": "discovery",
        "title": "Timing Audit: Plain vs --tdd sec/task Measurement Discrepancy",
        "summary": (
            "Plain runs (src/eval.py) only count LLM HTTP wall-clock time (excluding tsc/vitest), whereas --tdd runs "
            "include gen + tsc + self-test vitest + repair (~11s/task harness time). Plain 14B's 15.2s/task is pure model time."
        ),
        "tags": ["streamcoder", "benchmarking", "timing", "methodology"],
        "status": "active",
        "evidence": "OVERNIGHT_REPORT.md Step 2 (commit b051e75)",
    },
    {
        "category": "discovery",
        "title": "React Self-Test Failure Taxonomy (20 Zero-Pass Records)",
        "summary": (
            "Audit of 20 zero-pass TDD tasks (17 React, 3 other) identified recurring failure modes: "
            "1) jest-dom matchers (toHaveTextContent) not loaded in Chai/Vitest; "
            "2) hooks called outside components instead of renderHook; "
            "3) invented exact DOM labels not in spec; "
            "4) strict-TS catch (error) unknown type errors (addressed by instanceof Error format rule)."
        ),
        "tags": ["streamcoder", "react", "vitest", "failure-analysis"],
        "status": "active",
        "evidence": "docs/react_selftest_failures.md, NIGHT2_REPORT.md Step 3",
    },
    {
        "category": "discovery",
        "title": "Mixed Qwen + Granite Candidate Pool Diversity (+5 Granite-Only Wins)",
        "summary": (
            "On 30 stratified frozen tasks, Qwen k=4 oracle was 30% (9/30) and Granite low_effort k=2 was 23% (7/30), "
            "but 2 Qwen + 2 Granite-low achieved 37% picked (11/30) and 43% oracle (13/30), with 47% union across 4+4. "
            "Granite provides genuine diversity, though live latency (~55-60s/task) and VRAM (16.8GB combined) exceed budget."
        ),
        "tags": ["streamcoder", "diversity", "granite", "qwen", "ensemble"],
        "status": "active",
        "evidence": "NIGHT2_REPORT.md Step 2, OVERNIGHT_REPORT.md Step 7",
    },
    {
        "category": "failed_approach",
        "title": "RAG / Library Retrieval Injection Did Not Beat Plain Prompt",
        "summary": (
            "Router + library v1 (15%), recipes-only (15%), search on task description (19%), embedding search min 0.91 (21%), "
            "and raw gate + top-1 chunk (19%) all failed to beat or match the 20-22% plain+repair 7B baseline while adding latency."
        ),
        "tags": ["streamcoder", "rag", "retrieval", "negative-result"],
        "status": "archived",
        "evidence": "stats/runs.jsonl #8, #9, #15, #16, #17, #19",
    },
    {
        "category": "failed_approach",
        "title": "Speculative Decoding at -np 4 Slowed Parallel Candidate Generation",
        "summary": (
            "Draft model speculative decoding achieved 66-89% acceptance, but running 4 parallel candidates at -np 4 "
            "was 65-80% slower than plain -np 4; even best -np 1 was slower than plain -np 4."
        ),
        "tags": ["streamcoder", "speculative-decoding", "latency", "negative-result"],
        "status": "archived",
        "evidence": "OVERNIGHT_REPORT.md Step 5 (commit f731388)",
    },
    {
        "category": "failed_approach",
        "title": "Early Exit, Differential Tests (7B Judge), and AST Crossover",
        "summary": (
            "Three candidate-selection optimizations failed: Early Exit triggered 9/100 times (~1.5% fewer tokens, 0 gain); "
            "Differential Tests fixed 0/6 and 0/13 wrong picks (7B judge was position-biased); "
            "AST Crossover recovered 0 of 78 triggered tasks."
        ),
        "tags": ["streamcoder", "early-exit", "differential-testing", "crossover", "negative-result"],
        "status": "archived",
        "evidence": "OVERNIGHT_REPORT.md Steps 4, 6, 8 (commits 40f0250, 569afb7, 4580e39)",
    },
    {
        "category": "failed_approach",
        "title": "FIM Orchestrator Entropy Trigger (Step 8.1 Gate Failed)",
        "summary": (
            "Probed /completion n_probs=5 + native FIM tokens (<|fim_prefix|>/<|fim_suffix|>/<|fim_middle|>). "
            "Mechanics worked (3/3 holes filled, byte-offset UTF-8 tracking), but entropy trigger had no usable signal "
            "to predict failing code blocks; orchestrator was not built."
        ),
        "tags": ["streamcoder", "fim", "entropy", "negative-result"],
        "status": "archived",
        "evidence": "FIM_ORCHESTRATOR.md (2026-12-02)",
    },
    {
        "category": "failed_approach",
        "title": "Auto Router + Warm Domain Brains (tmpfs Slot Restore) on Gemma 4",
        "summary": (
            "Warming domain-specific KV caches (ts, react, node, general) and restoring from tmpfs took 329ms/task "
            "and scored 62% @ 16.1s/task vs 63% @ 14.3s/task plain Gemma 4 baseline (-1 pt, +1.8s/task)."
        ),
        "tags": ["streamcoder", "gemma4", "kv-cache", "slot-restore", "negative-result"],
        "status": "archived",
        "evidence": "stats/runs.jsonl #31 (commit 1866ed8)",
    },
    {
        "category": "hypothesis",
        "title": "Thinking Draft Alone or Conditional Thinking on tsc Failure (Gemma 4)",
        "summary": (
            "Night 4 breakdown showed Gemma 4 thinking draft (768) + 1 compile retry already scores 68/100 in 31.6s "
            "(vs 70/100 in 68.5s with probe+inspect). Running thinking alone, or triggering thinking only when plain draft "
            "fails tsc, may capture most of the accuracy gain at ~2x lower latency."
        ),
        "tags": ["streamcoder", "gemma4", "thinking", "latency"],
        "status": "active",
        "evidence": "docs/ROADMAP.md Night 4 Morning Summary",
    },
    {
        "category": "next_step",
        "title": "Address Node.js Runtime Failure-Mode Gap & EvalPlus HumanEval+ Gate",
        "summary": (
            "Node tasks lag (17/30 = 57% vs React 80%) because tasks grade runtime behavior under failure "
            "(abort signals, atomic writes, cache copies, async ordering) where tsc passes. "
            "EvalPlus HumanEval+ gate (>=75% dev pass or >=60% at <=8.0s/task) remains pending."
        ),
        "tags": ["streamcoder", "nodejs", "evalplus", "next-step"],
        "status": "active",
        "evidence": "docs/ROADMAP.md Night 4 Phase 4 & Morning Summary",
    },
]


def import_streamcoder_data(
    source_dir: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Import StreamCoder benchmark runs (stats/runs.jsonl) and distilled research memory idempotently."""
    src = Path(source_dir or DEFAULT_STREAMCODER_DIR)
    runs_file = src / "stats" / "runs.jsonl"
    if not runs_file.exists():
        raise FileNotFoundError(f"StreamCoder runs file not found: {runs_file}")

    init_db(db_path)

    raw_lines = [line.strip() for line in runs_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    imported_experiments = 0
    skipped_experiments = 0
    imported_memory = 0
    skipped_memory = 0

    with db_session(db_path) as conn:
        existing_hashes = {
            r["spec_hash"]
            for r in conn.execute("SELECT spec_hash FROM experiments WHERE spec_hash != ''").fetchall()
        }
        existing_titles = {
            r["title"]
            for r in conn.execute("SELECT title FROM research_memory").fetchall()
        }

        for idx, line in enumerate(raw_lines, start=1):
            run = json.loads(line)
            spec = {
                "source": "streamcoder",
                "run_number": idx,
                "model": run.get("model", ""),
                "model_file": run.get("model_file", ""),
                "mode": run.get("mode", ""),
                "tasks": run.get("tasks", 0),
                "details": run.get("details", ""),
                "setup": run.get("setup", ""),
            }
            spec_hash = hashlib.sha256(
                json.dumps({"source": "streamcoder", "date": run.get("date"), "label": run.get("label"), "commit": run.get("commit")}, sort_keys=True).encode()
            ).hexdigest()

            if spec_hash in existing_hashes:
                skipped_experiments += 1
                continue

            title = f"[StreamCoder #{idx}] {run.get('label', 'run')}"
            hypothesis = f"Model={run.get('model', '')} | Mode={run.get('mode', '')} | Tasks={run.get('tasks', 0)}"
            details_rel = run.get("details", "")
            details_path = src / details_rel if details_rel else None
            log_path = str(details_path) if details_path and details_path.exists() else ""

            metrics = {
                "pass_rate": run.get("pass_rate"),
                "easy": run.get("easy"),
                "hard": run.get("hard"),
                "typescript": run.get("typescript"),
                "react": run.get("react"),
                "node": run.get("node"),
                "avg_seconds": run.get("avg_seconds"),
                "tokens_per_sec": run.get("tokens_per_sec"),
                "peak_vram_mb": run.get("peak_vram_mb"),
                "fail_categories": run.get("fail_categories", {}),
            }
            for extra_key in ("tdd", "speed", "brains", "arch", "llm_s", "harness_s", "wall_s",
                              "backend", "backend_info", "slice", "git_dirty"):
                if extra_key in run:
                    metrics[extra_key] = run[extra_key]

            ts = _parse_iso_timestamp(run.get("date", ""))
            conn.execute(
                """
                INSERT INTO experiments
                (title, hypothesis, script_path, args_json, spec_json, spec_hash, benchmark_hash,
                 locked, approved_by, status, priority, use_egpu, compute_budget_s, git_commit,
                 metrics_json, error_message, negative_result_notes, log_path, created_at, started_at, finished_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, 'completed', 5, 1, 3600, ?, ?, '', ?, ?, ?, ?, ?)
                """,
                (
                    title,
                    hypothesis,
                    f"streamcoder/{details_rel}" if details_rel else "streamcoder/src/eval.py",
                    json.dumps(["--model", run.get("model", ""), "--mode", run.get("mode", "")]),
                    json.dumps(spec),
                    spec_hash,
                    run.get("commit", ""),
                    "streamcoder-import",
                    run.get("commit", ""),
                    json.dumps(metrics),
                    _build_run_notes(run),
                    log_path,
                    ts,
                    ts,
                    ts,
                ),
            )
            existing_hashes.add(spec_hash)
            imported_experiments += 1

        now = utc_now()
        for entry in STREAMCODER_MEMORY_ENTRIES:
            if entry["title"] in existing_titles:
                skipped_memory += 1
                continue
            conn.execute(
                """
                INSERT INTO research_memory
                (category, title, summary, tags_json, status, evidence, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry["category"],
                    entry["title"],
                    entry["summary"],
                    json.dumps(entry["tags"]),
                    entry["status"],
                    entry["evidence"],
                    now,
                    now,
                ),
            )
            existing_titles.add(entry["title"])
            imported_memory += 1

    sync_shared_state(db_path)
    return {
        "source_dir": str(src),
        "imported_experiments": imported_experiments,
        "skipped_experiments": skipped_experiments,
        "imported_memory": imported_memory,
        "skipped_memory": skipped_memory,
    }
