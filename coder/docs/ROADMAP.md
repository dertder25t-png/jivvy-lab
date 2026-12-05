# StreamCoder roadmap

Every change gets one labeled eval run, a short table, and a commit. A change is kept only if the
stat sheet says it helped (see CLAUDE.md "Stat sheet rules"). Latency budget: stay under the plain
14B's 15.2 s/task (re-timed 2026-12-01).

## Phase A: self-checking instead of retrieval tuning

Starts after the export-check runs finish. No more retrieval tuning.

1. **React audit.** Open the vitest logs for 10 failing React tasks from the plain 7B run, group the
   failures by cause, and report. If one mechanical cause dominates, test a short React rule as its
   own run.
2. **Oracle pass@4** (diagnostic only, never reported as a score). 4 samples per task (1 at temp 0,
   3 at temp 0.6). Count the tasks where at least one sample passes the hidden tests. This shows the
   ceiling for best-of-N.
3. **Blind TDD + best-of-4.**
   - The model writes 4–5 vitest tests from the prompt alone, BEFORE generating code.
   - Generate 4 samples and drop any that fail tsc.
   - Rank the rest by self-test passes; tie-break on agreement between samples.
   - Allow up to 2 repair rounds on self-test failures.
4. **Post-mortem retrieval.** Pass 1 gets no references. Only on a tsc or self-test failure, search
   with the error message plus the failing line, and add one chunk to the repair prompt.

**Gate:** +5 pts over the plain 7B with the same prompt.

## Phase B: hazard checklists

Checklists of 4–6 bullets for these mechanic classes: concurrency-race, stream-and-encoding,
effect-cleanup, prototype-safety, strict-ts-types, a11y-focus, parser-escaping and
immutable-recursion. Write them from general knowledge, without reading the eval tasks, and
retrieve them by error during repair.

**Gate:** +3 pts over Phase A.

## Phase C: speed

- Speculative decoding with the 0.5B draft model.
- Self-test generation on the Intel Arc iGPU (Vulkan0).
- Tune N to stay under the 14B's 15.2 s/task.
- Run the best setup on the 14B too.

## Phase D: auditor pass

The model is asked to "find the 3 most likely bugs", with the self-test results attached.

## Phase E: training (later, on a rented GPU)

LoRA/DPO trained on our own pass/fail samples from synthetic tasks, never from eval tasks.

## Stop rule

If two phases in a row gain less than +3 pts, pivot to a benchmark project.

## Final exam and frozen eval

- **Final exam:** a separate set of about 30 new questions written by my teacher, added later as
  `data/final_exam/`. Never open, run or tune on it until I say so. It runs once, at the very end.
- **The 100 eval tasks and their tests are frozen.** Edits would break comparisons with the
  baselines. If a task looks broken, ask first.

## Status (2026-11-26)

