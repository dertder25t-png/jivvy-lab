"""Union oracle of two frozen candidate sets (diagnostic, not a score; reads only meta.json hidden flags).

  python3 tools/union_oracle.py [--a data/frozen] [--b data/frozen_granite] [--k-a 4]

Oracle = any candidate passes the hidden tests. Reports A, B, A∪B by topic, B-only wins (tasks A misses and
B solves) by topic, and median / p95 completion tokens per candidate model (from each meta.json 'plan').
"""
import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load(d: Path, k: int = 0) -> dict:
    out = {}
    for m in sorted(d.glob("*/meta.json")):
        j = json.loads(m.read_text())
        if k:
            j["cand_hidden"], j["cand_tokens"] = j["cand_hidden"][:k], j["cand_tokens"][:k]
        out[j["id"]] = j
    return out


def p95(xs):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, round(0.95 * (len(xs) - 1)))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", default="data/frozen")
    ap.add_argument("--b", default="data/frozen_granite")
    ap.add_argument("--k-a", type=int, default=4)
    a = ap.parse_args()
    A, B = load(ROOT / a.a, a.k_a), load(ROOT / a.b)
    ids = sorted(set(A) & set(B))
    print(f"tasks in both sets: {len(ids)} (A {len(A)}, B {len(B)})")
    rows = defaultdict(lambda: defaultdict(int))
    b_only = defaultdict(list)
    for i in ids:
        topic = A[i]["topic"]
        oa, ob = any(A[i]["cand_hidden"]), any(B[i]["cand_hidden"])
        for top in ("all", topic):
            r = rows[top]
            r["n"] += 1; r["a"] += oa; r["b"] += ob; r["u"] += oa or ob
        if ob and not oa:
            b_only[topic].append(i)
    print("| topic | tasks | A oracle | B oracle | A ∪ B | B-only wins |")
    print("|---|---|---|---|---|---|")
    for top in ("all", "typescript", "react", "node"):
        r = rows[top]
        if r["n"]:
            nb = sum(len(v) for v in b_only.values()) if top == "all" else len(b_only[top])
            print(f"| {top} | {r['n']} | {r['a']} ({r['a']/r['n']:.0%}) | {r['b']} ({r['b']/r['n']:.0%}) | "
                  f"{r['u']} ({r['u']/r['n']:.0%}) | {nb} |")
    for top, v in b_only.items():
        print(f"B-only {top}: {', '.join(v)}")
    toks = defaultdict(list)
    for i in ids:
        plan = B[i].get("plan") or [["?", 0, 0]] * len(B[i]["cand_tokens"])
        for (model, _, _), n in zip(plan, B[i]["cand_tokens"]):
            toks[model].append(n)
        toks["A (" + a.a + ")"].extend(A[i]["cand_tokens"])
    print("| candidates | n | median completion tok | p95 |")
    print("|---|---|---|---|")
    for model, xs in toks.items():
        xs = [x for x in xs if x]
        if xs:
            print(f"| {model} | {len(xs)} | {statistics.median(xs):.0f} | {p95(xs)} |")


if __name__ == "__main__":
    main()
