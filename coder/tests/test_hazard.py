"""Checks for src/hazard.py. No model is called. The vitest-backed checks run hand-written probes against
hand-written synthetic modules (made-up tasks, unrelated to data/eval) and skip when evalkit has no node_modules."""
import pytest

from src import eval as ev, hazard

POOL = {"id": "syn-pool", "topic": "node", "difficulty": "hard",
        "prompt": "Export `mapLimit(items, limit, worker)` that runs the async `worker` on every item with at most "
                  "`limit` workers in flight at a time, and resolves to the results in input order.",
        "criteria": ["Never more than `limit` workers are in flight at a time.",
                     "Each item is passed to the worker exactly once.",
                     "If a worker rejects, mapLimit rejects with the original error object."]}

RETRY = {"id": "syn-retry", "topic": "node", "difficulty": "hard",
         "prompt": "Export `retry(fn, opts)` that calls the async `fn` until it resolves, up to `opts.tries` times, "
                   "waiting `opts.delayMs` between attempts using the injected `opts.sleep(ms)`.",
         "criteria": ["Waits between attempts only through the injected sleep function.",
                      "If `opts.signal` is already aborted, retry rejects without calling fn.",
                      "After the last failed attempt it rejects with the last error."]}

PLAIN_TS = {"id": "syn-ts", "topic": "typescript", "difficulty": "easy",
            "prompt": "Export `slugify(s)` that lowercases and joins words with dashes.", "criteria": ["Trims spaces."]}

POOL_PROBES = '''
hazard("counter", "never more than `limit` workers are in flight at a time", async () => {
  const g = gate();
  const p = mapLimit([1, 2, 3, 4, 5], 2, g.fn);
  await flush();
  expect(g.active).toBe(2);
  await g.releaseAll();
  await p;
  expect(g.maxActive).toBe(2);
  expect(g.calls).toBe(5);
});
hazard("error", "rejects with the original error object", async () => {
  const g = gate();
  const err = boom("worker failed");
  const p = mapLimit([1, 2], 1, g.fn);
  await flush();
  await g.fail(err);
  const r = await settle(() => p);
  expect(r.kind).toBe("reject");
  expect(r.error).toBe(err);
});
hazard("counter", "workers are processed in a random order", async () => { expect(1).toBe(2); });
'''

POOL_BUGGY = '''
export async function mapLimit<T, R>(items: T[], limit: number, worker: (x: T) => Promise<R>): Promise<R[]> {
  try {
    return await Promise.all(items.map((x) => worker(x)));   // ignores the limit
  } catch (e) {
    throw new Error("mapLimit failed: " + String(e));         // loses the original error
  }
}
'''

POOL_FIXED = '''
export async function mapLimit<T, R>(items: T[], limit: number, worker: (x: T) => Promise<R>): Promise<R[]> {
  const out: R[] = new Array(items.length);
  let next = 0;
  async function lane(): Promise<void> {
    while (next < items.length) { const i = next++; out[i] = await worker(items[i]); }
  }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, lane));
  return out;
}
'''

RETRY_PROBES = '''
hazard("control", "waits between attempts only through the injected sleep function", async () => {
  const s = fakeSleep();
  let n = 0;
  await retry(async () => { if (++n < 3) throw boom(); return n; }, { tries: 3, delayMs: 50, sleep: s.fn });
  expect(s.calls).toEqual([50, 50]);
  expect(timers.started).toBe(0);
});
hazard("control", "if `opts.signal` is already aborted, retry rejects without calling fn", async () => {
  let calls = 0;
  const r = await settle(() => retry(async () => { calls++; return 1; },
    { tries: 3, delayMs: 1, sleep: fakeSleep().fn, signal: abortedSignal() }));
  expect(r.kind).toBe("reject");
  expect(calls).toBe(0);
});
hazard("control", "this probe has a broken body", async () => { notDefinedAnywhere(); });
'''

