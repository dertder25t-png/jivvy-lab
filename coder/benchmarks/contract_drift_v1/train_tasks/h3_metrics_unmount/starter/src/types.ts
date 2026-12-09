export interface MetricPoint {
  t: number;
  value: number;
}

export class MetricsHttpError extends Error {
  readonly status: number;

  constructor(status: number) {
    super(`HTTP ${status}`);
    this.name = "MetricsHttpError";
    this.status = status;
  }
}

export class MetricsParseError extends Error {
  readonly field: string;

  constructor(field: string) {
    super(`Invalid field ${field}`);
    this.name = "MetricsParseError";
    this.field = field;
  }
}

export type MetricsState =
  | { status: "idle" }
  | { status: "loading"; panel: string }
  | { status: "success"; panel: string; points: MetricPoint[] }
  | { status: "error"; panel: string; error: Error };

export const idleMetrics: MetricsState = { status: "idle" };
