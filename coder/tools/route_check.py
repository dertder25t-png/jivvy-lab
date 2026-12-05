"""Auto-router accuracy and latency on the 100 dev prompts. Routes only what a user would type (brains.user_text)."""
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src import router  # noqa: E402
from src.brains import user_text  # noqa: E402

WANT = {"typescript": "ts", "react": "react", "node": "node"}


def main():
    tasks = [json.loads(l) for l in (ROOT / "data/eval/tasks.jsonl").read_text().splitlines() if l.strip()]
    router.predict("warm up the CPU classifier")
    rows = [(t, router.route_domain(user_text(t))) for t in tasks]
    ok = sum(r["domain"] == WANT[t["topic"]] for t, r in rows)
    ms = sorted(r["ms"] for _, r in rows)
    print(f"accuracy {ok}/{len(rows)}   latency mean {sum(ms) / len(ms):.2f} ms  max {ms[-1]:.2f} ms")
    print("decided by", dict(Counter(r["how"] for _, r in rows)))
    print("confusion", dict(Counter((WANT[t['topic']], r['domain']) for t, r in rows if r["domain"] != WANT[t["topic"]])))


if __name__ == "__main__":
    main()
