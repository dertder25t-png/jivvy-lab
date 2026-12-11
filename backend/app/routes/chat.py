from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from .. import config as _cfg
from ..db import db_session, utc_now
from ..schemas import ChatCompactReq, ChatDelegateReq, ChatSendReq, ChatSteerReq
from ..services.cli_bridge import (
    build_builder_context,
    build_handoff_summary,
    classify_failure,
    compact_plan_for_builder,
    invoke_cli_agent,
)
from ..services.controller import build_state_header, check_and_compact_session, estimate_session_tokens
from ..services.git_history import get_commit_diff
from ..services.watchdog import evaluate_watchers, record_task_step

router = APIRouter()
log = logging.getLogger(__name__)

CHAT_JOBS: dict[str, dict[str, Any]] = {}
CHAT_JOBS_LOCK = threading.Lock()
PENDING_MANUAL_WATCHERS: list[tuple[dict[str, Any], str]] = []
PENDING_WATCHERS_LOCK = threading.Lock()


def _get_session_conversation_id(session_id: str, agent: str) -> str | None:
    """Return the latest CLI conversation_id for (session_id, agent) so follow-ups resume seamlessly."""
    with db_session() as conn:
        rows = conn.execute(
            "SELECT plan_json FROM chat_messages WHERE session_id = ? AND sender = ? ORDER BY id DESC LIMIT 10",
            (session_id, agent),
        ).fetchall()
    for r in rows:
        try:
            meta = json.loads(r["plan_json"] or "{}")
            if meta.get("context_rotated"):
                return None  # context nearly full: the next turn must start a fresh, seeded conversation
            cid = str(meta.get("conversation_id") or "").strip()
            if cid:
                return cid
        except Exception:
            continue
    return None


def _compacted_summary_snippet(row: Any) -> str:
    """A compaction summary replaces deleted history, so keep its findings intact (ahead of the state header)."""
    if row["sender"] != "system":
        return ""
    try:
        meta = json.loads(row["plan_json"] or "{}")
    except Exception:
        return ""
    if not isinstance(meta, dict) or not meta.get("compacted"):
        return ""
    findings = " ".join(str(b) for b in (meta.get("decisions_and_findings") or []))
    content = (row["content"] or "").strip().replace("\n", " ")
    return f"COMPACTED SUMMARY decisions_and_findings: {findings} | state: {content}"[:1500]


def _build_chat_history_block(session_id: str, limit: int = 8) -> str:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT sender, content, plan_json FROM chat_messages WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, limit),
        ).fetchall()
    if not rows:
        return ""
    lines: list[str] = []
    total = 0
    for r in reversed(rows):
        snippet = _compacted_summary_snippet(r) or (r["content"] or "").strip().replace("\n", " ")[:450]
        entry = f"- [{r['sender']}]: {snippet}"
        if total + len(entry) > 3500:
            break
        lines.append(entry)
        total += len(entry)
    return "RECENT_CHAT_HISTORY:\n" + "\n".join(lines) if lines else ""


WORKFLOW_PRESET_CONFIG: dict[str, tuple[str, str]] = {
    "chat": ("Lead Researcher", ""),
    "research": (
        "Lead Researcher",
        "Investigate the research question thoroughly using available lab state and codebase evidence. Summarize findings clearly with tables or citations where helpful.\n\n",
    ),
    "build": (
        "Implementation Engineer",
        "Produce a concise, actionable implementation plan for the following request. Include target files, exact changes, and verification steps.\n\n",
    ),
    "experiment": (
        "Experiment Designer",
        "Design a rigorous, reproducible experiment plan with hypothesis, parameters, metrics, and resource/VRAM considerations.\n\n",
    ),
    "debate": (
        "Multi-Agent Critic",
        "Analyze the proposal critically: present strongest arguments for, strongest counter-arguments/risks, and a concrete recommendation for handoff.\n\n",
    ),
    "autonomous": (
        "Autonomous Research Coordinator",
        "Break down the objective into sequential milestones, identify what can run safely now vs what requires human approval, and propose the execution plan.\n\n",
    ),
    "audit": (
        "Implementation & Integrity Auditor",
        "Audit the target code, recent changes, or experiment results for correctness, research integrity, regressions, and edge cases.\n\n",
    ),
}


def _prepare_chat_prompt(req: ChatSendReq, history_block: str) -> tuple[str, str, str, str]:
    preset = (req.workflow_preset or "").lower().strip()
    if preset in WORKFLOW_PRESET_CONFIG:
        role, prefix = WORKFLOW_PRESET_CONFIG[preset]
    else:
        role = "Strict Experiment Planner" if req.request_plan else "Lead Researcher"
        prefix = (
            "Produce a concise, actionable implementation plan for the following research request. "
            "Include target files, exact changes, and verification steps.\n\n"
            if req.request_plan
            else ""
        )

    prompt = req.content
    if req.attachments:
        att_blocks: list[str] = []
        for att in req.attachments[:5]:
            name = str(att.get("name") or "attachment")[:120]
            body = str(att.get("content") or "")[:6000]
            if body:
                att_blocks.append(f"[Attachment: {name}]\n```\n{body}\n```")
        if att_blocks:
            prompt = f"{prompt}\n\n" + "\n\n".join(att_blocks)

    if history_block:
        prompt = f"{history_block}\n\nUSER MESSAGE:\n{prompt}"
    if prefix:
        prompt = f"{prefix}{prompt}"

    target_agent = req.agent if req.agent in ("agy", "claude", "gemini") else "agy"
    builder_agent = (
        req.builder_agent
        if req.builder_agent in ("agy", "claude", "gemini")
        else ("claude" if target_agent != "claude" else "agy")
    )
    return role, prompt, target_agent, builder_agent


def _summarize_job_action(evt: dict[str, Any]) -> str | None:
    etype = evt.get("type")
    if etype == "phase" and evt.get("text"):
        return str(evt["text"])[:120]
    if etype == "tool_use":
        name = str(evt.get("name") or "tool")
        detail = str(evt.get("detail") or "")
        return f"Tool: {name}" + (f" ({detail[:60]})" if detail else "")
    if etype == "tool_result":
        return f"Result: {evt.get('name') or 'tool'}"
    if etype == "thinking":
        return "Thinking..."
    if etype == "text_delta":
        return "Writing response..."
    if etype == "error" and evt.get("text"):
        return f"Error: {str(evt['text'])[:80]}"
    return None


