"""Offline mix-ratio evaluation: plain candidates (data/frozen8) vs nudged candidates (data/frozen_cand1), same slot plan
(slots 0..3 = temp 0 / .7 / .7 / .7, seeds None/1/2/3). NO LLM calls; hidden results only grade (diagnostic).

  python tools/mix_eval.py [--b data/frozen_cand1] [--workers 1]

Why a view dir: freezes generate their own self-test suites (temp 0 is not bit-reproducible under batching: 23/200 suites were
identical between two freezes), so candidates from two freezes are re-scored under ONE shared suite set: frozen8's suites and
drivers. The view dir data/cache/cand1v holds the nudged candidates + frozen8's suites/drivers (git-ignored).
A mix with m plain slots is averaged over all C(4, m) choices of WHICH slots are plain (so temp-0 slot placement is not cherry-picked).
Null for "plain": every 4-subset made of cand0 + 3 of frozen8's other 7 candidates.
"""
import argparse
import importlib.util
import itertools
import json
import math
import random
import shutil
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src import guard  # noqa: E402

guard.ensure_capped()
from src import eval as ev  # noqa: E402

spec = importlib.util.spec_from_file_location("pickers", ROOT / "tools" / "pickers.py")
pk = importlib.util.module_from_spec(spec)
sys.modules["pickers"] = pk
spec.loader.exec_module(pk)

A_DIR = ROOT / "data" / "frozen8"


def build_view(b: Path, view: Path):
    """nudged candidates from b, suites/drivers from frozen8, meta (hidden results, tokens) from b."""
    for d in sorted(b.iterdir()):
        v = view / d.name
        if (v / "meta.json").exists():
            continue
        v.mkdir(parents=True, exist_ok=True)
        for f in d.glob("cand*"):
            shutil.copy(f, v / f.name)
        for n in ("suite_a.raw.txt", "suite_b.raw.txt", "drivers.raw.txt"):
            shutil.copy(A_DIR / d.name / n, v / n)
        shutil.copy(d / "meta.json", v / "meta.json")


