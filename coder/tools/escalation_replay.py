"""Escalation replay: would "fast first, slow only when the fast answer looks risky" beat both modes? CPU only, no model.

The add-on idea: run the plain answer (~15 s). Look at cheap signals that come from the code and the task text, not from
the model's own confidence: did the first answer fail tsc (the repair retry fired)? does the task text call for Node
runtime hazards (src/hazard.hazards)? Only when a signal fires, pay for the slow thinking mode on that task.

This tool replays that policy on result files you already have: one plain run and one think-inspect run over the same
tasks. For each policy it reports pass count, mean seconds per task (plain cost is always paid; escalated tasks also pay
the slow cost), how many tasks escalated, and paired flips vs plain.

The policies are FIXED below, chosen before looking at any numbers. Do not add policies or thresholds after seeing the
output on the frozen eval: that would be tuning on the test set. A policy that wins here still needs one labeled live
run (`--label`) before it counts.

Usage (laptop, from coder/):
  python tools/escalation_replay.py --plain results/20261205-0012_gemma4.jsonl \
      --slow results/20261203-0313_gemma4_think-inspect.jsonl [--json-out data/cache/escalation.json]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

DRAFT_KINDS = ("draft", "retry")


def load_rows(p: str) -> dict:
    rows = {}
    for line in Path(p).read_text().splitlines():
        if line.strip():
            r = json.loads(line)
            rows[r["id"]] = r
    return rows


def think_draft_secs(row: dict) -> float:
    """Model time of the thinking draft + its compile retry inside a think-inspect run (the probe/inspect turns excluded)."""
    secs = [c.get("secs") or 0 for c in row.get("calls") or [] if c.get("kind") in DRAFT_KINDS]
    return float(sum(secs)) if secs else float(row.get("seconds") or 0)


def slow_outcome(row: dict, stage: str) -> tuple:
    """(passed, seconds) for the slow mode. stage 'think': the thinking draft alone; 'think-inspect': the full mode."""
    if stage == "think":
        return bool(row.get("base_passed")), think_draft_secs(row)
    return bool(row["passed"]), float(row.get("seconds") or 0)


def signals(plain_row: dict, task: dict | None) -> dict:
    """Cheap, model-free escalation signals for one task."""
    hz = []
    if task is not None:
        from src.hazard import hazards
        hz = hazards(task)
    return dict(tsc=bool(plain_row.get("repaired")), hazard=bool(hz))


# name -> (signal rule or None = never / "all" = always, slow stage)
POLICIES = {
    "plain": (None, None),
    "always think": ("all", "think"),
    "always think-inspect": ("all", "think-inspect"),
    "tsc -> think": (lambda s: s["tsc"], "think"),
    "tsc -> think-inspect": (lambda s: s["tsc"], "think-inspect"),
    "tsc|hazard -> think": (lambda s: s["tsc"] or s["hazard"], "think"),
    "tsc|hazard -> think-inspect": (lambda s: s["tsc"] or s["hazard"], "think-inspect"),
}


def replay(plain: dict, slow: dict, tasks: dict) -> tuple:
    ids = sorted(set(plain) & set(slow))
    sig = {i: signals(plain[i], tasks.get(i)) for i in ids}
    out = {}
    for name, (rule, stage) in POLICIES.items():
        passed, secs, esc, fixed, broken = 0, 0.0, 0, 0, 0
        for i in ids:
            p_ok, p_s = bool(plain[i]["passed"]), float(plain[i].get("seconds") or 0)
            if rule is None:
                ok, s = p_ok, p_s
            elif rule == "all":
                ok, s = slow_outcome(slow[i], stage)
                esc += 1
            elif rule(sig[i]):
                s_ok, s_s = slow_outcome(slow[i], stage)
                ok, s = s_ok, p_s + s_s
                esc += 1
            else:
                ok, s = p_ok, p_s
            passed += ok
            secs += s
            fixed += ok and not p_ok
            broken += p_ok and not ok
        out[name] = dict(passed=passed, n=len(ids), s_per_task=round(secs / max(1, len(ids)), 1),
                         escalated=esc, fixed=fixed, broken=broken)
    # upper bound only (needs hidden tests to pick): never a policy
    out["oracle plain|think-inspect (bound)"] = dict(
        passed=sum(bool(plain[i]["passed"]) or bool(slow[i]["passed"]) for i in ids), n=len(ids))
    fired = dict(tsc=sum(s["tsc"] for s in sig.values()), hazard=sum(s["hazard"] for s in sig.values()),
                 either=sum(s["tsc"] or s["hazard"] for s in sig.values()))
    return out, fired


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--plain", required=True, help="results jsonl of a plain run (repair_retry on)")
    ap.add_argument("--slow", required=True, help="results jsonl of a --arch think-inspect run, same tasks")
    ap.add_argument("--json-out")
    a = ap.parse_args()
    from src.eval import load_tasks
    tasks = {t["id"]: t for t in load_tasks()}
    res, fired = replay(load_rows(a.plain), load_rows(a.slow), tasks)
    print(f"signals fired: tsc {fired['tsc']}, hazard {fired['hazard']}, either {fired['either']}")
    print(f"{'policy':<36}{'pass':>6}{'s/task':>8}{'escal.':>8}{'+fix':>6}{'-brk':>6}")
    for name, r in res.items():
        print(f"{name:<36}{r['passed']:>4}/{r['n']:<3}{r.get('s_per_task', ''):>6}"
              f"{r.get('escalated', ''):>8}{r.get('fixed', ''):>6}{r.get('broken', ''):>6}")
    print("Diagnostic replay on the frozen eval: not a score. A winning policy needs one labeled live run.")
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(dict(policies=res, fired=fired), indent=2))


if __name__ == "__main__":
    main()
