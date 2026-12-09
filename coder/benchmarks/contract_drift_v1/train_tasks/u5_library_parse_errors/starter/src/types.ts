export interface Book {
  isbn: string;
  title: string;
  pages: number;
}

export class CatalogHttpError extends Error {
  readonly status: number;

  constructor(status: number) {
    super(`HTTP ${status}`);
    this.name = "CatalogHttpError";
    this.status = status;
  }
}

/** The response was 2xx but its JSON did not look like a list of books. */
export class CatalogParseError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "CatalogParseError";
  }
}

export type ShelfState =
  | { kind: "loading" }
  | { kind: "ready"; books: Book[] }
  | { kind: "empty_catalog" }
  | { kind: "offline" }
  | { kind: "unreadable" };
