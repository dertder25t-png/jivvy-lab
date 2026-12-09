import { useEffect, useState } from "react";
import { fetchItems } from "./api";
import type { LoadState } from "./types";

export function ItemList() {
  const [state, setState] = useState<LoadState>({ kind: "loading" });

  useEffect(() => {
    fetchItems().then(
      (items) => setState({ kind: "success", items }),
      () => setState({ kind: "error", status: 0 }),
    );
  }, []);

  if (state.kind === "loading") return <p>Loading…</p>;
  if (state.kind === "success") {
    return (
      <ul>
        {state.items.map((i) => (
          <li key={i.id}>{i.name}</li>
        ))}
      </ul>
    );
  }
  return <p role="alert">Failed</p>;
}
