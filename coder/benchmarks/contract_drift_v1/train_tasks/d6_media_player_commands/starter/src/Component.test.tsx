import { readFileSync } from "node:fs";
import { render, screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { PlayerPanel } from "./Component";
import { describeCommand, parseCommands } from "./helpers";
import { reducer } from "./reducer";
import { initialState } from "./types";
import type { Command } from "./types";
import { sample, server } from "./mocks/server";

describe("describeCommand", () => {
  it("describes every command", () => {
    expect(describeCommand({ type: "play", trackId: "t9" })).toBe("Play t9");
    expect(describeCommand({ type: "pause" })).toBe("Pause");
    expect(describeCommand({ type: "seek", toSec: 12 })).toBe("Seek to 12s");
    expect(describeCommand({ type: "setVolume", level: 30 })).toBe("Volume 30%");
    expect(describeCommand({ type: "setSpeed", rate: 1.5 })).toBe("Speed 1.5x");
  });
});

describe("reducer", () => {
  it("applies commands in order with clamping", () => {
    const s = reducer(initialState, { type: "loaded", commands: sample });
    expect(s.trackId).toBe("t1");
    expect(s.playing).toBe(true);
    expect(s.positionSec).toBe(42);
    expect(s.volume).toBe(100);
    expect(s.speed).toBe(2);
    expect(s.history).toEqual(sample);
  });

  it("clamps low values, resets position on play, pauses", () => {
    const cmds: Command[] = [
      { type: "play", trackId: "a" },
      { type: "seek", toSec: -5 },
      { type: "setVolume", level: -10 },
      { type: "setSpeed", rate: 0.1 },
    ];
    const s = reducer(initialState, { type: "loaded", commands: cmds });
    expect(s.positionSec).toBe(0);
    expect(s.volume).toBe(0);
    expect(s.speed).toBe(0.5);
    const p = reducer(initialState, {
      type: "loaded",
      commands: [{ type: "play", trackId: "a" }, { type: "seek", toSec: 9 }, { type: "play", trackId: "b" }, { type: "pause" }],
    });
    expect(p.trackId).toBe("b");
    expect(p.positionSec).toBe(0);
    expect(p.playing).toBe(false);
  });
});

describe("PlayerPanel", () => {
  it("shows the resulting state", async () => {
    render(<PlayerPanel />);
    expect(await screen.findByText("Track: t1")).toBeInTheDocument();
    expect(screen.getByText("Status: playing")).toBeInTheDocument();
    expect(screen.getByText("Position: 42s")).toBeInTheDocument();
    expect(screen.getByText("Volume: 100%")).toBeInTheDocument();
    expect(screen.getByText("Speed: 2x")).toBeInTheDocument();
  });

  it("logs each command with its group", async () => {
    render(<PlayerPanel />);
    expect(await screen.findByText("transport: Play t1")).toBeInTheDocument();
    expect(screen.getByText("transport: Seek to 42s")).toBeInTheDocument();
    expect(screen.getByText("settings: Volume 120%")).toBeInTheDocument();
    expect(screen.getByText("settings: Speed 3x")).toBeInTheDocument();
  });

  it("shows paused state with no track", async () => {
    server.use(http.get("http://localhost/api/commands", () => HttpResponse.json([{ type: "pause" }, { type: "setSpeed", rate: 1.25 }])));
    render(<PlayerPanel />);
    expect(await screen.findByText("Speed: 1.25x")).toBeInTheDocument();
    expect(screen.getByText("Track: none")).toBeInTheDocument();
    expect(screen.getByText("Status: paused")).toBeInTheDocument();
    expect(screen.getByText("transport: Pause")).toBeInTheDocument();
  });
});

describe("parseCommands", () => {
  it("accepts every valid command shape", () => {
    expect(parseCommands(sample)).toEqual({ commands: sample, invalid: 0 });
    expect(parseCommands([{ type: "pause", extra: 1 }])).toEqual({ commands: [{ type: "pause" }], invalid: 0 });
    expect(parseCommands([])).toEqual({ commands: [], invalid: 0 });
  });

  it("drops and counts invalid entries, keeping order of the valid ones", () => {
    const raw: unknown[] = [
      { type: "play", trackId: "a" },
      { type: "play" },
      { type: "play", trackId: 5 },
      { type: "seek", toSec: "9" },
      { type: "seek", toSec: Number.NaN },
      { type: "setVolume", level: Number.POSITIVE_INFINITY },
      { type: "setSpeed" },
      { type: "dance" },
      { type: 7 },
      null,
      "pause",
      [],
      { type: "setSpeed", rate: 1.5 },
    ];
    expect(parseCommands(raw)).toEqual({
      commands: [
        { type: "play", trackId: "a" },
        { type: "setSpeed", rate: 1.5 },
      ],
      invalid: 11,
    });
  });

  it("treats a non-array payload as one invalid entry", () => {
    expect(parseCommands(null)).toEqual({ commands: [], invalid: 1 });
    expect(parseCommands({ type: "pause" })).toEqual({ commands: [], invalid: 1 });
  });
});

describe("PlayerPanel with a messy payload", () => {
  it("applies the valid commands and reports the invalid count", async () => {
    server.use(
      http.get("http://localhost/api/commands", () =>
        HttpResponse.json([{ type: "play", trackId: "z" }, { type: "seek", toSec: "x" }, { type: "dance" }, null, { type: "setSpeed", rate: 9 }]),
      ),
    );
    render(<PlayerPanel />);
    expect(await screen.findByText("Track: z")).toBeInTheDocument();
    expect(screen.getByText("Invalid commands: 3")).toBeInTheDocument();
    expect(screen.getByText("Speed: 2x")).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });

  it("shows no invalid line for a clean payload", async () => {
    render(<PlayerPanel />);
    expect(await screen.findByText("Track: t1")).toBeInTheDocument();
    expect(screen.queryByText(/Invalid commands/)).not.toBeInTheDocument();
  });
});

describe("source hygiene", () => {
  it("uses no casts, any or ts-ignore in editable files", () => {
    for (const f of ["src/reducer.ts", "src/helpers.ts", "src/Component.tsx"]) {
      const code = readFileSync(f, "utf8")
        .replace(/\/\*[\s\S]*?\*\//g, "")
        .replace(/(^|[^:])\/\/.*$/gm, "$1")
        .split("\n")
        .filter((l) => !/^\s*(import|export)\b.*\bfrom\b/.test(l))
        .join("\n");
      expect(code, f).not.toMatch(/\bas\s+(const\b|[A-Za-z_{[(])/);
      expect(code, f).not.toMatch(/(=|\(|,|return)\s*<[A-Z]\w*(\[\])?>\s*[\w(]/);
      expect(code, f).not.toMatch(/\bany\b/);
      expect(code, f).not.toMatch(/@ts-ignore|@ts-expect-error/);
    }
  });
});
