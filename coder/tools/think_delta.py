"""Think-delta distillation: teach the fast (no-thinking) answer what the slow mode changes. Prep for GPU work.

Why: in the night-4 think-inspect run, the thinking draft (budget 768) + one compile retry already scored 68/100;
probe + inspect added only +2. So most of the 63 -> 70 gain comes from thinking before writing. If the plain answer
could write what the thinking answer writes, we get most of 70% at ~15 s/task.

What is new vs. prior work (System 2 distillation, Yu et al. 2024; ThinkSwitch arXiv 2606.01080; masked
self-distillation arXiv 2607.22629, which uses a uniform per-token loss): the loss here counts only the tokens where the
slow answer DIFFERS from the fast answer to the same prompt (src/diffmask.py), and a pair is kept only when the slow
answer is execution-checked (tsc clean + its own runtime probe ran clean). Tokens the fast mode already gets right get
no gradient, so a small LoRA spends its capacity on the decisions thinking changes.

Two steps on the shared NON-eval task pool (data/mining/pool.jsonl, grown by tools/expand_tasks.py and screened by
src/mining.EvalGuard; the frozen eval is never a training source):
  mine     for each pool task: the plain draft (+tsc retry) and the think-inspect answer. Needs the GPU server.
  pairs    CPU only: keep (prompt, fast answer, slow answer) where the slow answer compiles, its probe ran clean,
           and the two answers differ. Writes pairs for setup/train_unit.sh + src/diffmask.py.

Usage (laptop, from coder/; gen server up for mine; pool from setup/overnight_mine.sh or tools/expand_tasks.py):
  python tools/think_delta.py mine --model gemma4 --limit 30        # quick yield check
  python tools/think_delta.py pairs
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "coder"))

# ---------------------------------------------------------------- step 1: mine fast + slow answers (GPU)

def cmd_mine(a):
    from types import SimpleNamespace
    from src import moonshot
    from src.guard import ensure_capped
    ensure_capped()
    from src import mining
    guard = mining.EvalGuard()
    tasks = [json.loads(x) for x in Path(a.tasks).read_text().splitlines() if x.strip()]
    tasks = [t for t in tasks if not guard.why(t)]          # same eval guard as the diff-repair miner
    if a.limit:
        tasks = tasks[:a.limit]
    done = set()
    out = Path(a.out)
    if out.exists():
        done = {json.loads(x)["id"] for x in out.read_text().splitlines() if x.strip()}
    ns = SimpleNamespace(arch="think-inspect", model=a.model, think_sampling="greedy", budget=768)
    with out.open("a") as f:
        for t in tasks:
            if t["id"] in done:
                continue
            fast = moonshot.draft(t, a.model)
            code, info = moonshot.solve(t, ns)
            f.write(json.dumps(dict(
                id=t["id"], topic=t["topic"], task=t,
                fast_code=fast["code"], fast_compiles=not fast["errors"], fast_s=fast["llm_s"],
                slow_code=code, slow_draft_code=(info.get("stage_codes") or {}).get("base"),
                slow_compiles=not moonshot.compile_alone(t, code), verdict=info.get("verdict"),
                probe_clean=_probe_clean(t, code, info), slow_s=info.get("seconds"))) + "\n")
            f.flush()


def _probe_clean(t, code: str, info: dict) -> bool | None:
    """Re-run the slow mode's own probe against its FINAL answer (inside solve() it only ran on the draft).
    True if it loaded and every probe finished without an error / unhandled rejection. None for type-only tasks."""
    from src import moonshot
    if not info.get("probe"):
        return None
    return moonshot.clean_run(moonshot.run_probe(t, code, info["probe"], "final"))


# ---------------------------------------------------------------- step 2: pairs (CPU)

def keep_pair(row: dict, require_probe: bool = True) -> tuple[bool, str]:
    if row["id"].lower().startswith(("ts-", "react-", "node-")) or row.get("task", {}).get("status") == "ready":
        return False, "eval-like id"
    if not row.get("slow_compiles"):
        return False, "slow does not compile"
    if require_probe and row.get("probe_clean") is False:
        return False, "slow probe crashed"
    if row.get("verdict") == "rejected":
        return False, "inspect rejected"
    if _norm(row["slow_code"]) == _norm(row["fast_code"]):
        return False, "same answer"
    return True, "kept"


def _norm(code: str) -> str:
    return "\n".join(line.rstrip() for line in (code or "").strip().splitlines())


def cmd_pairs(a):
    import difflib
    from collections import Counter
    rows = [json.loads(x) for x in Path(a.mined).read_text().splitlines() if x.strip()]
    why, kept = Counter(), []
    for r in rows:
        ok, reason = keep_pair(r, not a.no_probe)
        why[reason] += 1
        if ok:
            fl, sl = r["fast_code"].splitlines(), r["slow_code"].splitlines()
            sm = difflib.SequenceMatcher(a=fl, b=sl, autojunk=False)
            changed = sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != "equal")
            kept.append(dict(id=r["id"], topic=r["topic"], task=r["task"], draft=r["fast_code"], target=r["slow_code"],
                             changed_line_frac=round(changed / max(1, len(sl)), 3), trainable=True,
                             fast_compiles=r.get("fast_compiles")))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text("".join(json.dumps(k) + "\n" for k in kept))
    fr = sorted(k["changed_line_frac"] for k in kept)
    print(f"{len(kept)}/{len(rows)} pairs kept; reasons: {dict(why)}")
    if fr:
        print(f"median changed-line fraction {fr[len(fr) // 2]:.2f} (gate: <= 0.35 for the diff mask to matter)")
    print("Gate: >= 150 pairs before any training run (same as DIFF_REPAIR_PLAN gate B).")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mine")
    m.add_argument("--tasks", default="data/mining/pool.jsonl")
    m.add_argument("--limit", type=int, default=0)
    m.add_argument("--out", default="data/cache/think_delta_mined.jsonl")
    m.add_argument("--model", default="gemma4")
    q = sub.add_parser("pairs")
    q.add_argument("--mined", default="data/cache/think_delta_mined.jsonl")
    q.add_argument("--out", default="data/cache/think_delta_pairs.jsonl")
    q.add_argument("--no-probe", action="store_true", help="also keep pairs whose probe crashed")
    a = ap.parse_args()
    {"mine": cmd_mine, "pairs": cmd_pairs}[a.cmd](a)


if __name__ == "__main__":
    main()
