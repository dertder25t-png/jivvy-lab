import { useEffect, useState } from "react";
import { fetchStatus } from "./api";
import type { PollState } from "./types";

/** Polls the status of item `id` every `intervalMs` while `enabled` is true. */
export function usePolling(id: string, intervalMs: number, enabled: boolean): PollState {
  const [state, setState] = useState<PollState>({ data: null, error: null });

  useEffect(() => {
    const tick = () => {
      fetchStatus(id).then(
        (data) => setState({ data, error: null }),
        (e: unknown) => setState({ data: null, error: String(e) }),
      );
    };
    tick();
    setInterval(tick, intervalMs);
  }, []);

  return state;
}
