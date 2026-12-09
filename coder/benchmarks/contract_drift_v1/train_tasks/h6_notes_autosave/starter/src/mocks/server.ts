import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

/** Every PUT the mock server has received, as they arrived. */
export const saved: { id: string; text: string }[] = [];

export function resetSaved(): void {
  saved.length = 0;
}

// Note "locked" answers 409 and note "broken" answers 500; every other note is saved (200).
export const defaultHandlers = [
  http.put("http://localhost/api/notes/:id", async ({ params, request }) => {
    const id = String(params.id);
    const body = await request.json() as { text: string };
    saved.push({ id, text: body.text });
    if (id === "locked") return new HttpResponse(null, { status: 409 });
    if (id === "broken") return new HttpResponse(null, { status: 500 });
    return HttpResponse.json({ ok: true });
  }),
];

export const server = setupServer(...defaultHandlers);
