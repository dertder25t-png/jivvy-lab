# Placeholder + FIM orchestrator: design blueprint (not implemented)

Status: design for review. **Step 8.1 gate FAILED (section 11): the entropy trigger has no usable signal; 8.2 not run.** No orchestrator code written. Grounded in the 2026-12-02 feasibility probe (OVERNIGHT_REPORT.md, Step 9).
Eval hygiene applies unchanged: prompts never contain eval tests, references or task-specific hints; the self-tests the
orchestrator may use are the model's own (`src/tdd.py`).

## 1. Idea in one paragraph
Write the file as a **skeleton** with autoregressive (AR) decoding, and watch the per-token probabilities the server returns.
Where the model is unsure (a high-entropy block), cut the block out, leave a placeholder, keep writing the rest of the file,
then come back and fill each placeholder with the model's **native fill-in-the-middle (FIM)** mode, which sees both the
code before and the code after the hole. Target: fewer wrong guesses in logic blocks that depend on code written later
(the dominant failure class in the React audit: effects, handlers, closures), at no more tokens than one AR pass.

## 2. What the probe proved (the facts this design relies on)
| Fact | Evidence | Consequence |
|---|---|---|
| `/completion` + `n_probs: 5` returns per token `token, id, bytes, logprob, top_logprobs[5]`, streamed or not | probe, 0.43 s for 8 tokens | entropy is free; use `/completion`, not `/v1/chat/completions` |
| FIM tokens `<|fim_prefix|>` `<|fim_suffix|>` `<|fim_middle|>` are single ids (151659 / 151661 / 151660) with `parse_special` | probe | prompts can be built as raw strings |
| FIM fills were correct on 3/3 holes; 2 stopped on EOS, 1 ran past the hole to the token limit | probe | every fill needs `n_predict` cap + stop strings + a post-trim (section 6) |
| Stream entries are 1:1 with tokens for ASCII, CJK, emoji and accents, but one mixed multi-byte stream gave 40 entries for 48 tokens, while concatenated entry `bytes` still decoded to the exact text | probe | position by **cumulative bytes**, never by token count (section 5) |
| Instruct model, raw `/completion` | probe ran on Qwen2.5-Coder-7B-Instruct | the chat template (`<|im_start|>` blocks) must be built by hand for the AR skeleton pass |

## 3. Pipeline
```
 task prompt
    |  (1) AR skeleton pass: raw /completion, n_probs=5, stream, prefilled "```tsx\n"
    v
 skeleton file with N placeholders   <-- entropy trigger decides where (section 4)
    |  (2) static check: placeholders are in valid positions (section 6)
    v
 for each placeholder (left to right, 4 slots in parallel):
    |  (3) FIM call: prefix = file up to the hole, suffix = file after the hole (other holes still marked)
    v
 filled file
    |  (4) existing harness: tsc + the model's own self-tests (src/tdd.py), repair as today
    v
 candidate  -> joins the usual best-of-k pool
