import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const BALANCE_URL = "http://localhost/api/wallet/balance";
export const RATES_URL = "http://localhost/api/rates";

export const defaultHandlers = [
  http.get(BALANCE_URL, () => HttpResponse.json({ minor: 123450, currency: "USD" })),
  http.get(RATES_URL, ({ request }) => {
    const url = new URL(request.url);
    const from = url.searchParams.get("from");
    const to = url.searchParams.get("to");
    const rate = to === "EUR" ? 0.92 : to === "JPY" ? 150 : 1;
    return HttpResponse.json({ from, to, rate });
  }),
];

export const server = setupServer(...defaultHandlers);
