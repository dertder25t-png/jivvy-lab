import type { Reading } from "./types";

/**
 * Validate an untrusted payload into a Reading, or throw the plain string "Malformed reading".
 */
export function parseReading(raw: unknown): Reading {
  throw "Malformed reading";
}
