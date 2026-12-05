// Run 23: per-file "started" marker for the self-test batch watchdog. Loaded only when SC_PROGRESS is set (vitest.config.ts).
// setupFiles run in the worker BEFORE the test file (and the solution it imports) is evaluated, so a hang at import time
// still leaves a start marker, and the watchdog can tell "hung" apart from "never started".
import { appendFileSync } from "node:fs";

const p = process.env.SC_PROGRESS;
const w = (globalThis as any).__vitest_worker__;
if (p) {
  try { appendFileSync(p, JSON.stringify({ e: "start", file: w?.filepath ?? null, t: Date.now() }) + "\n"); } catch {}
}
