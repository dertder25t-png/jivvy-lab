import { useEffect, useState } from "react";
import type { ResourceState } from "./types";

export function useResource<T, E extends Error>(
  fetcher: (signal: AbortSignal) => Promise<T>,
  deps: readonly unknown[],
): ResourceState<T, E> {
  const [state, setState] = useState<ResourceState<T, E>>({ status: "loading" });
  useEffect(() => {
    const controller = new AbortController();
    setState({ status: "loading" });
    fetcher(controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) setState({ status: "success", data });
      },
      (error: unknown) => {
        if (!controller.signal.aborted) setState({ status: "error", error: error as E });
      },
    );
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return state;
}
