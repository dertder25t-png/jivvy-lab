"""Phase/telemetry tables for one --tdd results file (Run 22+ fields: phase, reqs, straggler_gap, gpu, selftest).
  python tools/phase_report.py results/<file>.jsonl [--top 10]
Stdlib only. Diagnostic output; the stat-sheet row comes from eval.py as usual."""
import argparse
import json
import statistics as st


def q(x, p):
    x = sorted(x)
    return x[int(p * (len(x) - 1))] if x else float("nan")


def row(name, v, unit="s"):
    v = [x for x in v if x is not None]
    return f"| {name} | {st.mean(v):.1f} | {q(v, .5):.1f} | {q(v, .95):.1f} | {max(v):.1f} |" if v else f"| {name} | - | - | - | - |"


ap = argparse.ArgumentParser()
ap.add_argument("file")
ap.add_argument("--top", type=int, default=10)
a = ap.parse_args()
R = [json.loads(l) for l in open(a.file) if l.strip()]
n = len(R)
print(f"{a.file}: {n} tasks, pass {sum(r['passed'] for r in R)}\n")
print("### Phase wall-clock per task (s)\n\n| phase | mean | p50 | p95 | max |\n|---|---|---|---|---|")
for k in ("wave1_candidates", "selftest_gen", "wave1_all", "zero_llm_checks", "vitest_run", "wave2_repair", "total"):
    print(row(k, [r["phase"][k] for r in R if "phase" in r]))
print(row("LLM-only (t_llm; comparable to 14B 15.2 s)", [r["t_llm"] for r in R]))
print(row("non-LLM (tsc + vitest incl. repair tests)", [r["t_tsc"] + r["t_vitest"] for r in R]))
print("\n### Per request (mean / p50 / p95)\n\n| request | prompt tok | cached tok | gen tok | prefill ms | decode ms | tok/s |\n|---|---|---|---|---|---|---|")
groups = {}
for r in R:
    for x in r.get("reqs", []):
        groups.setdefault("cand" if x["name"].startswith("cand") else x["name"].split("_")[0] if x["name"].startswith("suite") else x["name"], []).append(x)
for g, xs in groups.items():
    def c(key):
        v = [x[key] for x in xs if x.get(key) is not None]
        return f"{st.mean(v):.0f} / {q(v, .5):.0f} / {q(v, .95):.0f}" if v else "-"
    tps = [x["tok_s"] for x in xs if x.get("tok_s")]
    print(f"| {g} (n={len(xs)}) | {c('prompt_tokens')} | {c('cache_tokens')} | {c('gen_tokens')} | {c('prefill_ms')} | {c('decode_ms')} | "
          f"{st.mean(tps):.1f} / {q(tps, .5):.1f} / {q(tps, .95):.1f} |" if tps else f"| {g} | {c('prompt_tokens')} | {c('cache_tokens')} | {c('gen_tokens')} | {c('prefill_ms')} | {c('decode_ms')} | - |")
g = [r["straggler_gap"] for r in R if "straggler_gap" in r]
print(f"\nStraggler gap (max - median candidate tokens): mean {st.mean(g):.0f}, p50 {q(g, .5):.0f}, p95 {q(g, .95):.0f}")
gp = [r["gpu"] for r in R if r.get("gpu")]
if gp:
    print(f"GPU: mean util {st.mean(x['gpu_util_mean'] for x in gp):.0f}% (per-task p95 {q([x['gpu_util_mean'] for x in gp], .95):.0f}%), "
          f"peak VRAM {max(x['vram_peak_mb'] for x in gp)} MB, peak sc-gen host RAM {max((x['host_mb_peak'] or 0) for x in gp)} MB (cap 4096)")
print(f"\n### Slowest {a.top} vitest phases\n\n| task | vitest s | first batch s | budget s | batch timeout | hung cands | slowest files (name, s) |\n|---|---|---|---|---|---|---|")
for r in sorted(R, key=lambda r: -r["t_vitest"])[:a.top]:
    s = r.get("selftest") or {}
    sf = "; ".join(f"{f[0][-34:]} {f[1]}" for f in (s.get("slow_files") or [])[:2])
    print(f"| {r['id'][:40]} | {r['t_vitest']:.1f} | {s.get('t_first', '-')} | {s.get('batch_budget', '-')} | {s.get('batch_timeout')} | {s.get('hung')} | {sf} |")
tot = sum(r["t_vitest"] for r in R)
slow = sorted(r["t_vitest"] for r in R)[-a.top:]
print(f"\nTop-{a.top} account for {sum(slow):.0f} of {tot:.0f} vitest-seconds ({sum(slow) / tot:.0%}); batch timeouts: {sum(bool((r.get('selftest') or {}).get('batch_timeout')) for r in R)}/{n}")
