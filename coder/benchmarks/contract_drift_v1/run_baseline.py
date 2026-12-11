"""Phase 2: sample k completions per task from the local model, score with reward_verifier, log JSONL + table.
Usage: python run_baseline.py [--k 4] [--model gemma4] [--temp 0.7] [--out results/baseline.jsonl]"""
import argparse, json, re, statistics, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parents[1]))
from reward_verifier import score  # noqa: E402
from parsing import parse_files  # noqa: E402

SYSTEM = ("You are an expert TypeScript/React engineer. Strict TypeScript only: never use `any`, `as any`, "
          "`@ts-ignore` or `@ts-expect-error`. Reply with the full content of every file you change, each in its own "
          "fenced block whose FIRST line INSIDE the fence is the file header, exactly like this:\n"
          "```ts\n// FILE: src/example.ts\nexport const x = 1;\n```")


def build_prompt(tdir: Path, task: dict) -> str:
    parts = [task["prompt"], "", "Current project files:"]
    for p in sorted((tdir / "starter").rglob("*")):
        if p.is_file():
            rel = p.relative_to(tdir / "starter").as_posix()
            parts.append(f"\n// FILE: {rel}\n```ts\n{p.read_text()}\n```")
    return "\n".join(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=4); ap.add_argument("--model", default="gemma4")
    ap.add_argument("--temp", type=float, default=0.7); ap.add_argument("--max-tokens", type=int, default=4096)
    ap.add_argument("--seed-base", type=int, default=1000, help="sample i uses seed seed_base+i")
    ap.add_argument("--tasks-dir", default="tasks"); ap.add_argument("--only", default="", help="comma list of task-id prefixes, e.g. t6,t7")
    ap.add_argument("--out", default=str(HERE / "results" / "baseline.jsonl"))
    a = ap.parse_args()
    from src.llm import chat, require_up  # lazy: lets train_grpo_stage2 import SYSTEM/build_prompt on Colab
    require_up(a.model)
    out = Path(a.out); out.parent.mkdir(exist_ok=True); out.write_text("")
    rows = []
    only = tuple(x for x in a.only.split(",") if x)
    for tdir in sorted((HERE / a.tasks_dir).iterdir()):
        if only and not tdir.name.startswith(only):
            continue
        task = json.loads((tdir / "task.json").read_text()); prompt = build_prompt(tdir, task)
        for i in range(a.k):
            t0 = time.time()
            r = chat(a.model, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
                     max_tokens=a.max_tokens, temperature=a.temp, seed=a.seed_base + i)
            files = parse_files(r["text"])
            res = score(tdir, files, completion_tokens=r["completion_tokens"], timeout_s=40, tsc_timeout_s=30)
            row = {"task": task["id"], "sample": i, "reward": res.reward, "tier": res.tier, "tsc_ok": res.tsc_ok,
                   "escape_hatch": res.escape_hatch, "vitest_ok": res.vitest_ok, "act_warning": res.act_warning,
                   "timeout": res.timeout, "no_files": not files, "completion_tokens": r["completion_tokens"],
                   "finish_reason": r["finish_reason"], "raw_completion": r["text"],
                   "gen_s": r["seconds"], "total_s": round(time.time() - t0, 2), "files": files, "detail": res.detail[-600:]}
            rows.append(row); out.open("a").write(json.dumps(row) + "\n")
            print(f"{task['id']} #{i} reward={res.reward} tier={res.tier} tok={r['completion_tokens']}", flush=True)
    table(rows, a.k)


def table(rows, k):
    from aggregate import table as t
    print("\n" + t(rows, k))


if __name__ == "__main__":
    main()
