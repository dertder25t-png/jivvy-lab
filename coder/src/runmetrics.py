"""Per-request and per-run speed metrics for plain / stream runs (measurement only; never changes a request).
TTFT = llama-server's prompt_ms (prefill done = first token), plus any client-side pre-step (e.g. slot restore)."""
import statistics as st

from . import telemetry


def call(out: dict, pre_ms: float = 0.0) -> dict:
    t = out.get("timings") or {}
    return dict(secs=out["seconds"], ttft_ms=round(pre_ms + (t.get("prompt_ms") or 0), 1), prompt_n=t.get("prompt_n"),
                cache_n=t.get("cache_n"), out_tokens=out.get("completion_tokens"), predicted_n=t.get("predicted_n"),
                predicted_ms=t.get("predicted_ms"), draft_n=t.get("draft_n"), draft_ok=t.get("draft_n_accepted"),
                finish=out.get("finish_reason"), reasoning_chars=len(out.get("reasoning") or ""),
                text=out.get("text"), reasoning=out.get("reasoning") or None)  # raw answer, for failure audits


def task(outs: list, metas: list) -> dict:
    """outs: llm.chat results of one task in order; metas: call() dicts."""
    w = telemetry.get().window(outs[0]["t0"] - 0.6, outs[-1]["t1"] + 0.6)
    return dict(calls=metas, vram_mb=w.get("vram_peak_mb"), host_mb=w.get("host_mb_peak"),
                anon_mb=w.get("host_anon_mb_peak"))


def _pct(xs, q):
    xs = sorted(xs)
    i = (len(xs) - 1) * q
    lo = int(i)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (i - lo)


def summarize(results: list) -> dict:
    rs = [r for r in results if r.get("calls")]
    if not rs:
        return {}
    first = [r["calls"][0] for r in rs]
    every = [c for r in rs for c in r["calls"]]
    secs = [r["seconds"] for r in rs]
    ms = sum(c["predicted_ms"] or 0 for c in every)
    dn = sum(c["draft_n"] or 0 for c in every)
    return dict(
        mean_s=round(st.mean(secs), 2), p50_s=round(_pct(secs, .5), 2), p95_s=round(_pct(secs, .95), 2),
        ttft_ms_mean=round(st.mean(c["ttft_ms"] for c in first), 1), ttft_ms_p50=round(_pct([c["ttft_ms"] for c in first], .5), 1),
        decode_tok_s=round(sum(c["predicted_n"] or 0 for c in every) / ms * 1000, 1) if ms else None,
        accept=round(sum(c["draft_ok"] or 0 for c in every) / dn, 3) if dn else None,
        median_out_tokens=st.median(c["out_tokens"] or 0 for c in first),
        peak_vram_mb=max((r.get("vram_mb") or 0 for r in rs), default=None),
        peak_host_mb=max((r.get("host_mb") or 0 for r in rs), default=None),          # cgroup total incl. reclaimable file cache
        peak_host_anon_mb=max((r.get("anon_mb") or 0 for r in rs), default=None),     # the process's own memory
        first_answer_pass=sum(bool(r.get("first_pass")) for r in rs), tasks=len(rs),
        first_answer_s=round(st.mean(c["secs"] for c in first), 2),
        repaired=sum(bool(r.get("repaired")) for r in rs),
        capped=sum(c["finish"] == "length" for c in every),
        grade_extra_s=round(st.mean(r.get("t_tsc_repair") or 0 for r in rs), 2))
