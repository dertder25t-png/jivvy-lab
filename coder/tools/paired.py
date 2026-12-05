"""Paired task-level diff of two results files.   python tools/paired.py base.jsonl new.jsonl
Prints +X fixed / -Y broken, topic splits, mean seconds / LLM seconds. Diagnostic; stdlib only."""
import json
import statistics as st
import sys

A, B = ([json.loads(l) for l in open(f) if l.strip()] for f in sys.argv[1:3])
a, b = {r["id"]: r for r in A}, {r["id"]: r for r in B}
ids = [i for i in a if i in b]
fixed = [i for i in ids if not a[i]["passed"] and b[i]["passed"]]
broken = [i for i in ids if a[i]["passed"] and not b[i]["passed"]]
print(f"paired on {len(ids)} tasks: base {sum(a[i]['passed'] for i in ids)} -> new {sum(b[i]['passed'] for i in ids)}   +{len(fixed)} fixed / -{len(broken)} broken")
print("| topic | base | new | +fixed | -broken | sec/task base -> new | LLM s base -> new |\n|---|---|---|---|---|---|---|")
for tp in ("typescript", "react", "node", "all"):
    s = [i for i in ids if tp == "all" or a[i]["topic"] == tp]
    if not s:
        continue
    f = lambda d, k: st.mean(d[i].get(k) or 0 for i in s)  # noqa: E731
    print(f"| {tp} ({len(s)}) | {sum(a[i]['passed'] for i in s)} | {sum(b[i]['passed'] for i in s)} | {sum(i in fixed for i in s)} | "
          f"{sum(i in broken for i in s)} | {f(a, 'seconds'):.1f} -> {f(b, 'seconds'):.1f} | {f(a, 't_llm'):.1f} -> {f(b, 't_llm'):.1f} |")
print("fixed: " + ", ".join(i[:24] for i in fixed))
print("broken: " + ", ".join(i[:24] for i in broken))
