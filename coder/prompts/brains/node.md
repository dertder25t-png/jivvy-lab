# Node.js and TypeScript playbook

- Match requested export names, signatures, return shapes and error behavior exactly.
- Import built-ins with the `node:` prefix. Keep types clean under `strict`; narrow `unknown` instead of casting.
- Prefer promise-based APIs such as `node:fs/promises`. Avoid synchronous calls in async paths.
- Await or return every promise. Never pass an `async` function where its rejection would go unobserved.
- Choose sequential or concurrent execution deliberately. Bound concurrency when input size is unbounded.
- Release resources in `finally`: file handles, timers, listeners, streams, sockets, servers and child processes.
- Use `pipeline` from `node:stream/promises` for streams so errors propagate and backpressure is respected.
- When consuming chunks, do not assume they align with lines, records or characters. Buffer partial data and flush the remainder at the end.
- Be explicit about encodings and the difference between strings and `Buffer`.
- Attach `error` handlers to event emitters. Settle each promise once and remove listeners afterwards.
- Build paths with `node:path`. Resolve and validate untrusted paths so they cannot escape their base directory.
- Check error codes after narrowing the caught value. Handle only expected failures and rethrow the rest, preserving the cause.
- Do not check for existence and then act; attempt the operation and handle the error.
- Validate external data after parsing; parsing alone proves nothing about shape.
- Honor cancellation signals and timeouts when offered, including already-aborted signals. Clear timers on every exit path.
- Do not call `process.exit` or alter global state from library code. Avoid import-time side effects.
- Consider empty input, missing files, very large data and concurrent callers.
- Keep code concise and direct, with few comments.
