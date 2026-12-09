import { useCallback, useEffect, useState } from "react";
import { fetchTickets } from "./api";
import { AuthError, RateLimitError, ServerError } from "./types";
import type { LoadState } from "./types";

export function TicketPanel() {
  const [state, setState] = useState<LoadState>({ kind: "loading" });

  const load = useCallback(() => {
    setState({ kind: "loading" });
    fetchTickets().then(
      (tickets) => setState({ kind: "success", tickets }),
      (err: unknown) => {
        if (err instanceof AuthError) setState({ kind: "unauthorized" });
        else if (err instanceof RateLimitError) setState({ kind: "rate_limited", retryAfterSeconds: err.retryAfterSeconds });
        else if (err instanceof ServerError) setState({ kind: "server_error" });
        else setState({ kind: "failed" });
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
        {state.tickets.map((t) => (
          <li key={t.id}>{t.subject}</li>
        ))}
      </ul>
    );
  }
  if (state.kind === "unauthorized") return <p role="alert">Please sign in</p>;
  const retry = <button onClick={load}>Retry</button>;
  const message =
    state.kind === "rate_limited"
      ? `Try again in ${state.retryAfterSeconds} seconds`
      : state.kind === "server_error"
        ? "Server error"
        : "Something went wrong";
  return (
    <div role="alert">
      <p>{message}</p>
      {retry}
    </div>
  );
}
