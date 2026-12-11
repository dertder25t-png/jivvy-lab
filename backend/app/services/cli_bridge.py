from __future__ import annotations

import json
import os
import queue
import re
import signal
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any
from uuid import uuid4

from ..config import AGENT_ADD_DIRS, CHAT_PROMPT_MAX_CHARS, CHAT_SHARED_STATE_MAX_CHARS, CHAT_STALL_TIMEOUT_S, CHAT_TURN_TIMEOUT_S, CODER_DIR, HIDDEN_EVALS_DIR, LOGS_DIR, RESOURCE_MODES, ROOT_DIR, SHARED_STATE_PATH
from ..db import db_session, utc_now


CLI_CANDIDATES: dict[str, list[str]] = {
    "agy": ["/home/caleb/.local/bin/agy", "agy"],
    "claude": ["/home/caleb/.local/bin/claude", "claude"],
    "gemini": ["/usr/local/bin/gemini", "gemini"],
    "git": ["/usr/bin/git", "git"],
    "cloudflared": ["/usr/bin/cloudflared", "/usr/local/bin/cloudflared", "cloudflared"],
    "egpu-run": ["/usr/local/bin/egpu-run", "egpu-run"],
    "egpu-recover": ["/usr/local/bin/egpu-recover", "egpu-recover"],
    "egpu-unplug": ["/usr/local/bin/egpu-unplug", "egpu-unplug"],
    "sensors": ["/usr/bin/sensors", "sensors"],
}


def resolve_cli(name: str) -> str | None:
    for candidate in CLI_CANDIDATES.get(name, [name]):
        p = Path(candidate)
        if p.is_absolute() and p.exists():
            return str(p)
        found = shutil.which(candidate)
        if found:
            return found
    return None


def discover_cli_tools() -> dict[str, dict[str, Any]]:
    tools: dict[str, dict[str, Any]] = {}
    for name in CLI_CANDIDATES:
        path = resolve_cli(name)
        tools[name] = {
            "name": name,
            "installed": path is not None,
            "path": path or "",
        }
    return tools


def build_compact_context() -> str:
    """Retrieve compact research summaries, environment guide, and live lab/alert state."""
    parts: list[str] = [
        (
            "LAB_ENVIRONMENT:\n"
            f"- App: Jivvy AI Research Lab (workspace={ROOT_DIR}, coder_dir={CODER_DIR}, api=http://127.0.0.1:8420)\n"
            "- Self-service local APIs (usable via curl in autonomous/overnight runs):\n"
            "  * Telemetry & eGPU: GET /api/telemetry | POST /api/hardware/egpu-recover\n"
            "  * Experiments: GET/POST /api/experiments | POST /api/experiments/{id}/approve|start|pause|cancel\n"
            "  * Watchers (wake-ups): GET/POST /api/watchers | PATCH/DELETE /api/watchers/{id}\n"
            f"- Chat turn limits: {CHAT_TURN_TIMEOUT_S // 3600} h per turn, {CHAT_STALL_TIMEOUT_S // 60} min without output. "
            "You may wait for long runs inside one turn (foreground checks of up to 10 min each); "
            "watchers use fewer tokens. Restarting the Lab or editing backend/ ends the turn.\n"
            "  * Watchdog alerts: GET /api/watchdog | POST /api/watchdog/check | POST /api/watchdog/resolve/{id}\n"
            "  * Research memory: GET/POST /api/memory (?q= search) | POST /api/memory/prune\n"
            "- PREFERRED TOOL: `python3 backend/labctl.py <cmd>` wraps all of the above (add --json for raw; "
            "`labctl.py <cmd> -h` for help). Key commands: status | exp list/show/create/approve/start/logs/limits | "
            "wait exp ID --until done --max 240 | watch add/list/rm | alerts --check/--resolve ID | "
            "mem | mem set | mem swap | mem preflight | memory search/add/update/prune | telemetry | gpu-recover | git log | approve \"what+why\" | sudo --reason \"...\" -- cmd | colab ARGS.\n"
            "- Experiments you create automatically wake this chat when they finish (no watcher needed). "
            "Watchers you add are bound to this chat session automatically.\n"
            "- TIME LIMITS ARE YOUR CALL: set them per experiment when creating it "
            "(`exp create ... --max-runtime 6h --stall-timeout 45m --limits-reason \"...\"`; 0 = no limit). "
            "Size them from the expected work and how many runs share the GPU/CPU right now (parallel runs are slower). "
            "If a run needs more time, extend it: `exp limits ID --max-runtime 10h --reason \"...\"`. "
            "Watch for 'limit_approaching' alerts.\n"
            "- MEMORY HYGIENE: `memory search` before `memory add` (same category+title updates in place); keep summaries short; "
            "archive stale entries. For long jobs register a watcher and end the turn instead of polling for hours.\n"
            "- Each chat turn is a one-shot headless run that ends when you reply: never leave background commands or "
            "sub-tasks running and wait for them; use the experiment queue or a watcher instead."
        )
    ]
    if SHARED_STATE_PATH.exists():
        try:
            with SHARED_STATE_PATH.open("r", encoding="utf-8", errors="replace") as fh:
                shared_txt = fh.read(max(0, CHAT_SHARED_STATE_MAX_CHARS))
            parts.append(f"SHARED_STATE:\n{shared_txt}")
        except OSError:
            pass
    with db_session() as conn:
        mode_row = conn.execute("SELECT value_json FROM lab_settings WHERE key='resource_mode'").fetchone()
        mode = json.loads(mode_row["value_json"]) if mode_row else "research"
        running_exps = conn.execute(
            "SELECT id, title, status, use_egpu FROM experiments WHERE status IN ('running', 'queued') ORDER BY id DESC LIMIT 6"
        ).fetchall()
        alerts = conn.execute(
            "SELECT id, severity, event_type, message FROM watchdog_events WHERE resolved = 0 ORDER BY id DESC LIMIT 6"
        ).fetchall()
        watchers = conn.execute(
            "SELECT id, name, watch_type, target, interval_s FROM agent_watchers WHERE enabled = 1 ORDER BY id DESC LIMIT 6"
        ).fetchall()
        memories = conn.execute(
            "SELECT category, title, summary, status FROM research_memory ORDER BY id DESC LIMIT 8"
        ).fetchall()

    live_lines = [f"- resource_mode: {mode}"]
    if running_exps:
        exp_txt = ", ".join(f"#{e['id']} [{e['status']}] {e['title'][:50]}" for e in running_exps)
        live_lines.append(f"- active_or_queued_experiments: {exp_txt}")
    if alerts:
        alert_txt = "; ".join(f"#{a['id']} [{a['severity']}/{a['event_type']}] {a['message'][:90]}" for a in alerts)
        live_lines.append(f"- unresolved_watchdog_alerts: {alert_txt}")
    else:
        live_lines.append("- unresolved_watchdog_alerts: none")
    if watchers:
        w_txt = ", ".join(f"#{w['id']} {w['name']} ({w['watch_type']}, {w['interval_s']}s)" for w in watchers)
        live_lines.append(f"- enabled_watchers: {w_txt}")
    parts.append("LIVE_LAB_STATE:\n" + "\n".join(live_lines))

    if memories:
        lines = [
            f"- [{m['category']}|{m['status']}] {m['title']}: {m['summary'][:180]}"
            for m in memories
        ]
        parts.append("RECENT_MEMORY:\n" + "\n".join(lines))
    return "\n\n".join(parts)


