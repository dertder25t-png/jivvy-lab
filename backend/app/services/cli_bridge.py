from __future__ import annotations

import json
import shutil
import subprocess
import time
from datetime import date
from pathlib import Path
from typing import Any

from ..config import HIDDEN_EVALS_DIR, RESOURCE_MODES, ROOT_DIR, SHARED_STATE_PATH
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
    """Retrieve compact research summaries instead of full conversation histories."""
    parts: list[str] = []
    if SHARED_STATE_PATH.exists():
        parts.append(f"SHARED_STATE:\n{SHARED_STATE_PATH.read_text()[:2500]}")
    with db_session() as conn:
        memories = conn.execute(
            "SELECT category, title, summary, status FROM research_memory ORDER BY id DESC LIMIT 8"
        ).fetchall()
        if memories:
            lines = [
                f"- [{m['category']}|{m['status']}] {m['title']}: {m['summary'][:180]}"
                for m in memories
            ]
            parts.append("RECENT_MEMORY:\n" + "\n".join(lines))
    return "\n\n".join(parts)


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
            if isinstance(extracted, str):
                text = extracted
    except json.JSONDecodeError:
        pass
    if tokens_in == 0 and tokens_out == 0 and text:
        tokens_out = max(1, len(text) // 4)
    return text, tokens_in, tokens_out, conv_id


def invoke_cli_agent(
    agent: str,
    role: str,
    prompt: str,
    include_context: bool = True,
    permission_mode: str | None = None,
    timeout_s: int = 180,
) -> dict[str, Any]:
    """Invoke gemini, claude, or agy CLI non-interactively with budget & integrity guards."""
    _sanitize_prompt(prompt)
    cfg = _check_and_reset_budget(agent)
    cli_bin = resolve_cli(agent) or cfg.get("cli_path")
    if not cli_bin or not Path(cli_bin).exists():
        raise RuntimeError(f"CLI binary for '{agent}' not found.")

    full_prompt = prompt
    if include_context:
        ctx = build_compact_context()
        if ctx:
            full_prompt = f"{ctx}\n\nTASK ({role}):\n{prompt}"

    eff_mode = permission_mode or cfg.get("permission_mode") or "plan"
    model = cfg.get("model_name") or ""

    if agent == "gemini":
        cmd = [cli_bin, "-p", full_prompt, "--output-format", "json"]
        if model:
            cmd.extend(["--model", model])
    elif agent == "claude":
        cmd = [cli_bin, "-p", full_prompt, "--output-format", "json", "--permission-mode", eff_mode]
        if model:
            cmd.extend(["--model", model])
    elif agent == "agy":
        agy_mode = "accept-edits" if eff_mode == "acceptEdits" else eff_mode
        cmd = [cli_bin, "-p", full_prompt, "--output-format", "json", "--mode", agy_mode]
        if model:
            cmd.extend(["--model", model])
    else:
        raise ValueError(f"Unsupported agent: {agent}")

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
        output_text = parsed_text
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
    total_tokens = tokens_in + tokens_out

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO agent_runs
            (agent, role, prompt_summary, status, tokens_in, tokens_out, duration_ms, output_summary, conversation_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                utc_now(),
            ),
        )
        conn.execute(
            "UPDATE agent_configs SET tokens_used_today = tokens_used_today + ? WHERE agent = ?",
            (total_tokens, agent),
        )
        run_id = cur.lastrowid

    return {
        "run_id": run_id,
        "agent": agent,
        "role": role,
        "status": status,
        "output": output_text,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "duration_ms": duration_ms,
        "conversation_id": conv_id,
    }
