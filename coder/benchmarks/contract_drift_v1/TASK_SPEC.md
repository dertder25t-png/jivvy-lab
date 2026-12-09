# Task layout contract (shared by all agents)

benchmarks/contract_drift_v1/
  harness/        tsconfig.json, vitest.config.ts, setup.ts  (FIXED, do not edit; setup.ts imports ./src/mocks/server and
                  fails tests on act() warnings and onUnhandledRequest:"error")
  node_modules/   shared deps (react 19, vitest 2, RTL, @testing-library/user-event, msw 2, jsdom, typescript 5)
  tasks/<task_id>/
    task.json     {"id","title","failure_mode","prompt","editable":["src/..."],"fixed":["src/..."],"target_tokens":N}
    starter/      full workspace `src/` tree (everything under src/) in the BROKEN state
    reference/    ONLY the editable files, in their correct (solved) form, same relative paths (src/...)
  Verification workspace = harness/* at root + starter/src + model files overwriting ONLY `editable` paths.
  `fixed` files (tests, src/mocks/server.ts + handlers) are always restored from starter, so the model cannot edit them.

Each task: 3-5 files under src/: types.ts, api.ts (or a hook file), Component.tsx, Component.test.tsx, plus
src/mocks/server.ts (exports `server = setupServer(...defaultHandlers)`; may also export handlers/helpers).
Tests (fixed): use `userEvent.setup()` (from @testing-library/user-event), `findBy*` for async assertions, MSW `server.use(...)`
per-test overrides with absolute URLs like http://localhost/api/...  (jsdom origin is http://localhost:3000 - use relative-safe
absolute URLs `http://localhost/api/...` AND call fetch with the same absolute URL in api.ts). No `any`, no @ts-ignore anywhere
(including tests and the reference). Tests must be deterministic and each task's `vitest run` finish in <10s total.
Do NOT use fake timers unless the task needs it (task 4 may; if so use vi.useFakeTimers with act() properly wrapped).
`prompt` in task.json: the instruction shown to the model: describe the symptom/requested change (not the solution), say tests
and mocks are fixed and visible, list editable files, and require output as full file contents, each in a fenced block whose first
line is `// FILE: src/<path>`. The prompt text itself is built by the runner by appending the starter contents of all files,
so task.json prompt should only contain the instructions.
target_tokens: approx 1.3x the token count (chars/3.5) of the editable reference files, rounded to 50.

Each task dir must have been verified by running in a temp copy (cp harness + starter/src, symlink ../../node_modules):
  - starter: `tsc --noEmit -p tsconfig.json` and/or `vitest run` FAILS for the intended reason (document in task.json "starter_fails": "tsc"|"vitest"|"both" + a one-line "why").
  - starter+reference overlay: tsc passes AND vitest passes with zero warnings in stderr, twice in a row (determinism), <10s.
Commands: `cd <tmp> && node_modules/.bin/tsc --noEmit -p tsconfig.json` and `node_modules/.bin/vitest run`.
