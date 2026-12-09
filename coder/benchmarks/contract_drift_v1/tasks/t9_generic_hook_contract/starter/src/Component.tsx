import { useState } from "react";
import { fetchForecast } from "./api";
import { useResource } from "./useResource";
import { NotFoundError } from "./types";
import type { Forecast } from "./types";

const CITIES = ["Oslo", "Lima", "Atlantis"];

export function ForecastPanel() {
  const [city, setCity] = useState("Oslo");
  const state = useResource<Forecast>(() => fetchForecast(city), [city]);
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
      {state.status === "error" && (
        <p role="alert">
          {state.error instanceof NotFoundError ? `No forecast for "${state.error.city}"` : `Server error (status ${state.error.status})`}
        </p>
      )}
    </section>
  );
}
