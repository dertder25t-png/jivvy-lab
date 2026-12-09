import { Level, parseSensorId } from "./types";
import type { Reading } from "./types";

function isLevel(value: unknown): value is Level {
  return Object.values(Level).some((l) => l === value);
}

/**
 * Validate an untrusted payload into a Reading, or throw the plain string "Malformed reading".
 */
export function parseReading(raw: unknown): Reading {
  if (typeof raw === "object" && raw !== null && !Array.isArray(raw)) {
    if (
      "sensorId" in raw && typeof raw.sensorId === "string" &&
      "celsius" in raw && typeof raw.celsius === "number" && Number.isFinite(raw.celsius) &&
      "level" in raw && isLevel(raw.level)
    ) {
      const sensorId = parseSensorId(raw.sensorId);
      if (sensorId !== null) return { sensorId, celsius: raw.celsius, level: raw.level };
    }
  }
  throw "Malformed reading";
}
