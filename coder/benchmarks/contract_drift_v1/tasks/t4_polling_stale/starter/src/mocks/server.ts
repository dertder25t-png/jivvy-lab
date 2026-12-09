import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

/** Number of status requests the mock server has received, per item id. */
export const requestCounts: Record<string, number> = {};

export function resetCounts(): void {
  for (const k of Object.keys(requestCounts)) delete requestCounts[k];
}

export const defaultHandlers = [
  http.get("http://localhost/api/items/:id/status", ({ params }) => {
    const id = String(params.id);
    requestCounts[id] = (requestCounts[id] ?? 0) + 1;
    return HttpResponse.json({ id, count: requestCounts[id] });
  }),
];

export const server = setupServer(...defaultHandlers);
