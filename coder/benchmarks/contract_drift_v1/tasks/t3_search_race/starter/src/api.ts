import type { SearchResult } from "./types";

export async function searchItems(query: string): Promise<SearchResult[]> {
  const res = await fetch(`http://localhost/api/search?q=${encodeURIComponent(query)}`);
  if (!res.ok) throw new Error("Search failed");
  const results: SearchResult[] = await res.json();
  return results;
}
