export const FAULT_SEVERITIES = ["low", "high"] as const;
export type FaultSeverity = (typeof FAULT_SEVERITIES)[number];

export type TelemetryEvent =
  | { kind: "speed"; id: string; kmh: number }
  | { kind: "battery"; id: string; percent: number }
  | { kind: "fault"; id: string; code: string; severity: FaultSeverity };

export interface State {
  events: TelemetryEvent[];
  alerts: number;
}

export type Action =
  | { type: "loaded"; events: TelemetryEvent[] }
  | { type: "dismiss"; id: string };

export const initialState: State = { events: [], alerts: 0 };

export const SPEED_ALERT_KMH = 130;
export const BATTERY_ALERT_PERCENT = 20;
