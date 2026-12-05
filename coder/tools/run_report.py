"""Per-topic breakdown of one --tdd results file (diagnostic).

  python3 tools/run_report.py results/<file>.jsonl [--cap 1536]

Per topic: pass rate, candidates that hit the token cap, candidates whose code looks cut off (unbalanced
brackets; needs the cand_unbalanced field), tasks whose batched self-test run timed out and candidates that
hung alone (needs the selftest field), and the mean llm / tsc / vitest / other seconds per task.
Fields missing from older runs print as n/a.
"""
import argparse
import json
from collections import defaultdict


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    a = ap.parse_args()
    rows = [json.loads(l) for l in open(a.file)]
    by = defaultdict(list)
    for r in rows:
        by[r["topic"]].append(r)
        by["all"].append(r)
    print("| topic | pass | cap hits | selftest-gen cap hits | cut-off code | self-test batch timeouts | hung cands | sec/task | llm | tsc | vitest | other |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for top in ("typescript", "react", "node", "all"):
        rs = by.get(top, [])
        if not rs:
            continue
        n_c = sum(r.get("k") or 0 for r in rs)
        cap = sum(r.get("n_capped") or 0 for r in rs)
        sc_n = [v for r in rs for v in (r.get("suite_capped") or {}).values()]
        sc_s = f"{sum(sc_n)}/{len(sc_n)}" if sc_n else "n/a"
        unb = [r["cand_unbalanced"] for r in rs if "cand_unbalanced" in r]
        st = [r["selftest"] for r in rs if r.get("selftest") is not None]
        mean = lambda f: sum(r.get(f) or 0 for r in rs) / len(rs)  # noqa: E731
        unb_s = f"{sum(sum(u) for u in unb)}/{sum(len(u) for u in unb)}" if unb else "n/a"
        bt_s = f"{sum(s['batch_timeout'] for s in st)}/{len(st)}" if st else "n/a"
        hung_s = str(sum(len(s["hung"]) for s in st)) if st else "n/a"
        print(f"| {top} | {sum(r['passed'] for r in rs)}/{len(rs)} | {cap}/{n_c} ({cap / n_c:.1%}) | {sc_s} | {unb_s} | "
              f"{bt_s} | {hung_s} | {mean('seconds'):.1f} | {mean('t_llm'):.1f} | {mean('t_tsc'):.1f} | "
              f"{mean('t_vitest'):.1f} | {mean('t_other'):.1f} |")


if __name__ == "__main__":
    main()
