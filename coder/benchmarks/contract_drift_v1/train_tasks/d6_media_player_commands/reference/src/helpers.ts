import type { Command } from "./types";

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
    case "setSpeed":
      return `Speed ${c.rate}x`;
    default: {
      const unhandled: never = c;
      return unhandled;
    }
  }
}