def sign_p(g, l):
    n = g + l
    if n == 0:
        return 1.0
    k = max(g, l)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k, n + 1)) / 2 ** n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--b", default="data/frozen_cand1")
    ap.add_argument("--out", default="logs/ceiling/mix_eval.json")
    a = ap.parse_args()
    b_dir = ROOT / a.b
    view = ROOT / "data" / "cache" / "cand1v"
    build_view(b_dir, view)
    tasks = [t for t in ev.load_tasks() if t["status"] == "ready"]
    FA, FB = {}, {}
    for i, t in enumerate(tasks, 1):
        FA[t["id"]] = pk.features(t, k=8, frozen=A_DIR)
        FB[t["id"]] = pk.features(t, k=4, frozen=view)
        print(f"[{i}/{len(tasks)}] {t['id']} features ready", flush=True)
    ma = {t["id"]: json.loads((A_DIR / t["id"] / "meta.json").read_text()) for t in tasks}
    mb = {t["id"]: json.loads((b_dir / t["id"] / "meta.json").read_text()) for t in tasks}
    ids = [t["id"] for t in tasks]

    def pool(tid, src):   # src: tuple of 'a'/'b' per slot 0..3  -> (cands, hidden, tokens)
        c, h, tk = [], [], 0
        for s, x in enumerate(src):
            f = FA[tid] if x == "a" else FB[tid]
            c.append(f["cands"][s]); h.append(f["hidden"][s]); tk += (ma if x == "a" else mb)[tid]["cand_tokens"][s]
        return c, h, tk

    def evaluate(cands_hidden_tokens):
        out = {"oracle": 0, "C": 0, "D": 0, "mbr": 0, "tokens": 0.0, "orc_set": set()}
        for tid, (c, h, tk) in cands_hidden_tokens.items():
            if any(h):
                out["oracle"] += 1
                out["orc_set"].add(tid)
            out["C"] += bool(h[pk.METHODS["nofilter+selftest_C"](c)[0]])
            out["D"] += bool(h[pk.METHODS["filter+selftest_D"](c)[0]])
            out["mbr"] += bool(h[pk.METHODS["mbr (nofilter)"](c)[0]])
            out["tokens"] += tk / len(ids)
        return out

    base = evaluate({tid: pool(tid, "aaaa") for tid in ids})   # frozen8 slots 0-3 as frozen (the 31% set)
    # plain null: cand0 + any 3 of frozen8's other 7
    null = []
    for comb in itertools.combinations(range(1, 8), 3):
        idx = (0,) + comb
        d = {}
        for tid in ids:
            f = FA[tid]
            d[tid] = ([f["cands"][j] for j in idx], [f["hidden"][j] for j in idx], sum(ma[tid]["cand_tokens"][j] for j in idx))
        null.append(evaluate(d))
    nm = lambda key: (st.mean(x[key] for x in null), st.pstdev(x[key] for x in null))  # noqa: E731
    print(f"\nplain null (35 subsets: cand0 + 3 of 7): oracle {nm('oracle')[0]:.1f} +/- {nm('oracle')[1]:.1f} | self-test C {nm('C')[0]:.1f} +/- {nm('C')[1]:.1f} | "
          f"filter+selftest D {nm('D')[0]:.1f} +/- {nm('D')[1]:.1f} | MBR {nm('mbr')[0]:.1f} +/- {nm('mbr')[1]:.1f} | tokens/task {nm('tokens')[0]:.0f}")
    print(f"frozen8 slots 0-3 as frozen: oracle {base['oracle']}, C {base['C']}, D {base['D']}, MBR {base['mbr']}\n")
    print("| mix (plain + cand1) | oracle mean [min-max over slot choices] | vs plain null mean | paired vs frozen8 k=4 (+gained / -lost, mean) | self-test C | filter+selftest D | MBR | tokens/task |")
    print("|---|---|---|---|---|---|---|---|")
    rows = {}
    for m in (4, 3, 2, 1, 0):
        res = []
        for plain_slots in itertools.combinations(range(4), m):
            src = tuple("a" if s in plain_slots else "b" for s in range(4))
            r = evaluate({tid: pool(tid, src) for tid in ids})
            r["gain"] = len(r["orc_set"] - base["orc_set"])
            r["lost"] = len(base["orc_set"] - r["orc_set"])
            r["src"] = "".join(src)
            res.append(r)
        mean = lambda k: st.mean(x[k] for x in res)  # noqa: E731
        rows[m] = dict(oracle=mean("oracle"), omin=min(x["oracle"] for x in res), omax=max(x["oracle"] for x in res), gain=mean("gain"),
                       lost=mean("lost"), C=mean("C"), D=mean("D"), mbr=mean("mbr"), tokens=mean("tokens"), n=len(res))
        r_ = rows[m]
        print(f"| {m} plain + {4 - m} cand1 | {r_['oracle']:.1f} [{r_['omin']}-{r_['omax']}] | {r_['oracle'] - nm('oracle')[0]:+.1f} | +{r_['gain']:.1f} / -{r_['lost']:.1f} | "
              f"{r_['C']:.1f} | {r_['D']:.1f} | {r_['mbr']:.1f} | {r_['tokens']:.0f} |")
    # 400 paired slot trials (same temp, same seed, same slot; only the nudge differs)
    print("\nPaired single-candidate trials (plain vs cand1 nudge, same slot/temp/seed):")
    G = L = 0
    for s in range(4):
        g = sum(FB[t]["hidden"][s] and not FA[t]["hidden"][s] for t in ids)
        l = sum(FA[t]["hidden"][s] and not FB[t]["hidden"][s] for t in ids)
        G, L = G + g, L + l
        pa, pb = sum(FA[t]["hidden"][s] for t in ids), sum(FB[t]["hidden"][s] for t in ids)
        print(f"  slot {s} ({'temp 0' if s == 0 else 'temp .7 seed %d' % s}): plain {pa} -> nudged {pb}  (+{g} / -{l}, sign p={sign_p(g, l):.3f})")
    pa = sum(sum(FA[t]["hidden"][:4]) for t in ids); pb = sum(sum(FB[t]["hidden"]) for t in ids)
    print(f"  all 400 trials: plain {pa} -> nudged {pb} (+{G} / -{L}, sign p={sign_p(G, L):.4f})")
    for tp in ("typescript", "react", "node"):
        s_ = [t for t in ids if FA[t]["topic"] == tp]
        g = sum(FB[t]["hidden"][s] and not FA[t]["hidden"][s] for t in s_ for s in range(4))
        l = sum(FA[t]["hidden"][s] and not FB[t]["hidden"][s] for t in s_ for s in range(4))
        print(f"  {tp} ({len(s_)} tasks x 4): +{g} / -{l}, sign p={sign_p(g, l):.3f}")
    extra(ids, FA, FB, pool, evaluate, null, b_dir)
    Path(ROOT / a.out).write_text(json.dumps({"null": {k: nm(k) for k in ("oracle", "C", "D", "mbr", "tokens")}, "base": {k: base[k] for k in ("oracle", "C", "D", "mbr")},
                                              "mixes": rows, "trials": {"gained": G, "lost": L}}, indent=1))


