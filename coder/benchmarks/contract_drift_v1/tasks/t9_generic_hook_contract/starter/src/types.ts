export interface Forecast {
  city: string;
  tempC: number;
  summary: string;
}

export class ApiError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export class NotFoundError extends ApiError {
  readonly city: string;
  constructor(city: string) {
    super(`No forecast for ${city}`, 404);
    this.name = "NotFoundError";
    this.city = city;
  }
}

export class NetworkError extends ApiError {
  constructor() {
    super("Network unavailable", 0);
    this.name = "NetworkError";
  }
}

export type ResourceState<T, E extends Error> =
  | { status: "loading" }
  | { status: "success"; data: T }
  | { status: "error"; error: E };
