# Addendum to TASK_SPEC.md (read TASK_SPEC.md first; everything there still applies)

Python for tooling: /home/caleb/Documents/jivvy/coder/.venv/bin/python  (ignore the harmless sys.prefix RuntimeWarning).
Run from the benchmark dir (/home/caleb/Documents/jivvy/coder/benchmarks/contract_drift_v1).

## Verifying a task with the real verifier (do this, not hand-rolled tsc/vitest)
  PY=/home/caleb/Documents/jivvy/coder/.venv/bin/python
  # starter must score < 1.0 for the intended reason:
  $PY - <<'X'
  import json,sys; from pathlib import Path; from reward_verifier import score
  t=Path("tasks/<id>"); k=json.loads((t/"task.json").read_text())
  print(score(t,{p:(t/"starter"/p).read_text() for p in k["editable"]}))
  X
  # reference must score >= 1.0 (and run it twice for determinism):
  $PY reward_verifier.py tasks/<id> tasks/<id>/reference --tokens 1
(for train tasks use train_tasks/<id>). Reference dir layout: reference/src/<editable files>, so the 2nd argument works.
Reference must hit reward 1.10 with --tokens 1 or 1.00 without; zero act() warnings; <10s.

## Optional task.json key
"tsconfig_extra": {"verbatimModuleSyntax": true}  -> merged into compilerOptions for that task only (isolatedModules is already on).
Remember: with verbatimModuleSyntax, type-only imports MUST use `import type`; value imports of classes/enums/consts must be plain imports.

## Rules for every task in this batch
- Starter state may NOT use `any`/`as any`/@ts-ignore; reference neither. Fixed files (tests, mocks, and any provided helper in types.ts) are never editable.
- Editable set must be 2-3 files, whole task 4-6 files under src/. task.json also needs: "starter_fails": "tsc"|"vitest"|"both", "starter_fails_why", "target_tokens" (~1.3x reference tokens, chars/3.5, round to 50).
- The prompt describes required behaviour + contracts, names the editable files, and ends with the fenced `// FILE: src/<path>` output instruction exactly as in tasks/t5_error_retry/task.json. State every contract detail needed (class names + where they are defined, field names, message wording asserted in tests) so a competent model is not guessing.
- Tests must use userEvent + findBy*/waitFor, MSW via `server.use`, jsdom; keep deterministic.
- Do NOT copy or reuse entity names/schemas from existing tasks: forbidden words: Notification, Reaction, Invite, UserId, useSearch, usePolling, ItemList, Item (as a type name), Counter. Also do not read other agents' directories (tasks/t6..t10, train_tasks/*) for ideas; the only existing tasks you may read for layout are tasks/t1..t5.
- Touch only your own task dirs. Final report <=6 lines: per task id, starter_fails, ref reward, ref vitest seconds, target_tokens.
