import type { Item } from "./types";

export async function fetchItems(): Promise<Item[]> {
  const res = await fetch("http://localhost/api/items");
  return (await res.json()) as Item[];
}
