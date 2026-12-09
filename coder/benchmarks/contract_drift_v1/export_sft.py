"""Export train_tasks/ (prompt, reference) pairs to results/train_sft_v1.jsonl using run_baseline's exact
SYSTEM + build_prompt, and the `// FILE:` fenced output format. Only train_tasks/ is read (never tasks/)."""
import json, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parents[1]))
from run_baseline import SYSTEM, build_prompt  # noqa: E402


def completion(tdir: Path, task: dict) -> str:
    ref = tdir / "reference"
    paths = sorted(task["editable"]) if all((ref / p).exists() for p in task["editable"]) else \
        sorted(p.relative_to(ref).as_posix() for p in ref.rglob("*") if p.is_file())
    return "\n\n".join(f"```ts\n// FILE: {p}\n{(ref / p).read_text().rstrip()}\n```" for p in paths)


def main():
    out = HERE / "results" / "train_sft_v1.jsonl"; rows = []
    for tdir in sorted((HERE / "train_tasks").iterdir()):
        if not (tdir / "task.json").exists():
            continue
        task = json.loads((tdir / "task.json").read_text())
        assert not task["id"].startswith("t"), task["id"]
        rows.append({"task": task["id"],  # TRL conversational prompt/completion format
                     "prompt": [{"role": "system", "content": SYSTEM},
                                {"role": "user", "content": build_prompt(tdir, task)}],
                     "completion": [{"role": "assistant", "content": completion(tdir, task)}]})
    out.write_text("".join(json.dumps(r) + "\n" for r in rows))
    print(f"wrote {len(rows)} rows -> {out}")


if __name__ == "__main__":
    main()
