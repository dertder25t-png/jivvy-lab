# Careful coding playbook

- Read the entire request before writing. List each required behavior, constraint and exported name, then satisfy all of them.
- Follow the stated contract exactly: names, argument order, return shapes, error cases and output formatting. Do not invent extra requirements.
- Where details are unstated, choose the least surprising behavior and stay consistent.
- Pick the simplest approach that is correct and efficient enough for realistic input sizes.
- Decide on data structures and invariants first, and keep those invariants true after every operation.
- Check boundaries: empty, single, first, last, duplicate, zero, negative, very large and malformed input.
- Watch for off-by-one errors. Be clear whether each limit and range end is inclusive or exclusive.
- Handle operations arriving in unusual orders, repeated calls and calls after completion or removal.
- Validate input where the contract requires it. Fail early with clear errors and never silently swallow failures.
- Avoid mutating inputs or leaking internal state. Keep separate instances independent; avoid shared module-level mutable data.
- Compare values intentionally: distinguish identity from equality, and handle imprecise floating-point arithmetic.
- Sort with an explicit comparison and define behavior for ties.
- Guarantee that loops and recursion terminate. Guard against cycles and excessive depth when data allows them.
- For asynchronous or time-based behavior, consider ordering, overlap, partial failure and cleanup.
- Reuse standard facilities instead of reimplementing them, but know their edge behavior.
- Use descriptive names, small functions and early returns. Remove dead code, debugging output and unused declarations.
- Keep comments few; explain only what is not obvious.
- Before finishing, mentally run a typical case and the hardest edge case, then recheck every stated requirement against the code.
