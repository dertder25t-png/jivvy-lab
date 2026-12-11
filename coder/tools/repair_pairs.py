"""Zero-cost first test of diff-distilled compiler repair: no model calls, no GPU.

Reads finished eval result files (results/*.jsonl from plain runs, where repair_retry is on) and answers:
  - how often the first answer failed tsc and got the one compiler-feedback retry,
  - how often that retry fixed it (full pass / compiles but fails tests / still fails tsc),
  - how big the fix was (changed lines vs the draft),
  - how many (draft, fixed) pairs exist, per run and across runs.

Pairs come from the FROZEN eval tasks, so they are written with trainable=false. They measure the
idea; they must never be used to train an adapter that is then scored on the same eval.

Usage (on the laptop, from coder/):
  python tools/repair_pairs.py results/20261202-2054_gemma4.jsonl results/20261205-0012_gemma4.jsonl
  python tools/repair_pairs.py results/...jsonl --recheck-tsc      # also re-run tsc on draft + fix (CPU)
  python tools/repair_pairs.py ... --pairs-out data/cache/repair_pairs_eval.jsonl --json-out summary.json
"""
import argparse
import difflib
import json
import re
import statistics as st
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.eval import extract_code, load_tasks  # noqa: E402

TSC_CODE = re.compile(r"error (TS\d+)")


def draft_and_fix(row: dict):
    """(draft_code, fixed_code) for a row whose answer went through one repair turn, else None.
    Plain/stream runs: calls[0].text is the first answer, row["code"] is the repaired one.
    cond-think768 runs: the draft is saved as draft_code."""
    if not row.get("repaired"):
        return None
    if row.get("draft_code") is not None:
        return row["draft_code"], row["code"]
    calls = row.get("calls") or []
    if len(calls) < 2 or not calls[0].get("text") or row.get("code") is None:
        return None
    return extract_code(calls[0]["text"]), row["code"]


def outcome(row: dict) -> str:
    """What the repaired answer achieved under grading (tsc with the test file, then vitest)."""
    if row["passed"]:
        return "fixed"                      # full pass: a gold pair
    if row.get("category") in ("test-fail", "timeout"):
        return "compiles"                   # tsc clean, behaviour still wrong: a tsc-only pair
    return "still-broken"                   # type-error / missing-export after the retry


def line_diff(a: str, b: str) -> dict:
    al, bl = a.splitlines(), b.splitlines()
    sm = difflib.SequenceMatcher(a=al, b=bl, autojunk=False)
    changed = sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != "equal")
    hunks = sum(tag != "equal" for tag, *_ in sm.get_opcodes())
    return dict(changed_lines=changed, hunks=hunks, fix_lines=len(bl),
                changed_frac=round(changed / max(1, len(bl)), 3))


def recheck(task: dict, draft: str, fix: str) -> dict:
    from src.eval import compile_alone
    d, f = compile_alone(task, draft, max_lines=50), compile_alone(task, fix, max_lines=50)
    return dict(draft_tsc_codes=TSC_CODE.findall(d), fix_tsc_clean=not f, fix_tsc_codes=TSC_CODE.findall(f))


