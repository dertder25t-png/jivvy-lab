import { readFileSync } from "node:fs";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { TelemetryFeed } from "./Component";
import { TelemetryAuthError } from "./errors";
import { parseEvents, readVehicleId } from "./parse";
import { reducer } from "./reducer";
import { initialState } from "./types";
import type { TelemetryEvent } from "./types";
import { sample, server } from "./mocks/server";

describe("TelemetryFeed", () => {
  it("renders speed and battery events", async () => {
    render(<TelemetryFeed />);
    expect(await screen.findByText("Speed 142 km/h")).toBeInTheDocument();
    expect(await screen.findByText("Battery 80%")).toBeInTheDocument();
  });

  it("renders fault events with code and severity", async () => {
    render(<TelemetryFeed />);
    expect(await screen.findByText("Fault P0301 (low)")).toBeInTheDocument();
    expect(await screen.findByText("Fault U0100 (high)")).toBeInTheDocument();
  });

  it("counts only high severity faults as alerts", async () => {
    render(<TelemetryFeed />);
    expect(await screen.findByText("Alerts: 2")).toBeInTheDocument();
  });

  it("dismissing a low fault keeps alerts, dismissing a high fault lowers them", async () => {
    const user = userEvent.setup();
    render(<TelemetryFeed />);
    await screen.findByText("Alerts: 2");
    await user.click(screen.getByRole("button", { name: "Dismiss f1" }));
    expect(await screen.findByText("Alerts: 2")).toBeInTheDocument();
    expect(screen.queryByText("Fault P0301 (low)")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Dismiss f2" }));
    expect(await screen.findByText("Alerts: 1")).toBeInTheDocument();
  });

  it("shows only a low fault with zero alerts", async () => {
    const only: TelemetryEvent[] = [{ kind: "fault", id: "f9", code: "P0420", severity: "low" }];
    server.use(http.get("http://localhost/api/telemetry", () => HttpResponse.json(only)));
    render(<TelemetryFeed />);
    expect(await screen.findByText("Fault P0420 (low)")).toBeInTheDocument();
    expect(screen.getByText("Alerts: 0")).toBeInTheDocument();
  });
});

describe("reducer", () => {
  it("loaded counts alerts with strict thresholds", () => {
    const s = reducer(initialState, { type: "loaded", events: sample });
    expect(s.alerts).toBe(2);
    expect(s.events).toHaveLength(4);
    const edge: TelemetryEvent[] = [
      { kind: "speed", id: "a", kmh: 130 },
      { kind: "battery", id: "b", percent: 20 },
      { kind: "speed", id: "c", kmh: 131 },
      { kind: "battery", id: "d", percent: 19 },
    ];
    expect(reducer(initialState, { type: "loaded", events: edge }).alerts).toBe(2);
  });

  it("dismiss removes the event and recomputes alerts", () => {
    const loaded = reducer(initialState, { type: "loaded", events: sample });
    expect(reducer(loaded, { type: "dismiss", id: "s1" }).alerts).toBe(1);
    expect(reducer(loaded, { type: "dismiss", id: "f1" }).alerts).toBe(2);
  });
});

const url = "http://localhost/api/telemetry";

describe("parseEvents / readVehicleId", () => {
  it("keeps valid events and drops malformed entries", () => {
    const raw: unknown = [
      { kind: "speed", id: "a", kmh: 90 },
      { kind: "speed", id: "b", kmh: "fast" },
      { kind: "battery", id: "c", percent: 50, extra: true },
      { kind: "battery", id: "d" },
      { kind: "fault", id: "e", code: "P1", severity: "high" },
      { kind: "fault", id: "f", code: "P2", severity: "critical" },
      { kind: "fault", id: 7, code: "P3", severity: "low" },
      { kind: "tire", id: "g" },
      [],
      null,
      "x",
    ];
    expect(parseEvents(raw)).toEqual([
      { kind: "speed", id: "a", kmh: 90 },
      { kind: "battery", id: "c", percent: 50 },
      { kind: "fault", id: "e", code: "P1", severity: "high" },
    ]);
  });

  it("returns an empty list for non-array payloads", () => {
    for (const raw of [null, undefined, {}, "x", 5, { events: [] }]) expect(parseEvents(raw)).toEqual([]);
  });

  it("reads a vehicle id or falls back to 'unknown'", () => {
    expect(readVehicleId({ vehicleId: "v-77" })).toBe("v-77");
    for (const raw of [null, [], "v-1", {}, { vehicleId: 5 }, { vehicleId: "" }]) {
      expect(readVehicleId(raw)).toBe("unknown");
    }
  });
});

describe("TelemetryFeed errors", () => {
  it("TelemetryAuthError carries the vehicle id", () => {
    const e = new TelemetryAuthError("v-1");
    expect(e).toBeInstanceOf(Error);
    expect(e.vehicleId).toBe("v-1");
  });

  it("shows the sign-in message for a 401 with a vehicle id", async () => {
    server.use(http.get(url, () => HttpResponse.json({ vehicleId: "v-77" }, { status: 401 })));
    render(<TelemetryFeed />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Sign in required for vehicle v-77");
  });

  it("uses 'unknown' when the 401 body has no usable vehicle id", async () => {
    server.use(http.get(url, () => HttpResponse.json({ vehicleId: 12 }, { status: 401 })));
    render(<TelemetryFeed />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Sign in required for vehicle unknown");
  });

  it("shows the generic message for a 500 and for a network failure", async () => {
    server.use(http.get(url, () => new HttpResponse(null, { status: 500 })));
    const first = render(<TelemetryFeed />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Telemetry unavailable");
    first.unmount();
    server.use(http.get(url, () => HttpResponse.error()));
    render(<TelemetryFeed />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Telemetry unavailable");
  });

  it("renders only the valid events from a messy payload, without an error", async () => {
    server.use(
      http.get(url, () =>
        HttpResponse.json([
          { kind: "speed", id: "s1", kmh: 150 },
          { kind: "speed", id: "s2", kmh: "x" },
          { kind: "fault", id: "f1", code: "P9", severity: "extreme" },
          null,
          { kind: "fault", id: "f2", code: "P8", severity: "high" },
        ]),
      ),
    );
    render(<TelemetryFeed />);
    expect(await screen.findByText("Speed 150 km/h")).toBeInTheDocument();
    expect(screen.getByText("Fault P8 (high)")).toBeInTheDocument();
    expect(screen.getByText("Alerts: 2")).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("treats a non-array payload as no events", async () => {
    server.use(http.get(url, () => HttpResponse.json({ events: [] })));
    render(<TelemetryFeed />);
    expect(await screen.findByText("Alerts: 0")).toBeInTheDocument();
    expect(screen.queryAllByRole("listitem")).toHaveLength(0);
  });
});

describe("source hygiene", () => {
  it("uses no type assertions, any or ts-ignore in editable files", () => {
    for (const f of ["src/parse.ts", "src/reducer.ts", "src/Component.tsx"]) {
      const code = readFileSync(f, "utf8")
        .replace(/\/\*[\s\S]*?\*\//g, "")
        .replace(/(^|[^:])\/\/.*$/gm, "$1")
        .split("\n")
        .filter((l) => !/^\s*(import|export)\b.*\bfrom\b/.test(l))
        .join("\n");
      expect(code, f).not.toMatch(/\bas\s+(const\b|[A-Za-z_{[(])/);
      expect(code, f).not.toMatch(/<[A-Z][A-Za-z]*>\s*\w/);
      expect(code, f).not.toMatch(/[:<,|&(]\s*any\b|\bas\s+any\b|\bany\[\]/);
      expect(code, f).not.toMatch(/@ts-(ignore|expect-error|nocheck)/);
    }
  });
});
