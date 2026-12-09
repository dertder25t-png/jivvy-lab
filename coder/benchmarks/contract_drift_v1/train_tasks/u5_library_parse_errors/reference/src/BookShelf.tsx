import { useCallback, useEffect, useState } from "react";
import { fetchBooks } from "./api";
import { CatalogHttpError, CatalogParseError } from "./types";
import type { ShelfState } from "./types";

export function BookShelf() {
  const [state, setState] = useState<ShelfState>({ kind: "loading" });

  const load = useCallback(() => {
    setState({ kind: "loading" });
    fetchBooks().then(
      (books) => setState(books.length === 0 ? { kind: "empty_catalog" } : { kind: "ready", books }),
      (err: unknown) => {
        if (err instanceof CatalogHttpError && err.status === 404) setState({ kind: "empty_catalog" });
        else if (err instanceof CatalogParseError) setState({ kind: "unreadable" });
        else setState({ kind: "offline" });
      },
    );
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (state.kind === "loading") return <p>Loading…</p>;
  if (state.kind === "ready") {
    return (
      <ul>
        {state.books.map((b) => (
          <li key={b.isbn}>
            {b.title} ({b.pages} pages)
          </li>
        ))}
      </ul>
    );
  }
  if (state.kind === "empty_catalog") return <p>The catalog is empty</p>;
  return (
    <div role="alert">
      <p>{state.kind === "unreadable" ? "Unreadable catalog" : "Library offline"}</p>
      <button onClick={load}>Retry</button>
    </div>
  );
}
