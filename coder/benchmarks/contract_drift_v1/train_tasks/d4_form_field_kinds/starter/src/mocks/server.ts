import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import type { FieldSpec } from "../types";

export const sample: FieldSpec[] = [
  { kind: "text", name: "nick", label: "Nickname", maxLength: 5 },
  { kind: "select", name: "team", label: "Team", options: ["red", "blue"] },
  { kind: "checkbox", name: "terms", label: "Terms", required: true },
  { kind: "range", name: "volume", label: "Volume", min: 0, max: 100, step: 5 },
];

export const defaultHandlers = [
  http.get("http://localhost/api/form", () => HttpResponse.json(sample)),
];

export const server = setupServer(...defaultHandlers);
