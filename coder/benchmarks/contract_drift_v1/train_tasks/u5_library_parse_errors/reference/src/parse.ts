import { CatalogParseError } from "./types";
import type { Book } from "./types";

function isBook(value: unknown): value is Book {
  if (typeof value !== "object" || value === null) return false;
  return (
    "isbn" in value &&
    typeof value.isbn === "string" &&
    "title" in value &&
    typeof value.title === "string" &&
    "pages" in value &&
    typeof value.pages === "number"
  );
}

/** Validate unknown JSON as a list of books; throw CatalogParseError if any entry is malformed. */
export function parseBooks(json: unknown): Book[] {
  if (!Array.isArray(json)) throw new CatalogParseError("Catalog is not a list");
  const books: Book[] = [];
  for (const entry of json) {
    if (!isBook(entry)) throw new CatalogParseError("Malformed book entry");
    books.push(entry);
  }
  return books;
}
