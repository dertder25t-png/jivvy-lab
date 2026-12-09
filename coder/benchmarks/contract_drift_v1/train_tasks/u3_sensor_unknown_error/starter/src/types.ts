export type SensorId = string & { readonly __brand: "SensorId" };

/** Runtime helper: a sensor id looks like `s-12` (lower-case letter, dash, digits). */
export function parseSensorId(raw: string): SensorId | null {
  return /^[a-z]-\d+$/.test(raw) ? (raw as SensorId) : null;
}

export const Level = {
  Normal: "normal",
  Warn: "warn",
  Critical: "critical",
} as const;
export type Level = (typeof Level)[keyof typeof Level];

export interface Reading {
  sensorId: SensorId;
  celsius: number;
  level: Level;
}

export class HttpError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "HttpError";
    this.status = status;
  }
}
