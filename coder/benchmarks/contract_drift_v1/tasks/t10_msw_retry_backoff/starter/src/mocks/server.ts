import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const TICKETS_URL = "http://localhost/api/tickets";

export const defaultHandlers = [
  http.get(TICKETS_URL, () =>
    HttpResponse.json([
      { id: 1, subject: "Printer on fire" },
      { id: 2, subject: "Password reset" },
    ]),
  ),
];

export const server = setupServer(...defaultHandlers);
