import { PlaceError } from "./types";
import type { Place } from "./types";

export async function fetchPlaces(prefix: string, signal?: AbortSignal): Promise<Place[]> {
  let res: Response;
  try {
    res = await fetch(`http://localhost/api/places?prefix=${encodeURIComponent(prefix)}`, { signal });
  } catch (e: unknown) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new PlaceError(0, "Network error");
  }
  if (!res.ok) throw new PlaceError(res.status, `HTTP ${res.status}`);
  const places: Place[] = await res.json();
  return places;
}
