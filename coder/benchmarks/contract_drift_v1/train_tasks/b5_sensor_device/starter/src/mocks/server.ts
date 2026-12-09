import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const defaultHandlers = [
  http.get("http://localhost/api/gateways/:gatewayId/devices", () => HttpResponse.json([])),
  http.post("http://localhost/api/gateways/:gatewayId/devices", () => new HttpResponse(null, { status: 204 })),
];

export const server = setupServer(...defaultHandlers);
