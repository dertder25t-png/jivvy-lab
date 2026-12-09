import { useState } from "react";
import { fetchForecast } from "./api";
import { useResource } from "./useResource";
import { NetworkError, NotFoundError } from "./types";
import type { ApiError, Forecast } from "./types";

const CITIES = ["Oslo", "Lima", "Atlantis"];

function errorMessage(error: ApiError): string {
  if (error instanceof NotFoundError) return `No forecast for "${error.city}"`;
  if (error instanceof NetworkError) return "Network unavailable, check your connection";
  return `Server error (status ${error.status})`;
}

export function ForecastPanel() {
  const [city, setCity] = useState("Oslo");
  const state = useResource<Forecast, ApiError>((signal) => fetchForecast(city, signal), [city]);
  return (
    <section>
      {CITIES.map((c) => (
        <button key={c} onClick={() => setCity(c)}>
          {c}
        </button>
      ))}
      {state.status === "loading" && <p role="status">Loading forecast...</p>}
      {state.status === "success" && (
        <p>
          {state.data.city}: {state.data.tempC} C, {state.data.summary}
        </p>
      )}
      {state.status === "error" && <p role="alert">{errorMessage(state.error)}</p>}
    </section>
  );
}
