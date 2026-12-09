import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const productUrl = (sku: string) => `http://localhost/api/products/${sku}`;

export const defaultHandlers = [
  http.get(productUrl("kb-100"), () =>
    HttpResponse.json({
      sku: "kb-100",
      title: "Mechanical Keyboard",
      stock: { status: "active", history: [4, 10, 6] },
      extra: "ignored",
    }),
  ),
];

export const server = setupServer(...defaultHandlers);
