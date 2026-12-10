"""Grow the non-eval task pool for repair-pair mining with the local model (GPU via llama-server; ask before running).

Seeds: data/mining/seed_tasks.jsonl (60 hand-written tasks). Output: data/mining/pool.jsonl (seeds + accepted new tasks).
Every new task must pass the schema check, the eval guard (no 12-word run, title or prompt overlap with the frozen eval,
no two shared title stems) and the de-duplication against everything accepted so far. Restartable: re-reads the pool.

  python tools/expand_tasks.py --model gemma4 --target 1500
"""
import argparse
import json
import random
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import guard, llm, mining  # noqa: E402
from src.config import path  # noqa: E402

SEEDS = "data/mining/seed_tasks.jsonl"
POOL = "data/mining/pool.jsonl"


def read(p):
    f = path(p) if not Path(p).is_absolute() else Path(p)
    return [json.loads(l) for l in f.read_text().splitlines() if l.strip()] if f.exists() else []


def expand(chat, target: int, per_call: int, seed_k: int, rng: random.Random, pool_file: Path, eg: mining.EvalGuard,
           max_calls: int, log=print) -> Counter:
    pool = read(pool_file) or read(SEEDS)
    if not pool_file.exists():
        pool_file.parent.mkdir(parents=True, exist_ok=True)
        pool_file.write_text("".join(json.dumps(t) + "\n" for t in pool))
    dd = mining.Dedup()
    for t in pool:
        dd.add_if_new(t)
    stats = Counter()
    calls = 0
    while len(pool) < target and calls < max_calls:
        # keep the pool balanced: grow the (topic, difficulty) cell that is furthest behind its eval-like share
        have = Counter((t["topic"], t["difficulty"]) for t in pool)
        want = {("typescript", "easy"): .2, ("typescript", "hard"): .15, ("react", "easy"): .2,
                ("react", "hard"): .15, ("node", "easy"): .18, ("node", "hard"): .12}
        topic, diff = min(want, key=lambda k: have[k] / (want[k] * len(pool)))
        msgs = mining.expand_messages(mining.sample_seeds(pool, topic, seed_k, rng), topic, diff, per_call,
                                      [t["title"] for t in pool if t["topic"] == topic])
        calls += 1
        try:
            out = chat(msgs)
        except OSError as e:
            stats["call-error"] += 1
            log(f"call {calls}: {e}")
            continue
        new = mining.parse_tasks(out["text"])
        stats["proposed"] += len(new)
        if not new:
            stats["unparsable-reply"] += 1
        with pool_file.open("a") as f:
            for t in new:
                t = {k: t.get(k) for k in ("topic", "difficulty", "title", "prompt", "criteria")}
                t["topic"], t["difficulty"], t["kind"] = topic, diff, "build"
                why = mining.valid(t) or eg.why(t)
                if why:
                    stats["rejected: " + why.split(" (")[0].split(" to ")[0]] += 1
                    continue
                if not dd.add_if_new(t):
                    stats["rejected: duplicate"] += 1
                    continue
                t["id"] = f"mine-{topic[:2]}-{len(pool):04d}"
                pool.append(t)
                f.write(json.dumps(t) + "\n")
                stats["accepted"] += 1
        if calls % 10 == 0:
            log(f"call {calls}: pool {len(pool)}/{target}  " + ", ".join(f"{k} {v}" for k, v in stats.most_common()))
    return stats


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--model", default="gemma4")
    ap.add_argument("--target", type=int, default=1500)
    ap.add_argument("--per-call", type=int, default=6)
    ap.add_argument("--seed-k", type=int, default=3, help="example tasks shown per call")
    ap.add_argument("--max-calls", type=int, default=1200)
    ap.add_argument("--temperature", type=float, default=1.0)
    ap.add_argument("--out", default=POOL)
    a = ap.parse_args(argv)
    guard.ensure_capped(4)
    llm.require_up(a.model)
    rng = random.Random(0)
    eg = mining.EvalGuard()
    t0 = time.time()

    def chat(msgs):
        return llm.chat(a.model, msgs, max_tokens=3072, temperature=a.temperature, seed=rng.randrange(2**31))

    stats = expand(chat, a.target, a.per_call, a.seed_k, rng, path(a.out), eg, a.max_calls)
    pool = read(path(a.out))
    print(f"pool: {len(pool)} tasks in {(time.time() - t0) / 60:.1f} min; "
          + json.dumps(Counter(f"{t['topic']}/{t['difficulty']}" for t in pool)))
    print("expansion: " + json.dumps(dict(stats)))


if __name__ == "__main__":
    main()
