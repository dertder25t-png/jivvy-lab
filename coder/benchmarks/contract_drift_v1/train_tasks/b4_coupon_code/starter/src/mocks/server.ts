import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const defaultHandlers = [
  http.post("http://localhost/api/coupons", () => new HttpResponse(null, { status: 201 })),
  http.get("http://localhost/api/coupons/:code", ({ params }) =>
    HttpResponse.json({ code: String(params.code), usesLeft: 1, expiresInMinutes: 1 }),
  ),
];

export const server = setupServer(...defaultHandlers);
