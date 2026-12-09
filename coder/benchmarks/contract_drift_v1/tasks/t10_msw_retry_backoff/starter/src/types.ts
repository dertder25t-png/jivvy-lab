export interface Ticket {
  id: number;
  subject: string;
}

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string = `HTTP ${status}`) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/** HTTP 401 */
export class AuthError extends ApiError {
  constructor() {
    super(401, "Unauthorized");
    this.name = "AuthError";
  }
}

/** HTTP 429; retryAfterSeconds comes from the Retry-After header. */
export class RateLimitError extends ApiError {
  readonly retryAfterSeconds: number;

  constructor(retryAfterSeconds: number) {
    super(429, "Too Many Requests");
    this.name = "RateLimitError";
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

/** HTTP 500 */
export class ServerError extends ApiError {
  constructor() {
    super(500, "Internal Server Error");
    this.name = "ServerError";
  }
}

export type LoadState =
  | { kind: "loading" }
  | { kind: "success"; tickets: Ticket[] }
  | { kind: "unauthorized" }
  | { kind: "rate_limited"; retryAfterSeconds: number }
  | { kind: "server_error" }
  | { kind: "failed" };