def extra(ids, FA, FB, pool, evaluate, null, b_dir):
    """Flips vs the plain null (averaged over its 35 subsets), task-clustered sign-flip tests, same-request replication."""
    rng = random.Random(0)

    def flip_p(d, n=100000):   # two-sided sign-flip permutation test on per-task differences
        nz = [x for x in d if x]
        obs = abs(sum(nz))
        return (1 + sum(abs(sum(x if rng.random() < 0.5 else -x for x in nz)) >= obs - 1e-9 for _ in range(n))) / (n + 1)

    def picked(c, h, m):
        return bool(h[pk.METHODS[m](c)[0]])

    print("\n| mix (plain + cand1) | oracle flips vs plain null (+gained / -lost, mean over null subsets and slot choices) | picker C minus null: tasks, p | filter+D minus null: tasks, p |")
    print("|---|---|---|---|")
    methods = {"C": "nofilter+selftest_C", "D": "filter+selftest_D"}
    nullpick = {k: {t: 0.0 for t in ids} for k in methods}
    for comb in itertools.combinations(range(1, 8), 3):
        for t in ids:
            c = [FA[t]["cands"][j] for j in (0,) + comb]
            h = [FA[t]["hidden"][j] for j in (0,) + comb]
            for k, m in methods.items():
                nullpick[k][t] += picked(c, h, m) / 35
    for m in (3, 2, 1, 0):
        srcs = [tuple("a" if s in ps else "b" for s in range(4)) for ps in itertools.combinations(range(4), m)]
        res = [evaluate({t: pool(t, src) for t in ids}) for src in srcs]
        g = st.mean(len(r["orc_set"] - n["orc_set"]) for r in res for n in null)
        l = st.mean(len(n["orc_set"] - r["orc_set"]) for r in res for n in null)
        cells = []
        for k, meth in methods.items():
            d = []
            for t in ids:
                v = st.mean(picked(*pool(t, src)[:2], meth) for src in srcs)
                d.append(v - nullpick[k][t])
            cells.append(f"{sum(d):+.1f}, p={flip_p(d):.3f}")
        print(f"| {m} + {4 - m} | +{g:.1f} / -{l:.1f} | {cells[0]} | {cells[1]} |")
    print("\nTask-clustered test on single-candidate passes (per task: nudged passes of 4 minus plain passes of 4):")
    for tp in ("all", "typescript", "react", "node"):
        d = [sum(FB[t]["hidden"]) - sum(FA[t]["hidden"][:4]) for t in ids if tp == "all" or FA[t]["topic"] == tp]
        print(f"  {tp}: net {sum(d):+d} of {4 * len(d)} trials, sign-flip p={flip_p(d):.3f}")
    strat = ROOT / "data" / "frozen_strat"
    if strat.exists():
        same = n_pass_s = n_pass_b = g = l = 0
        for t in ids:
            f1, f2 = next((strat / t).glob("cand1.ts*")), next((b_dir / t).glob("cand1.ts*"))
            same += f1.read_text() == f2.read_text()
            h1 = json.loads((strat / t / "meta.json").read_text())["cand_hidden"][1]
            h2 = json.loads((b_dir / t / "meta.json").read_text())["cand_hidden"][1]
            n_pass_s, n_pass_b, g, l = n_pass_s + h1, n_pass_b + h2, g + (h2 and not h1), l + (h1 and not h2)
        print(f"\nSame request twice (slot 1, cand1 nudge, temp .7 seed 1; frozen_strat vs {b_dir.name}): identical code on {same}/{len(ids)} tasks; "
              f"passes {n_pass_s} vs {n_pass_b} (+{g} / -{l})")


if __name__ == "__main__":
    main()