**Next step: Phase A step 3, blind TDD + best-of-4.** Steps 1–2 are done. Everything below is from
stats/runs.jsonl (run #) or from scratchpad diagnostics that are not on the stat sheet.

### Baselines (plain prompt, temp 0, 100 frozen tasks)
| Model | Pass | Sec/task | VRAM |
|---|---|---|---|
| 7B Q4_K_M (#6) | 20% | 8.4 | 4,732 MB |
| 14B Q4_K_M (#7) | 41% | 15.9 | 9,296 MB |
| 14B + format rules + repair (#14, the target to compare with) | 42% | 21.0 | 9,304 MB |

### Changes tried (7B)
| Change | Runs | Result | Decision |
|---|---|---|---|
| Router + library v1 (TF-IDF) | #8 | 15% | baseline for stream |
| Recipes only, no docs | #9 | 15% | reverted (no gain) |
| Format rules at end of prompt | #10–11 | plain 21%, stream 17% | **kept** |
| One tsc repair retry (solution compiled alone, no tests) | #12–13 | plain 22%, stream 19% | **kept** |
| Route/search on first paragraph only | #15 | 19% | reverted |
| Embedding search (nomic v1.5, CPU), min_score 0.91 | #16 | stream 21% | **kept** |
| Raw-score gate 0.61 + top-1 chunk | #17 | 19% | reverted |
| Missing-export check in repair | #18–19 | plain 22% (slower), stream 22% at 21.4 s | reverted |
| Blind TDD best-of-4, stage 1 pick-best (`--tdd`, -np 4) | #20 | 26% at 32.2 s/task, 4,976 MB | over latency budget; flag off by default |

Stage 1 picker (run #20): in-run oracle 38%, picker accuracy 68% (TS 85, React 58, Node 62),
top-score tie 86%, self-tests 0/4 = 60% (React 91%), 4/4 = 19%. All 12 missed tasks lost on a
tie-break, none on self-test score: the self-tests rarely separate candidates.

Stage 2, + one repair turn (run #21): 33% at 30.5 s/task, 4,978 MB. The repair was called on only 2
tasks and kept 0 times, so run #21 used the same pipeline as #20. The 26 -> 33 gap is sampling noise
at temp 0.7, which means a single best-of-4 run has about ±4 pts of noise. Picker accuracy 87%,
top tie 80%, 5 tie-break misses. Repair rarely runs because the pick almost never fails a test that
another candidate passes (ties dominate). Both runs are over the 21 s/task budget; `--tdd` stays off by default.

Current best: **plain 7B + format rules + repair = 22% at ~12 s/task**. The stream setup is not better
than plain, so retrieval tuning has stopped. Retrieval only comes back as post-mortem retrieval (step 4).

### Diagnostics (not scores)
- **Speed check:** a slow run 19 (24 tok/s instead of ~36) was not caused by the embedding server
  (llama-bench shows the same speed with it stopped, idle or busy). The run script now benches before
  each eval. Details: docs/hardware.md.
- **React audit (10 failing tasks):** spec misreads at boundaries or in conditional rendering 5,
  mirrored state instead of derived 2, invented or changed props/types 2, wrong DOM event 1. No React
  mechanic reaches 4 of 10, so there's no React-rule run. Soft spot: the react-06 prompt doesn't say the
  component takes no props (the eval is frozen, so that's the user's call).
- **Oracle pass@4** (single shot, temp 0 + 3 at temp 0.6, no repair): temp 0 = 21%, any of 4 = **34%**
  (TS 15/35, React 10/35, Node 9/30). Tasks by passing samples (0–4): 66 / 13 / 4 / 6 / 11. A perfect
  picker could add up to +13 pts, and the gate needs +5. Script: tools/diag.py (audit | oracle).

### Blind TDD plan details (to start)
- The model writes 4–5 vitest tests from the prompt only. It never sees the hidden tests or references.
- 4 samples (temp 0 + 3 at 0.6), drop tsc failures, rank by self-test passes, tie-break on agreement,
  up to 2 repair rounds. Compare with plain 7B + rules + repair (22%). Latency must stay under 21 s/task.

### Offline picker comparison (frozen best-of-4, fixed harness; diagnostic, not a stat-sheet score)
Frozen oracle 29/100 (TS 13, React 7, Node 9). Capture = picked passes / oracle tasks.
| Picker | Pass | Capture | TS | React | Node | Top tie |
|---|---|---|---|---|---|---|
| cand0 (temp 0 only) | 20% | 69% | 11/13 | 5/7 | 4/9 | n/a |
| self-test count | **25%** | **86%** | 12/13 | 7/7 | 6/9 | 73% |
| CodeT clusters | 23% | 79% | 12/13 | 6/7 | 5/9 | 85% |
| MBR-Exec | 23% | 79% | 12/13 | 6/7 | 5/9 | 88% |
| zero-LLM filter only | 22% | 76% | 12/13 | 6/7 | 4/9 | 84% |
| filter + self-test | **25%** | **86%** | 12/13 | 7/7 | 6/9 | 65% |
MBR is weak because every probe errors for every candidate on 24 tasks (mostly React). The filters never
dropped a hidden-passing candidate.

### Best-of-4 vs best-of-8 (data/frozen8, offline, diagnostic; 2026-12-01)
| | Oracle | cand0 | Best picker | Capture |
|---|---|---|---|---|
| k=4 | 31% | 19% | 26% (filter + self-test B/D) | 84% |
| k=8 | 40% | 19% | 28% (MBR, no filter) | 70% |
k=8 raises the ceiling 9 pts but the picker only turns that into +2, for ~2x generation time (over
the 21 s budget). Every k=8 loss is a tie-break. Stay at k=4; better tie-breaking is the lever.

### Invalid run (2026-12-01, not on the stat sheet)
First labeled --tdd-fast run scored 11%: llama-server's 8 GB RAM prompt cache grew it to its 6 GB fence cap and it
was killed after ~48 tasks, so every later task got empty code (React 1/35, Node 0/30). Row removed from
stats/runs.jsonl. Fixes: `-cram 0`, eval aborts when the server is down, self-tests capped at 15 s per file.

### --tdd-fast labeled run (2026-12-01, stats row "tdd-fast + fence ...")
Server: -cram 0, f16 KV, -fa on; self-tests capped at 15 s per file; `--tdd --tdd-repair --tdd-fast`.
| topic | pass | cap hits (1536) | sec/task | llm | tsc | vitest |
|---|---|---|---:|---:|---:|---:|
| TypeScript | 11/35 | 0/140 | 23.9 | 19.3 | 1.2 | 3.4 |
| React | 6/35 | 0/140 | 39.9 | 27.0 | 1.0 | 11.9 |
| Node | 8/30 | 0/120 | 40.3 | 24.4 | 1.2 | 14.7 |
| all | **25%** | 0/400 | 34.4 | 23.5 | 1.1 | 9.8 |
vs run 21 (tdd + repair, no fast): 33% at 30.5 s/task. Not kept as the default: lower pass rate and slower.
Caveats: -cram 0 cost ~3 s/task of LLM time (fixed after: -cram 512); this build of the run did not record
self-test timeouts or cut-off code (added afterwards, tools/run_report.py). React/Node vitest time is high.

### Latency budget re-timed (2026-12-01)
The GPU now benches faster than on Nov 26 (14B tg128 31.8 vs 23.4 tok/s, pp512 507 vs 396; same llama.cpp build,
settings in docs/hardware.md). 14B plain run "baseline (re-timed)": **43% at 15.2 s/task**, VRAM 10.0 GB
(Nov 26 baseline: 41% at 15.9 s). **New budget: 15.2 s/task** (the old 21 s was the 14B rules+repair run).
Note: plain-run sec/task barely moved despite +36% tok/s, so most of a plain task is not generation.
Every 7B TDD run so far (30–34 s/task) is about 2x over this budget.

### Overnight 2026-12-01 (details: OVERNIGHT_REPORT.md)
Kept: self-test 8 s cap + 3 s test timeout, native TS 7 `tsc` (SC_TSC=5 reverts). No-go: causal early exit, speculative decoding, differential-test tie-breaks, crossover. Granite 4.2 8B plain: 23% at 58.6 s; union oracle with Qwen k=4 on 30 tasks 47% vs 30%.
Open issue: plain sec/task excludes tsc/vitest, --tdd sec/task includes them (not comparable to the 15.2 s budget).

## Execution-time plan, Run 22 (2026-12-02): reproduction + telemetry
Not a change, a measurement: `--tdd --tdd-repair` (no `--tdd-fast`) on the current harness (TS 7.0.2, 8 s/3 s self-test caps, `-cram 512`, `-np 4`, CTX 32768),
reference 100/100 before and after the instrumentation edits. Stat sheet row 27. **31% at 32.4 s/task** (paired vs the 26% tdd-fast run: +8 fixed / -3 broken;
TS 14/35, React 8/35, Node 9/30). Run #21's 33% was sampling noise (repair kept 0 times); runs of this pipeline now read 26, 33, 25, 26, 31.
LLM-only (the 14B 15.2 s is LLM-only): 26.4 s/task (p50 23.1, p95 44.2); non-LLM 6.0 s (p50 1.5, p95 42.2). Per-request: candidates 331 tokens at 38.6 tok/s,
suites 642 tokens at 39.2 tok/s, so the 2 self-test suites end last (selftest_gen mean 24.5 s vs candidates 18.5 s); repair called 9/100, kept 2.
GPU util 74% mean, peak VRAM 6,308 MB, sc-gen host RAM peak 752 MB (`-cram 512` is safe). Tools: `src/telemetry.py`, `tools/phase_report.py`, `tools/paired.py`.
Vitest tail: 7/100 tasks hit the 21 s batch timeout + per-candidate reruns (35-63 s); the top 10 vitest phases are 63% of all vitest seconds.
Plan from here: Run 23 = fix the vitest hang tail (hung folders saved in logs/run22/hung), Run 24 = `-np 6` single wave keeping both suites. Skipped: tsc overlap, prefill/stops, repair gate.

## Run 23 (2026-12-02): self-test vitest tail
Replay of the 34 saved "hung" folders (logs/run22/hung): the 42-63 s phases were (A) real infinite loops in 5 candidates (effects that list the state they set; a double
`runWorker()`), (B) stacked 3 s test timeouts (node-06's generated self-test never gets a response; node-21 5 x 3 s = 15 s), (C) a 21 s batch timeout followed by 21 s
per-candidate reruns. Not fake timers, not keep-alive, not hook/teardown timeouts. Changes (self-test harness only; hidden grading untouched, token caps unchanged):
incremental reporter + start markers (`evalkit/progress-*`), batch watchdog (12 s grace, 10 s stall, 45 s hard cap, no per-candidate rerun, only never-started files rerun),
all batch files start in parallel (SC_VITEST_FORKS = file count), and a header rule that fails the rest of a file after 2 timed-out tests.
Offline equivalence on the frozen 100 x 4 (`tools/harness_equiv.py`): picks changed 0/100, picked-passing 25 -> 25, harness 4.89 -> 2.60 s/task, 9 test results differ
(2 hang, 4 skip rule on node-17, 3 react-19 flakiness that also differs between two runs of the new harness). Peak slice memory ~0.9 GB above idle.
Live (stat row 28): 28% at 28.7 s/task vs Run 22's 31% at 32.4 s: vitest 5.6 -> 2.2 s/task (p95 42.0 -> 7.0 s), LLM time unchanged (26.3 s). Paired +1 fixed / -4 broken
(3 of the 4 had no passing candidate this time = sampling; candidate-level hidden pass rate 20.8% -> 20.0%). Kept: time drops 11%, pass rate within seed noise, picks identical offline.

## Run 24 (2026-12-02): longest-job-first slot scheduling (`--tdd-ljf`)
Suites pinned to slots 0,1 (`id_slot`); the 4 candidates go through a 2-worker slot queue on slots 2,3, so cand2/cand3 take whichever slot frees first and reuse its prompt cache
(326 of 327 prompt tokens cached, prefill ~35 ms vs ~1.5 s). Verified on one task first (server log "selected slot by id"). The chat reply does not echo id_slot.
20-task stratified slice (7 TS / 7 React / 6 Node, same tasks, fresh servers): wave1_all mean np4 baseline 27.7 s, **np4 LJF 23.6 s** (16/20 tasks faster, -4.1 s paired), np6 LJF 24.8 s
(per-slot decode 42.4 -> 29.8 tok/s, candidate prefill ~2x; zero truncation, max 2,882 tokens vs 5,461/slot; peak VRAM 6,361 MB; sc-gen RAM ~800 MB). np4 LJF chosen.
Full 100 (stat row 29): **28% at 24.9 s/task** vs Run 23's 28% at 28.7 s (paired +1 fixed / -1 broken). LLM-only 26.3 -> 22.1 s; wave1_all 25.9 -> 21.5 s; selftest_gen 24.5 -> 19.0 s.
sc-gen host RAM peak 815 MB (Run 23's 2.0 GB did not recur; cause not isolated). Cumulative since Run 22: 32.4 -> 24.9 s/task, LLM-only 26.4 -> 22.1 s (14B plain: 15.2 s, LLM-only).

### Same-model ceiling re-check, data/frozen8, current harness (2026-12-02, offline, diagnostic)
`tools/pickers.py --frozen data/frozen8 --k 4|8` (picker cache reused; reports in logs/ceiling/). Oracle k=4 **31%**, k=8 **40%** (cand0 alone 19%).
| Picker | k=4 | k=8 |
|---|---|---|
| nofilter + self-test C (what the live pipeline does) | 24% (77% capture) | 24% (60%) |
| filter + self-test C | 25% | 25% |
| filter + self-test B / D (cluster size as tie-break) | **26%** (84%) | **27%** (68%) |
| MBR-Exec, no filter | 23% | **28%** (70%) |
Doubling k lifts the ceiling 9 pts but the best picker only 1-2 pts; the live pipeline's picker (no zero-LLM filter) gains 0. Differences of 1-2 tasks are inside noise.
Granite 4.2 8B GGUF is local (models/, 5.5 GB); data/frozen_granite has 30 tasks: Qwen k=4 oracle 9/30, Granite 9/30, union 14/30, Granite-only wins 5.

### Strategy-diverse Qwen freeze (data/frozen_strat, 2026-12-02, offline, diagnostic)
100 tasks x 4 Qwen 7B candidates, plain generation, same plan as frozen8 (temps 0/.7/.7/.7, seeds None/1/2/3), cand0 unchanged; cand1-3 get a task-agnostic nudge appended at the END of the
user message (tools/freeze_nudges.json; prefix byte-identical so the prompt cache is reused). `tools/oracle_pair.py data/frozen8 data/frozen_strat`.
| | frozen8 k=4 | frozen_strat k=4 |
|---|---|---|
| oracle | 31% (TS 13, React 10, Node 8) | **38%** (TS 16, React 9, Node 13); paired +14 gained / -7 lost |
| live-equivalent picker (no filter + self-test C) | 24% | **30%** |
| filter + self-test B/D (cluster tie-break) | 26% | 30% |
| MBR-Exec (no filter) | 23% | 26% |
Caveats: sign test on the 21 flips p=0.19. Plain 4-subsets of frozen8 (cand0 + any 3 of the other 7) have oracle mean 34.8, sd 2.1, max 38, so frozen8's first four were a LOW draw;
against that null the nudges are +3 oracle (about 1.5 sd, 6% of plain subsets reach 38). cand0 outcome changed on 4/100 tasks with identical prompt (nondeterminism floor).
Per nudge vs the plain candidate with the same seed: cand1 "edge-case comments first" +12/-5 (single-candidate pass 14 -> 21), cand2 "state/cleanup" +5/-9, cand3 "minimal + validate" +9/-10.
Mean candidate tokens/task 1,268 -> 1,419 (+12%). Granite frozen run was non-thinking (plain baseline) and 2 non-thinking + 2 low_effort (freeze); median 760 / p95 1,536 tokens vs Qwen 276 / 656.

### All-slots edge-case-comments freeze and mix ratios (data/frozen_cand1, 2026-12-02, offline, diagnostic)
100 tasks x 4, all slots carry the "list edge cases in // comments first" nudge (tools/freeze_nudges_cand1_all.json), same temps/seeds as frozen8 slots 0-3.
`tools/mix_eval.py` combines it with data/frozen8; every candidate is re-scored under frozen8's self-test suites. Plain null = 35 subsets (cand0 + 3 of frozen8's other 7).
| mix (plain + nudged) | oracle | self-test C picker | filter + cluster tie-break (D) | MBR | tokens/task |
|---|---|---|---|---|---|
| plain null mean +/- sd | 34.8 +/- 2.1 | 25.6 +/- 1.7 | 26.5 +/- 1.7 | 25.2 +/- 1.8 | 1277 |
| 3 + 1 | 33.5 | 27.5 | 28.0 | 26.0 | 1366 |
| 2 + 2 | 35.8 | 29.8 | 30.0 | 29.2 | 1463 |
| 1 + 3 | 37.0 | 31.0 | 31.0 | 29.0 | 1560 |
| 0 + 4 | 37.0 | 31.0 | 31.0 | 26.0 | 1657 |
- 400 paired slot trials: single-candidate passes 75 -> 83 (task-clustered sign-flip p=0.46). TS +0, React -4, Node +12 (p=0.073, one of three subgroups).
- No mix wins cleanly: oracle is at most +2.2 over the null (about 1 sd). Oracle flips vs null (0+4): +8.5 / -6.3.
- Picker C minus null, task-clustered: 2+2 +4.3 (p=0.038), 1+3 +5.4 (p=0.043), 0+4 +5.4 (p=0.10). Eight picker tests, none survives a multiple-comparison correction;
  the null also leaves out run-to-run variation.
- The earlier cand1 jump did NOT replicate. The same request twice (slot 1, nudge, seed 1) gave identical code on only 26/100 tasks and 21 vs 14 passes: seeded temp-0.7
  sampling is not reproducible here (likely batch-dependent float differences), so "same seed" is not a true pairing.
- Granite length (data/frozen_granite, all 120 candidates vs Qwen on the same 30 tasks): text outside the fence is ~9 chars (the fence itself), so fence prefill/stop saves
  nothing. Code is 2.5x longer (2,714 vs 1,083 chars; 82 vs 37 lines), comments are 27% of it (Qwen 1%), and Granite needs 1.27x more tokens per char.

## Night 3 (2026-12-02): single-slot core shootout (`-np 1`, temp 0, no TDD harness)
**Phase 0** (llama.cpp `0ac39e4`, not rebuilt): `--spec-type` has draft-simple/mtp/dflash/dflash2/dspark/lilicorr/eagle3 and ngram modes; `--slot-save-path` with
`/slots/{id}?action=save|restore`, per-request `lora`/`id_slot`, `--lora-init-without-apply`; archs `qwen35`, `gemma4`(+`-assistant`), `mellum2`. All planned candidates were runnable.
GGUFs fetched (size + sha256 checked, 718 GB disk free): Qwen3.5-9B UD-Q4_K_XL with MTP heads 6.1 GB + DFlash Q4_K_M 0.8 GB, Gemma 4 12B QAT q4_0 7.0 GB + MTP drafter 0.25 GB, Mellum 2.1 Thinking Q4_K_M 8.1 GB.

**Phase 1, 20-task stratified slice** (logs/run24/slice.txt; same pipeline as the 14B baseline: format rules + one tsc-error repair; s/task = LLM seconds; diagnostic, no stat rows;
an arm is aborted if its first 5 tasks average > 20 s). Arms: `setup/arm_server.sh`.
| arm | pass/20 | mean / p50 / p95 s | TTFT ms | decode tok/s | draft accept | median out tok | peak VRAM MB | sc-gen own RAM MB |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| 14B -np 1 | 9 | 17.0 / 13.0 / 45.7 | 582 | 32.9 | n/a | 309 | 10,031 | not sampled |
| 14B + 0.5B draft (n6, p-min 0.4) | 8 | 11.8 / 9.2 / 33.8 | 616 | 50.5 | 75% | 307 | 10,684 | 694 |
| Qwen3.5-9B plain | aborted (1/5, 33.0 s) | | | | | | | |
| Qwen3.5-9B + MTP | aborted (1/5, 21.0 s) | | | | | | | |
| Qwen3.5-9B + DFlash | 5 | 15.6 / 7.9 / 51.6 | 610 | 78.8 | 80% | 608 | 7,931 | 961 |
| Gemma 4 12B QAT plain | aborted (3/5, 21.3 s) | | | | | | | |
| **Gemma 4 12B QAT + MTP** | **12** | 17.3 / 11.7 / 45.2 | 711 | 67.3 | 78% | 609 | 7,904 | 1,926 |
| Mellum 2.1 12B-A2.5B Thinking | aborted (3/5, 57.6 s; two answers hit the 6,144-token cap) | | | | | | | |
Draft length on Gemma (6-task speed bench, `tools/spec_bench.py`): plain 35 tok/s (98 s wall), n-max 3 default **71** (50 s), n-max 6 61, n-max 8 + p-min 0.4 45.
Drafting is NOT bit-identical here: plain repeats itself 6/6 and drafted repeats itself 6/6, but drafted matches plain on only 2/6 at temp 0 (cause not isolated).
The sc-gen cgroup reads up to 4 GB because it counts reclaimable GGUF file cache; the process's own memory is the last column.

**Phase 1, full 100** (stat sheet, gemma4 `baseline`): **63% at 14.3 s/task** (p50 10.6, p95 35.1), TS 24/35, React 25/35, Node 14/30; TTFT 763 ms, 69.2 tok/s, draft accept 80%,
median 588 output tokens, VRAM 7.9 GB, own RAM 1.9 GB. Paired vs 14B plain (43% at 15.2 s): **+27 fixed / -7 broken** (TS +10/-1, React +11/-1, Node +6/-5).
First answer only (no repair turn): 53/100 at 10.5 s. The 14B's first-answer score was 39/100 (43 minus the 4 tasks its repair fixed).

**Phase 2: auto/manual router + warm domain brains** (`--brains auto|ts|react|node|general`, default off).
- Router (`src.router.route_domain`, CLI `python -m src.router route`): regex signals, TF-IDF fallback, CPU only. `tools/route_check.py` on the 100 dev prompts
  (user text only, not the harness's ```ts/```tsx line): **96/100, 0.5 ms mean, 3.1 ms max**. Rules written blind scored 84/100; signals were then added after looking at the misses, so 96% is optimistic.
- Brains: `prompts/brains/{ts,react,node,general}.md` (277-308 words, written by a subagent told to read nothing in the repo) + `registry.yaml` (`lora_path`/`lora_scale` hook,
  `python -m src.brains lora-flags`; no adapters exist yet). The system prompt in src/eval.py is unchanged; the playbook is appended after it.
- Warm-KV probes: `/slots/0?action=save|restore` to /dev/shm works with the drafter, but restore takes ~280-330 ms (target < 150) and each state is ~300 MB. `-np 4` id_slot pinning
  keeps drafting active at 9.7 GB VRAM with no restore cost. On Gemma a cached playbook did not buy a faster first token: ~1.2-1.45 s to process the ~260 remaining tokens
  vs 0.57-0.8 s for the same task with no playbook (cause not isolated).
- **Pinned-slot 100-task run: killed at task 97** when sc-gen hit its 4 GB host-RAM cap (own memory 4.18 GB; context checkpoints of ~140 MB each pile up in 4 slots). The fence
  killed only the server; no stats row. Partial, 97 tasks: 58 vs 60 baseline (+11 / -13), 17.6 vs 14.6 s/task. `--ctx-checkpoints 3` still reached ~3.0 GB and evicted the prefix on 4 of 24 requests.

Full 100 paired A/B (stat sheet; B = `-np 1`, tmpfs restore, `CRAM=0`, `--ctx-checkpoints 4`):
| | A: gemma4 + MTP | B: A + router + warm brains |
|---|---:|---:|
| pass (TS / React / Node) | **63** (24 / 25 / 14) | 62 (23 / 25 / 14) |
| first answer, before repair | 53 | 47 |
| paired flips | | +10 / -11 (TS +2/-3, React +5/-5, Node +3/-3) |
| s/task mean / p50 / p95 | 14.3 / 10.6 / 35.1 | 16.1 / 12.5 / 33.8 |
| time to first token mean | 763 ms | 1,721 ms (restore 329 ms) |
| decode tok/s / draft accept | 69.2 / 80% | 66.8 / 80% |
| peak VRAM MB / server own RAM MB | 7,908 / 1,885 | 7,908 / 1,384 (+1.2 GB saved states in tmpfs) |
Server settings differ besides the brains (B has no RAM prompt cache, which removes ~0.23 s per request of overhead that A pays), so B's true cost is not smaller than +1.8 s.
**Not kept** (gate was >= +4 pts at <= +0.5 s, or faster first token with no accuracy loss). Code stays as an off-by-default option.

**Phase 3 gate: FAIL; EvalPlus HumanEval+ not run.** Best system = Gemma 4 12B QAT + MTP: 63% at 14.3 s. Gate A needs >= 50% (met) and <= 8.0 s (missed by 6.3 s); B needs <= 5.0 s.
Without the repair turn: 53% at 10.5 s, still 2.5 s over A. Bottleneck is output length at ~69 tok/s: first answers average 648 tokens (median 588; about twice the 14B's on the slice),
and 31/100 tasks pay a second ~12 s repair call that rescues 10. About 18% of output characters are comments (6-answer sample).

## Morning summary (night 3)
| | pass | s/task | VRAM |
|---|---:|---:|---:|
| 14B plain (old best, stat row "baseline (re-timed)") | 43% | 15.2 | 10.0 GB |
| **Gemma 4 12B QAT + MTP drafter, -np 1 (new best)** | **63%** | **14.3** | **7.9 GB** |
| same + router + warm brains | 62% | 16.1 | 7.9 GB |
Run the new best: `setup/arm_server.sh gemma4-mtp` then `python -m src.eval --model gemma4 --label "..."`.
Open items: not-bit-identical drafting; Mellum 2.1 Instruct and its MTP drafter untested; Qwen3.5-9B / Mellum / DFlash GGUFs (~15 GB) can be deleted if unwanted.
Possible next one-change runs: ask for no comments in the user message (cuts output length); try a newer llama.cpp build (would need a re-baseline).

## Night 4 (2026-12-02/03): moonshot accuracy lab on Gemma 4 12B
Start 22:33, 7 h cap. Reference check before any harness edit: 100/100.

### Phase 0: cleanup and failure audit (no GPU)
- Deleted the Qwen3.5-9B (+ its DFlash drafter) and Mellum 2.1 Thinking GGUFs (14 GB). Their `arm_server.sh` arms are removed in Phase 1.
- KV cache: the champion server passes no `-ctk/-ctv`, so both are the build default `f16` (tonight's arms pass `f16` explicitly).
- Answer length (6 tasks x 3 saved server settings = 18 first answers, by characters): prose outside the code fence 0.5%, comments 18.8%, code incl. blank lines 80.7%.
- The 63% run (37 fails): TS 11 (8 type, 2 test, 1 timeout), React 10 (5 type, 5 test), Node 16 (6 type, 10 test). 6 of the 19 type errors are raised only in the
  hidden test's use of the API (the solution compiles alone, so the one compile retry never sees them).
- The 63% run did not save its code, so the audit reads the code of the router A/B run (same model, playbook appended), which failed the same tasks:

| task | why it fails although it was meant to work |
|---|---|
| node-03 path containment | invented requirement: calls `realpathSync` on the root, throws when the root does not exist |
| node-08 CLI parser | silent logic bug: `--no-<name>` lookup misses the declared flag |
| node-09 UTF-8 stream fix | silent logic bug: hand-rolled byte-boundary code is wrong; also wraps the stream error |
| node-12 directory diff | silent logic bug: relative paths built from root + file name (every path wrong) |
| node-14 retry with backoff | spec constraint dropped: abort during the backoff sleep is not raced |
| node-17 NDJSON batcher | Node typing gap: `Transform<...>` is not generic |
| node-18 task pool | async bug: the pool never resolves; `RangeError` is not thrown synchronously (async function) |
| node-23 safe compress fix | spec constraint dropped: writes the destination directly, so an abort destroys an existing file |
| node-25 file cache fix | spec constraint dropped: returns the cached buffer itself; wrong LRU accounting |
| node-26 job queue | compile error left after the retry (this copy) |
| ts-16 defined keys | spec constraint dropped: "own enumerable" (copies non-enumerable keys) |
| ts-29 token bucket | API shape misread: returns a function, not an object with `tryConsume` |
| react-19 typeahead | rules-of-hooks violation: compiles, crashes on interaction |
| react-24 tabs | undefined identifiers (this copy; the 63% copy failed on behaviour) |
| react-25 undo hook | stale closure: `useCallback(..., [])` keeps the initial state |

**Why Node lags (14/30):** its tasks are graded on runtime behaviour under failure (streams, abort, atomic writes, concurrency), where a compile check gives no signal.
The sample is mostly dropped failure-path requirements and plain async/path logic bugs, plus a few Node typing gaps. No ESM/CJS mismatch seen.
About half of these would show up just by running the code; the dropped requirements need someone to compare behaviour against the spec.

### Phase 1: speed foundation and wild cards (same 20-task slice; Night 3 champion there: 12/20 at 17.3 s, 67 tok/s)
Speed bench: 6 tasks, first answer + a retry-shaped rewrite turn (`tools/spec_bench.py --retry`), temp 0, `-np 1`, KV `f16`. Slice runs are diagnostics (no stat rows).

| Gemma 4 12B serving (6-task bench) | turn 1 wall / tok/s / accept | rewrite turn wall / tok/s / accept | VRAM MB |
|---|---|---|---:|
| MTP (champion) | 50.7 s / 67.7 / 81% | 57.4 s / 72.5 / 95% | 7,901 |
| 1A: MTP + ngram-map-k4v (comma stacking works) | 51.9 s / 66.3 / 77% | 56.5 s / 74.5 / 88% | 7,901 |
| 1B: DFlash n-max 3 | 172.4 s / 18.7 / 0% | 186.1 s / 18.3 / 0% | 9,341 |
| 1B: DFlash n-max 4 (1 task) | 53.2 s / 16.1 / 0% (MTP: 13.0 s) | 56.5 s / 15.8 / 0% | |
| 1B: DFlash n-max 3 + ngram (1 task) | 45.1 s / 18.6 / 0% | 46.9 s / 18.8 / 1% | |

n-gram sizes 8/16 and 6/24 (1 task) did not help either (rewrite 73 / 71 tok/s, turn 1 acceptance drops to 68 / 60%). The DFlash card names plain
`google/gemma-4-12B-it` as its target (tested on llama.cpp b9831); on the QAT q4_0 target and our build nothing is accepted. Not pursued further.

| 20-task slice | pass/20 | mean / p50 / p95 s | verdict |
|---|---:|---|---|
| Night 3: Gemma 4 + MTP | 12 | 17.3 / 11.7 / 45.2 | champion |
| 1A: Gemma 4 + MTP + ngram | 12 | 17.9 / 13.0 / 42.0 (decode 62.7, accept 71%) | no speedup: dropped |
| 1C: Mellum 2.1 12B-A2.5B Instruct, plain | 10 | 11.4 / 7.0 / 35.3 (72 tok/s) | not promoted (needs > 12, or 12 at half the time) |
| 1C: Ornith 1.5 9B, default thinking | aborted | 43.9 s mean over 5; thinking used the whole 2,048-token cap, no module in 4 of 5 | not promoted |
| 1C: Ornith 1.5 9B, thinking budget 512 | aborted (3/5) | 36.7 s mean over 5 | not promoted |

**Phase 2 serving config: Gemma 4 12B QAT + MTP, unchanged** (context raised to 16k for the long synthesis turn; VRAM 8.0 GB).
GGUFs fetched tonight (sha256 verified): DFlash drafter 0.44 GB, Mellum 2.1 Instruct 8.1 GB, Ornith 1.5 9B 5.8 GB.

### Phase 2: moonshot lab on the same 20-task slice (Gemma 4 12B + MTP, 16k context, temp 0; diagnostics, no stat rows)
Code: `src/moonshot.py` (`--arch think|inspect|diff|think-inspect` in `src.eval`), paired lab `tools/moonlab.py`. s/task is wall time
(model calls + tsc + probe runs). Prompts see the task text, compiler output and what the model's own probe printed; hidden tests grade afterwards.
- Budgets are per request (`reasoning_budget_tokens` + a closing message); thought text is never put back into the history.
- Sampling check (budget 512, 5 tasks): temp 0 3/5, card sampling (1.0 / 0.95 / 64) 3/5 with one syntax error. Temp 0 used everywhere.
- Probe: written from the task text only, `probe()/log()/attempt()/snap()`, no assertions; 2 s per probe, 8 s watchdog per vitest process.

| first pass (lab v1) | pass/20 | s/task | notes |
|---|---:|---:|---|
| plain base draft (re-measured) | 11 | 15.3 | Night 3 same slice: 12 |
| A: thinking, budget 512 | 12 | 29.2 | think 527 tok per call, all 25 calls hit the budget |
| A: thinking, budget 1024 | 12 | 36.0 | think 1,039 tok per call, all 24 calls hit the budget |
| thinking, budget 768 (draft 2) | 12 | 31.8 | +3 / -2 vs base |
| B: run-and-inspect | 12 | 50.4 | +1 / -0; LGTM 7, repaired 8, rejected 4, unclear 1 |
| C: differential + synthesis | 13 | 83.8 | +4 / -2; 2-draft oracle 14/20; drafts agree 5/20 |

13/20 missed the 14/20 gate. The v1 logs showed mechanical losses: the probe file did not load on 8 draft runs (model syntax errors in the probe, or a broken module),
a logged DOM node dumped React internals into the prompt, one repair was cut off at the token cap, and 4 repairs / syntheses were thrown away on a compile error.
Generic fixes: one retry for a probe file that does not load; DOM nodes shown as tag + attributes + text; 3,072-token cap for rewrite turns; one compile retry for a
rewritten module; synthesis may answer USE A / USE B. **Second pass (lab v2) re-used the v1 drafts and probe code**, so only the later turns differ.
It is a second look at the same 20 tasks; one or two tasks of difference is noise at this size.

| second pass (lab v2) | pass/20 | s/task | vs plain base | verdicts |
|---|---:|---:|---|---|
| B: run-and-inspect | 12 | 59.3 | +1 / -0 | LGTM 7 (35%), repaired 7, rejected 6 |
| **hybrid: thinking draft (768) + inspect (512)** | **14** | 72.1 | +4 / -1 (vs its own draft: +2 / -0) | LGTM 9 (45%), repaired 8, rejected 3 |
| C: differential + synthesis | 14 | 93.1 | +4 / -1 | agree 5 (25%), synth 11, fallback 4; USE A/B never used |

2-draft oracle 14/20. Probe files fixed by the retry: 3. **Gate met by the hybrid and by C; Phase 3 champion = the hybrid** (same score, 23% faster, broke nothing its own draft had).

### Phase 3: full 100-task run of the hybrid (`--arch think-inspect`; stat-sheet row 2026-12-03 03:13)

| | Night 3 champion | hybrid | paired flips |
|---|---:|---:|---|
| **all (100)** | **63** | **70** | **+11 fixed / -4 broken** |
| TypeScript (35) | 24 | 25 | +2 / -1 |
| React (35) | 25 | 28 | +5 / -2 |
| Node (30) | 14 | 17 | +4 / -1 |
| mean s/task | 14.3 | 68.6 | p50 60.2, p95 119.6 |
| peak VRAM | 7.9 GB | 8.05 GB | `sc-gen` host RAM peak 3.25 GB (cap 4) |

- Fixed: ts-29, ts-32, react-02, react-17, react-18, react-23, react-30, node-01, node-03, node-12, node-19. Broken: ts-23, react-12, react-27, node-13.
- Remaining 30 failures: TS 8 type / 1 test / 1 missing export; React 5 test / 1 type / 1 timeout; Node 9 test / 4 type.
- **Where the gain comes from (stages inside this run):** the thinking draft (768) + one compile retry already passes **68/100** (+9 / -4 vs champion) in 31.6 s mean
  model time (p50 23.4, p95 67.8). The probe + inspect turns add 35.1 s mean model time, rescue 2 and break 0. Verdicts: LGTM 44 (40 of those passed),
  repaired 47 (28 passed), rejected 7 (1), unclear 1, type-only 1. 5 broken probe files fixed by the retry.
- **How solid it is:** exact paired sign test on 11 vs 4 flips: p = 0.12. Outside the 20 slice tasks used to pick the design: 51 -> 57 of 80 (+8 / -2).
  On the 20 slice tasks this run scored 13, not the lab's 14: at temp 0 only 3/20 thinking drafts came out character-identical between the two runs
  (2/20 changed pass/fail). The 14/20 gate was met inside run-to-run noise.
- **Latency:** 68.6 s/task is 4.5x over the 15.2 s budget. Defaults are unchanged; the Night 3 setup stays the default and the hybrid is opt-in.

### Phase 4: EvalPlus HumanEval+ gate: not triggered
Needed >= 75% dev pass, or >= 60% at <= 8.0 s/task. Got 70% at 68.6 s. Not run.

## Morning summary (night 4)
- Dev set: **63% -> 70%** (TS 25/35, React 28/35, Node 17/30) at **68.6 s/task**. The 75-85% target was not reached.
- Node lags because its tasks grade behaviour under failure (abort, atomic write, cache copies, async ordering), which compiles fine and fails at runtime.
- Speed arms and wild-card models: none beat the champion (Phase 1 tables).
- Moonshots on the slice: thinking alone 12/20, run-and-inspect 12/20, differential synthesis 14/20, thinking + inspect 14/20 (2-draft oracle 14/20 = 70%).
- Not run yet, worth one labeled run each: the thinking draft on its own as a cheaper accuracy mode; thinking only when the plain draft fails `tsc`.
- Checks at the end: `pytest` 39/39, reference 100/100, no `llama-server` left running. Final exam untouched.
- Not promoted GGUFs still in `models/` (Mellum 2.1 Instruct 8.1 GB, Ornith 5.8 GB, DFlash 0.4 GB; 698 GB free).
