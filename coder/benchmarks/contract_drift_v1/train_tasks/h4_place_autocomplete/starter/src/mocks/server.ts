import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const defaultHandlers = [
  http.get("http://localhost/api/places", ({ request }) => {
    const prefix = new URL(request.url).searchParams.get("prefix") ?? "";
    return HttpResponse.json([{ id: `${prefix}-1`, name: `${prefix} City`, region: "North" }]);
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
