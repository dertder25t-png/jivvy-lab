"""Phase 3: from baseline rollouts keep tasks with 10%-80% pass rate; per task pick the shortest verified (reward>=1.0) sample."""
import json, sys
from collections import defaultdict
from pathlib import Path
H = Path(__file__).resolve().parent
src = Path(sys.argv[1]) if len(sys.argv) > 1 else H / "results" / "baseline.jsonl"
rows = [json.loads(l) for l in src.read_text().splitlines() if l.strip()]
by = defaultdict(list)
for r in rows: by[r["task"]].append(r)
winners, summary = [], []
for t, rs in sorted(by.items()):
    rate = sum(r["reward"] >= 1.0 for r in rs) / len(rs)
    mined = 0.10 <= rate <= 0.80
    passing = [r for r in rs if r["reward"] >= 1.0]
    if mined and passing:
        w = min(passing, key=lambda r: r["completion_tokens"] or 10**9)
        task = json.loads((H / "tasks" / t / "task.json").read_text())
        winners.append({"task": t, "prompt": task["prompt"], "completion_files": w["files"], "reward": w["reward"],
                        "completion_tokens": w["completion_tokens"], "pass_rate": rate, "n_samples": len(rs)})
    summary.append((t, rate, mined))
(H / "results" / "rft_winners.jsonl").write_text("".join(json.dumps(w) + "\n" for w in winners))
for t, rate, mined in summary:
    tag = "mined" if mined else ("saturated (>80%)" if rate > 0.8 else "no signal (<10%)")
    print(f"{t:22} pass_rate={rate:.2f} {tag}")
print(f"RFT pairs harvested: {len(winners)} -> results/rft_winners.jsonl")
