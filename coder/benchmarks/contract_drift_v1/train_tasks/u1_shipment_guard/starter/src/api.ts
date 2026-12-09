import type { Shipment } from "./types";

export async function fetchShipment(): Promise<Shipment> {
  const res = await fetch("http://localhost/api/shipment");
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return (await res.json()) as Shipment;
}
