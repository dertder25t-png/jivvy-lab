"""Granite mode probe (diagnostic, not a score). Needs the Granite server with --jinja:
  CTX=32768 EXTRA="--jinja -np 4" setup/gen_server.sh granite-4.2-8b-Q4_K_M.gguf
  .venv/bin/python tools/granite_probe.py [--only ts-04,ts-10,react-02,react-08,node-02]

For each task x mode (granite = non-thinking with the fast fence prefill, granite-low, granite-think) sends one
candidate request at the card's sampling (temperature 1.0, top_p 0.95, seed 1) and reports whether a
reasoning trace came back, its length in tokens, answer tokens, and whether a code block could be extracted.
"""
import argparse
import json
import statistics
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import tdd  # noqa: E402
from src.config import cfg  # noqa: E402
from src.eval import extract_code, load_tasks  # noqa: E402

MODES = ["granite", "granite-low"]   # overnight: think mode skipped (runaway-trace risk)


def n_tokens(text: str) -> int:
    if not text:
        return 0
    base = cfg()["models"]["granite"]["url"].rsplit("/v1", 1)[0]
    req = urllib.request.Request(f"{base}/tokenize", json.dumps({"content": text}).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return len(json.load(r)["tokens"])


def probe(t, mode):
    base = tdd.cand_messages(t, True)
    o = tdd.gen_candidate(mode, t, base, 1.0, 1, fast=True)
    if "error" in o:
        return dict(id=t["id"], mode=mode, error=o["error"][:120])
    return dict(id=t["id"], mode=mode, reasoning_tok=n_tokens(o.get("reasoning", "")),
                answer_tok=n_tokens(o["text"]), completion_tok=o.get("completion_tokens"),
                think_tag_in_answer="<think>" in o["text"] or "</think>" in o["text"],
                code=bool(extract_code(o["text"]).strip()), capped=o["capped"], seconds=o.get("seconds"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="ts-04,ts-10,react-02,react-08,node-02")
    ap.add_argument("--out", default=str(ROOT / "data" / "cache" / "granite_probe.jsonl"))
    a = ap.parse_args()
    pre = a.only.split(",")
    tasks = [t for t in load_tasks() if t["status"] == "ready" and any(t["id"].startswith(p) for p in pre)]
    jobs = [(t, m) for m in MODES for t in tasks]
    with ThreadPoolExecutor(4) as ex:
        rows = list(ex.map(lambda j: probe(*j), jobs))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text("".join(json.dumps(r) + "\n" for r in rows))
    print("| mode | tasks | with reasoning | reasoning tok (median / max) | answer tok (median) | code ok | capped | sec (median) |")
    print("|---|---|---|---|---|---|---|---|")
    for m in MODES:
        rs = [r for r in rows if r["mode"] == m and "error" not in r]
        if not rs:
            print(f"| {m} | 0 | errors: {[r.get('error') for r in rows if r['mode'] == m][:2]} |")
            continue
        rt = [r["reasoning_tok"] for r in rs]
        print(f"| {m} | {len(rs)} | {sum(x > 0 for x in rt)} | {statistics.median(rt):.0f} / {max(rt)} | "
              f"{statistics.median([r['answer_tok'] for r in rs]):.0f} | {sum(r['code'] for r in rs)} | "
              f"{sum(r['capped'] for r in rs)} | {statistics.median([r['seconds'] for r in rs]):.1f} |")
    leaks = [r["id"] + "/" + r["mode"] for r in rows if r.get("think_tag_in_answer")]
    print("think tags leaked into the answer:", leaks or "none")


if __name__ == "__main__":
    from src.guard import ensure_capped
    ensure_capped()  # memory lockdown: run inside streamcoder.slice
    main()
