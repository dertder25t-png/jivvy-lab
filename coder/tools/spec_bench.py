"""Speed-only bench against the running llama-server (diagnostic, no grading): the plain first-answer request for a
fixed set of tasks; prints wall s, decode tok/s, draft acceptance, mean accepted run, and saves the texts so two
server settings can be compared for identical (lossless) greedy output.
  python tools/spec_bench.py <model key> <out.json> [--compare other.json] [--ids a,b] [--retry]
--retry adds a second turn per task shaped like the harness's compile-error retry (a made-up generic error), so speed on a
whole-file rewrite is measured too.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src import eval as ev, llm  # noqa: E402
from src.guard import ensure_capped  # noqa: E402

IDS = ("ts-01,ts-12,react-01,react-07,node-01,node-13")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("out")
    ap.add_argument("--compare")
    ap.add_argument("--ids", default=IDS)
    ap.add_argument("--retry", action="store_true")
    a = ap.parse_args()
    keys = a.ids.split(",")
    tasks = [t for t in ev.load_tasks() if any(t["id"].startswith(k + "-") for k in keys)]
    llm.chat(a.model, [{"role": "user", "content": "Say ok."}], max_tokens=4)  # warm up
    rows, again = {}, {}

    def row(out):
        tm = out["timings"] or {}
        return dict(secs=out["seconds"], n=tm.get("predicted_n"), ms=tm.get("predicted_ms"),
                    dn=tm.get("draft_n"), ok=tm.get("draft_n_accepted"), text=out["text"])

    for t in tasks:
        msgs = [{"role": "system", "content": ev.SYSTEM}, {"role": "user", "content": ev.build_prompt(t)}]
        out = llm.chat(a.model, msgs, max_tokens=2048, temperature=0)
        rows[t["id"]] = row(out)
        if a.retry:
            lang = "tsx" if t["topic"] == "react" else "ts"
            msgs += [{"role": "assistant", "content": out["text"]},
                     {"role": "user", "content": "Checking your module (strict TypeScript) found:\n```\nsolution." + lang
                      + "(1,1): error TS6133: A declared value is never read.\n```\nFix these errors. Reply with the full "
                      f"corrected module in one ```{lang} code block."}]
            again[t["id"]] = row(llm.chat(a.model, msgs, max_tokens=2048, temperature=0))
    Path(a.out).write_text(json.dumps(rows))
    if again:
        Path(a.out).with_suffix(".retry.json").write_text(json.dumps(again))
    for name, rs in (("turn1", rows), ("retry", again)):
        if not rs:
            continue
        n, ms = sum(r["n"] for r in rs.values()), sum(r["ms"] for r in rs.values())
        dn, ok = sum(r["dn"] or 0 for r in rs.values()), sum(r["ok"] or 0 for r in rs.values())
        line = (f"{name}: tasks {len(rs)} wall {sum(r['secs'] for r in rs.values()):.1f}s  out_tokens {n}  decode {n / ms * 1000:.1f} tok/s"
                + (f"  accept {ok / dn:.0%}" if dn else ""))
        if a.compare and name == "turn1":
            b = json.loads(Path(a.compare).read_text())
            line += f"  identical_to_ref {sum(b[k]['text'] == v['text'] for k, v in rs.items())}/{len(rs)}"
        print(line)


if __name__ == "__main__":
    ensure_capped(2)
    main()
