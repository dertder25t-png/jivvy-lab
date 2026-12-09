import { HttpError } from "./types";
import type { Reading } from "./types";

/**
 * Rejects with: HttpError (non-2xx; message = response text), a plain string
 * ("Malformed reading") for a bad body, or whatever fetch throws (network failure).
 */
export async function fetchReading(): Promise<Reading> {
  const res = await fetch("http://localhost/api/reading");
  if (!res.ok) throw new HttpError(res.status, await res.text());
  const data: unknown = await res.json();
  if (typeof data !== "object" || data === null || !("celsius" in data) || typeof data.celsius !== "number") {
    throw "Malformed reading";
  }
  return data as Reading;
}
