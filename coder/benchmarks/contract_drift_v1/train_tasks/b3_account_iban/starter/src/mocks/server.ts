import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const defaultHandlers = [
  http.post("http://localhost/api/accounts", () =>
    HttpResponse.json({ accountId: "acc_default", iban: "GB82WEST12345698765432" }),
  ),
  http.get("http://localhost/api/accounts", () => HttpResponse.json([])),
];

export const server = setupServer(...defaultHandlers);
