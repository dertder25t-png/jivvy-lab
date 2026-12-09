import { useEffect, useState } from "react";
import { fetchReadingRaw } from "./api";
import { describeError } from "./errors";
import { parseReading } from "./reading";
import { Level } from "./types";
import type { Reading } from "./types";

export function SensorPanel() {
  const [reading, setReading] = useState<Reading | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function load() {
      try {
        setReading(parseReading(await fetchReadingRaw()));
      } catch (err: unknown) {
        const { status, message } = describeError(err);
        setError(status === null ? `Sensor error: ${message}` : `Sensor error (${status}): ${message}`);
      }
    }
    void load();
  }, []);

  if (error !== null) return <p role="alert">{error}</p>;
  if (reading === null) return <p>Loading…</p>;
  const suffix = reading.level === Level.Critical ? " (critical)" : "";
  return <p>{`${reading.sensorId}: ${reading.celsius}°C${suffix}`}</p>;
}
