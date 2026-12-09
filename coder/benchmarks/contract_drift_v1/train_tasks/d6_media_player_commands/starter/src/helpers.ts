import type { Command } from "./types";

export function parseCommands(raw: unknown): { commands: Command[]; invalid: number } {
  return { commands: [], invalid: 0 };
}

export function describeCommand(c: Command): string {
  switch (c.type) {
    case "play":
      return `Play ${c.trackId}`;
    case "pause":
      return "Pause";
    case "seek":
      return `Seek to ${c.toSec}s`;
    case "setVolume":
      return `Volume ${c.level}%`;
    default: {
      const unhandled: never = c;
      return unhandled;
    }
  }
}
