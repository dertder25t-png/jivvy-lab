// Run 23: incremental reporter. Appends one JSON line per finished test FILE to $SC_PROGRESS, in the same shape the json reporter
// uses (assertionResults), so a killed batch still yields the results of every file that completed.
import { appendFileSync } from "node:fs";

function collect(task, anc, out) {
  for (const t of task.tasks ?? []) {
    if (t.type === "test" || t.type === "custom") {
      const st = t.mode === "skip" || t.mode === "todo" ? "skipped" : t.result?.state === "pass" ? "passed" : t.result?.state === "fail" ? "failed" : "pending";
      out.push({ ancestorTitles: anc, title: t.name, status: st, failureMessages: (t.result?.errors ?? []).map((e) => String(e?.message ?? e)) });
    } else if (t.type === "suite") {
      collect(t, [...anc, t.name], out);
    }
  }
}

export default class ProgressReporter {
  onInit(ctx) { this.ctx = ctx; this.done = new Set(); }
  onTaskUpdate(packs) {
    const p = process.env.SC_PROGRESS;
    if (!p) return;
    for (const [id] of packs) {
      const t = this.ctx.state.idMap.get(id);
      if (!t || t.type !== "suite" || !t.filepath || this.done.has(id)) continue;
      const s = t.result?.state;
      if (s !== "pass" && s !== "fail" && s !== "skip") continue;
      this.done.add(id);
      const results = [];
      collect(t, [], results);
      const err = (t.result?.errors ?? []).map((e) => String(e?.message ?? e)).join(" | ").slice(0, 300);
      try { appendFileSync(p, JSON.stringify({ e: "finish", file: t.filepath, state: s, results, err, t: Date.now() }) + "\n"); } catch {}
    }
  }
}
