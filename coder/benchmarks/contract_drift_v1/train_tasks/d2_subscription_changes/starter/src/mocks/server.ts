import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import type { PlanChange } from "../types";

export const sample: PlanChange[] = [
  { kind: "upgrade", id: "c1", from: "free", to: "pro" },
  { kind: "downgrade", id: "c2", from: "pro", to: "basic", effectiveOn: "2026-02-01" },
  { kind: "pause", id: "c3", resumeOn: "2026-03-01" },
];

export const defaultHandlers = [
  http.get("http://localhost/api/plan-changes", () => HttpResponse.json(sample)),
];

export const server = setupServer(...defaultHandlers);
