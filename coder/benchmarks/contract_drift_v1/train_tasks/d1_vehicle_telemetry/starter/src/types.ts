export type TelemetryEvent =
  | { kind: "speed"; id: string; kmh: number }
  | { kind: "battery"; id: string; percent: number }
  | { kind: "fault"; id: string; code: string; severity: "low" | "high" };

export interface State {
  events: TelemetryEvent[];
  alerts: number;
}

export type Action =
  | { type: "loaded"; events: TelemetryEvent[] }
  | { type: "dismiss"; id: string };

export const initialState: State = { events: [], alerts: 0 };
