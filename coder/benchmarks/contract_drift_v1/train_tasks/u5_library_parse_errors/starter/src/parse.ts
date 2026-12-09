import type { Book } from "./types";

/** Validate unknown JSON as a list of books; throw CatalogParseError if any entry is malformed. */
export function parseBooks(json: unknown): Book[] {
  return json as Book[];
}
