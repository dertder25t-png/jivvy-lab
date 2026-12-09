"""Sanity check: starter must score <1.0, reference must score 1.0 (1.1 with tokens under target)."""
import json, sys
from pathlib import Path
from reward_verifier import score
H = Path(__file__).resolve().parent
bad = 0
for t in sorted(p for d in sys.argv[1:] or ["tasks"] for p in (H / d).iterdir()):
    task = json.loads((t / "task.json").read_text())
    st = {p: (t / "starter" / p).read_text() for p in task["editable"]}
    ref = {p.relative_to(t / "reference").as_posix(): p.read_text() for p in (t / "reference").rglob("*") if p.is_file()}
    a, b = score(t, st), score(t, ref, completion_tokens=1)
    ok = a.reward < 1.0 and b.reward >= 1.0 and not b.act_warning and b.seconds < 10 + 5
    bad += not ok
    print(f"{task['id']:22} starter={a.reward:.2f}/{a.tier:12} ref={b.reward:.2f}/{b.tier:12} ref_s={b.seconds:.1f} {'OK' if ok else 'FAIL'}")
sys.exit(bad)
