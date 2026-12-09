export interface Presence {
  room: string;
  online: string[];
}

export class PresenceError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "PresenceError";
    this.status = status;
  }
}

export type PresenceState =
  | { status: "idle" }
  | { status: "loading"; room: string }
  | { status: "success"; room: string; online: string[] }
  | { status: "error"; room: string; error: PresenceError };

export const idlePresence: PresenceState = { status: "idle" };