RETRY_BUGGY = '''
export async function retry<T>(fn: () => Promise<T>, opts: { tries: number; delayMs: number;
    sleep: (ms: number) => Promise<void>; signal?: AbortSignal }): Promise<T> {
  let last: unknown;
  for (let i = 0; i < opts.tries; i++) {
    try { return await fn(); } catch (e) {
      last = e;
      if (opts.signal?.aborted) throw e;                                      // checked too late
      await new Promise((r) => setTimeout(r, Math.min(opts.delayMs, 5)));      // bypasses opts.sleep
    }
  }
  throw last;
}
'''

RETRY_FIXED = '''
export async function retry<T>(fn: () => Promise<T>, opts: { tries: number; delayMs: number;
    sleep: (ms: number) => Promise<void>; signal?: AbortSignal }): Promise<T> {
  let last: unknown;
  for (let i = 0; i < opts.tries; i++) {
    if (opts.signal?.aborted) throw opts.signal.reason;
    try { return await fn(); } catch (e) { last = e; if (i < opts.tries - 1) await opts.sleep(opts.delayMs); }
  }
  throw last;
}
'''


# ---------------------------------------------------------------- pure logic

def test_gate_fires_only_on_task_text_cues():
    assert hazard.hazards(POOL) == ["counter", "error"]
    assert hazard.hazards(RETRY) == ["error", "control"]
    assert hazard.hazards(PLAIN_TS) == []
    assert hazard.hazards({**POOL, "topic": "react"}) == []


def test_counter_needs_an_async_cue_unless_it_is_recency():
    sync = {"id": "s", "topic": "typescript", "prompt": "Export `wordCounts(s)` returning counts per word.", "criteria": ["x"]}
    lru = {"id": "l", "topic": "typescript", "prompt": "Export `Lru` that evicts the least recently used key.", "criteria": ["x"]}
    assert "counter" not in hazard.hazards(sync)
    assert "counter" in hazard.hazards(lru)


def test_probe_prompt_has_task_text_only():
    msgs = hazard.probe_messages(POOL, ["counter", "error"])
    user = msgs[1]["content"]
    assert ev.build_prompt(POOL) in user and "COUNTER" in user and "ERROR" in user and "CONTROL" not in user
    assert "mapLimit" in user


def test_vet_skips_uncited_and_unrequested_probes():
    body, probes = hazard.vet(POOL_PROBES, ev.build_prompt(POOL), ["counter", "error"])
    assert [p["valid"] for p in probes] == [True, True, False]
    assert body.count("hazard.skip(") == 1 and body.count("hazard(") == 2
    _, probes = hazard.vet(POOL_PROBES, ev.build_prompt(POOL), ["counter"])
    assert [p["valid"] for p in probes] == [True, False, False]


def test_cite_needs_three_words_and_ignores_quotes_and_case():
    text = ev.build_prompt(POOL)
    assert hazard.cite_ok("Each item is passed to the worker exactly once", text)
    assert hazard.cite_ok("with the ORIGINAL error object", text)
    assert not hazard.cite_ok("in flight", text)


def test_keep_repair_is_monotone():
    before = {"0": {"ok": True}, "1": {"ok": False, "error": "AssertionError"}, "2": {"ok": False, "error": "AssertionError"}}
    better = {"0": {"ok": True}, "1": {"ok": True}, "2": {"ok": False, "error": "AssertionError"}}
    trade = {"0": {"ok": False, "error": "AssertionError"}, "1": {"ok": True}, "2": {"ok": True}}
    assert hazard.keep_repair(before, better, True)
    assert not hazard.keep_repair(before, better, False)
    assert not hazard.keep_repair(before, trade, True)      # fixes two, breaks one that passed
    assert not hazard.keep_repair(before, before, True)
    assert not hazard.keep_repair(before, {}, True)


def test_broken_probes_do_not_count_as_failures():
    res = {"0": {"ok": False, "error": "ReferenceError"}, "1": {"ok": False, "error": "AssertionError"}, "2": {"skipped": True}}
    assert list(hazard.failing(res)) == ["1"] and list(hazard.live(res)) == ["1"]


