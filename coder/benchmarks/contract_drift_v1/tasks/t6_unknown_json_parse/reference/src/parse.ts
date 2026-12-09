import { PRODUCT_STATUSES } from "./types";
import type { Product, ProductStatus, Stock } from "./types";

function parseStatus(value: unknown): ProductStatus | null {
  return PRODUCT_STATUSES.find((s) => s === value) ?? null;
}

function parseHistory(value: unknown): number[] | null {
  if (!Array.isArray(value)) return null;
  const out: number[] = [];
  for (const n of value) {
    if (typeof n !== "number" || !Number.isFinite(n)) return null;
    out.push(n);
  }
  return out;
}

function parseStock(value: unknown): Stock | null {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return null;
  if (!("status" in value) || !("history" in value)) return null;
  const status = parseStatus(value.status);
  const history = parseHistory(value.history);
  if (status === null || history === null) return null;
  return { status, history };
}

export function parseProduct(raw: unknown): Product | null {
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) return null;
  if (!("sku" in raw) || !("title" in raw) || !("stock" in raw)) return null;
  if (typeof raw.sku !== "string" || typeof raw.title !== "string") return null;
  const stock = parseStock(raw.stock);
  if (stock === null) return null;
  return { sku: raw.sku, title: raw.title, stock };
}
