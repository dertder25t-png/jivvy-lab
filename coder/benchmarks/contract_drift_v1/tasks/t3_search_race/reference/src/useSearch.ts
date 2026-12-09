import { useEffect, useState } from "react";
import { searchItems } from "./api";
import { idleState } from "./types";
import type { SearchState } from "./types";

export function useSearch(query: string): SearchState {
  const [state, setState] = useState<SearchState>(idleState);

  useEffect(() => {
    if (query === "") {
      setState(idleState);
      return;
    }
    const controller = new AbortController();
    setState((prev) => ({ ...prev, loading: true, error: null }));
    searchItems(query, controller.signal)
      .then((results) => {
        if (controller.signal.aborted) return;
        setState({ results, loading: false, error: null });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setState({ results: [], loading: false, error: err instanceof Error ? err.message : "Search failed" });
      });
    return () => controller.abort();
  }, [query]);

  return state;
}
