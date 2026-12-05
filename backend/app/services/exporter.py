from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path
from typing import Any

from ..db import db_session, utc_now

MAX_LOG_BYTES_PER_FILE = 1_000_000


def _safe_json_loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def _format_experiment(row: dict[str, Any]) -> dict[str, Any]:
    metrics = _safe_json_loads(row.get("metrics_json"), {})
    spec = _safe_json_loads(row.get("spec_json"), {})
    args = _safe_json_loads(row.get("args_json"), [])
    return {
        "id": row.get("id"),
        "title": row.get("title", ""),
        "status": row.get("status", ""),
        "source": spec.get("source", "jivvy_lab"),
        "model": spec.get("model", ""),
        "mode": spec.get("mode", ""),
        "tasks": spec.get("tasks"),
        "hypothesis": row.get("hypothesis", ""),
        "metrics": metrics,
        "spec": spec,
        "args": args,
        "notes": row.get("negative_result_notes") or row.get("error_message") or "",
        "negative_result_notes": row.get("negative_result_notes", ""),
        "error_message": row.get("error_message", ""),
        "git_commit": row.get("git_commit", ""),
        "approved_by": row.get("approved_by", ""),
        "script_path": row.get("script_path", ""),
        "log_path": row.get("log_path", ""),
        "created_at": row.get("created_at", ""),
        "started_at": row.get("started_at", ""),
        "finished_at": row.get("finished_at", ""),
    }


def _format_memory(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "category": row.get("category", "other"),
        "title": row.get("title", ""),
        "status": row.get("status", "active"),
        "summary": row.get("summary", ""),
        "evidence": row.get("evidence", ""),
        "tags": _safe_json_loads(row.get("tags_json"), []),
        "created_at": row.get("created_at", ""),
        "updated_at": row.get("updated_at", ""),
    }


def _format_setting(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "key": row.get("key", ""),
        "value": _safe_json_loads(row.get("value_json"), row.get("value_json")),
    }


def _fmt_pct(val: Any) -> str:
    if isinstance(val, (int, float)):
        return f"{val * 100:.1f}%"
    return "—"


def _fmt_num(val: Any, suffix: str = "") -> str:
    if isinstance(val, (int, float)):
        return f"{val:.1f}{suffix}" if isinstance(val, float) else f"{val}{suffix}"
    return "—"


