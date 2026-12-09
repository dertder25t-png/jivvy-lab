import { render, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { MenuBoard } from "./Component";
import { entryCents, findCombos, formatPrice, kindLabel } from "./menu";
import type { MenuEntry } from "./types";
import { sample, server } from "./mocks/server";

describe("menu helpers", () => {
  it("formats prices", () => {
    expect(formatPrice(1105)).toBe("$11.05");
    expect(formatPrice(300)).toBe("$3.00");
  });

  it("prices dishes, drinks and combos", () => {
    expect(entryCents(sample[0], sample)).toBe(1000);
    expect(entryCents(sample[1], sample)).toBe(300);
    expect(entryCents(sample[2], sample)).toBe(1105);
  });

  it("combo pricing rounds, skips unknown ids and nested combos", () => {
    const all: MenuEntry[] = [
      { kind: "dish", id: "a", name: "A", cents: 1001 },
      { kind: "combo", id: "inner", name: "Inner", itemIds: ["a"], discountPct: 0 },
      { kind: "combo", id: "c", name: "C", itemIds: ["a", "nope", "inner"], discountPct: 10 },
    ];
    expect(entryCents(all[2], all)).toBe(901);
  });

  it("finds combos only", () => {
    expect(findCombos(sample).map((c) => c.id)).toEqual(["c1"]);
  });

  it("labels kinds", () => {
    expect(kindLabel(sample[0])).toBe("Dish");
    expect(kindLabel(sample[1])).toBe("Drink (330 ml)");
    expect(kindLabel(sample[2])).toBe("Combo of 2");
  });
});

describe("MenuBoard", () => {
  it("lists every entry with label and price", async () => {
    render(<MenuBoard />);
    expect(await screen.findByText("Burger (Dish) $10.00")).toBeInTheDocument();
    expect(screen.getByText("Cola (Drink (330 ml)) $3.00")).toBeInTheDocument();
    expect(screen.getByText("Lunch deal (Combo of 2) $11.05")).toBeInTheDocument();
  });

  it("shows a Combos section with name and price", async () => {
    render(<MenuBoard />);
    const section = await screen.findByRole("list", { name: "Combos" });
    const items = within(section).getAllByRole("listitem");
    expect(items.map((li) => li.textContent)).toEqual(["Lunch deal: $11.05"]);
    expect(screen.getByRole("heading", { name: "Combos" })).toBeInTheDocument();
  });

  it("shows an empty combos message", async () => {
    const noCombos: MenuEntry[] = [{ kind: "dish", id: "d", name: "Soup", cents: 650 }];
    server.use(http.get("http://localhost/api/menu", () => HttpResponse.json(noCombos)));
    render(<MenuBoard />);
    expect(await screen.findByText("Soup (Dish) $6.50")).toBeInTheDocument();
    expect(screen.getByText("No combos today")).toBeInTheDocument();
  });
});
