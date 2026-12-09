import type { MetricPoint } from "./types";

export async function fetchMetrics(panel: string): Promise<MetricPoint[]> {
  const res = await fetch(`http://localhost/api/metrics/${encodeURIComponent(panel)}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const body: { points: MetricPoint[] } = await res.json();
  return body.points;
}