def extract_target_paths(plan_text: str) -> list[str]:
    """Deterministically extract existing workspace file paths referenced in a plan."""
    candidates = re.findall(r"(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.(?:py|ts|tsx|js|jsx|json|md|sh|yml|yaml|css)", plan_text)
    seen: list[str] = []
    for cand in candidates:
        clean = cand.lstrip("./")
        if clean in seen:
            continue
        p = (ROOT_DIR / clean).resolve()
        if p.exists() and p.is_file() and HIDDEN_EVALS_DIR.resolve() not in p.parents:
            seen.append(clean)
        if len(seen) >= 12:
            break
    return seen


def compact_plan_for_builder(plan_text: str, max_chars: int = 4500) -> str:
    """Trim conversational fluff from an approved plan while keeping paths, code, and steps."""
    text = (plan_text or "").strip()
    if len(text) <= max_chars:
        return text
    lines = text.splitlines()
    kept: list[str] = []
    in_code = False
    for ln in lines:
        s = ln.strip()
        if s.startswith("```"):
            in_code = not in_code
            kept.append(ln)
            continue
        if not in_code and s.startswith("|") and set(s.replace("|", "").replace("-", "").replace(":", "").strip()) == set():
            continue
        kept.append(ln)
    trimmed = "\n".join(kept).strip()
    if len(trimmed) > max_chars:
        trimmed = trimmed[:max_chars] + "\n... [plan truncated; focus on target files and steps above]"
    return trimmed


def build_builder_context(plan_text: str) -> str:
    """Zero-token targeted context pack for Implementation Engineer (no lab-API/memory bloat)."""
    parts: list[str] = [f"WORKSPACE: {ROOT_DIR}"]
    git_bin = resolve_cli("git")
    if git_bin:
        try:
            st = subprocess.run([git_bin, "status", "--short"], cwd=str(ROOT_DIR), capture_output=True, text=True, timeout=5)
            if st.returncode == 0 and st.stdout.strip():
                parts.append("GIT_STATUS:\n" + "\n".join(st.stdout.strip().splitlines()[:15]))
        except Exception:
            pass
    targets = extract_target_paths(plan_text)
    if targets:
        file_lines: list[str] = []
        for rel in targets:
            try:
                line_cnt = sum(1 for _ in (ROOT_DIR / rel).open("r", errors="replace"))
                file_lines.append(f"- {rel} ({line_cnt} lines)")
            except Exception:
                file_lines.append(f"- {rel}")
        parts.append("TARGET_FILES:\n" + "\n".join(file_lines))
    parts.append(
        "TOKEN_EFFICIENCY_RULES:\n"
        "- Read only the target files and line ranges needed; avoid broad repo scans.\n"
        "- Reuse existing helpers and make minimal, focused edits.\n"
        "- Run only the targeted test file(s) or build command.\n"
        "- Keep the final summary concise (files changed + verification result)."
    )
    parts.append(
        "MEMORY_SAFETY_RULES (a background QLoRA load once froze this 30 GB laptop):\n"
        "- The Lab runs in a memory box (MemoryMax 18G); jobs over it are killed. An active memory "
        "guard also SIGKILLs the largest Lab process when system RAM runs low.\n"
        "- Before launching model loads/training, check `free -g`, estimate peak RAM (bf16 weights ~= 2 GB "
        "per 1B params during load, even for 4-bit), and refuse if it won't fit with 4 GB headroom.\n"
        "- Run `python3 backend/labctl.py mem preflight <GB>` before ANY model load/training. If it fails: raise limits within "
        "the shown bounds (`mem set ... --reason`), grow swap (`mem swap N --reason`), or shrink the job. Cap a run with "
        "`exp create/limits --max-memory GB`. Hard bounds are enforced by the Lab; never bypass it with raw systemctl/ulimit.\n"
        "- Prefer the experiment queue over ad-hoc `nohup ... &` so the watchdogs can track the run."
    )
    parts.append(
        "APPROVAL_RULES (the user is at the desktop; dialogs pop up on their screen):\n"
        "- Anything needing root: `python3 backend/labctl.py sudo --reason \"why\" -- cmd args`. Never plain sudo, "
        "never ask for or handle passwords in chat.\n"
        "- Anything that spends money, deletes user data outside the repo, or changes system config: run "
        "`labctl approve \"what + why\"` first (exit 0 = approved, 1 = denied, 3 = no answer) and respect a deny.\n"
        "- Approvals can also be answered from the web app (with a PIN) when the user is away. Never call the "
        "approvals decide endpoint yourself and never set or ask for the approval PIN.\n"
        "- Colab (free GPU for jobs that fail `labctl mem preflight` locally): always use `labctl colab ...`, never "
        "the raw `colab`. Read `labctl colab skill` once for usage. Prefer `colab run` (ephemeral) over `new`, and "
        "always `labctl colab stop -s NAME` (or `--all`) when done. Paid GPU/TPU starts ask the user for approval."
    )
    parts.append(
        "COMPUTE_BUDGET_RULES (compute is limited; every spend needs a purpose):\n"
        "- Every job needs a stated purpose and expected outcome. Estimate compute (CU, hours, RAM) first and pick the "
        "smallest config that answers the question (smoke test on small data first).\n"
        "- Run `labctl budget` first. Always pass --max-hours (and --purpose, --est-cu for `labctl colab new/run`). "
        "Stop sessions as soon as the result is in.\n"
        "- `labctl budget boost colab|agent --evidence \"...\" --ref exp#N` only with concrete evidence (metric trend / exp id); "
        "a second boost the same day needs user approval.\n"
        "- Never leave servers/runtimes running without a purpose; untracked jobs past the age limit are killed. "
        "Prefer the experiment queue (has max_runtime) over ad-hoc nohup."
    )
    return "\n\n".join(parts)


def build_resumed_pulse() -> str:
    """Short live delta injected on resumed sessions when alerts or active runs exist."""
    with db_session() as conn:
        mode_row = conn.execute("SELECT value_json FROM lab_settings WHERE key='resource_mode'").fetchone()
        mode = json.loads(mode_row["value_json"]) if mode_row else "research"
        alerts = conn.execute(
            "SELECT id, severity, event_type, message FROM watchdog_events WHERE resolved = 0 ORDER BY id DESC LIMIT 4"
        ).fetchall()
        running = conn.execute(
            "SELECT id, title, status FROM experiments WHERE status = 'running' ORDER BY id DESC LIMIT 3"
        ).fetchall()
    if not alerts and not running:
        return ""
    lines = [f"[LIVE_LAB_PULSE mode={mode}]"]
    if running:
        lines.append("Running experiments: " + ", ".join(f"#{r['id']} {r['title']}" for r in running))
    if alerts:
        lines.append(
            "Unresolved watchdog alerts: "
            + "; ".join(f"#{a['id']} [{a['severity']}] {a['message'][:100]}" for a in alerts)
        )
    return "\n".join(lines)


def _check_and_reset_budget(agent: str) -> dict[str, Any]:
    today = date.today().isoformat()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM agent_configs WHERE agent = ?", (agent,)).fetchone()
        if not row:
            raise ValueError(f"Unknown agent: {agent}")
        cfg = dict(row)
        if cfg["budget_reset_date"] != today:
            conn.execute(
                "UPDATE agent_configs SET tokens_used_today = 0, budget_reset_date = ? WHERE agent = ?",
                (today, agent),
            )
            cfg["tokens_used_today"] = 0
            cfg["budget_reset_date"] = today
        mode_row = conn.execute(
            "SELECT value_json FROM lab_settings WHERE key='resource_mode'"
        ).fetchone()
        mode = json.loads(mode_row["value_json"]) if mode_row else "research"

    if not cfg["enabled"]:
        raise RuntimeError(f"Agent '{agent}' is disabled in Agent Manager.")
    if not RESOURCE_MODES.get(mode, {}).get("allow_cloud_agents", True):
        raise RuntimeError(f"Cloud agents are paused in '{mode}' resource mode.")
    if cfg["tokens_used_today"] >= cfg["token_budget_daily"]:
        raise RuntimeError(
            f"Daily token budget reached for '{agent}' ({cfg['tokens_used_today']}/{cfg['token_budget_daily']})."
        )
    return cfg


