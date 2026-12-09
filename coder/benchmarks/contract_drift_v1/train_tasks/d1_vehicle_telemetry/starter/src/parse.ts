import type { TelemetryEvent } from "./types";

export function parseEvents(raw: unknown): TelemetryEvent[] {
  return [];
}

export function readVehicleId(raw: unknown): string {
  return "unknown";
}
