import { useCallback, useEffect, useState } from "react";
import { fetchItems } from "./api";
import { ApiError } from "./types";
import type { LoadState } from "./types";

export function ItemList() {
  const [state, setState] = useState<LoadState>({ kind: "loading" });

  const load = useCallback(() => {
    setState({ kind: "loading" });
    fetchItems().then(
      (items) => setState({ kind: "success", items }),
      (e: unknown) => {
        if (e instanceof ApiError && e.status === 429) {
          setState({ kind: "rate_limited", retryAfterSeconds: e.retryAfterSeconds });
        } else {
          setState({ kind: "error", status: e instanceof ApiError ? e.status : 0 });
        }
      },
    );
  }, []);

  useEffect(() => {
    load();
  }, [load]);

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
  const retry = <button onClick={load}>Retry</button>;
  if (state.kind === "rate_limited") {
    return (
      <div role="alert">
        <p>
          Rate limited.{" "}
          {state.retryAfterSeconds === null
            ? "Please try again shortly."
            : `Try again in ${state.retryAfterSeconds} seconds.`}
        </p>
        {retry}
      </div>
    );
  }
  return (
    <div role="alert">
      <p>Something went wrong (status {state.status}).</p>
      {retry}
    </div>
  );
}
