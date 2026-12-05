# StreamCoder 3-test starter suite: results

Status on 2026-12-04: **none of the three tests has run.** New code is written but untested. Nothing is committed.

## Four-way table
The two older rows come from `stats/runs.jsonl` (Vulkan, older harness). They are for reference only.

| Run | Pass rate | s/task | LLM s | Harness s | tok/s | Peak VRAM (MB) | First-answer pass |
|---|---|---|---|---|---|---|---|
| Vulkan plain baseline (2026-12-02) | 63% | 14.33 | n/a | n/a | 60.4 | 7908 | 53 |
| Vulkan think-inspect champion (2026-12-03) | 70% | 68.55 | 66.73 (`arch`) | n/a | 56.9 | 8052 | 56 |
| Test 1: ROCm plain | blocked | n/a | n/a | n/a | n/a | n/a | n/a |
| Test 2: ROCm cond-think768 | blocked | n/a | n/a | n/a | n/a | n/a | n/a |

Failure comparison: n/a until Tests 1 and 2 run.

## Verdicts
| Verdict | Result | Blocker (not a No-Go on merit) |
|---|---|---|
| ROCm as default | Blocked | No ROCm `llama-server`; `hipcc`, `libamdhip64-dev`, `librocblas-dev` need `sudo` |
| Conditional thinking as default | Blocked | Depends on the ROCm server from Test 1 |
| Local QLoRA | Blocked | Libraries not installed (pip denied); weights not identified or downloaded |

## Code changes
- Harness: repair prompt includes the draft, `--log-slice`, `git_dirty`, slice rows kept out of comparisons, importer carries the new fields.
- Lab: cancel now force-kills after 10 s; new test for it.
- New `experiments/qlora_smoke.py`.

## Still to do
1. `cd coder && .venv/bin/python -m pytest -q` and `.venv/bin/python -m src.eval --reference`.
2. From the repo root: `.venv/bin/python -m pytest -q tests/test_lab.py` and `.venv/bin/python experiments/qlora_smoke.py --check-only`.
3. Commit on a branch before any benchmark, so runs log the code they used.
4. Install the ROCm packages, build `llama-server`, run Tests 1 and 2.
5. Install `transformers peft bitsandbytes accelerate` without replacing torch; try a tiny 4-bit layer on the GPU; then confirm the weight repo and size before downloading.

## Known issue
A run launched as a Lab job and later imported shows up twice (the two hashes differ). Use one route per run.
