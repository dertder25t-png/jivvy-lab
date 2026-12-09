import { useEffect, useReducer, useState } from "react";
import { TelemetryAuthError } from "./errors";
import { parseEvents, readVehicleId } from "./parse";
import { reducer } from "./reducer";
import { initialState } from "./types";
import type { TelemetryEvent } from "./types";

function describe(e: TelemetryEvent): string {
  switch (e.kind) {
    case "speed":
      return `Speed ${e.kmh} km/h`;
    case "battery":
      return `Battery ${e.percent}%`;
    case "fault":
      return `Fault ${e.code} (${e.severity})`;
    default: {
      const unhandled: never = e;
      return unhandled;
    }
  }
}

export function TelemetryFeed() {
  const [state, dispatch] = useReducer(reducer, initialState);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const res = await fetch("http://localhost/api/telemetry");
        if (res.status === 401) {
          const body: unknown = await res.json();
          throw new TelemetryAuthError(readVehicleId(body));
        }
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const body: unknown = await res.json();
        if (active) dispatch({ type: "loaded", events: parseEvents(body) });
      } catch (err: unknown) {
        if (!active) return;
        if (err instanceof TelemetryAuthError) setError(`Sign in required for vehicle ${err.vehicleId}`);
        else setError("Telemetry unavailable");
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, []);

  return (
    <section>
      {error !== null && <p role="alert">{error}</p>}
      <p>Alerts: {state.alerts}</p>
      <ul>
        {state.events.map((e) => (
          <li key={e.id}>
            <span>{describe(e)}</span>
            <button onClick={() => dispatch({ type: "dismiss", id: e.id })}>Dismiss {e.id}</button>
          </li>
        ))}
      </ul>
    </section>
  );
}
