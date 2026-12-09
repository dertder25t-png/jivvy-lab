export interface Item {
  id: number;
  name: string;
}

/** Error thrown by the API layer for any non-2xx response. */
export class ApiError extends Error {
  readonly status: number;
  /** Seconds from the Retry-After header, or null when absent/invalid. */
  readonly retryAfterSeconds: number | null;

  constructor(status: number, retryAfterSeconds: number | null = null) {
    super(`HTTP ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

export type LoadState =
  | { kind: "loading" }
  | { kind: "success"; items: Item[] }
  | { kind: "rate_limited"; retryAfterSeconds: number | null }
  | { kind: "error"; status: number };
