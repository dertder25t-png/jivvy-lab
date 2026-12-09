"""Prove every assistant completion in results/train_sft_v1.jsonl parses (parsing.py) and scores >= 1.0 (reward_verifier)."""
import json, sys
from pathlib import Path
from parsing import parse_files
from reward_verifier import score
H = Path(__file__).resolve().parent
tok = None
try:
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained("google/gemma-4-12B-it", local_files_only=True)
except Exception:
    pass
bad = 0
for line in (H / (sys.argv[1] if len(sys.argv) > 1 else "results/train_sft_v1.jsonl")).read_text().splitlines():
    r = json.loads(line); tdir = H / "train_tasks" / r["task"]; text = r["completion"][0]["content"]
    task = json.loads((tdir / "task.json").read_text()); files = parse_files(text)
    n = len(tok(text, add_special_tokens=False)["input_ids"]) if tok else len(text) // 4
    res = score(tdir, files, completion_tokens=n, timeout_s=40, tsc_timeout_s=30)
    ok = set(files) == set(task["editable"]) and res.reward >= 1.0 and not res.escape_hatch
    bad += not ok
    print(f"{r['task']:26} files={len(files)} tok={n:5} reward={res.reward:.2f} {res.tier:13} {'OK' if ok else 'FAIL'}", flush=True)
print(f"{24 - bad}/24 OK" if bad == 0 else f"FAILURES: {bad}"); sys.exit(bad)
