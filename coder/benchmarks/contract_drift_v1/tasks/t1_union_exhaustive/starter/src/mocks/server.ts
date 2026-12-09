import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import type { Notification } from "../types";

export const sample: Notification[] = [
  { kind: "message", id: "n1", from: "Ana", text: "lunch?" },
  { kind: "mention", id: "n2", by: "Bo", channel: "dev" },
  { kind: "reaction", id: "n3", by: "Cy", emoji: "🎉" },
];

export const defaultHandlers = [
  http.get("http://localhost/api/notifications", () => HttpResponse.json(sample)),
];

export const server = setupServer(...defaultHandlers);
