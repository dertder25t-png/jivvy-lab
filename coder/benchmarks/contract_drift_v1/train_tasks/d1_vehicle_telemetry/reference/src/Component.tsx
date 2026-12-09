import { useEffect, useReducer } from "react";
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

  useEffect(() => {
    let active = true;
    fetch("http://localhost/api/telemetry")
      .then((res) => res.json())
      .then((events: TelemetryEvent[]) => {
        if (active) dispatch({ type: "loaded", events });
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <section>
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
