import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import type { TelemetryEvent } from "../types";

export const sample: TelemetryEvent[] = [
  { kind: "speed", id: "s1", kmh: 142 },
  { kind: "battery", id: "b1", percent: 80 },
  { kind: "fault", id: "f1", code: "P0301", severity: "low" },
  { kind: "fault", id: "f2", code: "U0100", severity: "high" },
];

export const defaultHandlers = [
  http.get("http://localhost/api/telemetry", () => HttpResponse.json(sample)),
];

export const server = setupServer(...defaultHandlers);