def _push_job_event(job_id: str, evt: dict[str, Any]) -> None:
    now = time.monotonic()
    with CHAT_JOBS_LOCK:
        job = CHAT_JOBS.get(job_id)
        if not job:
            return
        if evt.get("type") != "heartbeat":
            job["last_activity_at"] = now
        if evt.get("conversation_id") and not job.get("conversation_id"):
            job["conversation_id"] = str(evt["conversation_id"])
        summary = _summarize_job_action(evt)
        if summary:
            job["last_action"] = summary
        dropped = int(job.get("events_dropped") or 0)
        job["events"].append({"seq": dropped + len(job["events"]), "ts": round(now - job["started_at"], 2), **evt})
        cap = max(100, int(_cfg.CHAT_JOB_MAX_EVENTS))
        if len(job["events"]) > cap:
            # Drop the oldest tenth; `events_dropped` keeps absolute seq numbers stable for stream readers.
            cut = max(1, cap // 10)
            del job["events"][:cut]
            job["events_dropped"] = dropped + cut


def _prune_finished_jobs() -> None:
    """Forget long-finished jobs so CHAT_JOBS (and their event logs) cannot grow without bound."""
    cutoff = time.monotonic() - _cfg.CHAT_JOB_RETENTION_S
    with CHAT_JOBS_LOCK:
        stale = [
            jid for jid, j in CHAT_JOBS.items()
            if j.get("status") != "running" and float(j.get("last_activity_at") or j.get("started_at") or 0) < cutoff
        ]
        for jid in stale:
            CHAT_JOBS.pop(jid, None)


def _job_text_tail(job_id: str, limit: int = 3000) -> str:
    with CHAT_JOBS_LOCK:
        job = CHAT_JOBS.get(job_id)
        events = list(job["events"][-400:]) if job else []
    return "".join(str(e.get("text") or "") for e in events if e.get("type") == "text_delta")[-limit:]


def _insert_chat_message(session_id: str, sender: str, content: str, meta: dict[str, Any], plan_status: str = "none") -> dict[str, Any]:
    """Insert a chat row, retrying on transient DB errors; falls back to an unsaved row so a job can always finish."""
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            with db_session() as conn:
                cur = conn.execute(
                    """
                    INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (session_id, sender, content, json.dumps(meta, default=str), plan_status, utc_now()),
                )
                return dict(conn.execute("SELECT * FROM chat_messages WHERE id = ?", (cur.lastrowid,)).fetchone())
        except Exception as exc:
            last_exc = exc
            time.sleep(0.5 * (attempt + 1))
    log.error("chat message insert failed: %s", last_exc)
    return {
        "id": 0, "session_id": session_id, "sender": sender, "content": content,
        "plan_json": json.dumps({**meta, "unsaved": True}, default=str), "plan_status": plan_status, "created_at": utc_now(),
    }


def _rotation_pending(session_id: str, conversation_id: str | None) -> bool:
    """True when the newest agent reply flagged its conversation as too large to keep resuming."""
    try:
        with db_session() as conn:
            rows = conn.execute(
                "SELECT plan_json FROM chat_messages WHERE session_id = ? AND sender != 'user' ORDER BY id DESC LIMIT 5",
                (session_id,),
            ).fetchall()
        for r in rows:
            meta = json.loads(r["plan_json"] or "{}")
            cid = str(meta.get("conversation_id") or "").strip()
            if not cid and not meta.get("context_rotated"):
                continue
            return bool(meta.get("context_rotated")) and (not conversation_id or conversation_id == cid)
    except Exception:
        pass
    return False


def _guarded_worker(job_id: str, session_id: str, agent: str, body: Any) -> Any:
    """Wrap a job thread so an unexpected exception still finishes the job instead of leaving it 'running' forever."""

    def run() -> None:
        try:
            body()
        except BaseException as exc:  # noqa: BLE001
            log.exception("chat job %s crashed", job_id)
            msg = _insert_chat_message(
                session_id, agent, f"[{agent.upper()} chat job crashed: {exc}. Send a follow-up to resume.]",
                {"run_status": "error", "job_crash": True},
            )
            with CHAT_JOBS_LOCK:
                if job_id in CHAT_JOBS:
                    CHAT_JOBS[job_id]["status"] = "done"
                    CHAT_JOBS[job_id]["message"] = msg
                    CHAT_JOBS[job_id]["error"] = str(exc)
            _push_job_event(job_id, {"type": "error", "text": f"Job crashed: {exc}"})
            _push_job_event(job_id, {"type": "done", "status": "done", "message": msg})

    return run


_RETRYABLE_KINDS = ("stall", "timeout", "transient", "crash")
_RETRY_LABELS = {"stall": "stall", "timeout": "timeout", "transient": "transient API error", "crash": "CLI crash"}


def _retry_delay(retries: int) -> float:
    seq = _cfg.CHAT_RETRY_BACKOFF_S or (30,)
    return float(seq[min(retries, len(seq) - 1)])


def _run_turn_with_recovery(
    *,
    job_id: str,
    session_id: str,
    agent: str,
    role: str,
    prompt: str,
    conv: str,
    include_context: bool,
    permission_mode: str | None,
    model: str | None,
    on_event: Any,
    cancel_evt: threading.Event,
) -> tuple[dict[str, Any], str, list[dict[str, Any]]]:
    """Run one chat turn, auto-resuming on stall/crash/transient errors and rotating the conversation on context overflow.

    Returns (result, conversation_id, recovery_notes). Cancelled runs are never retried.
    """
    from .. import main as _main

    cur_prompt, cur_conv, ctx = prompt, conv, include_context
    retries = rotations = session_resets = 0
    notes: list[dict[str, Any]] = []
    while True:
        try:
            res = _main.invoke_cli_agent_stream(
                agent, role, cur_prompt,
                include_context=ctx, permission_mode=permission_mode, model_override=model,
                on_event=on_event, cancel_event=cancel_evt, conversation_id=cur_conv or None,
                session_id=session_id,
            )
        except Exception as exc:
            res = {"status": "error", "output": str(exc), "error_text": str(exc), "exception": True, "run_id": 0, "conversation_id": cur_conv}
        if res.get("conversation_id"):
            cur_conv = str(res["conversation_id"])
        if cancel_evt.is_set() or res.get("status") in ("success", "cancelled"):
            return res, cur_conv, notes
        kind = classify_failure(res)

        if kind == "context_overflow" and rotations < _cfg.CHAT_MAX_ROTATIONS_PER_TURN:
            rotations += 1
            text = "[auto-rotated: context limit reached] Starting a fresh conversation with a handoff summary."
            _push_job_event(job_id, {"type": "phase", "agent": agent, "text": text})
            _push_job_event(job_id, {"type": "auto_rotate", "reason": "context_overflow", "text": text})
            notes.append({"kind": "rotate", "reason": "context_overflow"})
            cur_prompt = build_handoff_summary(session_id, _job_text_tail(job_id)) + "\n\nContinue where you left off."
            cur_conv, ctx = "", True
            continue

        if kind == "session_lost" and cur_conv and session_resets < 1:
            session_resets += 1
            _push_job_event(job_id, {"type": "log", "text": "Previous CLI session expired; starting fresh context..."})
            cur_prompt = f"{build_handoff_summary(session_id, _job_text_tail(job_id), 'session expired')}\n\nUSER MESSAGE:\n{cur_prompt}"
            cur_conv, ctx = "", True
            continue

        if kind in _RETRYABLE_KINDS and retries < max(0, int(_cfg.CHAT_AUTO_RETRY_MAX)):
            delay = _retry_delay(retries)
            label = _RETRY_LABELS[kind]
            if kind == "crash":
                label += f" (exit {res.get('exit_code')})"
            retries += 1
            maxr = int(_cfg.CHAT_AUTO_RETRY_MAX)
            text = f"[auto-resumed after {label}] retry {retries}/{maxr} in {int(delay)}s"
            _push_job_event(job_id, {"type": "phase", "agent": agent, "text": text})
            _push_job_event(job_id, {
                "type": "auto_retry", "attempt": retries, "max": maxr, "reason": kind, "delay_s": delay, "text": text,
            })
            notes.append({"kind": "retry", "reason": kind, "attempt": retries, "delay_s": delay})
            if cancel_evt.wait(delay):
                res = {**res, "status": "cancelled", "output": f"{res.get('output') or ''}\n\n[auto-retry cancelled by user]".strip()}
                return res, cur_conv, notes
            if cur_conv:
                cur_prompt = f"[auto-resumed after {label}] Continue where you left off."
            continue
        return res, cur_conv, notes


def _on_watcher_triggered(watcher: dict[str, Any], reason: str) -> bool:
    from .. import main as _main

    session_id = str(watcher.get("session_id") or "default")
    agent = str(watcher.get("agent") or "agy")
    with CHAT_JOBS_LOCK:
        already_running = any(j["status"] == "running" and j["session_id"] == session_id for j in CHAT_JOBS.values())
    if already_running:
        wid = watcher.get("id")
        with PENDING_WATCHERS_LOCK:
            already_queued = any(w.get("id") == wid for w, _ in PENDING_MANUAL_WATCHERS)
            if not already_queued:
                PENDING_MANUAL_WATCHERS.append((watcher, reason))
        return False
    try:
        from ..services import budgets as _bg

        chk = _bg.check("agent_turn", 1)
        if not chk["allowed"]:
            from ..services.watchdog import record_watchdog_event as _rwe

            _rwe("warn", "agent_budget_exhausted",
                 f"Autonomous agent turns used {chk['used']:g}/{chk['cap']:g} today; skipped trigger '{watcher.get('name')}'",
                 "skipped", dedupe_window_s=3600)
            try:
                from ..services.notify import push as _push

                _push("Agent budget reached", "Autonomous AI turns hit today's limit; further automatic runs are paused until tomorrow.",
                      dedupe_key="agent-budget-" + time.strftime("%Y%m%d"), dedupe_s=86400)
            except Exception:
                pass
            return False
    except Exception:
        pass
    trigger_prompt = f"[WATCHER: {watcher.get('name')}]\n{reason}\n\nINSTRUCTION:\n{watcher.get('prompt')}"
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
            VALUES (?, 'user', ?, ?, 'none', ?)
            """,
            (
                session_id,
                f"[Watcher · {watcher.get('name')}] {reason[:300]}",
                json.dumps({"watcher_id": watcher.get("id"), "watcher_name": watcher.get("name")}),
                utc_now(),
            ),
        )
    conv_id = _get_session_conversation_id(session_id, agent)
    _main._launch_chat_stream_job(
        session_id=session_id,
        target_agent=agent,
        builder_agent="claude" if agent != "claude" else "agy",
        role=f"Watcher ({watcher.get('name')})",
        prompt=trigger_prompt,
        model=None,
        builder_model=None,
        permission_mode=str(watcher.get("permission_mode") or "auto"),
        include_context=True,
        request_plan=False,
        workflow_preset="chat",
        conversation_id=conv_id,
    )
    try:
        from ..services import budgets as _bg

        _bg.record("agent_turn", 1, f"watcher: {watcher.get('name')} - {reason[:120]}", str(watcher.get("id") or ""))
    except Exception:
        pass
    wid = str(watcher.get("id") or "")
    if wid.startswith("exp-auto-") and wid[9:].isdigit():
        with db_session() as conn:
            conn.execute("UPDATE experiments SET notify_state = 'sent' WHERE id = ?", (int(wid[9:]),))
    return True


def _drain_pending_watchers_for_session(session_id: str) -> None:
    """Retry any queued manual or deferred automatic watcher alerts once a chat job finishes."""
    while True:
        next_item: tuple[dict[str, Any], str] | None = None
        with PENDING_WATCHERS_LOCK:
            for idx, (w, _reason) in enumerate(PENDING_MANUAL_WATCHERS):
                if str(w.get("session_id") or "default") == session_id:
                    next_item = PENDING_MANUAL_WATCHERS.pop(idx)
                    break
        if next_item is None:
            break
        w, reason = next_item
        if not _on_watcher_triggered(w, reason):
            with PENDING_WATCHERS_LOCK:
                PENDING_MANUAL_WATCHERS.insert(0, (w, reason))
            return
        return
    evaluate_watchers(on_trigger=_on_watcher_triggered)


def _launch_chat_stream_job(
    *,
    session_id: str,
    target_agent: str,
    builder_agent: str,
    role: str,
    prompt: str,
    model: str | None,
    builder_model: str | None,
    permission_mode: str | None,
    include_context: bool,
    request_plan: bool,
    workflow_preset: str,
    conversation_id: str | None = None,
) -> str:
    from .. import main as _main

    _prune_finished_jobs()
    job_id = uuid.uuid4().hex[:12]
    cancel_evt = threading.Event()
    now = time.monotonic()
    with CHAT_JOBS_LOCK:
        CHAT_JOBS[job_id] = {
            "job_id": job_id,
            "session_id": session_id,
            "agent": target_agent,
            "builder_agent": builder_agent,
            "model": model or "",
            "builder_model": builder_model or "",
            "permission_mode": permission_mode or "",
            "workflow_preset": workflow_preset or "chat",
            "request_plan": bool(request_plan),
            "role": role,
            "status": "running",
            "started_at": now,
            "last_activity_at": now,
            "last_action": f"Starting {target_agent.upper()}...",
            "conversation_id": conversation_id or "",
            "queued_messages": [],
            "events": [],
            "cancel_event": cancel_evt,
            "message": None,
            "error": None,
        }

    def worker() -> None:
        current_prompt = prompt
        if include_context and "STATE_HEADER:" not in current_prompt:
            header = build_state_header()
            if header:
                current_prompt = f"{header}\n\n{current_prompt}"
        current_conv = conversation_id or ""
        if include_context and _rotation_pending(session_id, current_conv):
            current_conv = ""
            current_prompt = f"{build_handoff_summary(session_id, reason='context nearly full')}\n\n{current_prompt}"
            _push_job_event(job_id, {"type": "phase", "agent": target_agent, "text": "[auto-rotated: context nearly full] fresh conversation with handoff summary"})
        current_role = role
        is_first = True
        pivot_injected = False

        def _handle_stream_event(evt: dict[str, Any]) -> None:
            nonlocal pivot_injected
            _push_job_event(job_id, evt)
            if evt.get("type") == "tool_use" and not pivot_injected:
                try:
                    loop_res = record_task_step(
                        session_id,
                        command=str(evt.get("detail") or ""),
                        tool_name=str(evt.get("name") or ""),
                        success=True,
                    )
                except Exception:
                    log.exception("record_task_step failed")
                    return
                if loop_res.get("interrupt"):
                    pivot_injected = True
                    _push_job_event(job_id, {"type": "log", "text": loop_res["message"]})
                    cancel_evt.set()

        while True:
            _push_job_event(job_id, {
                "type": "phase",
                "agent": target_agent,
                "model": model or "default",
                "text": (
                    f"Starting {target_agent.upper()} ({current_role})..."
                    if is_first
                    else f"Follow-up to {target_agent.upper()}..."
                ),
            })
            meta: dict[str, Any] = {
                "builder_agent": builder_agent,
                "planner_agent": target_agent,
                "model": model or "",
                "builder_model": builder_model or "",
                "role": current_role,
                "workflow_preset": workflow_preset,
            }
            res_status = "error"
            rotate_next = False
            try:
                res, current_conv, notes = _run_turn_with_recovery(
                    job_id=job_id,
                    session_id=session_id,
                    agent=target_agent,
                    role=current_role,
                    prompt=current_prompt,
                    conv=current_conv,
                    include_context=include_context,
                    permission_mode=permission_mode,
                    model=model,
                    on_event=_handle_stream_event,
                    cancel_evt=cancel_evt,
                )
                res_status = res["status"]
                if res.get("exception"):
                    reply_text = f"[{target_agent.upper()} CLI unavailable/blocked: {res.get('output')}]"
                    plan_status = "none"
                    _push_job_event(job_id, {"type": "error", "text": str(res.get("output"))})
                else:
                    reply_text = res["output"]
                    plan_status = "proposed" if request_plan and res_status == "success" else "none"
                ctx_tokens = int(res.get("context_tokens") or 0)
                meta.update({
                    "source_run_id": res.get("run_id", 0),
                    "model": res.get("model", ""),
                    "duration_ms": res.get("duration_ms", 0),
                    "tokens_in": res.get("tokens_in", 0),
                    "tokens_out": res.get("tokens_out", 0),
                    "trace": res.get("trace", []),
                    "run_status": res_status,
                    "conversation_id": current_conv,
                })
                if notes:
                    meta["recovery"] = notes[-10:]
                limit_tokens = int(_cfg.CHAT_CONTEXT_ROTATE_TOKENS)
                if limit_tokens > 0 and res_status == "success" and ctx_tokens > limit_tokens:
                    rotate_next = True
                    meta["context_rotated"] = True
                    meta["context_tokens"] = ctx_tokens
                    _push_job_event(job_id, {
                        "type": "phase", "agent": target_agent,
                        "text": f"[auto-rotated: context at {ctx_tokens} tokens] next turn starts a fresh conversation with a handoff summary",
                    })
                if plan_status == "proposed":
                    meta["plan_text"] = reply_text
            except Exception as exc:
                reply_text = f"[{target_agent.upper()} CLI unavailable/blocked: {exc}]"
                plan_status = "none"
                _push_job_event(job_id, {"type": "error", "text": str(exc)})

            msg_row = _insert_chat_message(session_id, target_agent, reply_text, meta, plan_status)

            next_msg: str | None = None
            if not cancel_evt.is_set():
                with CHAT_JOBS_LOCK:
                    j = CHAT_JOBS.get(job_id)
                    if j and j["queued_messages"]:
                        next_msg = str(j["queued_messages"].pop(0))
                        j["conversation_id"] = current_conv
            if next_msg:
                _insert_chat_message(session_id, "user", next_msg, {"direct_agent": target_agent})
                if rotate_next:
                    current_conv = ""
                    current_prompt = f"{build_handoff_summary(session_id, reply_text)}\n\nDirect follow-up from user:\n{next_msg}"
                else:
                    current_prompt = (
                        next_msg
                        if current_conv
                        else f"Previous response:\n{reply_text[:1500]}\n\nDirect follow-up from user:\n{next_msg}"
                    )
                is_first = False
                continue

            final_job_status = "cancelled" if res_status == "cancelled" or cancel_evt.is_set() else "done"
            with CHAT_JOBS_LOCK:
                if job_id in CHAT_JOBS:
                    CHAT_JOBS[job_id]["status"] = final_job_status
                    CHAT_JOBS[job_id]["message"] = msg_row
                    CHAT_JOBS[job_id]["conversation_id"] = current_conv
            _push_job_event(job_id, {"type": "done", "status": final_job_status, "message": msg_row})
            if final_job_status != "cancelled":
                _drain_pending_watchers_for_session(session_id)
            break

    threading.Thread(target=_guarded_worker(job_id, session_id, target_agent, worker), daemon=True).start()
    return job_id


@router.get("/api/chat/sessions")
def list_chat_sessions() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT
                s.session_id,
                COUNT(*) AS message_count,
                MAX(s.created_at) AS last_at,
                (
                    SELECT content FROM chat_messages u
                    WHERE u.session_id = s.session_id AND u.sender = 'user'
                    ORDER BY u.id ASC LIMIT 1
                ) AS first_user_message,
                (
                    SELECT sender FROM chat_messages l
                    WHERE l.session_id = s.session_id
                    ORDER BY l.id DESC LIMIT 1
                ) AS last_sender
            FROM chat_messages s
            GROUP BY s.session_id
            ORDER BY last_at DESC
            """
        ).fetchall()
    result: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        raw_preview = (item.pop("first_user_message", None) or "").strip().replace("\n", " ")
        item["preview"] = raw_preview[:80]
        result.append(item)
    return result


@router.get("/api/chat")
def list_chat(session_id: str = "default") -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT * FROM (
                SELECT * FROM chat_messages WHERE session_id = ? ORDER BY id DESC LIMIT 200
            ) ORDER BY id ASC
            """,
            (session_id,),
        ).fetchall()
    return [dict(r) for r in rows]


