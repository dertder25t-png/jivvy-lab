import { useEffect, useState } from "react";
import { fetchTickets } from "./api";
import type { LoadState } from "./types";

export function TicketPanel() {
  const [state, setState] = useState<LoadState>({ kind: "loading" });

  useEffect(() => {
    fetchTickets().then(
      (tickets) => setState({ kind: "success", tickets }),
      () => setState({ kind: "failed" }),
    );
  }, []);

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
  return <p role="alert">Failed</p>;
}
