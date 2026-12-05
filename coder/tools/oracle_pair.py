"""Paired oracle comparison of two frozen candidate sets (diagnostic; hidden results from meta.json, never shown to a model).
  python tools/oracle_pair.py data/frozen8 data/frozen_strat [--k 4]
Prints oracle % (any of the first K candidates passes hidden tests), paired flips (+gained / -lost) by topic, per-candidate-slot
pass rates, and how many tasks changed cand0's outcome (cand0 should be identical: temp 0, same prompt)."""
import argparse
import glob
import json
import statistics as st

ap = argparse.ArgumentParser()
ap.add_argument("a")
ap.add_argument("b")
ap.add_argument("--k", type=int, default=4)
x = ap.parse_args()
load = lambda d: {m["id"]: m for m in (json.load(open(p)) for p in glob.glob(f"{d}/*/meta.json"))}  # noqa: E731
A, B = load(x.a), load(x.b)
ids = sorted(set(A) & set(B))
orc = lambda m: any(m["cand_hidden"][:x.k])  # noqa: E731
print(f"{len(ids)} paired tasks, k={x.k}: A={x.a}  B={x.b}\n")
print("| topic | n | oracle A | oracle B | +gained (B only) | -lost (A only) |\n|---|---|---|---|---|---|")
for tp in ("typescript", "react", "node", "all"):
    s = [i for i in ids if tp == "all" or A[i]["topic"] == tp]
    oa, ob = sum(orc(A[i]) for i in s), sum(orc(B[i]) for i in s)
    g = sum((not orc(A[i])) and orc(B[i]) for i in s)
    l = sum(orc(A[i]) and not orc(B[i]) for i in s)
    print(f"| {tp} | {len(s)} | {oa} ({oa / len(s):.0%}) | {ob} ({ob / len(s):.0%}) | +{g} | -{l} |")
print("\nPer-slot single-candidate hidden pass rate (A -> B):")
for k in range(x.k):
    pa = st.mean(A[i]["cand_hidden"][k] for i in ids)
    pb = st.mean(B[i]["cand_hidden"][k] for i in ids)
    print(f"  cand{k}: {pa:.0%} -> {pb:.0%}")
c0 = sum(A[i]["cand_hidden"][0] != B[i]["cand_hidden"][0] for i in ids)
print(f"cand0 outcome differs on {c0}/{len(ids)} tasks (a nondeterminism floor only if both sets used the same cand0 prompt)")
ta = st.mean(sum(A[i]["cand_tokens"][:x.k]) for i in ids); tb = st.mean(sum(B[i]["cand_tokens"][:x.k]) for i in ids)
print(f"mean candidate tokens per task (first {x.k}): {ta:.0f} -> {tb:.0f}")
gained = [i for i in ids if (not orc(A[i])) and orc(B[i])]
lost = [i for i in ids if orc(A[i]) and not orc(B[i])]
print("gained:", ", ".join(g[:22] for g in gained)); print("lost:", ", ".join(l[:22] for l in lost))
