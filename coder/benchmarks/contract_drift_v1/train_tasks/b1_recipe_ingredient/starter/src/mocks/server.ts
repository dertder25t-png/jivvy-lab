import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const defaultHandlers = [
  http.post("http://localhost/api/recipes/:slug/lines", () => HttpResponse.json({ slug: "default", lineCount: 1 })),
  http.get("http://localhost/api/ingredients/:id", ({ params }) =>
    HttpResponse.json({ id: String(params.id), name: "Default" }),
  ),
];

export const server = setupServer(...defaultHandlers);
