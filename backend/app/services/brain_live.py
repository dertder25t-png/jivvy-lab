from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..db import db_session

MAX_TAIL_BYTES = 65_536

_THOUGHT_RE = re.compile(r"<thought>(.*?)</thought>", re.DOTALL | re.IGNORECASE)
_KV_METRIC_RE = re.compile(
    r"\b(loss|acc|accuracy|pass_rate|entropy|reward|tokens_per_sec|tok/s|latency_ms|epoch|step|task)\s*[:=]\s*([0-9]+(?:\.[0-9]+)?%?)",
    re.IGNORECASE,
)


def _safe_json(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def _tail_text(path_str: str, max_bytes: int = MAX_TAIL_BYTES) -> str:
    if not path_str:
        return ""
    p = Path(path_str)
    if not p.exists() or not p.is_file():
        return ""
    try:
        size = p.stat().st_size
        with p.open("rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
            data = f.read()
        return data.decode("utf-8", errors="replace")
    except Exception:
        return ""


def _elapsed_seconds(started_at: str | None, finished_at: str | None) -> float | None:
    if not started_at:
        return None
    try:
        t0 = datetime.fromisoformat(started_at)
        t1 = datetime.fromisoformat(finished_at) if finished_at else datetime.now(timezone.utc)
        return round(max(0.0, (t1 - t0).total_seconds()), 1)
    except Exception:
        return None


def parse_log_brain_events(log_text: str) -> dict[str, Any]:
    """Read-only parser that extracts thinking, decisions, and metrics from an experiment log."""
    events: list[dict[str, Any]] = []
    live_metrics: dict[str, Any] = {}

    # 1. Extract explicit <thought>...</thought> blocks (e.g. Gemma 4 thinking output)
    for m in _THOUGHT_RE.finditer(log_text):
        thought_body = m.group(1).strip()
        if thought_body:
            events.append({
                "kind": "thought",
                "label": "Model Thinking",
                "text": thought_body[:600],
            })

    # 2. Scan line-by-line for BRAIN_EVENT, METRICS_JSON, decisions, and metrics
    lines = log_text.splitlines()
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped:
            continue

        if stripped.startswith("BRAIN_EVENT:"):
            payload = _safe_json(stripped.removeprefix("BRAIN_EVENT:").strip(), None)
            if isinstance(payload, dict):
                events.append({
                    "kind": "decision",
                    "line": idx,
                    "label": payload.get("label") or payload.get("chosen_action") or "Decision",
                    "text": payload.get("narrative") or payload.get("reason") or json.dumps(payload),
                    "data": payload,
                })
            continue

        if stripped.startswith("METRICS_JSON:"):
            mdata = _safe_json(stripped.removeprefix("METRICS_JSON:").strip(), None)
            if isinstance(mdata, dict):
                live_metrics.update(mdata)
                events.append({
                    "kind": "metric",
                    "line": idx,
                    "label": "Final Metrics",
                    "text": ", ".join(f"{k}={v}" for k, v in mdata.items()),
                })
            continue

        # Parse inline key=value metrics
        kvs = _KV_METRIC_RE.findall(stripped)
        if kvs:
            for k, v in kvs:
                live_metrics[k.lower()] = v

        low = stripped.lower()
        if any(tok in low for tok in ("decision", "chosen", "action=", "tool_call", "retry", "inspect", "pass", "fail")):
            kind = "error" if ("error" in low or "traceback" in low or "fail" in low) else "decision"
            events.append({
                "kind": kind,
                "line": idx,
                "label": "Step / Decision",
                "text": stripped[:280],
            })
        elif kvs:
            events.append({
                "kind": "metric",
                "line": idx,
                "label": "Progress",
                "text": stripped[:240],
            })

    return {
        "events": events[-40:],  # Keep latest 40 events for snappy UI rendering
        "live_metrics": live_metrics,
        "raw_tail": lines[-25:],
        "total_lines_scanned": len(lines),
    }


def get_live_brain_runs(limit: int = 5, db_path: Path | None = None) -> dict[str, Any]:
    """Return currently running / paused / recent experiments with non-intrusive log-parsed thinking."""
    with db_session(db_path) as conn:
        active_rows = conn.execute(
            """
            SELECT * FROM experiments
            WHERE status IN ('running', 'paused')
            ORDER BY id DESC
            """
        ).fetchall()
        recent_rows = conn.execute(
            """
            SELECT * FROM experiments
            WHERE status NOT IN ('running', 'paused')
            ORDER BY id DESC
            LIMIT ?
            """,
            (max(1, limit),),
        ).fetchall()

    def _format_run(row: Any) -> dict[str, Any]:
        d = dict(row)
        spec = _safe_json(d.get("spec_json"), {})
        metrics = _safe_json(d.get("metrics_json"), {})
        log_text = _tail_text(d.get("log_path", ""))
        parsed = parse_log_brain_events(log_text)
        merged_metrics = {**parsed["live_metrics"], **metrics}
        return {
            "id": d.get("id"),
            "title": d.get("title", ""),
            "status": d.get("status", ""),
            "hypothesis": d.get("hypothesis", ""),
            "model": spec.get("model", ""),
            "mode": spec.get("mode", ""),
            "use_egpu": bool(d.get("use_egpu")),
            "started_at": d.get("started_at"),
            "finished_at": d.get("finished_at"),
            "elapsed_s": _elapsed_seconds(d.get("started_at"), d.get("finished_at")),
            "metrics": merged_metrics,
            "events": parsed["events"],
            "raw_tail": parsed["raw_tail"],
            "total_lines_scanned": parsed["total_lines_scanned"],
        }

    active = [_format_run(r) for r in active_rows]
    recent = [_format_run(r) for r in recent_rows]
    return {
        "has_active": len(active) > 0,
        "active": active,
        "recent": recent,
    }
