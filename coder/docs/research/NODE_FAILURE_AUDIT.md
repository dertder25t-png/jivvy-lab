# Node.js failure audit (run 20261205-0012, gemma4)

16 failed Node tasks: 10 failed Vitest, 6 failed tsc. Each final answer was re-graded on CPU with the harness's compiler, Vitest config and hidden tests. A cause counts as verified when a minimal fix, applied to a scratch copy, made that task's suite fully pass. All 16 are verified; none are unverified.

This file is meant to guide synthetic data, so it holds no evaluation code, tests, prompts or task-specific names or values.

## 1. Per-task causes

| Task | Stage | Failure category | Generic root cause |
|---|---|---|---|
| node-01 | tsc | wrong Node typings + syntax | Imports a member the module variant does not provide, and uses a loop-control statement where no loop encloses it. |
| node-03 | vitest | unrequested filesystem dependency | A path computation that should be purely lexical requires the base directory to exist on disk. |
| node-08 | vitest | parsing order + off-by-one | A special token form is looked up before it is normalised, and the prefix is then stripped by the wrong length. |
| node-09 | vitest | stream error propagation | The original error is replaced by a new wrapper, so the caller loses the rejection cause's identity. |
| node-11 | vitest | HTTP alternate-branch contract | The short-circuit response omits a header that the full response sets and the short one must also carry. |
| node-12 | vitest | relative path derivation | Relative keys are built from the root plus the leaf name, which keeps the root in the key and drops intermediate directories. |
| node-14 | vitest | injected dependency ignored (+ abort) | A caller-supplied timing function is accepted but a built-in timer is used. Hidden behind it: the already-cancelled check sits inside the retrying error handler. |
| node-17 | tsc | wrong Node typings + signature + stream callbacks | Treats a stream class as generic; uses positional parameters where an options object was required; never signals completion from the stream hooks, so the stream stalls. |
| node-18 | vitest | async concurrency | Work is started twice per item and refilled without checking the in-flight count. Argument validation inside an async function rejects when it should throw synchronously. A corrected second version was left unwired and also lacked the limit guard. |
| node-19 | tsc | strict TS callback typing + encoding | A hand-written callback type makes an optional argument mandatory. Behind it: the chunk's encoding marker is passed to a decoder that does not accept it. |
| node-20 | tsc | invented API + shutdown | Overrides server members that do not exist, so nothing is tracked. Behind it: forced shutdown only repeats the graceful close and never terminates open connections. |
| node-22 | tsc | syntax | A function-type return annotation is left incomplete in front of an arrow body. This is the only fault. |
| node-23 | vitest | atomic write + abort signal | Writes straight to the final destination and deletes it on failure, destroying earlier content. A signal that is already aborted is never noticed. |
| node-24 | tsc | syntax + HTTP replay semantics | A curried factory is written as two parameter lists with no returned function. Behind it: a header union type is not narrowed; the wrong payload is stored for replay; server failures are cached; the mismatch check cannot be reached for completed entries. |
| node-25 | vitest | cache copy semantics + recency order | Callers get the cached mutable object itself. Recency uses a coarse wall clock, so ties make eviction order intermittently wrong. |
| node-26 | vitest | state accounting | A gauge for waiting work is increased but never decreased as items move to other states. |

## 2. Top recurring runtime patterns (pass tsc, fail Vitest; 10 tasks)

1. **Async state bookkeeping drifts: 3** (node-18, node-25, node-26). In-flight limits, state counters or recency order are not kept exact across transitions.
2. **Failure or alternate path breaks the caller-visible contract: 3** (node-09, node-11, node-23). The main path works; the error, short-circuit or cleanup path loses information, omits output or damages existing data.
3. **Caller-supplied control inputs not honoured: 2** (node-14, node-23). An injected timer or a cancellation signal is accepted but bypassed or checked at the wrong moment.

Also: name/path derivation errors, 2 (node-08, node-12); needless filesystem dependency, 1 (node-03). node-23 appears in patterns 2 and 3. The grouping is a judgement call; the per-task causes are what was tested.

## 3. Type-error group (6 tasks)

- Wrong or invented Node APIs and typings: node-01, node-17, node-20.
- Self-inflicted strictness in a callback annotation: node-19.
- Malformed TypeScript around higher-order functions or illegal control flow: node-22, node-24 (node-01 also has the control-flow fault).
- Fixing only the compile errors is enough for node-01 and node-22. The other four (node-17, 19, 20, 24) still fail at runtime, so a compile-only repair loop cannot rescue them.
- Every task in this group used its repair attempt and the final code still did not compile.

## 4. Ideas for the next synthetic Node.js batch

Write these as new problems in unrelated domains, and screen them for similarity to the evaluation set so that scores stay meaningful.

- **Schedulers:** bounded parallelism with one single place that starts work; invariants on active, waiting and finished counts after every transition, including retries and failures.
- **Cancellation:** signal already aborted, aborted mid-wait and aborted mid-I/O; checks placed outside retry handlers; listeners removed afterwards.
- **Injected dependencies:** clocks, delays and readers that must be the only route used, with tests that record calls.
- **Safe file output:** temporary sibling then rename; prior destination preserved on every failure.
- **Errors:** pass the original error through; separate synchronous throws from rejections.
- **Streams:** every transform and flush path calls its completion callback; correct handling of chunk encodings and split characters; real type signatures without invented generics.
- **HTTP:** headers and status parity across branches; capturing what was actually sent; claiming shared state before the first await; not caching server failures; closing idle and stalled connections with the real server methods.
- **Caches:** defensive copies; logical sequence numbers for recency instead of wall-clock time.
- **Paths and tokens:** lexical versus on-disk resolution; relative paths across nested levels; normalise prefixed forms before lookup, deriving lengths from the prefix.
- **Compile repair pairs:** broken-then-fixed examples for higher-order function syntax, import sources across module variants, callback signatures and header union narrowing, where the fixed version also passes behaviour checks.
