export interface Place {
  id: string;
  name: string;
  region: string;
}

/** Prefixes shorter than this (after trim) are never sent to the server. */
export const MIN_PREFIX = 2;

export class PlaceError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "PlaceError";
    this.status = status;
  }
}

export type PlaceState =
  | { status: "idle" }
  | { status: "loading"; prefix: string }
  | { status: "success"; prefix: string; places: Place[] }
  | { status: "error"; prefix: string; error: PlaceError };

export const idlePlaces: PlaceState = { status: "idle" };
