import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const defaultHandlers = [
  http.post("http://localhost/api/invites", () => HttpResponse.json({ ok: true, invitationId: "inv_default" })),
];

export const server = setupServer(...defaultHandlers);
