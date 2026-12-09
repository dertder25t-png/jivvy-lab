import { useEffect, useState } from "react";
import { fetchPlaces } from "./api";
import { idlePlaces, MIN_PREFIX, PlaceError } from "./types";
import type { PlaceState } from "./types";

export function usePlaceSuggestions(prefix: string): PlaceState {
  const [state, setState] = useState<PlaceState>(idlePlaces);

  useEffect(() => {
    const trimmed = prefix.trim();
    if (trimmed.length < MIN_PREFIX) {
      setState(idlePlaces);
      return;
    }
    const controller = new AbortController();
    setState({ status: "loading", prefix: trimmed });
    fetchPlaces(trimmed, controller.signal)
      .then((places) => {
        if (controller.signal.aborted) return;
        setState({ status: "success", prefix: trimmed, places });
      })
      .catch((e: unknown) => {
        if (controller.signal.aborted) return;
        const error = e instanceof PlaceError ? e : new PlaceError(0, "Lookup failed");
        setState({ status: "error", prefix: trimmed, error });
      });
    return () => controller.abort();
  }, [prefix]);

  return state;
}
