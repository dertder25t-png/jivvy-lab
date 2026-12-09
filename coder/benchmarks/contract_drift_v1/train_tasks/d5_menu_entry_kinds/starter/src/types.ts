// The old "special" kind was removed. Daily specials are now "combo" entries that bundle other entries by id.
export type MenuEntry =
  | { kind: "dish"; id: string; name: string; cents: number }
  | { kind: "drink"; id: string; name: string; cents: number; sizeMl: number }
  | { kind: "combo"; id: string; name: string; itemIds: string[]; discountPct: number };

export type ComboEntry = Extract<MenuEntry, { kind: "combo" }>;
