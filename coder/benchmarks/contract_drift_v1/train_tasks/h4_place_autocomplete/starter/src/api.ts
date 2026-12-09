import type { Place } from "./types";

export async function fetchPlaces(prefix: string): Promise<Place[]> {
  const res = await fetch(`http://localhost/api/places?prefix=${encodeURIComponent(prefix)}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const places: Place[] = await res.json();
  return places;
}
