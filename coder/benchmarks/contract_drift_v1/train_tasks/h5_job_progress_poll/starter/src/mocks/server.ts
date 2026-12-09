import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

/** Number of progress requests the mock server has received, per job id. */
export const requestCounts: Record<string, number> = {};

export function resetCounts(): void {
  for (const k of Object.keys(requestCounts)) delete requestCounts[k];
}

// Jobs finish on their 3rd request (40, 80, 100). "slow" never finishes; "missing" is 404; "broken" is 500.
export const defaultHandlers = [
  http.get("http://localhost/api/jobs/:job/progress", ({ params }) => {
    const jobId = String(params.job);
    const n = (requestCounts[jobId] = (requestCounts[jobId] ?? 0) + 1);
    if (jobId === "missing") return new HttpResponse(null, { status: 404 });
    if (jobId === "broken") return new HttpResponse(null, { status: 500 });
    if (jobId === "slow") return HttpResponse.json({ jobId, percent: 10, phase: "running" });
    const percent = Math.min(100, n * 40);
    return HttpResponse.json({ jobId, percent, phase: percent >= 100 ? "done" : "running" });
  }),
];

export const server = setupServer(...defaultHandlers);

// jsdom's AbortSignal is not accepted by Node's native fetch ("Expected signal to be an instance of
// AbortSignal"). This shim sits outside MSW's fetch interception: it strips the signal and rejects with an
// AbortError as soon as the signal aborts, which is the behaviour real browsers give callers.
const startServer = server.listen.bind(server);
server.listen = (options) => {
  startServer(options);
  const interceptedFetch = globalThis.fetch;
  globalThis.fetch = (input, init) => {
    const signal = init?.signal;
    if (!signal) return interceptedFetch(input, init);
    const { signal: _ignored, ...rest } = init;
    return new Promise<Response>((resolve, reject) => {
      const abort = () => reject(new DOMException("The operation was aborted.", "AbortError"));
      if (signal.aborted) return abort();
      signal.addEventListener("abort", abort, { once: true });
      interceptedFetch(input, rest).then(resolve, reject);
    });
  };
};
