import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import type { MenuEntry } from "../types";

export const sample: MenuEntry[] = [
  { kind: "dish", id: "d1", name: "Burger", cents: 1000 },
  { kind: "drink", id: "k1", name: "Cola", cents: 300, sizeMl: 330 },
  { kind: "combo", id: "c1", name: "Lunch deal", itemIds: ["d1", "k1"], discountPct: 15 },
];

export const defaultHandlers = [
  http.get("http://localhost/api/menu", () => HttpResponse.json(sample)),
];

export const server = setupServer(...defaultHandlers);
