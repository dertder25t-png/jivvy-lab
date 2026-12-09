import { ApiError } from "./types";
import type { Item } from "./types";

export async function fetchItems(): Promise<Item[]> {
  const res = await fetch("http://localhost/api/items");
  if (!res.ok) {
    const raw = res.headers.get("Retry-After");
    const secs = raw === null ? Number.NaN : Number(raw);
    throw new ApiError(res.status, Number.isFinite(secs) ? secs : null);
  }
  return (await res.json()) as Item[];
}
