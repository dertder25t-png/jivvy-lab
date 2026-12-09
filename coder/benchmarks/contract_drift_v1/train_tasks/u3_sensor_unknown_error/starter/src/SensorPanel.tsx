import { useEffect, useState } from "react";
import { fetchReading } from "./api";
import type { Reading } from "./types";

export function SensorPanel() {
  const [reading, setReading] = useState<Reading | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function load() {
      try {
        setReading(await fetchReading());
      } catch (err: unknown) {
        setError("Sensor error");
      }
    }
    void load();
  }, []);

  if (error !== null) return <p role="alert">{error}</p>;
  if (reading === null) return <p>Loading…</p>;
  return <p>{reading.sensorId}: {reading.celsius}°C</p>;
}