def _sanitize_prompt(prompt: str) -> str:
    hidden_str = str(HIDDEN_EVALS_DIR)
    if hidden_str in prompt or "hidden_evals" in prompt:
        raise ValueError("Research Integrity violation: prompt references hidden evaluation datasets.")
    return prompt


def _extract_tokens_and_text(raw: str) -> tuple[str, int, int, str]:
    """Parse JSON or plain text output from gemini / claude / agy CLIs."""
    text = raw.strip()
    tokens_in = 0
    tokens_out = 0
    conv_id = ""
    if not text:
        return "", 0, 0, ""
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            conv_id = str(data.get("session_id") or data.get("conversation_id") or "")
            usage = data.get("usage") or data.get("stats") or {}
            if isinstance(usage, dict):
                tokens_in = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
                tokens_out = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
            extracted = (
                data.get("result")
                or data.get("response")
                or data.get("text")
                or data.get("content")
            )
            if isinstance(extracted, str) and extracted.strip():
                text = extracted
            elif data.get("denied_actions"):
                denied = ", ".join(
                    str(a.get("display_name") or a.get("action") or "unknown")
                    for a in data.get("denied_actions", [])
                    if isinstance(a, dict)
                )
                text = (
                    f"[Antigravity (agy) stopped because permission was denied for: {denied}. "
                    "Ask a direct question using the shared context, or change agy permission_mode in Agents & CLI.]"
                )
    except json.JSONDecodeError:
        pass
    if tokens_in == 0 and tokens_out == 0 and text:
        tokens_out = max(1, len(text) // 4)
    return text, tokens_in, tokens_out, conv_id


AGENT_MODEL_PRESETS: dict[str, list[dict[str, str]]] = {
    "agy": [
        {"id": "", "label": "Auto (AGY default)"},
        {"id": "gemini-4-neon-high", "label": "Gemini 4 Neon (High)"},
        {"id": "gemini-4-neon-xhigh", "label": "Gemini 4 Neon (XHigh)"},
        {"id": "gemini-4-neon-medium", "label": "Gemini 4 Neon (Medium)"},
        {"id": "gemini-4-neon-low", "label": "Gemini 4 Neon (Low)"},
        {"id": "gemini-4-carbon-medium", "label": "Gemini 4 Carbon (Medium)"},
        {"id": "gemini-4-carbon-high", "label": "Gemini 4 Carbon (High)"},
        {"id": "gemini-4-carbon-low", "label": "Gemini 4 Carbon (Low)"},
        {"id": "gemini-4-hydrogen-high", "label": "Gemini 4 Hydrogen (High)"},
        {"id": "gemini-4-hydrogen-xhigh", "label": "Gemini 4 Hydrogen (XHigh)"},
        {"id": "gemini-4-hydrogen-medium", "label": "Gemini 4 Hydrogen (Medium)"},
        {"id": "gemini-4-hydrogen-low", "label": "Gemini 4 Hydrogen (Low)"},
        {"id": "gemini-pro-orchestrator-neon", "label": "Orchestrator (Neon)"},
        {"id": "gemini-pro-orchestrator", "label": "Orchestrator (Carbon)"},
        {"id": "gemini-pro-orchestrator-argon", "label": "Orchestrator (Argon)"},
        {"id": "claude-opus-5-5-low", "label": "Claude Opus 5.5 (Low)"},
        {"id": "claude-opus-5-5-medium", "label": "Claude Opus 5.5 (Medium)"},
        {"id": "claude-opus-5-5-high", "label": "Claude Opus 5.5 (High)"},
        {"id": "claude-sonnet-5-5-low", "label": "Claude Sonnet 5.5 (Low)"},
        {"id": "claude-sonnet-5-5-medium", "label": "Claude Sonnet 5.5 (Medium)"},
        {"id": "claude-sonnet-5-5-high", "label": "Claude Sonnet 5.5 (High)"},
    ],
    "claude": [
        {"id": "", "label": "Default (CLI config)"},
        {"id": "sonnet", "label": "Claude Sonnet (alias)"},
        {"id": "opus", "label": "Claude Opus (alias)"},
        {"id": "haiku", "label": "Claude Haiku (alias)"},
        {"id": "claude-sonnet-4-6", "label": "Claude Sonnet 4.6"},
        {"id": "claude-opus-4-6", "label": "Claude Opus 4.6"},
    ],
    "gemini": [
        {"id": "", "label": "Default (CLI config)"},
        {"id": "gemini-2.5-pro", "label": "Gemini 2.5 Pro"},
        {"id": "gemini-2.5-flash", "label": "Gemini 2.5 Flash"},
        {"id": "gemini-2.0-flash", "label": "Gemini 2.0 Flash"},
    ],
}

_AGY_MODELS_CACHE: dict[str, Any] = {"ts": 0.0, "models": []}
_AGY_MODELS_LOCK = threading.Lock()


def discover_agy_models(force_refresh: bool = False) -> list[dict[str, str]]:
    """Query `agy models` CLI for live available models, cached for 5 minutes with preset fallback."""
    now = time.monotonic()
    with _AGY_MODELS_LOCK:
        if not force_refresh and _AGY_MODELS_CACHE["models"] and (now - _AGY_MODELS_CACHE["ts"]) < 300.0:
            return [dict(m) for m in _AGY_MODELS_CACHE["models"]]

    agy_bin = resolve_cli("agy")
    parsed: list[dict[str, str]] = []
    if agy_bin and Path(agy_bin).exists():
        try:
            proc = subprocess.run(
                [agy_bin, "models"],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                timeout=8,
            )
            if proc.returncode == 0 and proc.stdout:
                for raw_line in proc.stdout.splitlines():
                    line = raw_line.strip().lstrip("⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏").strip()
                    if not line or line.lower().startswith("fetching"):
                        continue
                    parts = line.split(None, 1)
                    if len(parts) == 2 and ("-" in parts[0] or parts[0].isalnum()):
                        parsed.append({"id": parts[0].strip(), "label": parts[1].strip()})
        except Exception:
            parsed = []

    if parsed:
        full_list = [{"id": "", "label": "Auto (AGY default)"}, *parsed]
        with _AGY_MODELS_LOCK:
            _AGY_MODELS_CACHE["ts"] = now
            _AGY_MODELS_CACHE["models"] = full_list
        return [dict(m) for m in full_list]
    return [dict(m) for m in AGENT_MODEL_PRESETS["agy"]]


def get_agent_model_options(force_refresh: bool = False) -> dict[str, list[dict[str, str]]]:
    """Return available model presets per agent, including live agy models and configured model_name."""
    options = {k: [dict(item) for item in v] for k, v in AGENT_MODEL_PRESETS.items()}
    options["agy"] = discover_agy_models(force_refresh=force_refresh)
    with db_session() as conn:
        rows = conn.execute("SELECT agent, model_name FROM agent_configs").fetchall()
    for row in rows:
        agent = row["agent"]
        configured = (row["model_name"] or "").strip()
        if agent in options and configured and not any(o["id"] == configured for o in options[agent]):
            options[agent].insert(1, {"id": configured, "label": f"{configured} (configured)"})
    return options


def cap_prompt(text: str, max_chars: int | None = None) -> str:
    """Keep a prompt under the argv limit: keep the head and the (more recent) tail, drop the middle."""
    limit = CHAT_PROMPT_MAX_CHARS if max_chars is None else max_chars
    if limit <= 0 or len(text) <= limit:
        return text
    head = limit // 4
    tail = limit - head
    return f"{text[:head]}\n\n[... {len(text) - limit} characters trimmed to fit the prompt limit ...]\n\n{text[-tail:]}"


def _build_cli_command(
    agent: str,
    cli_bin: str,
    full_prompt: str,
    eff_mode: str,
    model: str,
    stream: bool = False,
    conversation_id: str | None = None,
    effort: str | None = None,
) -> tuple[list[str], str]:
    """Build the CLI command list and possibly adjusted prompt."""
    full_prompt = cap_prompt(full_prompt)
    add_dir_args: list[str] = []
    for d in AGENT_ADD_DIRS:
        if d.exists() and d.resolve() != HIDDEN_EVALS_DIR.resolve():
            add_dir_args.extend(["--add-dir", str(d)])

    out_fmt = "stream-json" if stream else "json"
    conv = (conversation_id or "").strip()
    if agent == "gemini":
        cmd = [cli_bin, "-p", full_prompt, "--output-format", out_fmt]
        if conv:
            cmd.extend(["--resume", conv])
        if model:
            cmd.extend(["--model", model])
    elif agent == "claude":
        claude_mode = "bypassPermissions" if eff_mode in ("auto", "bypassPermissions") else eff_mode
        cmd = [cli_bin, "-p", full_prompt, "--output-format", out_fmt, "--permission-mode", claude_mode]
        # Lab agents use only built-in tools (Bash/Read/Edit); skip the user's global MCP servers,
        # whose tool lists and instructions would otherwise be sent with every call.
        cmd.append("--strict-mcp-config")
        if conv:
            cmd.extend(["--resume", conv])
        if stream:
            cmd.append("--verbose")
        if model:
            cmd.extend(["--model", model])
        cmd.extend(add_dir_args)
    elif agent == "agy":
        # AGY only accepts accept-edits|auto|plan and 'auto' is rejected on some accounts,
        # so full autonomy = accept-edits + --dangerously-skip-permissions.
        agy_full = eff_mode in ("auto", "bypassPermissions")
        if agy_full or eff_mode == "acceptEdits":
            agy_mode = "accept-edits"
        elif eff_mode in ("plan", "default", "ask"):
            agy_mode = "plan"
        else:
            agy_mode = eff_mode
        if agy_mode == "plan":
            full_prompt += (
                "\n\nCONSTRAINT: You are in read-only plan mode where all tools (including ReadFile and Bash) are disabled. "
                "Do NOT invoke any tools; answer directly using only the SHARED_STATE and RECENT_MEMORY context above."
            )
        cmd = [cli_bin, "-p", full_prompt, "--output-format", out_fmt, "--mode", agy_mode]
        if agy_full:
            cmd.append("--dangerously-skip-permissions")
        if conv:
            cmd.extend(["--conversation", conv])
        if model:
            cmd.extend(["--model", model])
        if effort and effort in ("low", "medium", "high", "xhigh", "max"):
            cmd.extend(["--effort", effort])
        cmd.extend(add_dir_args)
    else:
        raise ValueError(f"Unsupported agent: {agent}")
    return cmd, full_prompt


_ANSI_RE = re.compile(r"\x1b(?:\[[0-9;?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
_PASSING_TEST_LINE_RE = re.compile(
    r"^\s*(?:(?:✓|√|✔)\s+.*|\S+::\S+.*\s+PASSED(?:\s+\[\s*\d+%\])?|PASSED\s+\S+::\S+.*|ok\s+\d+\s+-\s+.*|---\s+PASS:\s+.*)$"
)


def strip_ansi_and_progress(text: str) -> str:
    """Strip ANSI escape codes, carriage-return progress bars, and verbose passing-test lines."""
    if not text:
        return ""
    normalized = _ANSI_RE.sub("", text.replace("\r\n", "\n"))
    cleaned: list[str] = []
    for line in normalized.split("\n"):
        if "\r" in line:
            line = line.split("\r")[-1]
        if _PASSING_TEST_LINE_RE.match(line):
            continue
        cleaned.append(line)
    return "\n".join(cleaned)


def truncate_subprocess_output(
    raw_text: str,
    exit_code: int = 0,
    log_dir: Path | None = None,
    prefix: str = "cli_output",
) -> str:
    """Clean subprocess output and cap to first 15 + last 25 lines, writing full raw log to disk."""
    cleaned = strip_ansi_and_progress(raw_text)
    lines = cleaned.splitlines()
    if len(lines) <= 40:
        return cleaned

    target_dir = log_dir or LOGS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    log_path = target_dir / f"{prefix}_{int(time.time() * 1000)}_{uuid4().hex[:8]}.log"
    log_path.write_text(raw_text, encoding="utf-8", errors="replace")

    head = lines[:15]
    tail = lines[-25:]
    omitted = len(lines) - 40
    return "\n".join([
        *head,
        f"[... {omitted} lines omitted ...]",
        *tail,
        f"[exit_code={exit_code} | full_log={log_path}]",
    ])


def _summarize_tool_input(inp: Any) -> str:
    if isinstance(inp, str):
        return inp[:160]
    if isinstance(inp, dict):
        for key in ("Path", "path", "file_path", "CommandLine", "command", "query", "pattern", "url"):
            if key in inp and inp[key]:
                return str(inp[key])[:160]
        try:
            return json.dumps(inp)[:160]
        except Exception:
            return ""
    return ""


def _int(v: Any) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _parse_agy_event(data: dict[str, Any], raw: str) -> list[dict[str, Any]]:
    """Map agy (Antigravity CLI) stream-json events to the normalized activity events."""
    kind = str(data.get("event") or "")
    if kind == "init":
        evt: dict[str, Any] = {"type": "log", "text": "agy session started"}
        if data.get("conversation_id"):
            evt["conversation_id"] = str(data["conversation_id"])
        return [evt]
    if kind == "step_update" and isinstance(data.get("step_update"), dict):
        su = data["step_update"]
        cid = str(su.get("conversation_id") or "")
        state = str(su.get("state") or "").upper()
        stype = str(su.get("step_type") or "")
        out: list[dict[str, Any]] = []
        if state in ("ERROR", "FAILED", "CANCELLED", "CANCELED"):
            msg = su.get("error") or su.get("message") or (su.get("tool_info") or {}).get("output") or raw
            out.append({"type": "error", "text": str(msg)[:300]})
        elif stype == "agent_response" and su.get("text_delta"):
            out.append({"type": "text_delta", "text": str(su["text_delta"])})
        elif stype == "tool":
            info = su.get("tool_info") if isinstance(su.get("tool_info"), dict) else {}
            name = str(su.get("tool_name") or info.get("name") or "tool")
            if state == "DONE":
                o = info.get("output")
                out.append({
                    "type": "tool_result", "name": name,
                    "detail": strip_ansi_and_progress(str(o))[:180] if o else "",
                })
            else:
                out.append({"type": "tool_use", "name": name, "detail": _summarize_tool_input(info.get("parameters"))})
        if cid:
            for e in out:
                e["conversation_id"] = cid
        return out
    if kind == "result":
        res = data.get("result")
        res = res if isinstance(res, dict) else {"response": res}
        usage = res.get("usage") if isinstance(res.get("usage"), dict) else {}
        status = str(res.get("status") or "SUCCESS")
        is_err = status.upper() != "SUCCESS"
        text = res.get("response") or res.get("text") or ""
        if is_err:
            text = res.get("error") or res.get("message") or text or f"agy status {status}"
        return [{
            "type": "result",
            "text": str(text),
            "tokens_in": _int(usage.get("input_tokens")),
            "tokens_out": _int(usage.get("output_tokens")),
            "cache_read_tokens": _int(usage.get("cache_read_tokens")),
            "cache_creation_tokens": 0,
            "conversation_id": str(res.get("conversation_id") or data.get("conversation_id") or ""),
            "is_error": is_err,
        }]
    if kind == "error":
        err = data.get("error") or data.get("message") or raw
        if isinstance(err, dict):
            err = err.get("message") or json.dumps(err)
        return [{"type": "error", "text": str(err)[:300]}]
    return []


def parse_stream_event(line: str) -> list[dict[str, Any]]:
    """Parse one NDJSON or plain-text stdout line into normalized activity events."""
    raw = line.strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        cleaned_raw = strip_ansi_and_progress(raw).strip()
        return [{"type": "log", "text": cleaned_raw[:300]}] if cleaned_raw else []

    if not isinstance(data, dict):
        return []

    events: list[dict[str, Any]] = []
    etype = str(data.get("type") or "")
    conv_id = str(data.get("session_id") or data.get("conversation_id") or "")

    if "event" in data and not etype:
        return _parse_agy_event(data, raw)

    # Anthropic / Claude stream-json assistant message with content blocks
    if etype == "assistant" and isinstance(data.get("message"), dict):
        u = data["message"].get("usage")
        if isinstance(u, dict) and not data.get("parent_tool_use_id"):
            try:
                ctx = (
                    int(u.get("input_tokens") or 0)
                    + int(u.get("cache_read_input_tokens") or 0)
                    + int(u.get("cache_creation_input_tokens") or 0)
                )
            except (TypeError, ValueError):
                ctx = 0
            if ctx:
                events.append({"type": "usage", "context_tokens": ctx})
        for block in data["message"].get("content", []) or []:
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype == "tool_use":
                events.append({
                    "type": "tool_use",
                    "name": str(block.get("name") or "tool"),
                    "detail": _summarize_tool_input(block.get("input")),
                })
            elif btype == "thinking" and block.get("thinking"):
                events.append({"type": "thinking", "text": str(block["thinking"])[:240]})
            elif btype == "text" and block.get("text"):
                events.append({"type": "text_delta", "text": str(block["text"])})
        return events

    if etype == "content_block_delta" and isinstance(data.get("delta"), dict):
        delta = data["delta"]
        if delta.get("type") == "text_delta" and delta.get("text"):
            events.append({"type": "text_delta", "text": str(delta["text"])})
        elif delta.get("type") == "thinking_delta" and delta.get("thinking"):
            events.append({"type": "thinking", "text": str(delta["thinking"])[:240]})
        return events

    if etype == "tool_use":
        events.append({
            "type": "tool_use",
            "name": str(data.get("name") or data.get("tool_name") or data.get("tool") or "tool"),
            "detail": _summarize_tool_input(data.get("input") or data.get("parameters") or data.get("args")),
        })
        return events

    if etype == "tool_result":
        out = data.get("output") or data.get("content") or ""
        if isinstance(out, list):
            out = " ".join(str(x.get("text", "")) for x in out if isinstance(x, dict))
        events.append({
            "type": "tool_result",
            "name": str(data.get("name") or data.get("tool_name") or "tool"),
            "detail": strip_ansi_and_progress(str(out))[:180],
        })
        return events

    if etype == "message" and data.get("role") == "assistant" and data.get("content"):
        events.append({"type": "text_delta", "text": str(data["content"])})
        return events

    if etype in ("result", "done") or any(k in data for k in ("result", "response")):
        usage = data.get("usage") or data.get("stats") or {}
        tokens_in = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0) if isinstance(usage, dict) else 0
        tokens_out = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0) if isinstance(usage, dict) else 0
        cache_read = int(usage.get("cache_read_input_tokens") or 0) if isinstance(usage, dict) else 0
        cache_create = int(usage.get("cache_creation_input_tokens") or 0) if isinstance(usage, dict) else 0
        extracted = data.get("result") or data.get("response") or data.get("text") or ""
        if isinstance(extracted, dict):
            extracted = extracted.get("response") or extracted.get("text") or extracted.get("result") or ""
        events.append({
            "type": "result",
            "text": str(extracted) if isinstance(extracted, str) else "",
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "cache_read_tokens": cache_read,
            "cache_creation_tokens": cache_create,
            "conversation_id": conv_id,
            "is_error": bool(data.get("is_error")),
        })
        return events

    if etype == "error" or data.get("is_error"):
        err_msg = data.get("error") or data.get("message") or raw
        events.append({"type": "error", "text": str(err_msg)[:300]})
        return events

    if etype == "system" and data.get("subtype"):
        evt: dict[str, Any] = {"type": "log", "text": f"{data.get('subtype')}: {data.get('model') or ''}".strip(": ")}
        if conv_id:
            evt["conversation_id"] = conv_id
        events.append(evt)
        return events

    if isinstance(data.get("text"), str) and data["text"]:
        events.append({"type": "text_delta", "text": data["text"]})
    return events


