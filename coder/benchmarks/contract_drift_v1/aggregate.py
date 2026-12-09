"""Failure-bucket aggregation: one mutually exclusive bucket per sample, by priority."""
import json, statistics, sys
from collections import Counter
from pathlib import Path

BUCKETS = ["parse_fail", "any_escape_hatch", "tsc_fail", "act_warning", "timeout", "vitest_fail", "pass"]


def bucket(r: dict) -> str:
    if r.get("no_files"): return "parse_fail"
    if r.get("escape_hatch"): return "any_escape_hatch"
    if not r.get("tsc_ok") or r.get("tier") == "tsc_fail": return "tsc_fail"
    if r.get("act_warning"): return "act_warning"
    if r.get("timeout"): return "timeout"
    if r["reward"] >= 1.0: return "pass"
    return "vitest_fail"


def table(rows: list, k: int | None = None) -> str:
    tasks = sorted({r["task"] for r in rows})
    out = [f"{'task':22} {'n':>2} {'p@1':>5} {'p@k':>5} " + " ".join(f"{b:>16}" for b in BUCKETS[:-1]) + f" {'pass':>5} {'med_s':>6} {'med_tok':>8}"]
    for t in tasks:
        rs = [r for r in rows if r["task"] == t]; c = Counter(bucket(r) for r in rs)
        assert sum(c.values()) == len(rs)
        out.append(f"{t:22} {len(rs):>2} {c['pass']/len(rs):5.2f} {float(c['pass']>0):5.2f} "
                   + " ".join(f"{c[b]:>16}" for b in BUCKETS[:-1]) + f" {c['pass']:>5} "
                   f"{statistics.median(r['total_s'] for r in rs):6.1f} {statistics.median(r['completion_tokens'] or 0 for r in rs):8.0f}")
    return "\n".join(out)


if __name__ == "__main__":
    p = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "results" / "baseline.jsonl"
    print(table([json.loads(l) for l in p.read_text().splitlines() if l.strip()]))
