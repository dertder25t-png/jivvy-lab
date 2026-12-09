import { parseBooks } from "./parse";
import type { Book } from "./types";

export async function fetchBooks(): Promise<Book[]> {
  const res = await fetch("http://localhost/api/catalog");
  return parseBooks(await res.json());
}
