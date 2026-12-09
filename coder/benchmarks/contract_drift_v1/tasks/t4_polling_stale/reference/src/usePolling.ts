import { useEffect, useState } from "react";
import { fetchStatus } from "./api";
import type { PollState } from "./types";

/** Polls the status of item `id` every `intervalMs` while `enabled` is true. */
export function usePolling(id: string, intervalMs: number, enabled: boolean): PollState {
  const [state, setState] = useState<PollState>({ data: null, error: null });

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    const tick = () => {
      fetchStatus(id).then(
        (data) => {
          if (!cancelled) setState({ data, error: null });
        },
        (e: unknown) => {
          if (!cancelled) setState({ data: null, error: String(e) });
        },
      );
    };
    tick();
    const timer = setInterval(tick, intervalMs);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [id, intervalMs, enabled]);

  return state;
}
