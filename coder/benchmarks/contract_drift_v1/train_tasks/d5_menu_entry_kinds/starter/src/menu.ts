import type { MenuEntry } from "./types";

export function formatPrice(cents: number): string {
  return `$${(cents / 100).toFixed(2)}`;
}

export function entryCents(entry: MenuEntry, all: MenuEntry[]): number {
  switch (entry.kind) {
    case "dish":
      return entry.cents;
    case "drink":
      return entry.cents;
    case "special":
      return entry.cents;
    case "combo": {
      const sum = entry.itemIds.reduce((total, id) => {
        const found = all.find((e) => e.id === id);
        if (found === undefined || found.kind === "combo") return total;
        return total + found.cents;
      }, 0);
      return Math.round((sum * (100 - entry.discountPct)) / 100);
    }
    default: {
      const unhandled: never = entry;
      return unhandled;
    }
  }
}

export function findSpecials(all: MenuEntry[]): MenuEntry[] {
  return all.filter((e) => e.kind === "special");
}

export function kindLabel(entry: MenuEntry): string {
  switch (entry.kind) {
    case "dish":
      return "Dish";
    case "drink":
      return `Drink (${entry.sizeMl} ml)`;
    case "special":
      return "Special";
    case "combo":
      return `Combo of ${entry.itemIds.length}`;
    default: {
      const unhandled: never = entry;
      return unhandled;
    }
  }
}
