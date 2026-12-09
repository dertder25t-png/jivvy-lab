import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const ITEMS_URL = "http://localhost/api/items";

export const defaultHandlers = [
  http.get(ITEMS_URL, () =>
    HttpResponse.json([
      { id: 1, name: "Alpha" },
      { id: 2, name: "Beta" },
    ]),
  ),
];

export const server = setupServer(...defaultHandlers);
