import { FAULT_SEVERITIES } from "./types";
import type { FaultSeverity, TelemetryEvent } from "./types";

function isRecord(raw: unknown): raw is Record<string, unknown> {
  return typeof raw === "object" && raw !== null && !Array.isArray(raw);
}

function isSeverity(v: unknown): v is FaultSeverity {
  return FAULT_SEVERITIES.some((s) => s === v);
}

function parseEvent(raw: unknown): TelemetryEvent | null {
  if (!isRecord(raw)) return null;
  const { kind, id } = raw;
  if (typeof id !== "string") return null;
  if (kind === "speed") {
    const kmh = raw.kmh;
    return typeof kmh === "number" && Number.isFinite(kmh) ? { kind: "speed", id, kmh } : null;
  }
  if (kind === "battery") {
    const percent = raw.percent;
    return typeof percent === "number" && Number.isFinite(percent) ? { kind: "battery", id, percent } : null;
  }
  if (kind === "fault") {
    const { code, severity } = raw;
    return typeof code === "string" && isSeverity(severity) ? { kind: "fault", id, code, severity } : null;
  }
  return null;
}

export function parseEvents(raw: unknown): TelemetryEvent[] {
  if (!Array.isArray(raw)) return [];
  const out: TelemetryEvent[] = [];
  for (const item of raw) {
    const e = parseEvent(item);
    if (e) out.push(e);
  }
  return out;
}

export function readVehicleId(raw: unknown): string {
  if (isRecord(raw) && typeof raw.vehicleId === "string" && raw.vehicleId !== "") return raw.vehicleId;
  return "unknown";
}