@router.delete("/api/chat")
def clear_chat(session_id: str = "default") -> dict[str, Any]:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM chat_messages WHERE session_id = ?", (session_id,))
    return {"cleared": cur.rowcount, "session_id": session_id}


@router.get("/api/chat/context-budget")
def get_chat_context_budget(session_id: str = "default", token_limit: int = 16000) -> dict[str, Any]:
    est = estimate_session_tokens(session_id)
    limit = max(1, int(token_limit))
    return {
        "session_id": session_id,
        "estimated_tokens": est,
        "token_limit": limit,
        "pct_used": min(100.0, round((est / limit) * 100.0, 1)),
    }


@router.post("/api/chat/compact")
def compact_chat_session(req: ChatCompactReq) -> dict[str, Any]:
    return check_and_compact_session(req.session_id, token_limit=req.token_limit, force=req.force)


@router.post("/api/chat/send")
def send_chat(req: ChatSendReq) -> dict[str, Any]:
    history_block = _build_chat_history_block(req.session_id) if req.include_history else ""
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
            VALUES (?, 'user', ?, '{}', 'none', ?)
            """,
            (req.session_id, req.content, utc_now()),
        )

    role, prompt, target_agent, builder_agent = _prepare_chat_prompt(req, history_block)
    conv_id = None if req.reset_conversation else (
        req.conversation_id or (_get_session_conversation_id(req.session_id, target_agent) if req.include_history else None)
    )
    if conv_id and history_block:
        # Resumed CLI conversation already holds this history; don't resend it.
        role, prompt, target_agent, builder_agent = _prepare_chat_prompt(req, "")
    meta: dict[str, Any] = {
        "builder_agent": builder_agent,
        "planner_agent": target_agent,
        "model": req.model or "",
        "builder_model": req.builder_model or "",
    }
    try:
        res = invoke_cli_agent(
            target_agent,
            role,
            prompt,
            include_context=req.include_context,
            permission_mode=req.permission_mode,
            model_override=req.model,
            conversation_id=conv_id,
        )
        reply_text = res["output"]
        plan_status = "proposed" if req.request_plan and res["status"] == "success" else "none"
        meta.update({
            "source_run_id": res["run_id"],
            "model": res.get("model", ""),
            "duration_ms": res.get("duration_ms", 0),
            "tokens_in": res.get("tokens_in", 0),
            "tokens_out": res.get("tokens_out", 0),
            "conversation_id": res.get("conversation_id") or conv_id or "",
        })
        if plan_status == "proposed":
            meta["plan_text"] = reply_text
    except Exception as exc:
        reply_text = f"[{target_agent.upper()} CLI unavailable/blocked: {exc}]"
        plan_status = "none"

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (req.session_id, target_agent, reply_text, json.dumps(meta), plan_status, utc_now()),
        )
        msg_row = conn.execute("SELECT * FROM chat_messages WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(msg_row)


@router.post("/api/chat/send-async")
def send_chat_async(req: ChatSendReq) -> dict[str, Any]:
    from .. import main as _main

    compacted_reset = False
    if req.include_history:
        compact_res = check_and_compact_session(req.session_id)
        compacted_reset = bool(compact_res.get("compacted"))
    history_block = _build_chat_history_block(req.session_id) if req.include_history else ""
    user_meta = {
        "workflow_preset": req.workflow_preset or "",
        "attachments": [
            {"name": str(a.get("name") or "file")[:120], "size": len(str(a.get("content") or ""))}
            for a in (req.attachments or [])[:5]
        ],
    }
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
            VALUES (?, 'user', ?, ?, 'none', ?)
            """,
            (req.session_id, req.content, json.dumps(user_meta), utc_now()),
        )
        user_msg = dict(conn.execute("SELECT * FROM chat_messages WHERE id = ?", (cur.lastrowid,)).fetchone())

    role, prompt, target_agent, builder_agent = _prepare_chat_prompt(req, history_block)
    conv_id = None if (req.reset_conversation or compacted_reset) else (
        req.conversation_id or (_get_session_conversation_id(req.session_id, target_agent) if req.include_history else None)
    )
    if conv_id and history_block:
        # Resumed CLI conversation already holds this history; don't resend it.
        role, prompt, target_agent, builder_agent = _prepare_chat_prompt(req, "")
    job_id = _main._launch_chat_stream_job(
        session_id=req.session_id,
        target_agent=target_agent,
        builder_agent=builder_agent,
        role=role,
        prompt=prompt,
        model=req.model,
        builder_model=req.builder_model,
        permission_mode=req.permission_mode,
        include_context=req.include_context,
        request_plan=req.request_plan,
        workflow_preset=req.workflow_preset or "",
        conversation_id=conv_id,
    )
    return {"job_id": job_id, "user_message": user_msg}


