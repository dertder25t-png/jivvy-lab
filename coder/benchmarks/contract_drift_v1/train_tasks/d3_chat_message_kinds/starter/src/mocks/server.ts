import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import type { ChatMessage } from "../types";

export const sample: ChatMessage[] = [
  { kind: "text", id: "m1", text: "hello team" },
  { kind: "image", id: "m2", alt: "cat", url: "http://localhost/img/cat.png" },
  { kind: "file", id: "m3", name: "notes.pdf", sizeKb: 120 },
  { kind: "poll", id: "m4", question: "Lunch?", options: ["Pizza", "Sushi", "Salad"] },
  { kind: "text", id: "m5", text: "see you" },
];

export const defaultHandlers = [
  http.get("http://localhost/api/messages", () => HttpResponse.json(sample)),
];

export const server = setupServer(...defaultHandlers);
