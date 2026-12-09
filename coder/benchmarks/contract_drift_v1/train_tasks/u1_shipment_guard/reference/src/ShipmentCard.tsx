import { useEffect, useState } from "react";
import { fetchShipment } from "./api";
import type { Shipment } from "./types";

export function ShipmentCard() {
  const [shipment, setShipment] = useState<Shipment | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchShipment().then(setShipment, (e: unknown) => setError(e instanceof Error ? e.message : "Unknown error"));
  }, []);

  if (error !== null) return <p role="alert">{error}</p>;
  if (shipment === null) return <p>Loading…</p>;
  return (
    <section>
      <h2>{shipment.carrier}</h2>
      <p>Status: {shipment.status}</p>
      <p>Stops: {shipment.stops.length === 0 ? "none" : shipment.stops.join(", ")}</p>
      <p>ETA: {shipment.eta === null ? "unknown" : `${shipment.eta} days`}</p>
    </section>
  );
}