@router.post("/api/chat/delegate-async/{msg_id}")
def delegate_plan_async(msg_id: int, req: ChatDelegateReq | None = None) -> dict[str, Any]:
    """Approve proposed plan and stream builder + auditor execution asynchronously."""
    from .. import main as _main

    with db_session() as conn:
        row = conn.execute("SELECT * FROM chat_messages WHERE id = ?", (msg_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Message not found")
        msg = dict(row)
        conn.execute("UPDATE chat_messages SET plan_status = 'delegated' WHERE id = ?", (msg_id,))

    try:
        pmeta = json.loads(msg.get("plan_json") or "{}")
    except Exception:
        pmeta = {}
    planner_agent = pmeta.get("planner_agent") or msg.get("sender") or "agy"
    builder_agent = pmeta.get("builder_agent") or ("agy" if planner_agent == "claude" else "claude")
    builder_model = (req.builder_model if req and req.builder_model is not None else pmeta.get("builder_model")) or None
    planner_model = (req.planner_model if req and req.planner_model is not None else pmeta.get("model")) or None
    audit_mode = (req.audit_mode if req else "smart") or "smart"
    effort = req.effort if req else None

    FAST_AUDITOR_MODELS: dict[str, str] = {
        "claude": "haiku",
        "agy": "gemini-4-hydrogen-low",
        "gemini": "gemini-2.5-flash",
    }

    job_id = uuid.uuid4().hex[:12]
    cancel_evt = threading.Event()
    now = time.monotonic()
    with CHAT_JOBS_LOCK:
        CHAT_JOBS[job_id] = {
            "job_id": job_id,
            "session_id": msg["session_id"],
            "agent": builder_agent,
            "builder_agent": builder_agent,
            "model": builder_model or "",
            "builder_model": builder_model or "",
            "permission_mode": "acceptEdits",
            "role": "Implementation Engineer",
            "status": "running",
            "started_at": now,
            "last_activity_at": now,
            "last_action": f"Building plan with {builder_agent.upper()}...",
            "conversation_id": "",
            "queued_messages": [],
            "events": [],
            "cancel_event": cancel_evt,
            "message": None,
            "error": None,
        }

    def worker() -> None:
        compact_plan = compact_plan_for_builder(msg["content"])
        builder_ctx = build_builder_context(msg["content"])
        plan_prompt = f"{builder_ctx}\n\nAPPROVED_PLAN:\n{compact_plan}\n\nImplement the approved plan faithfully and minimally."
        _push_job_event(job_id, {
            "type": "phase",
            "agent": builder_agent,
            "model": builder_model or "default",
            "text": f"Phase 1/2: {builder_agent.upper()} building plan...",
        })
        build_meta: dict[str, Any] = {"role": "Implementation Engineer"}
        try:
            build_res = _main.invoke_cli_agent_stream(
                builder_agent,
                "Implementation Engineer",
                plan_prompt,
                include_context=False,
                permission_mode="acceptEdits",
                model_override=builder_model,
                on_event=lambda e: _push_job_event(job_id, e),
                cancel_event=cancel_evt,
                effort=effort,
            )
            build_out = build_res["output"]
            final_status = "implemented" if build_res["status"] == "success" else "proposed"
            build_meta.update({
                "model": build_res.get("model", ""),
                "duration_ms": build_res.get("duration_ms", 0),
                "tokens_in": build_res.get("tokens_in", 0),
                "tokens_out": build_res.get("tokens_out", 0),
                "cache_read_tokens": build_res.get("cache_read_tokens", 0),
                "cache_creation_tokens": build_res.get("cache_creation_tokens", 0),
                "trace": build_res.get("trace", []),
            })
        except Exception as exc:
            build_out = f"[{builder_agent.upper()} CLI unavailable/blocked: {exc}]"
            final_status = "proposed"
            _push_job_event(job_id, {"type": "error", "text": str(exc)})

        with db_session() as conn:
            conn.execute("UPDATE chat_messages SET plan_status = ? WHERE id = ?", (final_status, msg_id))
            conn.execute(
                """
                INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
                VALUES (?, ?, ?, ?, 'none', ?)
                """,
                (msg["session_id"], builder_agent, build_out, json.dumps(build_meta), utc_now()),
            )

        if final_status == "implemented" and not cancel_evt.is_set():
            work_diff = _main.get_working_diff(max_chars=3500)
            has_changes = bool(work_diff["patch"] or work_diff["status"])
            if audit_mode == "skip" or (audit_mode == "smart" and not has_changes):
                reason = "skipped by policy" if audit_mode == "skip" else "no uncommitted working-tree diff"
                _push_job_event(job_id, {
                    "type": "phase",
                    "agent": planner_agent,
                    "text": f"Phase 2/2: Deterministic check ({reason}) — 0 audit tokens.",
                })
                with db_session() as conn:
                    conn.execute("UPDATE chat_messages SET plan_status = 'audited' WHERE id = ?", (msg_id,))
            else:
                eff_audit_model = (
                    FAST_AUDITOR_MODELS.get(planner_agent, planner_model)
                    if audit_mode == "smart"
                    else planner_model
                )
                _push_job_event(job_id, {
                    "type": "phase",
                    "agent": planner_agent,
                    "model": eff_audit_model or "default",
                    "text": f"Phase 2/2: {planner_agent.upper()} auditing working diff...",
                })
                diff_text = work_diff["patch"] or work_diff["stat"] or get_commit_diff("HEAD")[:3500]
                try:
                    audit_res = _main.invoke_cli_agent_stream(
                        planner_agent,
                        "Implementation Auditor",
                        f"Audit this implementation summary and working diff for bugs or regressions (be concise):\n\nBuilder ({builder_agent}) summary:\n{build_out[:900]}\n\nStatus:\n{work_diff['status']}\n\nDiff:\n{diff_text}",
                        include_context=False,
                        model_override=eff_audit_model,
                        on_event=lambda e: _push_job_event(job_id, e),
                        cancel_event=cancel_evt,
                        effort="low",
                    )
                    audit_out = audit_res["output"]
                    audit_meta = {
                        "role": "Implementation Auditor",
                        "model": audit_res.get("model", ""),
                        "duration_ms": audit_res.get("duration_ms", 0),
                        "tokens_in": audit_res.get("tokens_in", 0),
                        "tokens_out": audit_res.get("tokens_out", 0),
                        "cache_read_tokens": audit_res.get("cache_read_tokens", 0),
                        "trace": audit_res.get("trace", []),
                    }
                    with db_session() as conn:
                        conn.execute("UPDATE chat_messages SET plan_status = 'audited' WHERE id = ?", (msg_id,))
                        conn.execute(
                            """
                            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
                            VALUES (?, ?, ?, ?, 'none', ?)
                            """,
                            (msg["session_id"], planner_agent, f"[AUDIT]\n{audit_out}", json.dumps(audit_meta), utc_now()),
                        )
                except Exception as exc:
                    _push_job_event(job_id, {"type": "error", "text": f"Audit error: {exc}"})

        final_job_status = "cancelled" if cancel_evt.is_set() else "done"
        with CHAT_JOBS_LOCK:
            if job_id in CHAT_JOBS:
                CHAT_JOBS[job_id]["status"] = final_job_status
        _push_job_event(job_id, {"type": "done", "status": final_job_status})
        if final_job_status != "cancelled":
            _drain_pending_watchers_for_session(msg["session_id"])

    threading.Thread(
        target=_guarded_worker(job_id, str(msg["session_id"]), builder_agent, worker), daemon=True
    ).start()
    return {"job_id": job_id, "msg_id": msg_id}


@router.get("/api/chat/stream/{job_id}")
async def stream_chat_job(job_id: str) -> StreamingResponse:
    with CHAT_JOBS_LOCK:
        if job_id not in CHAT_JOBS:
            raise HTTPException(status_code=404, detail="Chat job not found")

    async def event_gen():
        idx = 0
        last_ping = time.monotonic()
        while True:
            with CHAT_JOBS_LOCK:
                job = CHAT_JOBS.get(job_id)
                if not job:
                    break
                dropped = int(job.get("events_dropped") or 0)
                events = job["events"][max(0, idx - dropped):]
                if idx < dropped:
                    idx = dropped  # events trimmed away while this client was behind
                status = job["status"]
            for evt in events:
                idx += 1
                yield f"data: {json.dumps(evt)}\n\n"
                last_ping = time.monotonic()
            if status != "running" and not events:
                break
            if time.monotonic() - last_ping > 5.0:
                yield "event: ping\ndata: {}\n\n"
                last_ping = time.monotonic()
            await asyncio.sleep(0.15)

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@router.get("/api/chat/jobs/active")
def list_active_chat_jobs(session_id: str | None = None) -> list[dict[str, Any]]:
    now = time.monotonic()
    with CHAT_JOBS_LOCK:
        out: list[dict[str, Any]] = []
        for j in CHAT_JOBS.values():
            if j["status"] != "running" or (session_id is not None and j["session_id"] != session_id):
                continue
            last_act = float(j.get("last_activity_at") or j["started_at"])
            idle_s = round(max(0.0, now - last_act), 1)
            out.append({
                "job_id": j["job_id"],
                "session_id": j["session_id"],
                "agent": j["agent"],
                "model": j["model"],
                "role": j["role"],
                "status": j["status"],
                "elapsed_s": round(now - j["started_at"], 1),
                "idle_s": idle_s,
                "stalled": idle_s >= 45.0,
                "last_action": j.get("last_action") or "Running...",
                "event_count": int(j.get("events_dropped") or 0) + len(j.get("events") or []),
                "conversation_id": j.get("conversation_id") or "",
                "queued_count": len(j.get("queued_messages") or []),
            })
        return out


@router.post("/api/chat/jobs/{job_id}/message")
def steer_chat_job(job_id: str, req: ChatSteerReq) -> dict[str, Any]:
    """Send a direct message to a running/recent agent job (interrupt & redirect, or queue follow-up)."""
    from .. import main as _main

    msg_text = req.message.strip()
    if not msg_text:
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    with CHAT_JOBS_LOCK:
        job = CHAT_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Chat job not found")
        is_running = job["status"] == "running"
        if is_running and req.mode == "followup":
            job.setdefault("queued_messages", []).append(msg_text)
            qlen = len(job["queued_messages"])
            agent_name = str(job["agent"])
        else:
            if is_running:
                job["cancel_event"].set()
            session_id = str(job["session_id"])
            agent_name = str(job["agent"])
            builder_agent = str(job.get("builder_agent") or "claude")
            model = str(job.get("model") or "") or None
            builder_model = str(job.get("builder_model") or "") or None
            perm = str(job.get("permission_mode") or "") or None
            wf_preset = str(job.get("workflow_preset") or "chat")
            req_plan = bool(job.get("request_plan", False))
            role = str(job.get("role") or "Direct Chat")
            conv_id = str(job.get("conversation_id") or "") or None
            recent_txt = "".join(
                str(e.get("text") or "")
                for e in job.get("events", [])
                if e.get("type") == "text_delta"
            )[-1000:]

    if is_running and req.mode != "followup":
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            with CHAT_JOBS_LOCK:
                j = CHAT_JOBS.get(job_id)
                if not j or j.get("status") != "running":
                    break
            time.sleep(0.05)

    if is_running and req.mode == "followup":
        _push_job_event(job_id, {
            "type": "phase",
            "agent": agent_name,
            "text": f"Queued direct follow-up ({qlen}): {msg_text[:80]}",
        })
        return {"job_id": job_id, "queued": True, "new_job_id": None}

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
            VALUES (?, 'user', ?, ?, 'none', ?)
            """,
            (session_id, msg_text, json.dumps({"direct_agent": agent_name, "steered_from_job": job_id}), utc_now()),
        )
        user_msg = dict(conn.execute("SELECT * FROM chat_messages WHERE id = ?", (cur.lastrowid,)).fetchone())

    steer_prompt = (
        msg_text
        if conv_id
        else (
            f"The user interrupted your previous run to send a direct message.\n"
            + (f"Partial output so far:\n{recent_txt}\n\n" if recent_txt else "")
            + f"Direct message from user:\n{msg_text}"
        )
    )
    new_job_id = _main._launch_chat_stream_job(
        session_id=session_id,
        target_agent=agent_name,
        builder_agent=builder_agent,
        role=role,
        prompt=steer_prompt,
        model=model,
        builder_model=builder_model,
        permission_mode=perm,
        include_context=True,
        request_plan=req_plan,
        workflow_preset=wf_preset,
        conversation_id=conv_id,
    )
    return {"job_id": job_id, "queued": False, "new_job_id": new_job_id, "user_message": user_msg}


@router.post("/api/chat/cancel/{job_id}")
def cancel_chat_job(job_id: str) -> dict[str, Any]:
    with CHAT_JOBS_LOCK:
        job = CHAT_JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Chat job not found")
        job["cancel_event"].set()
    return {"job_id": job_id, "cancelling": True}


@router.post("/api/chat/delegate/{msg_id}")
def delegate_plan_to_claude(msg_id: int) -> dict[str, Any]:
    """Approve proposed plan, delegate implementation to the configured builder agent, then audit."""
    with db_session() as conn:
        row = conn.execute("SELECT * FROM chat_messages WHERE id = ?", (msg_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Message not found")
        msg = dict(row)
        conn.execute("UPDATE chat_messages SET plan_status = 'delegated' WHERE id = ?", (msg_id,))

    try:
        pmeta = json.loads(msg.get("plan_json") or "{}")
    except Exception:
        pmeta = {}
    planner_agent = pmeta.get("planner_agent") or msg.get("sender") or "agy"
    builder_agent = pmeta.get("builder_agent") or ("agy" if planner_agent == "claude" else "claude")

    plan_prompt = f"Implement the following approved research plan faithfully and minimally:\n\n{msg['content']}"
    try:
        build_res = invoke_cli_agent(
            builder_agent,
            "Implementation Engineer",
            plan_prompt,
            include_context=True,
            permission_mode="acceptEdits",
        )
        build_out = build_res["output"]
        final_status = "implemented" if build_res["status"] == "success" else "proposed"
    except Exception as exc:
        build_out = f"[{builder_agent.upper()} CLI unavailable/blocked: {exc}]"
        final_status = "proposed"

    with db_session() as conn:
        conn.execute("UPDATE chat_messages SET plan_status = ? WHERE id = ?", (final_status, msg_id))
        conn.execute(
            """
            INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
            VALUES (?, ?, ?, '{}', 'none', ?)
            """,
            (msg["session_id"], builder_agent, build_out, utc_now()),
        )

    audit_out = ""
    if final_status == "implemented":
        diff = get_commit_diff("HEAD")[:3500]
        try:
            audit_res = invoke_cli_agent(
                planner_agent,
                "Implementation Auditor",
                f"Audit this implementation summary and recent diff for research integrity and bugs:\n\nBuilder ({builder_agent}) output:\n{build_out[:1200]}\n\nDiff:\n{diff}",
                include_context=False,
                model_override={"claude": "haiku", "agy": "gemini-4-hydrogen-low", "gemini": "gemini-2.5-flash"}.get(planner_agent),
            )
            audit_out = audit_res["output"]
            with db_session() as conn:
                conn.execute("UPDATE chat_messages SET plan_status = 'audited' WHERE id = ?", (msg_id,))
                conn.execute(
                    """
                    INSERT INTO chat_messages (session_id, sender, content, plan_json, plan_status, created_at)
                    VALUES (?, ?, ?, '{}', 'none', ?)
                    """,
                    (msg["session_id"], planner_agent, f"[AUDIT]\n{audit_out}", utc_now()),
                )
        except Exception:
            pass

    return {
        "msg_id": msg_id,
        "status": final_status,
        "builder_agent": builder_agent,
        "claude_output": build_out,
        "audit_output": audit_out,
    }


def recover_interrupted_chat_jobs() -> dict[str, int]:
    """Call once at startup. Chat jobs live in memory, so after a restart any turn that was mid-flight is gone.

    Recent sessions whose last message is an unanswered user message (and any rows stuck in a 'running'/'streaming'
    plan_status) get a clear "interrupted" reply, so the UI stops waiting and the user can just say "continue".
    Never raises.
    """
    from datetime import datetime, timedelta, timezone

    out = {"interrupted_sessions": 0, "fixed_rows": 0}
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=max(1, int(_cfg.CHAT_RECOVERY_WINDOW_H)))
        with db_session() as conn:
            stuck = conn.execute(
                "SELECT id, plan_json FROM chat_messages WHERE plan_status IN ('running', 'streaming')"
            ).fetchall()
            for r in stuck:
                try:
                    meta = json.loads(r["plan_json"] or "{}")
                except Exception:
                    meta = {}
                meta["interrupted"] = True
                conn.execute(
                    "UPDATE chat_messages SET plan_status = 'none', plan_json = ? WHERE id = ?", (json.dumps(meta), r["id"])
                )
                out["fixed_rows"] += 1
            conn.execute("UPDATE agent_runs SET status = 'interrupted' WHERE status IN ('running', 'streaming')")
            last_rows = conn.execute(
                """
                SELECT m.id, m.session_id, m.sender, m.content, m.created_at FROM chat_messages m
                JOIN (SELECT session_id, MAX(id) AS mid FROM chat_messages GROUP BY session_id) t ON m.id = t.mid
                WHERE m.sender = 'user'
                """
            ).fetchall()
        for row in last_rows:
            try:
                created = datetime.fromisoformat(str(row["created_at"]))
                if created.tzinfo is None:
                    created = created.replace(tzinfo=timezone.utc)
                if created < cutoff:
                    continue
            except Exception:
                continue
            sid = str(row["session_id"])
            with db_session() as conn:
                prev = conn.execute(
                    "SELECT sender, plan_json FROM chat_messages WHERE session_id = ? AND sender != 'user' ORDER BY id DESC LIMIT 10",
                    (sid,),
                ).fetchall()
            agent = str(prev[0]["sender"]) if prev else "agy"
            conv = ""
            for pr in prev:
                try:
                    pm = json.loads(pr["plan_json"] or "{}")
                except Exception:
                    continue
                if pm.get("context_rotated"):
                    break
                if pm.get("conversation_id"):
                    conv = str(pm["conversation_id"])
                    break
            _insert_chat_message(
                sid,
                agent,
                "[Interrupted: the Lab backend restarted while this reply was being written. "
                "Nothing was lost on disk, but this turn did not finish. Send \"continue\" to pick up where it left off.]",
                {"interrupted": True, "run_status": "interrupted", "conversation_id": conv},
            )
            out["interrupted_sessions"] += 1
    except Exception:
        log.exception("recover_interrupted_chat_jobs failed")
    return out
