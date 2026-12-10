# Hazard probes: a runtime self-check for three Node failure patterns

Status: built and unit-tested, **not yet run against the model and not scored**. No stat-sheet row exists.

## Why
The Node audit (NODE_FAILURE_AUDIT.md) found that 10 of 16 failed Node tasks compile but break at runtime in three
recurring ways: async bookkeeping drifts, failure or alternate paths break the caller contract, and caller-supplied
timers or abort signals are ignored. The generic self-tests from Phase A (src/tdd.py) rarely separated candidates,
mostly because the model has to guess exact output values. These three hazards can be measured without guessing.

## What it does (`--mode hazard-probe`, src/hazard.py)
1. **Plain draft**, identical to the plain pipeline (one compile-error retry).
2. **Gate on task text only.** Cue words decide which of `counter`, `error`, `control` apply. React and type-only
   tasks are skipped. On the 100 frozen prompts the gate fires on 32 tasks (Node 20/30, TS 12/35); the cue lists
   were written from the audit's generic causes and were not tuned on the eval prompts.
3. **Probe request from the task text alone** (never the draft), so it runs in parallel with the draft
   (`SC_HAZARD_SERIAL=1` turns that off). Up to 2 probes per triggered hazard, max 6.
4. **Trap instruments** in the probe runtime, so a probe measures the hazard directly:
   `gate()` (async work the probe controls: active, maxActive, calls, done, waiting), `timers.started` (global timers the
   module started during the probe), `fakeSleep()` / `fakeClock()` (recording injectables), `settle()` (throw vs reject vs
   resolve vs still pending), `boom()` (an error object for identity checks), `abortedSignal()`.
5. **Cite check.** Every probe quotes the task sentence it checks. A quote that is not in the task text (3+ words,
   case and quote marks ignored) turns the probe into a skip before anything runs.
6. **One monotone repair.** Failing probes (their source + message) go back to the model with its draft. The repair
   is kept only if it compiles, fails strictly fewer probes, and breaks no probe that passed on the draft. Probes that
   die on a ReferenceError or SyntaxError are the probe's own fault and are ignored.

## Checks done here (no model, no eval tasks)
`python -m pytest -q tests/test_hazard.py`: 12 tests. The vitest-backed ones run hand-written probes against
hand-written synthetic modules (a bounded `mapLimit`, an injected-sleep `retry`), buggy and fixed:
- limit ignored and error wrapped: both probes fail on the buggy module, pass on the fixed one, repair kept;
- built-in timer instead of injected sleep, abort checked only inside the retry handler: both caught;
- uncited probe skipped; a probe with a broken body is classed as a probe fault;
- whole loop with a scripted stub model: probes fail, repair fixes both, repair kept, probe writer never saw the draft.

## Run it (needs caleb's go-ahead; nothing has been run)
```
python -m src.eval --model gemma4 --mode hazard-probe --label "hazard-probe v1" --slice 25   # quick read
python -m src.eval --model gemma4 --mode hazard-probe --label "hazard-probe v1"              # full 100
python tools/stats.py
```
Compare against #43 plain (63%, 14.99 s/task). The summary reports `rescued`, `broken`,
`probe_flagged_passing_draft` (false alarms) and `probe_missed_failing_draft`, so the probes' own precision is
visible separately from the pass rate.

## Risks to watch
- **Latency.** Untriggered tasks cost nothing. Triggered ones add one probe call (overlapped with the draft only
  if the server has 2+ slots), ~2-4 s of vitest, and a repair call when a probe fails. The 15.2 s budget may not hold
  on the full set; the `llm_probe_s`, `harness_probe_s` and `llm_repair_s` means show where the time goes.
- **Wrong probes.** The cite check and the monotone rule limit damage, but a wrong probe can still push a repair that
  passes the probe and breaks a hidden requirement. `broken` counts exactly that.
