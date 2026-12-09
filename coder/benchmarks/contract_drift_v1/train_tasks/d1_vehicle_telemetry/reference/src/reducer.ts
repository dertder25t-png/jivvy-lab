import type { Action, State, TelemetryEvent } from "./types";

export function isAlert(e: TelemetryEvent): boolean {
  switch (e.kind) {
    case "speed":
      return e.kmh > 130;
    case "battery":
      return e.percent < 20;
    case "fault":
      return e.severity === "high";
    default: {
      const unhandled: never = e;
      return unhandled;
    }
  }
}

function alertsOf(events: TelemetryEvent[]): number {
  return events.filter(isAlert).length;
}

export function reducer(state: State, action: Action): State {
  switch (action.type) {
    case "loaded":
      return { events: action.events, alerts: alertsOf(action.events) };
    case "dismiss": {
      const events = state.events.filter((e) => e.id !== action.id);
      return { events, alerts: alertsOf(events) };
    }
  }
}