def _record_agent_run(
    agent: str,
    role: str,
    prompt: str,
    status: str,
    tokens_in: int,
    tokens_out: int,
    duration_ms: int,
    output_text: str,
    conv_id: str,
    model: str = "",
    cache_read_tokens: int = 0,
    cache_creation_tokens: int = 0,
) -> int:
    total_tokens = tokens_in + tokens_out
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO agent_runs
            (agent, role, prompt_summary, status, tokens_in, tokens_out, duration_ms, output_summary, conversation_id, model, cache_read_tokens, cache_creation_tokens, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                agent,
                role,
                prompt[:240],
                status,
                tokens_in,
                tokens_out,
                duration_ms,
                output_text[:1000],
                conv_id,
                model,
                cache_read_tokens,
                cache_creation_tokens,
                utc_now(),
            ),
        )
        conn.execute(
            "UPDATE agent_configs SET tokens_used_today = tokens_used_today + ? WHERE agent = ?",
            (total_tokens, agent),
        )
        return int(cur.lastrowid or 0)


def invoke_cli_agent(
    agent: str,
    role: str,
    prompt: str,
    include_context: bool = True,
    permission_mode: str | None = None,
    timeout_s: int = 180,
    model_override: str | None = None,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    """Invoke gemini, claude, or agy CLI non-interactively with budget & integrity guards."""
    _sanitize_prompt(prompt)
    cfg = _check_and_reset_budget(agent)
    cli_bin = resolve_cli(agent) or cfg.get("cli_path")
    if not cli_bin or not Path(cli_bin).exists():
        raise RuntimeError(f"CLI binary for '{agent}' not found.")

    full_prompt = prompt
    if include_context:
        if not conversation_id:
            ctx = build_compact_context()
            if ctx:
                full_prompt = f"{ctx}\n\nTASK ({role}):\n{prompt}"
        else:
            pulse = build_resumed_pulse()
            if pulse:
                full_prompt = f"{pulse}\n\n{prompt}"

    eff_mode = permission_mode or cfg.get("permission_mode") or "plan"
    model = (model_override if model_override is not None else cfg.get("model_name")) or ""
    cmd, full_prompt = _build_cli_command(
        agent, cli_bin, full_prompt, eff_mode, model, stream=False, conversation_id=conversation_id
    )

    t0 = time.monotonic()
    status = "success"
    output_text = ""
    tokens_in = max(1, len(full_prompt) // 4)
    tokens_out = 0
    conv_id = ""

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        raw_out = proc.stdout.strip() or proc.stderr.strip()
        parsed_text, parsed_in, parsed_out, conv_id = _extract_tokens_and_text(raw_out)
        output_text = (
            truncate_subprocess_output(parsed_text, exit_code=proc.returncode, prefix=f"{agent}_run")
            if parsed_text
            else ""
        )
        if parsed_in > 0:
            tokens_in = parsed_in
        tokens_out = parsed_out
        if proc.returncode != 0:
            status = "error"
            if not output_text:
                output_text = f"CLI exited with code {proc.returncode}"
    except subprocess.TimeoutExpired:
        status = "timeout"
        output_text = f"{agent} CLI timed out after {timeout_s}s"
    except Exception as exc:
        status = "error"
        output_text = str(exc)

    duration_ms = int((time.monotonic() - t0) * 1000)
    run_id = _record_agent_run(
        agent, role, prompt, status, tokens_in, tokens_out, duration_ms, output_text, conv_id, model=model or "default"
    )

    return {
        "run_id": run_id,
        "agent": agent,
        "role": role,
        "model": model or "default",
        "status": status,
        "output": output_text,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "duration_ms": duration_ms,
        "conversation_id": conv_id,
    }


_CONTEXT_OVERFLOW_RE = re.compile(
    r"prompt is too long|context[ _-]?(?:length|window|limit)|maximum context|too many tokens|"
    r"exceeds? the (?:maximum|max|context)|input is too long|request too large|context_length_exceeded",
    re.I,
)
_TRANSIENT_RE = re.compile(
    r"\b429\b|\b5\d\d\b|rate[ _-]?limit|overloaded|internal server error|api error|bad gateway|"
    r"service unavailable|gateway time-?out|temporarily unavailable|timed? ?out|econnreset|econnrefused|etimedout|"
    r"enotfound|eai_again|socket hang up|connection (?:reset|refused|closed|error)|network|fetch failed|"
    r"unable to connect|stream (?:ended|closed)|premature close",
    re.I,
)
_PERMANENT_RE = re.compile(
    r"invalid api key|authentication|unauthori[sz]ed|not logged in|please run /login|permission denied|"
    r"unsupported agent|binary for .* not found|no such file or directory|unknown option|invalid (?:model|argument)",
    re.I,
)
_SESSION_LOST_RE = re.compile(
    r"no conversation found|conversation not found|session not found|session .*expired|invalid session|"
    r"could not find (?:conversation|session)",
    re.I,
)


def classify_failure(res: dict[str, Any]) -> str | None:
    """Classify a finished CLI run: None (ok/cancelled) or context_overflow | session_lost | stall | timeout | transient | permanent | crash."""
    status = res.get("status")
    if status in ("success", "cancelled"):
        return None
    text = f"{res.get('error_text') or ''}\n{res.get('output') or ''}"
    if _CONTEXT_OVERFLOW_RE.search(text):
        return "context_overflow"
    if status == "timeout":
        return "stall" if "stalled" in text.lower() else "timeout"
    if _SESSION_LOST_RE.search(text):
        return "session_lost"
    if _PERMANENT_RE.search(text):
        return "permanent"
    if _TRANSIENT_RE.search(text):
        return "transient"
    return "crash"


def _proc_running(proc: Any) -> bool:
    poll = getattr(proc, "poll", None)
    if callable(poll):
        try:
            return poll() is None
        except Exception:
            return False
    return getattr(proc, "returncode", 0) is None


def _signal_group(proc: Any, sig: int) -> None:
    pid = getattr(proc, "pid", None)
    try:
        if isinstance(pid, int) and pid > 1:
            os.killpg(pid, sig)  # the CLI is started with start_new_session=True, so pgid == pid
            return
    except (ProcessLookupError, PermissionError):
        return
    except OSError:
        pass
    try:  # no real pid (or killpg failed): fall back to the single process
        (proc.kill if sig == signal.SIGKILL else proc.terminate)()
    except Exception:
        pass


# Streaming chat CLIs run in their own process groups and the systemd unit uses KillMode=process
# (so experiments survive a Lab restart). Track them here so Lab shutdown can stop them instead
# of leaving an agent running with no job or cancel control in the restarted backend.
_ACTIVE_CLI_PROCS: set[Any] = set()
_ACTIVE_CLI_LOCK = threading.Lock()


def _track_cli_proc(proc: Any) -> None:
    with _ACTIVE_CLI_LOCK:
        _ACTIVE_CLI_PROCS.add(proc)


def _untrack_cli_proc(proc: Any) -> None:
    with _ACTIVE_CLI_LOCK:
        _ACTIVE_CLI_PROCS.discard(proc)


def terminate_all_cli_processes(grace_s: float = 3.0) -> int:
    """Stop every tracked chat CLI process group (called on Lab shutdown). Returns how many were signalled."""
    with _ACTIVE_CLI_LOCK:
        procs = list(_ACTIVE_CLI_PROCS)
        _ACTIVE_CLI_PROCS.clear()
    for proc in procs:
        terminate_process_group(proc, grace_s=grace_s)
    return len(procs)


def terminate_process_group(proc: Any, grace_s: float = 5.0) -> None:
    """SIGTERM the whole process group (CLI plus any children it spawned), SIGKILL if it lingers, then reap."""
    if proc is None:
        return
    try:
        if _proc_running(proc):
            _signal_group(proc, signal.SIGTERM)
            try:
                proc.wait(timeout=grace_s)
            except subprocess.TimeoutExpired:
                pass
        # Children can outlive the leader, so always follow up on the group once.
        _signal_group(proc, signal.SIGKILL)
        proc.wait(timeout=grace_s)
    except Exception:
        pass


def build_handoff_summary(session_id: str, partial_text: str = "", reason: str = "context limit") -> str:
    """Compact seed for a fresh conversation: last user request + recent assistant output tail (live lab state is added by the caller)."""
    last_user = ""
    last_agent = ""
    try:
        with db_session() as conn:
            u = conn.execute(
                "SELECT content FROM chat_messages WHERE session_id = ? AND sender = 'user' ORDER BY id DESC LIMIT 1",
                (session_id,),
            ).fetchone()
            a = conn.execute(
                "SELECT content FROM chat_messages WHERE session_id = ? AND sender != 'user' ORDER BY id DESC LIMIT 1",
                (session_id,),
            ).fetchone()
        last_user = (u["content"] if u else "") or ""
        last_agent = (a["content"] if a else "") or ""
    except Exception:
        pass
    tail = (partial_text or last_agent).strip()[-3000:]
    parts = [
        f"CONTEXT_HANDOFF: the previous conversation was rotated automatically ({reason}). "
        "Treat the notes below as your memory of it, check the lab state, and carry on with the task.",
        f"LAST_USER_REQUEST:\n{last_user.strip()[:2500] or '(none recorded)'}",
    ]
    if tail:
        parts.append(f"RECENT_ASSISTANT_OUTPUT_TAIL:\n{tail}")
    return "\n\n".join(parts)


def _chat_env(session_id: str | None, agent: str) -> dict[str, str] | None:
    """Subprocess env that binds labctl calls (watchers, experiments) to this chat session."""
    if not session_id:
        return None
    env = dict(os.environ)
    env["JIVVY_CHAT_SESSION_ID"] = session_id
    env["JIVVY_CHAT_AGENT"] = agent
    return env


def invoke_cli_agent_stream(
    agent: str,
    role: str,
    prompt: str,
    include_context: bool = True,
    permission_mode: str | None = None,
    timeout_s: int | None = None,
    model_override: str | None = None,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
    conversation_id: str | None = None,
    heartbeat_interval_s: float = 15.0,
    stall_threshold_s: float = 45.0,
    stall_timeout_s: int | None = None,
    effort: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Stream live events from gemini, claude, or agy CLI via Popen with periodic heartbeats."""
    timeout_s = CHAT_TURN_TIMEOUT_S if timeout_s is None else timeout_s
    stall_timeout_s = CHAT_STALL_TIMEOUT_S if stall_timeout_s is None else stall_timeout_s
    _sanitize_prompt(prompt)
    cfg = _check_and_reset_budget(agent)
    cli_bin = resolve_cli(agent) or cfg.get("cli_path")
    if not cli_bin or not Path(cli_bin).exists():
        raise RuntimeError(f"CLI binary for '{agent}' not found.")

    full_prompt = prompt
    if include_context:
        if not conversation_id:
            ctx = build_compact_context()
            if ctx:
                full_prompt = f"{ctx}\n\nTASK ({role}):\n{prompt}"
        else:
            pulse = build_resumed_pulse()
            if pulse:
                full_prompt = f"{pulse}\n\n{prompt}"

    eff_mode = permission_mode or cfg.get("permission_mode") or "plan"
    model = (model_override if model_override is not None else cfg.get("model_name")) or ""
    if effort:
        cmd, full_prompt = _build_cli_command(
            agent, cli_bin, full_prompt, eff_mode, model, stream=True, conversation_id=conversation_id, effort=effort
        )
    else:
        cmd, full_prompt = _build_cli_command(
            agent, cli_bin, full_prompt, eff_mode, model, stream=True, conversation_id=conversation_id
        )

    t0 = time.monotonic()
    last_activity_at = t0
    last_heartbeat_at = t0
    status = "success"
    text_chunks: list[str] = []
    final_result = ""
    raw_logs: list[str] = []
    error_texts: list[str] = []
    tokens_in = max(1, len(full_prompt) // 4)
    tokens_out = 0
    cache_read_tokens = 0
    cache_creation_tokens = 0
    context_tokens = 0
    conv_id = conversation_id or ""
    trace_events: list[dict[str, Any]] = []
    callback_failed = False

    def _bounded_append(buf: list[str], item: str, cap: int = 300) -> None:
        if len(buf) < cap:
            buf.append(item[:2000])
        elif len(buf) == cap:
            buf.append("[... further lines dropped ...]")

    def emit(evt: dict[str, Any]) -> None:
        nonlocal callback_failed
        if evt.get("type") in ("tool_use", "tool_result", "thinking", "log", "error") and len(trace_events) < 200:
            trace_events.append(evt)
        if on_event:
            try:
                on_event(evt)
            except Exception as exc:  # a broken UI/watcher callback must never kill the CLI run
                if not callback_failed:
                    callback_failed = True
                    _bounded_append(raw_logs, f"on_event callback failed: {exc}")

    proc: subprocess.Popen[str] | None = None
    line_queue: queue.Queue[str | None] = queue.Queue(maxsize=4000)
    stop_reader = threading.Event()

    def _reader(pipe: Any) -> None:
        try:
            for ln in pipe:
                while not stop_reader.is_set():
                    try:
                        line_queue.put(ln, timeout=0.5)
                        break
                    except queue.Full:
                        continue
                if stop_reader.is_set():
                    break
        except Exception:
            pass
        finally:
            try:
                line_queue.put(None, timeout=1.0)
            except queue.Full:
                pass

    ret_code = 0
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(ROOT_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            errors="replace",
            env=_chat_env(session_id, agent),
            start_new_session=True,  # own process group so cancel/timeout can kill the CLI and its children
        )
        _track_cli_proc(proc)
        assert proc.stdout is not None
        reader_thread = threading.Thread(target=_reader, args=(proc.stdout,), daemon=True)
        reader_thread.start()

        poll_s = min(0.5, max(0.05, heartbeat_interval_s / 2)) if heartbeat_interval_s > 0 else 0.5
        eof = False
        while not eof:
            if cancel_event and cancel_event.is_set():
                terminate_process_group(proc)
                status = "cancelled"
                break
            now = time.monotonic()
            if now - t0 > timeout_s:
                terminate_process_group(proc)
                status = "timeout"
                _bounded_append(raw_logs, f"Turn exceeded {timeout_s}s limit")
                break
            if stall_timeout_s > 0 and (now - last_activity_at) > stall_timeout_s:
                terminate_process_group(proc)
                status = "timeout"
                _bounded_append(raw_logs, f"Stalled with no output for {stall_timeout_s}s")
                break
            try:
                line = line_queue.get(timeout=poll_s)
            except queue.Empty:
                now = time.monotonic()
                idle_s = now - last_activity_at
                if heartbeat_interval_s > 0 and (now - last_heartbeat_at) >= heartbeat_interval_s:
                    last_heartbeat_at = now
                    stalled = idle_s >= stall_threshold_s
                    msg = (
                        f"Warning: no output for {int(idle_s)}s — {agent.upper()} may be stalled"
                        if stalled
                        else f"Working ({int(now - t0)}s elapsed, {int(idle_s)}s since last output)"
                    )
                    emit({
                        "type": "heartbeat",
                        "agent": agent,
                        "elapsed_s": round(now - t0, 1),
                        "idle_s": round(idle_s, 1),
                        "stalled": stalled,
                        "text": msg,
                    })
                continue

            if line is None:
                eof = True
                break

            last_activity_at = time.monotonic()
            last_heartbeat_at = last_activity_at
            for evt in parse_stream_event(line):
                etype = evt.get("type")
                if etype == "usage":
                    context_tokens = int(evt.get("context_tokens") or 0)
                    continue
                if evt.get("conversation_id") and not conv_id:
                    conv_id = str(evt["conversation_id"])
                if etype == "text_delta":
                    text_chunks.append(evt["text"])
                elif etype == "result":
                    if evt.get("text"):
                        final_result = evt["text"]
                    if evt.get("tokens_in"):
                        tokens_in = int(evt["tokens_in"])
                    if evt.get("tokens_out"):
                        tokens_out = int(evt["tokens_out"])
                    if evt.get("cache_read_tokens"):
                        cache_read_tokens = int(evt["cache_read_tokens"])
                    if evt.get("cache_creation_tokens"):
                        cache_creation_tokens = int(evt["cache_creation_tokens"])
                    if evt.get("conversation_id"):
                        conv_id = str(evt["conversation_id"])
                    if evt.get("is_error"):
                        status = "error"
                        _bounded_append(error_texts, str(evt.get("text") or "CLI reported an error"))
                elif etype == "log":
                    _bounded_append(raw_logs, evt["text"])
                elif etype == "error":
                    _bounded_append(error_texts, str(evt.get("text") or ""))
                emit(evt)
        if status != "cancelled" and status != "timeout":
            ret_code = proc.wait(timeout=5)
            if status == "success" and ret_code != 0:
                status = "error"
        else:
            rc = getattr(proc, "returncode", None)
            ret_code = rc if isinstance(rc, int) else -1
    except subprocess.TimeoutExpired:
        terminate_process_group(proc)
        status = "timeout"
        _bounded_append(raw_logs, "CLI did not exit after closing its output")
    except Exception as exc:
        status = "error"
        _bounded_append(raw_logs, str(exc))
    finally:
        stop_reader.set()
        if proc is not None:
            _untrack_cli_proc(proc)
        try:
            if proc is not None and _proc_running(proc):
                terminate_process_group(proc)
            elif proc is not None:
                _signal_group(proc, signal.SIGKILL)  # reap any stray children of a CLI that already exited
        except Exception:
            pass

    if final_result or text_chunks:
        output_text = (final_result or "".join(text_chunks)).strip()
    elif raw_logs or error_texts:
        output_text = truncate_subprocess_output(
            "\n".join([*error_texts, *raw_logs]), exit_code=ret_code, prefix=f"{agent}_stream"
        ).strip()
    else:
        output_text = ""
    if status == "cancelled":
        output_text = output_text or f"[{agent.upper()} run cancelled by user]"
    elif status == "timeout":
        timeout_note = f"[{agent.upper()} stopped: timed out after {int(time.monotonic() - t0)}s — click Continue or send a follow-up to resume]"
        output_text = f"{output_text}\n\n{timeout_note}".strip() if output_text else timeout_note
    elif status == "error" and not output_text:
        output_text = f"{agent} CLI failed"

    if tokens_out == 0 and output_text:
        tokens_out = max(1, len(output_text) // 4)

    duration_ms = int((time.monotonic() - t0) * 1000)
    try:
        run_id = _record_agent_run(
            agent,
            role,
            prompt,
            status,
            tokens_in,
            tokens_out,
            duration_ms,
            output_text,
            conv_id,
            model=model or "default",
            cache_read_tokens=cache_read_tokens,
            cache_creation_tokens=cache_creation_tokens,
        )
    except Exception:
        run_id = 0  # a failed bookkeeping write must not discard a finished turn

    return {
        "run_id": run_id,
        "agent": agent,
        "role": role,
        "model": model or "default",
        "status": status,
        "output": output_text,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cache_read_tokens": cache_read_tokens,
        "cache_creation_tokens": cache_creation_tokens,
        "context_tokens": context_tokens,
        "exit_code": ret_code,
        "error_text": "\n".join([*error_texts, *raw_logs[-20:]])[-2000:],
        "duration_ms": duration_ms,
        "conversation_id": conv_id,
        "trace": trace_events[:60],
    }


# ---------------------------------------------------------------------------
# Friendly model catalog (one entry per selectable model; AGY ids collapsed into families)
# ---------------------------------------------------------------------------
AGY_EFFORTS = ["low", "medium", "high", "xhigh"]
CATALOG_DEFAULT_KEY = "claude:sonnet-5-5"

# Permission mode shown in the UI -> value the CLI actually accepts
PERMISSION_MODES: dict[str, dict[str, str]] = {
    "claude": {"ask": "default", "edits": "acceptEdits", "full": "bypassPermissions"},
    "agy": {"ask": "plan", "edits": "acceptEdits", "full": "bypassPermissions"},
    "gemini": {"ask": "default", "edits": "acceptEdits", "full": "bypassPermissions"},
}

_CLAUDE_CATALOG = [
    ("opus-5-5", "claude-opus-5-5", "Opus 5.5", "Strongest reasoning, slowest", "deep"),
    ("sonnet-5-5", "claude-sonnet-5-5", "Sonnet 5.5", "Balanced \u2014 recommended default", "balanced"),
    ("haiku-5-5", "claude-haiku-5-5", "Haiku 5.5", "Fast and cheap for simple tasks", "fast"),
    ("fable-5-2", "claude-fable-5-2", "Fable 5.2", "Fast frontier model", "fast"),
]
_GEMINI_CATALOG = [
    ("gemini-2.5-pro", "Gemini 2.5 Pro", "Strong reasoning, long context", "deep"),
    ("gemini-2.5-flash", "Gemini 2.5 Flash", "Fast and cheap", "fast"),
    ("gemini-2.0-flash", "Gemini 2.0 Flash", "Older fast model", "fast"),
]


def _friendly_family_label(family: str) -> str:
    """gemini-4-neon -> 'Gemini 4 Neon'; claude-opus-5-5 -> 'Claude Opus 5.5'."""
    out: list[str] = []
    for tok in family.split("-"):
        if tok.isdigit() and out and out[-1].replace(".", "").isdigit():
            out[-1] = f"{out[-1]}.{tok}"
        else:
            out.append(tok if tok.isdigit() else tok.capitalize())
    return " ".join(out)


def _agy_family_entries(models: list[dict[str, str]]) -> list[dict[str, Any]]:
    families: dict[str, dict[str, str]] = {}
    order: list[str] = []
    singles: list[dict[str, str]] = []
    for m in models:
        mid = (m.get("id") or "").strip()
        if not mid:
            continue
        head, _, tail = mid.rpartition("-")
        if head and tail in AGY_EFFORTS:
            if head not in families:
                families[head] = {}
                order.append(head)
            families[head][tail] = mid
        else:
            singles.append(m)
    entries: list[dict[str, Any]] = []
    for fam in order:
        by_eff = families[fam]
        efforts = [e for e in AGY_EFFORTS if e in by_eff]
        default_eff = "high" if "high" in by_eff else ("medium" if "medium" in by_eff else efforts[0])
        entries.append({
            "key": f"agy:{fam}", "agent": "agy", "model": by_eff[default_eff],
            "label": _friendly_family_label(fam), "group": "AGY (Antigravity)",
            "hint": "Pick an effort level; higher is slower and more thorough",
            "speed": "balanced", "supports_effort": True, "efforts": efforts,
            "default_effort": default_eff, "effort_models": by_eff,
        })
    for m in singles:
        mid = m["id"].strip()
        entries.append({
            "key": f"agy:{mid}", "agent": "agy", "model": mid,
            "label": _friendly_family_label(mid), "group": "AGY (Antigravity)",
            "hint": (m.get("label") or "").strip() or "AGY model",
            "speed": "balanced", "supports_effort": False, "efforts": [],
            "default_effort": "", "effort_models": {},
        })
    return entries


def get_model_catalog(force_refresh: bool = False) -> dict[str, Any]:
    tools = discover_cli_tools()
    avail = {a: bool(tools.get(a, {}).get("installed")) for a in ("claude", "agy", "gemini")}
    models: list[dict[str, Any]] = []
    for slug, mid, label, hint, speed in _CLAUDE_CATALOG:
        models.append({
            "key": f"claude:{slug}", "agent": "claude", "model": mid, "label": label,
            "group": "Claude", "hint": hint, "speed": speed,
            "supports_effort": False, "efforts": [], "default_effort": "", "effort_models": {},
        })
    models.extend(_agy_family_entries(discover_agy_models(force_refresh=force_refresh)))
    for mid, label, hint, speed in _GEMINI_CATALOG:
        models.append({
            "key": f"gemini:{mid}", "agent": "gemini", "model": mid, "label": label,
            "group": "Gemini CLI", "hint": hint, "speed": speed,
            "supports_effort": False, "efforts": [], "default_effort": "", "effort_models": {},
        })
    for m in models:
        m["available"] = avail.get(m["agent"], False)
    return {
        "models": models,
        "default_key": CATALOG_DEFAULT_KEY,
        "permission_modes": PERMISSION_MODES,
        "efforts": AGY_EFFORTS,
    }


def resolve_catalog_model(key: str, effort: str = "") -> tuple[str, str] | None:
    """Map (catalog key, effort) back to the exact (agent, model id) the CLI expects."""
    for m in get_model_catalog()["models"]:
        if m["key"] == key:
            if m["supports_effort"]:
                return m["agent"], m["effort_models"].get(effort) or m["model"]
            return m["agent"], m["model"]
    return None
