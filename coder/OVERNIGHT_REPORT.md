# Overnight report 2026-12-01 (branch overnight/2026-12-01)

## Morning Executive Summary (written at ~7 h; all 9 steps ran)
**1. Best pass rate + sec/task vs the 14B baseline.** Nothing tonight beat the existing numbers. The 14B plain baseline stays the target (43% at 15.2 s/task); best 7B pipeline on the sheet is still tdd+repair 33% at 30.5 s (run 21, not re-run). The only new labeled run is **Granite 4.2 8B plain: 23% at 58.6 s/task** (7B plain 20% at 8.4 s). Granite is far too slow, but it is a useful diverse candidate source: on 30 stratified tasks Qwen k=4 oracle 30% + Granite 4 cands 30% = **47% union** (5 Granite-only wins). No stat-sheet claim of improvement is made for the harness changes (see 2).
**2. Kept (commits on this branch) vs reverted/skipped.**
| step | outcome | commit |
|---|---|---|
| 1 React diagnosis | done: cap hits 0% (impl) / 2.9% (self-test gen); 4 of 5 inspected failures are logic errors, 1 is a shared strict-TS `catch (error)` mistake (react-19) | 875b0de, e029fba |
| 2 timing audit | done: **plain sec/task = LLM time only; --tdd sec/task also includes tsc + vitest**, so the 15.2 s budget is not apples-to-apples with the 7B --tdd runs (14B prompt_eval/eval split is not in the logs) | b051e75 |
| 3 harness speed | **KEPT**: self-test 8 s file cap + 3 s test timeout (offline vitest ~7.3 -> ~4.7 s/task; hung candidate 70 -> ~35 s) and native TS 7.0.2 `tsc` (identical errors on 45 tasks x 8 cands, 1.2 -> 0.18 s); `--reference` 100/100. No persistent vitest pool (spawn cost is only ~2 s; the real cost was hangs). 14B re-time skipped. Not validated by a labeled 100-task run | cbee661 |
| 4 early exit | no-go (9/100 exits, ~1.5% fewer tokens, no gain) | 40f0250 |
| 5 speculative decoding | no-go (acceptance 66-89% but 4 candidates 65-80% slower at -np 4; best -np 1 still slower than plain -np 4) | f731388 |
| 6 differential tests | no-go (0 of 6 / 0 of 13 wrong picks fixed; 7B judge position-biased) | 569afb7 |
| 7 Granite | probe GO (mode switching works), labeled baseline 23% @ 58.6 s, 30-task frozen set, Granite's self-tests no better than Qwen's | 027c98b, ea9e4fe, df2cf7b |
| 8 crossover | no-go (0 recovered of 78 triggered; do NOT build the AST transplanter) | 4580e39 |
| 9 placeholder/FIM probe | n_probs GO, FIM GO, UTF-8 stream alignment conditional GO | (this commit) |
**3. Crashes, stalls, anomalies.** Watchdog raised no OOM, no llama-server death and no 10-minute stall; VRAM peak 10.5 GB (Granite). Step 3 ran ~60 min over its cap and I lost ~45 min to my own mistakes (wrong Python for pytest and a waiter that never flagged it, a script crash, a prompt bug, `pkill -f` killing my own shell twice, an npm alias that silently re-pointed `.bin/tsc`): all itemised in "Time ledger and problems log". The React diagnostic rerun was slower than the earlier run on the same flags (52.6 vs 39.9 s/task, cause not found). `pytest` has 1 failure that needs the embedding server (not started tonight).
**4. Recommended first actions.**
 1. **Fix the timing definition, then re-time:** make plain runs record tsc/vitest time (or report --tdd without them) and run one labeled `--tdd --tdd-fast --tdd-repair` 100-task run on the new harness. That is the only way to turn tonight's measured ~3.5 s/task harness gain into a stat-sheet row, and it settles whether the 15.2 s budget is reachable at all (every 7B --tdd run is 30+ s).
 2. **Cost a mixed candidate plan (2 Qwen + 2 Granite low_effort) on the 30 frozen tasks** before spending more on pickers: Granite's diversity (+5 oracle tasks) is the only lever tonight that raised the ceiling; every tie-break, crossover and speed idea failed.
 Cheap extra: a one-line strict-TS rule ("narrow `unknown` in `catch` with `instanceof Error`") for the format rules (react-19).


