import { ApiError, NetworkError, NotFoundError } from "./types";
import type { Forecast } from "./types";

export async function fetchForecast(city: string, signal?: AbortSignal): Promise<Forecast> {
  let res: Response;
  try {
    res = await fetch(`http://localhost/api/forecast?city=${encodeURIComponent(city)}`, { signal });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new NetworkError();
  }
  if (res.status === 404) throw new NotFoundError(city);
  if (!res.ok) throw new ApiError(`Server error ${res.status}`, res.status);
  return (await res.json()) as Forecast;
}