def analyse(runs: dict, tasks: dict, do_recheck=False):
    """runs: {name: [rows]}. Returns (summary, pairs)."""
    pairs, per_run = [], {}
    for name, rows in runs.items():
        trig = [r for r in rows if r.get("repaired")]
        oc = Counter()
        for r in trig:
            got = draft_and_fix(r)
            o = outcome(r)
            oc[o] += 1
            if not got:
                oc["no-text"] += 1
                continue
            draft, fix = got
            p = dict(id=r["id"], run=name, topic=r.get("topic"), outcome=o, source="eval-frozen",
                     trainable=False, draft_code=draft, fix_code=fix, **line_diff(draft, fix))
            if do_recheck and r["id"] in tasks:
                p.update(recheck(tasks[r["id"]], draft, fix))
            pairs.append(p)
        n = len(rows)
        per_run[name] = dict(
            tasks=n, passed=sum(r["passed"] for r in rows),
            first_answer_pass=sum(bool(r.get("first_pass")) for r in rows),
            repair_triggered=len(trig), fixed=oc["fixed"], compiles_only=oc["compiles"],
            still_broken=oc["still-broken"], missing_text=oc["no-text"],
            rescue_rate=round(oc["fixed"] / len(trig), 3) if trig else None,
            tsc_fix_rate=round((oc["fixed"] + oc["compiles"]) / len(trig), 3) if trig else None)
    ok = [p for p in pairs if p["outcome"] != "still-broken"]
    by_task = {}
    for p in pairs:
        by_task.setdefault(p["id"], []).append(p["outcome"])
    summary = dict(
        runs=per_run,
        pairs_total=len(pairs),
        pairs_fixed=sum(p["outcome"] == "fixed" for p in pairs),
        pairs_compiles_only=sum(p["outcome"] == "compiles" for p in pairs),
        unique_tasks_fixed=sorted({p["id"] for p in pairs if p["outcome"] == "fixed"}),
        tasks_fixed_in_every_run=sorted(t for t, os in by_task.items()
                                        if len(os) == len(runs) and all(o == "fixed" for o in os)),
        median_changed_lines=st.median(p["changed_lines"] for p in ok) if ok else None,
        median_changed_frac=st.median(p["changed_frac"] for p in ok) if ok else None,
        trainable_pairs=0,  # eval-derived pairs never count toward the training gate
        by_topic=dict(Counter(f"{p['topic']}:{p['outcome']}" for p in pairs)),
    )
    if do_recheck:
        summary["draft_error_codes"] = dict(Counter(c for p in pairs for c in set(p.get("draft_tsc_codes", []))).most_common(12))
    return summary, pairs


def table(summary: dict) -> str:
    rows = ["| run | pass | first answer | repair fired | fixed (full pass) | compiles, tests fail | still tsc errors | rescue rate |",
            "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name, r in summary["runs"].items():
        rows.append(f"| {name} | {r['passed']}/{r['tasks']} | {r['first_answer_pass']} | {r['repair_triggered']} | "
                    f"{r['fixed']} | {r['compiles_only']} | {r['still_broken']} | {r['rescue_rate']} |")
    rows.append(f"\npairs: {summary['pairs_fixed']} gold (full pass) + {summary['pairs_compiles_only']} tsc-only, "
                f"{len(summary['unique_tasks_fixed'])} distinct tasks fixed, {len(summary['tasks_fixed_in_every_run'])} fixed in every run; "
                f"median fix = {summary['median_changed_lines']} changed lines ({summary['median_changed_frac']} of the answer). "
                "Trainable pairs: 0 (all from the frozen eval).")
    return "\n".join(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("results", nargs="+", help="results/*.jsonl files from plain runs")
    ap.add_argument("--recheck-tsc", action="store_true", help="re-run tsc on each draft and fix (CPU, inside the memory fence)")
    ap.add_argument("--pairs-out", help="write the pairs here (keep it out of git: eval solutions)")
    ap.add_argument("--json-out", help="write the summary here")
    a = ap.parse_args(argv)
    if a.recheck_tsc:
        from src import guard
        guard.ensure_capped(4)
    runs = {Path(f).stem: [json.loads(l) for l in Path(f).read_text().splitlines() if l.strip()] for f in a.results}
    tasks = {t["id"]: t for t in load_tasks()} if a.recheck_tsc else {}
    summary, pairs = analyse(runs, tasks, a.recheck_tsc)
    print(table(summary))
    if a.pairs_out:
        Path(a.pairs_out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.pairs_out).write_text("".join(json.dumps(p) + "\n" for p in pairs))
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(summary, indent=1))
    return summary


if __name__ == "__main__":
    main()
