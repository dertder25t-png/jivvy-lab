"""Re-score saved rollouts with the dense GRPO reward (no LLM inference) and report per-task reward variance.
Usage: python screen_dense.py [results/train_screen_k4_v2.jsonl] [--workers 3]"""
import argparse, collections, json, statistics, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from reward_verifier import score  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rollouts", nargs="?", default=str(HERE / "results" / "train_screen_k4_v2.jsonl"))
    ap.add_argument("--tasks-dir", default="train_tasks"); ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    rows = [json.loads(l) for l in Path(a.rollouts).read_text().splitlines() if l.strip()]

    def one(r):
        d = score(HERE / a.tasks_dir / r["task"], r.get("files") or {}, completion_tokens=r["completion_tokens"],
                  timeout_s=40, tsc_timeout_s=30, dense=True, truncated=r.get("finish_reason") == "length")
        return r, d
    with ThreadPoolExecutor(a.workers) as ex:
        res = list(ex.map(one, rows))
    if a.out:
        Path(a.out).write_text("".join(json.dumps({"task": r["task"], "sample": r["sample"], "old_reward": r["reward"],
                                                   "old_tier": r["tier"], **d.to_dict()}) + "\n" for r, d in res))
    by = collections.defaultdict(list)
    for r, d in res:
        by[r["task"]].append((r["sample"], d))
    print(f"{'task':30} {'dense rewards (s0..s3)':34} {'std':>6} {'tiers'}")
    active = []
    for t in sorted(by):
        v = [d for _, d in sorted(by[t], key=lambda x: x[0])]
        rw = [d.reward for d in v]
        sd = statistics.pstdev(rw)
        active.append(sd > 0)
        print(f"{t[:30]:30} {str([round(x, 3) for x in rw]):34} {sd:6.3f} {','.join(d.tier for d in v)}")
    tiers = collections.Counter(d.tier for _, d in res)
    print(f"\nactive (std>0): {sum(active)}/{len(active)}   flat: {[t for t, a_ in zip(sorted(by), active) if not a_]}")
    print(f"mean dense reward {statistics.mean(d.reward for _, d in res):.3f}   tiers {dict(tiers)}")


if __name__ == "__main__":
    main()