```
Placeholder text: `/*__HOLE_3__*/` in expression/statement position (always valid TS, never collides with user code;
reject the skeleton if the marker string appears elsewhere).

## 4. Entropy trigger (pass 1)
Per streamed token `i` take its 5 `top_logprobs`, renormalise over the top 5: `p_j`, then
`H_i = -sum p_j log p_j` and `m_i = p_top1`. A **block** is the body of a function, arrow function, `useEffect`/callback,
`if`/`else`/`switch` branch or `try/catch`, found with a tiny brace-depth tracker on the streamed text (bytes-based, section 5).
- Block score `S = mean(H_i)` over the first `W = 24` tokens of the body, plus `any(m_i < 0.35)`.
- **Trigger** when `S > theta` (start `theta = 1.0` nats, tuned on diagnostic data only) and the block is at least ~4 lines
  once finished (do not hole trivial one-liners).
- On trigger: stop the stream, truncate the text back to the block's opening `{`, append `/*__HOLE_k__*/`, then **resume AR
  after the block's closing brace**. Resuming means a new `/completion` call whose prompt is
  `template + skeleton-so-far + "}"`; with `cache_prompt: true` the shared prefix is reused (prompt cache is capped at 512 MB).
  The model is told, in the system text of the skeleton pass, that `/*__HOLE_k__*/` blocks will be filled later; it must not
  rely on their content, only on the signature/types around them.
- Fallback "design A" if on-the-fly cutting is too fiddly: ask the model to emit the markers itself (instruction-driven
  skeleton) and use entropy only to *choose which blocks to keep as holes* afterwards. Same pipeline from step (3) on.
- Cap: at most 4 holes per file (one per slot); beyond that keep the highest `S`.

## 5. Streaming and UTF-8 bookkeeping
- Keep a single `bytearray` of everything received; append each entry's `bytes`; decode lazily with `errors="ignore"` only for display.
- Block/brace tracking and hole offsets are **byte offsets**; convert to character offsets only when slicing the final string.
- After the stream ends, assert `decode(bytes) == concatenated content`; on mismatch discard the candidate (never repair silently).
- Do not use the token count to align entropy with text; store `H_i` against the byte offset where token `i` starts.

## 6. FIM fill (pass 2)
Prompt: `<|fim_prefix|>{text before hole}<|fim_suffix|>{text after hole}<|fim_middle|>`; `temperature 0` for cand0-style fills,
the same seeds/temps as `cand_plan` for sampled candidates. `parse_special: true`. Context beyond the file (the task statement) goes first in the
prefix as a leading comment block (`// Task: ...`, 1-2 lines of the requirements), since FIM mode has no chat turn.
- `n_predict` = 1.5 x the median body length seen so far, hard max 384; `stop: ["<|endoftext|>", "<|fim_pad|>", "<|file_sep|>"]`.
- **Post-trim** (the probe's 3rd hole ran on): cut the fill at the first point where brace depth returns below the hole's depth, or where
  the suffix text begins to repeat (longest common prefix of fill tail and suffix head > 12 chars).
- Several holes: fill left to right in parallel with later holes still shown as markers in the suffix; a second sweep (re-fill each hole
  given the others' fills) only if the first sweep fails tsc, because it doubles cost.

## 7. Where it plugs in, and the budget
- New module `src/fim.py` (the only new file) exposing `gen_candidate_fim(model, t, base, temp, seed) -> {"text", ...}` with the same return
  shape as `tdd.gen_candidate`, so `solve()` can put FIM candidates into the existing pool (`--tdd-fim`, off by default). Everything after
  generation (tsc batch, self-tests, picker, repair) is unchanged.
- Budget rule from CLAUDE.md applies: keep only if pass rate rises, or holds while time or VRAM drops. Current anchor: new 7B tdd-fast baseline
  26% at 33.9 s/task (NIGHT2_REPORT.md Step 1); plain 14B 43% at 15.2 s (LLM time only).
- Cost model per candidate: skeleton tokens + sum of hole tokens (about the same total as one AR file) + 1 extra prompt-eval per resume and per
  hole (~0.5-1 s each with the prompt cache). Expect +2-5 s/task over plain AR, mostly prompt re-evaluation. Not free, so it must buy accuracy.

## 8. Measurement plan (offline first, no live runs until the numbers justify them)
1. **Entropy signal check, no new generation:** re-run a few frozen tasks' candidates through `/completion` with `n_probs` (teacher-forced scoring
   of the *existing* candidate text) and test whether block `S` is higher in blocks that differ between a hidden-passing and a hidden-failing candidate of the same task.
   Gate: AUC > 0.65 over the diagnostic set, else stop (the trigger has no signal).
2. **Fill quality:** take frozen candidates, hole their highest-`S` block, FIM-fill it, compare hidden pass vs the original (diagnostic, never shown to a model). Gate: fills do not lose passes and recover >= 2 of the failing-candidate tasks.
3. **Live pool test:** `--tdd-fim` as one of 4 candidates, labeled run, 100 tasks, then `python tools/stats.py`.

## 9. Risks / open questions for review
- The instruct checkpoint may have weaker FIM than the base coder model (probe: 3/3 simple holes fine; hard logic holes untested).
- Resuming AR after a cut loses the model's own memory of the removed block; it may re-introduce the block's logic elsewhere. Mitigation: the system text forbids it, plus the static check.
- Entropy may mostly flag *stylistic* uncertainty (naming, formatting), not logic. Section 8.1 tests exactly this before any build.
- The UTF-8 stream mismatch (40/48) was reproduced but its cause not isolated; the design avoids depending on it, but if the cause is dropped probability entries, entropy near multi-byte characters is understated (rare in code).
- React hook rules: a hole inside a component must not change hook order; the static check rejects holes that contain or sit between hook calls.

## 10. Decisions needed from you
1. OK to spend the 8.1/8.2 offline experiments before any implementation? (about 1 night of CPU/GPU, no new training.)
2. Prefer design B (on-the-fly cut/resume, section 4) or design A (instruction-driven markers, simpler)?
3. Is a +2-5 s/task overhead acceptable as the price of the experiment, given the 15.2 s budget is already unreachable for 7B pipelines?

## 11. Offline validation result (2026-12-02, diagnostic only, not a score, not on the stat sheet)
Script: `tools/fim_diag.py` (`score`, `analyze`). Method: teacher-forced scoring of the existing frozen candidates (84 candidates, the 21 tasks of
`data/frozen` that have both a hidden-passing and a hidden-failing candidate), one `/completion` call per token (`n_predict 1`, `n_probs 5`, prompt cache,
4 slots, ~7 min). This build has no prompt-logprob mode, so per-token calls were the only way. S = mean top-5 entropy over the first 24 body tokens of each
function/arrow body of at least 4 lines; 155 blocks. Pairs = (passing, failing) candidate of the same task, aligned blocks (same name/callee, different body text).
Hidden results only graded the pairs after scoring; they never reached a prompt.

| Signal (P fail-block > pass-block) | Failures | Pairs / tasks | AUC pooled | AUC task-macro | 95% CI (task bootstrap) |
|---|---|---|---|---|---|
| **S (pre-registered gate)** | all | 87 / 19 | **0.586** | 0.536 | 0.44 - 0.71 |
| S | logic (hidden test failed) | 58 / 13 | 0.517 | 0.405 | 0.30 - 0.67 |
| S | type error (tsc) | 27 / 10 | 0.704 | 0.625 | 0.50 - 0.88 |
| S over all body tokens / max token entropy | all | 87 / 19 | 0.62 / 0.62 | 0.57 / 0.57 | 0.45 - 0.77 |
| candidate-level max S | all | 67 / 20 | 0.537 | 0.533 | 0.37 - 0.71 |

- **Gate (AUC > 0.65): not met.** The headline AUC is 0.59 with a CI that includes 0.5; on logic failures, the case FIM is meant for, it is 0.52 (task-macro 0.41, i.e. no signal).
  The two other aggregates I also looked at stay below 0.65 on all failures. The one cell above 0.65 (type errors, 0.70) has a CI reaching 0.5, is a mechanical failure class,
  and was one of several cells looked at, so it is not evidence. Per the plan I stopped here: 8.2 (fill quality) was not run.
- **The design threshold was mis-scaled anyway:** theta = 1.0 nat never fires (block S ranges 0.05-0.47, median 0.16; only 2.3% of tokens have H > 1.0). The instruct model is
  sharp, and its uncertainty sits on single tokens (names, formatting), not at the start of blocks. Lowering theta cannot help: AUC is rank-based and does not depend on it.
- **Reading:** per-block entropy of the model's own greedy-ish text does not separate blocks that end up wrong from blocks that end up right, so there is nothing to tell the
  orchestrator *where* to put holes. A fixed rule (e.g. always hole the largest effect/handler body) would need a different justification, and none is tested here.
  Caveats: n = 21 tasks; candidates were scored under the freeze-time prompt (the night-2 catch-block rule line removed); sampled (temp 0.7) candidates are scored on tokens the model
  itself would not always pick.
