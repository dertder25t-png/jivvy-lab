import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const CATALOG_URL = "http://localhost/api/catalog";

export const defaultHandlers = [
  http.get(CATALOG_URL, () =>
    HttpResponse.json([
      { isbn: "111", title: "Dune", pages: 412 },
      { isbn: "222", title: "Emma", pages: 380 },
    ]),
  ),
];

export const server = setupServer(...defaultHandlers);
