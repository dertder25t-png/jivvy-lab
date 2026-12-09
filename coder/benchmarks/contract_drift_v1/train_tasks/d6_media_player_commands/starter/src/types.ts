export const COMMAND_TYPES = ["play", "pause", "seek", "setVolume", "setSpeed"] as const;

export type CommandType = (typeof COMMAND_TYPES)[number];

export const SPEED_MIN = 0.5;
export const SPEED_MAX = 2;

export type Command =
  | { type: "play"; trackId: string }
  | { type: "pause" }
  | { type: "seek"; toSec: number }
  | { type: "setVolume"; level: number }
  | { type: "setSpeed"; rate: number };

export interface PlayerState {
  trackId: string | null;
  playing: boolean;
  positionSec: number;
  volume: number;
  speed: number;
  history: Command[];
}

export type Action = { type: "loaded"; commands: Command[] };

export const initialState: PlayerState = {
  trackId: null,
  playing: false,
  positionSec: 0,
  volume: 80,
  speed: 1,
  history: [],
};
