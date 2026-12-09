import { useEffect, useState } from "react";
import { fetchBooks } from "./api";
import type { ShelfState } from "./types";

export function BookShelf() {
  const [state, setState] = useState<ShelfState>({ kind: "loading" });

  useEffect(() => {
    fetchBooks().then(
      (books) => setState({ kind: "ready", books }),
      () => setState({ kind: "offline" }),
    );
  }, []);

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
  return <p role="alert">Failed</p>;
}
