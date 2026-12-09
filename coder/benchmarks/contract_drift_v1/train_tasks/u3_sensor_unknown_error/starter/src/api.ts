import { HttpError } from "./types";

/**
 * Resolves with the raw (unvalidated) JSON body. Rejects with an HttpError for a
 * non-2xx response (message = response text), or with whatever fetch throws.
 */
export async function fetchReadingRaw(): Promise<unknown> {
  const res = await fetch("http://localhost/api/reading");
  if (!res.ok) throw new HttpError(res.status, await res.text());
  return res.json();
}
