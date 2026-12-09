import type { Shipment } from "./types";

export function isShipment(value: unknown): value is Shipment {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.id === "number" &&
    typeof v.carrier === "string" &&
    (v.status === "pending" || v.status === "in_transit" || v.status === "delivered")
  );
}

export async function fetchShipment(): Promise<Shipment> {
  const res = await fetch("http://localhost/api/shipment");
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const data: unknown = await res.json();
  if (!isShipment(data)) throw new Error("Invalid shipment data");
  return data;
}
