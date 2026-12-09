import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const SHIPMENT_URL = "http://localhost/api/shipment";

export const defaultHandlers = [
  http.get(SHIPMENT_URL, () =>
    HttpResponse.json({ id: 7, carrier: "Acme Freight", status: "in_transit", stops: ["Oslo", "Hamburg"], eta: 3 }),
  ),
];

export const server = setupServer(...defaultHandlers);
