import { SHIPMENT_STATUSES } from "./types";
import type { Shipment } from "./types";

function isStops(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((s) => typeof s === "string");
}

export function isShipment(value: unknown): value is Shipment {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  if (!("id" in value) || !("carrier" in value) || !("status" in value) || !("stops" in value) || !("eta" in value)) {
    return false;
  }
  return (
    typeof value.id === "number" &&
    Number.isFinite(value.id) &&
    typeof value.carrier === "string" &&
    SHIPMENT_STATUSES.some((s) => s === value.status) &&
    isStops(value.stops) &&
    (value.eta === null || (typeof value.eta === "number" && Number.isFinite(value.eta)))
  );
}

export async function fetchShipment(): Promise<Shipment> {
  const res = await fetch("http://localhost/api/shipment");
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const data: unknown = await res.json();
  if (!isShipment(data)) throw new Error("Invalid shipment data");
  return data;
}
