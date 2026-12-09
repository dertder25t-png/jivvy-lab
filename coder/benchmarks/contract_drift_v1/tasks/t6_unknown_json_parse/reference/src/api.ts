import { parseProduct } from "./parse";
import type { Product } from "./types";

export async function fetchProduct(sku: string): Promise<Product | null> {
  const res = await fetch(`http://localhost/api/products/${sku}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const raw: unknown = await res.json();
  return parseProduct(raw);
}