def test_repair_prompt_shows_task_draft_and_failing_probe_source():
    body, _ = hazard.vet(POOL_PROBES, ev.build_prompt(POOL), ["counter", "error"])
    msgs = hazard.repair_messages(POOL, "```ts\nx\n```", body, {"1": {"kind": "error", "msg": "expected X to be Y"}})
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]
    assert msgs[1]["content"] == ev.build_prompt(POOL)
    assert "boom(\"worker failed\")" in msgs[3]["content"] and "expected X to be Y" in msgs[3]["content"]
    assert "never more than" not in msgs[3]["content"]       # passing probe 0 is not shown

# ---------------------------------------------------------------- real vitest on synthetic modules

needs_node = pytest.mark.skipif(not (ev.KIT / "node_modules" / ".bin" / "vitest").exists(), reason="evalkit not installed")


def _run(t, code, probes, kinds):
    body, _ = hazard.vet(probes, ev.build_prompt(t), kinds)
    return hazard.run_probes(t, code, body, "test")


@needs_node
def test_probes_catch_limit_and_error_identity_bugs():
    bad = _run(POOL, POOL_BUGGY, POOL_PROBES, ["counter", "error"])
    good = _run(POOL, POOL_FIXED, POOL_PROBES, ["counter", "error"])
    assert set(hazard.failing(bad)) == {"0", "1"} and bad["2"] == {"kind": "counter", "skipped": True}
    assert hazard.failing(good) == {} and len(hazard.live(good)) == 2
    assert hazard.keep_repair(bad, good, True)


@needs_node
def test_probes_catch_bypassed_sleep_and_late_abort_check():
    bad = _run(RETRY, RETRY_BUGGY, RETRY_PROBES, ["error", "control"])
    good = _run(RETRY, RETRY_FIXED, RETRY_PROBES, ["error", "control"])
    assert set(hazard.failing(bad)) == {"0", "1"}
    assert hazard.failing(good) == {}
    assert good["2"]["skipped"]                      # uncited probe never ran


@needs_node
def test_broken_probe_body_is_classified_as_probe_fault():
    probes = RETRY_PROBES.replace('"this probe has a broken body"', '"rejects with the last error"')
    res = _run(RETRY, RETRY_FIXED, probes, ["error", "control"])
    assert res["2"]["error"] == "ReferenceError" and "2" not in hazard.failing(res)


@needs_node
def test_solve_end_to_end_with_a_stub_model(monkeypatch):
    """Whole loop with a scripted model: buggy draft -> probes fail -> repair fixes both -> repair kept."""
    meta = lambda: {"secs": 0.1, "out_tokens": 10}  # noqa: E731
    replies = {"hazard-probes": "```ts\n" + POOL_PROBES + "\n```", "hazard-repair": "```ts\n" + POOL_FIXED + "\n```"}
    seen = []

    def fake_ask(model, msgs, kind, *a, **k):
        seen.append((kind, msgs))
        return {"text": replies[kind], "seconds": 0.1}, meta()

    def fake_draft(t, model):
        return dict(code=POOL_BUGGY, answer="```ts\n" + POOL_BUGGY + "\n```", errors="", repaired=False,
                    outs=[{"text": "", "seconds": 0.1}], calls=[meta()], llm_s=0.1)

    monkeypatch.setattr(hazard, "ask", fake_ask)
    monkeypatch.setattr(hazard, "plain_draft", fake_draft)
    monkeypatch.setattr(hazard.runmetrics, "task", lambda outs, calls: {})
    code, info = hazard.solve(POOL, type("A", (), {"model": "stub"})())
    assert info["probe_status"] == "repair" and info["n_cited"] == 2 and info["n_fail"] == 2
    assert info["repair_kept"] and info["n_fail_after"] == 0 and "async function lane" in code
    probe_user = next(m for kind, m in seen if kind == "hazard-probes")[1]["content"]
    assert "Promise.all(items.map" not in probe_user       # probe writer never sees the draft
