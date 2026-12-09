import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const INVOICE_URL = "http://localhost/api/invoice";

export const defaultHandlers = [
  http.get(INVOICE_URL, () => HttpResponse.json({ id: 11, customer: "Globex", total: 250 })),
];

export const server = setupServer(...defaultHandlers);