Started: see logs/overnight/.start (epoch). Logs: logs/overnight/*.log (git-ignored).

---

## Step 2 (done early, code audit): what `sec/task` measures
| | plain run (src/eval.py) | --tdd run (src/tdd.py `solve`) |
|---|---|---|
| counts | LLM HTTP wall-clock of the answer call + the repair call (if `repair_retry` fired) | gen wall-clock + tsc + self-test vitest + repair (LLM + vitest) |
| excludes | the `compile_alone` tsc check that triggers the repair, ALL vitest, hidden grading | hidden grading (and diagnostic grading of every candidate) |
| fields | `seconds`, `tokens_per_sec`, `vram_mb` only | + `t_llm`, `t_tsc`, `t_vitest`, `t_other` |
- **Not measured identically.** The 14B's 15.2 s is pure model time (27/100 tasks had a repair call); the 7B --tdd numbers also pay tsc + vitest (~11 s/task on tdd-fast). An apples-to-apples comparison must either add the tsc/vitest time to plain runs or subtract it from --tdd.
- **LLM time in multi-slot runs is wall-clock per task**, not summed across slots (`t_llm = time.time() - t0` around the parallel batch). Note that k=4 candidates + 2 self-test suites = 6 concurrent requests on 4 slots (-np 4), so two queue.
- **14B prompt_eval vs eval split: not in the logs** (results/20261201-1330_14b.jsonl has only seconds/tokens_per_sec/vram). Cannot be derived without a rerun; see Step 3.

## Step 1: --tdd-fast React diagnosis (done; diagnostic, not on the stat sheet)
Old full run (results/20261201-1248, 100 tasks, 25%): impl cap hits **0/400** (0/140 React). That build did not log self-test cap hits, cut-off code or self-test timeouts, so I added `suite_capped` (src/tdd.py) and `SC_NO_STATS=1` (src/eval.py) and re-ran the 35 React tasks with the same flags (results/20261201-1829, `SC_NO_STATS`).
| React rerun (35) | value |
|---|---|
| pass | 8/35 (23%); oracle 9/35; picker misses: 1 tie-break |
| impl cap hits (1536) | 0/140 (0%) |
| self-test generation cap hits (1536) | 2/70 (2.9%) |
| cut-off code (unbalanced brackets) | 1/140 (false alarm, text balanced) |
| self-test batch timeouts / hung candidates | 2/35 tasks (react-18, react-29) / 7 candidates |
| sec/task: llm / tsc / vitest / other | 52.6: 41.7 / 1.0 / 9.9 / 0.0 (old run 39.9: 27.0 / 1.0 / 11.9) |
Cap hits are <= 5% for both impl and self-test calls, so no 2048 rerun. Instead: 5 failed React tasks (08, 18, 19, 20, 29) re-run with raw candidates saved (0/5 pass again) and classified by a Sonnet subagent:
| task | root cause |
|---|---|
| react-08 | logic: effect fires on every keystroke / rebuilt `rules` object, not on validity transitions |
| react-18 | logic: cleanup effect with `[pendingDeletions]` deps cancels earlier timers; self-test timeouts secondary |
| react-19 | **mechanical TS**: `catch (error) { error.name }` on `unknown` (TS18046) in all 4 candidates, tsc fails before any test runs |
| react-20 | logic: injected `now()` clock mishandled, wrong lap/pause maths |
| react-29 | logic: header checkbox wipes/ignores other pages' selection; self-test timeouts secondary |
Verdict: 0 premature `\n```` stops, 2 self-test-hang cases (secondary), 4 logic/hook, 1 shared mechanical strict-TS mistake. In all five, oracle = 0, so a better picker could not have helped. Anomaly: this rerun was 30-100 s/task, slower than the earlier run on the same flags (the 5-task rerun spent 39.8 s/task in vitest because of hung self-tests).
Possible follow-up (not done tonight, outside the queue): a one-line strict-TS rule ("in `catch`, narrow `unknown` with `instanceof Error`") for the format rules; react-19 is the clearest candidate.

## Step 3: harness speed (gate passed: tsc+vitest = 10.9 s/task on tdd-fast, > 7.6 s). OVER its 60 min cap (~120 min incl. ~25 min I lost waiting on a mis-targeted pytest)
**Where the harness time really goes** (no LLM; frozen8 cand0-3 re-scored, 100 tasks, tools in the scratchpad, logs/overnight/step3_*.log):
| | tsc | vitest | note |
|---|---:|---:|---|
| normal task (90 of 99) | 1.1 s | 2.1 s | process start-up + jsdom; this is ALL the "cold spawn" cost |
| hung self-test task (9 of 99) | 1.1 s | 58.7 s mean | batch timeout (35 s) + per-candidate rerun (35 s) = 70 s per hung candidate |
So the 9.8 s average vitest time is a **hang tail**, not spawn overhead. A persistent vitest pool could save at most ~1-2 s/task: **not built** (not worth the risk). happy-dom: not tried (would change test semantics).
| Variant (9 sample tasks / 7 normal tasks) | result |
|---|---|
| `--pool=threads` | vitest 11.2 -> 9.4 s (-16%) |
| `--no-isolate` | 11.2 -> 7.8 s (-30%) but shares module state between candidates: **not adopted** |
| `--testTimeout=3000` alone | node-20 71 -> 16 s, react-12 still 70 s (a candidate really loops) |
| **8 s per-file cap + 3 s per-test timeout (KEPT)** | slow-set mean 58.7 -> 29.9 s; over 99 tasks ~7.3 -> ~4.7 s vitest/task; pass sets identical to the unmodified harness (4 node-06 candidates differ vs an old cache in BOTH, so not caused by the change) |
| 5 s per-file cap | 4.5 s/task but node-21 hangs all 4 candidates: too tight, rejected |
**Native TypeScript 7.0.2** (npm `typescript` latest; installed as alias `typescript7`, `.bin/tsc7`; `.bin/tsc` stays 5.9.3): identical error counts on 45 tasks x 8 candidates (0 differences); tsc 1.21 s -> 0.18 s per task. `src/eval.py::_use_native_tsc` swaps it in for every `.bin/tsc` call; `SC_TSC=5` forces the old compiler. `python -m src.eval --reference`: **100/100 pass with TS 7**. pytest: 35 pass, 1 fail (`test_library_finds_recipe`: needs the embedding server on :8081, which is not running tonight; unrelated).
Expected effect on a --tdd-fast task: ~ -0.9 s tsc, ~ -2.6 s vitest (~ -3.5 s of ~34 s). Not a labeled 100-task run (no time budget tonight): **no stat-sheet row, so this is a measured harness speed-up, not a claimed score change**. Pass rates cannot drop from tsc (identical errors); the timeout change could mark a >3 s test as failed.
**14B re-time on the faster harness: SKIPPED** (30 min, and the budget compare is dominated by the plain/tdd measurement mismatch from Step 2, not by harness speed; plain `seconds` never included tsc/vitest). The 15.2 s budget stands. Time-split gate for Steps 4+: LLM-bound.
Gotcha found: installing the alias with `npm install` re-pointed `.bin/tsc` to TS 7 (both packages ship a `tsc` bin); I restored the 5.9.3 link. package.json/package-lock now list `typescript7`; run `ln -sfn ../typescript/bin/tsc evalkit/node_modules/.bin/tsc` after a fresh `npm install` if `.bin/tsc` points at typescript7.

## Step 4: causal early-exit (offline, data/frozen k=4; diagnostic): NO-GO
Rule: accept cand0 at once if tsc clean + required exports + all of its self-tests pass (>= 3 tests). No lookahead over cand1..3. Scored with the current harness (8 s cap, TS 7).
| rule | early exits | cand0 hidden-pass among exits | overall pass vs current picker (25) | gen tokens saved |
|---|---:|---:|---:|---:|
| 100% of tests pass, >=3 tests | 9/100 | 7/9 (picker also 7/9) | 25 (delta 0) | ~1.5% |
| >=80% pass | 12 | 8/12 | 24 (-1) | ~2.1% |
| >=60% pass | 24 | 11/24 | 23 (-2) | ~5.3% |
Why it can't pay: cand0 fails tsc on 35/100 tasks, has no usable self-tests on 13, and passes 0 of its own tests on 19. Self-tests are too often wrong to trust a single candidate. Projected sec/task: ~ -0.5 s of ~34 s at best (token estimate from frozen raw replies, ratios only).
Runner concurrency: all k=4 candidates + 2 self-test suites go out at once (6 requests on `-np 4` slots, two queue). Correction after Step 5's measurement: 4 parallel candidate streams give ~87 tok/s aggregate vs ~39-60 tok/s single stream, so parallel slots do help (~1.5-2x); skipping candidates saves their tokens but not 3/4 of the wall-clock. Wave splitting not implemented.

## Step 5: speculative decoding, 7B + 0.5B Q8_0 draft (diagnostic): NO-GO
Build flags (llama.cpp 0ac39e4+): `--spec-type draft-simple --spec-draft-model models/qwen2.5-coder-0.5b-instruct-q8_0.gguf --spec-draft-n-max N --spec-draft-n-min 2 --spec-draft-p-min P -ngld all -devd Vulkan1` (not `--spec-type draft`, not `--draft-max`). Draft GGUF present (676 MB). Bench = the 4 tdd-fast candidate requests per task (same prompts, prefill, stop, temps, seeds), wall-clock per task; acceptance from the server's own `timings.draft_n / draft_n_accepted`.
| setup | tasks | wall s/task | agg tok/s | draft acceptance | VRAM |
|---|---:|---:|---:|---:|---:|
| -np 4 baseline (4 in parallel) | 8 | **17.0** | 86.6 | n/a | ~6.3 GB |
| -np 4, n-max 6, p-min 0.4 | 8 | 28.3 | 51.3 | 72.7% | 7.2 GB |
| -np 4, n-max 8, p-min 0.4 | 8 | 31.0 | 46.9 | 66.1% | 7.2 GB |
| -np 4, n-max 8, p-min 0.75 | 8 | 30.8 | 46.7 | 87.3% | 7.2 GB |
| -np 4, n-max 6, p-min 0.75 | 8 | 30.3 | 48.0 | 89.3% | 7.2 GB |
| -np 1 baseline (4 sequential) | 5 | 24.7 | 38.7 | n/a | |
| -np 1, n-max 8, p-min 0.75 | 5 | 26.9 | 35.9 | 89.1% | |
| -np 1, n-max 6, p-min 0.4 | 5 | 20.9 | 44.5 | 71.8% | |
Verdict: acceptance clears 65% everywhere, but at -np 4 speculation makes wall-clock 65-80% WORSE (verification batches fight the parallel slots), and the only -np 1 gain (-15%, n6/p0.4) is still slower than plain -np 4 (17.0 s). Rule "wall-clock for 4 candidates actually drops" fails, so the 20-task accuracy slice was not run. Nothing kept; server flags unchanged. (Single-stream numbers here, 38.7 tok/s, are below llama-bench's ~60, so this -np 1 comparison is noisy; the -np 4 result is not.) n-min 2 only; p-min 0.4/0.75 and n-max 6/8 covered, -np 1 partially (3 of 5 configs, to save time).

## Step 6: differential test synthesis for tie-breaks (offline, frozen8 k=4 and k=8 views; diagnostic): NO-GO with the 7B
Trigger = 2+ top candidates tied on self-tests AND the tied candidates disagree on hidden tests (the only cases where a tie-breaker can change anything; counted from cached self-test results). Top two in tie-break order -> diff (<= 3500 chars) -> 7B writes ONE test (<= 256 tokens; TS/Node: one call + `__out(result)`; React: render + one interaction + `__out(document.body.innerHTML)`) -> run on both candidates -> if outputs differ, two 7B judge calls with A/B order swapped; pick changes only if both agree.
| view | triggering ties | current pick right | wrong picks fixed | right picks broken | outputs diverged | judge consistent | added s/trigger |
|---|---:|---:|---:|---:|---:|---:|---:|
| k=4 | 15 | 9 | **0 / 6** | 0 | 2 | 0 | 4.4 |
| k=8 | 22 | 9 | **0 / 13** | 0 | 6 | 1 | 4.9 |
Upper bound for context: +6 pts at k=4 (24 -> 30), +13 at k=8. Findings: (1) the first 7B prompt made it call the function twice and compare inside one test (test files run separately per candidate); a corrected prompt fixed that (v2 is what is reported). (2) Even then 5 of 15 (k=4) / 11 of 22 (k=8) pairs gave NO-OUTPUT (test threw or hung: node/http/React-hook tasks) and 12-15 gave identical output (the model's input did not exercise the diff). (3) The 7B judge is position-biased: swapping A/B flipped its answer almost every time, so the consistency rule vetoed the change. Cost if it worked: ~4.5-5 s per triggered tie x 73% tie rate = ~3.5 s/task. Not implemented. Retry idea only if a stronger judge is used (the 14B, or Granite): the generation side works, the judging does not.

## Time ledger and problems log (what the minutes went to, and what I lost to things not working)
Wall-clock minutes from my own timestamps (approximate; "cap" = the plan's time cap).
| Step | cap | actual | what the time was | extra time caused by problems (worst case, my mistakes marked *) |
|---|---:|---:|---|---|
| 1 React diag | 35 | ~55 | 35-task rerun ~33 min (React at 52 s/task), 5-task rerun + subagent ~10 | ~6 min: Python buffered stdout so the watchdog saw nothing, restart*; `pkill -f` killed my own shell*; per-task monitor spammed turns, stopped |
| 2 audit | 20 | ~5 | code reading only | none |
| 3 harness | 60 | ~123 | profiling + 4 parity/timing runs ~60 min of CPU work, tsc 7 parity ~3, reference+pytest ~8, edits | ~25 min idle: the pytest I started used the system Python (no pytest), failed instantly, my waiter never flagged it*; ~5 min: `npm install` of the TS 7 alias silently re-pointed `.bin/tsc` at TS 7, caught and restored* (one parity run's tsc timings partly used TS 7); hung self-tests (70 s each) made every offline re-score slow |
| 4 early exit | 20 | ~17 | scoring 100 tasks x 4 candidates, twice | ~6 min: script crashed at its last line (undefined variable), data lost, rerun* |
| 5 speculative | 45 | ~27 | 9 server restarts + 8 benches | none broken; each server restart ~20-30 s |
| 6 differential | 50 | ~12 | 2 offline passes over 37 ties | ~5 min: first prompt made the 7B compare inside one test (my prompt bug*), rerun; `pkill -f` killed my shell again and left a duplicate process briefly* |
| 7 Granite | 150 | in progress (baseline alone ~95) | Granite 8B plain run is ~55 s/task (4x the 7B's 12-15 s) | ~4 min: first launch used the system Python without `joblib`*, watchdog counting bug* (fixed); the real cost is Granite being slow, so only a 30-task freeze fits |
Totals so far: ~170 min of that is real GPU/LLM runs (step 1 ~45, step 5 ~27, step 6 ~8, step 7 ~95), ~65 min is CPU harness measurement (step 3), ~45 min is mistakes/idle listed above, the rest is analysis and writing.
No watchdog alerts all night: no OOM, no llama-server death, no 10-minute stall, VRAM peak 10.5 GB (Granite), 6.3-7.2 GB (Qwen 7B).

## Step 7: Granite 4.2 8B probe, baseline, 30-task freeze (done; baseline is on the stat sheet, the rest is diagnostic)
**Server/mode switching:** `--jinja -np 4 -c 32768`, modes via `chat_template_kwargs` through `config.yaml` (`granite` = enable_thinking false; `granite-low` = enable_thinking true + low_effort). Caps: non-thinking 1536 (tdd-fast cap, under the 2048 limit), low_effort **3072** (config changed from 4096). `granite-think` skipped on purpose.
**5-task probe (ts-04, ts-10, react-02, react-08, node-02), temp 1.0 / top_p 0.95:**
| mode | reasoning present | reasoning tokens median / max | answer tokens median | code extracted | capped | `<think>` leaked |
|---|---|---|---|---|---|---|
| non-thinking | 0/5 | 0 / 0 | 642 | 5/5 | 0 | no |
| low_effort | 5/5 | 28 / 337 | 568 | 5/5 | 0 | no |
Mode switching works in this build. Verdict: GO.
**Labeled plain non-thinking baseline (stats row "granite-4.2-8b non-thinking plain (baseline)", temp 0, 100 tasks):** **23%** (TS 9/35, React 7/35, Node 7/30; easy 19/60, hard 4/40) at **58.6 s/task** (7B plain 20% at 8.4 s; 14B plain 43% at 15.2 s). Failures: type-error 47, test-fail 30 (Granite writes many strict-TS errors). Gap closed vs 14B: (23-20)/(43-20) = 13%, at ~4x the 14B's time: far over the latency budget. Caveat: graded with TS 7 (the TS 7 parity check covered Qwen candidates only).
**Freeze (data/frozen_granite, 30 stratified tasks: 10 per topic, evenly spaced by id; 2 non-thinking + 2 low_effort candidates at temp 1.0 seeds 1,2; 1 Granite self-test suite `a`, no drivers):** full 100 was impossible (freeze ~77 s/task plus a 105 min baseline), so this is the plan's stratified-30 fallback. Frozen in ~40 min, 0 request errors.
| | non-thinking (2 cands/task) | low_effort (2 cands/task) |
|---|---|---|
| single-candidate hidden pass | 7/60 (12%) | 9/60 (15%) |
| oracle (either of 2) | 5/30 | 7/30 |
| completion tokens median / p95 / max | 765 / 1536 / 1536 (cap) | 754 / 1822 / 2816 |
| candidates that hit the cap | 9 across both modes (of 120) | |
Granite oracle (all 4) = 9/30. **Union oracle with Qwen 7B k=4 (same 30 tasks): Qwen 9 (30%), Granite 9 (30%), union 14 (47%).** Granite-only wins: 5 tasks (TypeScript 1: ts-32; React 2: react-01, react-08; Node 2: node-16, node-19). Qwen k=4 completion tokens median 279 / p95 601 (unfast raw replies), Granite ~2.7x longer.
**Do Granite's self-tests help score the Qwen candidates?** (Qwen cand0-3 of the same 30 tasks scored by each suite; hidden tests only grade the pick)
| suite used | tests | fail on all 4 candidates (0/4) | picker correct | top ties |
|---|---:|---:|---:|---:|
| Qwen a+b (current) | 261 | 126 (48%) | 9/30 | 21 |
| Qwen a | 113 | 56 (50%) | 9/30 | 26 |
| Granite a | 121 | 56 (46%) | 9/30 | 27 |
| Qwen a+b + Granite a | 382 | 182 (48%) | 9/30 | 21 |
No: Granite's tests are not better (46% vs 48-50% 0/4, identical pick accuracy). The value of Granite is as a diverse candidate source (+5 oracle tasks on this slice), not as a test writer. Cost: ~77 s per task to generate its 4 candidates + suite on this GPU, which is why it is not close to the latency budget. A mixed 4-candidate plan (e.g. 2 Qwen + 2 Granite low_effort) is the thing to cost out tomorrow; low_effort looks better than non-thinking (oracle 7 vs 5, 15% vs 12% per candidate) but n=30.

## Step 8: candidate crossover on zero-verification tasks (offline, data/frozen k=4; diagnostic): NO-GO, do NOT build the AST transplanter
Trigger (no hidden tests used for the decision): no candidate is tsc-clean + has the required exports + passes ALL of its own self-tests. Top two by (compiles, self-test passes) -> one 7B call (temp 0, fence prefill, 1536 cap): "types/exports/structure from one, logic from the other" -> re-verify with tsc + the same self-tests -> accept only if it compiles and beats both parents' self-test score. Ran 78 triggered tasks (25 min deadline; interleaved by topic: 24 TS, 27 React, 27 Node; type-only tasks skipped) with 0 errors.
| measure | value |
|---|---|
| crossover compiles | 58/78 |
| accepted by verification alone | **1** (and it fails the hidden tests) |
| crossover passes hidden tests (diagnostic) | 13/78, **all on tasks where an original candidate already passed** (16 such tasks) |
| **recovered tasks (no original candidate passed hidden, crossover does)** | **0** (TS 0, React 0, Node 0) |
| added time per triggered task | 10.3 s LLM + 1.4 s check = ~11.7 s |
Threshold in the plan: 3+ recovered tasks to justify a deterministic AST transplanter. Result: 0, so skip it. Side finding: of the 78 triggered tasks, 16 had a candidate that passes the hidden tests but not its own self-tests (wrong self-tests), which matches the Step 4/6 picture that self-tests are the weak link, not candidate composition.

## Step 9: placeholder + FIM feasibility probe (feasibility only; no orchestrator built)
Probe script: scratchpad `step9_probe.py` (HTTP only, no eval/project data), server = Qwen2.5-Coder-7B-Instruct, `-np 4`.
| question | result | verdict |
|---|---|---|
| raw `/completion` with `n_probs` (5), streamed and not | works; each entry has `token, id, bytes, logprob, top_logprobs` (5 alternatives); 8-token call 0.43 s | **GO** |
| streamed token/logprob counts align on multi-byte UTF-8 | 48 tokens = 48 entries (+1 final stats chunk) for ASCII-only, CJK-only, emoji-only and accents-only streams; concatenated entry `bytes` decode to exactly the streamed text, 0 replacement chars. BUT one mixed CJK + emoji + accent stream gave **40 entries for 48 predicted tokens** (reproducible; the exact token class that merges/drops entries was not isolated within the cap) | **CONDITIONAL GO**: key the orchestrator on cumulative `bytes`/text, never on token counts, and check `tokens_predicted`; re-test with real code before relying |
| Qwen2.5-Coder FIM tokens | `<|fim_prefix|> <|fim_suffix|> <|fim_middle|>` tokenize (parse_special) to single ids 151659 / 151661 / 151660; 3/3 test holes filled correctly (`return a + b`; `return Math.min(Math.max(x, lo), hi);`; `reduce((a, b) => a + b, 0);`). 2 stopped cleanly on EOS; the third ran past the hole until the 48-token limit | **GO** (needs an `n_predict` cap and a stop strategy for the middle) |
| not tested | placeholder-stream orchestration, n_probs cost at scale, FIM through the chat endpoint (it is `/completion` only) | |
