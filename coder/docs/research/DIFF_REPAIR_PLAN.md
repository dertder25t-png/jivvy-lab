# Diff-distilled compiler repair: first test and gated plan

**Idea.** Plain Gemma 4 12B runs pay a second model call whenever the first answer fails `tsc` (`repair_retry`).
If the fixes are small and repeatable, teach the model to write the fixed answer the first time: train on
(task prompt → repaired answer) with the loss counted **only on the tokens the repair changed** (no compiler output in
the context). Unchanged tokens carry no gradient, so the adapter learns the fix and little else. Payoff is two-sided:
higher first-answer pass rate and fewer ~12 s repair calls (latency budget 15.2 s/task).

Nearest prior work found in one search: PAFT (arXiv 2604.03113, preservation-aware fine-tuning for minimal-edit
repair). That trains a *repair* model to edit minimally; this distils the repair *into the first answer*. Not a full
literature sweep.

## Step 1: zero-cost test (no GPU, no model calls)

What the repo already records (stat sheet + ROADMAP, two independent 100-task plain baselines):

| run | final pass | first answer | repair fired | fixed to full pass |
|---|---:|---:|---:|---:|
| 2026-12-02 baseline (`results/20261202-2054_gemma4.jsonl`) | 63 | 53 | 31 | 10 |
| 2026-12-05 exp 43 (`results/20261205-0012_gemma4.jsonl`) | 63 | 53 | 31 | 10 |

So one round of tsc feedback rescues **10 of 31 (32%)** in both runs. `fixed = final − first answer` exactly,
because the retry only fires on answers that fail tsc and so could not have passed. Not yet known: how many of the
other 21 compile after the retry but fail tests, how many tasks are fixed in *both* runs, and how big the fixes are.

`tools/repair_pairs.py` gets those from the saved result files (each row keeps the raw first answer in
`calls[0].text` and the final code):

```
cd coder
python tools/repair_pairs.py results/20261202-2054_gemma4.jsonl results/20261205-0012_gemma4.jsonl \
  --recheck-tsc --pairs-out data/cache/repair_pairs_eval.jsonl --json-out data/cache/repair_pairs_summary.json
```
`--recheck-tsc` re-runs tsc on each draft and fix on the CPU inside the memory fence (for the TS error-code
histogram); drop it for a pure file read. Output: the table above plus compiles-only and still-broken columns,
distinct/stable fixed tasks, median changed lines.

### The pairs from Step 1 can't be used for training
They are fixes to the 100 frozen eval tasks. An adapter trained on them and scored on the same eval would be
memorising answers. The tool writes them with `trainable=false`, to `data/cache/` (git-ignored), and the training gate
counts them as 0. Even if this rule were bent, there are only ~10 gold pairs per run, far too few for a QLoRA.

### Gate A (decides whether to spend GPU on pair mining)
Go on only if all three hold:
1. Rescue rate ≥ 25% in both runs. **Met already (32%, 32%).**
2. Median fix touches ≤ 20% of the answer's lines (the signal is concentrated, so changed-token loss makes sense).
3. ≥ 6 tasks fixed in both runs (the fix is repeatable, not sampling luck).

## Step 2 (GPU, ask first): mine pairs on non-eval prompts
- Prompt pool: there isn't one yet (8 smoke tasks; the 178 router seeds are Stack Overflow questions, not specs).
  Need ~1,500 spec-style TS / React / Node tasks written fresh, never from eval text, each passed through
  `qlora_smoke.check_overlap` (12-word shingles vs eval). Recommended source: Gemma writes them itself (stays local).
- Run the same plain + repair pipeline at temp 0 and keep pairs where the draft fails tsc alone and the fix is tsc-clean.
  No hidden tests exist for these, so they are tsc-only pairs; Step 1's compiles-vs-fixed split says how often a
  tsc-clean fix is also correct.
- Yield estimate from Step 1: ~31% fire × ~40% tsc-clean ≈ 12% of prompts → ~180 pairs from 1,500 prompts,
  ~6 GPU hours (overnight).

### Gate B: ≥ 150 overlap-checked, tsc-verified non-eval pairs. Otherwise stop and log a dead end.

## Step 3 (GPU, ask first): small changed-token QLoRA in a memory-capped unit
- **Loss:** `src/diffmask.py`. Input = task prompt + repaired answer; labels only on repaired tokens that differ from
  the draft (token-level diff on the tokenizer's ids, ±2 tokens of context, end-of-turn always trained).
- **Control:** same pairs, ordinary full-answer SFT. Without it a gain can't be credited to the diff mask.
- **Settings:** r 8, alpha 16, lr 1e-4, 2 epochs, batch 1, seq 1536, gradient checkpointing, AdamW 8-bit.
- **Memory (run #44 died at ~20 GB host RAM while loading, then stuck in the driver):**
  1. Every job goes through `setup/train_unit.sh` (own systemd unit in streamcoder.slice, `MemoryMax` 10G, no swap,
     1 h runtime cap). It refuses to start while `sc-gen` is up, or if free RAM < cap + 2 GB.
  2. `src/ramguard.py` exits the job at 85% of the cap, measured on anonymous memory, so the stop happens in
     Python rather than as a kernel kill inside a GPU call.
  3. First a load-only probe (load NF4, one forward, exit). If loading the 23 GB bf16 checkpoint can't fit, quantize
     once and save the NF4 model (~8 GB) so later runs load that. Check whether Google publishes a QAT "unquantized"
     HF checkpoint for Gemma 4 12B: training on it would match the q4_0 QAT GGUF that's actually served.
- **Serve:** convert the adapter with llama.cpp `convert_lora_to_gguf.py`, start the gemma4-mtp arm with `--lora`.
  (Adapter trained on NF4 weights, applied to q4_0 QAT: a known mismatch; measured, not assumed away.)
- **Measure:** one labeled 100-task run, "gemma4 + diff-repair LoRA". Keep only if final pass ≥ 63 and first-answer
  pass rises (target ≥ 58) at ≤ 15.2 s/task; also report how many tasks still needed the repair call (baseline 31).
  The control adapter gets a 25-task slice as a diagnostic only.

## Files
- `tools/repair_pairs.py`: Step 1 measurement. `src/diffmask.py`: changed-token labels.
- `setup/train_unit.sh`, `src/ramguard.py`: memory-capped training unit.
- `tests/test_repair_pairs.py`: mask, outcome counting, "eval pairs are never trainable".
