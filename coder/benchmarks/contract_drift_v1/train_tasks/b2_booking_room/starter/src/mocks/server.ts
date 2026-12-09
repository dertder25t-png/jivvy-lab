import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const defaultHandlers = [
  http.get("http://localhost/api/rooms/:id/availability", ({ params }) =>
    HttpResponse.json({ roomId: String(params.id), available: true }),
  ),
  http.post("http://localhost/api/bookings", () => HttpResponse.json({ reference: "BK-default" })),
];

export const server = setupServer(...defaultHandlers);
