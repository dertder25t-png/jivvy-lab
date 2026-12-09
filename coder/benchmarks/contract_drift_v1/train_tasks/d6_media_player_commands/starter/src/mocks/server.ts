import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import type { Command } from "../types";

export const sample: Command[] = [
  { type: "play", trackId: "t1" },
  { type: "seek", toSec: 42 },
  { type: "setVolume", level: 120 },
  { type: "setSpeed", rate: 3 },
];

export const defaultHandlers = [
  http.get("http://localhost/api/commands", () => HttpResponse.json(sample)),
];

export const server = setupServer(...defaultHandlers);
