import { COMMAND_TYPES } from "./types";
import type { Command, CommandType } from "./types";

function commandType(value: unknown): CommandType | null {
  return COMMAND_TYPES.find((t) => t === value) ?? null;
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function parseCommand(raw: unknown): Command | null {
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) return null;
  if (!("type" in raw)) return null;
  const type = commandType(raw.type);
  switch (type) {
    case "play":
      return "trackId" in raw && typeof raw.trackId === "string" ? { type, trackId: raw.trackId } : null;
    case "pause":
      return { type };
    case "seek":
      return "toSec" in raw && isFiniteNumber(raw.toSec) ? { type, toSec: raw.toSec } : null;
    case "setVolume":
      return "level" in raw && isFiniteNumber(raw.level) ? { type, level: raw.level } : null;
    case "setSpeed":
      return "rate" in raw && isFiniteNumber(raw.rate) ? { type, rate: raw.rate } : null;
    case null:
      return null;
    default: {
      const unhandled: never = type;
      return unhandled;
    }
  }
}

export function parseCommands(raw: unknown): { commands: Command[]; invalid: number } {
  if (!Array.isArray(raw)) return { commands: [], invalid: 1 };
  const commands: Command[] = [];
  let invalid = 0;
  for (const entry of raw) {
    const parsed = parseCommand(entry);
    if (parsed === null) invalid += 1;
    else commands.push(parsed);
  }
  return { commands, invalid };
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
    case "setSpeed":
      return `Speed ${c.rate}x`;
    default: {
      const unhandled: never = c;
      return unhandled;
    }
  }
}
