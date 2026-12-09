import { parseBooks } from "./parse";
import { CatalogHttpError } from "./types";
import type { Book } from "./types";

export async function fetchBooks(): Promise<Book[]> {
  const res = await fetch("http://localhost/api/catalog");
  if (!res.ok) throw new CatalogHttpError(res.status);
  return parseBooks(await res.json());
}
