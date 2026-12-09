import type { Forecast } from "./types";

export async function fetchForecast(city: string): Promise<Forecast> {
  const res = await fetch(`http://localhost/api/forecast?city=${encodeURIComponent(city)}`);
  if (!res.ok) throw new Error(`Request failed: ${res.status}`);
  return (await res.json()) as Forecast;
}
