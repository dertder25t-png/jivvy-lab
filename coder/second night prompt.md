Here is our next phase of work based on the OVERNIGHT_REPORT.md findings. This plan replaces all earlier instructions. Work strictly in order, one change at a time, keeping strict eval hygiene (no eval tasks in prompts, training data, or caches).

## Global Rules
- Keep reports concise: one results table + max 3 lines of commentary per step.
- Verify feasibility against our exact build before coding; revert if it fails or exceeds our latency budget.
- Dropped / Killed (do not revisit): speculative decoding, 7B differential test judging, causal early exit, and AST candidate crossover.

---

### Step 1: Re-Time & Establish the New 7B Baseline
- **Context:** Step 2 proved that plain runs measure LLM time only, while `--tdd` runs include `tsc` + `vitest` time (making past comparisons apples-to-oranges). Furthermore, Step 3 integrated native TypeScript 7.0.2 (`tsc7`) and 8s/3s vitest caps, but we lack a labeled 100-task stat-sheet row for the new harness.
- **Action:** Run a full, labeled 100-task run using `--tdd --tdd-fast --tdd-repair` on the updated harness (TS 7.0.2 + timeouts). Record the true pass rate, total wall-clock time, and updated `LLM / tsc / vitest` time splits.
- **Goal:** Establish our new canonical 7B baseline to see how much the harness speedups improved our real stat-sheet row.

### Step 2: Mixed-Model Candidate Pool (Qwen + Granite)
- **Context:** Granite 4.2 8B plain is too slow (~58.6 s/task), but its outputs achieved a powerful **47% union oracle** when combined with Qwen (5 Granite-only wins on the 30-task frozen slice).
- **Action:** Build and test a mixed offline generation script on the 30 frozen tasks (`data/frozen`):
  - Generate **2 candidates with Qwen 7B** (non-thinking / tdd-fast) + **2 candidates with Granite 4.2 8B** (`low_effort` mode).
  - Score the combined 4-candidate pool through our standard picker and self-test suite.
- **Report:** Does the mixed pool capture close to the 47% oracle ceiling, and what is the average wall-clock generation time per task for this hybrid pipeline?

### Step 3: React Strict-TS Format Rule Patch
- **Context:** The Step 1 React diagnostic revealed that task `react-19` (and several other failures) failed purely due to a mechanical strict-TS error: `catch (error) { error.name }` on an `unknown` error type (TS18046) across all candidates[cite: 1].
- **Action:** Add a targeted, one-line strict-TS instruction to our prompt format rules / system instructions (e.g., *"In TypeScript catch blocks, explicitly narrow unknown error types using `if (error instanceof Error)` before accessing properties"*).
- **Report:** Re-run the 35 React tasks and measure how many points `react-19` and related strict-TS failures recover.

### Step 4: Placeholder + FIM Orchestrator Blueprint (Design Only)
- **Context:** Step 9 proved that raw `/completion` with `n_probs` and Qwen2.5-Coder FIM tokens are a clean `GO` (with UTF-8 stream alignment conditional on byte-level tracking)[cite: 1].
- **Action:** Write an architectural design doc (`FIM_ORCHESTRATOR.md`) specifying how to build an entropy-triggered placeholder injector that writes file skeletons via AR and fills high-entropy blocks using native FIM calls. Do not implement code yet; output the blueprint for review.