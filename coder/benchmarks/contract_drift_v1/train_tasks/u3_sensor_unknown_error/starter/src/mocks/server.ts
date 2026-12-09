import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

export const READING_URL = "http://localhost/api/reading";

export const defaultHandlers = [
  http.get(READING_URL, () => HttpResponse.json({ sensorId: "s-1", celsius: 21.5, level: "normal" })),
];

export const server = setupServer(...defaultHandlers);
