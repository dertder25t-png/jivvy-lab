import { SPEED_MAX, SPEED_MIN } from "./types";
import type { Action, Command, PlayerState } from "./types";

function clamp(n: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, n));
}

export function applyCommand(state: PlayerState, c: Command): PlayerState {
  const next = { ...state, history: [...state.history, c] };
  switch (c.type) {
    case "play":
      return { ...next, trackId: c.trackId, playing: true, positionSec: 0 };
    case "pause":
      return { ...next, playing: false };
    case "seek":
      return { ...next, positionSec: Math.max(0, c.toSec) };
    case "setVolume":
      return { ...next, volume: clamp(c.level, 0, 100) };
    case "setSpeed":
      return { ...next, speed: clamp(c.rate, SPEED_MIN, SPEED_MAX) };
    default: {
      const unhandled: never = c;
      return unhandled;
    }
  }
}

export function reducer(state: PlayerState, action: Action): PlayerState {
  switch (action.type) {
    case "loaded":
      return action.commands.reduce(applyCommand, { ...state, history: [] });
  }
}
