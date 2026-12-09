import { MetricsHttpError, MetricsParseError } from "./types";
import type { MetricPoint } from "./types";

function parsePoint(raw: unknown): MetricPoint {
  if (typeof raw !== "object" || raw === null) throw new MetricsParseError("points");
  const t: unknown = "t" in raw ? raw.t : undefined;
  const value: unknown = "value" in raw ? raw.value : undefined;
  if (typeof t !== "number") throw new MetricsParseError("t");
  if (typeof value !== "number") throw new MetricsParseError("value");
  return { t, value };
}

export async function fetchMetrics(panel: string, signal?: AbortSignal): Promise<MetricPoint[]> {
  const res = await fetch(`http://localhost/api/metrics/${encodeURIComponent(panel)}`, { signal });
  if (!res.ok) throw new MetricsHttpError(res.status);
  const body: unknown = await res.json();
  const points: unknown = typeof body === "object" && body !== null && "points" in body ? body.points : undefined;
  if (!Array.isArray(points)) throw new MetricsParseError("points");
  return points.map(parsePoint);
}
