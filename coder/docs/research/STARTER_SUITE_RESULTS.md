# StreamCoder 3-test starter suite: results

Status on 2026-12-04: ROCm works. Test 1 has a 25-task slice (#39). Test 2 (cond-think768) has a 25-task Vulkan slice (#40). Test 3 (QLoRA) is rehearsed on a small model and waiting on the Gemma weights. No 100-task run yet.

## ROCm fixes (made 2026-12-04, before #39)
1. Slow prompt reading: ROCm servers get `-ctxcp 0` from `setup/gen_server.sh`; Vulkan is unaffected. With MTP on, prompt reading went from 57-73 to 285-443 tok/s (Vulkan 324-354). Writing: ROCm about 35 tok/s, Vulkan 38-46. Trade-off: a new request cannot reuse a prompt shared with the previous one.
2. Flash-attention crash: patched in `llama.cpp/ggml/src/ggml-cuda/fattn-common.cuh`. Keep `-fa off` on ROCm anyway (24 tok/s prompt reading with it on).

Experiments #36 and #37 predate fix 1.

## ROCm plain slice with `-ctxcp 0` (experiment #39, 2026-12-04)
**Completed, 25 of 25 tasks.** Run with both fixes already in place. ROCm build, gemma4-mtp, `-fa off`, `-ctxcp 0`, 6G cap, `--slice 25`. Results: `results/20261204-2038_gemma4.jsonl`. Vulkan is the 2026-12-02 baseline (`results/20261202-2054_gemma4.jsonl`, older harness, `-fa on`) on the same task ids.

| Same 25 tasks | ROCm #39 | Vulkan baseline |
|---|---|---|
| Passed | 14/25 | 16/25 |
| First-answer pass | 11 | 14 |
| Tasks repaired | 8 | 5 |
| Mean s/task | 34.0 | 13.5 |
| Decode tok/s (total tokens / total decode time) | 37.0 | 68.6 |
| Mean of per-task harness tok/s | 25.0 | 60.2 |

| Same 20 tasks as #37 | ROCm #37 | ROCm #39 | Vulkan baseline |
|---|---|---|---|
| Passed | 13/20 | 12/20 | 14/20 |
| Mean s/task | 55.9 | 32.4 | 12.4 |
| Decode tok/s | 31.8 (journal) | 36.4 (results file) | 68.8 (results file) |

- Prompt speed from the `sc-gen` journal: 21.9 tok/s in #37, 437.8 tok/s in #39 (all 25 tasks). `-ctxcp 0` fixed the prompt stall (confirms fix 1).
- ROCm still takes about 2.5x as long per task as Vulkan, and decodes at about 54% of its speed. More repairs add to the time. The decode gap is not diagnosed.
- Vulkan passed two tasks that #39 failed (`react-07`, `react-15`); #39 passed none that Vulkan failed. #37 had passed `react-15`. 25 tasks is too few to call this a quality difference.
- Peak VRAM 8865 MB. Peak host memory 3533 MB (1768 MB anon). No GPU reset or ring timeout in the kernel log during the run.

## ROCm plain slice (experiment #37, 2026-12-04)
Settings: ROCm build, gemma4-mtp, `-fa off`, `MEM=6G`, `--slice 25`. **Cancelled after 20 of 25 tasks**, so there is no summary row. Numbers come from the experiment log and the `sc-gen` journal. The Vulkan column is the 2026-12-02 baseline on the same 20 tasks (older harness, `-fa on`).

| Same 20 tasks | ROCm | Vulkan baseline |
|---|---|---|
| Passed | 13/20 | 14/20 |
| Mean s/task | 55.9 | 12.4 |
| Decode tok/s | 31.8 (journal, total tokens / total time) | 59.6 (mean of per-task harness values; not the same method) |
| Prompt tok/s | 21.9 (journal) | n/a |

- ROCm took about 4.5x as long per task. The earlier "about 8x" came from the first few tasks.
- 100-task ROCm run: **not run**, the slice does not contradict the slowdown.
- #36 (same slice, earlier attempt) failed after 4 tasks: the server closed the connection.
- #37 logged a host RAM warning (3512 MB anon, over the 3500 MB warning line).

## Vulkan cond-think768 slice (experiment #40, 2026-12-04)
**Completed, 25 of 25 tasks.** Rerun of #38 on an idle GPU. Results: `results/20261204-2056_gemma4_cond-think768.jsonl`. Both comparison columns are older runs on the same task ids.

| Same 25 tasks | cond-think768 #40 | Vulkan plain (2026-12-02) | Vulkan think-inspect (2026-12-03) |
|---|---|---|---|
| Passed | 16/25 | 16/25 | 18/25 |
| Mean s/task | 31.6 | 13.5 | 63.2 |

- Thinking repair triggered on 7 tasks, rescued 4, broke 0. First-answer pass 12, after repair 16.
- It passed exactly the same tasks as plain, at about 2.3x the time per task. think-inspect passed two more (`ts-32`, `node-03`) at twice the time of #40.
- The draft alone averaged 16.5 s, more than plain's 13.5 s total, and decode speed was 45.9 tok/s. The cause is not diagnosed; the baseline used an older harness and `-fa on`, so this is not a clean A/B.
- Failures: 5 test failures, 3 type errors, 1 timeout. Peak VRAM 7872 MB. No GPU reset or ring timeout found in the kernel log.

## Vulkan cond-think768 slice (experiment #38, 2026-12-04)
**Failed on the first task; no usable result.** `--slice 25`, default 4G cap.

| | #38 | Vulkan plain baseline |
|---|---|---|
| Passed | none graded (0 of 25 tasks finished) | not compared |
| s/task | n/a (first draft alone: 273 s) | n/a |
| Decode tok/s | 1.65 (server log, first draft only) | n/a |
| Think repair triggered / rescued | triggered on task 1; crashed during the repair, so rescued is unknown | n/a |

- Failure: the repair request got HTTP 500. The server logged `vk::Queue::submit: ErrorDeviceLost` and the kernel logged a `comp_1.2.0` ring timeout and GPU reset (20:11:35).
- Likely cause (inferred, not proven): GPU contention. A ROCm `llama-bench` (PID 169062, started 20:06:51 from a Claude desktop session) ran on the same eGPU as the `sc-gen` server (slice launched 20:06:45). Shortly after the crash, with both still loaded, VRAM was about 11.8 of 12 GB, 4.2 GB had spilled into system memory (GTT) and the GPU was 99% busy.
- The 1.65 tok/s is not a measure of cond-think768. Rerun with nothing else on the GPU.

## Four-way table
The two older rows come from `stats/runs.jsonl` (Vulkan, older harness). They are for reference only.

| Run | Pass rate | s/task | LLM s | Harness s | tok/s | Peak VRAM (MB) | First-answer pass |
|---|---|---|---|---|---|---|---|
| Vulkan plain baseline (2026-12-02) | 63% | 14.33 | n/a | n/a | 60.4 | 7908 | 53 |
| Vulkan think-inspect champion (2026-12-03) | 70% | 68.55 | 66.73 (`arch`) | n/a | 56.9 | 8052 | 56 |
| Test 1: ROCm plain (partial slice, 20 tasks) | 13/20 | 55.9 | n/a | n/a | 31.8 | n/a | n/a |
| Test 1: ROCm plain, `-ctxcp 0` (25-task slice, #39) | 14/25 | 34.0 | 34.0 | 2.19 | 37.0 | 8865 | 11 |
| Test 2: cond-think768, Vulkan (25-task slice, #40) | 16/25 | 31.6 | 26.5 | 11.35 | 45.9 (decode) | 7872 | 12 |

Failure comparison (#39): 8 test failures, 3 type errors. Test 2 (#40): 5 test failures, 3 type errors, 1 timeout. The slice rows are not comparable with the 100-task pass rates.

## Pass rate split and failure breakdown
| Run | Tasks | Pass | Easy | Hard | type-error | test-fail | missing-export | timeout |
|---|---|---|---|---|---|---|---|---|
| Vulkan #32 plain baseline (2026-12-02) | 100 | 63% | 80% | 37.5% | 19 | 17 | 0 | 1 |
| Night 4 #34 think-inspect (2026-12-03) | 100 | 70% | 86.7% | 45% | 13 | 15 | 1 | 1 |
| ROCm plain #39 (slice) | 25 | 56% | 73.3% | 30% | 3 | 8 | 0 | 0 |
| Vulkan cond-think768 #40 (slice) | 25 | 64% | 86.7% | 30% | 3 | 5 | 0 | 1 |

## Test 3: QLoRA (2026-12-04)
**Not yet run on Gemma 4 12B: waiting for approval to download the weights.**

Done so far:
- Installed `transformers 5.26.0`, `peft 0.22.0`, `bitsandbytes 0.50.2`, `accelerate 1.16.0` into `.venv`; torch stayed at `2.9.1+rocm6.4`.
- A tiny 4-bit (NF4) layer ran forward and backward on the RX 6700 XT, and the 8-bit AdamW optimizer stepped.
- Dataset check: 8 synthetic tasks, 0 overlaps with the 100 dev tasks.
- Fix in `experiments/qlora_smoke.py`: `USE_HUB_KERNELS=NO` (offline, transformers 5.26 otherwise fails looking for a Hub kernel).

Rehearsal on the cached `Qwen/Qwen3.5-0.8B` (proves the script and ROCm path only, says nothing about Gemma 4 12B fitting in 12 GB):

| Gate | Result |
|---|---|
| Run A, 10 steps | Average loss on the 8 training tasks 0.830 -> 0.294; 1.2 s/step; peak 1.96 GB reserved by torch; adapter saved; base files unchanged. The rehearsal adapter was then deleted |
| Run B, SIGTERM after step 3 | Exit 143, no leftover training process. VRAM still read 2187 MB at the instant of exit (121 MB idle) and was back to 121 MB when checked later; time to release not measured |
| llama.cpp health check after cancel | Gemma 4 on Vulkan started and answered "ok" |

Weights needed: `google/gemma-4-12B-it-qat-q4_0-unquantized`, 24.0 GB on the Hub, Apache-2.0, not gated (checked 2026-12-04). 613 GB disk free. Whether it loads in 4-bit and trains within 12 GB is untested.

## Verdicts
| Verdict | Result | Blocker (not a No-Go on merit) |
|---|---|---|
| ROCm as default | Works; No-Go as default on speed (25-task slice, #39) | Prompt stall and crash are fixed. Per task it was still about 2.5x slower than the older Vulkan baseline |
| Conditional thinking as default | No-Go on this evidence (25-task slice, #40) | No gain over plain (16/25 both) at about 2.3x the time; small slice, older baseline |
| Local QLoRA on the 6700 XT (vs. offloading to the 7900 XT) | Pending; libraries and script work on ROCm with a 0.8B model | Gemma 4 12B weights (24 GB) not downloaded; needs approval |

## Code changes
- `setup/gen_server.sh`: `-ctxcp 0` for ROCm devices.
- `llama.cpp` `fattn-common.cuh`: flash-attention crash patch (`llama.cpp/` is git-ignored, so this repo does not track it).
- `setup/gen_server.sh`: loads libraries from the server binary's folder (the Vulkan build still pointed at the pre-move path and would not start).
- Harness: repair prompt includes the draft, `--log-slice`, `git_dirty`, slice rows kept out of comparisons, importer carries the new fields.
- Lab: cancel now force-kills after 10 s; new test for it.
- New `experiments/qlora_smoke.py`.

## Checks run 2026-12-04
- `coder` tests: 42 passed, 1 failed (`test_library_finds_recipe`: the embedding server on port 8081 was not running).
- `src.eval --reference`: 100/100.
- `tests/test_lab.py`: 21 passed (after the library install).

## Still to do
1. Download the Gemma 4 12B weights (after approval), then Test 3 Run A and Run B; in Run B, poll VRAM to time its release.
2. Commit on a branch before any benchmark, so runs log the code they used.
3. For a clean A/B on Test 2, rerun Vulkan plain on the same 25 tasks with the current harness.

## Known issue
A run launched as a Lab job and later imported shows up twice (the two hashes differ). Use one route per run.