def build_export_payload(
    *,
    limit: int | None = None,
    status: str | None = None,
    source: str | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Build a structured export payload for recent or bulk testing data."""
    sql = "SELECT * FROM experiments WHERE 1=1"
    params: list[Any] = []
    if status:
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY id DESC"

    with db_session(db_path) as conn:
        raw_exps = [dict(r) for r in conn.execute(sql, params).fetchall()]
        exps = [_format_experiment(r) for r in raw_exps]
        if source:
            exps = [e for e in exps if e["source"] == source]
        if limit is not None and limit > 0:
            exps = exps[:limit]

        mem_sql = "SELECT * FROM research_memory ORDER BY id DESC"
        if limit is not None and limit > 0:
            mem_sql += " LIMIT 25"
        memories = [_format_memory(dict(r)) for r in conn.execute(mem_sql).fetchall()]

        agent_configs = [dict(r) for r in conn.execute("SELECT * FROM agent_configs ORDER BY agent").fetchall()]
        dev_annotations = [dict(r) for r in conn.execute("SELECT * FROM dev_annotations").fetchall()]
        lab_settings = [_format_setting(dict(r)) for r in conn.execute("SELECT * FROM lab_settings ORDER BY key").fetchall()]

    status_counts: dict[str, int] = {}
    pass_rates: list[tuple[float, dict[str, Any]]] = []
    model_buckets: dict[str, list[dict[str, Any]]] = {}
    for e in exps:
        st = e.get("status", "unknown")
        status_counts[st] = status_counts.get(st, 0) + 1
        pr = e["metrics"].get("pass_rate")
        if isinstance(pr, (int, float)):
            pass_rates.append((float(pr), e))
        model_key = e.get("model") or "unassigned"
        model_buckets.setdefault(model_key, []).append(e)

    by_model: list[dict[str, Any]] = []
    for model_name, items in model_buckets.items():
        m_prs = [float(i["metrics"]["pass_rate"]) for i in items if isinstance(i["metrics"].get("pass_rate"), (int, float))]
        m_secs = [
            float(i["metrics"].get("avg_seconds", i["metrics"].get("duration_s")))
            for i in items
            if isinstance(i["metrics"].get("avg_seconds", i["metrics"].get("duration_s")), (int, float))
        ]
        m_toks = [float(i["metrics"]["tokens_per_sec"]) for i in items if isinstance(i["metrics"].get("tokens_per_sec"), (int, float))]
        by_model.append(
            {
                "model": model_name,
                "runs": len(items),
                "best_pass_rate": round(max(m_prs), 4) if m_prs else None,
                "avg_pass_rate": round(sum(m_prs) / len(m_prs), 4) if m_prs else None,
                "avg_seconds": round(sum(m_secs) / len(m_secs), 2) if m_secs else None,
                "avg_tokens_per_sec": round(sum(m_toks) / len(m_toks), 2) if m_toks else None,
            }
        )
    by_model.sort(key=lambda x: (x["best_pass_rate"] is not None, x["best_pass_rate"] or 0.0), reverse=True)

    best_exp = None
    if pass_rates:
        best_pr, best_row = max(pass_rates, key=lambda x: x[0])
        best_exp = {"id": best_row["id"], "title": best_row["title"], "pass_rate": best_pr}

    mem_counts: dict[str, int] = {}
    for m in memories:
        cat = m.get("category", "other")
        mem_counts[cat] = mem_counts.get(cat, 0) + 1

    return {
        "exported_at": utc_now(),
        "scope": "recent" if limit is not None else "bulk",
        "filters": {"limit": limit, "status": status, "source": source},
        "summary": {
            "total_experiments": len(exps),
            "status_counts": status_counts,
            "avg_pass_rate": round(sum(p for p, _ in pass_rates) / len(pass_rates), 4) if pass_rates else None,
            "best_experiment": best_exp,
            "by_model": by_model,
            "total_memory_items": len(memories),
            "memory_counts_by_category": mem_counts,
        },
        "experiments": exps,
        "research_memory": memories,
        "agent_configs": agent_configs,
        "dev_annotations": dev_annotations,
        "lab_settings": lab_settings,
    }


def render_experiments_csv(experiments: list[dict[str, Any]]) -> str:
    """Render experiments and their key metrics as a flat CSV string."""
    fieldnames = [
        "id",
        "title",
        "status",
        "source",
        "model",
        "mode",
        "tasks",
        "pass_rate",
        "easy",
        "hard",
        "typescript",
        "react",
        "node",
        "avg_seconds",
        "tokens_per_sec",
        "peak_vram_mb",
        "git_commit",
        "approved_by",
        "created_at",
        "finished_at",
        "hypothesis",
        "negative_result_notes",
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    for e in experiments:
        m = e.get("metrics") or {}
        s = e.get("spec") or {}
        writer.writerow(
            {
                "id": e.get("id"),
                "title": e.get("title", ""),
                "status": e.get("status", ""),
                "source": s.get("source", "jivvy_lab"),
                "model": s.get("model", ""),
                "mode": s.get("mode", ""),
                "tasks": s.get("tasks", ""),
                "pass_rate": m.get("pass_rate", ""),
                "easy": m.get("easy", ""),
                "hard": m.get("hard", ""),
                "typescript": m.get("typescript", ""),
                "react": m.get("react", ""),
                "node": m.get("node", ""),
                "avg_seconds": m.get("avg_seconds", m.get("duration_s", "")),
                "tokens_per_sec": m.get("tokens_per_sec", ""),
                "peak_vram_mb": m.get("peak_vram_mb", ""),
                "git_commit": e.get("git_commit", ""),
                "approved_by": e.get("approved_by", ""),
                "created_at": e.get("created_at", ""),
                "finished_at": e.get("finished_at", ""),
                "hypothesis": e.get("hypothesis", ""),
                "negative_result_notes": e.get("negative_result_notes", ""),
            }
        )
    return buf.getvalue()


def render_markdown_report(payload: dict[str, Any], title: str = "Jivvy AI Research Lab — Testing Report") -> str:
    """Render a shareable, organized Markdown report of experiments and research memory."""
    summary = payload.get("summary", {})
    exps = payload.get("experiments", [])
    memories = payload.get("research_memory", [])
    lines: list[str] = [
        f"# {title}",
        "",
        f"- **Exported:** {payload.get('exported_at', '')}",
        f"- **Scope:** {payload.get('scope', 'bulk')}",
        f"- **Experiments:** {summary.get('total_experiments', len(exps))}",
        f"- **Research Memory Entries:** {summary.get('total_memory_items', len(memories))}",
    ]
    if summary.get("avg_pass_rate") is not None:
        lines.append(f"- **Average Pass Rate:** {_fmt_pct(summary['avg_pass_rate'])}")
    if summary.get("best_experiment"):
        best = summary["best_experiment"]
        lines.append(f"- **Best Run:** #{best['id']} {best['title']} ({_fmt_pct(best['pass_rate'])})")

    by_model = summary.get("by_model") or []
    if by_model:
        lines.extend(["", "## Model Summary", ""])
        lines.append("| Model | Runs | Best Pass | Avg Pass | Avg Sec/Task | Avg Tok/s |")
        lines.append("|---|---:|---:|---:|---:|---:|")
        for row in by_model:
            lines.append(
                f"| {row['model']} | {row['runs']} | {_fmt_pct(row.get('best_pass_rate'))} | "
                f"{_fmt_pct(row.get('avg_pass_rate'))} | {_fmt_num(row.get('avg_seconds'), 's')} | "
                f"{_fmt_num(row.get('avg_tokens_per_sec'))} |"
            )

    lines.extend(["", "## Testing & Experiment Results (Sorted by Pass Rate)", ""])
    if not exps:
        lines.append("_No experiments matched the export filter._")
    else:
        sorted_exps = sorted(
            exps,
            key=lambda e: (
                isinstance((e.get("metrics") or {}).get("pass_rate"), (int, float)),
                float((e.get("metrics") or {}).get("pass_rate") or 0.0),
                int(e.get("id") or 0),
            ),
            reverse=True,
        )
        lines.append("| ID | Title | Model | Mode | Tasks | Pass | Easy | Hard | Sec/Task | Tok/s | VRAM (MB) | Status |")
        lines.append("|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|")
        for e in sorted_exps:
            m = e.get("metrics") or {}
            s = e.get("spec") or {}
            sec_val = m.get("avg_seconds", m.get("duration_s"))
            lines.append(
                f"| {e.get('id')} | {str(e.get('title', '')).replace('|', '/')} | "
                f"{s.get('model') or '—'} | {s.get('mode') or '—'} | {s.get('tasks') or '—'} | "
                f"{_fmt_pct(m.get('pass_rate'))} | {_fmt_pct(m.get('easy'))} | {_fmt_pct(m.get('hard'))} | "
                f"{_fmt_num(sec_val, 's')} | {_fmt_num(m.get('tokens_per_sec'))} | "
                f"{_fmt_num(m.get('peak_vram_mb'))} | {e.get('status', '')} |"
            )

        notes_rows = [e for e in sorted_exps if e.get("negative_result_notes") or e.get("error_message")]
        if notes_rows:
            lines.extend(["", "### Run Notes & Failure Breakdowns", ""])
            for e in notes_rows:
                note = e.get("negative_result_notes") or e.get("error_message")
                lines.append(f"- **#{e.get('id')} {e.get('title')}:** {note}")

    lines.extend(["", "## Research Memory & Findings", ""])
    if not memories:
        lines.append("_No research memory entries._")
    else:
        by_cat: dict[str, list[dict[str, Any]]] = {}
        for m in memories:
            by_cat.setdefault(m.get("category", "other"), []).append(m)
        ordered_cats = ["discovery", "hypothesis", "failed_approach", "next_step"]
        remaining_cats = [c for c in by_cat if c not in ordered_cats]
        for cat in [c for c in ordered_cats if c in by_cat] + remaining_cats:
            items = by_cat[cat]
            lines.append(f"### {cat.replace('_', ' ').title()} ({len(items)})")
            lines.append("")
            for item in items:
                lines.append(f"- **{item.get('title')}** (`{item.get('status', 'active')}`): {item.get('summary')}")
                if item.get("evidence"):
                    lines.append(f"  - _Evidence:_ {item.get('evidence')}")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_zip_bundle(payload: dict[str, Any], include_logs: bool = False) -> bytes:
    """Create a ZIP archive containing Markdown report, CSV, JSON bundle, and optional logs."""
    buf = io.BytesIO()
    exps = payload.get("experiments", [])
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("report.md", render_markdown_report(payload))
        zf.writestr("experiments.csv", render_experiments_csv(exps))
        zf.writestr("bundle.json", json.dumps(payload, indent=2))
        zf.writestr("research_memory.json", json.dumps(payload.get("research_memory", []), indent=2))
        if include_logs:
            for e in exps:
                lp = e.get("log_path")
                if not lp:
                    continue
                p = Path(lp)
                if p.exists() and p.is_file():
                    raw = p.read_bytes()
                    if len(raw) > MAX_LOG_BYTES_PER_FILE:
                        raw = raw[-MAX_LOG_BYTES_PER_FILE:]
                    zf.writestr(f"logs/exp_{e.get('id')}_{p.name}", raw)
    return buf.getvalue()


def build_brain_export_payload(
    *,
    session_id: int | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Build a complete export payload of one or all AI model thinking sessions."""
    with db_session(db_path) as conn:
        if session_id is not None:
            rows = conn.execute("SELECT * FROM brain_sessions WHERE id = ?", (session_id,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM brain_sessions ORDER BY id DESC").fetchall()

    sessions: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        trace = _safe_json_loads(d.get("trace_json"), {})
        sessions.append({
            "id": d.get("id"),
            "title": d.get("title", ""),
            "model_name": d.get("model_name", ""),
            "params_count": d.get("params_count", 0),
            "epochs": d.get("epochs", 0),
            "final_accuracy": d.get("final_accuracy", 0.0),
            "final_loss": d.get("final_loss", 0.0),
            "avg_entropy": d.get("avg_entropy", 0.0),
            "device": d.get("device", "cpu"),
            "created_at": d.get("created_at", ""),
            "trace": trace,
        })

    return {
        "export_type": "jivvy_model_thinking",
        "exported_at": utc_now(),
        "session_count": len(sessions),
        "sessions": sessions,
    }


def render_brain_markdown(payload: dict[str, Any]) -> str:
    """Render AI model thinking sessions into a human-readable Markdown report."""
    sessions = payload.get("sessions", [])
    lines: list[str] = [
        "# Jivvy AI Model Thinking Export",
        "",
        f"- **Exported At:** `{payload.get('exported_at', '')}`",
        f"- **Sessions Included:** {len(sessions)}",
        "",
    ]
    if not sessions:
        lines.append("_No model thinking sessions recorded yet._")
        return "\n".join(lines) + "\n"

    for s in sessions:
        trace = s.get("trace", {})
        arch = trace.get("architecture", {})
        curve = trace.get("training_curve", [])
        steps = trace.get("steps", [])
        lines.extend([
            f"## Session #{s.get('id')}: {s.get('title')}",
            "",
            f"- **Model:** `{s.get('model_name')}` ({s.get('params_count')} params, device `{s.get('device')}`)",
            f"- **Architecture:** `d_model={arch.get('d_model')}`, `n_heads={arch.get('n_heads')}`, `n_layers={arch.get('n_layers')}`",
            f"- **Training:** {s.get('epochs')} epochs | Final Loss: `{s.get('final_loss')}` | Eval Accuracy: `{_fmt_pct(s.get('final_accuracy'))}` | Avg Entropy: `{s.get('avg_entropy')}`",
            "",
        ])
        if curve:
            first, last = curve[0], curve[-1]
            lines.extend([
                "### Training Progression",
                "",
                f"- Epoch 1: loss `{first.get('loss')}`, acc `{_fmt_pct(first.get('accuracy'))}`, entropy `{first.get('entropy')}`, grad_norm `{first.get('grad_norm')}`",
                f"- Epoch {last.get('epoch')}: loss `{last.get('loss')}`, acc `{_fmt_pct(last.get('accuracy'))}`, entropy `{last.get('entropy')}`, grad_norm `{last.get('grad_norm')}`",
                "",
            ])
        if steps:
            lines.extend([
                "### Decision-Making Steps & Internal Brain Traces",
                "",
                "| Step | State Tokens | Chosen | Target | Value | Entropy | Margin | Narrative |",
                "| ---: | --- | --- | --- | ---: | ---: | ---: | --- |",
            ])
            for st in steps:
                toks = ", ".join(st.get("tokens", []))
                lines.append(
                    f"| {st.get('step')} | `{toks}` | `{st.get('chosen_action')}` | `{st.get('target_action') or '—'}` | "
                    f"{st.get('value_estimate')} | {st.get('entropy')} | {st.get('logit_margin')} | {st.get('narrative', '').replace('|', '/')} |"
                )
            lines.append("")

            # Layer summary from the first step as a diagnostic snapshot
            first_layers = steps[0].get("layers", [])
            if first_layers:
                lines.extend([
                    "### Layer Activation Snapshot (Step 1)",
                    "",
                    "| Layer | Mean | Std | L2 Norm | Sparsity |",
                    "| --- | ---: | ---: | ---: | ---: |",
                ])
                for lyr in first_layers:
                    lines.append(
                        f"| `{lyr.get('name')}` | {lyr.get('mean')} | {lyr.get('std')} | {lyr.get('l2_norm')} | {_fmt_pct(lyr.get('sparsity'))} |"
                    )
                lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_brain_csv(payload: dict[str, Any]) -> str:
    """Render step-by-step model thinking decisions as CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "session_id",
        "session_title",
        "model_name",
        "step",
        "tokens",
        "chosen_action",
        "target_action",
        "correct",
        "value_estimate",
        "entropy",
        "logit_margin",
        "top_saliency_token",
        "narrative",
    ])
    for s in payload.get("sessions", []):
        steps = s.get("trace", {}).get("steps", [])
        for st in steps:
            sal = st.get("token_saliency", {})
            top_tok = max(sal.items(), key=lambda kv: kv[1])[0] if sal else ""
            writer.writerow([
                s.get("id"),
                s.get("title"),
                s.get("model_name"),
                st.get("step"),
                " ".join(st.get("tokens", [])),
                st.get("chosen_action"),
                st.get("target_action") or "",
                st.get("correct"),
                st.get("value_estimate"),
                st.get("entropy"),
                st.get("logit_margin"),
                top_tok,
                st.get("narrative", ""),
            ])
    return buf.getvalue()


def render_brain_zip_bundle(payload: dict[str, Any]) -> bytes:
    """Create a ZIP archive of the model thinking report, CSV steps, and full JSON brain trace."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("model_thinking_report.md", render_brain_markdown(payload))
        zf.writestr("decision_steps.csv", render_brain_csv(payload))
        zf.writestr("model_thinking_full.json", json.dumps(payload, indent=2))
    return buf.getvalue()
