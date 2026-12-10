# Making the small model act big: ranked plan (2026-12-10)

**Rule:** the model stays Gemma 4 12B (and Qwen 7B class). Everything below is software or a small adapter around it.

**Where we are.** Plain Gemma: 63/100 at ~15 s/task. Slow think-inspect mode: 70/100 at ~68 s. Inside that slow run,
the thinking draft + one compile retry already scored 68 at ~31 s; the probe and inspect turns added only +2 for 35 s more.
So almost all of the slow mode's gain comes from *thinking before writing*. The plan is built on that fact.

## 1. Fast first, slow only when the answer looks risky (software add-on, no training)

**Idea.** Run the plain answer. If a cheap, model-free signal says it is risky, pay for the thinking draft on that task only.
Signals: the first answer failed `tsc` (fires on 31/100), or the task text calls for Node runtime hazards
(`src/hazard.hazards`, fires on 32/100). The model never grades itself.

**Prior work.** Thinkless (arXiv 2505.13379) and "Think Less, Code Better" (ICLR 2026) learn when to think from the prompt;
AutoMix-style cascades use the model's self-check. Here the trigger comes from compiling the fast answer plus fixed
task-text cues. Modest novelty; the value is a quick, visible win with no training.

**Honest caution.** The tsc-only version already ran on a 25-task slice: 16/25, same as plain. The hazard cue targets
Node, the weakest area (14/30 plain), where the slow mode fixed 4 tasks and broke 1.

**First experiment (CPU, 1 minute, laptop result files):**
`python tools/escalation_replay.py --plain results/20261205-0012_gemma4.jsonl --slow results/20261203-0313_gemma4_think-inspect.jsonl`
It replays 7 policies fixed in advance on the two existing runs (no threshold tuning on the eval). If one beats plain
at under ~35 s/task, give it one labeled live run. **Win looks like:** 67-68% at ~30 s (half the slow mode's time).

## 2. Think-delta distillation: put the thinking into the fast answer (main bet)

**Idea.** On fresh, non-eval prompts, get both the plain answer and the slow answer. Keep pairs where the slow answer
compiles and its own runtime probe runs clean. Train a small LoRA so the plain mode writes the slow answer directly, with
the loss counted **only on tokens where the two answers differ** (`src/diffmask.py`). Tokens the fast mode already gets
right carry no gradient, so a small adapter spends itself on the decisions thinking changes.

**Prior work.** System 2 distillation (Yu et al. 2024), ThinkSwitch (arXiv 2606.01080, answer-only SFT), masked
self-distillation (arXiv 2607.22629, uniform per-token KL over the whole answer). None weight the loss by where the thinking
and non-thinking answers diverge, and none filter pairs by running the code. That combination is the new part.

**Built today (no GPU needed to build, GPU needed to run):** `tools/think_delta.py`, on the same non-eval task pool
and eval guard as the diff-repair miner (`data/mining/pool.jsonl`, `src/mining.EvalGuard`, `tools/expand_tasks.py`).
- `mine`: plain answer + think-inspect answer per pool task; re-runs the slow mode's own probe on its final answer.
- `pairs`: CPU filter (compiles, probe clean, not rejected, answers differ), reports changed-line fraction.

**First experiment (GPU, ask first):** `mine --limit 30` for a yield check (~45 min), then ~300 pool tasks overnight (~85 s each, ~7 h).
**Gate:** at least 150 kept pairs and median changed-line fraction at or under 0.35. Then a diff-masked QLoRA via
`setup/train_unit.sh`, with a full-answer SFT control on the same pairs. **Win looks like:** plain mode at 66-68% and
still about 15 s/task. Can share the adapter with the diff-repair pairs (`DIFF_REPAIR_PLAN.md`): same pipeline.

## 3. A second model family writes the runtime probes

**Idea.** Mixing model families was the only thing that raised the best-possible score (Qwen+Granite 30% to 43%), because
different families have different blind spots. Use that diversity in the *checker*, not the writer: a different small
model writes the assertion-free runtime probe for Gemma's answer; Gemma still writes and repairs the code.

**Prior work.** Cross-family verification exists ("When Does Verification Pay Off?", arXiv 2512.02304; correlated
verifier cascades, arXiv 2607.13918), but there the second model judges. Here it only chooses what to poke, and the
runtime reports what happened.

**First experiment (GPU, ~1 h):** the 30 Node tasks, Gemma's own probe vs a Qwen probe on the same plain drafts. Count,
as a diagnostic only, how often each probe makes a hidden-test-failing draft crash or misbehave. VRAM is tight with both
loaded (about 8 + 4.7 GB on 12 GB), so run the probe model on CPU (probes are short) or a 3-4B model.

## Parked
Already dead: retrieval router, speculative decoding, answer splicing, early exit, placeholder-and-fill. Open but lower:
compiler-span token-level RL (overlaps arXiv 2603.16158).

## Order of work when the laptop is back
1. Run the escalation replay (1 min). If a policy wins, one labeled run (~45 min).
2. Grow the pool (`setup/overnight_mine.sh` does this for diff-repair), then `think_delta.py mine` overnight.
3. Probe-writer diagnostic on Node, while pairs are counted.
