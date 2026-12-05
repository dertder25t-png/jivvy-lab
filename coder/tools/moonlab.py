"""Phase 2 lab (diagnostic, never a stat-sheet row): run-and-inspect, thinking-draft + inspect, and differential synthesis on
the SAME drafts and the SAME probe, so every difference between them is paired.   Needs a Gemma server with --jinja, -c 16384.
  python tools/moonlab.py <out.jsonl> --ids id,id,... [--think-sampling greedy|card] [--reuse earlier_lab.jsonl]
--reuse takes both drafts and the probe code from an earlier lab file (only the later turns are re-run).
Hidden tests grade the stages only after all model calls for the task are finished.
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src import eval as ev, llm, moonshot as m, telemetry  # noqa: E402
from src.guard import ensure_capped  # noqa: E402
from src.tdd import is_type_only  # noqa: E402

MODEL = "gemma4"


def reused(t, code, calls, wall):
    lang = "tsx" if t["topic"] == "react" else "ts"
    return dict(code=code, answer=f"```{lang}\n{code.strip()}\n```", errors=ev.compile_alone(t, code), calls=calls, wall=wall,
                repaired=len(calls) > 1)


def lab(t, samp, old):
    if old:
        d1 = reused(t, old["codes"]["base"], old["calls"]["base"], old["t_base"])
        d2 = reused(t, old["codes"]["draft2"], old["calls"]["draft2"], old["t_draft2"])
    else:
        d1 = m.draft(t, MODEL)
        d2 = m.draft(t, MODEL, m.DIFF_BUDGET, samp)
    probe = r1 = r2 = B = H = fix = None
    p_s = 0
    if not is_type_only(t):
        if old and old["probe"]:
            probe, p_s = dict(body=old["probe"]), old["t_probe_gen"]
        else:
            probe = m.make_probe(t, MODEL)
            p_s = probe["meta"]["secs"]
        probe, (r1, r2), fix = m.probed(t, MODEL, probe, [d1, d2])
        B = m.inspect(t, MODEL, d1, probe, r1, samp)
        H = m.inspect(t, MODEL, d2, probe, r2, samp)
    C = m.probe_both(t, MODEL, d1, d2, probe, r1, r2, samp)
    codes = {"base": d1["code"], "draft2": d2["code"], "inspect": B["code"] if B else d1["code"],
             "tinspect": H["code"] if H else d2["code"], "diff": C["code"]}
    graded = {}
    for c in codes.values():
        if c not in graded:
            graded[c] = ev.run_tests_cat(t, c)
    f_s = fix["meta"]["secs"] if fix else 0
    r1_s, r2_s = (r1 or {}).get("wall", 0), (r2 or {}).get("wall", 0)
    syn = C["synth"]
    return dict(
        id=t["id"], topic=t["topic"],
        passed={k: graded[c][0] for k, c in codes.items()}, error={k: graded[c][1] for k, c in codes.items()},
        t_base=d1["wall"], t_draft2=d2["wall"], t_probe_gen=round(p_s + f_s, 2), t_run1=r1_s, t_run2=r2_s,
        t_inspect=B["wall"] if B else 0, t_tinspect=H["wall"] if H else 0, t_synth=syn["wall"] if syn else 0,
        inspect_s=round(d1["wall"] + p_s + f_s + r1_s + (B["wall"] if B else 0), 2),
        tinspect_s=round(d2["wall"] + p_s + f_s + r2_s + (H["wall"] if H else 0), 2),
        diff_s=round(d1["wall"] + d2["wall"] + p_s + f_s + r1_s + r2_s + (syn["wall"] if syn else 0), 2),
        verdict=B["verdict"] if B else "type-only", tverdict=H["verdict"] if H else "type-only",
        diff_verdict=C["verdict"], agreed=C["agreed"], probe_fixed=bool(fix),
        probe_broken=bool(r1 and r1["load_error"] and r2 and r2["load_error"]),
        calls=dict(base=d1["calls"], draft2=d2["calls"], probe=([probe["meta"]] if probe and "meta" in probe else []),
                   probe_fix=[fix["meta"]] if fix else [], inspect=B["calls"] if B else [],
                   tinspect=H["calls"] if H else [], synth=syn["calls"] if syn else []),
        codes=codes, probe=probe and probe["body"], probe_d1=r1 and m.render(r1), probe_d2=r2 and m.render(r2),
        inspect_reply=B["reply"] if B else None, tinspect_reply=H["reply"] if H else None)


ARMS = [("base", "t_base", None), ("draft2", "t_draft2", None), ("inspect", "inspect_s", "verdict"),
        ("tinspect", "tinspect_s", "tverdict"), ("diff", "diff_s", "diff_verdict")]


def summary(rows):
    n = len(rows)
    print(f"\n{n} tasks (flips are against the plain base draft)")
    for arm, secs, verdict in ARMS:
        up = sum(r["passed"][arm] and not r["passed"]["base"] for r in rows)
        down = sum(r["passed"]["base"] and not r["passed"][arm] for r in rows)
        v = {x: sum(r[verdict] == x for r in rows) for x in sorted({r[verdict] for r in rows})} if verdict else ""
        print(f"  {arm:<9} {sum(r['passed'][arm] for r in rows)}/{n}  {sum(r[secs] for r in rows) / n:.1f} s  (+{up}/-{down})  {v}")
    print(f"  oracle(2 drafts) {sum(r['passed']['base'] or r['passed']['draft2'] for r in rows)}/{n}  "
          f"agreement {sum(r['agreed'] is True for r in rows)}/{n}  probes fixed {sum(r['probe_fixed'] for r in rows)}, "
          f"still broken {sum(r['probe_broken'] for r in rows)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--ids", required=True)
    ap.add_argument("--think-sampling", default="greedy", choices=["greedy", "card"])
    ap.add_argument("--reuse")
    a = ap.parse_args()
    keys = a.ids.split(",")
    tasks = [t for t in ev.load_tasks() if t["status"] == "ready" and any(t["id"].startswith(k) for k in keys)]
    old = {r["id"]: r for r in map(json.loads, Path(a.reuse).read_text().splitlines())} if a.reuse else {}
    print(telemetry.get().describe())
    rows = []
    out = Path(a.out)
    out.write_text("")
    for t in tasks:
        llm.require_up(MODEL)
        t0 = time.time()
        r = lab(t, a.think_sampling, old.get(t["id"]))
        rows.append(r)
        with out.open("a") as f:
            f.write(json.dumps(r) + "\n")
        p = r["passed"]
        print(f"{r['id'][:30]:<30} base {int(p['base'])} d2 {int(p['draft2'])} inspect {int(p['inspect'])} ({r['verdict']}) "
              f"tinspect {int(p['tinspect'])} ({r['tverdict']}) diff {int(p['diff'])} ({r['diff_verdict']})"
              f"{' probe-fixed' if r['probe_fixed'] else ''}  {time.time() - t0:.0f}s", flush=True)
    summary(rows)


if __name__ == "__main__":
    ensure_capped()
    main()
