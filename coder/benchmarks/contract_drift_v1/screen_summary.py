"""GRPO-band summary for a k-sample screen: tasks with 0<passes<k carry reward variance."""
import json, sys
from collections import Counter
from aggregate import bucket, BUCKETS
rows = [json.loads(l) for l in open(sys.argv[1])]
tasks = sorted({r["task"] for r in rows}); band, hard, sat = [], [], []
print(f"{'task':28} pass  " + " ".join(f"{b[:8]:>8}" for b in BUCKETS[:-1]) + "   reward_spread")
for t in tasks:
    rs = [r for r in rows if r["task"] == t]; c = Counter(bucket(r) for r in rs); n = len(rs); p = c["pass"]
    (hard if p == 0 else sat if p == n else band).append(t)
    rw = sorted({r["reward"] for r in rs})
    print(f"{t:28} {p}/{n}   " + " ".join(f"{c[b]:>8}" for b in BUCKETS[:-1]) + f"   {rw}")
tot = Counter(bucket(r) for r in rows)
print(f"\nGRPO band (1..k-1 passes): {len(band)}  | 0/k too hard: {len(hard)}  | k/k saturated: {len(sat)}  (of {len(tasks)} tasks)")
print("band tasks:", band); print("too hard:", hard); print("saturated:", sat)
print(f"failure buckets over {len(rows)} samples:", {b: tot[b] for b in BUCKETS})
for g in "bdhu":
    gr = [r for r in rows if r["task"].startswith(g)]; print(f"group {g}: pass {sum(bucket(r)=='pass' for r in gr)}/{len(gr)}")
