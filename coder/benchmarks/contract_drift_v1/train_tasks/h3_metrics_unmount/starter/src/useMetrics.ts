import { useCallback, useEffect, useState } from "react";
import { fetchMetrics } from "./api";
import { idleMetrics } from "./types";
import type { MetricsState } from "./types";

export function useMetrics(panel: string): { state: MetricsState; reload: () => void } {
  const [state, setState] = useState<MetricsState>(idleMetrics);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    setState({ status: "loading", panel });
    fetchMetrics(panel)
      .then((points) => {
        setState({ status: "success", panel, points });
      })
      .catch((e: unknown) => {
        setState({ status: "error", panel, error: e instanceof Error ? e : new Error("Unexpected failure") });
      });
  }, [panel, attempt]);

  const reload = useCallback(() => setAttempt((n) => n + 1), []);
  return { state, reload };
}
