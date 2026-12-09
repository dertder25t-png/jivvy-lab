import { render, screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { PlayerPanel } from "./Component";
import { describeCommand } from "./helpers";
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
