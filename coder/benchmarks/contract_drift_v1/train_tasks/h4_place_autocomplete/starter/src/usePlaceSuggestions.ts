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
    setState({ status: "loading", prefix: trimmed });
    fetchPlaces(trimmed)
      .then((places) => {
        setState({ status: "success", prefix: trimmed, places });
      })
      .catch((e: unknown) => {
        const error = e instanceof PlaceError ? e : new PlaceError(0, "Lookup failed");
        setState({ status: "error", prefix: trimmed, error });
      });
  }, [prefix]);

  return state;
}
