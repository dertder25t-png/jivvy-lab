import { useCallback, useEffect, useState } from "react";
import { fetchMetrics } from "./api";
import { idleMetrics } from "./types";
import type { MetricsState } from "./types";

export function useMetrics(panel: string): { state: MetricsState; reload: () => void } {
  const [state, setState] = useState<MetricsState>(idleMetrics);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setState({ status: "loading", panel });
    fetchMetrics(panel, controller.signal)
      .then((points) => {
        if (controller.signal.aborted) return;
        setState({ status: "success", panel, points });
      })
      .catch((e: unknown) => {
        if (controller.signal.aborted) return;
        setState({ status: "error", panel, error: e instanceof Error ? e : new Error("Unexpected failure") });
      });
    return () => controller.abort();
  }, [panel, attempt]);

  const reload = useCallback(() => setAttempt((n) => n + 1), []);
  return { state, reload };
}
