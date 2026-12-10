"""Mine (draft, tsc-fixed) repair pairs on the NON-eval task pool (GPU via llama-server; ask before running).

Runs exactly the plain pipeline of src/eval.py (same SYSTEM prompt, build_prompt, temp 0, 2048 tokens, one retry with
the compiler output) on data/mining/pool.jsonl. A pair = the draft fails tsc alone, the retry is tsc-clean and differs.
There are no hidden tests for these tasks, so pairs are tsc-verified only. Restartable: appends to --out and skips
ids already there. Refuses any task the eval guard flags, even if it is in the pool file.

  python tools/mine_pairs.py --model gemma4                         # whole pool
  python tools/mine_pairs.py --model gemma4 --limit 30              # quick yield check
  python tools/mine_pairs.py --summary-only                          # just print the table from --out
"""
import argparse
import re
import json
import statistics as st
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import mining  # noqa: E402
from src.config import path  # noqa: E402

POOL = "data/mining/pool.jsonl"
OUT = "data/cache/mined_pairs.jsonl"   # git-ignored: big, and contains model output


def summary(recs: list) -> dict:
    fired = [r for r in recs if not r["draft_tsc_clean"]]
    pairs = [r for r in recs if r["pair"]]
    codes = Counter(c for r in fired for c in set(re.findall(r"error (TS\d+)", r.get("draft_errors", ""))))
    return dict(tasks=len(recs), draft_tsc_fail=len(fired),
                fire_rate=round(len(fired) / len(recs), 3) if recs else None,
                fix_tsc_clean=sum(bool(r.get("fix_tsc_clean")) for r in fired),
                pairs=len(pairs), yield_per_task=round(len(pairs) / len(recs), 3) if recs else None,
                mean_llm_s=round(st.mean(r["llm_s"] for r in recs), 2) if recs else None,
                by_topic=dict(Counter(r["topic"] for r in pairs)), top_error_codes=dict(codes.most_common(10)),
                gate_b_met=len(pairs) >= 150)


def run(tasks, out_file: Path, mine, log=print, limit=0):
    done = {json.loads(l)["id"] for l in out_file.read_text().splitlines() if l.strip()} if out_file.exists() else set()
    eg = mining.EvalGuard()
    todo = [t for t in tasks if t["id"] not in done]
    if limit:
        todo = todo[:limit]
    out_file.parent.mkdir(parents=True, exist_ok=True)
    for i, t in enumerate(todo, 1):
        why = eg.why(t)
        if why:
            log(f"skip {t['id']}: {why}")
            continue
        rec = mine(t)
        with out_file.open("a") as f:
            f.write(json.dumps(rec) + "\n")
        log(f"{i}/{len(todo)} {t['id']:<18} {'PAIR' if rec['pair'] else ('clean' if rec['draft_tsc_clean'] else 'nofix')} {rec['llm_s']:.1f}s")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--model", default="gemma4")
    ap.add_argument("--pool", default=POOL)
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--summary-only", action="store_true")
    a = ap.parse_args(argv)
    out = path(a.out)
    if not a.summary_only:
        from src import eval as ev, freeze, guard, llm
        guard.ensure_capped(4)
        llm.require_up(a.model)
        tasks = [json.loads(l) for l in path(a.pool).read_text().splitlines() if l.strip()]
        t0 = time.time()

        def mine(t):
            llm.require_up(a.model)
            with freeze.sealed():   # nothing may open eval tests / references while generating
                return mining.mine_one(t, a.model, llm.chat, ev.compile_alone, ev.build_prompt, ev.extract_code, ev.SYSTEM)

        run(tasks, out, mine, limit=a.limit)
        print(f"wall {(time.time() - t0) / 60:.1f} min")
    recs = [json.loads(l) for l in out.read_text().splitlines() if l.strip()] if out.exists() else []
    print(json.dumps(summary(recs), indent=1))


if __name__ == "__main__":
    main()
